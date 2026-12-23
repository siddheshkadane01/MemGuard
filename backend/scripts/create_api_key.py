"""Create a pepper-hashed API key for an existing local tenant user."""

import argparse
import asyncio
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from memguard.core.api_keys import generate_api_key, hash_api_key
from memguard.core.config import Settings, get_settings
from memguard.core.exceptions import ConfigurationError
from memguard.storage.models import Agent, ApiKey, User


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", required=True, type=UUID)
    parser.add_argument("--user-id", required=True, type=UUID)
    parser.add_argument("--agent-id", type=UUID)
    parser.add_argument(
        "--scope",
        action="append",
        dest="scopes",
        default=[],
        help="Allowed scope; may be supplied more than once (default: memory:read).",
    )
    parser.add_argument(
        "--expires-at",
        type=datetime.fromisoformat,
        help="Optional ISO-8601 expiration timestamp.",
    )
    return parser.parse_args()


async def create_api_key(
    *,
    tenant_id: UUID,
    user_id: UUID,
    agent_id: UUID | None,
    scopes: list[str],
    expires_at: datetime | None,
    settings: Settings | None = None,
) -> str:
    """Persist only a keyed digest and return the plaintext key to display once."""
    resolved = settings if settings is not None else get_settings()
    if resolved.migration_database_url is None:
        raise ConfigurationError("MEMGUARD_MIGRATION_DATABASE_URL is required to create API keys.")
    if resolved.api_key_pepper is None:
        raise ConfigurationError("MEMGUARD_API_KEY_PEPPER is required to create API keys.")

    engine = create_async_engine(
        resolved.migration_database_url.get_secret_value(),
        pool_pre_ping=True,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    raw_key = generate_api_key()

    try:
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": str(tenant_id)},
                )
                user = await session.scalar(
                    select(User).where(
                        User.tenant_id == tenant_id,
                        User.id == user_id,
                        User.is_active.is_(True),
                    )
                )
                if user is None:
                    raise ValueError("No active user found for the supplied tenant and user IDs.")

                if agent_id is not None:
                    agent = await session.scalar(
                        select(Agent).where(
                            Agent.tenant_id == tenant_id,
                            Agent.id == agent_id,
                            Agent.is_active.is_(True),
                        )
                    )
                    if agent is None:
                        raise ValueError(
                            "No active agent found for the supplied tenant and agent IDs."
                        )

                session.add(
                    ApiKey(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        user_id=user_id,
                        agent_id=agent_id,
                        key_hash=hash_api_key(
                            raw_key,
                            resolved.api_key_pepper.get_secret_value(),
                        ),
                        scopes=scopes or ["memory:read"],
                        expires_at=expires_at,
                    )
                )
                await session.flush()
    finally:
        await engine.dispose()

    return raw_key


async def _main() -> None:
    args = _arguments()
    raw_key = await create_api_key(
        tenant_id=args.tenant_id,
        user_id=args.user_id,
        agent_id=args.agent_id,
        scopes=args.scopes,
        expires_at=args.expires_at,
    )
    print(f"API key (shown once): {raw_key}")


if __name__ == "__main__":
    asyncio.run(_main())
