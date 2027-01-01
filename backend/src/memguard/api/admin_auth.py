"""JWT authentication for the single-owner administration API."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from redis.asyncio import Redis
from starlette.requests import Request

from memguard.core.config import Settings
from memguard.core.exceptions import (
    AuthenticationError,
    ConfigurationError,
    RateLimitError,
)

_bearer_scheme = HTTPBearer(auto_error=False)
_ADMIN_ISSUER = "memguard-admin"
_ADMIN_AUDIENCE = "memguard-admin"


class AdminLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    password: SecretStr


class AdminToken(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = Field(default_factory=lambda: "bearer")
    expires_in: int


class AdminContext(BaseModel):
    username: str


def _admin_settings(settings: Settings) -> tuple[str, str, str]:
    if (
        settings.admin_username is None
        or settings.admin_password is None
        or settings.admin_jwt_secret is None
        or not settings.admin_username.strip()
        or not settings.admin_password.get_secret_value()
    ):
        raise ConfigurationError("Admin authentication is not configured.")
    secret = settings.admin_jwt_secret.get_secret_value()
    if len(secret) < 32:
        raise ConfigurationError("MEMGUARD_ADMIN_JWT_SECRET must be at least 32 characters.")
    return settings.admin_username, settings.admin_password.get_secret_value(), secret


def create_admin_token(settings: Settings, username: str, password: str) -> AdminToken:
    """Validate configured owner credentials and issue a short-lived JWT."""
    expected_username, expected_password, secret = _admin_settings(settings)
    username_matches = hmac.compare_digest(username.encode(), expected_username.encode())
    password_matches = hmac.compare_digest(password.encode(), expected_password.encode())
    if not (username_matches and password_matches):
        raise AuthenticationError("Invalid administrator credentials.")

    expires_in = settings.admin_jwt_expiry_minutes * 60
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": expected_username,
            "iss": _ADMIN_ISSUER,
            "aud": _ADMIN_AUDIENCE,
            "iat": now,
            "exp": now + timedelta(seconds=expires_in),
        },
        secret,
        algorithm="HS256",
    )
    return AdminToken(access_token=token, expires_in=expires_in)


async def check_admin_login_rate_limit(request: Request, settings: Settings) -> str | None:
    """Limit owner login attempts using shared Redis state in deployed environments."""
    if settings.redis_url is None:
        if settings.env in {"staging", "prod"}:
            raise ConfigurationError("MEMGUARD_REDIS_URL is required for admin login protection.")
        return None

    _, _, secret = _admin_settings(settings)
    client_host = request.client.host if request.client is not None else "unknown"
    client_hash = hmac.new(
        secret.encode(),
        client_host.encode(),
        hashlib.sha256,
    ).hexdigest()
    key = f"memguard:admin-login:{client_hash}"
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        attempts = await redis.incr(key)
        if attempts == 1:
            await redis.expire(key, 900)
        if attempts > 5:
            raise RateLimitError("Too many admin login attempts. Try again in 15 minutes.")
        return key
    finally:
        await redis.aclose()


async def clear_admin_login_rate_limit(settings: Settings, key: str | None) -> None:
    if key is None or settings.redis_url is None:
        return
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        await redis.delete(key)
    finally:
        await redis.aclose()


async def require_admin(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(_bearer_scheme),
    ],
) -> AdminContext:
    """Validate a signed admin JWT independently of tenant API-key authentication."""
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise AuthenticationError()
    settings: Settings = request.app.state.settings
    expected_username, _, secret = _admin_settings(settings)
    try:
        payload = jwt.decode(
            credentials.credentials,
            secret,
            algorithms=["HS256"],
            issuer=_ADMIN_ISSUER,
            audience=_ADMIN_AUDIENCE,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError() from exc

    username = payload.get("sub")
    if not isinstance(username, str) or not hmac.compare_digest(
        username.encode(),
        expected_username.encode(),
    ):
        raise AuthenticationError()
    return AdminContext(username=username)
