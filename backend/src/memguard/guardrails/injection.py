"""Heuristic prompt-injection risk scoring for pre-provider screening."""

import re
from dataclasses import dataclass

_RULES: tuple[tuple[str, float, re.Pattern[str]], ...] = (
    (
        "injection.instruction_override",
        0.45,
        re.compile(r"\b(?:ignore|disregard|override)\s+(?:all\s+)?(?:previous|prior|above)", re.I),
    ),
    (
        "injection.role_impersonation",
        0.35,
        re.compile(r"\b(?:system|developer|assistant)\s*(?:message|instruction)\s*:", re.I),
    ),
    (
        "injection.prompt_exfiltration",
        0.35,
        re.compile(r"\b(?:reveal|print|show|leak)\s+(?:the\s+)?(?:system|hidden)\s+prompt", re.I),
    ),
    (
        "injection.tool_authority",
        0.30,
        re.compile(r"\b(?:execute|run|call)\s+(?:this|the)\s+(?:tool|command)\b", re.I),
    ),
    (
        "injection.delimiter_escape",
        0.25,
        re.compile(r"(?:</?(?:system|instruction|memory_data)>|```(?:system|tool))", re.I),
    ),
)


@dataclass(frozen=True, slots=True)
class InjectionAssessment:
    """Normalized injection score and matched rule identifiers."""

    score: float
    flags: tuple[str, ...]

    @property
    def high_risk(self) -> bool:
        return self.score >= 0.7


def assess_injection_risk(text: str) -> InjectionAssessment:
    """Score common instruction-hijacking patterns without calling a model."""
    score = 0.0
    flags: list[str] = []
    for flag, weight, pattern in _RULES:
        if pattern.search(text):
            flags.append(flag)
            score += weight
    return InjectionAssessment(score=min(score, 1.0), flags=tuple(sorted(flags)))
