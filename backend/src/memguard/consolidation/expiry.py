"""Explicitly scoped expiry and review revalidation sweeps."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.memory.types import ActorRole, CandidateStatus, TransitionActor
from memguard.storage.models import Memory, MemoryCandidate
from memguard.storage.repositories.candidates import CandidateRepository
from memguard.storage.repositories.memories import MemoryRepository


async def run_expiry_sweep(
    session: AsyncSession,
    *,
    context: AuthContext,
    now: datetime | None = None,
    review_ttl: timedelta = timedelta(days=7),
) -> dict[str, int]:
    current = now or datetime.now(UTC)
    expired_memories = list(
        (
            await session.scalars(
                select(Memory)
                .where(
                    Memory.tenant_id == context.tenant_id,
                    Memory.status == "active",
                    Memory.expires_at.is_not(None),
                    Memory.expires_at <= current,
                )
                .with_for_update()
            )
        ).all()
    )
    for memory in expired_memories:
        await MemoryRepository(session).update(
            memory.id,
            expected_version=memory.version,
            changes={"status": "expired"},
            change_reason="Automated expiry sweep",
            actor=TransitionActor(ActorRole.SYSTEM),
            context=None,
            request_id=context.request_id,
        )
    cutoff = current - review_ttl
    candidates = list(
        (
            await session.scalars(
                select(MemoryCandidate)
                .where(
                    MemoryCandidate.tenant_id == context.tenant_id,
                    MemoryCandidate.status == CandidateStatus.NEEDS_REVIEW.value,
                    MemoryCandidate.updated_at <= cutoff,
                )
                .with_for_update()
            )
        ).all()
    )
    for candidate in candidates:
        await CandidateRepository(session).transition(
            candidate.id,
            CandidateStatus.EXPIRED,
            TransitionActor(ActorRole.SYSTEM),
            context=context,
            decision_reason="Review TTL elapsed",
            request_id=context.request_id,
        )
    await session.flush()
    return {"memories_expired": len(expired_memories), "candidates_expired": len(candidates)}
