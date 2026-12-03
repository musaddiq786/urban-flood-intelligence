# Requirements — PS08 AI-Driven Bilingual Urban Flood Risk Microservice

> **Disclaimer.** The system is a *decision-support tool*. Its scores come from a configurable
> weighted baseline formula, not a scientifically validated prediction model. Alerts are not
> official government emergency warnings. All bundled demo geography and observations are
> **synthetic (DEMO/SIMULATED)**.

## Glossary
- **Grid cell**: one H3 hexagon covering part of the configured city boundary.
- **Observation**: a normalized record from one of six data categories.
- **Factor score**: a single risk factor normalized to 0–100.
- **Confidence**: 0–100 measure of how complete and fresh the inputs of a score are.
- **Spool**: durable SQLite queue that holds incoming records until they are processed.

## R1 Project discovery and specification
- R1.1 The workspace is inspected before any code is written; existing files are never overwritten without permission.
- R1.2 `requirements.md`, `design.md`, `tasks.md` exist under `.kiro/specs/urban-flood-risk/`.

## R2 Data ingestion
- R2.1 Six categories are accepted: rainfall, water level, elevation, drainage, historical flood, citizen complaint.
- R2.2 Each is stored in a common normalized shape: unique id, source, timestamp, grid id, value, validation status, freshness.
- R2.3 Ingestion paths: REST (one endpoint per category), CSV upload, mock provider, scheduled provider polling with configurable interval.
- R2.4 Provider adapters implement one `DataProvider` interface; adding a provider requires no change to the pipeline.
- R2.5 Invalid records are rejected with a per-record reason and kept in `ingestion_events` with status `REJECTED`; they never reach risk calculation.
- R2.6 Duplicate detection: an identical (source, category, grid, timestamp, idempotency key) is accepted once; later copies return `DUPLICATE` and cause no side effects.
- R2.7 Source health (last success, last record time, error count, freshness, pending count) is tracked per data source.
- R2.8 No real government API is claimed. The only bundled provider is `MockProvider`, labelled DEMO/SIMULATED.

**Acceptance (R2)**
- POST rainfall with negative intensity → 422 and an error body naming the field.
- POST the same payload twice → first `ACCEPTED`, second `DUPLICATE`; only one row in the table.
- CSV with 3 good and 2 bad rows → 3 accepted, 2 rejected, with row numbers and reasons.

## R3 Geospatial grid
- R3.1 City boundary (GeoJSON), name, H3 resolution, and timezone come from configuration, not code.
- R3.2 H3 cells covering the boundary are generated and stored with id, centroid, polygon (PostGIS) and h3 index.
- R3.3 A lat/lon observation maps to the cell containing it; points outside the boundary are rejected.
- R3.4 Spatial queries: by bounding box and by cell id; GeoJSON export of all cells with latest risk.
- R3.5 A second city can be configured by replacing the config/boundary file only.

**Acceptance (R3)**: the same point always maps to the same cell; a point in the sea outside the boundary yields a validation error; changing resolution changes cell count.

## R4 Risk engine
- R4.1 Score = Σ(factor score × weight), six factors, each normalized to 0–100.
- R4.2 Default weights: rainfall 30, water level 20, elevation 15, drainage 15, historical 15, complaints 5 (sum 100). Weights are configurable and validated/normalized to sum 100.
- R4.3 Output per grid: score 0–100, category, confidence, calculated-at, per-factor contributions, human-readable explanation, reference to inputs used.
- R4.4 Default categories LOW 0–24, MODERATE 25–49, HIGH 50–74, CRITICAL 75–100; thresholds configurable and must be strictly increasing.
- R4.5 Behavioral rules (each has a unit test):
  1. lower elevation → higher vulnerability;
  2. worse drainage → higher vulnerability;
  3. more rainfall → higher rainfall score;
  4. higher water level → higher water score;
  5. historical factor contributes but cannot by itself reach CRITICAL with default weights;
  6. unverified complaints count for less than verified and never count as confirmed flooding;
  7. missing factor is *excluded and flagged*, not scored 0; remaining weights are re-normalized and confidence is lowered;
  8. stale input lowers confidence (and is flagged);
  9. score always within [0, 100];
  10. confidence below a configurable threshold (default 50) is flagged `LOW_CONFIDENCE`, shown prominently, and does not by itself raise alerts of CRITICAL severity without the flag being shown.
- R4.6 Recalculation runs when relevant input arrives or config changes; results are stored historically.
- R4.7 The engine is behind a `RiskModel` interface so an ML model can replace or supplement it.
- R4.8 Docs state that the formula is not validated for forecasting.

**Acceptance (R4)**: changing the rainfall weight via API changes the next score for a grid with rainfall data; a grid with no data at all gets `score=null`/`NO_DATA`, not LOW.

## R5 Alerts
- R5.1 Statuses ACTIVE → ACKNOWLEDGED → RESOLVED; no other transitions allowed (409).
- R5.2 Alert created when category reaches a configurable alert threshold (default HIGH) or score rises by ≥ a configurable delta (default 15) from the last alert.
- R5.3 Only one open (ACTIVE/ACKNOWLEDGED) alert per grid; unchanged conditions create no new alert.
- R5.4 Alert fields: id, grid id, score, severity, trigger reason, timestamp, confidence, status, assigned operator.
- R5.5 Operator notes and an append-only history (`alert_history`) of every transition.
- R5.6 UI and API responses carry the decision-support disclaimer.
- R5.7 A grid that falls below the threshold keeps its alert open until a human resolves it, but the UI marks it "condition eased".

