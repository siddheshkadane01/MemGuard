"""Evidence-preserving, scope-compatible memory consolidation."""

import hashlib
import math
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.consolidation.content import consolidated_content
from memguard.core.context import AuthContext
from memguard.core.exceptions import ConflictError, NotFoundError, ValidationError
from memguard.memory.extraction import content_hash
from memguard.memory.types import ActorRole, TransitionActor
from memguard.storage.models import (
    AuditEvent,
    ConsolidationJob,
    Memory,
    MemoryEmbedding1536,
    MemoryRelation,
    MemorySource,
    MemoryVersion,
)
from memguard.storage.repositories.memories import MemoryRepository, snapshot_memory


async def consolidate_memories(
    session: AsyncSession,
    *,
    context: AuthContext,
    source_memory_ids: list[UUID],
    idempotency_key: str,
    model_key: str = "openai:text-embedding-3-small:v1",
) -> ConsolidationJob:
    """Consolidate sources once, recording lineage before source transitions."""
    if not 2 <= len(source_memory_ids) <= 20:
        raise ValidationError("Consolidation requires between 2 and 20 source memories.")
    normalized_ids = list(dict.fromkeys(source_memory_ids))
    if len(normalized_ids) != len(source_memory_ids):
        raise ValidationError("source_memory_ids must not contain duplicates.")
    if not 1 <= len(idempotency_key.strip()) <= 200:
        raise ValidationError("Idempotency-Key must be between 1 and 200 characters.")

    existing = await session.scalar(
        select(ConsolidationJob)
        .where(
            ConsolidationJob.tenant_id == context.tenant_id,
            ConsolidationJob.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None:
        if existing.source_memory_ids != [str(value) for value in normalized_ids]:
            raise ConflictError("Idempotency-Key was already used for different source memories.")
        return existing

    sources = list(
        (
            await session.scalars(
                select(Memory)
                .where(
                    Memory.tenant_id == context.tenant_id,
                    Memory.id.in_(normalized_ids),
                    Memory.status == "active",
                )
                .with_for_update()
            )
        ).all()
    )
    if len(sources) != len(normalized_ids):
        raise NotFoundError()
    _validate_compatible(sources)

    job = ConsolidationJob(
        tenant_id=context.tenant_id,
        idempotency_key=idempotency_key,
        source_memory_ids=[str(value) for value in normalized_ids],
        requested_by=context.user_id,
        status="processing",
        started_at=datetime.now(UTC),
    )
    session.add(job)
    await session.flush()

    content = consolidated_content([memory.content for memory in sources])
    consolidated = Memory(
        id=uuid4(),
        tenant_id=context.tenant_id,
        owner_id=sources[0].owner_id,
        agent_id=sources[0].agent_id,
        scope=sources[0].scope,
        memory_type=sources[0].memory_type,
        volatility_class=sources[0].volatility_class,
        subject_key=sources[0].subject_key,
        content=content,
        summary=f"Consolidated {len(sources)} memories.",
        content_hash=content_hash(content),
        confidence=round(sum(float(item.confidence) for item in sources) / len(sources), 6),
        trust_level=min(float(item.trust_level) for item in sources),
        importance=max(float(item.importance) for item in sources),
        extra_metadata={
            "consolidation_job_id": str(job.id),
            "source_memory_ids": [str(item.id) for item in sources],
        },
    )
    session.add(consolidated)
    await session.flush()

    vector = await _consolidated_vector(session, sources, content, model_key=model_key)
    session.add(
        MemoryEmbedding1536(
            id=uuid4(),
            tenant_id=context.tenant_id,
            memory_id=consolidated.id,
            model_key=model_key,
            embedding=vector,
        )
    )
    session.add(
        MemoryVersion(
            tenant_id=context.tenant_id,
            memory_id=consolidated.id,
            version_number=1,
            snapshot=snapshot_memory(consolidated),
            change_reason="Initial consolidation",
            actor_id=context.user_id,
        )
    )
    for source in sources:
        session.add(
            MemoryRelation(
                tenant_id=context.tenant_id,
                from_memory_id=consolidated.id,
                to_memory_id=source.id,
                relation_type="consolidated_from",
                confidence=1.0,
                reason="Evidence-preserving consolidation",
                created_by=context.user_id,
            )
        )
        session.add(
            MemorySource(
                tenant_id=context.tenant_id,
                memory_id=consolidated.id,
                source_type="consolidated_from",
                source_ref=str(source.id),
                evidence_excerpt=source.content[:1000],
                source_authority=float(source.trust_level),
                content_hash=source.content_hash,
                observed_at=datetime.now(UTC),
            )
        )
    # Lineage and the new embedding are durable before any source is changed.
    await session.flush()

    for source in sources:
        await MemoryRepository(session).update(
            source.id,
            expected_version=source.version,
            changes={"status": "superseded"},
            change_reason=f"Superseded by consolidation job {job.id}.",
            actor=TransitionActor(ActorRole.GOVERNANCE),
            context=None,
            request_id=context.request_id,
        )
    job.status = "completed"
    job.result = {
        "consolidated_memory_id": str(consolidated.id),
        "source_memory_ids": [str(item.id) for item in sources],
        "lineage_edges": len(sources),
    }
    job.completed_at = datetime.now(UTC)
    session.add(
        AuditEvent(
            tenant_id=context.tenant_id,
            memory_id=consolidated.id,
            actor_id=context.user_id,
            event_type="memory.consolidated",
            event_data={
                "job_id": str(job.id),
                "source_memory_ids": [str(item.id) for item in sources],
            },
            request_id=context.request_id,
        )
    )
    await session.flush()
    return job


def _validate_compatible(sources: list[Memory]) -> None:
    first = sources[0]
    for source in sources[1:]:
        if (
            source.tenant_id != first.tenant_id
            or source.scope != first.scope
            or source.owner_id != first.owner_id
            or source.agent_id != first.agent_id
            or source.memory_type != first.memory_type
        ):
            raise ValidationError(
                "Memories are not scope-compatible for consolidation.",
                details={"required_scope": first.scope, "required_owner_id": str(first.owner_id)},
            )


async def _consolidated_vector(
    session: AsyncSession,
    sources: list[Memory],
    content: str,
    *,
    model_key: str,
) -> list[float]:
    rows = list(
        (
            await session.scalars(
                select(MemoryEmbedding1536).where(
                    MemoryEmbedding1536.tenant_id == sources[0].tenant_id,
                    MemoryEmbedding1536.memory_id.in_([source.id for source in sources]),
                    MemoryEmbedding1536.model_key == model_key,
                )
            )
        ).all()
    )
    if rows:
        vector = [
            sum(float(row.embedding[index]) for row in rows) / len(rows) for index in range(1536)
        ]
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]
    digest = hashlib.sha256(content.encode()).digest()
    vector = [((digest[index % len(digest)] / 255.0) * 2.0) - 1.0 for index in range(1536)]
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]
