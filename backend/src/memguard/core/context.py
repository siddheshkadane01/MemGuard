"""Authentication context used to scope transaction-local database access."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AuthContext:
    tenant_id: UUID
    user_id: UUID
    agent_id: UUID | None
    roles: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    request_id: str = ""