## R6 REST API (`/api/v1`)
- R6.1 All endpoint groups in the brief exist (auth, dashboard, grids, risk, ingestion, alerts, config, system) plus `/stream/risk` and `/offline/health`.
- R6.2 Lists support `page`, `page_size`, filters, `sort`. Responses use one consistent envelope; errors use one error schema with `request_id`.
- R6.3 OpenAPI/Swagger at `/docs`.
- R6.4 Access matrix:

| Endpoint group | Public | VIEWER | OPERATOR | ADMIN |
|---|---|---|---|---|
| `/health`, `/health/ready` | yes | | | |
| `/auth/login`, `/auth/refresh` | yes | | | |
| `/auth/register` | | | | yes (creates users) |
| `/auth/me`, dashboard, grids, risk GET, alerts GET, stream, `/health/data-sources` | | yes | yes | yes |
| `/risk/recalculate`, alert PATCH, ingestion POST | | | yes | yes |
| `PUT /config/*`, user management | | | | yes |
| `GET /config/*` | | yes | yes | yes |

- R6.5 Self-registration is disabled by default; `register` is admin-only (config flag may open VIEWER registration in dev).

## R7 Real-time (SSE)
- R7.1 `GET /api/v1/stream/risk` streams events: `risk_update`, `category_change`, `alert`, `source_health`, `heartbeat`.
- R7.2 Heartbeat every N seconds (configurable). Each event has an `id`; `Last-Event-ID` replays missed events from a bounded in-memory/Redis buffer.
- R7.3 Authenticated; because browser `EventSource` cannot set headers, the frontend uses a fetch-based SSE reader with the Bearer token.
- R7.4 Subscriber is removed on disconnect. Frontend reconnects with backoff.
- R7.5 Transport (`EventBus`) is independent of the risk engine; the engine only publishes domain events.

## R8 Offline resilience
- R8.1 Every incoming record is first written to a durable SQLite spool with a unique event id and original timestamp/source metadata, then processed.
- R8.2 States: PENDING, PROCESSED, FAILED (retryable, with attempts and `next_retry_at`), DEAD (max attempts exceeded; kept, never deleted).
- R8.3 Retries use exponential backoff with jitter and a cap.
- R8.4 Idempotency key prevents double processing.
- R8.5 Failure classes recorded: `UPSTREAM_UNAVAILABLE`, `DATABASE_UNAVAILABLE`, `PROCESSING_ERROR`, `STALE_SOURCE_DATA`.
- R8.6 Manual retry endpoint for FAILED/DEAD records; health endpoint reports counts by state and oldest pending age.
- R8.7 On application restart, PENDING/FAILED records are resumed (documented).

**Acceptance (R8)**: with the DB made unavailable, POSTed records return 202 and sit in the spool; once the DB is back the worker processes them exactly once.

## R9 Persistence
- R9.1 All tables listed in the brief exist via Alembic migrations (no `create_all` in production).
- R9.2 Risk scores store inputs snapshot + model config version so a calculation is reproducible.

## R10 Security
- R10.1 Argon2 password hashing; JWT access (short) + refresh (longer, rotated, revocable) tokens.
- R10.2 RBAC enforced in backend dependencies.
- R10.3 Rate limiting (Redis-backed, stricter on login); CORS from env; Pydantic validation on all inputs.
- R10.4 Audit log for logins, user changes, config changes, alert transitions, CSV imports, manual recalculations.
- R10.5 Dev admin created only by an explicit `scripts/seed_dev_admin` command that refuses to run when `APP_ENV=production`. Secrets only via environment.

## R11 Frontend
- R11.1 React + TS + Vite + Tailwind + shadcn/ui + Router + TanStack Query + Leaflet + Recharts + i18next.
- R11.2 Pages: Overview, Map, Alerts, Analytics, Model Configuration, Data Sources, Login.
- R11.3 English and Marathi cover **every** user-visible string (including errors, empty states, tooltips, chart labels, risk descriptions). A test fails if keys differ between `en` and `mr`.
- R11.4 Language switcher visible, preference persisted. Dark theme default, light optional, persisted.
- R11.5 Responsive for desktop, tablet, mobile; WCAG AA contrast intent; keyboard-reachable controls.
- R11.6 Config page: edit weights with live sum validation, edit thresholds, confirmation dialog, who/when changed, history of previous configs.
- R11.7 Low-confidence grids carry a visible badge in map, details and tables.
- R11.8 Demo data is labelled DEMO/SIMULATED in a persistent banner.
- R11.9 Controls are role-aware (viewer cannot see acknowledge/resolve/save).

## R12 Demo and operations
- R12.1 A deterministic seed script produces ≥ 40 cells in a Mumbai demo area with all four categories represented.
- R12.2 A simulator periodically emits new `DEMO/SIMULATED` observations through the normal ingestion path.
- R12.3 Demo mode is switched by `APP_MODE=demo|production`; production never loads synthetic data.
- R12.4 Structured JSON logs with request ids; secrets redacted; metrics for ingestion counts, risk calc duration, queue depth, data freshness.
- R12.5 `/health/ready` checks DB, Redis, and spool.
- R12.6 `docker compose up` starts postgis, redis, backend, frontend.

## R13 Quality
- R13.1 Backend tests (pytest, httpx) and frontend tests (Vitest, RTL) listed in the brief exist and pass; ruff, mypy (or pyright) and `tsc`/eslint pass.
- R13.2 Completion is claimed only with command output as evidence.

## Out of scope (v1)
Real government/IMD/BMC integrations, trained ML models, SMS/push notification delivery, multi-city in a single deployment, multi-tenant users.
