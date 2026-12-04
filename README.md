# Urban Flood Intelligence (PS08)

An AI-assisted, bilingual (English / Marathi) **urban flood risk** web application for Indian
cities. It splits a city into hexagonal cells, scores each cell from 0 to 100 with an explainable
weighted formula, raises alerts for people to act on, and keeps working when the database is down.

> **This is decision support, not a forecast.** Scores come from a configurable *baseline formula*.
> They are not a scientifically validated flood prediction and not an official warning.
> **All bundled geography and data are synthetic (made up).** No real government API is connected.

![Overview](docs/images/overview.png)

## Contents
1. [What it does](#1-what-it-does)
2. [Screenshots](#2-screenshots)
3. [Quick start with Docker](#3-quick-start-with-docker)
4. [Take the tour (demo)](#4-take-the-tour-demo)
5. [Architecture in one picture](#5-architecture-in-one-picture)
6. [Technology](#6-technology)
7. [Repository layout](#7-repository-layout)
8. [Running without Docker (development)](#8-running-without-docker-development)
9. [Configuration](#9-configuration)
10. [Database and migrations](#10-database-and-migrations)
11. [How data gets in](#11-how-data-gets-in)
12. [How the risk score works](#12-how-the-risk-score-works)
13. [Alerts](#13-alerts)
14. [Working offline (the spool)](#14-working-offline-the-spool)
15. [Live updates](#15-live-updates)
16. [The API](#16-the-api)
17. [Security](#17-security)
18. [Two languages, themes and accessibility](#18-two-languages-themes-and-accessibility)
19. [Demo mode and the simulator](#19-demo-mode-and-the-simulator)
20. [Tests and quality checks](#20-tests-and-quality-checks)
21. [Known limitations](#21-known-limitations)
22. [Troubleshooting](#22-troubleshooting)
23. [More documentation, licence](#23-more-documentation-licence)

---

## 1. What it does
- **Scores every cell of a city** (H3 hexagons) from six kinds of information: rainfall, river or sea
  water level, ground elevation, drainage condition, past floods and citizen complaints.
- **Explains each score** in English and Marathi: which factors added how many points, which data is
  missing or old.
- **Never treats missing data as "safe".** Missing factors are left out and the rest re-scaled; the
  cell gets a lower *confidence* and a visible **Low confidence** badge.
- **Raises alerts** (Active, Acknowledged, Resolved) with notes and a full history.
- **Keeps records safe** in a local queue if the database is down, then stores each exactly once.
- **Shows it all** in a dashboard: overview, map, alerts, analytics, model settings, data sources.
- **Pushes live updates** to open browsers, so the map changes without a reload.

## 2. Screenshots
| | |
|---|---|
| ![Map](docs/images/map.png) Map with cell details | ![Alerts](docs/images/alerts.png) Alert with history |
| ![Model](docs/images/model.png) Model settings (weights must total 100) | ![Marathi](docs/images/overview-marathi.png) Marathi, dark theme |

## 3. Quick start with Docker
You need Docker Desktop (Compose v2). From the repository folder:

```powershell
copy .env.example .env
# Open .env and replace the two placeholders with long random values:
#   POSTGRES_PASSWORD, JWT_SECRET   (python -c "import secrets; print(secrets.token_urlsafe(48))")
# Also set DATABASE_URL's password to the same POSTGRES_PASSWORD (used only outside Docker).

docker compose up -d --build        # PostGIS, Redis, backend (runs migrations), frontend
docker compose exec backend python -m app.cli seed-dev-admin    # prints a generated admin password
docker compose exec backend python -m app.cli seed-demo         # loads the synthetic demo scenario
```

| What | Where |
|---|---|
| Dashboard | http://localhost:5173 |
| API + interactive docs | http://localhost:8000/docs (this computer only) |
| PostgreSQL (host port) | `localhost:5433` (this computer only) |
| Redis (host port) | `localhost:6380` (this computer only) |

Sign in as `admin@example.com` with the password printed by `seed-dev-admin` (or pass
`--password` to choose your own). Stop with `docker compose stop`; delete all data with
`docker compose down -v`.

## 4. Take the tour (demo)
1. **Overview**: the city at a glance. Read the blue *Quick guide* box (or open **Guide** in the menu).
2. Press **Load demo data** (Demo tools box, bottom of Overview). 58 cells get scores in all four
   categories.
3. **Map**: click a red cell to see *why* it has its score.
4. **Alerts**: open an alert, **Acknowledge**, add a note, then **Resolve** (asks for confirmation).
5. **Model settings**: change a weight. The total must be exactly 100. Saving creates a new version.
6. Back on **Overview**, press **Start storm simulator** and switch to the **Map** to watch cells
   change as a made-up storm builds and passes.
7. Switch **Language** to मराठी and **Theme** to Light. Both are remembered.

## 5. Architecture in one picture
```mermaid
flowchart LR
  subgraph Browser
    UI[React dashboard]
  end
  subgraph Docker
    NG[nginx :5173] -->|/api| API[FastAPI :8000]
    API --> DB[(PostgreSQL + PostGIS)]
    API --> SP[(SQLite spool file)]
    API -.health check.-> RD[(Redis)]
    API --> BUS[Event bus]
  end
  UI --> NG
  BUS -- SSE --> UI
  SRC[Data sources / POST / CSV / simulator] --> API
```
More in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## 6. Technology
**Backend:** Python 3.12, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic, PostGIS, H3, Shapely,
Argon2, PyJWT, Redis client, SQLite (stdlib) for the spool. **Frontend:** React 19, TypeScript,
Vite, Tailwind CSS 4, React Router, TanStack Query, Leaflet, Recharts, i18next. **Tooling:** pytest,
ruff, mypy, Vitest, Testing Library, ESLint. **Runtime:** Docker Compose, nginx.

## 7. Repository layout
```
backend/app/
  api/v1/        HTTP routers (auth, risk, alerts, config, ingestion, offline, demo, ...)
  alerts/        alert rules, state machine, history
  demo/          synthetic scenario, seed, storm simulator
  geospatial/    city config, H3 grid, point-to-cell mapping
  ingestion/     validation, de-duplication, CSV import, providers
  models/        SQLAlchemy tables (20)
  offline/       SQLite spool and its worker
  realtime/      in-process event bus (SSE)
  risk_engine/   factors, weighted model, confidence, explanations
  security/      passwords, tokens, role checks, users
backend/migrations/   Alembic
frontend/src/    pages, components, hooks, i18n (en.json, mr.json), tests
data/sample/     synthetic Mumbai demo city (boundary + one river gauge)
docs/            architecture, API, risk model, data sources, deployment, progress notes
.kiro/specs/     requirements, design, task list
```

## 8. Running without Docker (development)
```powershell
docker compose up -d db redis                       # only the databases
cd backend
uv venv --python 3.12 .venv
uv pip install -r requirements.txt --python .venv\Scripts\python.exe
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload     # API on :8000

cd ..\frontend
npm install
npm run dev                                          # http://localhost:5173, proxies /api to :8000
```
Dev ports differ from the container ports on purpose: PostgreSQL is on **5433** and Redis on **6380**
so they do not clash with local installs.

## 9. Configuration
Everything comes from environment variables (see `.env.example`). Secrets are never in code.

| Variable | Meaning | Default |
|---|---|---|
| `APP_ENV` | `development`, `production` or `test` | `development` |
| `APP_MODE` | `demo` (synthetic data and simulator allowed) or `production` | `demo` |
| `JWT_SECRET` | Signing key, at least 32 characters. **Required.** | none |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | Token lifetimes | 15 / 7 |
| `DATABASE_URL`, `REDIS_URL` | Connection strings | local dev ports |
| `SPOOL_PATH` | Offline buffer file | `./spool/spool.sqlite3` |
| `CITY_CONFIG_PATH` | City JSON (boundary, H3 resolution, gauges) | Mumbai demo |
| `CORS_ORIGINS` | Allowed browser origins | `http://localhost:5173` |
| `RATE_LIMIT_PER_MINUTE`, `LOGIN_RATE_LIMIT_PER_MINUTE` | Request limits per client | 120 / 10 |
| `ALLOW_SELF_REGISTRATION` | Anyone may create a VIEWER account (never in production) | `false` |

`APP_ENV=production` together with `APP_MODE=demo` is refused at start-up.

## 10. Database and migrations
PostgreSQL with PostGIS. The schema comes **only** from Alembic (`backend/migrations`); the Docker
backend runs `alembic upgrade head` on every start (with retries, so a brand-new database volume
works). Tests use a separate `flood_test` database and never touch your data.

## 11. How data gets in
Six categories: rainfall, water level, elevation, drainage, historical flood, citizen complaint.
Ways in: `POST /api/v1/ingestion/{category}` (goes to the spool, returns 202), CSV upload, provider
adapters, and the demo simulator. Every record is validated, de-duplicated, and either stored or kept
as `REJECTED` with the reason. Details and field lists: [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md).

## 12. How the risk score works
`score = Σ (factor score × weight)` with default weights rainfall 30, water level 20, elevation 15,
drainage 15, past floods 15, complaints 5. Default categories: Low 0–24, Moderate 25–49, High 50–74,
Critical 75–100. Missing factors are dropped and the weights rescaled; without a *live* reading
(rainfall or water level) a score is capped at 49. **Confidence** = how much of the weight is
available × how fresh it is; below 50 the cell is flagged **Low confidence**. Weights, thresholds and
parameters are versioned, so every stored score points at the exact settings that produced it.
Full explanation and the rules that tests enforce: [`docs/RISK_MODEL.md`](docs/RISK_MODEL.md).

## 13. Alerts
An alert is raised when a cell reaches the alert category (default High) or its score rises by the
configured amount (default 15) since its last alert. Only one open alert per cell exists (also enforced
by a database index). Allowed moves: Active → Acknowledged → Resolved. If conditions improve, the
alert stays open and shows **Condition eased** until a person resolves it. Every move is stored in
`alert_history` with who did it and an optional note.

## 14. Working offline (the spool)
Incoming records are written to a local SQLite file first and acknowledged with HTTP 202. A worker
then stores them in PostgreSQL. If PostgreSQL is down, records wait and are retried with growing,
jittered delays (capped); a repeated record never double-counts. Outages never move a record to the
dead-letter state; only genuine processing errors do, after 8 attempts, and an operator can retry
them. After a restart, unfinished records are picked up again.

## 15. Live updates
`GET /api/v1/stream/risk` is a Server-Sent Events stream (`risk_update`, `category_change`, `alert`,
`source_health`, `heartbeat`, `resync`). Clients that reconnect send `Last-Event-ID` and receive what
they missed. The dashboard patches or refreshes only the affected data.

## 16. The API
All endpoints live under `/api/v1`, with OpenAPI docs at `/docs`. Lists support `page`, `page_size`
and `sort`. Success responses use `{data, meta?, disclaimer}`; errors use
`{error: {code, message, details, request_id}}`. See [`docs/API.md`](docs/API.md).

## 17. Security
Argon2id password hashing; short-lived JWT access tokens and rotating, revocable refresh tokens (a
replayed old token revokes the whole family); three roles (Viewer, Operator, Admin) enforced in the
backend; login rate limiting; an audit log for logins, user and config changes, alert moves, CSV
imports and recalculations; secrets only from the environment and redacted from logs. The dev-admin
command refuses to run in production. See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for a hardening
checklist.

## 18. Two languages, themes and accessibility
Every screen text exists in English and Marathi, and a test fails if the two files differ. The
language and theme (dark by default, light or system optional) are remembered. Category colours are
always paired with a word and a shape; the app has a skip link, keyboard-reachable controls and a plain-language
**Guide** page.

## 19. Demo mode and the simulator
With `APP_MODE=demo`, admins can load a deterministic synthetic scenario (`python -m app.cli seed-demo`
or the button) and run a storm simulator that feeds made-up readings through the normal pipeline.
Everything is labelled **DEMO** or **SIMULATED** and a banner says so. Both are blocked in production.

## 20. Tests and quality checks
| Check | Command (folder) | Result at last run |
|---|---|---|
| Backend tests | `python -m pytest -q` (`backend`) | 232 passed |
| Lint | `python -m ruff check app tests` (`backend`) | clean |
| Types | `python -m mypy app` (`backend`) | no issues in 77 files |
| Frontend tests | `npm test` (`frontend`) | 87 passed |
| Types + lint + build | `npx tsc -b`, `npm run lint`, `npm run build` (`frontend`) | clean |

The backend tests need the database (`docker compose up -d db redis`); without it they are skipped
visibly, never reported as passed. A real-browser walkthrough (login, alert workflow, model save,
viewer role, language and theme, backend-down screens) passed 24 of 24 checks.

## 21. Known limitations
Be aware of these before relying on the tool:
- **The score is a baseline formula**, not calibrated against real floods.
- **One data type can dominate.** A single high water-level reading can make nearby cells Critical
  (with Low confidence shown). No guard against that exists yet.
- **No data vs. no history:** once any historical-flood data exists, a cell with no live readings is
  scored from "no past floods, no complaints" (Low, Low confidence) rather than shown as *No data*.
- **Redis is only a health check today.** The rate limiter and the event replay buffer live in the
  API process, so run **one** API worker. Moving them to Redis is planned.
- **Alert reason texts** (for example "Category HIGH reached alert level HIGH") are English only.
- **The mock provider polling loop exists but is not started** by the app; the demo uses the simulator.
- **UI components are hand-written** with Tailwind, not generated with the shadcn/ui tool.
- **Map tiles need internet** (OpenStreetMap).
- **The refresh token is kept in browser storage**; the app renders no untrusted HTML and tokens rotate.
- Out of scope: real IMD/BMC data, trained ML models, SMS or push notifications, several cities in one
  deployment.

## 22. Troubleshooting
| Symptom | Fix |
|---|---|
| `docker compose up` says `POSTGRES_PASSWORD` is not set | Create `.env` from `.env.example` and set the two secrets. |
| Backend exits at start with "JWT_SECRET must be set" | Use a secret of at least 32 characters. |
| Page says "Cannot reach the server" | The backend is down or restarting. Check `docker compose ps`, then press **Try again**. |
| Overview says "No data" everywhere | Load demo data (admin) or send observations; see section 4. |
| Map is grey | Tiles load from the internet. Cells still draw without them. |
| Backend tests are skipped | Start the database: `docker compose up -d db redis`. |
| Windows: port 5433 or 6380 busy | Change `DB_HOST_PORT` / `REDIS_HOST_PORT` in `.env`. |

## 23. More documentation, licence
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/API.md`](docs/API.md) ·
[`docs/RISK_MODEL.md`](docs/RISK_MODEL.md) · [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) ·
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) · [`docs/PROGRESS.md`](docs/PROGRESS.md) (build log) ·
specs in `.kiro/specs/urban-flood-risk/`. See [`LICENSE`](LICENSE).
