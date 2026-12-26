"""Trusted identity for the LangGraph integration boundary."""

from dataclasses import dataclass
from uuid import UUID

from memguard.core.context import AuthContext


@dataclass(frozen=True, slots=True)
class TrustedRuntimeContext:
    """Identity supplied by the host application, never persisted in graph state."""

    tenant_id: UUID
    user_id: UUID
    agent_id: UUID | None
    roles: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    request_id: str = ""

    def as_auth_context(self) -> AuthContext:
        """Convert trusted adapter identity to the framework-independent context."""
        return AuthContext(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            agent_id=self.agent_id,
            roles=self.roles,
            scopes=self.scopes,
            request_id=self.request_id,
        )
