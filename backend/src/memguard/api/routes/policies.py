"""Database-backed access policy APIs."""

from uuid import UUID

from fastapi import APIRouter, status

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.api.schemas.memories import (
    AccessPolicyCreate,
    AccessPolicyPatch,
    AccessPolicyResponse,
)
from memguard.governance.policies import (
    create_policy,
    delete_policy,
    effective_policies,
    list_policies,
    update_policy,
)

router = APIRouter(prefix="/policies", tags=["governance"])


@router.get("", response_model=list[AccessPolicyResponse])
async def get_policies(session: DbSession, context: CurrentAuth) -> list[AccessPolicyResponse]:
    return [
        AccessPolicyResponse.model_validate(policy)
        for policy in await list_policies(session, context=context)
    ]


@router.get("/effective", response_model=list[AccessPolicyResponse])
async def get_effective_policies(
    session: DbSession, context: CurrentAuth
) -> list[AccessPolicyResponse]:
    return [
        AccessPolicyResponse.model_validate(policy)
        for policy in await effective_policies(session, context=context)
    ]


@router.post("", response_model=AccessPolicyResponse, status_code=status.HTTP_201_CREATED)
async def add_policy(
    payload: AccessPolicyCreate,
    session: DbSession,
    context: CurrentAuth,
) -> AccessPolicyResponse:
    values = payload.model_dump()
    values["metadata"] = values.pop("policy_metadata")
    policy = await create_policy(session, context=context, values=values)
    return AccessPolicyResponse.model_validate(policy)


@router.patch("/{policy_id}", response_model=AccessPolicyResponse)
async def patch_policy(
    policy_id: UUID,
    payload: AccessPolicyPatch,
    session: DbSession,
    context: CurrentAuth,
) -> AccessPolicyResponse:
    values = payload.model_dump(exclude_none=True)
    if "policy_metadata" in values:
        values["metadata"] = values.pop("policy_metadata")
    policy = await update_policy(session, policy_id, context=context, values=values)
    return AccessPolicyResponse.model_validate(policy)


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_policy(policy_id: UUID, session: DbSession, context: CurrentAuth) -> None:
    await delete_policy(session, policy_id, context=context)
