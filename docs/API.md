# API reference

Base path: `/api/v1`. Interactive documentation (try it in the browser): `http://localhost:8000/docs`.
This page explains the rules that apply to every endpoint, then lists them all.

> Responses carry a decision-support disclaimer. Scores are not official warnings.

## Conventions

**Success envelope**
```json
{ "data": { }, "meta": { "page": 1, "page_size": 25, "total": 58, "total_pages": 3, "sort": null },
  "disclaimer": "Decision support only. ..." }
```
`meta` appears on lists only.

**Error envelope** (always the same shape, `request_id` matches the `X-Request-ID` response header)
```json
{ "error": { "code": "INVALID_ALERT_TRANSITION", "message": "Cannot move alert from RESOLVED to ACKNOWLEDGED",
             "details": { "from": "RESOLVED", "to": "ACKNOWLEDGED" }, "request_id": "9f2c1a7e44b0d3a1" } }
```
Validation errors use `VALIDATION_ERROR` with `details: [{field, message}]`.

**Lists:** `page` (default 1), `page_size` (default 25, max 200), `sort` (comma list, `-` = descending,
only documented fields, otherwise `422 INVALID_SORT`).

**Authentication:** `Authorization: Bearer <access token>`. Access tokens last 15 minutes. Roles are
ordered **VIEWER < OPERATOR < ADMIN**; a higher role can do everything a lower one can.

**Rate limits:** 120 requests per minute per client address, 10 login attempts per minute.
`429 RATE_LIMITED` with a `Retry-After` header. `/health*` is exempt.

