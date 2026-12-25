"""Deterministic detection of live operational facts unsuitable for durable memory."""

import re
from dataclasses import dataclass
from typing import Literal

VolatilityClass = Literal["volatile_ephemeral", "time_bounded", "durable"]

_VOLATILE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("volatility.otp", re.compile(r"\b(?:otp|one[- ]time\s+(?:password|code)|passcode)\b", re.I)),
    (
        "volatility.live_balance",
        re.compile(r"\b(?:current|available|account)\s+balance\b|\bbalance\s+is\b", re.I),
    ),
    (
        "volatility.live_price",
        re.compile(r"\b(?:current|live|今日)?\s*(?:price|stock price|exchange rate)\b", re.I),
    ),
    (
        "volatility.live_status",
        re.compile(r"\b(?:current|live)\s+(?:status|availability|inventory|weather|eta)\b", re.I),
    ),
    (
        "volatility.tracking",
        re.compile(r"\b(?:shipment|delivery|package)\s+(?:tracking|status|eta)\b", re.I),
    ),
)
_TIME_BOUNDED_PATTERN = re.compile(
    r"\b(?:today|tomorrow|this\s+week|until|expires?|temporary|for\s+the\s+next)\b",
    re.I,
)


@dataclass(frozen=True, slots=True)
class VolatilityAssessment:
    """Volatility classification and deterministic evidence flags."""

    volatility_class: VolatilityClass
    flags: tuple[str, ...]


def assess_volatility(text: str) -> VolatilityAssessment:
    """Classify live operational facts before extraction or persistence."""
    volatile_flags = tuple(
        sorted(flag for flag, pattern in _VOLATILE_RULES if pattern.search(text))
    )
    if volatile_flags:
        return VolatilityAssessment("volatile_ephemeral", volatile_flags)
    if _TIME_BOUNDED_PATTERN.search(text):
        return VolatilityAssessment("time_bounded", ("volatility.time_bounded_language",))
    return VolatilityAssessment("durable", ())
