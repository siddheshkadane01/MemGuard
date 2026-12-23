"""Idempotently create local demo identities, API keys, and an embedding model."""

import asyncio
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from memguard.core.api_keys import generate_api_key, hash_api_key
from memguard.core.config import Settings, get_settings
from memguard.core.exceptions import ConfigurationError
from memguard.storage.models import Agent, ApiKey, EmbeddingModel, Tenant, User

TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
TENANT_TWO = UUID("00000000-0000-4000-8000-000000000002")
USER_ONE = UUID("00000000-0000-4000-8000-000000000011")
USER_TWO = UUID("00000000-0000-4000-8000-000000000012")
AGENT_ONE = UUID("00000000-0000-4000-8000-000000000021")
API_KEY_ONE = UUID("00000000-0000-4000-8000-000000000031")
API_KEY_TWO = UUID("00000000-0000-4000-8000-000000000032")


async def seed_data(
    settings: Settings | None = None,
    *,
    show_api_keys: bool = True,
) -> tuple[str, ...]:
    """Seed stable local demo records; display each generated key only once."""
    resolved = settings if settings is not None else get_settings()
    if resolved.migration_database_url is None:
        raise ConfigurationError("MEMGUARD_MIGRATION_DATABASE_URL is required to seed data.")
    if resolved.api_key_pepper is None:
        raise ConfigurationError("MEMGUARD_API_KEY_PEPPER is required to seed API keys.")

    engine = create_async_engine(
        resolved.migration_database_url.get_secret_value(),
        pool_pre_ping=True,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    created_keys: list[str] = []
    keys_to_display: list[tuple[str, str]] = []
    pepper = resolved.api_key_pepper.get_secret_value()

    try:
        async with session_factory() as session:
            async with session.begin():
                await session.execute(text("UPDATE embedding_models SET is_active = false"))
                await session.execute(
                    insert(EmbeddingModel)
                    .values(
                        model_key=resolved.embedding_model_key,
                        provider=resolved.embedding_provider,
                        model_name=resolved.embedding_model,
                        dimension=resolved.embedding_dimension,
                        distance_metric="cosine",
                        is_active=True,
                    )
                    .on_conflict_do_update(
                        index_elements=[EmbeddingModel.model_key],
                        set_={
                            "provider": resolved.embedding_provider,
                            "model_name": resolved.embedding_model,
                            "dimension": resolved.embedding_dimension,
                            "distance_metric": "cosine",
                            "is_active": True,
                        },
                    )
                )

                seed_tenants = (
                    (TENANT_ONE, "demo-acme", "Demo Acme"),
                    (TENANT_TWO, "demo-zenith", "Demo Zenith"),
                )
                for tenant_id, slug, name in seed_tenants:
                    await session.execute(
                        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                        {"tenant_id": str(tenant_id)},
                    )
                    await session.execute(
                        insert(Tenant)
                        .values(id=tenant_id, slug=slug, name=name, is_active=True)
                        .on_conflict_do_update(
                            index_elements=[Tenant.id],
                            set_={"slug": slug, "name": name, "is_active": True},
                        )
                    )

                seed_users = (
                    (TENANT_ONE, USER_ONE, "alex@example.test", "Alex Example"),
                    (TENANT_TWO, USER_TWO, "sam@example.test", "Sam Example"),
                )
                for tenant_id, user_id, email, display_name in seed_users:
                    await session.execute(
                        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                        {"tenant_id": str(tenant_id)},
                    )
                    await session.execute(
                        insert(User)
                        .values(
                            id=user_id,
                            tenant_id=tenant_id,
                            email=email,
                            display_name=display_name,
                            is_active=True,
                        )
                        .on_conflict_do_update(
                            index_elements=[User.tenant_id, User.email],
                            set_={"display_name": display_name, "is_active": True},
                        )
                    )

                await session.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": str(TENANT_ONE)},
                )
                await session.execute(
                    insert(Agent)
                    .values(
                        id=AGENT_ONE,
                        tenant_id=TENANT_ONE,
                        name="demo-agent",
                        trust_config={},
                        is_active=True,
                    )
                    .on_conflict_do_update(
                        index_elements=[Agent.tenant_id, Agent.name],
                        set_={"trust_config": {}, "is_active": True},
                    )
                )

                for (
                    tenant_id,
                    user_id,
                    agent_id,
                    key_id,
                    label,
                ) in (
                    (TENANT_ONE, USER_ONE, AGENT_ONE, API_KEY_ONE, "demo-user-one"),
                    (TENANT_TWO, USER_TWO, None, API_KEY_TWO, "demo-user-two"),
                ):
                    await session.execute(
                        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                        {"tenant_id": str(tenant_id)},
                    )
                    raw_key = generate_api_key()
                    result = await session.execute(
                        insert(ApiKey)
                        .values(
                            id=key_id,
                            tenant_id=tenant_id,
                            user_id=user_id,
                            agent_id=agent_id,
                            key_hash=hash_api_key(raw_key, pepper),
                            scopes=["memory:read", "memory:write"],
                        )
                        .on_conflict_do_nothing(index_elements=[ApiKey.id])
                        .returning(ApiKey.id)
                    )
                    if result.scalar_one_or_none() is not None:
                        created_keys.append(raw_key)
                        keys_to_display.append((label, raw_key))
    finally:
        await engine.dispose()

    if show_api_keys:
        for label, raw_key in keys_to_display:
            print(f"{label} API key (shown once): {raw_key}")
    if not created_keys:
        print("Seed records already exist; no API keys were displayed.")
    return tuple(created_keys)


if __name__ == "__main__":
    asyncio.run(seed_data())
