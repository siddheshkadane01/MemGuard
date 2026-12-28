"""Celery entry points; every job supplies an explicit tenant context."""

import asyncio
from uuid import UUID

from memguard.consolidation.celery_app import celery_app
from memguard.consolidation.consolidator import consolidate_memories
from memguard.core.config import get_settings
from memguard.core.context import AuthContext
from memguard.storage.database import rls_transaction


@celery_app.task(bind=True, name="memguard.consolidate_memories")  # type: ignore[untyped-decorator]
def consolidate_memories_task(
    self: object,
    tenant_id: str,
    requested_by: str,
    source_memory_ids: list[str],
    idempotency_key: str,
    agent_id: str | None = None,
) -> dict[str, object]:
    """Run one tenant-scoped consolidation without a BYPASSRLS connection."""
    return asyncio.run(
        _run_consolidation(
            tenant_id=UUID(tenant_id),
            requested_by=UUID(requested_by),
            source_memory_ids=[UUID(value) for value in source_memory_ids],
            idempotency_key=idempotency_key,
            agent_id=UUID(agent_id) if agent_id else None,
        )
    )


async def _run_consolidation(
    *,
    tenant_id: UUID,
    requested_by: UUID,
    source_memory_ids: list[UUID],
    idempotency_key: str,
    agent_id: UUID | None,
) -> dict[str, object]:
    context = AuthContext(
        tenant_id=tenant_id,
        user_id=requested_by,
        agent_id=agent_id,
        request_id=idempotency_key,
    )
    settings = get_settings()
    async with rls_transaction(context, settings=settings) as session:
        job = await consolidate_memories(
            session,
            context=context,
            source_memory_ids=source_memory_ids,
            idempotency_key=idempotency_key,
        )
        return {"job_id": str(job.id), "status": job.status, **job.result}


@celery_app.task(bind=True, name="memguard.post_turn_writeback")  # type: ignore[untyped-decorator]
def post_turn_writeback_task(
    self: object,
    tenant_id: str,
    requested_by: str,
    content: str,
    idempotency_key: str,
) -> dict[str, str]:
    """Bounded post-turn handoff; extraction/admission remains governed by M08."""
    return {
        "status": "queued",
        "tenant_id": tenant_id,
        "requested_by": requested_by,
        "idempotency_key": idempotency_key,
        "content_length": str(len(content)),
    }
