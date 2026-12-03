# Design — Urban Flood Risk Platform

## 1. Style and key decisions

| Decision | Choice | Reason |
|---|---|---|
| Deployment shape | Modular monolith (one FastAPI process + background tasks) | One team, one DB; services separated as Python packages with narrow interfaces. Split later if needed. |
| Background work | `asyncio` tasks inside the app (ingestion scheduler, spool worker, simulator) | Avoids Celery/extra containers. Spool is durable so a restart loses nothing. |
| Offline spool | SQLite (WAL) file on a mounted volume | Works when PostgreSQL is down, which is exactly when it is needed. |
| Redis use | Rate limiting, SSE event replay buffer, refresh-token revocation cache | Small, well-scoped. Falls back to in-memory in tests. |
| SSE auth | `fetch` stream with Bearer header (not `EventSource`) | `EventSource` cannot send headers; avoids tokens in URLs. |
| Risk model | `RiskModel` Protocol, `WeightedBaselineModel` default | ML drop-in later. |
| Missing data | Exclude factor, renormalize weights, reduce confidence | Satisfies "missing ≠ zero". |
| DB access | SQLAlchemy 2.x async + asyncpg, repositories layer | Testable; API never writes SQL. |
| Geometry | PostGIS `geometry(Polygon,4326)` via GeoAlchemy2; H3 for indexing | Spatial queries + cheap id lookup. |
| Python | 3.12 (via `uv`; host has 3.10) and Docker image `python:3.12-slim` | Requirement. |

Tests use SQLite-free PostgreSQL? Decision: unit tests are pure Python (no DB). Integration tests use a real PostGIS (Docker, or `TEST_DATABASE_URL`). If Docker is unavailable, DB-integration tests are marked and skipped explicitly, and reported as such, never as passed.

## 2. Context diagram

```mermaid
flowchart LR
  subgraph Sources
    P[Provider adapters<br/>Mock / future real]
    R[REST clients]
    C[CSV upload]
  end
  subgraph Backend[FastAPI modular monolith]
    SP[(SQLite spool)]
    ING[Ingestion + validation]
    GEO[Grid service H3/Shapely]
    RISK[Risk engine]
    ALR[Alert service]
    BUS[EventBus]
    API[REST /api/v1]
    SSE[SSE /stream/risk]
  end
  DB[(PostgreSQL + PostGIS)]
  RD[(Redis)]
  UI[React dashboard]
  P --> SP
  R --> SP
  C --> SP
  SP --> ING --> GEO --> DB
  ING --> RISK --> DB
  RISK --> ALR --> DB
  RISK --> BUS
  ALR --> BUS
  BUS --> SSE --> UI
  UI --> API --> DB
  API --- RD
  BUS --- RD
```

## 3. Backend layout (`backend/app`)

| Package | Responsibility |
|---|---|
| `core/` | settings (pydantic-settings), logging, request-id middleware, errors, db session, clock |
| `models/` | SQLAlchemy ORM tables |
| `schemas/` | Pydantic request/response models, common envelope |
| `repositories/` | all DB queries, one class per aggregate |
| `services/` | orchestration (dashboard, config, users, audit) |
| `ingestion/` | `DataProvider` interface, `MockProvider`, CSV parser, validators, normalizer, scheduler, source health |
| `geospatial/` | city config loader, H3 grid generator, point→cell mapper, GeoJSON export |
| `risk_engine/` | `RiskModel` protocol, normalizers, weighted model, confidence, explanations, orchestrator |
| `alerts/` | alert rules, lifecycle state machine, service |
| `realtime/` | `EventBus`, SSE endpoint helpers, replay buffer |
| `offline/` | SQLite spool, worker, backoff, failure classification |
| `security/` | hashing, JWT, RBAC dependencies, rate limit |
| `api/v1/` | routers per group |
| `translations/` | backend message catalog (en/mr) for alert text and API explanations |
| `demo/` | seed data builder + simulator (loaded only when `APP_MODE=demo` or via script) |

Rule: `api` → `services` → `repositories`/domain packages. `risk_engine` and `geospatial` core functions are pure (no DB, no HTTP) so they are trivially unit-testable.

## 4. Ingestion pipeline

