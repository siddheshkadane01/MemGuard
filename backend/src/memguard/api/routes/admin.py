"""Owner-only API-key management endpoints."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from memguard.api.admin_auth import (
    AdminContext,
    AdminLogin,
    AdminToken,
    check_admin_login_rate_limit,
    clear_admin_login_rate_limit,
    create_admin_token,
    require_admin,
)
from memguard.core.api_keys import generate_api_key, hash_api_key
from memguard.core.config import Settings
from memguard.core.exceptions import ConfigurationError, ConflictError, NotFoundError
from memguard.storage.database import get_runtime_engine
from memguard.storage.models import Agent, ApiKey, AuditEvent, Tenant, User

router = APIRouter(prefix="/admin", tags=["admin"])
CurrentAdmin = Annotated[AdminContext, Depends(require_admin)]
AllowedScope = Literal[
    "memory:read",
    "memory:tenant_shared",
    "memory:admin",
    "memory:destructive",
]


def _default_scopes() -> list[AllowedScope]:
    return ["memory:read"]


class TenantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str


class PrincipalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    email: str | None = None
    is_active: bool


class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    agent_id: UUID | None = None
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    scopes: list[AllowedScope] = Field(default_factory=_default_scopes, min_length=1)
    expires_at: datetime | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name must not be blank.")
        return value

    @field_validator("scopes")
    @classmethod
    def unique_scopes(cls, value: list[AllowedScope]) -> list[AllowedScope]:
        if len(value) != len(set(value)):
            raise ValueError("Scopes must not contain duplicates.")
        return value

    @field_validator("expires_at")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Expiration timestamp must include a timezone.")
        if value is not None and value <= datetime.now(UTC):
            raise ValueError("Expiration timestamp must be in the future.")
        return value


class ApiKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    user_id: UUID
    agent_id: UUID | None
    name: str
    description: str | None
    key_prefix: str | None
    scopes: list[str]
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiKeyCreated(ApiKeyResponse):
    key: str


@asynccontextmanager
async def _tenant_session(
    request: Request,
    tenant_id: UUID,
) -> AsyncGenerator[AsyncSession, None]:
    settings: Settings = request.app.state.settings
    if settings.database_url is None:
        raise ConfigurationError("MEMGUARD_DATABASE_URL is required for admin key management.")
    engine = get_runtime_engine(settings.database_url.get_secret_value())
    session_factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with session_factory() as session:
        async with session.begin():
            await session.execute(
                text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
                {"tenant_id": str(tenant_id)},
            )
            yield session


async def _require_tenant(session: AsyncSession, tenant_id: UUID) -> Tenant:
    tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    if tenant is None:
        raise NotFoundError()
    return tenant


async def _create_tenant_api_key(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    payload: ApiKeyCreate,
    settings: Settings,
    admin_username: str,
) -> tuple[ApiKey, str]:
    tenant = await _require_tenant(session, tenant_id)
    if not tenant.is_active:
        raise ConflictError("Cannot issue API keys for an inactive tenant.")
    if settings.api_key_pepper is None:
        raise ConfigurationError("MEMGUARD_API_KEY_PEPPER is required to create API keys.")
    user = await session.scalar(
        select(User).where(
            User.id == payload.user_id,
            User.tenant_id == tenant_id,
            User.is_active.is_(True),
        )
    )
    if user is None:
        raise NotFoundError("Active user not found.")
    if payload.agent_id is not None:
        agent = await session.scalar(
            select(Agent).where(
                Agent.id == payload.agent_id,
                Agent.tenant_id == tenant_id,
                Agent.is_active.is_(True),
            )
        )
        if agent is None:
            raise NotFoundError("Active agent not found.")

    raw_key = generate_api_key()
    api_key = ApiKey(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=payload.user_id,
        agent_id=payload.agent_id,
        name=payload.name,
        description=payload.description,
        key_prefix=raw_key[len("mg_live_") : len("mg_live_") + 8],
        key_hash=hash_api_key(
            raw_key,
            settings.api_key_pepper.get_secret_value(),
        ),
        scopes=list(payload.scopes),
        expires_at=payload.expires_at,
    )
    session.add(api_key)
    session.add(
        AuditEvent(
            id=uuid4(),
            tenant_id=tenant_id,
            actor_id=None,
            event_type="api_key.created",
            event_data={
                "api_key_id": str(api_key.id),
                "name": api_key.name,
                "scopes": api_key.scopes,
                "admin_username": admin_username,
            },
        )
    )
    await session.flush()
    return api_key, raw_key


def _created_response(api_key: ApiKey, raw_key: str) -> ApiKeyCreated:
    response_data = ApiKeyResponse.model_validate(api_key).model_dump()
    return ApiKeyCreated(**response_data, key=raw_key)


@router.post("/auth/login", response_model=AdminToken)
async def admin_login(payload: AdminLogin, request: Request) -> AdminToken:
    settings: Settings = request.app.state.settings
    rate_limit_key = await check_admin_login_rate_limit(request, settings)
    token = create_admin_token(
        settings,
        payload.username,
        payload.password.get_secret_value(),
    )
    await clear_admin_login_rate_limit(settings, rate_limit_key)
    return token


@router.get("/tenants/{tenant_id}", response_model=TenantResponse)
async def get_tenant(
    tenant_id: UUID,
    request: Request,
    _: CurrentAdmin,
) -> TenantResponse:
    async with _tenant_session(request, tenant_id) as session:
        tenant = await _require_tenant(session, tenant_id)
        return TenantResponse.model_validate(tenant)


@router.get("/tenants/{tenant_id}/users", response_model=list[PrincipalResponse])
async def list_tenant_users(
    tenant_id: UUID,
    request: Request,
    _: CurrentAdmin,
    active_only: Annotated[bool, Query()] = True,
) -> list[PrincipalResponse]:
    async with _tenant_session(request, tenant_id) as session:
        await _require_tenant(session, tenant_id)
        statement = select(User).where(User.tenant_id == tenant_id)
        if active_only:
            statement = statement.where(User.is_active.is_(True))
        users = (await session.scalars(statement.order_by(User.display_name))).all()
        return [
            PrincipalResponse(
                id=user.id,
                name=user.display_name,
                email=user.email,
                is_active=user.is_active,
            )
            for user in users
        ]


@router.get("/tenants/{tenant_id}/agents", response_model=list[PrincipalResponse])
async def list_tenant_agents(
    tenant_id: UUID,
    request: Request,
    _: CurrentAdmin,
    active_only: Annotated[bool, Query()] = True,
) -> list[PrincipalResponse]:
    async with _tenant_session(request, tenant_id) as session:
        await _require_tenant(session, tenant_id)
        statement = select(Agent).where(Agent.tenant_id == tenant_id)
        if active_only:
            statement = statement.where(Agent.is_active.is_(True))
        agents = (await session.scalars(statement.order_by(Agent.name))).all()
        return [
            PrincipalResponse(id=agent.id, name=agent.name, is_active=agent.is_active)
            for agent in agents
        ]


@router.get("/tenants/{tenant_id}/api-keys", response_model=list[ApiKeyResponse])
async def list_api_keys(
    tenant_id: UUID,
    request: Request,
    _: CurrentAdmin,
) -> list[ApiKeyResponse]:
    async with _tenant_session(request, tenant_id) as session:
        await _require_tenant(session, tenant_id)
        keys = (
            await session.scalars(
                select(ApiKey)
                .where(ApiKey.tenant_id == tenant_id)
                .order_by(ApiKey.created_at.desc())
            )
        ).all()
        return [ApiKeyResponse.model_validate(api_key) for api_key in keys]


@router.post(
    "/tenants/{tenant_id}/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_api_key(
    tenant_id: UUID,
    payload: ApiKeyCreate,
    request: Request,
    context: CurrentAdmin,
) -> ApiKeyCreated:
    settings: Settings = request.app.state.settings
    async with _tenant_session(request, tenant_id) as session:
        api_key, raw_key = await _create_tenant_api_key(
            session,
            tenant_id=tenant_id,
            payload=payload,
            settings=settings,
            admin_username=context.username,
        )
        return _created_response(api_key, raw_key)


@router.post(
    "/tenants/{tenant_id}/api-keys/{key_id}/rotate",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
)
async def rotate_api_key(
    tenant_id: UUID,
    key_id: UUID,
    payload: ApiKeyCreate,
    request: Request,
    context: CurrentAdmin,
) -> ApiKeyCreated:
    settings: Settings = request.app.state.settings
    async with _tenant_session(request, tenant_id) as session:
        current_key = await session.scalar(
            select(ApiKey).where(
                ApiKey.id == key_id,
                ApiKey.tenant_id == tenant_id,
                ApiKey.revoked_at.is_(None),
            )
        )
        if current_key is None:
            raise NotFoundError()
        replacement, raw_key = await _create_tenant_api_key(
            session,
            tenant_id=tenant_id,
            payload=payload,
            settings=settings,
            admin_username=context.username,
        )
        current_key.revoked_at = datetime.now(UTC)
        session.add(
            AuditEvent(
                id=uuid4(),
                tenant_id=tenant_id,
                actor_id=None,
                event_type="api_key.rotated",
                event_data={
                    "api_key_id": str(current_key.id),
                    "replacement_api_key_id": str(replacement.id),
                    "admin_username": context.username,
                },
            )
        )
        await session.flush()
        return _created_response(replacement, raw_key)


@router.post("/tenants/{tenant_id}/api-keys/{key_id}/revoke", response_model=ApiKeyResponse)
async def revoke_api_key(
    tenant_id: UUID,
    key_id: UUID,
    request: Request,
    context: CurrentAdmin,
) -> ApiKeyResponse:
    async with _tenant_session(request, tenant_id) as session:
        await _require_tenant(session, tenant_id)
        api_key = await session.scalar(
            select(ApiKey).where(
                ApiKey.id == key_id,
                ApiKey.tenant_id == tenant_id,
                ApiKey.revoked_at.is_(None),
            )
        )
        if api_key is None:
            raise NotFoundError()
        api_key.revoked_at = datetime.now(UTC)
        session.add(
            AuditEvent(
                id=uuid4(),
                tenant_id=tenant_id,
                actor_id=None,
                event_type="api_key.revoked",
                event_data={
                    "api_key_id": str(api_key.id),
                    "name": api_key.name,
                    "admin_username": context.username,
                },
            )
        )
        await session.flush()
        return ApiKeyResponse.model_validate(api_key)
