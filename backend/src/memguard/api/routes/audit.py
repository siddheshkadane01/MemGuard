"""Tenant- and scope-filtered audit event route."""

from typing import Annotated

from fastapi import APIRouter, Query

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.api.schemas.memories import AuditEventResponse
from memguard.storage.repositories.audit import AuditRepository

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/events", response_model=list[AuditEventResponse])
async def list_audit_events(
    session: DbSession,
    context: CurrentAuth,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditEventResponse]:
    events = await AuditRepository(session).list_visible(
        context=context,
        limit=limit,
        offset=offset,
    )
    return [AuditEventResponse.model_validate(event) for event in events]
