# Deployment guide

The repository ships a **Docker Compose stack for local and demo use**. This page explains how it is
put together, how to run it, and what to change before you expose anything beyond a trusted network.

> The bundled data is synthetic. Do not use the demo mode for real decisions.

## 1. What runs

| Service | Image | Listens | Published on the host |
|---|---|---|---|
| `db` | `postgis/postgis:16-3.4` | 5432 | `127.0.0.1:5433` (localhost only) |
| `redis` | `redis:7-alpine` | 6379 | `127.0.0.1:6380` (localhost only) |
| `backend` | built from `backend/Dockerfile` with the repo root as context (Python 3.12, runs as user 10001, includes `data/sample`) | 8000 | `127.0.0.1:8000` (localhost only) |
| `frontend` | built from `frontend/Dockerfile` (nginx unprivileged serving the built SPA) | 8080 | `0.0.0.0:5173` |

Only the frontend is reachable from other machines. The browser talks to nginx, and nginx forwards
`/api` to the backend inside the Docker network.

Volumes: `pgdata` (database) and `spool` (the offline buffer file `/data/spool/spool.sqlite3`).
**Back up both** if you care about queued records.

## 2. First run

```powershell
copy .env.example .env      # then edit: POSTGRES_PASSWORD, JWT_SECRET, DATABASE_URL password
docker compose up -d --build
docker compose exec backend python -m app.cli seed-dev-admin     # demo mode only
docker compose exec backend python -m app.cli seed-demo          # optional synthetic data
```

On start the backend container runs `alembic upgrade head` (retrying for up to a minute, because a
brand-new PostgreSQL volume restarts once while it initialises), then starts the API. If the migration
keeps failing the container exits instead of serving requests with the wrong schema.
This path was verified from a completely empty state (`docker compose down -v` then `up --build`).

Health: `GET /api/v1/health` (process) and `GET /api/v1/health/ready` (database, Redis, spool).
Both containers have Docker health checks; `docker compose ps` shows them.

## 3. Configuration

All settings are environment variables (the full table is in the README). Those that matter for
deployment:

| Variable | Notes |
|---|---|
| `JWT_SECRET` | At least 32 random characters. The app refuses to start without it. Change it to log everyone out. |
| `POSTGRES_PASSWORD` | Required by Compose. Put the same password in `DATABASE_URL` if you run the backend outside Docker. |
| `APP_ENV` / `APP_MODE` | `production` / `production` for a real deployment. `APP_ENV=production` with `APP_MODE=demo` is **refused at start-up**. |
| `CORS_ORIGINS` | Exact browser origins, comma separated. Not needed when everything goes through the nginx proxy (same origin). |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Session lifetimes. |
| `RATE_LIMIT_PER_MINUTE`, `LOGIN_RATE_LIMIT_PER_MINUTE` | Per client address. |
| `SPOOL_PATH` | Must be on a volume that survives restarts. (On the Render free tier it cannot; see section 8.) |
| `FORWARDED_ALLOW_IPS` | Compose sets `*` so the backend trusts the proxy's `X-Forwarded-For`. See the warning below. |
| `TRUSTED_PROXY_HOPS` | How many proxies in front of the API append to `X-Forwarded-For`. `0` (default) ignores the header in the app. `1` on Render: the client is the right-most entry, which Render's proxy added. |
| `VITE_API_BASE_URL` | Frontend **build-time** setting. Empty (default) = same origin, as with nginx or the Vite dev proxy. Set to the API origin (for example `https://flood-api.onrender.com`, no path) when the dashboard and API are on different origins; the build fails on a malformed value. |
| `FULL_RECALC_INTERVAL_SECONDS` | Periodic full recalculation (default 300). Each pass stores one score row per cell. |
| `ALLOW_SELF_REGISTRATION` | Keep `false`. It is ignored in production anyway. |
| `ENABLE_API_DOCS` | `/docs`, `/redoc` and `/openapi.json`. Unset means on, except when `APP_ENV=production`. |
| `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` | Creates the first administrator on start-up if no admin exists. Works in every mode. Remove the password afterwards. |
| `PORT` | Port the API listens on (default 8000). Platforms such as Render set it. |
| `DATABASE_URL` | `postgres://` and `postgresql://` URLs (as platforms hand them out) are converted to the asyncpg form, and `?sslmode=require` becomes `?ssl=require`. |

