"""Tenant-scoped candidate persistence and governed state transitions."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthorizationError, NotFoundError, ValidationError
from memguard.memory.types import (
    ActorRole,
    CandidateStatus,
    TransitionActor,
    validate_candidate_transition,
)
from memguard.storage.models import AuditEvent, MemoryCandidate
from memguard.storage.repositories.access import candidate_access_filter, has_admin_access


class CandidateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, candidate: MemoryCandidate) -> MemoryCandidate:
        self._session.add(candidate)
        await self._session.flush()
        return candidate

    async def get(
        self,
        candidate_id: UUID,
        *,
        context: AuthContext,
    ) -> MemoryCandidate | None:
        return await self._session.scalar(
            select(MemoryCandidate).where(
                MemoryCandidate.id == candidate_id,
                MemoryCandidate.tenant_id == context.tenant_id,
                candidate_access_filter(context),
            )
        )

    async def get_by_idempotency_key(
        self,
        idempotency_key: str,
        *,
        context: AuthContext,
    ) -> MemoryCandidate | None:
        return await self._session.scalar(
            select(MemoryCandidate).where(
                MemoryCandidate.idempotency_key == idempotency_key,
                MemoryCandidate.tenant_id == context.tenant_id,
                candidate_access_filter(context),
            )
        )

    async def transition(
        self,
        candidate_id: UUID,
        target: CandidateStatus,
        actor: TransitionActor,
        *,
        context: AuthContext | None = None,
        admitted_memory_id: UUID | None = None,
        decision_reason: str | None = None,
        policy_version: str | None = None,
        admission_score: float | None = None,
        score_breakdown: dict[str, object] | None = None,
        request_id: str | None = None,
    ) -> MemoryCandidate:
        if actor.role in {ActorRole.OWNER, ActorRole.ADMIN}:
            if context is None or actor.actor_id != context.user_id:
                raise AuthorizationError()
            if actor.role is ActorRole.ADMIN and not has_admin_access(context):
                raise AuthorizationError()
        elif actor.role is not ActorRole.SYSTEM:
            raise AuthorizationError()

        statement = select(MemoryCandidate).where(MemoryCandidate.id == candidate_id)
        if context is not None:
            statement = statement.where(
                MemoryCandidate.tenant_id == context.tenant_id,
                candidate_access_filter(context),
            )
        candidate = await self._session.scalar(statement.with_for_update())
        if candidate is None:
            raise NotFoundError()

        current = CandidateStatus(candidate.status)
        validate_candidate_transition(
            current,
            target,
            actor,
            owner_id=candidate.owner_id,
        )
        if target is CandidateStatus.ADMITTED:
            if admitted_memory_id is None:
                raise ValidationError("admitted_memory_id is required when admitting a candidate.")
            candidate.admitted_memory_id = admitted_memory_id
        elif admitted_memory_id is not None:
            raise ValidationError("admitted_memory_id is only valid for admitted candidates.")

        candidate.status = target.value
        if decision_reason is not None:
            candidate.decision_reason = decision_reason
        if policy_version is not None:
            candidate.policy_version = policy_version
        if admission_score is not None:
            candidate.admission_score = admission_score
        if score_breakdown is not None:
            candidate.score_breakdown = score_breakdown
        if current is CandidateStatus.NEEDS_REVIEW:
            candidate.reviewed_by = actor.actor_id
            candidate.reviewed_at = datetime.now(UTC)

        self._session.add(
            AuditEvent(
                tenant_id=candidate.tenant_id,
                candidate_id=candidate.id,
                actor_id=actor.actor_id,
                event_type="candidate.status_changed",
                event_data={
                    "from_status": current.value,
                    "to_status": target.value,
                    "actor_role": actor.role.value,
                },
                request_id=request_id,
            )
        )
        await self._session.flush()
        return candidate
