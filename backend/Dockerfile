# Backend image: FastAPI + Alembic, with the synthetic city file baked in.
# Build with the REPOSITORY ROOT as the context (so data/sample can be copied):
#     docker build -f backend/Dockerfile .
# The entrypoint starts as root only to fix ownership of the spool volume, then runs the app
# as the unprivileged user (uid 10001).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SPOOL_PATH=/data/spool/spool.sqlite3

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/spool \
    && chown -R app:app /data

WORKDIR /app

# Dependencies first so this layer is cached until requirements.txt changes.
COPY backend/requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app backend/alembic.ini ./
COPY --chown=app:app backend/migrations ./migrations
COPY --chown=app:app backend/app ./app
COPY --chown=app:app data/sample ./data/sample
COPY --chown=app:app backend/docker-entrypoint.sh ./
RUN chmod +x docker-entrypoint.sh

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
    CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('PORT','8000'), timeout=3).status == 200 else 1)"

ENTRYPOINT ["./docker-entrypoint.sh"]
