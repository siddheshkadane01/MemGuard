"""Integration tests for M09 filtered vector and full-text retrieval."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import ValidationError
from memguard.memory.retrieval import search_memories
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


def _context(tenant_id: UUID, user_id: UUID, agent_id: UUID | None) -> AuthContext:
    return AuthContext(tenant_id=tenant_id, user_id=user_id, agent_id=agent_id)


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


def _vector(*, first: float = 1.0) -> list[float]:
    values = [0.0] * 1536
    values[0] = first
    return values


def _memory(
    *,
    tenant_id: UUID,
    owner_id: UUID,
    content: str,
    status: str = "active",
    valid_from: datetime | None = None,
    valid_until: datetime | None = None,
    expires_at: datetime | None = None,
) -> Memory:
    return Memory(
        id=uuid4(),
        tenant_id=tenant_id,
        owner_id=owner_id,
        agent_id=AGENT_ONE if tenant_id == TENANT_ONE else None,
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        content=content,
        content_hash=f"{uuid4().hex}{uuid4().hex}",
        confidence=0.9,
        trust_level=0.9,
        status=status,
        valid_from=valid_from,
        valid_until=valid_until,
        expires_at=expires_at,
    )


@pytest.mark.integration
async def test_filtered_vector_recall_handles_tenant_skew_and_hard_validity_filters() -> None:
    settings = _settings()
    await _seed(settings)
    spec = EmbeddingModelSpec(
        model_key=MODEL_KEY,
        provider="openai",
        model_name="text-embedding-3-small",
        dimension=1536,
    )
    now = datetime.now(UTC)

    async with rls_transaction(
        _context(TENANT_ONE, USER_ONE, AGENT_ONE), settings=settings
    ) as session:
        repository = EmbeddingRepository(session)
        for index in range(95):
            memory = _memory(
                tenant_id=TENANT_ONE,
                owner_id=USER_ONE,
                content=f"Acme private memory {index}",
            )
            session.add(memory)
            await session.flush()
            await repository.upsert(
                memory.id,
                _vector(first=0.8),
                spec=spec,
                context=_context(TENANT_ONE, USER_ONE, AGENT_ONE),
            )

    async with rls_transaction(_context(TENANT_TWO, USER_TWO, None), settings=settings) as session:
        repository = EmbeddingRepository(session)
        for index in range(5):
            memory = _memory(
                tenant_id=TENANT_TWO,
                owner_id=USER_TWO,
                content=f"Zenith private memory {index}",
            )
            session.add(memory)
            await session.flush()
            await repository.upsert(
                memory.id,
                _vector(),
                spec=spec,
                context=_context(TENANT_TWO, USER_TWO, None),
            )

        expired = _memory(
            tenant_id=TENANT_TWO,
            owner_id=USER_TWO,
            content="Zenith expired memory",
            valid_from=now - timedelta(days=2),
            valid_until=now - timedelta(days=1),
        )
        session.add(expired)
        await session.flush()
        await repository.upsert(
            expired.id,
            _vector(),
            spec=spec,
            context=_context(TENANT_TWO, USER_TWO, None),
        )

        flagged = _memory(
            tenant_id=TENANT_TWO,
            owner_id=USER_TWO,
            content="Zenith flagged memory",
            status="flagged",
        )
        session.add(flagged)
        await session.flush()

        results = await search_memories(
            session,
            _vector(),
            model_key=MODEL_KEY,
            context=_context(TENANT_TWO, USER_TWO, None),
            query_text="Zenith private memory",
            top_k=5,
        )
        assert len(results) == 5
        assert {result.memory.tenant_id for result in results} == {TENANT_TWO}
        assert all("Zenith private memory" in result.memory.content for result in results)
        assert all(result.vector_rank is not None for result in results)
        assert all(result.text_rank is not None for result in results)
        assert all(result.memory.status == "active" for result in results)
        assert expired.id not in {result.memory.id for result in results}
        assert flagged.id not in {result.memory.id for result in results}


@pytest.mark.integration
async def test_embedding_repository_rejects_wrong_dimension() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context(TENANT_ONE, USER_ONE, AGENT_ONE)
    spec = EmbeddingModelSpec(
        model_key=MODEL_KEY,
        provider="openai",
        model_name="text-embedding-3-small",
        dimension=1536,
    )
    async with rls_transaction(context, settings=settings) as session:
        memory = _memory(tenant_id=TENANT_ONE, owner_id=USER_ONE, content="Dimension check")
        session.add(memory)
        await session.flush()
        with pytest.raises(ValidationError, match="dimension"):
            await EmbeddingRepository(session).upsert(
                memory.id,
                [0.0] * 3,
                spec=spec,
                context=context,
            )
