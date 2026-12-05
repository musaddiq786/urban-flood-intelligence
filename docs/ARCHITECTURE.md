# Architecture

Urban Flood Intelligence is a **modular monolith**: one FastAPI process that holds the API, the
background workers and the event bus, one PostgreSQL/PostGIS database, one SQLite file for the
offline buffer, and a React single-page app served by nginx. There is no message broker and no
Celery. Background work is plain `asyncio` tasks inside the API process.

> Decision support only. Scores come from a baseline formula, not a validated forecast.

## 1. Runtime view

```mermaid
flowchart LR
  subgraph Browser
    UI[React SPA]
  end
  subgraph "Docker Compose"
    NG[nginx :8080 -> host 5173]
    subgraph API["FastAPI process (one worker)"]
      R[REST routers]
      SW[Spool worker]
      RL[Recalculation loop]
      BUS[Event bus + replay buffer]
      SIM[Demo simulator]
    end
    DB[(PostgreSQL + PostGIS)]
    SP[(SQLite spool file)]
    RD[(Redis)]
  end
  UI -->|HTTPS /api| NG --> R
  UI <-.SSE /api/v1/stream/risk.-> BUS
  R -->|202 + enqueue| SP
  SIM -->|enqueue| SP
  SW -->|read due records| SP
  SW -->|ingest| DB
  SW -->|mark cell dirty| RL
  RL -->|score + alerts| DB
  RL -->|events| BUS
  R --> DB
  R -.readiness ping.-> RD
```

| Piece | Role |
|---|---|
| `nginx` | Serves the built SPA, proxies `/api` to the backend (SSE unbuffered, 3 s connect timeout so a stopped backend fails fast). |
| `FastAPI` | REST API, authentication, background loops, event bus. |
| `PostgreSQL + PostGIS` | System of record: grid cells (geometry), observations, scores, alerts, users, configuration, audit. |
| `SQLite spool` | Durable inbox that works while PostgreSQL is down. |
| `Redis` | Only used in the readiness check today (see "Known gaps"). |

## 2. Data flow: from a reading to a screen

1. A client calls `POST /api/v1/ingestion/RAINFALL` (or the simulator or a provider produces a record).
2. The record is written to the **spool** and the API answers **202** immediately. No database needed.
3. The **spool worker** takes due records, runs them through the **ingestion service**
   (validate, map to an H3 cell, de-duplicate, store), and marks the touched cells dirty. Water-level
   and elevation records mark every cell, because a gauge reaches its neighbours and elevation sets
   the city-wide range.
4. The **recalculation loop** (every `RECALC_DEBOUNCE_SECONDS`, default 5 s) drains the dirty set and
   runs the **risk engine** for those cells. A full pass also runs every 5 minutes so aging data lowers
   confidence even when nothing new arrives.
5. Each new `risk_scores` row is stored with the inputs snapshot and the configuration version.
   The **alert service** then applies its rules (one open alert per cell).
6. After the transaction commits, events are published on the **event bus**:
   `risk_update`, `category_change`, `alert`, `source_health`.
7. Browsers connected to `/stream/risk` receive the events and patch or refresh their query cache.

Events are published **after** commit so a client can never see data that was rolled back.

## 3. Backend modules (`backend/app`)

| Package | Responsibility | Depends on |
|---|---|---|
| `core` | settings, JSON logging with request ids, error format, DB engine, rate limiter | none |
| `models` | 20 SQLAlchemy tables | core |
| `geospatial` | city config, H3 grid generation, point-to-cell mapping | models |
| `ingestion` | payload schemas, validation, idempotency, CSV import, provider interface | geospatial, models |
| `risk_engine` | **pure** scoring (no database in `model.py`, `factors.py`), orchestrator that loads inputs and stores scores | ingestion models |
| `alerts` | pure rules + state machine, service with history and notes | risk_engine |
| `offline` | SQLite spool, backoff, worker | ingestion |
| `realtime` | in-process event bus, replay buffer, SSE framing | none |
| `security` | Argon2, JWT, role dependencies, users | models |
| `demo` | deterministic scenario, seeding, storm simulator | ingestion, risk_engine |
| `services` | glue: recalculate then alert then events, audit, source health | all of the above |
| `api/v1` | thin HTTP routers | everything |
| `runtime.py` | lazily created singletons (spool, bus, limiters, grid cache) and background tasks | all |

Rule of thumb: the scoring and alert **rules** are pure functions with unit tests; database and HTTP
code only feed them and store the results.

## 4. Frontend (`frontend/src`)

```
pages/        Login, Overview, Map, Alerts, Analytics, ModelConfig, Sources, Guide
components/   ui kit (hand-written, Tailwind), map, guide, demo
layouts/      AppShell (nav, language, theme, stream status), PreferenceControls
auth/         AuthContext (restore session, retry when server is down), ProtectedRoute
hooks/        queries.ts (TanStack Query), useRiskStream.ts (SSE)
services/     api.ts (fetch wrapper, token refresh, timeouts)
i18n/         en.json, mr.json
```

- **State:** server data lives in TanStack Query. Auth, theme and language are small React contexts
  saved in `localStorage` (the access token is kept only in memory).
- **Live updates:** `useRiskStream` uses `fetch` with a Bearer token (the browser `EventSource`
  cannot send headers). It reconnects with exponential backoff and `Last-Event-ID`, and closes the
  connection on `pagehide` so reloads do not use up the browser's few connections per host.
- **Map:** Leaflet draws the cell polygons from `/grids/geojson`; `category_change` events recolour a
  single cell in the cache without a refetch.

## 5. Key design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Spool first, database second | The API must accept data when PostgreSQL is down | Records are processed a moment later, so POST returns 202 and not 201 |
| SQLite (WAL) for the spool | No extra service, survives restarts | One writer process |
| Missing data is excluded, not zero | "No information" is not "safe" | Fewer factors can make one factor dominate, so a single data type is capped (see RISK_MODEL.md) |
| Immutable configuration versions | Every score can be reproduced and audited | More rows, history to browse |
| One open alert per cell (DB index) | No alert floods, race-proof | An open alert is not escalated in severity |
| SSE instead of WebSocket | One-way, simple, works through nginx | One connection per open tab |
| In-process event bus and rate limiter | Simple, no extra moving parts | **Run exactly one API worker** |
| Roles read from the database on every request | A role change or account disable applies at once | One lookup per request |
| Spool endpoints trust the token's roles when the DB is down | Required for "202 while the database is down" | A user disabled during an outage keeps spool-only access for up to 15 minutes |

## 6. Known gaps against the original spec

- **Rate limiting is in-process, not Redis-backed.** Redis only serves the readiness check.
  Run one API worker, or move `core/ratelimit.py` and `realtime/bus.py` to Redis before scaling out.
- **UI components are hand-written** (Tailwind), not generated with the shadcn/ui CLI.
- **Provider polling** (`ingestion/runner.py: provider_loop`) exists and is tested, but the app does not
  start any provider on its own. The demo simulator takes its place.
- **Alert reason text** is stored in English only.
