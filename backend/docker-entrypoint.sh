#!/bin/sh
# Apply database migrations, then start the API. If a migration fails the container stops
# (fail fast) instead of serving requests against a wrong schema.
set -e
python -m alembic upgrade head
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers
