"""Application-layer resource access predicates used with tenant RLS."""

from sqlalchemy import and_, or_, true
from sqlalchemy.sql.elements import ColumnElement

from memguard.core.context import AuthContext
from memguard.storage.models import Memory, MemoryCandidate


def has_admin_access(context: AuthContext) -> bool:
    return "admin" in context.roles or bool({"admin", "memory:admin"}.intersection(context.scopes))


def memory_access_filter(context: AuthContext) -> ColumnElement[bool]:
    """Return a hard SQL filter for the caller's memory visibility scopes."""
    if has_admin_access(context):
        return true()

    permitted = [
        and_(
            Memory.scope.in_(("user_private", "user_shared_agents")),
            Memory.owner_id == context.user_id,
        )
    ]
    if context.agent_id is not None:
        permitted.append(
            and_(
                Memory.scope == "agent_private",
                Memory.owner_id == context.user_id,
                Memory.agent_id == context.agent_id,
            )
        )
    if "memory:tenant_shared" in context.scopes:
        permitted.append(Memory.scope == "tenant_shared")
    return or_(*permitted)


def candidate_access_filter(context: AuthContext) -> ColumnElement[bool]:
    """Return a hard SQL filter for candidate visibility scopes."""
    if has_admin_access(context):
        return true()

    permitted = [
        and_(
            MemoryCandidate.scope.in_(("user_private", "user_shared_agents")),
            MemoryCandidate.owner_id == context.user_id,
        )
    ]
    if context.agent_id is not None:
        permitted.append(
            and_(
                MemoryCandidate.scope == "agent_private",
                MemoryCandidate.owner_id == context.user_id,
                MemoryCandidate.agent_id == context.agent_id,
            )
        )
    if "memory:tenant_shared" in context.scopes:
        permitted.append(MemoryCandidate.scope == "tenant_shared")
    return or_(*permitted)
