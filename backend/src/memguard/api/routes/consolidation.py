"""API dispatch for tenant-scoped consolidation jobs."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.consolidation.tasks import consolidate_memories_task
from memguard.core.exceptions import ConflictError, NotFoundError
from memguard.storage.models import Memory

router = APIRouter(prefix="/consolidation", tags=["consolidation"])


class ConsolidationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_memory_ids: list[UUID] = Field(min_length=2, max_length=20)


class ConsolidationDispatchResponse(BaseModel):
    job_id: UUID | None
    task_id: str | None
    status: str
    idempotency_key: str


@router.post(
    "/jobs", response_model=ConsolidationDispatchResponse, status_code=status.HTTP_202_ACCEPTED
)
async def dispatch_consolidation(
    payload: ConsolidationCreate,
    session: DbSession,
    context: CurrentAuth,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ConsolidationDispatchResponse:
    if idempotency_key is None or not idempotency_key.strip():
        raise ConflictError("Idempotency-Key is required for consolidation jobs.")
    sources = list(
        (
            await session.scalars(
                select(Memory).where(
                    Memory.tenant_id == context.tenant_id,
                    Memory.id.in_(payload.source_memory_ids),
                    Memory.status == "active",
                )
            )
        ).all()
    )
    if len(sources) != len(set(payload.source_memory_ids)):
        raise NotFoundError()
    task = consolidate_memories_task.delay(
        str(context.tenant_id),
        str(context.user_id),
        [str(value) for value in payload.source_memory_ids],
        idempotency_key.strip(),
        str(context.agent_id) if context.agent_id else None,
    )
    return ConsolidationDispatchResponse(
        job_id=None,
        task_id=task.id,
        status="queued",
        idempotency_key=idempotency_key.strip(),
    )
