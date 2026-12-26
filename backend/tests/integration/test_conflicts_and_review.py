"""Integration coverage for non-destructive conflicts and explicit corrections."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.governance.conflicts import detect_and_record_conflicts
from memguard.memory.admission import AdmissionEngine
from memguard.memory.types import CandidateStatus
from memguard.storage.database import rls_transaction
from memguard.storage.models import (
    ConflictCase,
    Memory,
    MemoryCandidate,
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


def _memory(*, content: str, trust: float) -> Memory:
    return Memory(
        id=uuid4(),
        tenant_id=TENANT_ONE,
        owner_id=USER_ONE,
        agent_id=AGENT_ONE,
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        subject_key="preferred-editor",
        content=content,
        content_hash=uuid4().hex.ljust(64, "0"),
        confidence=0.9,
        trust_level=trust,
        importance=0.8,
    )


@pytest.mark.integration
async def test_untrusted_conflict_is_recorded_without_overwrite() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context()
    old = _memory(content="The preferred editor is Vim.", trust=0.95)
    new = _memory(content="The preferred editor is Emacs.", trust=0.20)

    async with rls_transaction(context, settings=settings) as session:
        session.add_all([old, new])
        await session.flush()
        detections = await detect_and_record_conflicts(session, new, context=context)
        assert len(detections) == 1
        case = await session.scalar(
            select(ConflictCase).where(ConflictCase.id == detections[0].case.id)
        )
        relation = await session.scalar(
            select(MemoryRelation).where(
                MemoryRelation.from_memory_id == new.id,
                MemoryRelation.to_memory_id == old.id,
                MemoryRelation.relation_type == "contradicts",
            )
        )
        assert case is not None
        assert case.status == "open"
        assert relation is not None

    async with rls_transaction(context, settings=settings) as session:
        persisted_old = await session.get(Memory, old.id)
        assert persisted_old is not None
        assert persisted_old.status == "active"


@pytest.mark.integration
async def test_explicit_correction_supersedes_and_preserves_snapshot() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context()
    old = _memory(content="The preferred editor is Vim.", trust=0.95)

    async with rls_transaction(context, settings=settings) as session:
        session.add(old)
        await session.flush()
        candidate = MemoryCandidate(
            id=uuid4(),
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            subject_key="preferred-editor",
            content="The preferred editor is Emacs.",
            content_hash=uuid4().hex.ljust(64, "0"),
            source_type="user_correction",
            source_authority=1.0,
            admission_score=0.9,
            status=CandidateStatus.NEEDS_REVIEW.value,
        )
        session.add(candidate)
        await session.flush()
        decision = await AdmissionEngine(session).review(
            candidate.id,
            context=context,
            decision="admit",
            reason="Explicit owner correction",
            explicit_correction=True,
            request_id="m13-explicit-correction",
        )
        assert decision.memory_id is not None

    async with rls_transaction(context, settings=settings) as session:
        persisted_old = await session.get(Memory, old.id)
        assert persisted_old is not None
        assert persisted_old.status == "superseded"
        snapshot = await session.scalar(
            select(MemoryVersion).where(
                MemoryVersion.memory_id == old.id,
                MemoryVersion.version_number == 1,
            )
        )
        supersedes = await session.scalar(
            select(MemoryRelation).where(
                MemoryRelation.to_memory_id == old.id,
                MemoryRelation.relation_type == "supersedes",
            )
        )
        assert snapshot is not None
        assert snapshot.snapshot["content"] == "The preferred editor is Vim."
        assert supersedes is not None