```mermaid
sequenceDiagram
  participant S as Source / API
  participant SP as Spool (SQLite)
  participant W as Worker
  participant V as Validator
  participant G as GridMapper
  participant DB as PostgreSQL
  participant R as RiskOrchestrator
  S->>SP: enqueue(event_id, idempotency_key, payload)
  SP-->>S: 202 + event_id
  W->>SP: claim due records
  W->>V: validate + normalize
  V->>G: resolve grid (lat/lon or h3 id)
  G->>DB: insert observation (+ingestion_event)
  W->>R: recalc affected grids
  W->>SP: mark PROCESSED (or FAILED + backoff)
```

Normalized record (`NormalizedObservation`): `id`, `category`, `source_id`, `observed_at`, `received_at`, `grid_id`, `value` (typed per category), `validation_status` (VALID/REJECTED/SUSPECT), `freshness_seconds`, `is_synthetic`.

Validation per category: numeric ranges (e.g. rainfall intensity 0–500 mm/h), timestamp not in the future (tolerance 5 min), location resolves inside city, required fields. Rejections are stored with reasons.

Duplicate key: `sha256(category|source|grid|observed_at|payload-value)` unless the client sends `Idempotency-Key`. Unique index on `ingestion_events.idempotency_key`.

REST endpoints use the spool too: they enqueue and then attempt immediate processing; if processing succeeds the response is 201 `ACCEPTED`, if the dependency is down it is 202 `QUEUED`.

## 5. Risk engine

```python
class RiskModel(Protocol):
    name: str; version: str
    def score(self, inputs: GridInputs, config: RiskConfig, now: datetime) -> RiskResult: ...
```

Factor normalization (all configurable via `RiskConfig.factor_params`):
- **Rainfall**: `0.6*clip(intensity/I_max) + 0.4*clip(accum_24h/A_max)` ×100. Defaults I_max=50 mm/h, A_max=200 mm (labelled "baseline parameters, not calibrated").
- **Water level**: `clip((level − warn_offset)/(danger − warn_offset))` using station danger level; where no station applies → missing.
- **Elevation vulnerability**: `1 − clip((elev − e_min)/(e_max − e_min))` with city-relative min/max computed from the city's cells (so portable to other cities).
- **Drainage vulnerability**: `100 − capacity_score`, plus blockage penalty and condition mapping (GOOD 0, FAIR 25, POOR 60, FAILED 90).
- **Historical**: frequency (events in N years) and mean severity, with time decay; capped factor at 100, weight 15 so alone it contributes ≤ 15 → cannot reach CRITICAL.
- **Complaints**: verified count weighted 1.0, unverified 0.25, saturating at configured count; weight 5.

Aggregation: `score = Σ wᵢ·sᵢ / Σ wᵢ` over *available* factors (weights normalized to 1). If no factor available → `NO_DATA`.

Confidence (0–100) = `100 × coverage × freshness`, where coverage = Σ weights of available factors / Σ all weights, freshness = weighted mean of per-factor freshness decay `exp(−age / half_life)` (half-lives per category: rainfall 1h, water 2h, drainage 30d, elevation ∞, history ∞, complaints 6h). Below `low_confidence_threshold` → flag.

Explanation: list of `{factor, raw_value, factor_score, weight_effective, contribution, status: OK|MISSING|STALE}` plus localized sentence built from a message catalog (en/mr).

Orchestrator: `recalculate(grid_ids)` loads latest inputs per grid, runs the model, persists `risk_scores` (inputs snapshot JSON, config version id), publishes `risk_update` / `category_change` to the bus, then calls the alert service. A debounce ensures bursts of ingestion trigger one recalculation per grid per second.

## 6. Alerts

State machine: `ACTIVE → ACKNOWLEDGED → RESOLVED`, `ACTIVE → RESOLVED` allowed (false alarm). Every transition appends `alert_history` and an audit row in one transaction. Rule evaluation inputs: new `RiskResult`, last open alert for grid, `AlertConfig(min_category, delta)`. Partial unique index guarantees one open alert per grid.

## 7. Offline spool

SQLite table `spool(event_id PK, idempotency_key UNIQUE, category, source, payload_json, observed_at, received_at, state, attempts, next_retry_at, last_error, failure_class, processed_at)`. Worker loop: select due `PENDING|FAILED`, process, update. Backoff `min(cap, base·2^attempts) ± jitter`. After `max_attempts` → `DEAD` (kept). Failure classification via exception type: `ConnectionError/OperationalError`→`DATABASE_UNAVAILABLE`, provider exceptions→`UPSTREAM_UNAVAILABLE`, other→`PROCESSING_ERROR`; freshness check emits `STALE_SOURCE_DATA` (record still stored, flagged). On shutdown the worker finishes the current record; anything unfinished stays PENDING in the file and resumes at next start. A record being processed when the process is killed is re-claimed after a lease timeout; DB-level idempotency makes re-processing safe.

