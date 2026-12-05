# Urban Flood Intelligence (PS08)

A bilingual (English / Marathi) web application that scores **urban flood risk** for each hexagonal
cell of a city, explains every score, raises alerts, and keeps accepting data when the database is down.

> **Decision support, not a forecast.** Scores come from a configurable weighted formula. They are not a
> validated flood prediction and not an official warning. **All bundled geography and data are
> synthetic.** No real government data source is connected.

![Overview](docs/images/overview.png)

## Contents
1. [Problem statement](#1-problem-statement)
2. [Key features](#2-key-features-implemented)
3. [Technology stack](#3-technology-stack)
4. [Architecture overview](#4-architecture-overview)
5. [Screenshots](#5-screenshots)
6. [Installation and setup](#6-installation-and-setup)
7. [API documentation](#7-api-documentation)
8. [Risk calculation overview](#8-risk-calculation-overview)
9. [Demo data disclaimer](#9-demo-data-disclaimer)
10. [Tests](#10-tests)
11. [Known limitations](#11-known-limitations)
12. [Future improvements (planned, not implemented)](#12-future-improvements-planned-not-implemented)
13. [Repository layout](#13-repository-layout)
14. [License](#14-license)

## 1. Problem statement
Urban flooding depends on several signals at once (rain, water level, terrain, drainage, flood history,
citizen reports), and these often arrive late, incomplete or from different places. This project
combines them into one explainable, per-area risk score so that an operator can see where attention is
needed and why, and can tell when a score rests on weak or missing data.

## 2. Key features (implemented)
- **Per-cell scoring** (H3 hexagons, 0 to 100) from six inputs: rainfall, water level, elevation,
  drainage, past floods, citizen complaints.
- **Explanations** in English and Marathi: which factors added how many points, and which data is
  missing or old.
- **Missing data is never treated as "safe."** Missing factors are left out, the rest are re-scaled,
  and the cell gets a lower confidence and a **Low confidence** badge.
- **Alerts** with Active, Acknowledged and Resolved states, notes, and a full history.
- **Offline spool.** Incoming records are written to a local SQLite queue first and stored in PostgreSQL
  by a worker, with retries, so records survive a database outage and are not stored twice.
- **Live updates** to open browsers over Server-Sent Events.
- **Dashboard** with overview, map, alerts, analytics, model settings, data sources and a guide page.
- **Security basics:** Argon2id passwords, JWT access tokens with rotating refresh tokens, three roles
  (Viewer, Operator, Admin), login rate limiting, audit log.
- **Demo mode** with a synthetic scenario and a storm simulator (blocked in production mode).

## 3. Technology stack
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2 (async) with asyncpg, Alembic, PostgreSQL + PostGIS,
  H3, Shapely, Argon2, PyJWT, Redis client (health check only), SQLite (spool).
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS 4, React Router, TanStack Query, Leaflet,
  Recharts, i18next.
- **Tooling:** pytest, ruff, mypy, Vitest, Testing Library, ESLint, Docker Compose, nginx.

## 4. Architecture overview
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
  SRC[POST / CSV / simulator] --> API
```
The backend is a single FastAPI process (modular monolith) with background tasks for the spool worker
and score recalculation. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## 5. Screenshots
Taken from the running application with the synthetic demo data.

| | |
|---|---|
| ![Map](docs/images/map.png) Map with cell details | ![Alerts](docs/images/alerts.png) Alert with history |
| ![Model](docs/images/model.png) Model settings | ![Marathi](docs/images/overview-marathi.png) Marathi, dark theme |

## 6. Installation and setup
**With Docker** (Docker Desktop with Compose v2):
```powershell
copy .env.example .env
# Edit .env: set POSTGRES_PASSWORD and JWT_SECRET to long random values, and use the same
# password in DATABASE_URL. Generate one with:
#   python -c "import secrets; print(secrets.token_urlsafe(48))"

docker compose up -d --build        # PostGIS, Redis, backend (runs migrations), frontend
docker compose exec backend python -m app.cli seed-dev-admin    # prints a generated admin password
docker compose exec backend python -m app.cli seed-demo         # loads the synthetic demo scenario
```

| What | Where |
|---|---|
| Dashboard | http://localhost:5173 |
| API and interactive docs | http://localhost:8000/docs (this computer only) |
| PostgreSQL / Redis | `localhost:5433` / `localhost:6380` (this computer only) |

Sign in as `admin@example.com` with the printed password (or pass `--password` to choose one).
`docker compose stop` stops the stack and keeps data. `docker compose down -v` deletes all data.

**Without Docker (development):**
```powershell
docker compose up -d db redis
cd backend
uv venv --python 3.12 .venv
uv pip install -r requirements.txt --python .venv\Scripts\python.exe
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload     # API on :8000

cd ..\frontend
npm install
npm run dev                                                      # http://localhost:5173, proxies /api
```

**Configuration** is read from environment variables (see `.env.example`). The main ones:

| Variable | Meaning | Default |
|---|---|---|
| `APP_ENV` | `development`, `production` or `test` | `development` |
| `APP_MODE` | `demo` (synthetic data and simulator allowed) or `production` | `demo` |
| `JWT_SECRET` | Signing key, at least 32 characters. **Required.** | none |
| `DATABASE_URL`, `REDIS_URL` | Connection strings | local dev ports |
| `SPOOL_PATH` | Offline buffer file | `./spool/spool.sqlite3` |
| `CITY_CONFIG_PATH` | City JSON (boundary, H3 resolution, gauges) | Mumbai demo city |
| `CORS_ORIGINS` | Allowed browser origins | `http://localhost:5173` |
| `ALLOW_SELF_REGISTRATION` | Anyone may create a Viewer account (ignored in production) | `false` |

`APP_ENV=production` together with `APP_MODE=demo` is refused at start-up. The database schema comes
only from Alembic (`backend/migrations`), which the Docker backend runs on every start. Deployment and
hardening notes: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

## 7. API documentation
All endpoints are under `/api/v1`, with interactive OpenAPI docs at `/docs` when the backend runs.
Lists support `page`, `page_size` and `sort`. Successful responses use `{data, meta?, disclaimer}`;
errors use `{error: {code, message, details, request_id}}`. Endpoint reference:
[`docs/API.md`](docs/API.md). Input field lists: [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md).

## 8. Risk calculation overview
This is a **weighted formula, not a machine-learning model**: `score = sum(factor score x weight)`.

- Default weights: rainfall 30, water level 20, elevation 15, drainage 15, past floods 15, complaints 5.
- Default categories: Low 0-24, Moderate 25-49, High 50-74, Critical 75-100.
- Missing factors are dropped and the remaining weights are rescaled.
- Without a *live* reading (rainfall or water level), a score is capped at 49. A score based on a
  single data type is capped at 49 as well.
- **Confidence** is how much of the weight is available multiplied by how fresh the data is. Below 50,
  the cell is flagged **Low confidence**.
- Weights, thresholds and parameters are versioned, so each stored score refers to the settings that
  produced it.
- An alert is raised when a cell reaches the alert category (default High) or its score rises by the
  configured amount (default 15) since its last alert. Only one open alert exists per cell. A cell
  with Low confidence does not open a new alert, unless current rainfall and water-level readings
  both reach the alert level (the alert is then marked Low confidence and says why).

Full description: [`docs/RISK_MODEL.md`](docs/RISK_MODEL.md).

## 9. Demo data disclaimer
Everything in `data/sample/` and everything loaded by `seed-demo` or the storm simulator is **made up**.
It does not describe real rainfall, rivers, floods or locations' actual risk. In demo mode the
interface shows a **DEMO / SIMULATED** banner. Do not use it for real decisions.

## 10. Tests
| Check | Command (folder) |
|---|---|
| Backend tests | `python -m pytest -q` (`backend`) |
| Backend lint and types | `python -m ruff check app tests`, `python -m mypy app` (`backend`) |
| Frontend tests | `npm test` (`frontend`) |
| Frontend types, lint, build | `npx tsc -b`, `npm run lint`, `npm run build` (`frontend`) |

Backend tests need the database (`docker compose up -d db redis`) and use a separate `flood_test`
database; without it they are skipped, not passed.

**Latest verified results (2026-12-06).** Only the groups listed here were run in the latest
verification. The rest of the backend test suite was not re-run, so no result is claimed for it.

| Area | Result |
|---|---|
| Frontend tests | 87 passed |
| Frontend type check (`tsc -b`), lint, production build | passed |
| Backend realtime tests (`test_realtime.py`) | 16 passed |
| Backend health tests (`test_health.py`) | 4 passed |
| Backend authentication tests (`test_api_auth.py`) | 20 passed |
| Backend tests without a database (risk engine, geospatial, ingestion validation) | 98 passed |
| Ruff, mypy | clean |
| Docker | Compose configuration valid; both images built |
| Local Docker/nginx stack | migrations, readiness, login, dashboard, map and live-update (SSE) heartbeat verified |

## 11. Known limitations
- The score is a baseline formula, not calibrated against real floods.
- **Sparse data limits scores and alerts.** A cell with low confidence raises no new alert until more
  data arrives or the threshold is lowered, except when current rainfall and water level both reach the
  alert level.
- Once any historical-flood data exists, a cell with no live readings is scored from "no past floods,
  no complaints" (Low, Low confidence) instead of being shown as *No data*.
- Redis is only used for a health check. The rate limiter and the live-update replay buffer are in
  memory, so run **one** API worker.
- Alert reason texts and history notes come from the backend in English only.
- A provider polling loop exists and is tested, but the app does not start it. The demo uses the simulator.
- UI components are hand-written with Tailwind, not generated with shadcn/ui.
- Map tiles need internet access (OpenStreetMap).
- The refresh token is kept in browser storage.
- Charts are checked visually only, with no unit tests.
- Out of scope: real IMD/BMC data, trained ML models, SMS or push notifications, several cities in one
  deployment.

## 12. Future improvements (planned, not implemented)
- Store alert reason codes and translate them in the UI.
- Move the rate limiter and event replay buffer to Redis so several API workers can run.
- Connect real data providers and calibrate the weights with domain experts.

## 13. Repository layout
```
backend/      FastAPI app (app/), Alembic migrations, tests, Dockerfile
frontend/     React dashboard (src/), nginx config, Dockerfile
data/sample/  Synthetic Mumbai demo city
docs/         ARCHITECTURE, API, RISK_MODEL, DATA_SOURCES, DEPLOYMENT, images/
docker-compose.yml, .env.example
```

## 14. License
The original code and documentation in this repository are released under the [MIT License](LICENSE).

Third-party packages keep their own licenses. Most are permissive (MIT, BSD, ISC, Apache-2.0). Note that
`react-leaflet` and `@react-leaflet/core` (runtime frontend dependencies) are under the
[Hippocratic License 2.1](https://firstdonoharm.dev/version/2/1/license/), which adds ethical-use
conditions. Review it before redistributing the built frontend. Map tiles come from OpenStreetMap
(see its [attribution and usage policy](https://www.openstreetmap.org/copyright)).
