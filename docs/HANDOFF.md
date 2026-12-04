# HANDOFF: read this first when you resume

Last updated: 2026-12-05. Project: **Urban Flood Intelligence (PS08)**, repo `D:\urban-flood-intelligence`,
GitHub `musaddiq786/urban-flood-intelligence`, branch `main`.
Specs: `.kiro/specs/urban-flood-risk/` (requirements, design, tasks). Longer build log: `docs/PROGRESS.md`.

The app: bilingual (English/Marathi) flood-risk dashboard. FastAPI + PostGIS + H3 backend scores each
hexagonal cell 0 to 100 with an explainable weighted formula, raises alerts, buffers incoming data in a
SQLite spool when the database is down, pushes live updates over SSE. React/TypeScript dashboard.
**All demo data is synthetic. Scores are decision support, not official warnings.**

---

## 1. Where things stand

| Phase | Status |
|---|---|
| 1 Specs | done |
| 2 Foundation + Docker | done (verified from an empty Docker volume) |
| 3 Database + geo | done |
| 4 Ingestion | done |
| 5 Risk engine | done |
| 6 Alerts + offline spool | done |
| 7 Security + API (Argon2, JWT, RBAC, rate limit, audit, SSE, metrics) | done |
| 8 Frontend (8 pages, EN/MR, themes, tests) | done |
| 9 Demo seed + simulator + live updates + browser walkthrough | done (24 of 24 browser checks passed) |
| 10 Verification + docs | **almost done, see section 2** |

Last full results (before the final small edits): backend `pytest` **232 passed**, `ruff` clean,
`mypy` clean (77 files); frontend `vitest` **87 passed**, `tsc` clean, `eslint` clean, `npm run build` OK.

GitHub is up to date as of commit `7f0a940`, plus one later local commit that removed five empty folders
and added this file (push it if `git status` / `git log origin/main..` shows it is ahead).

---

## 2. What is left (in this order)

1. **Re-run the checks once** (they were skipped on purpose because the laptop was overheating).
   Edits made after the last full run: CSV complaint import fix, `docker-compose.yml` (ports bound to
   localhost, `FORWARDED_ALLOW_IPS`), Marathi digits in the UI, `/system/metrics`, readiness spool check.
   ```powershell
   cd D:\urban-flood-intelligence
   docker compose up -d db redis                 # needed for the backend tests
   cd backend
   .\.venv\Scripts\python.exe -m ruff check app tests
   .\.venv\Scripts\python.exe -m mypy app
   .\.venv\Scripts\python.exe -m pytest -q       # about 5 minutes, expect 232 passed + 1 harmless warning
   cd ..\frontend
   npx tsc -b ; npx eslint . ; npx vitest run    # expect 87 passed
   ```
   If something fails, fix it before anything else. A quicker first pass:
   `pytest tests/test_ingestion_validation.py tests/test_ingestion_db.py tests/test_health.py -q`.
2. **Definition-of-Done check (task 10.5)**: tick the remaining boxes in `.kiro/specs/urban-flood-risk/tasks.md`
   (Phase 10: 10.1 to 10.5) and add a requirement-by-requirement table (R1 to R13) with evidence to
   `docs/PROGRESS.md`. Use the gap list in section 3 for the honest "not met" rows.
3. **Commit and push** (`git add -A; git commit; git push origin main`).

Optional small things: update `docs/PROGRESS.md` "NOT DONE YET" (it still mentions Phase 9 leftovers that are
now finished); decide on the open design questions in section 4.

---

## 3. Known gaps against the original spec (be honest about these)

| Spec item | Reality |
|---|---|
| R10.3 rate limiting "Redis-backed" | In-memory (`core/ratelimit.py`). Redis is only used by `/health/ready`. Run **one** API worker. |
| R11.1 shadcn/ui | UI kit is hand-written with Tailwind (`frontend/src/components/ui/kit.tsx`). |
| R11.3 "every user-visible string bilingual" | Alert **reason texts and history notes** come from the backend in English only. |
| R2.3 "scheduled provider polling" | `ingestion/runner.py: provider_loop` exists and is tested, but the app starts no provider; the demo simulator replaces it. |
| Model: one gauge can dominate | Only a water-level reading can make ~19 neighbouring cells Critical (shown Low confidence). See `docs/RISK_MODEL.md` section 9. |
| Model: "no history" counts as data | After any flood archive is loaded, cells without live readings score Low (Low confidence) instead of NO_DATA. |
| Alert design doc says ACTIVE to RESOLVED allowed | Requirements say only ACTIVE to ACKNOWLEDGED to RESOLVED; code follows the requirements. |
| Tests | Charts (Recharts) are checked visually only, no unit tests. An asyncpg `RuntimeWarning` appears intermittently at test teardown (harmless). |