> **Forwarded headers.** Rate limits and the audit log use the client address. Behind a proxy that
> address comes from `X-Forwarded-For`, which anyone could forge **if they can reach the backend
> directly**. That is why Compose publishes port 8000 on `127.0.0.1` only. If you put the backend
> on a public interface, never set `FORWARDED_ALLOW_IPS=*`: either set it to your proxy's address,
> or leave it unset and use `TRUSTED_PROXY_HOPS` (the app then reads only the entries your proxies
> appended, counted from the right, and ignores anything the client put further left).

## 4. Production checklist

Do these before exposing the application to real users:

- [ ] `APP_ENV=production` and `APP_MODE=production`. Then demo data, the simulator and the
      dev-admin command are all blocked.
- [ ] Strong, unique `JWT_SECRET` and database password, kept in a secret store, not in git.
- [ ] Create the first administrator with `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD`
      (read once at start-up, only while no admin exists), or run
      `docker compose exec backend python -m app.cli bootstrap-admin --email you@example.com`
      and type the password when asked. Then remove the password variable and change the
      password in the app. `seed-dev-admin` still refuses to run in production.
- [ ] **TLS.** Put a TLS-terminating reverse proxy (or load balancer) in front of the frontend.
      The bundled nginx speaks plain HTTP. Tokens must not travel unencrypted.
- [ ] Do not publish the database, Redis or the backend port to the internet.
- [ ] **Run exactly one backend process.** The rate limiter and the live-update replay buffer live in
      memory, and the spool worker assumes a single writer. Scaling out needs those moved to Redis first
      (see "Known gaps" in `ARCHITECTURE.md`).
- [ ] Back up `pgdata` regularly (`pg_dump`) and keep the `spool` volume.
- [ ] Add `restart: unless-stopped` to the services so they come back after a reboot (not set by
      default, so a laptop does not start the stack on its own).
- [ ] Put a real city configuration in `CITY_CONFIG_PATH` and connect your own data providers.
      Remember the model is a baseline; have domain experts review the weights before anyone relies on it.
- [ ] Decide who may see what: viewers can see everything read-only; operators can change alerts and
      submit data; admins can change the model and manage users.
- [ ] Review the audit log (`GET /system/audit-logs`) and metrics (`GET /system/metrics`) regularly.
- [ ] Map tiles come from OpenStreetMap. For heavy use, run your own tile server or follow the OSM tile
      usage policy.

## 5. Operating it

| Task | Command |
|---|---|
| Status | `docker compose ps` |
| Logs (JSON, one line per event, secrets redacted) | `docker compose logs -f backend` |
| Stop, keep data | `docker compose stop` |
| Start again | `docker compose start` |
| Rebuild after a code change | `docker compose up -d --build` |
| Wipe everything (**deletes data**) | `docker compose down -v` |
| Run migrations by hand | `docker compose exec backend python -m alembic upgrade head` |
| Open a database shell | `docker compose exec db psql -U flood -d flood` |

**Upgrading.** Pull the new code, run `docker compose up -d --build`. Migrations are applied on start.
Take a `pg_dump` first; there are no automatic down-migrations in the start-up path.

**When PostgreSQL is down.** The API keeps accepting records (HTTP 202) and holds them in the spool;
pages that need the database show "Cannot reach the server" or a 503 error with a retry button. When the
database returns, the worker stores the records exactly once. Look at **Data sources, Offline buffer**
to watch the backlog drain. Records that fail for a real processing reason end up `DEAD` and can be
retried by an operator.

**After a restart.** Unfinished spool records are picked up again automatically.

## 6. Resource notes

- The backend is one Python process (about 150 to 250 MB). PostgreSQL with PostGIS is the biggest
  consumer. A laptop with 8 GB runs the whole stack comfortably.
- A full recalculation of 58 cells takes well under a second. Cost grows roughly with the number of
  cells, so a city of tens of thousands of cells needs profiling and batching first.
- Scores are stored for every calculation. Plan retention (for example delete scores older than N
  months) before running for a long time; no automatic cleanup exists yet.

## 7. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `POSTGRES_PASSWORD is not set` | `.env` missing or not filled in. |
| Backend restarts: "JWT_SECRET must be set" | Secret shorter than 32 characters. |
| Backend restarts: "APP_MODE=demo is not allowed when APP_ENV=production" | Set `APP_MODE=production`. |
| Backend log shows "Database not ready or migration failed; retrying" | Normal for the first seconds on a new volume. If it never stops, check `docker compose logs db`. |
| Login says "Too many attempts" | 10 logins per minute per client address. Wait a minute. |
| Page shows "Cannot reach the server" | Backend stopped or restarting. `docker compose ps`, then **Try again**. |
| Live indicator stays on "Reconnecting" | The stream is blocked (a proxy that buffers or times out SSE). Keep `proxy_buffering off` and a long read timeout for `/api/v1/stream/`. |
| Map is grey | Tiles load from the internet. Cells still draw. |
| Port already in use | Change `DB_HOST_PORT`, `REDIS_HOST_PORT`, `BACKEND_PORT` or `FRONTEND_PORT` in `.env`. |

## 8. Deploying on Render (free tier, demo)

> **Status: prepared, not deployed.** `render.yaml` has not been synced to Render and the Render CLI
> was not used to validate it. The pieces were verified locally (see "Verified locally" below).
> Run the checks at the end on the first deploy.

**Architecture and cost**

| Resource | Render type and plan | Cost |
|---|---|---|
| `flood-web` | Static site (CDN) built from `frontend/` | free |
| `flood-api` | Web service, Docker, plan `free`, one instance, **no disk** | free |
| `flood-db` | Render Postgres, plan `free`, PostgreSQL 16 (PostGIS available) | free |
| Redis / Key Value, private services, persistent disks | not used | none |

The browser loads the dashboard from `flood-web` and calls `flood-api` directly (cross-origin,
Bearer token, no cookies). `flood-api` reaches `flood-db` over Render's private network.

Expected monthly cost: **0**. One free web service running all month uses at most about 744 of the
750 free instance hours per workspace. **Do not add a payment method** if the bill must stay at 0:
without one, exceeding the included bandwidth or build minutes suspends services or pauses builds
instead of billing you. Do not create a second free web service in the same workspace, because the
hours are shared.

**Steps**
1. Push the repository to GitHub. In Render choose **New, Blueprint** and select the repository.
   Check that every resource shows a free plan.
2. When asked, enter `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` (at least 10 characters).
   Keep the password in the service's Environment tab: it recreates the admin after each monthly
   database reset. It is stored as a secret and never printed.
3. Check the two URLs Render assigned. If they are not exactly `https://flood-api.onrender.com`
   and `https://flood-web.onrender.com`, change these three values in `render.yaml` (or in the
   dashboard) and redeploy both services:
   - `flood-web`: `VITE_API_BASE_URL` (the API URL; build-time, so a rebuild is needed),
   - `flood-web`: `connect-src` in the `Content-Security-Policy` header (the API URL),
   - `flood-api`: `CORS_ORIGINS` (the dashboard URL).
4. Open the dashboard and sign in. The first request may take about a minute while the API wakes
   up. As admin, use **Load demo data** on the Overview page (there is no shell on the free tier,
   so `seed-demo` cannot be run from a console).
5. Change the admin password in the app if you like; the bootstrap step does nothing once an admin
   exists, so the stored secret is only used again after a database reset.

**Environment variables**

| Variable | Service | Value / source |
|---|---|---|
| `DATABASE_URL` | flood-api | linked from `flood-db` (internal connection string) |
| `JWT_SECRET` | flood-api | generated by Render (secret) |
| `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` | flood-api | entered by you at Blueprint creation (secret) |
| `APP_ENV`, `APP_MODE` | flood-api | `development` / `demo` (`production` refuses demo mode) |
| `REDIS_URL` | flood-api | empty: Redis disabled |
| `SPOOL_PATH` | flood-api | `/data/spool/spool.sqlite3`, on the **ephemeral** filesystem |
| `FULL_RECALC_INTERVAL_SECONDS` | flood-api | `1800` (instead of 300) to slow database growth |
| `TRUSTED_PROXY_HOPS` | flood-api | `1`; `FORWARDED_ALLOW_IPS` is deliberately unset |
| `CORS_ORIGINS` | flood-api | the dashboard URL |
| `ENABLE_API_DOCS` | flood-api | `false` |
| `VITE_API_BASE_URL`, `NODE_VERSION` | flood-web | the API URL (build fails if empty), Node 24 |

The static site has a rewrite from `/*` to `/index.html` for client-side routes (Render serves real
files first) and the same security headers as `frontend/security-headers.conf`, with the API
origin added to `connect-src`.

**Client addresses.** The API is public, so a client can send its own `X-Forwarded-For`. Render's
proxy appends the real address to the right of that header (it does not replace it). With
`TRUSTED_PROXY_HOPS=1` the app uses only that right-most entry, so a forged value cannot dodge the
login rate limit or appear in the audit log. uvicorn's own `--proxy-headers` handling stays off,
because `FORWARDED_ALLOW_IPS` is unset and Render's proxy does not connect from 127.0.0.1. If
Render ever adds a second proxy hop, the app would see a Render address for everyone (all users
share one rate-limit bucket), which is safe but coarse; check the address in
`GET /api/v1/system/audit-logs` after signing in.

**Free-tier limits and what they do to this app**

| Limit (Render documentation) | Effect |
|---|---|
| The API spins down after 15 minutes without inbound traffic; waking takes about a minute | First page load after a pause is slow and may hit the dashboard's request timeout once; reload. Background recalculation, source-health checks and the demo storm simulator stop while asleep (restart the simulator by hand). Readings age, so cells drift to Low confidence. Whether an open live-update stream counts as traffic is not verified. |
| The filesystem is ephemeral (lost on spin-down, restart and deploy) | See "Offline spool" below. |
| Render may restart free services at any time | Also resets the in-memory login/API rate limiter and the live-update replay buffer. Sessions survive (refresh tokens are in the database, `JWT_SECRET` is fixed). Open dashboards reconnect, receive `resync` and reload their data. |
| 0.1 CPU, 512 MB RAM | Fits in memory; start-up (migrations, grid sync), sign-in (Argon2id, 64 MB per hash) and recalculation are slow. |
| One instance, no shell, no one-off jobs, no pre-deploy command | Migrations and the admin bootstrap run in the container entrypoint on every start. Demo data is loaded from the UI. |
| Free Postgres: 1 GB, one per workspace, no backups, may restart for maintenance | Short database outages are buffered by the spool while the API stays up. Back up yourself (below). With `FULL_RECALC_INTERVAL_SECONDS=1800` there are 48 full passes a day; no automatic retention exists, so watch the size in the dashboard. |
| **Free Postgres expires 30 days after creation**, then is deleted after a 14-day grace period | All data is lost every month: users, alerts, history, settings versions. See "Monthly database recreation". |
| 750 free instance hours per workspace per month | One API all month fits (at most about 744 hours). If the hours run out, free services are suspended until the next month. |
| Included bandwidth and build minutes | Without a payment method: suspension or paused builds instead of charges. |

**Offline spool without a disk.** Incoming records are accepted (HTTP 202) into the SQLite spool
and written to PostgreSQL by the worker within seconds while the database is up. The file lives on
the ephemeral filesystem, so a restart, spin-down or redeploy deletes:
- records accepted but not yet written to PostgreSQL (normally a window of about 2 seconds; longer
  only while the database is unreachable),
- failed and dead-lettered records, and the spool history shown on the Data sources page.

Buffering still covers a database outage as long as the API process keeps running. The guarantee
"records survive a database outage" does **not** hold across an API restart on this tier.

**Monthly database recreation** (before day 30; note the creation date of `flood-db`)
1. Optional backup: in the `flood-db` dashboard temporarily add your IP to the access list, run
   `pg_dump --format=custom --no-owner "<External Database URL>" > flood.dump`, then remove the IP
   again. Restoring is only needed if you want the old data back.
2. Delete `flood-db` (only one free database is allowed per workspace), then create a new free
   Postgres named `flood-db` with PostgreSQL 16, database `flood`, user `flood` (a Blueprint sync
   should recreate it from `render.yaml`; not verified, so check the plan says free).
3. Make sure `flood-api`'s `DATABASE_URL` points to the new database (a Blueprint sync re-links
   it; otherwise paste the new **Internal** Database URL) and redeploy `flood-api`.
4. On start-up the entrypoint runs the migrations (including `CREATE EXTENSION postgis`) and
   recreates the admin from `BOOTSTRAP_ADMIN_*`. Sign in and use **Load demo data** again.
5. Optional restore instead of step 4's demo data:
   `pg_restore --no-owner --clean --if-exists -d "<External Database URL>" flood.dump`.

**Live updates after a restart.** Event ids include a per-process generation
(`<generation>-<sequence>`). A browser reconnecting with an id from before a restart gets a
`resync` (it reloads its data) and then all new events, instead of having them skipped.

**Local Docker / nginx is unchanged.** `docker compose up` still serves the dashboard and proxies
`/api` through nginx on one origin: `VITE_API_BASE_URL` stays empty, `TRUSTED_PROXY_HOPS` stays 0
and nginx plus `FORWARDED_ALLOW_IPS=*` provide the client address as before.

**Verified locally (2026-12-06)**: see section 9 for the test runs. In addition:
- A production build with `VITE_API_BASE_URL=https://flood-api-check.onrender.com/` contained that
  origin; a build with a path in the value failed with a clear message; the default build contained
  no `onrender.com` URL (same-origin).
