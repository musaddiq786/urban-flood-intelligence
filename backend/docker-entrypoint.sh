#!/bin/sh
# Apply database migrations, then start the API.
# - Retries for a while: on a brand-new database volume PostgreSQL restarts once during its
#   first-time setup, so the first connection attempts can be refused.
# - If migrations still fail the container stops (fail fast) instead of serving requests
#   against a wrong schema.
set -e

attempts=30
until python -m alembic upgrade head; do
  attempts=$((attempts - 1))
  if [ "$attempts" -le 0 ]; then
    echo "Database migrations failed; giving up." >&2
    exit 1
  fi
  echo "Database not ready or migration failed; retrying in 2 s ($attempts attempts left)..." >&2
  sleep 2
done

exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers
