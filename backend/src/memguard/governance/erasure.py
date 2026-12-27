"""End-to-end, tenant-scoped erasure propagation with audit preservation."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import NotFoundError, ValidationError
from memguard.storage.models import (
    AuditEvent,
    ErasureRequest,
    Memory,
    MemoryCandidate,
    MemoryEmbedding1536,
    MemoryRelation,
    MemorySource,
    MemoryVersion,
)
from memguard.storage.repositories.access import candidate_access_filter, memory_access_filter


async def execute_erasure(
    session: AsyncSession,
    request: ErasureRequest,
    *,
    context: AuthContext,
    redis_url: str | None = None,
) -> ErasureRequest:
    if request.tenant_id != context.tenant_id:
        raise NotFoundError()
    request.status = "processing"
    await session.flush()
    memories = await _resolve_memories(session, request, context)
    candidates = await _resolve_candidates(session, request, context, memories)
    memory_ids = {memory.id for memory in memories}
    memory_ids.update(
        candidate.admitted_memory_id for candidate in candidates if candidate.admitted_memory_id
    )
    content_values = {memory.content for memory in memories} | {
        candidate.content for candidate in candidates
    }
    content_hashes = {memory.content_hash for memory in memories}
    if request.content_hash:
        content_hashes.add(request.content_hash)

    counts: dict[str, int] = {}
    counts["embeddings"] = await _delete_rows(session, MemoryEmbedding1536, memory_ids)
    counts["sources"] = await _delete_rows(session, MemorySource, memory_ids)
    counts["versions"] = await _delete_rows(session, MemoryVersion, memory_ids)
    counts["relations"] = await _delete_relations(session, memory_ids)
    counts["candidates"] = await _delete_candidates(session, candidates)
    counts["memories"] = await _delete_memories(session, memory_ids)
    cache_deleted = await purge_cache(
        redis_url,
        memory_ids=memory_ids,
        content_hashes=content_hashes,
        content_values=content_values,
    )
    counts["cache_keys"] = cache_deleted
    request.status = "completed"
    request.result = {"counts": counts, "memory_ids": [str(value) for value in memory_ids]}
    request.completed_at = datetime.now(UTC)
    session.add(
        AuditEvent(
            tenant_id=request.tenant_id,
            actor_id=context.user_id,
            event_type="erasure.completed",
            event_data={
                "erasure_request_id": str(request.id),
                "subject_type": request.subject_type,
                "counts": counts,
            },
            request_id=context.request_id,
        )
    )
    await session.flush()
    return request


async def request_erasure(
    session: AsyncSession,
    *,
    context: AuthContext,
    subject_type: str,
    memory_id: UUID | None = None,
    candidate_id: UUID | None = None,
    content_hash: str | None = None,
    reason: str,
    redis_url: str | None = None,
) -> ErasureRequest:
    if subject_type not in {"memory", "candidate", "content_hash"}:
        raise ValidationError("Unknown erasure subject type.")
    if not reason.strip():
        raise ValidationError("Erasure reason must not be empty.")
    if subject_type == "memory" and memory_id is None:
        raise ValidationError("memory_id is required for a memory erasure request.")
    if subject_type == "candidate" and candidate_id is None:
        raise ValidationError("candidate_id is required for a candidate erasure request.")
    if subject_type == "content_hash" and (content_hash is None or len(content_hash) != 64):
        raise ValidationError("A 64-character content_hash is required.")
    request = ErasureRequest(
        tenant_id=context.tenant_id,
        subject_type=subject_type,
        memory_id=memory_id,
        candidate_id=candidate_id,
        content_hash=content_hash,
        reason=reason,
        requested_by=context.user_id,
    )
    session.add(request)
    await session.flush()
    return await execute_erasure(session, request, context=context, redis_url=redis_url)


async def _resolve_memories(
    session: AsyncSession, request: ErasureRequest, context: AuthContext
) -> list[Memory]:
    statement = select(Memory).where(
        Memory.tenant_id == context.tenant_id, memory_access_filter(context)
    )
    if request.subject_type == "memory":
        statement = statement.where(Memory.id == request.memory_id)
    elif request.subject_type == "content_hash":
        statement = statement.where(Memory.content_hash == request.content_hash)
    else:
        statement = statement.where(
            Memory.id.in_(
                select(MemoryCandidate.admitted_memory_id).where(
                    MemoryCandidate.id == request.candidate_id
                )
            )
        )
    memories = list((await session.scalars(statement.with_for_update())).all())
    if request.subject_type != "candidate" and not memories:
        raise NotFoundError()
    return memories


async def _resolve_candidates(
    session: AsyncSession,
    request: ErasureRequest,
    context: AuthContext,
    memories: list[Memory],
) -> list[MemoryCandidate]:
    memory_ids = {memory.id for memory in memories}
    statement = select(MemoryCandidate).where(
        MemoryCandidate.tenant_id == context.tenant_id,
        candidate_access_filter(context),
    )
    if request.subject_type == "candidate":
        statement = statement.where(MemoryCandidate.id == request.candidate_id)
    elif memory_ids:
        statement = statement.where(
            or_(
                MemoryCandidate.admitted_memory_id.in_(memory_ids),
                MemoryCandidate.content_hash.in_({m.content_hash for m in memories}),
            )
        )
    candidates = list((await session.scalars(statement.with_for_update())).all())
    if request.subject_type == "candidate" and not candidates:
        raise NotFoundError()
    return candidates


async def _delete_rows(session: AsyncSession, model: Any, memory_ids: set[UUID]) -> int:
    if not memory_ids:
        return 0
    result = await session.execute(
        delete(model).where(model.memory_id.in_(memory_ids)).returning(model.id)
    )
    return len(result.scalars().all())


async def _delete_relations(session: AsyncSession, memory_ids: set[UUID]) -> int:
    if not memory_ids:
        return 0
    result = await session.execute(
        delete(MemoryRelation)
        .where(
            or_(
                MemoryRelation.from_memory_id.in_(memory_ids),
                MemoryRelation.to_memory_id.in_(memory_ids),
            )
        )
        .returning(MemoryRelation.id)
    )
    return len(result.scalars().all())


async def _delete_candidates(session: AsyncSession, candidates: list[MemoryCandidate]) -> int:
    if not candidates:
        return 0
    result = await session.execute(
        delete(MemoryCandidate)
        .where(MemoryCandidate.id.in_({c.id for c in candidates}))
        .returning(MemoryCandidate.id)
    )
    return len(result.scalars().all())


async def _delete_memories(session: AsyncSession, memory_ids: set[UUID]) -> int:
    if not memory_ids:
        return 0
    result = await session.execute(
        delete(Memory).where(Memory.id.in_(memory_ids)).returning(Memory.id)
    )
    return len(result.scalars().all())


async def purge_cache(
    redis_url: str | None,
    *,
    memory_ids: set[UUID],
    content_hashes: set[str],
    content_values: set[str],
) -> int:
    if not redis_url:
        return 0
    try:
        from importlib import import_module

        redis_module = import_module("redis.asyncio")
    except ImportError:
        return 0
    client = redis_module.from_url(redis_url)
    deleted = 0
    try:
        async for key in client.scan_iter(match="memguard:*"):
            raw_key = key.decode() if isinstance(key, bytes) else str(key)
            value = await client.get(key)
            raw_value = (
                value.decode(errors="ignore") if isinstance(value, bytes) else str(value or "")
            )
            if any(
                str(memory_id) in raw_key or str(memory_id) in raw_value for memory_id in memory_ids
            ) or any(
                value in raw_key or value in raw_value for value in content_hashes | content_values
            ):
                deleted += int(await client.delete(key))
    finally:
        await client.aclose()
    return deleted
