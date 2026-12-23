"""High-entropy API-key generation and peppered digest helpers."""

import hashlib
import hmac
import secrets


def generate_api_key() -> str:
    """Generate a high-entropy API key; callers must display it only once."""
    return f"mg_live_{secrets.token_urlsafe(32)}"


def hash_api_key(api_key: str, pepper: str) -> str:
    """Return a deterministic keyed digest suitable for database lookup."""
    return hmac.new(
        pepper.encode("utf-8"),
        api_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