**Database down:** endpoints that need PostgreSQL answer `503 DATABASE_UNAVAILABLE`. The ingestion
and spool endpoints keep working (see [Offline](#offline-buffer)).

## Sign in

```bash
curl -s -X POST http://localhost:8000/api/v1/auth/login -H "Content-Type: application/json" \
     -d '{"email":"admin@example.com","password":"..."}'
# -> data: { access_token, refresh_token, token_type, expires_in, user }
```

| Method and path | Role | Purpose |
|---|---|---|
| `POST /auth/login` | public | Email and password. Same `401 INVALID_CREDENTIALS` for unknown email, wrong password and disabled account. |
| `POST /auth/refresh` | public | `{refresh_token}` returns a new pair. **A refresh token works once.** Presenting an already-used one revokes all refresh tokens of that user. |
| `POST /auth/logout` | public | `{refresh_token}` revokes it. Always 200. |
| `GET /auth/me` | viewer | Current user. |
| `PATCH /auth/me` | viewer | `preferred_language` (`en` or `mr`), `full_name`. |
| `POST /auth/register` | admin | Create a user `{email, full_name, password (10+ chars), role}`. Anonymous self-registration (VIEWER only) works only if `ALLOW_SELF_REGISTRATION=true` and the app is not in production. |

## Users (admin)

| Method and path | Purpose |
|---|---|
| `GET /users` | Filters `role`, `is_active`, `q`. Sort `email`, `full_name`, `created_at`. |
| `PATCH /users/{id}` | `role`, `is_active`, `full_name`, `preferred_language`, `new_password`. Disabling a user or changing a password revokes their refresh tokens. You cannot disable or demote yourself (`409 SELF_LOCKOUT`). |

## Risk and map (viewer unless noted)

| Method and path | Purpose |
|---|---|
| `GET /dashboard/summary` | Counts per category, open alerts, average confidence, source health, offline buffer. |
| `GET /grids` | One row per cell with its latest score. Filter `category`. Sort `h3_index`, `score`, `category`, `confidence`. |
| `GET /grids/geojson` | Every cell as a GeoJSON Feature (coordinates `[lon, lat]`) with its latest score. |
| `GET /grids/{h3_index}` | One cell: geometry, latest score with factor breakdown, inputs snapshot, open alert. |
| `GET /risk/latest` | Latest score per cell. Filters `category`, `low_confidence`, `min_score`, `max_score`. |
| `GET /risk/grids/{h3_index}/history` | Score history, filters `since`, `until`. |
| `POST /risk/recalculate` (operator) | Recalculate all cells, or only the given `?h3_index=` values. |

A score object contains `score` (null when `category` is `NO_DATA`), `category`, `confidence`,
`low_confidence`, `flags` (for example `MISSING:rainfall`, `STALE:water_level`, `NO_LIVE_DATA`, `INSUFFICIENT_FACTORS`, `LIVE_CORROBORATED`,
`LOW_CONFIDENCE`), `explanation: {en, mr}`, `model_version`, and in detail views `factors[]` and
`inputs_snapshot`.

## Alerts

| Method and path | Role | Purpose |
|---|---|---|
| `GET /alerts` | viewer | Filters `status`, `severity`, `h3_index`, `low_confidence`, `condition_eased`, `open_only`. Sort `created_at`, `score`, `severity`, `status`, `confidence`. |
| `GET /alerts/{id}` | viewer | Alert with its full `history`. |
| `PATCH /alerts/{id}` | operator | `{status?: "ACKNOWLEDGED"\|"RESOLVED", note?}`. A note alone adds a note. Only ACTIVE to ACKNOWLEDGED to RESOLVED is legal (`409 INVALID_ALERT_TRANSITION`). Notes are at most 2000 characters. |

## Configuration

| Method and path | Role | Purpose |
|---|---|---|
| `GET /config/model` | viewer | Active weights and factor parameters. |
| `PUT /config/model` | admin | `{weights, factor_params?, note?}`. Weights need all six factors, none negative, total exactly 100 (`422`). Creates a **new version** and queues a full recalculation. |
| `GET /config/model/history` | viewer | All versions, with who saved them. |
| `GET /config/thresholds` | viewer | Category limits, alert level, alert rise, low-confidence limit. |
| `PUT /config/thresholds` | admin | Limits must satisfy `0 <= low < moderate < high < 100`. |
| `GET /config/city` | viewer | City name, resolution, water stations, `is_synthetic`. |

## Ingestion

| Method and path | Role | Purpose |
|---|---|---|
| `POST /ingestion/{category}` | operator | One JSON record. Returns **202** `{event_id, state, duplicate}` after saving it to the spool. |
| `POST /ingestion/csv` | operator | Multipart file with a `category` column. Returns a per-row report. |
| `GET /ingestion/events` | viewer | Every processed record, including `REJECTED` ones with the reason. |

`category` is one of `RAINFALL`, `WATER_LEVEL`, `ELEVATION`, `DRAINAGE`, `HISTORICAL_FLOOD`,
`COMPLAINT`. Field lists are in [`DATA_SOURCES.md`](DATA_SOURCES.md).

```bash
curl -s -X POST http://localhost:8000/api/v1/ingestion/RAINFALL \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"source":"gauge-7","observed_at":"2026-07-01T11:55:00+05:30","lat":19.07,"lon":72.875,
       "intensity_mm_per_hr":32,"accumulated_mm":95}'
# 202 -> {"data":{"event_id":"...","state":"PENDING","duplicate":false,"category":"RAINFALL"}, ...}
```
Sending the same record again returns the original `event_id` with `duplicate: true`.
A record that fails validation is still accepted into the spool (202); the rejection and its reason
appear in `GET /ingestion/events` once it is processed.

## Offline buffer

These work even when PostgreSQL is down (see the note in `ARCHITECTURE.md`).

| Method and path | Role | Purpose |
|---|---|---|
| `GET /offline/health` | viewer | Counts by state, oldest waiting age, next retry. |
| `GET /offline/records` | viewer | Filter `state` (`PENDING`, `PROCESSED`, `FAILED`, `DEAD`). |
| `POST /offline/records/{event_id}/retry` | operator | Move a `FAILED` or `DEAD` record back to `PENDING`. |

## Live updates

`GET /stream/risk` (viewer) is a Server-Sent Events stream.

| Event | Data |
|---|---|
| `risk_update` | `{calculated_at, grids, counts, category_changes}` |
| `category_change` | `{h3_index, from, to, score}` |
| `alert` | `{action: "created"\|"updated", alert_id, h3_index, severity, ...}` |
| `source_health` | `{unhealthy, sources[]}` |
| `heartbeat` | every `SSE_HEARTBEAT_SECONDS` (15) |
| `resync` | the replay buffer no longer covers your gap, or the server restarted since your `Last-Event-ID`: refetch everything |

Every event has an `id` of the form `<generation>-<sequence>`, for example `3f9a1c2b7d4e-42`.
The generation changes on every server start and the sequence increases within it; treat the id as
opaque. Reconnect with the `Last-Event-ID` header to receive what you missed. An id from an earlier
server process (or a bare number) gets a `resync` first, then new events. The browser `EventSource`
cannot send an Authorization header, so use `fetch` and read the stream (see
`frontend/src/hooks/useRiskStream.ts`).

## System and health

| Method and path | Role | Purpose |
|---|---|---|
| `GET /health` | public | Process is up. |
| `GET /health/ready` | public | `database`, `redis`, `spool` checks. `503` if any fails. |
| `GET /health/data-sources` | viewer | Freshness and errors per data source. |
| `GET /system/info` | viewer | Version, mode, uptime. |
| `GET /system/metrics` | admin | Ingestion counts by status and category, risk calculation time, queue depth, data freshness. |
| `GET /system/audit-logs` | admin | Who did what. Filters `action`, `actor_email`. |

## Demo (demo mode only, admin)

| Method and path | Purpose |
|---|---|
| `GET /demo/simulator` (viewer) | `available`, `running`, storm step and strength. |
| `POST /demo/seed` | Load the synthetic scenario and score every cell. |
| `POST /demo/simulator/start` | `{interval_seconds}` between 1 and 300. |
| `POST /demo/simulator/stop` | Stop it. |

Outside demo mode, or when `APP_ENV=production`, these answer `403 DEMO_MODE_REQUIRED`.

## Access matrix (tested)

| Group | Public | Viewer | Operator | Admin |
|---|:-:|:-:|:-:|:-:|
| `/health`, `/health/ready`, login, refresh, logout | yes | | | |
| Dashboard, grids, risk, alerts (read), config (read), data sources, offline (read), stream, info | | yes | yes | yes |
| Recalculate, alert changes, ingestion, spool retry | | | yes | yes |
| Config changes, users, register, metrics, audit logs, demo tools | | | | yes |

## Error codes

`NOT_AUTHENTICATED`, `INVALID_TOKEN`, `TOKEN_EXPIRED`, `INVALID_CREDENTIALS`, `FORBIDDEN`,
`RATE_LIMITED`, `VALIDATION_ERROR`, `INVALID_SORT`, `INVALID_CATEGORY`, `INVALID_STATUS`,
`INVALID_SEVERITY`, `INVALID_STATE`, `INVALID_ROLE`, `INVALID_LANGUAGE`, `WEAK_PASSWORD`,
`EMAIL_EXISTS`, `USER_NOT_FOUND`, `SELF_LOCKOUT`, `GRID_NOT_FOUND`, `ALERT_NOT_FOUND`,
`INVALID_ALERT_TRANSITION`, `NOTE_EMPTY`, `NOTE_TOO_LONG`, `INVALID_FACTOR_PARAMS`,
`PAYLOAD_TOO_LARGE`, `FILE_TOO_LARGE`, `INVALID_CSV`, `SPOOL_RECORD_NOT_FOUND`,
`SPOOL_RECORD_NOT_RETRYABLE`, `DEMO_MODE_REQUIRED`, `SIMULATOR_RUNNING`, `DATABASE_UNAVAILABLE`,
`HTTP_ERROR`, `INTERNAL_ERROR`.
