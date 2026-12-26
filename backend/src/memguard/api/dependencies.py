"""Shared authenticated request dependencies for the v1 API."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.api.auth import get_auth_context
from memguard.core.context import AuthContext
from memguard.storage.database import rls_transaction

CurrentAuth = Annotated[AuthContext, Depends(get_auth_context)]


async def get_db_session(
    request: Request,
    context: CurrentAuth,
) -> AsyncIterator[AsyncSession]:
    """Open one transaction with tenant/user/agent settings for the request."""
    async with rls_transaction(context, settings=request.app.state.settings) as session:
        session.info["settings"] = request.app.state.settings
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db_session)]
