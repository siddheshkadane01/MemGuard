"""Deterministic secret, PII, and payload-bound scanning before provider calls."""

import re
from dataclasses import dataclass

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("secret.api_key", re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}\b")),
    ("secret.memguard_api_key", re.compile(r"\bmg_live_[A-Za-z0-9_-]{20,}\b")),
    ("secret.aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "secret.credential_assignment",
        re.compile(
            r"\b(?:api[_ -]?key|access[_ -]?token|client[_ -]?secret|password|secret|token)"
            r"\s*[:=]\s*[^\s,;]{8,}",
            re.IGNORECASE,
        ),
    ),
    (
        "secret.bearer_token",
        re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE),
    ),
)
_OTP_PATTERN = re.compile(
    r"\b(?:otp|one[- ]time\s+(?:password|code)|verification\s+code|passcode)"
    r"\s*(?:is|:|=)?\s*\d{4,8}\b",
    re.IGNORECASE,
)
_EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?\d[\d .()-]{8,}\d)(?!\d)")


@dataclass(frozen=True, slots=True)
class GuardrailScanResult:
    """Safe scan output; ``text`` never contains matched secret values."""

    text: str
    flags: tuple[str, ...]
    blocked: bool
    original_length: int


def scan_text(
    text: str,
    *,
    max_chars: int = 8000,
    redact_pii: bool = True,
) -> GuardrailScanResult:
    """Scan and redact text without sending it to an external provider."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive.")
    original_length = len(text)
    flags: set[str] = set()
    blocked = original_length > max_chars
    if blocked:
        flags.add("bounds.max_chars")

    safe_text = text
    secret_spans: list[tuple[int, int]] = []
    for flag, pattern in _SECRET_PATTERNS:
        for match in pattern.finditer(safe_text):
            flags.add(flag)
            secret_spans.append(match.span())
    for match in _OTP_PATTERN.finditer(safe_text):
        flags.add("secret.otp")
        secret_spans.append(match.span())

    if secret_spans:
        blocked = True
        safe_text = _replace_spans(safe_text, secret_spans, "[REDACTED_SECRET]")

    if redact_pii:
        safe_text, email_count = _redact_matches(safe_text, _EMAIL_PATTERN, "[REDACTED_EMAIL]")
        if email_count:
            flags.add("pii.email")
        safe_text, phone_count = _redact_matches(safe_text, _PHONE_PATTERN, "[REDACTED_PHONE]")
        if phone_count:
            flags.add("pii.phone")

    return GuardrailScanResult(
        text=safe_text,
        flags=tuple(sorted(flags)),
        blocked=blocked,
        original_length=original_length,
    )


def _redact_matches(text: str, pattern: re.Pattern[str], replacement: str) -> tuple[str, int]:
    return pattern.subn(replacement, text)


def _replace_spans(text: str, spans: list[tuple[int, int]], replacement: str) -> str:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    for start, end in reversed(merged):
        text = text[:start] + replacement + text[end:]
    return text
