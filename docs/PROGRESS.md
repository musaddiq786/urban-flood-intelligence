# PROJECT STATUS / HANDOFF

Read this first when resuming work (human or AI assistant).
Last updated: 2026-12-04. Specs: `.kiro/specs/urban-flood-risk/` (requirements, design, tasks).
Task checklist with ticks: `.kiro/specs/urban-flood-risk/tasks.md`.

## What this project is
PS08 Urban Flood Intelligence: a FastAPI + PostGIS + H3 backend that ingests six data types,
scores flood risk per hexagonal grid cell with an explainable weighted formula, raises alerts,
and (planned) a bilingual English/Marathi React dashboard. All demo data is SYNTHETIC.
Scores are decision support, not official warnings.

## DONE (tested: 208 backend tests pass)
| Phase | What exists | Where |
|---|---|---|
| 1 Specs | requirements, design, tasks | `.kiro/specs/urban-flood-risk/` |
| 2 (part) | settings, JSON logging + request ids, error format, `/health`, `/health/ready`, docker-compose for db + redis | `backend/app/core`, `backend/app/api/v1/health.py`, `docker-compose.yml` |
| 3 Database + geo | 20 ORM tables, Alembic migration `0001`, H3 grid generator, point-to-cell mapper, Mumbai synthetic demo city (58 cells), DB sync | `backend/app/models`, `backend/migrations`, `backend/app/geospatial`, `data/sample/` |
| 4 Ingestion | payload validation (6 categories), duplicate detection, CSV import, provider interface + mock provider, source health, provider runner | `backend/app/ingestion` |
| 5 Risk engine | weighted model, factor normalizers, confidence, stale/missing handling, EN/MR explanations, DB orchestrator, config versioning | `backend/app/risk_engine`, `backend/app/translations` |
| 6 Alerts + offline | alert rules, ACTIVE/ACKNOWLEDGED/RESOLVED state machine, history, notes, no duplicates (service + DB unique index); `recalculate_and_alert` pipeline; SQLite spool, worker, backoff+jitter, failure classes, dead-letter, manual retry, health | `backend/app/alerts`, `backend/app/offline`, `backend/app/services/risk_pipeline.py` |
| 2 (rest) Docker | `backend/Dockerfile` (python:3.12-slim, non-root uid 10001, runs `alembic upgrade head` then uvicorn, healthcheck), `frontend/` scaffold (Vite 8, React 19, TS, Tailwind 4, Router, TanStack Query, i18next en/mr, `/health` probe page), `frontend/Dockerfile` (node build -> nginx-unprivileged on 8080, proxies `/api` incl. SSE with buffering off, SPA fallback), full `docker-compose.yml` | `backend/Dockerfile`, `backend/docker-entrypoint.sh`, `frontend/`, `docker-compose.yml` |
| 7 Security + API | Argon2id, JWT access (15 min) + rotating refresh with reuse detection, RBAC (VIEWER<OPERATOR<ADMIN), 12 routers under `/api/v1` (auth, users, dashboard, grids, risk, ingestion, alerts, config, system, offline, stream, health), pagination/sort/envelope, rate limiting, audit log, EventBus + SSE (heartbeat, Last-Event-ID replay), background spool worker + debounced recalculation wired in the app lifespan, `python -m app.cli seed-roles / seed-dev-admin` | `backend/app/api`, `backend/app/security`, `backend/app/realtime`, `backend/app/runtime.py`, `backend/app/cli.py` |
| 8 Frontend | Login + silent token refresh, protected routes, app shell (EN/MR switch, light/dark/system theme, demo banner, live-stream indicator, disclaimer), Overview, Map (H3 polygons, legend, layer toggles, low-confidence dashed outline, cell details with factor breakdown), Alerts (filters, history, acknowledge/resolve with confirm, notes), Analytics (Recharts), Model settings (weights total=100 check, thresholds, versions, confirm), Data sources + offline buffer (retry), SSE hook (reconnect, Last-Event-ID, closes on pagehide). 75 Vitest tests, eslint and tsc clean | `frontend/src` |
| 9 Demo (most) | Deterministic synthetic scenario (58 cells, all 6 data types, spread of LOW/MODERATE/HIGH/CRITICAL, some stale/low-confidence cells), `python -m app.cli seed-demo` and admin button, storm simulator (enqueues into the spool = normal pipeline, labelled SIMULATED, `/api/v1/demo/*` admin + demo mode only), Quick guide panel + Guide page (EN/MR), Demo tools box on Overview. 229 backend + 84 frontend tests | `backend/app/demo`, `backend/app/api/v1/demo.py`, `frontend/src/pages/GuidePage.tsx`, `frontend/src/components/demo` |

