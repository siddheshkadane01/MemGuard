"""Unit tests for Settings, log redaction, health endpoint, and error envelopes."""

import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from memguard import __version__
from memguard.api.app import REQUEST_ID_HEADER, create_app
from memguard.core.config import Settings
from memguard.core.exceptions import ConflictError, NotFoundError
from memguard.core.logging import REDACTED_VALUE, redact_sensitive_fields


def test_settings_defaults_and_bounds() -> None:
    settings = Settings(env="test")
    assert settings.service_name == "memguard"
    assert settings.embedding_dimension == 1536
    assert settings.default_memory_scope == "user_private"
    assert settings.async_writeback is True

    with pytest.raises(PydanticValidationError):
        Settings(env="test", max_top_k=0)

    with pytest.raises(PydanticValidationError):
        Settings(env="test", embedding_dimension=-1)


def test_settings_require_secrets_in_staging_and_prod() -> None:
    with pytest.raises(PydanticValidationError, match="MEMGUARD_DATABASE_URL"):
        Settings(env="prod", database_url=None, api_key_pepper="a" * 32)

    with pytest.raises(PydanticValidationError, match="MEMGUARD_API_KEY_PEPPER"):
        Settings(
            env="staging",
            database_url="postgresql+asyncpg://memguard_app:pw@db:5432/memguard",
            api_key_pepper="too-short",
        )

    valid = Settings(
        env="prod",
        database_url="postgresql+asyncpg://memguard_app:pw@db:5432/memguard",
        api_key_pepper="s" * 40,
    )
    assert valid.database_url is not None
    assert "pw" not in repr(valid.database_url)


def test_redact_sensitive_fields_recursive() -> None:
    event = {
        "event": "test",
        "api_key": "sk-secret",
        "Authorization": "Bearer abc",
        "nested": {
            "user_id": "u-1",
            "password": "hunter2",
            "items": [{"client_secret": "xyz", "ok": True}],
        },
        "database_url": "postgresql+asyncpg://user:pass@host/db",
    }
    cleaned = redact_sensitive_fields(None, "info", dict(event))

    assert cleaned["event"] == "test"
    assert cleaned["api_key"] == REDACTED_VALUE
    assert cleaned["Authorization"] == REDACTED_VALUE
    assert cleaned["database_url"] == REDACTED_VALUE
    assert cleaned["nested"]["user_id"] == "u-1"
    assert cleaned["nested"]["password"] == REDACTED_VALUE
    assert cleaned["nested"]["items"][0]["client_secret"] == REDACTED_VALUE
    assert cleaned["nested"]["items"][0]["ok"] is True


async def test_health_live_returns_200_and_safe_request_id() -> None:
    app = create_app(Settings(env="test", log_format="json"))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            "/api/v1/health/live",
            headers={REQUEST_ID_HEADER: "req-123.abc"},
        )
        assert resp.status_code == 200
        assert resp.headers[REQUEST_ID_HEADER] == "req-123.abc"
        assert resp.json() == {
            "status": "ok",
            "service": "memguard",
            "version": __version__,
            "env": "test",
        }

        # Unsafe request IDs must be replaced to prevent log/header injection.
        unsafe_resp = await client.get(
            "/api/v1/health/live",
            headers={REQUEST_ID_HEADER: "bad value with spaces!"},
        )
        assert unsafe_resp.status_code == 200
        assert unsafe_resp.headers[REQUEST_ID_HEADER] != "bad value with spaces!"


async def test_standard_error_envelopes_and_no_leakage() -> None:
    app = create_app(Settings(env="test"))

    class SamplePayload(BaseModel):
        top_k: int

    test_router = APIRouter()

    @test_router.get("/__test/not-found")
    async def raise_not_found() -> None:
        raise NotFoundError()

    @test_router.get("/__test/conflict")
    async def raise_conflict() -> None:
        raise ConflictError("Version mismatch.", details={"expected_version": 2})

    @test_router.post("/__test/validate")
    async def validate_body(payload: SamplePayload) -> SamplePayload:
        return payload

    @test_router.get("/__test/boom")
    async def raise_boom() -> None:
        raise RuntimeError("sensitive internal db trace")

    app.include_router(test_router)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_404 = await client.get("/__test/not-found")
        assert r_404.status_code == 404
        assert r_404.json()["error"]["code"] == "not_found"
        assert r_404.json()["error"]["message"] == "Resource not found."
        assert r_404.json()["error"]["request_id"] == r_404.headers[REQUEST_ID_HEADER]

        r_unknown = await client.get("/does-not-exist")
        assert r_unknown.status_code == 404
        assert r_unknown.json()["error"] == {
            "code": "not_found",
            "message": "Resource not found.",
            "request_id": r_unknown.headers[REQUEST_ID_HEADER],
            "details": {},
        }

        r_409 = await client.get("/__test/conflict")
        assert r_409.status_code == 409
        assert r_409.json()["error"]["details"] == {"expected_version": 2}

        r_422 = await client.post("/__test/validate", json={"top_k": "sk-live-secret-input"})
        assert r_422.status_code == 422
        assert r_422.json()["error"]["code"] == "validation_error"
        assert "sk-live-secret-input" not in r_422.text

        r_500 = await client.get("/__test/boom")
        assert r_500.status_code == 500
        assert r_500.json()["error"]["code"] == "internal_error"
        assert "sensitive internal db trace" not in r_500.text


async def test_health_ready_unit_states(monkeypatch: pytest.MonkeyPatch) -> None:
    from memguard.api.routes import health as health_module
    from memguard.api.routes.health import DependencyStatus

    app = create_app(
        Settings(
            env="test",
            database_url="postgresql+asyncpg://u:supersecret@localhost:5432/memguard",
            redis_url="redis://localhost:6379/0",
        )
    )
    transport = ASGITransport(app=app)

    async def ok_pg(_url: str | None) -> DependencyStatus:
        return DependencyStatus(status="ok", details={"pgvector": "0.8.0"})

    async def err_redis(_url: str | None) -> DependencyStatus:
        return DependencyStatus(status="error", details={"reason": "unavailable"})

    async def ok_redis(_url: str | None) -> DependencyStatus:
        return DependencyStatus(status="ok")

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        monkeypatch.setattr(health_module, "probe_postgres", ok_pg)
        monkeypatch.setattr(health_module, "probe_redis", err_redis)
        degraded = await client.get("/api/v1/health/ready")
        assert degraded.status_code == 503
        assert degraded.json()["status"] == "degraded"
        assert "supersecret" not in degraded.text

        monkeypatch.setattr(health_module, "probe_redis", ok_redis)
        ready = await client.get("/api/v1/health/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ok"
        assert ready.json()["checks"]["postgres"]["details"]["pgvector"] == "0.8.0"
