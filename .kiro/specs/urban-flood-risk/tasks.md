# Implementation Tasks

Legend: `[ ]` todo, `[x]` done and verified (command output seen). Requirement ids refer to `requirements.md`.

## Phase 1 â€” Discovery and specification
- [x] 1.1 Inspect workspace (empty), toolchain (Python 3.10 only, uv present, Node 24, Docker daemon stopped)
- [x] 1.2 requirements.md, design.md, tasks.md written
- [x] 1.3 User review of architecture decisions

## Phase 2 â€” Foundation (R12.6, R9)
- [x] 2.1 Repo scaffold, `.gitignore`, `.gitattributes`, LICENSE, `.env.example`
- [x] 2.2 `uv` Python 3.12 venv, pinned `requirements.txt` (+ `requirements-dev.txt`)
- [x] 2.3 Backend skeleton: settings, logging, request id, error handlers, `/health`
- [x] 2.4 Frontend skeleton: Vite + TS + Tailwind, router, Query, i18n (shadcn/ui-style components are added in Phase 8, hand-written, not via the shadcn CLI)
- [x] 2.5 Dockerfiles, `docker-compose.yml` (postgis, redis, backend, frontend)
- [x] 2.6 Verify: `docker compose up` healthy; `/health` 200

## Phase 3 â€” Database and geospatial (R3, R9)
- [x] 3.1 ORM models for all tables
- [x] 3.2 Alembic initial migration (PostGIS ext, indexes, partial unique index for open alerts)
- [x] 3.3 City config loader + Mumbai demo boundary (synthetic, labelled)
- [x] 3.4 H3 grid generator, pointâ†’cell mapper, GeoJSON export
- [x] 3.5 Tests: mapping determinism, outside-boundary, resolution change

## Phase 4 â€” Ingestion (R2)
- [x] 4.1 `DataProvider` interface + `MockProvider`
- [x] 4.2 Validators + normalizer per category
- [x] 4.3 Duplicate detection / idempotency
- [x] 4.4 CSV import with per-row report
- [x] 4.5 Scheduler with configurable interval; source health tracking
- [x] 4.6 Tests: validation, duplicates, CSV, invalid handling

## Phase 5 â€” Risk engine (R4)
- [x] 5.1 Config models (weights, thresholds, factor params), weight normalization
- [x] 5.2 Factor normalizers; weighted model; missing-data handling
- [x] 5.3 Confidence + staleness; explanations (en/mr)
- [x] 5.4 Orchestrator with persistence and debounce
- [x] 5.5 Unit tests for rules R4.5.1â€“10, bounds, weight change effect

## Phase 6 â€” Alerts and offline (R5, R8)
- [x] 6.1 Alert rules + state machine + history + notes
- [x] 6.2 SQLite spool, worker, backoff, failure classes, dead-letter, manual retry
- [x] 6.3 Idempotent processing; restart recovery
- [x] 6.4 Tests: lifecycle, no-duplicate alerts, outage â†’ recovery, backoff schedule

## Phase 7 â€” API and security (R6, R7, R10)
- [x] 7.1 Argon2 hashing, JWT access/refresh with rotation and revocation
- [x] 7.2 RBAC dependencies; access matrix tests
- [x] 7.3 Routers: auth, dashboard, grids, risk, ingestion, alerts, config, system, offline, users
- [x] 7.4 Pagination/filter/sort helpers; error schema
- [x] 7.5 Rate limiting, CORS, audit logging
- [x] 7.6 EventBus + SSE endpoint, heartbeat, Last-Event-ID replay
- [x] 7.7 Dev-admin seed command (refuses in production)
- [x] 7.8 Integration tests (httpx) incl. SSE

## Phase 8 â€” Frontend (R11)
- [ ] 8.1 API client with refresh; auth context; protected routes
- [ ] 8.2 AppShell, theme toggle, language switcher, demo banner
- [ ] 8.3 Overview page
- [ ] 8.4 Map page: H3 polygons, legend, layers, details panel, low-confidence badge
- [ ] 8.5 Alerts page with acknowledge/resolve/notes
- [ ] 8.6 Analytics page (Recharts)
- [ ] 8.7 Model configuration page (validation, confirm dialog, history)
- [ ] 8.8 Data sources page
- [ ] 8.9 Full en/mr translations + key-parity test
- [ ] 8.10 Component tests (Vitest + RTL)

## Phase 9 â€” Demo and integration (R12, R2.8)
- [ ] 9.1 Deterministic seed script (â‰¥ 40 cells, all four categories)
- [ ] 9.2 Simulator (DEMO/SIMULATED labels) via normal ingestion path
- [ ] 9.3 `useRiskStream` wired to query cache; reconnect
- [ ] 9.4 Manual end-to-end walkthrough of every workflow + error states

## Phase 10 â€” Verification and docs
- [ ] 10.1 `pytest` all green (report skipped separately)
- [ ] 10.2 `ruff`, `mypy`; `tsc --noEmit`, `eslint`, `vitest run`
- [ ] 10.3 `docker compose up --build` from clean; seed; log in; see grids
- [ ] 10.4 README (23 sections) + docs/{ARCHITECTURE,API,RISK_MODEL,DATA_SOURCES,DEPLOYMENT}.md
- [ ] 10.5 Check Definition of Done list line by line with evidence



