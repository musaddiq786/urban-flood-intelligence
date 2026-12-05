#!/bin/sh
# Container start-up for the API:
#   1. If started as root, make the spool directory writable for the app user, then re-run this
#      script as that user (a freshly mounted volume or Render disk is owned by root).
#   2. Apply database migrations (retrying while the database starts).
#   3. Create the first administrator if BOOTSTRAP_ADMIN_* are set and no admin exists yet.
#   4. Start the API as a single process (the rate limiter, live-update buffer and spool worker
#      live in memory, so never run more than one).
# If migrations keep failing the container stops instead of serving a wrong schema.
set -e

APP_UID=10001

if [ "$(id -u)" = "0" ]; then
  SPOOL_DIR="$(dirname "${SPOOL_PATH:-/data/spool/spool.sqlite3}")"
  mkdir -p "$SPOOL_DIR"
  chown "$APP_UID:$APP_UID" "$SPOOL_DIR" || echo "WARNING: could not chown $SPOOL_DIR" >&2
  if command -v setpriv >/dev/null 2>&1; then
    # HOME must follow the user: libpq/asyncpg look for client certificates in ~/.postgresql,
    # and an unreadable /root makes every connection without an explicit sslmode fail.
    HOME=/home/app exec setpriv --reuid="$APP_UID" --regid="$APP_UID" --clear-groups "$0" "$@"
  fi
  echo "WARNING: setpriv not found; running as root." >&2
fi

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

# No-op unless BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD are both set. Never prints the
# password. Does nothing once an administrator exists.
python -m app.cli bootstrap-admin --optional

exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
