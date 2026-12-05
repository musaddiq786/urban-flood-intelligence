# Deployment guide

The repository ships a **Docker Compose stack for local and demo use**. This page explains how it is
put together, how to run it, and what to change before you expose anything beyond a trusted network.

> The bundled data is synthetic. Do not use the demo mode for real decisions.

## 1. What runs

| Service | Image | Listens | Published on the host |
|---|---|---|---|
| `db` | `postgis/postgis:16-3.4` | 5432 | `127.0.0.1:5433` (localhost only) |
| `redis` | `redis:7-alpine` | 6379 | `127.0.0.1:6380` (localhost only) |
| `backend` | built from `backend/Dockerfile` (Python 3.12, non-root user 10001) | 8000 | `127.0.0.1:8000` (localhost only) |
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
| `SPOOL_PATH` | Must be on a volume that survives restarts. |
| `FORWARDED_ALLOW_IPS` | Compose sets `*` so the backend trusts the proxy's `X-Forwarded-For`. See the warning below. |
| `ALLOW_SELF_REGISTRATION` | Keep `false`. It is ignored in production anyway. |

> **Forwarded headers.** Rate limits and the audit log use the client address. Behind a proxy that
> address comes from `X-Forwarded-For`, which anyone could forge **if they can reach the backend
> directly**. That is why Compose publishes port 8000 on `127.0.0.1` only. If you put the backend
> on a public interface, set `FORWARDED_ALLOW_IPS` to your proxy's address instead of `*`.

## 4. Production checklist

Do these before exposing the application to real users:

- [ ] `APP_ENV=production` and `APP_MODE=production`. Then demo data, the simulator and the
      dev-admin command are all blocked.
- [ ] Strong, unique `JWT_SECRET` and database password, kept in a secret store, not in git.
- [ ] Create the first administrator deliberately. `seed-dev-admin` refuses to run in production;
      create users with `POST /auth/register` from an existing admin, or add the first admin
      with a one-off script you control, then delete it.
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
