"""Tests for governed candidate and canonical-memory lifecycle transitions."""

from uuid import uuid4

import pytest

from memguard.core.exceptions import AuthorizationError, StateTransitionError
from memguard.memory.types import (
    ActorRole,
    CandidateStatus,
    MemoryStatus,
    TransitionActor,
    validate_candidate_transition,
    validate_memory_transition,
)


def test_candidate_admission_is_system_only_and_review_requires_owner() -> None:
    owner_id = uuid4()
    owner = TransitionActor(ActorRole.OWNER, owner_id)

    validate_candidate_transition(
        CandidateStatus.PENDING,
        CandidateStatus.NEEDS_REVIEW,
        TransitionActor(ActorRole.SYSTEM),
        owner_id=owner_id,
    )
    with pytest.raises(AuthorizationError):
        validate_candidate_transition(
            CandidateStatus.PENDING,
            CandidateStatus.ADMITTED,
            owner,
            owner_id=owner_id,
        )

    validate_candidate_transition(
        CandidateStatus.NEEDS_REVIEW,
        CandidateStatus.REJECTED,
        owner,
        owner_id=owner_id,
    )
    with pytest.raises(AuthorizationError):
        validate_candidate_transition(
            CandidateStatus.NEEDS_REVIEW,
            CandidateStatus.ADMITTED,
            TransitionActor(ActorRole.OWNER, uuid4()),
            owner_id=owner_id,
        )


def test_candidate_terminal_states_cannot_be_reopened() -> None:
    with pytest.raises(StateTransitionError):
        validate_candidate_transition(
            CandidateStatus.REJECTED,
            CandidateStatus.PENDING,
            TransitionActor(ActorRole.SYSTEM),
            owner_id=uuid4(),
        )


def test_review_candidate_can_expire_only_through_system_authority() -> None:
    validate_candidate_transition(
        CandidateStatus.NEEDS_REVIEW,
        CandidateStatus.EXPIRED,
        TransitionActor(ActorRole.SYSTEM),
        owner_id=uuid4(),
    )
    with pytest.raises(AuthorizationError):
        validate_candidate_transition(
            CandidateStatus.NEEDS_REVIEW,
            CandidateStatus.EXPIRED,
            TransitionActor(ActorRole.OWNER, uuid4()),
            owner_id=uuid4(),
        )


def test_pending_candidate_can_expire_only_through_system_authority() -> None:
    validate_candidate_transition(
        CandidateStatus.PENDING,
        CandidateStatus.EXPIRED,
        TransitionActor(ActorRole.SYSTEM),
        owner_id=uuid4(),
    )
    with pytest.raises(AuthorizationError):
        validate_candidate_transition(
            CandidateStatus.PENDING,
            CandidateStatus.EXPIRED,
            TransitionActor(ActorRole.OWNER, uuid4()),
            owner_id=uuid4(),
        )


def test_agents_can_flag_but_cannot_expire_or_reactivate_memories() -> None:
    memory_owner = uuid4()
    agent_id = uuid4()
    agent = TransitionActor(ActorRole.AGENT, agent_id)

    validate_memory_transition(
        MemoryStatus.ACTIVE,
        MemoryStatus.FLAGGED,
        agent,
        owner_id=memory_owner,
    )
    with pytest.raises(AuthorizationError):
        validate_memory_transition(
            MemoryStatus.ACTIVE,
            MemoryStatus.EXPIRED,
            agent,
            owner_id=memory_owner,
        )
    with pytest.raises(StateTransitionError):
        validate_memory_transition(
            MemoryStatus.DELETED,
            MemoryStatus.ACTIVE,
            TransitionActor(ActorRole.ADMIN, uuid4()),
            owner_id=memory_owner,
        )


def test_revalidation_and_erasure_require_explicit_authority() -> None:
    owner_id = uuid4()
    validate_memory_transition(
        MemoryStatus.EXPIRED,
        MemoryStatus.ACTIVE,
        TransitionActor(ActorRole.OWNER, owner_id),
        owner_id=owner_id,
    )
    validate_memory_transition(
        MemoryStatus.ACTIVE,
        MemoryStatus.DELETED,
        TransitionActor(ActorRole.ERASURE_JOB),
        owner_id=owner_id,
    )
    with pytest.raises(AuthorizationError):
        validate_memory_transition(
            MemoryStatus.ACTIVE,
            MemoryStatus.DELETED,
            TransitionActor(ActorRole.AGENT, uuid4()),
            owner_id=owner_id,
        )
