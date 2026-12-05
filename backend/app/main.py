"""FastAPI application factory."""
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.clientip import client_ip
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.errors import error_response, install_error_handlers
from app.core.logging import configure_logging, log_event, request_id_var
from app.runtime import get_runtime

log = logging.getLogger("app.request")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging()
    settings.validate_for_runtime()
    rt = get_runtime()  # also creates the spool file, so buffering works with PostgreSQL down
    if settings.background_tasks_enabled:
        rt.start_background()
    yield
    await rt.stop_background()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Urban Flood Intelligence API",
        version="0.1.0",
        description=(
            "Decision-support flood risk scoring for Indian cities. Scores come from a "
            "configurable baseline formula and are NOT official warnings."
        ),
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        """Per-client limit; a stricter one for login. /health is exempt for probes."""
        path = request.url.path
        if path.startswith("/api/v1/health") or request.method == "OPTIONS":
            return await call_next(request)
        rt = get_runtime()
        ip = client_ip(request, rt.settings.trusted_proxy_hops) or "unknown"
        checks = [(rt.limiter, f"api:{ip}")]
        if path.endswith("/auth/login"):
            checks.append((rt.login_limiter, f"login:{ip}"))
        for limiter, key in checks:
            allowed, retry_after = limiter.check(key)
            if not allowed:
                return error_response(429, "RATE_LIMITED", "Too many requests, slow down",
                                      {"retry_after_seconds": retry_after},
                                      headers={"Retry-After": str(retry_after)})
        return await call_next(request)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            ms = round((time.perf_counter() - start) * 1000, 1)
            log_event(log, "request", method=request.method, path=request.url.path, ms=ms)
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        return response

    install_error_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
