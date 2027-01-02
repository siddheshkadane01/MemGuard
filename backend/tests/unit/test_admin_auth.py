"""Tests for single-owner admin JWT authentication."""

from typing import Annotated
from uuid import uuid4

import pytest
from fastapi import APIRouter, Depends
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from pydantic import ValidationError as PydanticValidationError

from memguard.api.admin_auth import AdminContext, require_admin
from memguard.api.app import create_app
from memguard.api.routes.admin import ApiKeyCreate
from memguard.core.config import Settings


def test_admin_key_payload_rejects_unsupported_scopes_and_naive_expiry() -> None:
    with pytest.raises(PydanticValidationError):
        ApiKeyCreate.model_validate(
            {"user_id": str(uuid4()), "name": "test key", "scopes": ["admin"]}
        )
    with pytest.raises(PydanticValidationError):
        ApiKeyCreate.model_validate(
            {
                "user_id": str(uuid4()),
                "name": "test key",
                "expires_at": "2030-01-01T00:00:00",
            }
        )


async def test_admin_login_issues_jwt_and_rejects_bad_credentials() -> None:
    app = create_app(
        Settings(
            env="test",
            admin_username="admin123",
            admin_password=SecretStr("test-password"),
            admin_jwt_secret=SecretStr("test-admin-jwt-secret-is-at-least-32"),
        )
    )
    test_router = APIRouter()

    @test_router.get("/__test/admin")
    async def protected_admin_route(
        context: Annotated[AdminContext, Depends(require_admin)],
    ) -> dict[str, str]:
        return {"username": context.username}

    app.include_router(test_router)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        rejected = await client.post(
            "/api/v1/admin/auth/login",
            json={"username": "admin123", "password": "wrong"},
        )
        assert rejected.status_code == 401

        accepted = await client.post(
            "/api/v1/admin/auth/login",
            json={"username": "admin123", "password": "test-password"},
        )
        assert accepted.status_code == 200
        token = accepted.json()["access_token"]
        assert "test-password" not in token

        protected = await client.get(
            "/__test/admin",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert protected.status_code == 200
        assert protected.json() == {"username": "admin123"}

        rejected_token = await client.get(
            "/__test/admin",
            headers={"Authorization": f"Bearer {token}tampered"},
        )
        assert rejected_token.status_code == 401


async def test_admin_routes_require_configured_bearer_token() -> None:
    app = create_app(Settings(env="test"))
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/admin/tenants/00000000-0000-0000-0000-000000000001")
        assert response.status_code == 401
