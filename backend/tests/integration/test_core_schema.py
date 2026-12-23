"""Integration tests for the core schema, RLS, and repeatable demo seeding."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID

import asyncpg
import pytest

from memguard.core.api_keys import hash_api_key
from memguard.core.config import Settings

TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
TENANT_TWO = UUID("00000000-0000-4000-8000-000000000002")
SEEDED_API_KEY_ONE = UUID("00000000-0000-4000-8000-000000000031")
SEED_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_data.py"
CREATE_API_KEY_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "create_api_key.py"
DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"
DEFAULT_MIGRATION_DB_URL = (
    "postgresql+asyncpg://memguard_owner:change-me-owner@127.0.0.1:5432/memguard"
)


def _settings() -> Settings:
    return Settings(
        env="test",
        database_url=os.getenv("MEMGUARD_DATABASE_URL", DEFAULT_APP_DB_URL),
        migration_database_url=os.getenv(
            "MEMGUARD_MIGRATION_DATABASE_URL",
            DEFAULT_MIGRATION_DB_URL,
        ),
        api_key_pepper=os.getenv(
            "MEMGUARD_API_KEY_PEPPER",
            "integration-test-pepper-not-a-production-secret",
        ),
    )


@pytest.mark.integration
async def test_core_schema_rls_privileges_and_seed_idempotency() -> None:
    settings = _settings()
    assert settings.database_url is not None
    assert settings.migration_database_url is not None
    assert settings.api_key_pepper is not None
    environment = os.environ.copy()
    environment.update(
        {
            "MEMGUARD_ENV": "test",
            "MEMGUARD_DATABASE_URL": settings.database_url.get_secret_value(),
            "MEMGUARD_MIGRATION_DATABASE_URL": (settings.migration_database_url.get_secret_value()),
            "MEMGUARD_API_KEY_PEPPER": settings.api_key_pepper.get_secret_value(),
        }
    )
    for _ in range(2):
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(SEED_SCRIPT),
            env=environment,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        assert process.returncode == 0, stderr.decode("utf-8")

    database_url = settings.database_url
    assert database_url is not None
    dsn = database_url.get_secret_value().replace(
        "postgresql+asyncpg://",
        "postgresql://",
        1,
    )
    conn = await asyncpg.connect(dsn)
    try:
        assert await conn.fetchval("SELECT current_user") == "memguard_app"
        assert (
            await conn.fetchval(
                "SELECT has_table_privilege(current_user, 'audit_events', 'UPDATE')"
            )
            is False
        )
        assert (
            await conn.fetchval(
                "SELECT has_table_privilege(current_user, 'audit_events', 'DELETE')"
            )
            is False
        )
        assert await conn.fetchval(
            "SELECT has_table_privilege(current_user, 'audit_events', 'INSERT')"
        )
        assert await conn.fetchval(
            "SELECT has_table_privilege(current_user, 'memory_versions', 'INSERT')"
        )
        assert (
            await conn.fetchval(
                "SELECT has_table_privilege(current_user, 'memory_versions', 'UPDATE')"
            )
            is False
        )
        assert await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_trigger
                WHERE tgname = 'audit_events_immutable'
                  AND NOT tgisinternal
            )
            """
        )

        rls_tables = {
            "tenants",
            "users",
            "agents",
            "api_keys",
            "memory_candidates",
            "memories",
            "memory_sources",
            "memory_versions",
            "memory_relations",
            "audit_events",
        }
        rows = await conn.fetch(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname = ANY($1::text[])
            """,
            list(rls_tables),
        )
        assert {row["relname"] for row in rows} == rls_tables
        assert all(row["relrowsecurity"] and row["relforcerowsecurity"] for row in rows)

        assert await conn.fetchval("SELECT count(*) FROM users") == 0
        async with conn.transaction():
            await conn.fetchval(
                "SELECT set_config('app.tenant_id', $1, true)",
                str(TENANT_ONE),
            )
            one_tenant_users = await conn.fetch("SELECT id, email FROM users ORDER BY email")
            assert len(one_tenant_users) == 1
            assert one_tenant_users[0]["id"] == UUID("00000000-0000-4000-8000-000000000011")
            assert await conn.fetchval("SELECT count(*) FROM tenants") == 1
            assert (
                await conn.fetchval(
                    "SELECT count(*) FROM api_keys WHERE id = $1",
                    SEEDED_API_KEY_ONE,
                )
                == 1
            )

        async with conn.transaction():
            await conn.fetchval(
                "SELECT set_config('app.tenant_id', $1, true)",
                str(TENANT_TWO),
            )
            tenant_one_users = await conn.fetch(
                "SELECT id FROM users WHERE tenant_id = $1",
                TENANT_ONE,
            )
            assert tenant_one_users == []
            assert await conn.fetchval("SELECT count(*) FROM users") == 1
    finally:
        await conn.close()


@pytest.mark.integration
async def test_create_api_key_persists_only_peppered_digest() -> None:
    settings = _settings()
    assert settings.database_url is not None
    assert settings.migration_database_url is not None
    assert settings.api_key_pepper is not None
    environment = os.environ.copy()
    environment.update(
        {
            "MEMGUARD_ENV": "test",
            "MEMGUARD_DATABASE_URL": settings.database_url.get_secret_value(),
            "MEMGUARD_MIGRATION_DATABASE_URL": (settings.migration_database_url.get_secret_value()),
            "MEMGUARD_API_KEY_PEPPER": settings.api_key_pepper.get_secret_value(),
        }
    )
    seed_process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(SEED_SCRIPT),
        env=environment,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, seed_stderr = await seed_process.communicate()
    assert seed_process.returncode == 0, seed_stderr.decode("utf-8")

    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(CREATE_API_KEY_SCRIPT),
        "--tenant-id",
        str(TENANT_ONE),
        "--user-id",
        "00000000-0000-4000-8000-000000000011",
        "--agent-id",
        "00000000-0000-4000-8000-000000000021",
        "--scope",
        "memory:read",
        env=environment,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode("utf-8")
    _, separator, raw_key = stdout.decode("utf-8").partition("API key (shown once): ")
    assert separator and raw_key.startswith("mg_live_"), "API-key command did not emit a key"

    dsn = settings.database_url.get_secret_value().replace(
        "postgresql+asyncpg://",
        "postgresql://",
        1,
    )
    conn = await asyncpg.connect(dsn)
    key_hash = hash_api_key(
        raw_key.strip(),
        settings.api_key_pepper.get_secret_value(),
    )
    try:
        async with conn.transaction():
            await conn.fetchval(
                "SELECT set_config('app.tenant_id', $1, true)",
                str(TENANT_ONE),
            )
            matching_hashes = await conn.fetch(
                "SELECT key_hash FROM api_keys WHERE tenant_id = $1",
                TENANT_ONE,
            )
        assert key_hash in {row["key_hash"] for row in matching_hashes}
    finally:
        await conn.close()
        owner_dsn = settings.migration_database_url.get_secret_value().replace(
            "postgresql+asyncpg://",
            "postgresql://",
            1,
        )
        owner_conn = await asyncpg.connect(owner_dsn)
        try:
            async with owner_conn.transaction():
                await owner_conn.fetchval(
                    "SELECT set_config('app.tenant_id', $1, true)",
                    str(TENANT_ONE),
                )
                await owner_conn.execute(
                    "DELETE FROM api_keys WHERE tenant_id = $1 AND key_hash = $2",
                    TENANT_ONE,
                    key_hash,
                )
        finally:
            await owner_conn.close()
