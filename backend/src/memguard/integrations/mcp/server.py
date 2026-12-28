"""MCP server facade with safe defaults and server-derived identity."""

from typing import Any
from uuid import UUID

from memguard.api.schemas.memories import CandidateCreate
from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthorizationError, ValidationError
from memguard.integrations.mcp.auth import authenticate_mcp_request
from memguard.integrations.mcp.tools import (
    DESTRUCTIVE_TOOL_NAMES,
    SAFE_TOOL_NAMES,
    flag_memory_tool,
    get_effective_policy_tool,
    get_history_tool,
    get_memory_tool,
    require_destructive_scope,
    search_tool,
    submit_candidate_tool,
)
from memguard.storage.database import rls_transaction


class MemGuardMCPServer:
    """Host-configured MCP facade; callers cannot supply tenant or user identity."""

    def __init__(
        self,
        *,
        settings: Settings,
        host_api_key: str,
        enable_destructive: bool = False,
    ) -> None:
        self._settings = settings
        self._host_api_key = host_api_key
        self._enable_destructive = enable_destructive

    async def authenticate(self) -> AuthContext:
        return await authenticate_mcp_request(self._host_api_key, settings=self._settings)

    async def available_tools(self) -> tuple[str, ...]:
        context = await self.authenticate()
        names = set(SAFE_TOOL_NAMES)
        if self._enable_destructive and "memory:destructive" in context.scopes:
            names.update(DESTRUCTIVE_TOOL_NAMES)
        return tuple(sorted(names))

    async def dispatch(self, name: str, arguments: dict[str, Any]) -> Any:
        """Dispatch through a transaction whose identity came from the host API key."""
        if any(key in arguments for key in ("tenant_id", "user_id", "agent_id", "roles", "scopes")):
            raise AuthorizationError("Identity fields are server-derived and cannot be supplied.")
        context = await self.authenticate()
        if name in DESTRUCTIVE_TOOL_NAMES:
            require_destructive_scope(context, enabled=self._enable_destructive)
            raise ValidationError(f"MCP tool '{name}' is not enabled in this adapter build.")
        if name not in SAFE_TOOL_NAMES:
            raise ValidationError(f"Unknown or disabled MCP tool: {name}.")
        async with rls_transaction(context, settings=self._settings) as session:
            return await dispatch_safe_tool(
                session, context=context, name=name, arguments=arguments
            )

    def as_fastmcp(self) -> Any:
        """Build an optional FastMCP transport with the host key kept outside tool schemas."""
        try:
            from mcp.server.fastmcp import FastMCP
        except ImportError as exc:
            raise RuntimeError("Install the 'mcp' dependency to expose an MCP transport.") from exc
        server = FastMCP("MemGuard")
        for tool_name in SAFE_TOOL_NAMES:
            self._register_fastmcp_tool(server, tool_name)
        return server

    def _register_fastmcp_tool(self, server: Any, name: str) -> None:
        async def invoke(arguments: dict[str, Any]) -> Any:
            return await self.dispatch(name, arguments)

        invoke.__name__ = name
        server.tool(name=name)(invoke)


async def dispatch_safe_tool(
    session: Any,
    *,
    context: AuthContext,
    name: str,
    arguments: dict[str, Any],
) -> Any:
    if name == "search":
        return await search_tool(
            session,
            context=context,
            query_vector=arguments.get("query_vector", []),
            query_text=arguments.get("query_text"),
            top_k=int(arguments.get("top_k", 5)),
        )
    if name == "submit_candidate":
        candidate_arguments = arguments.get(
            "candidate",
            {key: value for key, value in arguments.items() if key != "idempotency_key"},
        )
        if not isinstance(candidate_arguments, dict):
            raise ValidationError("candidate must be an object.")
        payload = CandidateCreate.model_validate(candidate_arguments)
        return await submit_candidate_tool(
            session,
            context=context,
            payload=payload,
            idempotency_key=arguments.get("idempotency_key"),
        )
    if name == "get_memory":
        return await get_memory_tool(
            session, context=context, memory_id=UUID(str(arguments["memory_id"]))
        )
    if name == "get_history":
        return await get_history_tool(
            session, context=context, memory_id=UUID(str(arguments["memory_id"]))
        )
    if name == "flag_memory":
        return await flag_memory_tool(
            session,
            context=context,
            memory_id=UUID(str(arguments["memory_id"])),
            expected_version=int(arguments["expected_version"]),
            reason=str(arguments["reason"]),
        )
    if name == "get_effective_policy":
        return await get_effective_policy_tool(session, context=context)
    raise ValidationError(f"Unknown or disabled MCP tool: {name}.")