## NOT DONE YET (in this order)
1. **Phase 9 leftovers**: walk every workflow (acknowledge/resolve, CSV import, error states) in a real browser and record it; the Phase 9.4 checkbox stays open until then.
2. **Phase 10** Run all tests/lint/type checks (mypy not run yet), Docker from clean (fresh volumes), README (23 sections) and
   `docs/{ARCHITECTURE,API,RISK_MODEL,DATA_SOURCES,DEPLOYMENT}.md`.

## Key design decisions (details in design.md)
- Modular monolith; background work as asyncio tasks; no Celery.
- Missing data is excluded and weights rescaled, never scored as 0. Confidence = coverage x freshness.
- No current rainfall/water reading => score capped at 49 and flagged `NO_LIVE_DATA`.
- Unverified complaints count 25% and are capped. Weights must total exactly 100 (API-level check).
- Tests use a separate database `flood_test`; production schema comes from Alembic only.
- SSE will use a fetch stream with Bearer token (EventSource cannot send headers).

## Phase 6 decisions (for Phase 7 wiring)
- Alerts: an open alert is never duplicated, and never escalated in severity; a grid that drops below the alert level only gets `condition_eased=true`. `alert_delta<=0` disables the rise rule. Rise is measured against the most recent alert of that grid (any status).
- Spool: outage failures (`DATABASE_UNAVAILABLE`, `UPSTREAM_UNAVAILABLE`) retry forever at the capped backoff and never go DEAD; only `PROCESSING_ERROR` goes DEAD after `spool_max_attempts`. Validation REJECTED is final (state PROCESSED, outcome REJECTED).
## Phase 7 decisions
- Response envelope for every success: `{"data", "meta"?, "disclaimer"}`; errors `{"error": {code, message, details, request_id}}`. Lists take `page`, `page_size` (max 200), `sort=-field,field` (whitelisted, else 422).
- Roles are read from the DB on each request (changes apply at once). Exception: spool endpoints (`POST /ingestion/{category}`, `/offline/*`, `/stream/risk`) use `*_resilient` auth: if PostgreSQL is down they trust the roles claim in the signed 15-minute access token, so records are still accepted (202) during an outage. Trade-off: a user disabled during an outage keeps spool-only access for up to 15 minutes.
- Refresh tokens rotate on every use; presenting an already-rotated token revokes all of that user's refresh tokens (theft response).
- Rate limiter and SSE replay buffer are in-process (single uvicorn worker). For several workers, back both with Redis behind the same classes (`core/ratelimit.py`, `realtime/bus.py`).
- A model/threshold change creates a new version and queues a full recalculation (background loop, or `POST /risk/recalculate`).
- Dev admin default email is `admin@example.com` (`.local`/`.test` fail email validation). `python -m app.cli seed-dev-admin [--password P]`; refuses when APP_ENV=production or APP_MODE!=demo.
- Not started by the app: the mock rainfall provider/simulator (Phase 9). SSE `source_health` is published on each full recalculation pass (default every 300 s).
- Known noise: an intermittent `RuntimeWarning: coroutine 'Connection._cancel' was never awaited` from asyncpg at test teardown (seen on different older tests between runs).

## How to restart the environment (Windows PowerShell)
```powershell
cd D:\urban-flood-intelligence
docker compose up -d db redis          # PostGIS on host port 5433, Redis on 6380
cd backend
.\.venv\Scripts\Activate.ps1           # Python 3.12 venv (made with uv)
python -m alembic upgrade head         # only needed on a fresh database
python -m pytest -q                    # expect: 208 passed
python -m ruff check app tests         # expect: All checks passed
```
If `.venv` is missing: `uv venv --python 3.12 .venv` then
`uv pip install -r requirements.txt --python .venv\Scripts\python.exe`.
If `.env` is missing: copy `.env.example` to `.env` and replace the two placeholder secrets
(`POSTGRES_PASSWORD`, `JWT_SECRET`) with random values. `.env` is git-ignored on purpose.
To cool the laptop: `docker compose stop` (data is kept in Docker volumes).

Full stack in Docker (verified): `docker compose up -d --build` -> site on http://localhost:5173 (nginx, proxies `/api`), API on http://localhost:8000 (`/docs`). Create a dev login with `docker compose exec backend python -m app.cli seed-dev-admin` (prints a generated password). Frontend dev server: `cd frontend; npm install; npm run dev` (proxies `/api` to :8000).
Docker verification so far reused the existing database volume; a from-scratch `docker compose down -v` run is still part of Phase 10.

## Gotchas learned
- Alembic autogenerate must ignore PostGIS "tiger" tables (see `migrations/env.py` `include_object`).
- GeoAlchemy2 already creates spatial indexes; do not add them again in migrations.
- H3 uses (lat, lon); GeoJSON/Shapely use (lon, lat).
- Starlette's `HTTPException` is the class that must be handled for 404s.
- Use the edit tool, not PowerShell string replace, for code containing `\n`.
