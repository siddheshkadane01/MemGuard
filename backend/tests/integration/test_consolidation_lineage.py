"""Integration tests for idempotent consolidation and evidence lineage."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from memguard.consolidation.consolidator import consolidate_memories
from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import ValidationError
from memguard.storage.database import rls_transaction
from memguard.storage.models import (
    ConsolidationJob,
    Memory,
    MemoryEmbedding1536,
    MemoryRelation,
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
        api_key_pepper=SecretStr(
            os.getenv("MEMGUARD_API_KEY_PEPPER", "integration-test-pepper-not-a-production-secret")
        ),
    )


def _context() -> AuthContext:
    return AuthContext(tenant_id=TENANT_ONE, user_id=USER_ONE, agent_id=AGENT_ONE)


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


def _memory(*, memory_id: UUID, scope: str = "user_private") -> Memory:
    return Memory(
        id=memory_id,
        tenant_id=TENANT_ONE,
        owner_id=USER_ONE,
        agent_id=AGENT_ONE,
        scope=scope,
        memory_type="semantic",
        volatility_class="durable",
        subject_key="consolidation-topic",
        content=f"Evidence from source {memory_id}.",
        content_hash=uuid4().hex.ljust(64, "0"),
        confidence=0.8,
        trust_level=0.8,
        importance=0.6,
    )


@pytest.mark.integration
async def test_consolidation_is_idempotent_and_preserves_lineage() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context()
    first_id, second_id = uuid4(), uuid4()

    async with rls_transaction(context, settings=settings) as session:
        session.add_all([_memory(memory_id=first_id), _memory(memory_id=second_id)])
        await session.flush()
        first_job = await consolidate_memories(
            session,
            context=context,
            source_memory_ids=[first_id, second_id],
            idempotency_key=f"m15-{uuid4()}",
        )
        second_job = await consolidate_memories(
            session,
            context=context,
            source_memory_ids=[first_id, second_id],
            idempotency_key=first_job.idempotency_key,
        )
        assert second_job.id == first_job.id
        assert first_job.status == "completed"
        consolidated_id = UUID(first_job.result["consolidated_memory_id"])

        consolidated = await session.get(Memory, consolidated_id)
        assert consolidated is not None
        assert consolidated.status == "active"
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MemoryEmbedding1536)
                .where(MemoryEmbedding1536.memory_id == consolidated_id)
            )
            == 1
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MemoryRelation)
                .where(
                    MemoryRelation.from_memory_id == consolidated_id,
                    MemoryRelation.relation_type == "consolidated_from",
                )
            )
            == 2
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MemoryVersion)
                .where(MemoryVersion.memory_id == consolidated_id)
            )
            == 1
        )
        assert (await session.get(Memory, first_id)).status == "superseded"
        assert (await session.get(Memory, second_id)).status == "superseded"
        assert (
            await session.scalar(
                select(func.count())
                .select_from(ConsolidationJob)
                .where(ConsolidationJob.idempotency_key == first_job.idempotency_key)
            )
            == 1
        )


@pytest.mark.integration
async def test_consolidation_rejects_incompatible_scopes_before_mutation() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context()
    first_id, second_id = uuid4(), uuid4()

    async with rls_transaction(context, settings=settings) as session:
        session.add_all(
            [_memory(memory_id=first_id), _memory(memory_id=second_id, scope="agent_private")]
        )
        await session.flush()
        with pytest.raises(ValidationError):
            await consolidate_memories(
                session,
                context=context,
                source_memory_ids=[first_id, second_id],
                idempotency_key=f"m15-incompatible-{uuid4()}",
            )
        assert (await session.get(Memory, first_id)).status == "active"
        assert (await session.get(Memory, second_id)).status == "active"