## 8. Data model (PostgreSQL)

`roles(id, name)`, `users(id, email, full_name, password_hash, is_active, preferred_language, created_at)`, `user_roles(user_id, role_id)`, `refresh_tokens(id, user_id, jti, expires_at, revoked_at)`, `city_configurations(id, slug, name, boundary geometry, h3_resolution, timezone, is_active, is_synthetic)`, `grid_cells(id, h3_index UNIQUE, city_id, centroid geometry, geom geometry, ...)`, `data_sources(id, key, name, category, kind, is_synthetic, last_success_at, last_record_at, error_count, enabled)`, six observation tables (each: `id, grid_id FK, source_id FK, observed_at, received_at, ingestion_event_id, validation_status, is_synthetic, <value columns>`; index `(grid_id, observed_at DESC)`), `ingestion_events(id, event_id, idempotency_key UNIQUE, category, source_id, status, reason, raw_payload JSONB, created_at)`, `risk_model_configurations(id, version, weights JSONB, factor_params JSONB, created_by, created_at, is_active, note)`, `risk_thresholds(id, config_id, low_max, moderate_max, high_max, alert_min_category, alert_delta, low_confidence_threshold)`, `risk_scores(id, grid_id, score, category, confidence, calculated_at, factors JSONB, explanation JSONB, inputs_snapshot JSONB, config_id)`, `alerts(...)`, `alert_history(id, alert_id, from_status, to_status, actor_id, note, at)`, `audit_logs(id, actor_id, action, entity, entity_id, detail JSONB, ip, request_id, at)`.

Migrations: Alembic, autogenerate then hand-reviewed; PostGIS extension created in the first revision.

## 9. API conventions
Envelope for lists: `{ "items": [...], "page": 1, "page_size": 50, "total": 123 }`. Single resources are returned bare. Errors: `{ "error": {"code": "VALIDATION_ERROR", "message": "...", "details": [...], "request_id": "..."} }`. `Accept-Language: mr` or `?lang=mr` selects backend message language.

Additional endpoints beyond the brief: `/offline/health`, `/offline/retry`, `/config/risk-model/history`, `/users` (admin), `/stream/risk`, `/demo/simulator` start/stop (demo mode + admin only).

## 10. Frontend layout
`src/components/ui` (shadcn), `components/{map,charts,alerts,config,common}`, `pages/`, `layouts/AppShell`, `hooks/` (queries, `useRiskStream`), `services/api.ts` (fetch wrapper with refresh), `store/` (auth + theme + language, Zustand-free: React context + localStorage), `i18n/{en,mr}.json`, `types/`. TanStack Query caches; SSE events patch the query cache (`setQueryData`) so there is no full refresh. Leaflet draws H3 polygons from the GeoJSON endpoint, coloured by category; low-confidence cells get a hatched outline and badge. Category colours are also distinguished by text/label (not colour alone).

## 11. Observability
JSON logs (structlog or stdlib JSON formatter), `X-Request-ID` middleware, redaction filter (password, token, authorization). `/health/ready` reports DB, Redis, spool. Counters/timers kept in a small in-process metrics registry exposed at `/api/v1/health/metrics` (admin).

## 12. Risks and mitigations
- Host lacks Python 3.12 → use `uv` managed Python; Docker image uses 3.12.
- Docker daemon not running → ask user to start Docker Desktop; DB-dependent tests clearly marked if unavailable.
- GeoAlchemy2/asyncpg/H3 version drift → pin and document in `docs/DEPLOYMENT.md`.
- Windows line endings/paths → `.gitattributes`, forward-slash paths in scripts.

## Addendum: live-data rule
If a grid has no current rainfall or water-level reading, its score is capped at 49 (`no_live_data_cap`) and flagged `NO_LIVE_DATA`. Without this, re-normalizing weights after dropping missing factors would let history alone dominate. Water readings apply to cells within `water_influence_rings` (default 2) of the station, nearest station wins.

