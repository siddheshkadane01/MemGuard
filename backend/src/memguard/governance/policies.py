"""Tenant-scoped access policy persistence and effective-policy lookup."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthorizationError, NotFoundError
from memguard.storage.models import AccessPolicy
from memguard.storage.repositories.access import has_admin_access


def require_admin(context: AuthContext) -> None:
    if not has_admin_access(context):
        raise AuthorizationError("Only administrators may mutate access policies.")


async def list_policies(session: AsyncSession, *, context: AuthContext) -> list[AccessPolicy]:
    return list(
        (
            await session.scalars(
                select(AccessPolicy)
                .where(AccessPolicy.tenant_id == context.tenant_id)
                .order_by(AccessPolicy.created_at.desc())
            )
        ).all()
    )


async def create_policy(
    session: AsyncSession,
    *,
    context: AuthContext,
    values: dict[str, object],
) -> AccessPolicy:
    require_admin(context)
    policy = AccessPolicy(tenant_id=context.tenant_id, created_by=context.user_id, **values)
    session.add(policy)
    await session.flush()
    return policy


async def update_policy(
    session: AsyncSession,
    policy_id: UUID,
    *,
    context: AuthContext,
    values: dict[str, object],
) -> AccessPolicy:
    require_admin(context)
    policy = await session.scalar(
        select(AccessPolicy)
        .where(
            AccessPolicy.id == policy_id,
            AccessPolicy.tenant_id == context.tenant_id,
        )
        .with_for_update()
    )
    if policy is None:
        raise NotFoundError()
    for key, value in values.items():
        setattr(policy, key, value)
    await session.flush()
    return policy


async def delete_policy(session: AsyncSession, policy_id: UUID, *, context: AuthContext) -> None:
    require_admin(context)
    result = await session.execute(
        delete(AccessPolicy)
        .where(
            AccessPolicy.id == policy_id,
            AccessPolicy.tenant_id == context.tenant_id,
        )
        .returning(AccessPolicy.id)
    )
    if result.scalar_one_or_none() is None:
        raise NotFoundError()


async def effective_policies(
    session: AsyncSession,
    *,
    context: AuthContext,
    scope: str | None = None,
) -> list[AccessPolicy]:
    now = datetime.now(UTC)
    statement = select(AccessPolicy).where(
        AccessPolicy.tenant_id == context.tenant_id,
        AccessPolicy.allow_read.is_(True),
        (AccessPolicy.expires_at.is_(None) | (AccessPolicy.expires_at > now)),
    )
    if scope is not None:
        statement = statement.where(AccessPolicy.scope == scope)
    return list((await session.scalars(statement.order_by(AccessPolicy.created_at.desc()))).all())
