"""Candidate submission endpoint for the governed memory write path."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, status
from sqlalchemy import select

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.api.schemas.memories import (
    AdmissionDecisionResponse,
    CandidateCreate,
    CandidateResponse,
    CandidateReview,
    CandidateSubmissionResponse,
)
from memguard.core.exceptions import ConflictError, NotFoundError
from memguard.memory.admission import AdmissionEngine
from memguard.memory.extraction import content_hash
from memguard.storage.models import MemoryCandidate
from memguard.storage.repositories.access import candidate_access_filter
from memguard.storage.repositories.candidates import CandidateRepository

router = APIRouter(prefix="/memories/candidates", tags=["candidates"])


@router.get("", response_model=list[CandidateResponse])
async def list_candidates(
    session: DbSession,
    context: CurrentAuth,
) -> list[CandidateResponse]:
    candidates = await session.scalars(
        select(MemoryCandidate)
        .where(
            MemoryCandidate.tenant_id == context.tenant_id,
            candidate_access_filter(context),
        )
        .order_by(MemoryCandidate.created_at.desc())
        .limit(100)
    )
    return [CandidateResponse.model_validate(candidate) for candidate in candidates.all()]


@router.post("", response_model=CandidateSubmissionResponse, status_code=status.HTTP_201_CREATED)
async def submit_candidate(
    payload: CandidateCreate,
    session: DbSession,
    context: CurrentAuth,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CandidateSubmissionResponse:
    """Create and immediately govern one structured candidate."""
    candidate_repository = CandidateRepository(session)
    if idempotency_key is not None:
        normalized_key = idempotency_key.strip()
        if not 1 <= len(normalized_key) <= 200:
            raise ConflictError("Idempotency-Key must be between 1 and 200 characters.")
        existing = await candidate_repository.get_by_idempotency_key(
            normalized_key,
            context=context,
        )
        if existing is not None:
            if existing.content_hash != content_hash(payload.content):
                raise ConflictError("Idempotency-Key was already used for different content.")
            return _submission_from_existing(existing)
    else:
        normalized_key = None

    candidate = MemoryCandidate(
        tenant_id=context.tenant_id,
        owner_id=context.user_id,
        agent_id=context.agent_id,
        scope="user_private",
        memory_type=payload.memory_type,
        volatility_class=payload.volatility_class,
        subject_key=payload.subject_key,
        content=payload.content,
        content_hash=content_hash(payload.content),
        source_type=payload.source_type,
        source_ref=payload.source_ref,
        evidence_excerpt=payload.evidence_excerpt,
        source_authority=payload.source_authority,
        admission_score=payload.confidence,
        idempotency_key=normalized_key,
    )
    await candidate_repository.add(candidate)
    decision = await AdmissionEngine(session).admit(
        candidate.id,
        context=context,
        explicit_request=payload.explicit_request,
        valid_until=payload.valid_until,
        request_id=context.request_id,
    )
    await session.refresh(candidate)
    return CandidateSubmissionResponse(
        candidate=CandidateResponse.model_validate(candidate),
        decision=AdmissionDecisionResponse(
            candidate_id=decision.candidate_id,
            status=decision.status.value,
            score=decision.score,
            reason=decision.reason,
            policy_version=decision.policy_version,
            memory_id=decision.memory_id,
        ),
    )


def _submission_from_existing(candidate: MemoryCandidate) -> CandidateSubmissionResponse:
    return CandidateSubmissionResponse(
        candidate=CandidateResponse.model_validate(candidate),
        decision=AdmissionDecisionResponse(
            candidate_id=candidate.id,
            status=candidate.status,
            score=float(candidate.admission_score or 0),
            reason="idempotent_replay",
            policy_version=candidate.policy_version or "stored",
            memory_id=candidate.admitted_memory_id,
        ),
    )


@router.get("/{candidate_id}", response_model=CandidateResponse)
async def get_candidate(
    candidate_id: UUID,
    session: DbSession,
    context: CurrentAuth,
) -> CandidateResponse:
    candidate = await CandidateRepository(session).get(candidate_id, context=context)
    if candidate is None:
        raise NotFoundError()
    return CandidateResponse.model_validate(candidate)


@router.post("/{candidate_id}/review", response_model=CandidateSubmissionResponse)
async def review_candidate(
    candidate_id: UUID,
    payload: CandidateReview,
    session: DbSession,
    context: CurrentAuth,
) -> CandidateSubmissionResponse:
    candidate = await CandidateRepository(session).get(candidate_id, context=context)
    if candidate is None:
        raise NotFoundError()
    decision = await AdmissionEngine(session).review(
        candidate_id,
        context=context,
        decision=payload.decision,
        reason=payload.reason,
        explicit_correction=payload.explicit_correction,
        valid_until=payload.valid_until,
        request_id=context.request_id,
    )
    await session.refresh(candidate)
    return CandidateSubmissionResponse(
        candidate=CandidateResponse.model_validate(candidate),
        decision=AdmissionDecisionResponse(
            candidate_id=decision.candidate_id,
            status=decision.status.value,
            score=decision.score,
            reason=decision.reason,
            policy_version=decision.policy_version,
            memory_id=decision.memory_id,
        ),
    )