- Both Docker images were rebuilt. The API container was run against an empty scratch database with
  a plain `postgresql://` URL (as Render hands it out, no `sslmode`). This exposed a start-up bug,
  now fixed: after dropping to uid 10001 the entrypoint kept `HOME=/root`, and asyncpg failed reading
  `~/.postgresql`. The entrypoint now sets `HOME=/home/app`.
- Local Docker/nginx path (API behind `flood-web-test`): migrations, admin bootstrap, login,
  dashboard (58 cells), SPA deep link, security headers, readiness (database `ok`, Redis
  `disabled`, spool `ok` without a volume) and the live-update stream all worked. Event ids had the
  new form; after restarting the API, reconnecting with the old id returned `resync` and then new
  events, and the old access token still worked.
- Render-like API (reached directly, `TRUSTED_PROXY_HOPS=1`, `FORWARDED_ALLOW_IPS` unset): the CORS
  preflight for the stream was allowed from `https://flood-web.onrender.com` and rejected from any
  other origin; logins with a different forged left part of `X-Forwarded-For` each time but the same
  right-most address hit the login limit on the 4th try (limit 3), while a different right-most
  address was not limited; `/docs` returned 404; the process ran as uid 10001.
- In the local nginx stack a forged `X-Forwarded-For` from the test machine still reaches the audit
  log, because the test client connects from Docker's private gateway, which nginx trusts. That is
  the unchanged Compose behaviour (port 5173 is published for local use only); it does not apply
  to the Render setup, which has no nginx.

**Not verified yet (check on the first deploy)**
- The Blueprint validates and syncs, and every resource shows a free plan.
- `CREATE EXTENSION postgis` succeeds as the free database's user (`/api/v1/health/ready` shows
  database `ok`, and the map loads).
- The static site's headers are applied and the dashboard works under the CSP (browser console).
- The live-update stream stays connected through Render's proxy (the dashboard shows "Live"), and
  whether that keeps the free service awake.
- Render adds exactly one `X-Forwarded-For` entry: sign in, then check that the audit log shows
  your own public address. Try a request with a forged `X-Forwarded-For` and confirm it is ignored.
- Spin-down and wake-up: after 15 idle minutes the first request wakes the API, migrations are a
  no-op and the bootstrap step is skipped.

## 9. Test status

All backend test files passed against PostgreSQL + PostGIS on 2026-12-06, run file by file to keep
the laptop cool (not as one combined run):

| File | Result |
|---|---|
| `test_alerts.py` | 34 passed |
| `test_api_access.py` | 27 passed |
| `test_api_auth.py` | 20 passed |
| `test_api_data.py` | 16 passed |
| `test_demo.py` | 21 passed |
| `test_deploy_config.py` | 27 passed |
| `test_health.py` | 4 passed |
| `test_ingestion_db.py` | 10 passed |
| `test_realtime.py` | 16 passed (re-run after the live-update restart fix) |
| `test_risk_orchestrator.py` | 6 passed |
| `test_seed.py` | 7 passed |
| `test_spool.py` | 16 passed |
| `test_clientip.py` (new: forwarded client address) | 19 passed |
| `test_render_blueprint.py` (new: `render.yaml` free plans and cross-origin settings, no database) | 5 passed |
| `test_risk_engine.py`, `test_geospatial.py`, `test_ingestion_validation.py` (no database) | 98 passed |

After the free-tier changes (forwarded client address, live-update ids, entrypoint `HOME`),
`test_realtime`, `test_clientip`, `test_render_blueprint`, `test_deploy_config`, `test_health`,
`test_api_auth`, `test_api_data` and the no-database files were run again and passed. The other
files were not re-run after these changes. Frontend: 100 tests (including the new
`apiBase.test.tsx`), `tsc -b`, lint and the production build pass.

Three tests had been written before the confidence gate (`RISK_MODEL.md`, section 9) and expected
alerts from low-confidence scores. Only their test data changed, not the application:
`test_alerts.py::test_alert_created_with_all_fields_and_history` now marks its score as corroborated
by live rainfall and water level, and a new test checks that a low-confidence score without that
mark opens no alert. Two tests in `test_api_data.py` set the operator-configurable
`low_confidence_threshold` to 40 through the thresholds API, because their seeded cell scores
Critical at about 43% confidence.

The database-backed suite is slow on a laptop (about 40 minutes in total; `test_api_access.py`
alone takes about 9 minutes).