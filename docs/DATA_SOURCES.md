# Data sources

> **No real government or agency data feed is connected.** Everything bundled with the project
> (city boundary, gauge, demo readings, simulator output) is **synthetic** and labelled DEMO or
> SIMULATED. To use real data you write a provider or push records through the API (section 4).

## 1. The six data categories

Every record, whatever the category, carries these **common fields**:

| Field | Required | Meaning |
|---|---|---|
| `source` | yes | Name of the sender, up to 64 characters (for example `gauge-7`). Used for source health. |
| `observed_at` | yes | When it was measured. **Must include a time zone**, for example `2026-07-01T11:55:00+05:30`. Up to 5 minutes in the future is tolerated (clock skew); more is rejected. |
| `h3_index` **or** `lat` + `lon` | yes | Where. Give an H3 cell id, or both coordinates, not both ways. A point outside the city boundary is rejected. |
| `idempotency_key` | no | Your own unique id for the record, up to 100 characters. Makes retries safe. |
| `is_synthetic` | no | `true` marks the record as made-up (default `false`). |

Unknown fields are rejected, so typos do not go unnoticed.

| Category | Extra fields | Limits |
|---|---|---|
| `RAINFALL` | `intensity_mm_per_hr`, `accumulated_mm`, `accumulation_window_hours` (default 24) | 0 to 500 mm/h, 0 to 2000 mm, 1 to 168 h |
| `WATER_LEVEL` | `station_id`, `station_kind` (`RIVER` or `TIDE`), `level_m`, `danger_level_m` (optional but needed for scoring) | level -10 to 50 m |
| `ELEVATION` | `elevation_m`, `elevation_source` | -50 to 1000 m |
| `DRAINAGE` | `capacity_score` (100 = full design capacity), `condition` (`GOOD`, `FAIR`, `POOR`, `FAILED`), `blocked` (default false) | 0 to 100 |
| `HISTORICAL_FLOOD` | `flooded` (default true), `severity` 1 to 5, `description` | |
| `COMPLAINT` | `category` (`WATERLOGGING`, `BLOCKED_DRAIN`, `OVERFLOW`, `ROAD_FLOODED`, `OTHER`), `verification_status` (`UNVERIFIED` default, `VERIFIED`, `REJECTED`), `text` | text up to 1000 characters |

A **water-level reading belongs to one gauge cell**, and it influences the cells within 2 rings of it.
A reading without a `danger_level_m` cannot be scored (the water factor is then "missing").

## 2. What happens to a record

```
POST /api/v1/ingestion/RAINFALL  ->  spool (202)  ->  validate  ->  duplicate?  ->  store
                                                         |              |
                                                     REJECTED       DUPLICATE
                                              (kept with the reason)  (ignored)
```

| Outcome | Meaning | Where to see it |
|---|---|---|
| `ACCEPTED` | Stored in the category table | `GET /ingestion/events` |
| `DUPLICATE` | Same idempotency key seen before; nothing written | the original `event_id` is returned |
| `REJECTED` | Failed validation. Kept in `ingestion_events` with the field-level reasons. **Never** used in scoring. Counts as an error on its source. | `GET /ingestion/events?status=REJECTED` |

**Duplicates.** The key is your `idempotency_key` (scoped by source) when you send one, otherwise a hash
of category, source, cell, timestamp and values. A client retrying a POST after a timeout is safe.

**Stale marking.** Live categories older than their source's freshness budget are stored with
`validation_status = STALE`: rainfall 1 h, water level 2 h, complaints 6 h. They still count, with lower
confidence (see [`RISK_MODEL.md`](RISK_MODEL.md)).

## 3. Ways to send data

| Way | Use it for | Notes |
|---|---|---|
| `POST /api/v1/ingestion/{category}` | Sensors and services | Operator role. Returns 202 after saving to the offline spool. |
| `POST /api/v1/ingestion/csv` | Bulk loads | Operator role. One file may mix categories. |
| Provider adapter | Pulling from an upstream API | Implement `DataProvider` (below). |
| Demo seed / simulator | Demos and tests | Demo mode only. |

**CSV.** UTF-8 (a byte-order mark is fine). Up to 2 MB and the row limit set in `csv_import.py`.
The header **must include a `category` column** that names the data type. Empty cells are treated
as "not given". Every row is checked on its own: bad rows are reported with their row number and
reasons, good rows are kept. Example:

```csv
category,source,observed_at,lat,lon,intensity_mm_per_hr,accumulated_mm
RAINFALL,csv-src,2026-07-01T11:00:00+05:30,19.07,72.875,10,20
RAINFALL,csv-src,2026-07-01T11:10:00+05:30,19.07,72.875,-1,22
```
Report: `{total: 2, accepted: 1, duplicate: 0, rejected: 1, rows: [{row: 3, status: "REJECTED", reasons: [...]}]}`.

Because `category` names the data type, a complaint's own kind goes in a **`complaint_category`**
column:
```csv
category,source,observed_at,lat,lon,complaint_category,verification_status
COMPLAINT,citizens,2026-07-01T11:00:00+05:30,19.07,72.875,WATERLOGGING,VERIFIED
```

## 4. Adding a real provider

1. Create a class that extends `DataProvider` (`backend/app/ingestion/providers.py`) with a unique
   `key`, a `category`, and an `async fetch(now)` that returns `ProviderRecord(category, payload)` items,
   or raises `ProviderUnavailableError` when the upstream is down.
2. Run it with `provider_loop(...)` from `backend/app/ingestion/runner.py` (interval configurable;
   `INGESTION_INTERVAL_SECONDS` defaults to 60). The loop records an unreachable upstream on the source
   and carries on; it never crashes the app.
3. Nothing else changes: records go through the same validation, duplicate check, storage, scoring
   and alerting as API records.

> The application does **not** start any provider by itself today. You add the call when wiring a
> provider in (for example in `Runtime.start_background`).

`MockRainfallProvider` is the only provider shipped. It is seeded (repeatable), labelled
"MOCK ... (DEMO/SIMULATED)", and flags every record `is_synthetic`.

## 5. Source health

Every source has a row in `data_sources`, visible on the **Data sources** page and at
`GET /health/data-sources`:

| Status | Meaning |
|---|---|
| `OK` | Recent data and no unresolved error |
| `STALE` | Last record older than its freshness budget (not applied to elevation and historical data) |
| `ERROR` | The last attempt failed (rejected record or unreachable upstream) |
| `NO_DATA` | Never received anything |

Also tracked: last success, last record time, error count and last error message. A `source_health`
event is pushed to open browsers on every full recalculation pass.

## 6. Synthetic data that ships with the project

| Item | Where | Content |
|---|---|---|
| Demo city | `data/sample/mumbai_demo_city.json` | A hand-drawn rectangle around Kurla / Mithi River (about 58 H3 cells at resolution 8) and one made-up river gauge (`DEMO-MITHI-01`, danger level 4.0 m). **Not an official boundary.** |
| Demo scenario | `backend/app/demo/scenario.py` | About 280 repeatable records over all six categories, sources named `demo-*` and shown as "DEMO ... (synthetic)". |
| Simulator | `backend/app/demo/simulator.py` | A repeating storm (24 steps) sent through the spool, sources named `demo-simulator-*` and shown as "SIMULATED ... (synthetic)". |

**Use another city:** copy the JSON file, change `slug`, `name`, `boundary` (GeoJSON, `[lon, lat]`),
`h3_resolution` and gauges, and point `CITY_CONFIG_PATH` at it. No code changes. The grid is
generated and stored on first start.
