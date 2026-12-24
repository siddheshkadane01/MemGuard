"""Bearer API-key authentication dependency."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthenticationError
from memguard.storage.repositories import ApiKeyRepository

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_auth_context(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(_bearer_scheme),
    ],
) -> AuthContext:
    """Resolve tenant and principal identity only from a persisted API key."""
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise AuthenticationError()
    settings: Settings = request.app.state.settings
    request_id = getattr(request.state, "request_id", "")
    return await ApiKeyRepository(settings).authenticate(
        credentials.credentials,
        request_id=request_id,
    )
