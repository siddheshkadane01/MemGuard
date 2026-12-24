"""Lifecycle states and authority checks for governed memories."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from memguard.core.exceptions import AuthorizationError, StateTransitionError


class CandidateStatus(StrEnum):
    PENDING = "pending"
    ADMITTED = "admitted"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"
    DUPLICATE = "duplicate"
    EXPIRED = "expired"


class MemoryStatus(StrEnum):
    ACTIVE = "active"
    FLAGGED = "flagged"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
    ARCHIVED = "archived"
    DELETED = "deleted"


class ActorRole(StrEnum):
    SYSTEM = "system"
    WORKER = "worker"
    GOVERNANCE = "governance"
    OWNER = "owner"
    ADMIN = "admin"
    AGENT = "agent"
    ERASURE_JOB = "erasure_job"
    REVALIDATION = "revalidation"


@dataclass(frozen=True, slots=True)
class TransitionActor:
    role: ActorRole
    actor_id: UUID | None = None


def _require_owner_or_admin(actor: TransitionActor, owner_id: UUID) -> None:
    if actor.role is ActorRole.ADMIN:
        if actor.actor_id is None:
            raise AuthorizationError("An administrator identity is required.")
        return
    if actor.role is ActorRole.OWNER and actor.actor_id == owner_id:
        return
    raise AuthorizationError()


def validate_candidate_transition(
    current: CandidateStatus,
    target: CandidateStatus,
    actor: TransitionActor,
    *,
    owner_id: UUID,
) -> None:
    """Validate candidate lifecycle transitions and their trusted actor."""
    if current is CandidateStatus.PENDING and target in {
        CandidateStatus.ADMITTED,
        CandidateStatus.REJECTED,
        CandidateStatus.NEEDS_REVIEW,
        CandidateStatus.DUPLICATE,
        CandidateStatus.EXPIRED,
    }:
        if actor.role is not ActorRole.SYSTEM:
            raise AuthorizationError()
        return

    if current is CandidateStatus.NEEDS_REVIEW and target is CandidateStatus.EXPIRED:
        if actor.role is not ActorRole.SYSTEM:
            raise AuthorizationError()
        return

    if current is CandidateStatus.NEEDS_REVIEW and target in {
        CandidateStatus.ADMITTED,
        CandidateStatus.REJECTED,
    }:
        _require_owner_or_admin(actor, owner_id)
        return

    raise StateTransitionError(
        f"Candidate cannot transition from {current.value} to {target.value}."
    )


def validate_memory_transition(
    current: MemoryStatus,
    target: MemoryStatus,
    actor: TransitionActor,
    *,
    owner_id: UUID,
) -> None:
    """Validate canonical memory lifecycle transitions and actor authority."""
    allowed_roles: set[ActorRole]
    if target is MemoryStatus.DELETED and current is not MemoryStatus.DELETED:
        if actor.role in {ActorRole.OWNER, ActorRole.ADMIN}:
            _require_owner_or_admin(actor, owner_id)
            return
        if actor.role is ActorRole.ERASURE_JOB:
            return
        raise AuthorizationError()

    if current is MemoryStatus.ACTIVE and target is MemoryStatus.FLAGGED:
        allowed_roles = {
            ActorRole.SYSTEM,
            ActorRole.WORKER,
            ActorRole.OWNER,
            ActorRole.ADMIN,
            ActorRole.AGENT,
        }
    elif current in {MemoryStatus.ACTIVE, MemoryStatus.FLAGGED} and (
        target is MemoryStatus.SUPERSEDED
    ):
        allowed_roles = {ActorRole.GOVERNANCE, ActorRole.OWNER, ActorRole.ADMIN}
    elif current is MemoryStatus.ACTIVE and target is MemoryStatus.EXPIRED:
        allowed_roles = {ActorRole.SYSTEM, ActorRole.WORKER}
    elif current is MemoryStatus.ACTIVE and target is MemoryStatus.ARCHIVED:
        allowed_roles = {ActorRole.SYSTEM, ActorRole.WORKER, ActorRole.ADMIN}
    elif current is MemoryStatus.FLAGGED and target is MemoryStatus.ARCHIVED:
        allowed_roles = {ActorRole.SYSTEM, ActorRole.ADMIN}
    elif current in {MemoryStatus.SUPERSEDED, MemoryStatus.EXPIRED} and (
        target is MemoryStatus.ARCHIVED
    ):
        allowed_roles = {ActorRole.SYSTEM, ActorRole.WORKER, ActorRole.ADMIN}
    elif current in {MemoryStatus.EXPIRED, MemoryStatus.FLAGGED} and (
        target is MemoryStatus.ACTIVE
    ):
        allowed_roles = {
            ActorRole.OWNER,
            ActorRole.ADMIN,
            ActorRole.REVALIDATION,
        }
    else:
        raise StateTransitionError(
            f"Memory cannot transition from {current.value} to {target.value}."
        )

    if actor.role not in allowed_roles:
        raise AuthorizationError()
    if actor.role is ActorRole.OWNER:
        _require_owner_or_admin(actor, owner_id)
    elif actor.role is ActorRole.ADMIN and actor.actor_id is None:
        raise AuthorizationError("An administrator identity is required.")
    elif actor.role is ActorRole.AGENT and actor.actor_id is None:
        raise AuthorizationError("An agent identity is required.")
