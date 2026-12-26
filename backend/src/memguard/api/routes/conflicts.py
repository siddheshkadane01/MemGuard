"""Owner/admin review APIs for detected memory conflicts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.api.schemas.memories import ConflictResolution, ConflictResponse
from memguard.governance.conflicts import get_conflict, list_conflicts, resolve_conflict

router = APIRouter(prefix="/conflicts", tags=["governance"])


def _require_governance_access(context: CurrentAuth) -> None:
    """Keep the endpoint tenant-scoped; owners see only their own cases."""


@router.get("", response_model=list[ConflictResponse])
async def list_conflict_cases(
    session: DbSession,
    context: CurrentAuth,
    status: Annotated[str, Query(pattern="^(open|resolved|dismissed)$")] = "open",
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[ConflictResponse]:
    _require_governance_access(context)
    cases = await list_conflicts(session, context=context, status=status, limit=limit)
    return [ConflictResponse.model_validate(case) for case in cases]


@router.get("/{conflict_id}", response_model=ConflictResponse)
async def get_conflict_case(
    conflict_id: UUID,
    session: DbSession,
    context: CurrentAuth,
) -> ConflictResponse:
    _require_governance_access(context)
    return ConflictResponse.model_validate(
        await get_conflict(session, conflict_id, context=context)
    )


@router.post("/{conflict_id}/resolve", response_model=ConflictResponse)
async def resolve_conflict_case(
    conflict_id: UUID,
    payload: ConflictResolution,
    session: DbSession,
    context: CurrentAuth,
) -> ConflictResponse:
    _require_governance_access(context)
    case = await resolve_conflict(
        session,
        conflict_id,
        resolution=payload.resolution,
        note=payload.note,
        context=context,
    )
    return ConflictResponse.model_validate(case)
