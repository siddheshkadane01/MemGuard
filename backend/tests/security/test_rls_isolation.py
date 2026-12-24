"""Non-superuser tenant-isolation and append-only audit tests."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.storage.database import get_runtime_engine, rls_transaction
from memguard.storage.models import AuditEvent, Memory, MemoryCandidate

DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"
DEFAULT_MIGRATION_DB_URL = (
    "postgresql+asyncpg://memguard_owner:change-me-owner@127.0.0.1:5432/memguard"
)
TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
TENANT_TWO = UUID("00000000-0000-4000-8000-000000000002")
USER_ONE = UUID("00000000-0000-4000-8000-000000000011")
USER_TWO = UUID("00000000-0000-4000-8000-000000000012")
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
            os.getenv(
                "MEMGUARD_API_KEY_PEPPER",
                "integration-test-pepper-not-a-production-secret",
            )
        ),
    )


def _context(tenant_id: UUID, user_id: UUID) -> AuthContext:
    return AuthContext(
        tenant_id=tenant_id,
        user_id=user_id,
        agent_id=AGENT_ONE if tenant_id == TENANT_ONE else None,
    )


def _candidate(tenant_id: UUID, owner_id: UUID) -> MemoryCandidate:
    return MemoryCandidate(
        tenant_id=tenant_id,
        owner_id=owner_id,
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        content="Tenant isolation fixture.",
        content_hash=uuid4().hex * 2,
        source_type="test",
    )


async def _seed(settings: Settings) -> None:
    assert settings.database_url is not None
    assert settings.migration_database_url is not None
    assert settings.api_key_pepper is not None
    environment = os.environ.copy()
    environment.update(
        {
            "MEMGUARD_ENV": "test",
            "MEMGUARD_DATABASE_URL": settings.database_url.get_secret_value(),
            "MEMGUARD_MIGRATION_DATABASE_URL": (settings.migration_database_url.get_secret_value()),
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
async def test_rls_hides_unscoped_and_cross_tenant_records_and_rejects_spoofing() -> None:
    settings = _settings()
    await _seed(settings)
    assert settings.database_url is not None
    candidate_id = uuid4()
    memory_id = uuid4()

    async with rls_transaction(_context(TENANT_ONE, USER_ONE), settings=settings) as session:
        candidate = _candidate(TENANT_ONE, USER_ONE)
        candidate.id = candidate_id
        session.add(candidate)
        session.add(
            Memory(
                id=memory_id,
                tenant_id=TENANT_ONE,
                owner_id=USER_ONE,
                agent_id=AGENT_ONE,
                scope="user_private",
                memory_type="semantic",
                volatility_class="durable",
                content="Tenant isolation memory fixture.",
                content_hash=uuid4().hex * 2,
                confidence=0.9,
                trust_level=0.8,
            )
        )
        await session.flush()

    engine = get_runtime_engine(settings.database_url.get_secret_value())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            assert await session.scalar(text("SELECT current_user")) == "memguard_app"
            assert await session.scalar(select(func.count()).select_from(MemoryCandidate)) == 0
            assert await session.scalar(select(func.count()).select_from(Memory)) == 0

    async with rls_transaction(_context(TENANT_TWO, USER_TWO), settings=settings) as session:
        assert await session.get(MemoryCandidate, candidate_id) is None
        assert await session.get(Memory, memory_id) is None
        result = await session.execute(
            update(MemoryCandidate)
            .where(MemoryCandidate.id == candidate_id)
            .values(content="cross-tenant update")
            .returning(MemoryCandidate.id)
        )
        assert result.scalars().all() == []
        result = await session.execute(
            delete(MemoryCandidate)
            .where(MemoryCandidate.id == candidate_id)
            .returning(MemoryCandidate.id)
        )
        assert result.scalars().all() == []
        result = await session.execute(
            update(Memory)
            .where(Memory.id == memory_id)
            .values(content="cross-tenant update")
            .returning(Memory.id)
        )
        assert result.scalars().all() == []
    with pytest.raises(DBAPIError):
        async with rls_transaction(_context(TENANT_TWO, USER_TWO), settings=settings) as session:
            session.add(_candidate(TENANT_ONE, USER_ONE))
            await session.flush()


@pytest.mark.integration
@pytest.mark.security
async def test_audit_events_cannot_be_updated_or_deleted_by_runtime_role() -> None:
    settings = _settings()
    await _seed(settings)
    event_id = uuid4()

    async with rls_transaction(_context(TENANT_ONE, USER_ONE), settings=settings) as session:
        session.add(
            AuditEvent(
                id=event_id,
                tenant_id=TENANT_ONE,
                event_type="security.test",
                event_data={"fixture": True},
            )
        )
        await session.flush()

    with pytest.raises(DBAPIError):
        async with rls_transaction(_context(TENANT_ONE, USER_ONE), settings=settings) as session:
            await session.execute(
                update(AuditEvent)
                .where(AuditEvent.id == event_id)
                .values(event_data={"mutated": True})
            )

    with pytest.raises(DBAPIError):
        async with rls_transaction(_context(TENANT_ONE, USER_ONE), settings=settings) as session:
            await session.execute(delete(AuditEvent).where(AuditEvent.id == event_id))

    async with rls_transaction(_context(TENANT_ONE, USER_ONE), settings=settings) as session:
        persisted = await session.get(AuditEvent, event_id)
        assert persisted is not None
        assert persisted.event_data == {"fixture": True}
