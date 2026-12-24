"""Domain exception hierarchy mapped to uniform API error envelopes."""

from typing import Any


class MemGuardError(Exception):
    """Base error for all MemGuard domain exceptions."""

    default_code: str = "memguard_error"
    default_status_code: int = 500
    default_message: str = "An internal error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.code = code or self.default_code
        self.status_code = status_code or self.default_status_code
        self.details: dict[str, Any] = details if details is not None else {}
        super().__init__(self.message)


class ConfigurationError(MemGuardError):
    default_code = "configuration_error"
    default_status_code = 500
    default_message = "Service configuration error."


class ValidationError(MemGuardError):
    default_code = "validation_error"
    default_status_code = 422
    default_message = "Request validation failed."


class AuthenticationError(MemGuardError):
    default_code = "authentication_error"
    default_status_code = 401
    default_message = "Authentication required."


class AuthorizationError(MemGuardError):
    default_code = "authorization_error"
    default_status_code = 403
    default_message = "Access denied."


class NotFoundError(MemGuardError):
    """Uniform 404 error preventing cross-tenant resource-existence oracles."""

    default_code = "not_found"
    default_status_code = 404
    default_message = "Resource not found."


class ConflictError(MemGuardError):
    default_code = "conflict"
    default_status_code = 409
    default_message = "Resource conflict."


class VersionConflictError(ConflictError):
    """Raised when an optimistic update uses a stale version."""

    default_code = "version_conflict"
    default_message = "Resource version is out of date."

    def __init__(self, *, expected_version: int, actual_version: int) -> None:
        super().__init__(
            details={
                "expected_version": expected_version,
                "actual_version": actual_version,
            }
        )


class StateTransitionError(ValidationError):
    """Raised when a requested lifecycle transition is not permitted."""

    default_code = "invalid_state_transition"
    default_message = "The requested state transition is not permitted."


class RateLimitError(MemGuardError):
    default_code = "rate_limit_exceeded"
    default_status_code = 429
    default_message = "Rate limit exceeded."
