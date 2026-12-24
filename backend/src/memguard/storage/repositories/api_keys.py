"""API-key lookup and trusted authentication context construction."""

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from memguard.core.api_keys import hash_api_key
from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthenticationError, ConfigurationError
from memguard.storage.database import get_runtime_engine
from memguard.storage.models import Agent, ApiKey, Tenant, User


class ApiKeyRepository:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def authenticate(
        self,
        raw_key: str,
        *,
        request_id: str = "",
    ) -> AuthContext:
        if not raw_key.startswith("mg_live_"):
            raise AuthenticationError()
        if self._settings.api_key_pepper is None:
            raise ConfigurationError("MEMGUARD_API_KEY_PEPPER is required for API-key auth.")
        if self._settings.database_url is None:
            raise ConfigurationError("MEMGUARD_DATABASE_URL is required for API-key auth.")

        digest = hash_api_key(
            raw_key,
            self._settings.api_key_pepper.get_secret_value(),
        )
        engine = get_runtime_engine(self._settings.database_url.get_secret_value())
        session_factory = async_sessionmaker(
            engine,
            expire_on_commit=False,
            autoflush=False,
        )
        async with session_factory() as session:
            async with session.begin():
                await session.execute(
                    text("SELECT set_config('app.api_key_hash', :key_hash, true)"),
                    {"key_hash": digest},
                )
                api_key = await session.scalar(
                    select(ApiKey).where(
                        ApiKey.key_hash == digest,
                        ApiKey.revoked_at.is_(None),
                        or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > func.now()),
                    )
                )
                if api_key is None:
                    raise AuthenticationError()

                await session.execute(
                    text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                    {"tenant_id": str(api_key.tenant_id)},
                )
                tenant = await session.scalar(
                    select(Tenant).where(
                        Tenant.id == api_key.tenant_id,
                        Tenant.is_active.is_(True),
                    )
                )
                user = await session.scalar(
                    select(User).where(
                        User.id == api_key.user_id,
                        User.tenant_id == api_key.tenant_id,
                        User.is_active.is_(True),
                    )
                )
                agent = None
                if api_key.agent_id is not None:
                    agent = await session.scalar(
                        select(Agent).where(
                            Agent.id == api_key.agent_id,
                            Agent.tenant_id == api_key.tenant_id,
                            Agent.is_active.is_(True),
                        )
                    )
                if (
                    tenant is None
                    or user is None
                    or (api_key.agent_id is not None and agent is None)
                ):
                    raise AuthenticationError()

                if not all(isinstance(scope, str) for scope in api_key.scopes):
                    raise AuthenticationError()
                scopes = tuple(api_key.scopes)
                roles = (
                    ("user", "admin")
                    if {"admin", "memory:admin"}.intersection(scopes)
                    else ("user",)
                )
                return AuthContext(
                    tenant_id=api_key.tenant_id,
                    user_id=api_key.user_id,
                    agent_id=api_key.agent_id,
                    roles=roles,
                    scopes=scopes,
                    request_id=request_id,
                )
