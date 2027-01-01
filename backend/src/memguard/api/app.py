"""FastAPI application factory for MemGuard."""

import re
from collections.abc import Awaitable, Callable
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from memguard import __version__
from memguard.api.errors import register_exception_handlers
from memguard.api.routes.admin import router as admin_router
from memguard.api.routes.audit import router as audit_router
from memguard.api.routes.candidates import router as candidates_router
from memguard.api.routes.conflicts import router as conflicts_router
from memguard.api.routes.consolidation import router as consolidation_router
from memguard.api.routes.erasure import router as erasure_router
from memguard.api.routes.health import router as health_router
from memguard.api.routes.memories import router as memories_router
from memguard.api.routes.policies import router as policies_router
from memguard.core.config import Settings, get_settings
from memguard.core.logging import configure_logging

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _resolve_request_id(raw_value: str | None) -> str:
    """Accept a client request ID only if safe against log/header injection."""
    if raw_value and _SAFE_REQUEST_ID_RE.match(raw_value):
        return raw_value
    return str(uuid4())


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings if settings is not None else get_settings()
    configure_logging(
        level=resolved_settings.log_level,
        log_format=resolved_settings.log_format,
    )

    app = FastAPI(
        title="MemGuard API",
        description="Governed Adaptive Memory Framework for General-Purpose AI Agents",
        version=__version__,
    )
    app.state.settings = resolved_settings

    if resolved_settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )

    @app.middleware("http")
    async def request_id_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = _resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        response.headers[REQUEST_ID_HEADER] = request_id
        return response

    register_exception_handlers(app)
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(candidates_router, prefix="/api/v1")
    app.include_router(conflicts_router, prefix="/api/v1")
    app.include_router(consolidation_router, prefix="/api/v1")
    app.include_router(policies_router, prefix="/api/v1")
    app.include_router(erasure_router, prefix="/api/v1")
    app.include_router(memories_router, prefix="/api/v1")
    app.include_router(audit_router, prefix="/api/v1")
    app.include_router(admin_router, prefix="/api/v1")

    return app


app = create_app()
