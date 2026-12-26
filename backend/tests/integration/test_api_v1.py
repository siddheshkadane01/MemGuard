"""Integration tests for the governed M10 REST API and anti-oracle behavior."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from memguard.api.app import create_app
from memguard.api.auth import get_auth_context
from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.providers.base import EmbeddingModelSpec
from memguard.storage.database import rls_transaction
from memguard.storage.models import Memory
from memguard.storage.repositories.embeddings import EmbeddingRepository

DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"
DEFAULT_MIGRATION_DB_URL = (
    "postgresql+asyncpg://memguard_owner:change-me-owner@127.0.0.1:5432/memguard"
)
TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
TENANT_TWO = UUID("00000000-0000-4000-8000-000000000002")
USER_ONE = UUID("00000000-0000-4000-8000-000000000011")
USER_TWO = UUID("00000000-0000-4000-8000-000000000012")
AGENT_ONE = UUID("00000000-0000-4000-8000-000000000021")
MODEL_KEY = "openai:text-embedding-3-small:v1"
SEED_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_data.py"


def _settings() -> Settings:
    return Settings(
        env="test",
        database_url=SecretStr(os.getenv("MEMGUARD_DATABASE_URL", DEFAULT_APP_DB_URL)),
        migration_database_url=SecretStr(
            os.getenv("MEMGUARD_MIGRATION_DATABASE_URL", DEFAULT_MIGRATION_DB_URL)
        ),
        api_key_pepper=SecretStr(
            os.getenv(
                "MEMGUARD_API_KEY_PEPPER",
                "integration-test-pepper-not-a-production-secret",
            )
        ),
    )


async def _seed(settings: Settings) -> None:
    environment = os.environ.copy()
    environment.update(
        {
            "MEMGUARD_ENV": "test",
            "MEMGUARD_DATABASE_URL": settings.database_url.get_secret_value(),
            "MEMGUARD_MIGRATION_DATABASE_URL": settings.migration_database_url.get_secret_value(),
            "MEMGUARD_API_KEY_PEPPER": settings.api_key_pepper.get_secret_value(),
        }
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(SEED_SCRIPT),
        env=environment,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode("utf-8")


def _context(tenant_id: UUID, user_id: UUID, agent_id: UUID | None) -> AuthContext:
    return AuthContext(tenant_id=tenant_id, user_id=user_id, agent_id=agent_id)


def _app(settings: Settings, context: AuthContext):
    app = create_app(settings)
    app.dependency_overrides[get_auth_context] = lambda: context
    return app


@pytest.mark.integration
async def test_api_v1_candidate_idempotency_crud_and_governance() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context(TENANT_ONE, USER_ONE, AGENT_ONE)
    app = _app(settings, context)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        idempotency_key = f"api-v1-candidate-{uuid4()}"
        payload = {
            "memory_type": "semantic",
            "volatility_class": "durable",
            "content": f"I prefer API testing {uuid4()}",
            "source_type": "api_test",
            "confidence": 0.95,
            "explicit_request": True,
        }
        first = await client.post(
            "/api/v1/memories/candidates",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        assert first.status_code == 201
        first_body = first.json()
        assert first_body["decision"]["status"] == "admitted"
        memory_id = first_body["decision"]["memory_id"]

        replay = await client.post(
            "/api/v1/memories/candidates",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        assert replay.status_code == 201
        assert replay.json()["candidate"]["id"] == first_body["candidate"]["id"]
        assert replay.json()["decision"]["reason"] == "idempotent_replay"

        listed = await client.get("/api/v1/memories?limit=10")
        assert listed.status_code == 200
        assert any(memory["id"] == memory_id for memory in listed.json())

        fetched = await client.get(f"/api/v1/memories/{memory_id}")
        assert fetched.status_code == 200
        assert fetched.json()["version"] == 1

        patched = await client.patch(
            f"/api/v1/memories/{memory_id}",
            json={
                "expected_version": 1,
                "change_reason": "API correction",
                "summary": "Preferred API testing summary",
            },
        )
        assert patched.status_code == 200
        assert patched.json()["version"] == 2

        stale = await client.patch(
            f"/api/v1/memories/{memory_id}",
            json={
                "expected_version": 1,
                "change_reason": "stale API correction",
                "summary": "stale",
            },
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "version_conflict"

        history = await client.get(f"/api/v1/memories/{memory_id}/history")
        assert history.status_code == 200
        assert len(history.json()) == 2
        assert {item["snapshot"]["version"] for item in history.json()} == {1}

        confirmed = await client.post(f"/api/v1/memories/{memory_id}/confirm")
        assert confirmed.status_code == 200
        flagged = await client.post(
            f"/api/v1/memories/{memory_id}/flag",
            json={"expected_version": 2, "reason": "Needs owner review"},
        )
        assert flagged.status_code == 200
        assert flagged.json()["status"] == "flagged"

        audit = await client.get("/api/v1/audit/events?limit=50")
        assert audit.status_code == 200
        event_types = {event["event_type"] for event in audit.json()}
        assert "memory.confirmed" in event_types
        assert "memory.updated" in event_types


@pytest.mark.integration
async def test_api_v1_search_and_uniform_cross_tenant_not_found() -> None:
    settings = _settings()
    await _seed(settings)
    memory_id = uuid4()
    search_token = uuid4().hex
    spec = EmbeddingModelSpec(
        model_key=MODEL_KEY,
        provider="openai",
        model_name="text-embedding-3-small",
        dimension=1536,
    )
    query_vector = [1.0] + [0.0] * 1535
    async with rls_transaction(
        _context(TENANT_ONE, USER_ONE, AGENT_ONE), settings=settings
    ) as session:
        memory = Memory(
            id=memory_id,
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            content=f"API search memory {search_token} about durable preferences",
            content_hash="a" * 64,
            confidence=0.9,
            trust_level=0.9,
        )
        session.add(memory)
        await session.flush()
        await EmbeddingRepository(session).upsert(
            memory.id,
            query_vector,
            spec=spec,
            context=_context(TENANT_ONE, USER_ONE, AGENT_ONE),
        )

    app_one = _app(settings, _context(TENANT_ONE, USER_ONE, AGENT_ONE))
    async with AsyncClient(transport=ASGITransport(app=app_one), base_url="http://test") as client:
        search = await client.post(
            "/api/v1/memories/search",
            json={
                "query_text": search_token,
                "query_vector": query_vector,
                "top_k": 5,
                "include_score_breakdown": True,
            },
        )
        assert search.status_code == 200
        assert search.json()[0]["memory"]["id"] == str(memory_id)
        assert search.json()[0]["text_rank"] is not None
        assert search.json()[0]["disposition"] in {"apply", "confirm", "ignore", "escalate"}
        assert "freshness" in search.json()[0]["score_breakdown"]

    app_two = _app(settings, _context(TENANT_TWO, USER_TWO, None))
    async with AsyncClient(transport=ASGITransport(app=app_two), base_url="http://test") as client:
        cross_tenant = await client.get(f"/api/v1/memories/{memory_id}")
        nonexistent_id = await client.get(f"/api/v1/memories/{uuid4()}")
        assert cross_tenant.status_code == 404
        assert nonexistent_id.status_code == 404
        cross_error = cross_tenant.json()["error"]
        nonexistent_error = nonexistent_id.json()["error"]
        assert cross_error["code"] == nonexistent_error["code"] == "not_found"
        assert cross_error["message"] == nonexistent_error["message"]
        assert cross_error["details"] == nonexistent_error["details"]
