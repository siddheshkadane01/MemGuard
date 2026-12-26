"""Non-destructive conflict detection and explicit resolution rules."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import NotFoundError, ValidationError
from memguard.memory.types import ActorRole, TransitionActor
from memguard.storage.models import ConflictCase, Memory, MemoryRelation
from memguard.storage.repositories.access import has_admin_access
from memguard.storage.repositories.memories import MemoryRepository

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_NEGATIONS = frozenset({"not", "never", "no", "without", "isnt", "isn't", "dont", "doesn't"})


@dataclass(frozen=True, slots=True)
class ConflictDetection:
    case: ConflictCase
    counterpart: Memory
    mismatch: float


def semantic_mismatch(left: str, right: str) -> float:
    """Return a deterministic lexical mismatch score for same-subject facts.

    Embedding-based contradiction classification belongs to a later provider-aware
    module. This conservative signal is explainable and never mutates a memory.
    """
    left_tokens = set(_TOKEN_RE.findall(left.casefold()))
    right_tokens = set(_TOKEN_RE.findall(right.casefold()))
    if not left_tokens or not right_tokens:
        return 0.0
    union = left_tokens | right_tokens
    overlap = left_tokens & right_tokens
    mismatch = 1.0 - (len(overlap) / len(union))
    if overlap and left_tokens != right_tokens and len(overlap) / len(union) >= 0.5:
        mismatch = max(mismatch, 0.5)
    if bool(left_tokens & _NEGATIONS) != bool(right_tokens & _NEGATIONS):
        mismatch = min(1.0, mismatch + 0.2)
    return round(mismatch, 6)


def authority_score(memory: Memory, *, explicit_correction: bool = False) -> float:
    if explicit_correction:
        return 1.0
    return max(0.0, min(1.0, float(memory.trust_level)))


async def detect_and_record_conflicts(
    session: AsyncSession,
    memory: Memory,
    *,
    context: AuthContext,
    explicit_correction: bool = False,
    request_id: str | None = None,
    threshold: float = 0.45,
) -> list[ConflictDetection]:
    """Create conflict cases and relation edges without overwriting counterparts."""
    if not memory.subject_key:
        return []
    counterparts = list(
        (
            await session.scalars(
                select(Memory)
                .where(
                    Memory.tenant_id == memory.tenant_id,
                    Memory.owner_id == memory.owner_id,
                    Memory.subject_key == memory.subject_key,
                    Memory.id != memory.id,
                    Memory.status == "active",
                )
                .order_by(Memory.created_at.asc(), Memory.id.asc())
            )
        ).all()
    )
    detected: list[ConflictDetection] = []
    for counterpart in counterparts:
        mismatch = semantic_mismatch(memory.content, counterpart.content)
        if mismatch < threshold:
            continue
        left_id, right_id = sorted((memory.id, counterpart.id), key=str)
        existing = await session.scalar(
            select(ConflictCase).where(
                ConflictCase.tenant_id == memory.tenant_id,
                ConflictCase.left_memory_id == left_id,
                ConflictCase.right_memory_id == right_id,
                ConflictCase.status == "open",
            )
        )
        if existing is None:
            new_authority = authority_score(memory, explicit_correction=explicit_correction)
            old_authority = authority_score(counterpart)
            existing = ConflictCase(
                tenant_id=memory.tenant_id,
                left_memory_id=left_id,
                right_memory_id=right_id,
                subject_key=memory.subject_key,
                confidence=mismatch,
                detection_reason="same_subject_semantic_mismatch",
                authority_snapshot={
                    "new_memory_id": str(memory.id),
                    "new_authority": new_authority,
                    "counterpart_memory_id": str(counterpart.id),
                    "counterpart_authority": old_authority,
                    "explicit_correction": explicit_correction,
                },
            )
            session.add(existing)
            await session.flush()
        relation_exists = await session.scalar(
            select(MemoryRelation).where(
                MemoryRelation.tenant_id == memory.tenant_id,
                MemoryRelation.from_memory_id == memory.id,
                MemoryRelation.to_memory_id == counterpart.id,
                MemoryRelation.relation_type == "contradicts",
            )
        )
        if relation_exists is None:
            session.add(
                MemoryRelation(
                    tenant_id=memory.tenant_id,
                    from_memory_id=memory.id,
                    to_memory_id=counterpart.id,
                    relation_type="contradicts",
                    confidence=mismatch,
                    reason="same_subject_semantic_mismatch",
                    created_by=context.user_id,
                )
            )
        if explicit_correction and authority_score(
            memory, explicit_correction=True
        ) >= authority_score(counterpart):
            await _supersede_counterpart(
                session,
                memory,
                counterpart,
                context=context,
                request_id=request_id,
            )
            existing.status = "resolved"
            existing.resolution = "supersede"
            existing.resolution_note = "Explicit owner correction superseded the prior memory."
            existing.resolved_by = context.user_id
            existing.resolved_at = datetime.now(UTC)
        detected.append(ConflictDetection(existing, counterpart, mismatch))
    await session.flush()
    return detected


async def _supersede_counterpart(
    session: AsyncSession,
    new_memory: Memory,
    counterpart: Memory,
    *,
    context: AuthContext,
    request_id: str | None,
) -> None:
    if counterpart.status != "active":
        return
    await MemoryRepository(session).update(
        counterpart.id,
        expected_version=counterpart.version,
        changes={"status": "superseded"},
        change_reason="Superseded by explicit owner correction.",
        actor=TransitionActor(
            ActorRole.ADMIN if has_admin_access(context) else ActorRole.OWNER,
            context.user_id,
        ),
        context=context,
        request_id=request_id,
    )
    session.add(
        MemoryRelation(
            tenant_id=new_memory.tenant_id,
            from_memory_id=new_memory.id,
            to_memory_id=counterpart.id,
            relation_type="supersedes",
            confidence=1.0,
            reason="explicit_owner_correction",
            created_by=context.user_id,
        )
    )


async def list_conflicts(
    session: AsyncSession,
    *,
    context: AuthContext,
    status: str = "open",
    limit: int = 100,
) -> list[ConflictCase]:
    if status not in {"open", "resolved", "dismissed"}:
        raise ValidationError("Unknown conflict status.")
    if not 1 <= limit <= 100:
        raise ValidationError("limit must be between 1 and 100.")
    statement = select(ConflictCase).where(
        ConflictCase.tenant_id == context.tenant_id,
        ConflictCase.status == status,
    )
    if "admin" not in context.roles and "memory:admin" not in context.scopes:
        statement = statement.where(
            or_(
                ConflictCase.left_memory_id.in_(
                    select(Memory.id).where(Memory.owner_id == context.user_id)
                ),
                ConflictCase.right_memory_id.in_(
                    select(Memory.id).where(Memory.owner_id == context.user_id)
                ),
            )
        )
    return list(
        (
            await session.scalars(statement.order_by(ConflictCase.created_at.desc()).limit(limit))
        ).all()
    )


async def get_conflict(
    session: AsyncSession, conflict_id: UUID, *, context: AuthContext
) -> ConflictCase:
    cases = await list_conflicts(session, context=context, status="open", limit=100)
    for case in cases:
        if case.id == conflict_id:
            return case
    for status in ("resolved", "dismissed"):
        cases = await list_conflicts(session, context=context, status=status, limit=100)
        for case in cases:
            if case.id == conflict_id:
                return case
    raise NotFoundError()


async def resolve_conflict(
    session: AsyncSession,
    conflict_id: UUID,
    *,
    resolution: str,
    note: str | None,
    context: AuthContext,
) -> ConflictCase:
    case = await get_conflict(session, conflict_id, context=context)
    if case.status != "open":
        raise ValidationError("Only open conflict cases can be resolved.")
    if resolution not in {"dismiss", "confirm", "defer"}:
        raise ValidationError("Use explicit correction review to supersede a memory.")
    case.status = "dismissed" if resolution == "dismiss" else "resolved"
    case.resolution = resolution
    case.resolution_note = note
    case.resolved_by = context.user_id
    case.resolved_at = datetime.now(UTC)
    await session.flush()
    return case
