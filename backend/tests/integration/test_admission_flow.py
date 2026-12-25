"""Integration tests for M08 candidate admission and provenance persistence."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.memory.admission import AdmissionEngine
from memguard.memory.types import CandidateStatus
from memguard.storage.database import rls_transaction
from memguard.storage.models import AuditEvent, Memory, MemoryCandidate, MemorySource, MemoryVersion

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
            os.getenv(
                "MEMGUARD_API_KEY_PEPPER",
                "integration-test-pepper-not-a-production-secret",
            )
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


def _candidate(*, status: str = "pending", content: str | None = None) -> MemoryCandidate:
    resolved_content = content or f"User prefers Vim {uuid4()}"
    return MemoryCandidate(
        id=uuid4(),
        tenant_id=TENANT_ONE,
        owner_id=USER_ONE,
        agent_id=AGENT_ONE,
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        content=resolved_content,
        content_hash="0" * 64,
        source_type="user_turn",
        evidence_excerpt="User stated a preference.",
        source_authority=0.9,
        status=status,
        admission_score=0.95,
    )


@pytest.mark.integration
async def test_admission_creates_memory_source_version_and_audit() -> None:
    settings = _settings()
    await _seed(settings)
    candidate = _candidate()

    async with rls_transaction(_context(), settings=settings) as session:
        session.add(candidate)
        await session.flush()
        decision = await AdmissionEngine(session).admit(
            candidate.id,
            context=_context(),
            explicit_request=True,
            request_id="admission-test",
        )
        assert decision.status is CandidateStatus.ADMITTED
        assert decision.memory_id is not None

        memory = await session.scalar(select(Memory).where(Memory.id == decision.memory_id))
        assert memory is not None
        assert memory.status == "active"
        assert memory.content_hash != "0" * 64
        assert (
            await session.scalar(select(MemorySource).where(MemorySource.memory_id == memory.id))
        ) is not None
        assert (
            await session.scalar(select(MemoryVersion).where(MemoryVersion.memory_id == memory.id))
        ) is not None
        audit = await session.scalars(
            select(AuditEvent).where(AuditEvent.candidate_id == candidate.id)
        )
        assert any(event.event_type == "candidate.admission_decided" for event in audit)


@pytest.mark.integration
async def test_admission_rejects_volatile_and_marks_exact_duplicates() -> None:
    settings = _settings()
    await _seed(settings)
    volatile = _candidate()
    volatile.volatility_class = "volatile_ephemeral"

    async with rls_transaction(_context(), settings=settings) as session:
        session.add(volatile)
        await session.flush()
        rejected = await AdmissionEngine(session).admit(volatile.id, context=_context())
        assert rejected.status is CandidateStatus.REJECTED

        duplicate_content = f"Same memory {uuid4()}"
        existing = _candidate(content=duplicate_content)
        session.add(existing)
        await session.flush()
        first = await AdmissionEngine(session).admit(
            existing.id,
            context=_context(),
            explicit_request=True,
        )
        assert first.status is CandidateStatus.ADMITTED

        duplicate = _candidate(content=f"  {duplicate_content.upper().replace(' ', '   ')} ")
        session.add(duplicate)
        await session.flush()
        repeated = await AdmissionEngine(session).admit(duplicate.id, context=_context())
        assert repeated.status is CandidateStatus.DUPLICATE
        assert repeated.memory_id == first.memory_id
        sources = await session.scalars(
            select(MemorySource).where(MemorySource.memory_id == first.memory_id)
        )
        assert sum(source.source_type == "duplicate_confirmation" for source in sources) == 1


@pytest.mark.integration
async def test_time_bounded_admission_requires_future_validity() -> None:
    settings = _settings()
    await _seed(settings)
    candidate = _candidate()
    candidate.volatility_class = "time_bounded"

    async with rls_transaction(_context(), settings=settings) as session:
        session.add(candidate)
        await session.flush()
        rejected = await AdmissionEngine(session).admit(candidate.id, context=_context())
        assert rejected.status is CandidateStatus.REJECTED

        candidate_two = _candidate(content=f"Temporary sprint goal {uuid4()}")
        candidate_two.volatility_class = "time_bounded"
        candidate_two.admission_score = 1.0
        session.add(candidate_two)
        await session.flush()
        admitted = await AdmissionEngine(session).admit(
            candidate_two.id,
            context=_context(),
            explicit_request=True,
            valid_until=datetime.now(UTC) + timedelta(days=7),
        )
        assert admitted.status is CandidateStatus.ADMITTED
