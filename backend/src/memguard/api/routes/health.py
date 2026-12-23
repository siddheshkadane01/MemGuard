"""Health check routes (liveness and dependency readiness probes)."""

import asyncio
import ssl
from typing import Literal
from urllib.parse import unquote, urlparse

import asyncpg
from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from memguard import __version__
from memguard.core.config import Settings
from memguard.core.logging import get_logger

router = APIRouter(prefix="/health", tags=["health"])
logger = get_logger(__name__)

_PROBE_TIMEOUT_SECONDS = 3.0


class LiveHealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    env: str


class DependencyStatus(BaseModel):
    status: Literal["ok", "error", "not_configured"]
    details: dict[str, str] = Field(default_factory=dict)


class ReadyHealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    checks: dict[str, DependencyStatus]


def _normalize_asyncpg_dsn(raw_url: str) -> str:
    """Convert SQLAlchemy asyncpg URL scheme to plain postgresql:// for asyncpg."""
    if raw_url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + raw_url[len("postgresql+asyncpg://") :]
    return raw_url


async def probe_postgres(database_url: str | None) -> DependencyStatus:
    """Verify PostgreSQL connectivity and pgvector extension presence."""
    if not database_url:
        return DependencyStatus(status="not_configured")

    conn: asyncpg.Connection | None = None
    try:
        dsn = _normalize_asyncpg_dsn(database_url)
        conn = await asyncpg.connect(dsn=dsn, timeout=_PROBE_TIMEOUT_SECONDS)
        await conn.fetchval("SELECT 1")
        pgvector_version = await conn.fetchval(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        )
        if not isinstance(pgvector_version, str):
            logger.warning("postgres_probe_missing_pgvector")
            return DependencyStatus(status="error", details={"reason": "pgvector_missing"})
        return DependencyStatus(status="ok", details={"pgvector": pgvector_version})
    except Exception as exc:
        logger.warning("postgres_probe_failed", exc_type=type(exc).__name__)
        return DependencyStatus(status="error", details={"reason": "unavailable"})
    finally:
        if conn is not None:
            await conn.close()


async def probe_redis(redis_url: str | None) -> DependencyStatus:
    """Verify Redis connectivity via dependency-free RESP PING."""
    if not redis_url:
        return DependencyStatus(status="not_configured")

    writer: asyncio.StreamWriter | None = None
    try:
        parsed = urlparse(redis_url)
        if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
            return DependencyStatus(status="error", details={"reason": "invalid_scheme"})

        host = parsed.hostname
        port = parsed.port or 6379
        ssl_context = ssl.create_default_context() if parsed.scheme == "rediss" else None

        reader, conn_writer = await asyncio.wait_for(
            asyncio.open_connection(host=host, port=port, ssl=ssl_context),
            timeout=_PROBE_TIMEOUT_SECONDS,
        )
        writer = conn_writer

        if parsed.password is not None:
            password = unquote(parsed.password)
            parts: list[str] = ["AUTH"]
            if parsed.username:
                parts.append(unquote(parsed.username))
            parts.append(password)
            conn_writer.write(_encode_resp_command(*parts))
            await asyncio.wait_for(conn_writer.drain(), timeout=_PROBE_TIMEOUT_SECONDS)
            auth_reply = await asyncio.wait_for(reader.readline(), timeout=_PROBE_TIMEOUT_SECONDS)
            if not auth_reply.startswith(b"+OK"):
                return DependencyStatus(status="error", details={"reason": "auth_failed"})

        conn_writer.write(_encode_resp_command("PING"))
        await asyncio.wait_for(conn_writer.drain(), timeout=_PROBE_TIMEOUT_SECONDS)
        reply = await asyncio.wait_for(reader.readline(), timeout=_PROBE_TIMEOUT_SECONDS)
        if reply.startswith(b"+PONG"):
            return DependencyStatus(status="ok")
        return DependencyStatus(status="error", details={"reason": "unexpected_reply"})
    except Exception as exc:
        logger.warning("redis_probe_failed", exc_type=type(exc).__name__)
        return DependencyStatus(status="error", details={"reason": "unavailable"})
    finally:
        if writer is not None:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except Exception as close_exc:
                logger.debug("redis_probe_close_failed", exc_type=type(close_exc).__name__)


def _encode_resp_command(*parts: str) -> bytes:
    """Encode a command array in Redis Serialization Protocol (RESP)."""
    encoded = [f"*{len(parts)}\r\n".encode("ascii")]
    for part in parts:
        raw = part.encode("utf-8")
        encoded.append(f"${len(raw)}\r\n".encode("ascii"))
        encoded.append(raw + b"\r\n")
    return b"".join(encoded)


@router.get("/live", response_model=LiveHealthResponse, summary="Liveness probe")
async def liveness(request: Request) -> LiveHealthResponse:
    """Unauthenticated liveness probe confirming the API process is running."""
    settings: Settings = request.app.state.settings
    return LiveHealthResponse(
        status="ok",
        service=settings.service_name,
        version=__version__,
        env=settings.env,
    )


@router.get(
    "/ready",
    response_model=ReadyHealthResponse,
    summary="Readiness probe",
    responses={503: {"model": ReadyHealthResponse}},
)
async def readiness(request: Request, response: Response) -> ReadyHealthResponse:
    """Probe PostgreSQL (+ pgvector) and Redis without exposing secrets."""
    settings: Settings = request.app.state.settings
    db_url = settings.database_url.get_secret_value() if settings.database_url else None

    postgres_status, redis_status = await asyncio.gather(
        probe_postgres(db_url),
        probe_redis(settings.redis_url),
    )

    checks = {"postgres": postgres_status, "redis": redis_status}
    all_ok = all(check.status == "ok" for check in checks.values())
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadyHealthResponse(
        status="ok" if all_ok else "degraded",
        service=settings.service_name,
        version=__version__,
        checks=checks,
    )