---

## 4. Open decisions for the owner

1. **Single-factor guard:** cap the score (or suppress alerts) when only one data factor is present?
   Proposed: cap at 49 unless at least two factors have data. Not implemented.
2. **Translate alert reason texts:** store a reason code in the database and translate in the UI. Not done.
3. **Move the rate limiter and event replay buffer to Redis** (needed before running more than one worker).

---

## 5. How to run it (cheat sheet, Windows PowerShell)

```powershell
cd D:\urban-flood-intelligence
docker compose up -d --build        # db, redis, backend (runs migrations), frontend
# first time on a new database only:
docker compose exec backend python -m app.cli seed-dev-admin --password "demo-admin-2026"
docker compose exec backend python -m app.cli seed-demo
```
- Dashboard: http://localhost:5173, login `admin@example.com` / `demo-admin-2026` (**development only**)
- API docs: http://localhost:8000/docs
- Stop to cool the laptop (data is kept): `docker compose stop`. Wipe everything: `docker compose down -v`.
- `.env` exists locally (git-ignored). If missing: copy `.env.example`, set `POSTGRES_PASSWORD` and `JWT_SECRET`.
- Backend venv: `backend\.venv` (Python 3.12 via `uv`). Frontend: `npm install` in `frontend`.
- Backend tests use a separate `flood_test` database and need `docker compose up -d db redis`.

**Current local state when this file was written:** containers were stopped with `docker compose stop`;
the dev database holds synthetic demo data and the admin above.

---

## 6. Map of the code

```
backend/app/
  api/v1/        routers: auth users dashboard grids risk ingestion alerts config system offline stream demo health
  alerts/        rules.py (pure) + service.py
  demo/          scenario.py, seed.py, simulator.py
  geospatial/    city.py, grid.py, service.py
  ingestion/     payloads.py, validation.py, service.py, csv_import.py, providers.py, runner.py, source_names.py
  offline/       spool.py (SQLite), worker.py
  realtime/      bus.py (event bus + SSE framing)
  risk_engine/   factors.py, model.py, config.py, explain.py, orchestrator.py
  security/      passwords.py, tokens.py, deps.py, users.py
  services/      risk_pipeline.py, audit.py, sources.py
  runtime.py     singletons + background loops (spool worker, recalculation, simulator)
  cli.py         seed-roles, seed-dev-admin, seed-demo
backend/tests/   232 tests (conftest.py has the `api`, `sessions`, `grid`, `make_user` fixtures)
frontend/src/    pages/ components/ hooks/ (queries.ts, useRiskStream.ts) auth/ services/api.ts i18n/ test/
docs/            ARCHITECTURE API RISK_MODEL DATA_SOURCES DEPLOYMENT PROGRESS HANDOFF + images/
```

---

## 7. Lessons and gotchas (save yourself time)

- **File tool:** the write tool sometimes fails with "missing field `path`". Retry that single call with the
  path; do not batch several large file creations in one step.
- **PowerShell edits:** do not use `.Replace` with `\n` inside single quotes for multi-line code (it inserts
  a literal backslash-n). Use the edit tool for code.
- **Emails:** `.local` and `.test` addresses fail email validation (use `@example.com`).
- **Browser tests:** the SSE stream never ends, so wait for `domcontentloaded`, not `networkidle`.
- **Tests and the global DB engine:** API tests override the session maker (`override_sessionmaker`) because
  each test has its own event loop.
- **Compose:** the PostGIS health check uses TCP (`pg_isready -h 127.0.0.1`) and the backend entrypoint retries
  migrations; both were needed for a brand-new volume.
- **Reload bug fixed:** the live-update stream is closed on `pagehide`; otherwise 6 reloads exhausted the
  browser's connections to the host.
- **Test data in the dev DB:** `TRUNCATE alert_history, alerts, risk_scores, ingestion_events, citizen_complaints,
  drainage_observations, elevation_observations, historical_flood_events, rainfall_observations,
  water_level_observations, data_sources RESTART IDENTITY CASCADE;` clears demo data but keeps grid and users.
- Browser test scripts (Puppeteer + Edge) lived outside the repo in `C:\Temp\e2e` and may be gone; they are not needed.

---

## 8. Ground rules the project follows

- Missing data is never treated as "safe". Demo data is always labelled DEMO/SIMULATED.
- Claim completion only with command output as evidence (R13.2).
- Do not push or delete things the owner did not ask for; ask before destructive actions.
