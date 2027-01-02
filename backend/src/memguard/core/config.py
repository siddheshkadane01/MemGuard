"""Typed application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for MemGuard.

    All secrets are optional in dev/test so the service can boot for local
    health checks and unit tests, and are strictly validated in staging/prod.
    """

    model_config = SettingsConfigDict(
        env_prefix="MEMGUARD_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Runtime
    env: Literal["dev", "test", "staging", "prod"] = "dev"
    service_name: str = "memguard"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["console", "json"] = "console"

    # Database (dual roles; runtime must never use superuser/owner)
    database_url: SecretStr | None = None
    migration_database_url: SecretStr | None = None

    # Redis (broker & short-lived cache only)
    redis_url: str | None = None

    # Cross-origin browser access is opt-in. Same-origin deployments need no CORS list.
    cors_allowed_origins: list[str] = Field(default_factory=list)

    # Auth bootstrap (hashed API keys — implemented in M05)
    api_key_pepper: SecretStr | None = None
    admin_username: str | None = None
    admin_password: SecretStr | None = None
    admin_jwt_secret: SecretStr | None = None
    admin_jwt_expiry_minutes: int = Field(default=480, ge=15, le=1440)

    # Providers (ADR-0001 default: OpenAI)
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    embedding_provider: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_model_key: str = "openai:text-embedding-3-small:v1"
    embedding_dimension: int = Field(default=1536, gt=0)
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")

    # Governance & API bounds
    default_memory_scope: Literal[
        "user_private",
        "agent_private",
        "user_shared_agents",
        "tenant_shared",
    ] = "user_private"
    async_writeback: bool = True
    max_top_k: int = Field(default=50, ge=1, le=500)
    max_page_limit: int = Field(default=100, ge=1, le=500)
    max_content_chars: int = Field(default=8000, ge=100, le=100_000)

    @model_validator(mode="after")
    def validate_deployed_secrets(self) -> "Settings":
        """Fail fast if staging/prod starts without required runtime secrets."""
        if self.env not in {"staging", "prod"}:
            return self

        if self.database_url is None or not self.database_url.get_secret_value().strip():
            raise ValueError("MEMGUARD_DATABASE_URL is required in staging/prod.")

        if self.api_key_pepper is None or len(self.api_key_pepper.get_secret_value().strip()) < 32:
            raise ValueError(
                "MEMGUARD_API_KEY_PEPPER must be at least 32 characters in staging/prod."
            )

        for origin in self.cors_allowed_origins:
            parsed = urlsplit(origin)
            if (
                origin == "*"
                or parsed.scheme not in {"https", "http"}
                or not parsed.netloc
                or not parsed.hostname
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
                or (self.env == "prod" and parsed.scheme != "https")
            ):
                raise ValueError(
                    "MEMGUARD_CORS_ALLOWED_ORIGINS must contain explicit browser origins, "
                    "for example https://dashboard.example.com; wildcards are not allowed, "
                    "and production origins must use HTTPS."
                )

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
