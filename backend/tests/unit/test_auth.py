"""Tests for the API-key authentication dependency."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from pytest import MonkeyPatch

from memguard.api import auth as auth_module
from memguard.api.app import REQUEST_ID_HEADER, create_app
from memguard.api.auth import get_auth_context
from memguard.core.config import Settings
from memguard.core.context import AuthContext


async def test_auth_dependency_requires_bearer_and_returns_trusted_context(
    monkeypatch: MonkeyPatch,
) -> None:
    expected_context = AuthContext(
        tenant_id=uuid4(),
        user_id=uuid4(),
        agent_id=None,
        scopes=("memory:read",),
        request_id="request-from-test",
    )
    captured: dict[str, str] = {}

    class StubApiKeyRepository:
        def __init__(self, settings: Settings) -> None:
            self._settings = settings

        async def authenticate(
            self,
            raw_key: str,
            *,
            request_id: str = "",
        ) -> AuthContext:
            assert self._settings.api_key_pepper is not None
            captured["raw_key"] = raw_key
            captured["request_id"] = request_id
            return expected_context

    monkeypatch.setattr(auth_module, "ApiKeyRepository", StubApiKeyRepository)
    app = create_app(
        Settings(
            env="test",
            api_key_pepper=SecretStr("test-only-pepper"),
        )
    )
    router = APIRouter()

    @router.get("/__test/auth")
    async def check_auth(
        context: Annotated[AuthContext, Depends(get_auth_context)],
    ) -> dict[str, str]:
        return {
            "tenant_id": str(context.tenant_id),
            "request_id": context.request_id,
        }

    app.include_router(router)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        missing = await client.get("/__test/auth")
        assert missing.status_code == 401

        invalid_scheme = await client.get(
            "/__test/auth",
            headers={"Authorization": "Basic not-a-key"},
        )
        assert invalid_scheme.status_code == 401

        accepted = await client.get(
            "/__test/auth",
            headers={
                "Authorization": "Bearer mg_live_test-key",
                REQUEST_ID_HEADER: "request-from-test",
            },
        )
        assert accepted.status_code == 200
        assert accepted.json() == {
            "tenant_id": str(expected_context.tenant_id),
            "request_id": expected_context.request_id,
        }

    assert captured == {
        "raw_key": "mg_live_test-key",
        "request_id": "request-from-test",
    }
