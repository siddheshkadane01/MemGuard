"""Integration tests for transaction-local RLS context and pooled connections."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.storage.database import get_runtime_engine, rls_transaction

DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"


def _app_db_url() -> str:
    return os.getenv("MEMGUARD_DATABASE_URL", DEFAULT_APP_DB_URL)


def _settings() -> Settings:
    return Settings(
        env="test",
        database_url=_app_db_url(),
    )


async def _current_setting(session: object, key: str) -> str | None:
    result = await session.execute(  # type: ignore[attr-defined]
        text("SELECT current_setting(:key, true)"),
        {"key": key},
    )
    return result.scalar_one_or_none()


@pytest.mark.integration
async def test_rls_context_does_not_leak_across_commits() -> None:
    first_tenant = uuid4()
    second_tenant = uuid4()

    async with rls_transaction(
        AuthContext(
            tenant_id=first_tenant,
            user_id=uuid4(),
            agent_id=uuid4(),
        ),
        settings=_settings(),
    ) as session:
        assert await _current_setting(session, "app.tenant_id") == str(first_tenant)

    async with rls_transaction(
        AuthContext(
            tenant_id=second_tenant,
            user_id=uuid4(),
            agent_id=None,
        ),
        settings=_settings(),
    ) as session:
        assert await _current_setting(session, "app.tenant_id") == str(second_tenant)

    # A separate transaction on a potentially reused pool connection must be reset.
    engine = get_runtime_engine(_app_db_url())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        async with session.begin():
            assert await _current_setting(session, "app.tenant_id") in {None, ""}


@pytest.mark.integration
async def test_rls_context_does_not_leak_after_rollback() -> None:
    tenant = uuid4()

    with pytest.raises(RuntimeError, match="forced rollback"):
        async with rls_transaction(
            AuthContext(
                tenant_id=tenant,
                user_id=uuid4(),
                agent_id=uuid4(),
            ),
            settings=_settings(),
        ) as session:
            assert await _current_setting(session, "app.tenant_id") == str(tenant)
            raise RuntimeError("forced rollback")

    engine = get_runtime_engine(_app_db_url())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        async with session.begin():
            assert await _current_setting(session, "app.tenant_id") in {None, ""}
