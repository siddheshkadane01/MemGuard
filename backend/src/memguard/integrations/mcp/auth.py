"""Server-derived authentication for MCP transports."""

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.storage.repositories import ApiKeyRepository


async def authenticate_mcp_request(raw_api_key: str, *, settings: Settings) -> AuthContext:
    """Authenticate the host-supplied bearer key; never accept identity fields from tools."""
    return await ApiKeyRepository(settings).authenticate(raw_api_key, request_id="mcp")
