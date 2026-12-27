"""Canary-text erasure tests for every governed storage surface."""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthorizationError
from memguard.governance.erasure import request_erasure
from memguard.governance.policies import create_policy
from memguard.storage.database import rls_transaction
from memguard.storage.models import (
    AuditEvent,
    Memory,
    MemoryCandidate,
    MemoryEmbedding1536,
    MemoryRelation,
    MemorySource,
    MemoryVersion,
)

DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"
DEFAULT_MIGRATION_DB_URL = (
    "postgresql+asyncpg://memguard_owner:change-me-owner@127.0.0.1:5432/memguard"
)
TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
USER_ONE = UUID("00000000-0000-4000-8000-000000000011")
AGENT_ONE = UUID("00000000-0000-4000-8000-000000000021")
SEED_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_data.py"


def _settings() -> Settings:
    return Settings(
        env="test",
        database_url=SecretStr(os.getenv("MEMGUARD_DATABASE_URL", DEFAULT_APP_DB_URL)),
        migration_database_url=SecretStr(
            os.getenv("MEMGUARD_MIGRATION_DATABASE_URL", DEFAULT_MIGRATION_DB_URL)
        ),
        redis_url=os.getenv("MEMGUARD_REDIS_URL", "redis://127.0.0.1:6379/0"),
        api_key_pepper=SecretStr(
            os.getenv("MEMGUARD_API_KEY_PEPPER", "integration-test-pepper-not-a-production-secret")
        ),
    )


def _context(*, admin: bool = False) -> AuthContext:
    return AuthContext(
        tenant_id=TENANT_ONE,
        user_id=USER_ONE,
        agent_id=AGENT_ONE,
        roles=("user", "admin") if admin else ("user",),
        scopes=("memory:admin",) if admin else (),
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


@pytest.mark.integration
@pytest.mark.security
async def test_admin_only_policy_mutation_and_full_canary_erasure() -> None:
    settings = _settings()
    await _seed(settings)
    canary = f"M14-CANARY-{uuid4()}"
    context = _context()
    memory_id = uuid4()
    other_memory_id = uuid4()
    candidate_id = uuid4()

    async with rls_transaction(context, settings=settings) as session:
        with pytest.raises(AuthorizationError):
            await create_policy(
                session,
                context=context,
                values={"scope": "user_private", "metadata": {}},
            )
        policy = await create_policy(
            session,
            context=_context(admin=True),
            values={"scope": "user_private", "owner_id": USER_ONE, "metadata": {}},
        )
        assert policy.created_by == USER_ONE
        # The service accepts ORM field names; the policy mutation remains admin-gated.
        await session.delete(policy)
        await session.flush()

    async with rls_transaction(context, settings=settings) as session:
        memory = Memory(
            id=memory_id,
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            subject_key="erasure-canary",
            content=canary,
            content_hash="a" * 64,
            confidence=0.9,
            trust_level=0.8,
        )
        other_memory = Memory(
            id=other_memory_id,
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            subject_key="other",
            content="Retained memory.",
            content_hash="b" * 64,
            confidence=0.9,
            trust_level=0.8,
        )
        session.add_all([memory, other_memory])
        await session.flush()
        session.add_all(
            [
                MemoryCandidate(
                    id=candidate_id,
                    tenant_id=TENANT_ONE,
                    owner_id=USER_ONE,
                    agent_id=AGENT_ONE,
                    scope="user_private",
                    memory_type="semantic",
                    volatility_class="durable",
                    content=canary,
                    content_hash="a" * 64,
                    source_type="test",
                    status="admitted",
                    admitted_memory_id=memory_id,
                ),
                MemorySource(
                    tenant_id=TENANT_ONE,
                    memory_id=memory_id,
                    source_type="test",
                    source_ref=canary,
                    evidence_excerpt=canary,
                    source_authority=0.8,
                    content_hash="a" * 64,
                    observed_at=datetime.now(UTC),
                ),
                MemoryVersion(
                    tenant_id=TENANT_ONE,
                    memory_id=memory_id,
                    version_number=1,
                    snapshot={"content": canary},
                    change_reason="test",
                ),
                MemoryRelation(
                    tenant_id=TENANT_ONE,
                    from_memory_id=other_memory_id,
                    to_memory_id=memory_id,
                    relation_type="derived_from",
                    confidence=0.5,
                ),
                MemoryEmbedding1536(
                    id=uuid4(),
                    tenant_id=TENANT_ONE,
                    memory_id=memory_id,
                    model_key="openai:text-embedding-3-small:v1",
                    embedding=[0.0] * 1536,
                ),
                AuditEvent(
                    tenant_id=TENANT_ONE,
                    memory_id=memory_id,
                    event_type="security.canary.created",
                    event_data={"memory_id": str(memory_id)},
                ),
            ]
        )
        await session.flush()

        import redis.asyncio as redis

        cache = redis.from_url(settings.redis_url)
        await cache.set(f"memguard:memory:{memory_id}", canary)
        await cache.set(f"memguard:hash:{'a' * 64}", canary)
        await cache.aclose()

        erasure = await request_erasure(
            session,
            context=context,
            subject_type="memory",
            memory_id=memory_id,
            reason="User requested deletion of canary memory.",
            redis_url=settings.redis_url,
        )
        assert erasure.status == "completed"
        assert erasure.result["counts"]["memories"] == 1

    async with rls_transaction(context, settings=settings) as session:
        assert await session.get(Memory, memory_id) is None
        assert await session.get(MemoryCandidate, candidate_id) is None
        for model in (
            MemoryEmbedding1536,
            MemorySource,
            MemoryVersion,
        ):
            assert (
                await session.scalar(
                    select(func.count()).select_from(model).where(model.memory_id == memory_id)
                )
                == 0
            )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MemoryRelation)
                .where(
                    (MemoryRelation.from_memory_id == memory_id)
                    | (MemoryRelation.to_memory_id == memory_id)
                )
            )
            == 0
        )
        audits = list((await session.scalars(select(AuditEvent))).all())
        assert audits
        assert canary not in json.dumps([event.event_data for event in audits])
        assert await session.get(Memory, other_memory_id) is not None

    import redis.asyncio as redis

    cache = redis.from_url(settings.redis_url)
    assert await cache.get(f"memguard:memory:{memory_id}") is None
    assert await cache.get(f"memguard:hash:{'a' * 64}") is None
    await cache.aclose()
