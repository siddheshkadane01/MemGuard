"""Integration tests verifying Docker Compose Postgres/pgvector, roles, and Redis."""

import os

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from memguard.api.app import create_app
from memguard.api.routes.health import probe_redis
from memguard.core.config import Settings

DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"
DEFAULT_REDIS_URL = "redis://127.0.0.1:6379/0"


def _parse_semver_prefix(version: str) -> tuple[int, int]:
    parts = version.split(".")
    return int(parts[0]), int(parts[1])


def _app_db_url() -> str:
    return os.getenv("MEMGUARD_DATABASE_URL", DEFAULT_APP_DB_URL)


def _redis_url() -> str:
    return os.getenv("MEMGUARD_REDIS_URL", DEFAULT_REDIS_URL)


def _asyncpg_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


@pytest.mark.integration
async def test_memguard_app_role_is_least_privileged_and_extensions_ready() -> None:
    conn = await asyncpg.connect(_asyncpg_dsn(_app_db_url()), timeout=5.0)
    try:
        role_row = await conn.fetchrow(
            """
            SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole
            FROM pg_roles
            WHERE rolname = current_user
            """
        )
        assert role_row is not None
        assert role_row["rolname"] == "memguard_app"
        assert role_row["rolsuper"] is False
        assert role_row["rolbypassrls"] is False
        assert role_row["rolcreatedb"] is False
        assert role_row["rolcreaterole"] is False

        # Verify memguard_app cannot create arbitrary tables in public schema.
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("CREATE TABLE public.__should_fail (id int)")

        # Verify pgvector >= 0.8 and pgcrypto are installed.
        pgvector_version = await conn.fetchval(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        )
        assert isinstance(pgvector_version, str), "pgvector extension is not installed"
        major, minor = _parse_semver_prefix(pgvector_version)
        assert (major, minor) >= (0, 8), f"Expected pgvector >= 0.8, got {pgvector_version}"

        pgcrypto_version = await conn.fetchval(
            "SELECT extversion FROM pg_extension WHERE extname = 'pgcrypto'"
        )
        assert isinstance(pgcrypto_version, str), "pgcrypto extension is not installed"
    finally:
        await conn.close()


@pytest.mark.integration
async def test_redis_ping_succeeds() -> None:
    result = await probe_redis(_redis_url())
    assert result.status == "ok"


@pytest.mark.integration
async def test_health_ready_endpoint_reports_ok_without_leaking_secrets() -> None:
    db_url = _app_db_url()
    redis_url = _redis_url()
    app = create_app(Settings(env="test", database_url=db_url, redis_url=redis_url))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/health/ready")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["checks"]["postgres"]["status"] == "ok"
        assert body["checks"]["postgres"]["details"]["pgvector"]
        assert body["checks"]["redis"]["status"] == "ok"
        assert "change-me-app" not in resp.text
        assert db_url not in resp.text
