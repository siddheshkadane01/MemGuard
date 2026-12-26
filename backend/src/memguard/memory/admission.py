"""Deterministic admission policy and atomic candidate-to-memory persistence."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import NotFoundError, ValidationError
from memguard.governance.conflicts import detect_and_record_conflicts
from memguard.guardrails.scanner import scan_text
from memguard.memory.extraction import content_hash
from memguard.memory.types import ActorRole, CandidateStatus, TransitionActor
from memguard.storage.models import (
    AuditEvent,
    Memory,
    MemoryCandidate,
    MemorySource,
    MemoryVersion,
)
from memguard.storage.repositories.access import has_admin_access
from memguard.storage.repositories.candidates import CandidateRepository
from memguard.storage.repositories.memories import snapshot_memory


@dataclass(frozen=True, slots=True)
class AdmissionPolicy:
    """Versioned, normalized admission weights and routing thresholds."""

    version: str = "admission-v1"
    weights: dict[str, float] = field(
        default_factory=lambda: {
            "durability": 0.20,
            "utility": 0.10,
            "confidence": 0.25,
            "trust": 0.20,
            "confirmation": 0.10,
            "explicit": 0.15,
            "sensitivity_penalty": 0.25,
            "volatility_penalty": 0.20,
            "poisoning_penalty": 0.35,
        }
    )
    admit_threshold: float = 0.65
    review_threshold: float = 0.40

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("Admission policy version must not be empty.")
        if not 0 <= self.review_threshold <= self.admit_threshold <= 1:
            raise ValueError("Admission thresholds must be ordered within [0, 1].")
        if any(not 0 <= value <= 1 for value in self.weights.values()):
            raise ValueError("Admission weights must be within [0, 1].")


@dataclass(frozen=True, slots=True)
class AdmissionDecision:
    """Safe admission result containing IDs, scores, and a reason code."""

    candidate_id: UUID
    status: CandidateStatus
    score: float
    reason: str
    policy_version: str
    score_breakdown: dict[str, float]
    memory_id: UUID | None = None


class AdmissionEngine:
    """Evaluate pending candidates and persist the selected lifecycle outcome."""

    def __init__(self, session: AsyncSession, policy: AdmissionPolicy | None = None) -> None:
        self._session = session
        self._policy = policy or AdmissionPolicy()

    async def admit(
        self,
        candidate_id: UUID,
        *,
        context: AuthContext,
        explicit_request: bool = False,
        valid_until: datetime | None = None,
        request_id: str | None = None,
    ) -> AdmissionDecision:
        candidate = await self._session.scalar(
            select(MemoryCandidate)
            .where(
                MemoryCandidate.id == candidate_id,
                MemoryCandidate.tenant_id == context.tenant_id,
            )
            .with_for_update()
        )
        if candidate is None:
            raise NotFoundError()
        if CandidateStatus(candidate.status) is not CandidateStatus.PENDING:
            raise ValidationError("Only pending candidates can be admitted.")

        score, breakdown = self._score(candidate, explicit_request=explicit_request)
        content_digest = content_hash(candidate.content)
        scan = scan_text(candidate.content)
        candidate.content_hash = content_digest

        if scan.blocked:
            return await self._route(
                candidate,
                CandidateStatus.REJECTED,
                score=0.0,
                reason="secret_or_bounds_gate",
                breakdown=breakdown,
                context=context,
                request_id=request_id,
                content_digest=content_digest,
            )
        if candidate.volatility_class == "volatile_ephemeral":
            return await self._route(
                candidate,
                CandidateStatus.REJECTED,
                score=0.0,
                reason="volatile_ephemeral_gate",
                breakdown=breakdown,
                context=context,
                request_id=request_id,
                content_digest=content_digest,
            )
        if candidate.volatility_class == "time_bounded" and valid_until is None:
            return await self._route(
                candidate,
                CandidateStatus.REJECTED,
                score=score,
                reason="time_bounded_validity_required",
                breakdown=breakdown,
                context=context,
                request_id=request_id,
                content_digest=content_digest,
            )

        duplicate = await self._find_duplicate(candidate, content_digest)
        if duplicate is not None:
            confirmation_source = MemorySource(
                tenant_id=duplicate.tenant_id,
                memory_id=duplicate.id,
                source_type="duplicate_confirmation",
                source_ref=str(candidate.id),
                evidence_excerpt=candidate.evidence_excerpt,
                source_authority=float(candidate.source_authority),
                content_hash=content_digest,
                observed_at=datetime.now(UTC),
            )
            self._session.add(confirmation_source)
            await self._session.flush()
            return await self._route(
                candidate,
                CandidateStatus.DUPLICATE,
                score=score,
                reason="exact_content_hash_duplicate",
                breakdown=breakdown,
                context=context,
                request_id=request_id,
                content_digest=content_digest,
                event_memory_id=duplicate.id,
            )

        if candidate.injection_risk is not None and float(candidate.injection_risk) >= 0.7:
            target = CandidateStatus.NEEDS_REVIEW
            reason = "high_injection_risk_review"
        elif candidate.pii_flags:
            target = CandidateStatus.NEEDS_REVIEW
            reason = "sensitive_content_review"
        elif score >= self._policy.admit_threshold:
            target = CandidateStatus.ADMITTED
            reason = "score_above_admission_threshold"
        elif score >= self._policy.review_threshold:
            target = CandidateStatus.NEEDS_REVIEW
            reason = "score_requires_review"
        else:
            target = CandidateStatus.REJECTED
            reason = "score_below_admission_threshold"

        if target is CandidateStatus.ADMITTED:
            memory = await self._create_memory(
                candidate,
                score=score,
                valid_until=valid_until,
                content_digest=content_digest,
            )
            await detect_and_record_conflicts(
                self._session,
                memory,
                context=context,
                request_id=request_id,
            )
            return await self._route(
                candidate,
                target,
                score=score,
                reason=reason,
                breakdown=breakdown,
                context=context,
                request_id=request_id,
                content_digest=content_digest,
                event_memory_id=memory.id,
                admitted_memory_id=memory.id,
            )

        return await self._route(
            candidate,
            target,
            score=score,
            reason=reason,
            breakdown=breakdown,
            context=context,
            request_id=request_id,
            content_digest=content_digest,
        )

    async def review(
        self,
        candidate_id: UUID,
        *,
        context: AuthContext,
        decision: str,
        reason: str,
        explicit_correction: bool = False,
        valid_until: datetime | None = None,
        request_id: str | None = None,
    ) -> AdmissionDecision:
        """Apply an owner/admin decision to a needs-review candidate."""
        candidate = await self._session.scalar(
            select(MemoryCandidate)
            .where(
                MemoryCandidate.id == candidate_id,
                MemoryCandidate.tenant_id == context.tenant_id,
            )
            .with_for_update()
        )
        if candidate is None:
            raise NotFoundError()
        if CandidateStatus(candidate.status) is not CandidateStatus.NEEDS_REVIEW:
            raise ValidationError("Only candidates in needs_review can be reviewed.")
        if not reason.strip():
            raise ValidationError("Review reason must not be empty.")
        review_actor = TransitionActor(
            ActorRole.ADMIN if has_admin_access(context) else ActorRole.OWNER,
            context.user_id,
        )
        if decision == "reject":
            rejected_candidate = await CandidateRepository(self._session).transition(
                candidate.id,
                CandidateStatus.REJECTED,
                review_actor,
                context=context,
                decision_reason=reason,
                request_id=request_id,
            )
            return AdmissionDecision(
                candidate_id=rejected_candidate.id,
                status=CandidateStatus.REJECTED,
                score=float(candidate.admission_score or 0),
                reason=reason,
                policy_version=candidate.policy_version or "admission-v1",
                score_breakdown=dict(candidate.score_breakdown),
            )
        if decision != "admit":
            raise ValidationError("Review decision must be admit or reject.")
        content_digest = content_hash(candidate.content)
        memory = await self._create_memory(
            candidate,
            score=float(candidate.admission_score or 0.5),
            valid_until=valid_until,
            content_digest=content_digest,
        )
        admission_decision = await self._route(
            candidate,
            CandidateStatus.ADMITTED,
            score=float(candidate.admission_score or 0.5),
            reason=reason,
            breakdown=dict(candidate.score_breakdown),
            context=context,
            request_id=request_id,
            content_digest=content_digest,
            event_memory_id=memory.id,
            admitted_memory_id=memory.id,
            actor=review_actor,
        )
        await detect_and_record_conflicts(
            self._session,
            memory,
            context=context,
            explicit_correction=explicit_correction,
            request_id=request_id,
        )
        return admission_decision

    def _score(
        self,
        candidate: MemoryCandidate,
        *,
        explicit_request: bool,
    ) -> tuple[float, dict[str, float]]:
        durability = {
            "permanent_until_revoked": 1.0,
            "durable": 0.85,
            "time_bounded": 0.50,
            "volatile_ephemeral": 0.0,
        }[candidate.volatility_class]
        confidence = float(candidate.admission_score or 0.5)
        trust = float(candidate.source_authority)
        sensitivity = min(1.0, len(candidate.pii_flags) / 3)
        volatility = {
            "permanent_until_revoked": 0.0,
            "durable": 0.0,
            "time_bounded": 0.35,
            "volatile_ephemeral": 1.0,
        }[candidate.volatility_class]
        poisoning = float(candidate.injection_risk or 0.0)
        values = {
            "durability": durability,
            "utility": 0.5,
            "confidence": confidence,
            "trust": trust,
            "confirmation": 0.0,
            "explicit": 1.0 if explicit_request else 0.0,
            "sensitivity_penalty": sensitivity,
            "volatility_penalty": volatility,
            "poisoning_penalty": poisoning,
        }
        positive = sum(
            self._policy.weights[key] * values[key]
            for key in values
            if key in {"durability", "utility", "confidence", "trust", "confirmation", "explicit"}
        )
        penalty = sum(
            self._policy.weights[key] * values[key]
            for key in ("sensitivity_penalty", "volatility_penalty", "poisoning_penalty")
        )
        score = round(max(0.0, min(1.0, positive - penalty)), 6)
        return score, {**values, "score": score}

    async def _find_duplicate(
        self,
        candidate: MemoryCandidate,
        content_digest: str,
    ) -> Memory | None:
        return await self._session.scalar(
            select(Memory).where(
                Memory.tenant_id == candidate.tenant_id,
                Memory.owner_id == candidate.owner_id,
                Memory.scope == candidate.scope,
                Memory.content_hash == content_digest,
                Memory.status == "active",
            )
        )

    async def _create_memory(
        self,
        candidate: MemoryCandidate,
        *,
        score: float,
        valid_until: datetime | None,
        content_digest: str,
    ) -> Memory:
        now = datetime.now(UTC)
        if valid_until is not None and valid_until <= now:
            raise ValidationError("valid_until must be in the future.")
        memory = Memory(
            tenant_id=candidate.tenant_id,
            owner_id=candidate.owner_id,
            agent_id=candidate.agent_id,
            scope=candidate.scope,
            memory_type=candidate.memory_type,
            volatility_class=candidate.volatility_class,
            subject_key=candidate.subject_key,
            content=candidate.content,
            content_hash=content_digest,
            confidence=float(candidate.admission_score or score),
            trust_level=float(candidate.source_authority),
            importance=0.5,
            valid_from=now,
            valid_until=valid_until,
            expires_at=valid_until if candidate.volatility_class == "time_bounded" else None,
        )
        self._session.add(memory)
        await self._session.flush()
        self._session.add(
            MemorySource(
                tenant_id=memory.tenant_id,
                memory_id=memory.id,
                source_type=candidate.source_type,
                source_ref=candidate.source_ref,
                evidence_excerpt=candidate.evidence_excerpt,
                source_authority=float(candidate.source_authority),
                content_hash=content_digest,
                observed_at=now,
            )
        )
        self._session.add(
            MemoryVersion(
                tenant_id=memory.tenant_id,
                memory_id=memory.id,
                version_number=1,
                snapshot=snapshot_memory(memory),
                change_reason="Initial admission",
                actor_id=None,
            )
        )
        await self._session.flush()
        return memory

    async def _route(
        self,
        candidate: MemoryCandidate,
        target: CandidateStatus,
        *,
        score: float,
        reason: str,
        breakdown: dict[str, float],
        context: AuthContext,
        request_id: str | None,
        content_digest: str,
        event_memory_id: UUID | None = None,
        admitted_memory_id: UUID | None = None,
        actor: TransitionActor | None = None,
    ) -> AdmissionDecision:
        transition_actor = actor or TransitionActor(ActorRole.SYSTEM)
        transitioned = await CandidateRepository(self._session).transition(
            candidate.id,
            target,
            transition_actor,
            context=context,
            admitted_memory_id=admitted_memory_id,
            decision_reason=reason,
            policy_version=self._policy.version,
            admission_score=score,
            score_breakdown=cast(dict[str, object], breakdown),
            request_id=request_id,
        )
        self._session.add(
            AuditEvent(
                tenant_id=transitioned.tenant_id,
                candidate_id=transitioned.id,
                memory_id=event_memory_id,
                event_type="candidate.admission_decided",
                policy_version=self._policy.version,
                event_data={
                    "status": target.value,
                    "reason": reason,
                    "content_hash": content_digest,
                    "score": score,
                    "score_breakdown": breakdown,
                },
                request_id=request_id,
            )
        )
        await self._session.flush()
        return AdmissionDecision(
            candidate_id=transitioned.id,
            status=target,
            score=score,
            reason=reason,
            policy_version=self._policy.version,
            score_breakdown=breakdown,
            memory_id=(
                event_memory_id
                if target in {CandidateStatus.ADMITTED, CandidateStatus.DUPLICATE}
                else None
            ),
        )
