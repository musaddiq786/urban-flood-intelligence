# Urban Flood Intelligence (PS08)

AI-driven bilingual (English/Marathi) urban flood risk microservice for Indian cities.

> **Status: work in progress.** Backend foundation, database, geospatial grid, ingestion and the
> risk engine are built and tested. Alerts, offline buffering, auth/API, SSE and the dashboard are
> still to come. See [`docs/PROGRESS.md`](docs/PROGRESS.md) for exactly what is done and what is next.

> **Disclaimer.** Risk scores come from a configurable baseline formula. They are decision support,
> not a validated flood forecast and not official warnings. All demo geography and data are
> **synthetic**.

## Quick start (backend, current state)
```powershell
copy .env.example .env      # then set POSTGRES_PASSWORD and JWT_SECRET to random values
docker compose up -d db redis
cd backend
uv venv --python 3.12 .venv
uv pip install -r requirements.txt --python .venv\Scripts\python.exe
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest -q
```

## Layout
- `.kiro/specs/urban-flood-risk/` requirements, design, tasks
- `backend/` FastAPI app (`app/`), Alembic migrations, tests
- `data/sample/` synthetic demo city
- `docs/PROGRESS.md` handoff and status

A full README will be written in the final phase.
