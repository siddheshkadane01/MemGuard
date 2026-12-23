"""Async SQLAlchemy engine and transaction-local RLS helpers."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from memguard.core.config import Settings, get_settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import ConfigurationError

_runtime_engines: WeakKeyDictionary[
    asyncio.AbstractEventLoop,
    dict[str, AsyncEngine],
] = WeakKeyDictionary()
_migration_engines: WeakKeyDictionary[
    asyncio.AbstractEventLoop,
    dict[str, AsyncEngine],
] = WeakKeyDictionary()


def get_runtime_engine(database_url: str) -> AsyncEngine:
    """Create a pooled runtime engine for the explicitly supplied app URL."""
    loop = asyncio.get_running_loop()
    engines = _runtime_engines.setdefault(loop, {})
    if database_url not in engines:
        engines[database_url] = create_async_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            pool_timeout=30,
        )
    return engines[database_url]


def get_migration_engine(database_url: str) -> AsyncEngine:
    """Create a migration engine for the explicitly supplied owner URL."""
    loop = asyncio.get_running_loop()
    engines = _migration_engines.setdefault(loop, {})
    if database_url not in engines:
        engines[database_url] = create_async_engine(database_url, pool_pre_ping=True)
    return engines[database_url]


def _runtime_url(settings: Settings) -> str:
    if settings.database_url is None:
        raise ConfigurationError(
            "MEMGUARD_DATABASE_URL is required to create a runtime database session."
        )
    return settings.database_url.get_secret_value()


def _migration_url(settings: Settings) -> str:
    if settings.migration_database_url is None:
        raise ConfigurationError("MEMGUARD_MIGRATION_DATABASE_URL is required for migrations.")
    return settings.migration_database_url.get_secret_value()


@asynccontextmanager
async def rls_transaction(
    ctx: AuthContext,
    *,
    settings: Settings | None = None,
) -> AsyncIterator[AsyncSession]:
    """Run work in an explicit transaction with transaction-local RLS context."""
    resolved_settings = settings if settings is not None else get_settings()
    engine = get_runtime_engine(_runtime_url(resolved_settings))
    session_factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
        autoflush=False,
    )

    async with session_factory() as session:
        async with session.begin():
            await session.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": str(ctx.tenant_id)},
            )
            await session.execute(
                text("SELECT set_config('app.user_id', :user_id, true)"),
                {"user_id": str(ctx.user_id)},
            )
            await session.execute(
                text("SELECT set_config('app.agent_id', :agent_id, true)"),
                {"agent_id": str(ctx.agent_id) if ctx.agent_id is not None else ""},
            )
            yield session


scoped_session = rls_transaction
