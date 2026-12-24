"""Integration tests for repository behavior and API-key authentication."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from memguard.core.api_keys import generate_api_key, hash_api_key
from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthenticationError, VersionConflictError
from memguard.memory.types import ActorRole, CandidateStatus, TransitionActor
from memguard.storage.database import rls_transaction
from memguard.storage.models import ApiKey, Memory, MemoryCandidate
from memguard.storage.repositories import (
    ApiKeyRepository,
    AuditRepository,
    CandidateRepository,
    MemoryRepository,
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
            os.getenv(
                "MEMGUARD_API_KEY_PEPPER",
                "integration-test-pepper-not-a-production-secret",
            )
        ),
    )


def _context(
    *,
    user_id: UUID = USER_ONE,
    agent_id: UUID | None = AGENT_ONE,
    roles: tuple[str, ...] = (),
    scopes: tuple[str, ...] = (),
) -> AuthContext:
    return AuthContext(
        tenant_id=TENANT_ONE,
        user_id=user_id,
        agent_id=agent_id,
        roles=roles,
        scopes=scopes,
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
async def test_memory_updates_snapshot_old_version_and_reject_stale_writes() -> None:
    settings = _settings()
    await _seed(settings)
    memory_id = uuid4()

    async with rls_transaction(_context(), settings=settings) as session:
        memory = Memory(
            id=memory_id,
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            subject_key="favorite-color",
            content="The favorite color is blue.",
            content_hash="a" * 64,
            confidence=0.9,
            trust_level=0.8,
            importance=0.7,
        )
        await MemoryRepository(session).add(memory)

    async with rls_transaction(_context(), settings=settings) as session:
        updated = await MemoryRepository(session).update(
            memory_id,
            expected_version=1,
            changes={
                "content": "The favorite color is green.",
                "content_hash": "b" * 64,
            },
            change_reason="Owner correction",
            actor=TransitionActor(ActorRole.OWNER, USER_ONE),
            context=_context(),
            request_id="memory-update-test",
        )
        assert updated.version == 2
        assert updated.content == "The favorite color is green."

    async with rls_transaction(_context(), settings=settings) as session:
        versions = await MemoryRepository(session).list_versions(
            memory_id,
            context=_context(),
        )
        assert len(versions) == 1
        assert versions[0].version_number == 1
        assert versions[0].snapshot["content"] == "The favorite color is blue."
        assert versions[0].change_reason == "Owner correction"
        events = await AuditRepository(session).list_for_memory(
            memory_id,
            context=_context(),
        )
        assert len(events) == 1
        assert events[0].event_data["from_version"] == 1
        assert events[0].event_data["to_version"] == 2
        with pytest.raises(VersionConflictError) as error:
            await MemoryRepository(session).update(
                memory_id,
                expected_version=1,
                changes={"summary": "stale write"},
                change_reason="stale update",
                actor=TransitionActor(ActorRole.OWNER, USER_ONE),
                context=_context(),
            )
        assert error.value.details == {"expected_version": 1, "actual_version": 2}

    async with rls_transaction(_context(), settings=settings) as session:
        persisted = await session.scalar(select(Memory).where(Memory.id == memory_id))
        assert persisted is not None
        assert persisted.version == 2
        assert persisted.summary is None

    other_owner_context = _context(user_id=uuid4(), agent_id=uuid4())
    async with rls_transaction(other_owner_context, settings=settings) as session:
        assert (
            await MemoryRepository(session).list_versions(
                memory_id,
                context=other_owner_context,
            )
            == []
        )
        assert (
            await AuditRepository(session).list_for_memory(
                memory_id,
                context=other_owner_context,
            )
            == []
        )


@pytest.mark.integration
async def test_candidate_review_transition_records_actor_and_audit_event() -> None:
    settings = _settings()
    await _seed(settings)
    candidate_id = uuid4()

    async with rls_transaction(_context(), settings=settings) as session:
        candidate = MemoryCandidate(
            id=candidate_id,
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            content="A candidate pending owner review.",
            content_hash="c" * 64,
            source_type="test",
            status=CandidateStatus.NEEDS_REVIEW.value,
        )
        await CandidateRepository(session).add(candidate)

    async with rls_transaction(_context(), settings=settings) as session:
        candidate = await CandidateRepository(session).transition(
            candidate_id,
            CandidateStatus.REJECTED,
            TransitionActor(ActorRole.OWNER, USER_ONE),
            context=_context(),
            decision_reason="Owner rejected the candidate.",
            request_id="candidate-review-test",
        )
        assert candidate.status == CandidateStatus.REJECTED.value
        assert candidate.reviewed_by == USER_ONE
        assert candidate.reviewed_at is not None
        events = await AuditRepository(session).list_for_candidate(
            candidate_id,
            context=_context(),
        )
        assert len(events) == 1
        assert events[0].event_data == {
            "from_status": CandidateStatus.NEEDS_REVIEW.value,
            "to_status": CandidateStatus.REJECTED.value,
            "actor_role": ActorRole.OWNER.value,
        }

    other_owner_context = _context(user_id=uuid4(), agent_id=uuid4())
    async with rls_transaction(other_owner_context, settings=settings) as session:
        assert (
            await AuditRepository(session).list_for_candidate(
                candidate_id,
                context=other_owner_context,
            )
            == []
        )


@pytest.mark.integration
async def test_memory_repository_enforces_owner_agent_and_tenant_shared_scopes() -> None:
    settings = _settings()
    await _seed(settings)
    owner_private_id = uuid4()
    agent_private_id = uuid4()
    tenant_shared_id = uuid4()
    memory_specs = (
        (owner_private_id, "user_private", USER_ONE, AGENT_ONE),
        (agent_private_id, "agent_private", USER_ONE, AGENT_ONE),
        (tenant_shared_id, "tenant_shared", USER_ONE, AGENT_ONE),
    )

    async with rls_transaction(_context(), settings=settings) as session:
        for memory_id, scope, owner_id, agent_id in memory_specs:
            await MemoryRepository(session).add(
                Memory(
                    id=memory_id,
                    tenant_id=TENANT_ONE,
                    owner_id=owner_id,
                    agent_id=agent_id,
                    scope=scope,
                    memory_type="semantic",
                    volatility_class="durable",
                    content=f"Test memory for {scope}.",
                    content_hash=(
                        "d" if scope == "user_private" else "e" if scope == "agent_private" else "f"
                    )
                    * 64,
                    confidence=0.9,
                    trust_level=0.8,
                    importance=0.7,
                )
            )

    async with rls_transaction(_context(), settings=settings) as session:
        repository = MemoryRepository(session)
        assert await repository.get(owner_private_id, context=_context()) is not None
        assert await repository.get(agent_private_id, context=_context()) is not None
        assert await repository.get(tenant_shared_id, context=_context()) is None

    other_owner_context = _context(user_id=uuid4(), agent_id=uuid4())
    async with rls_transaction(other_owner_context, settings=settings) as session:
        repository = MemoryRepository(session)
        assert await repository.get(owner_private_id, context=other_owner_context) is None
        assert await repository.get(agent_private_id, context=other_owner_context) is None

    shared_context = _context(scopes=("memory:tenant_shared",))
    async with rls_transaction(shared_context, settings=settings) as session:
        memory = await MemoryRepository(session).get(
            tenant_shared_id,
            context=shared_context,
        )
        assert memory is not None


@pytest.mark.integration
async def test_candidate_repository_hides_other_owners_within_tenant() -> None:
    settings = _settings()
    await _seed(settings)
    candidate_id = uuid4()
    candidate = MemoryCandidate(
        id=candidate_id,
        tenant_id=TENANT_ONE,
        owner_id=USER_ONE,
        agent_id=AGENT_ONE,
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        content="An owner-scoped candidate.",
        content_hash="9" * 64,
        source_type="test",
        status=CandidateStatus.PENDING.value,
    )

    async with rls_transaction(_context(), settings=settings) as session:
        await CandidateRepository(session).add(candidate)

    other_owner_context = _context(user_id=uuid4(), agent_id=uuid4())
    async with rls_transaction(other_owner_context, settings=settings) as session:
        assert (
            await CandidateRepository(session).get(
                candidate_id,
                context=other_owner_context,
            )
            is None
        )


@pytest.mark.integration
async def test_candidate_repository_enforces_agent_and_shared_scopes() -> None:
    settings = _settings()
    await _seed(settings)
    agent_private_id = uuid4()
    user_shared_id = uuid4()
    tenant_shared_id = uuid4()

    async with rls_transaction(_context(), settings=settings) as session:
        for candidate_id, scope in (
            (agent_private_id, "agent_private"),
            (user_shared_id, "user_shared_agents"),
            (tenant_shared_id, "tenant_shared"),
        ):
            await CandidateRepository(session).add(
                MemoryCandidate(
                    id=candidate_id,
                    tenant_id=TENANT_ONE,
                    owner_id=USER_ONE,
                    agent_id=AGENT_ONE,
                    scope=scope,
                    memory_type="semantic",
                    volatility_class="durable",
                    content=f"Candidate for {scope}.",
                    content_hash=uuid4().hex * 2,
                    source_type="test",
                    status=CandidateStatus.PENDING.value,
                )
            )

    other_agent_context = _context(agent_id=uuid4())
    async with rls_transaction(other_agent_context, settings=settings) as session:
        repository = CandidateRepository(session)
        assert await repository.get(agent_private_id, context=other_agent_context) is None
        assert await repository.get(user_shared_id, context=other_agent_context) is not None
        assert await repository.get(tenant_shared_id, context=other_agent_context) is None

    shared_context = _context(agent_id=uuid4(), scopes=("memory:tenant_shared",))
    async with rls_transaction(shared_context, settings=settings) as session:
        assert (
            await CandidateRepository(session).get(
                tenant_shared_id,
                context=shared_context,
            )
            is not None
        )


@pytest.mark.integration
async def test_api_key_auth_resolves_context_from_digest_and_rejects_revocation() -> None:
    settings = _settings()
    await _seed(settings)
    raw_key = generate_api_key()
    assert settings.api_key_pepper is not None
    digest = hash_api_key(raw_key, settings.api_key_pepper.get_secret_value())
    key_id = uuid4()

    assert settings.migration_database_url is not None
    owner_engine = create_async_engine(settings.migration_database_url.get_secret_value())
    owner_factory = async_sessionmaker(owner_engine, expire_on_commit=False)
    async with owner_factory() as session:
        async with session.begin():
            await session.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": str(TENANT_ONE)},
            )
            session.add(
                ApiKey(
                    id=key_id,
                    tenant_id=TENANT_ONE,
                    user_id=USER_ONE,
                    agent_id=AGENT_ONE,
                    key_hash=digest,
                    scopes=["memory:read", "memory:write"],
                )
            )
    await owner_engine.dispose()

    try:
        context = await ApiKeyRepository(settings).authenticate(
            raw_key,
            request_id="auth-test",
        )
        assert context.tenant_id == TENANT_ONE
        assert context.user_id == USER_ONE
        assert context.agent_id == AGENT_ONE
        assert context.roles == ("user",)
        assert context.scopes == ("memory:read", "memory:write")
        assert context.request_id == "auth-test"
        owner_engine = create_async_engine(
            settings.migration_database_url.get_secret_value(),
        )
        factory = async_sessionmaker(owner_engine, expire_on_commit=False)
        async with factory() as session:
            async with session.begin():
                await session.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": str(TENANT_ONE)},
                )
                result = await session.execute(
                    update(ApiKey)
                    .where(ApiKey.id == key_id)
                    .values(revoked_at=func.now())
                    .returning(ApiKey.id)
                )
                assert result.scalar_one_or_none() == key_id
        await owner_engine.dispose()

        with pytest.raises(AuthenticationError):
            await ApiKeyRepository(settings).authenticate(raw_key)
    finally:
        assert settings.migration_database_url is not None
        owner_engine = create_async_engine(
            settings.migration_database_url.get_secret_value(),
        )
        factory = async_sessionmaker(owner_engine, expire_on_commit=False)
        async with factory() as session:
            async with session.begin():
                await session.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": str(TENANT_ONE)},
                )
                api_key = await session.get(ApiKey, key_id)
                assert api_key is not None
                await session.delete(api_key)
        await owner_engine.dispose()
