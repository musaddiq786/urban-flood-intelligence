# PROJECT STATUS / HANDOFF

Read this first when resuming work (human or AI assistant).
Last updated: 2026-12-03. Specs: `.kiro/specs/urban-flood-risk/` (requirements, design, tasks).
Task checklist with ticks: `.kiro/specs/urban-flood-risk/tasks.md`.

## What this project is
PS08 Urban Flood Intelligence: a FastAPI + PostGIS + H3 backend that ingests six data types,
scores flood risk per hexagonal grid cell with an explainable weighted formula, raises alerts,
and (planned) a bilingual English/Marathi React dashboard. All demo data is SYNTHETIC.
Scores are decision support, not official warnings.

## DONE (tested: 95 backend tests pass)
| Phase | What exists | Where |
|---|---|---|
| 1 Specs | requirements, design, tasks | `.kiro/specs/urban-flood-risk/` |
| 2 (part) | settings, JSON logging + request ids, error format, `/health`, `/health/ready`, docker-compose for db + redis | `backend/app/core`, `backend/app/api/v1/health.py`, `docker-compose.yml` |
| 3 Database + geo | 20 ORM tables, Alembic migration `0001`, H3 grid generator, point-to-cell mapper, Mumbai synthetic demo city (58 cells), DB sync | `backend/app/models`, `backend/migrations`, `backend/app/geospatial`, `data/sample/` |
| 4 Ingestion | payload validation (6 categories), duplicate detection, CSV import, provider interface + mock provider, source health, provider runner | `backend/app/ingestion` |
| 5 Risk engine | weighted model, factor normalizers, confidence, stale/missing handling, EN/MR explanations, DB orchestrator, config versioning | `backend/app/risk_engine`, `backend/app/translations` |

## NOT DONE YET (in this order)
1. **Phase 6** Alerts (lifecycle ACTIVE/ACKNOWLEDGED/RESOLVED, history, notes, no duplicates) and the
   SQLite offline spool (retries, exponential backoff, idempotency, dead-letter, manual retry, health).
2. **Phase 7** Security + API: Argon2 + JWT (access/refresh), RBAC (ADMIN/OPERATOR/VIEWER), all
   `/api/v1` routers in the spec, rate limiting, audit log, SSE `/stream/risk`, dev-admin seed command.
3. **Phase 2 leftovers**: `backend/Dockerfile`, `frontend/` scaffold + Dockerfile, full `docker compose up`.
4. **Phase 8** Frontend (React/TS/Vite/Tailwind/shadcn/Router/Query/Leaflet/Recharts/i18next).
5. **Phase 9** Deterministic demo seed script + simulator, frontend <-> backend + SSE integration.
6. **Phase 10** Run all tests/lint/type checks, Docker from clean, README (23 sections) and
   `docs/{ARCHITECTURE,API,RISK_MODEL,DATA_SOURCES,DEPLOYMENT}.md`.

## Key design decisions (details in design.md)
- Modular monolith; background work as asyncio tasks; no Celery.
- Missing data is excluded and weights rescaled, never scored as 0. Confidence = coverage x freshness.
- No current rainfall/water reading => score capped at 49 and flagged `NO_LIVE_DATA`.
- Unverified complaints count 25% and are capped. Weights must total exactly 100 (API-level check).
- Tests use a separate database `flood_test`; production schema comes from Alembic only.
- SSE will use a fetch stream with Bearer token (EventSource cannot send headers).

## How to restart the environment (Windows PowerShell)
```powershell
cd D:\urban-flood-intelligence
docker compose up -d db redis          # PostGIS on host port 5433, Redis on 6380
cd backend
.\.venv\Scripts\Activate.ps1           # Python 3.12 venv (made with uv)
python -m alembic upgrade head         # only needed on a fresh database
python -m pytest -q                    # expect: 95 passed
python -m ruff check app tests         # expect: All checks passed
```
If `.venv` is missing: `uv venv --python 3.12 .venv` then
`uv pip install -r requirements.txt --python .venv\Scripts\python.exe`.
If `.env` is missing: copy `.env.example` to `.env` and replace the two placeholder secrets
(`POSTGRES_PASSWORD`, `JWT_SECRET`) with random values. `.env` is git-ignored on purpose.
To cool the laptop: `docker compose stop` (data is kept in Docker volumes).

## Gotchas learned
- Alembic autogenerate must ignore PostGIS "tiger" tables (see `migrations/env.py` `include_object`).
- GeoAlchemy2 already creates spatial indexes; do not add them again in migrations.
- H3 uses (lat, lon); GeoJSON/Shapely use (lon, lat).
- Starlette's `HTTPException` is the class that must be handled for 404s.
- Use the edit tool, not PowerShell string replace, for code containing `\n`.
