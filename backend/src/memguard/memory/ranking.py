"""Explainable governed ranking and use dispositions for retrieved memories."""

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from memguard.memory.retrieval import RetrievedMemory

Disposition = Literal["apply", "confirm", "ignore", "escalate"]


@dataclass(frozen=True, slots=True)
class RankingPolicy:
    """Versioned weights for the M12 normalized ranking hypothesis."""

    version: str = "ranking-v1"
    relevance_weight: float = 0.35
    freshness_weight: float = 0.15
    confidence_weight: float = 0.20
    trust_weight: float = 0.15
    provenance_weight: float = 0.10
    conflict_weight: float = 0.05
    freshness_half_life_days: float = 30.0
    apply_threshold: float = 0.72
    confirm_threshold: float = 0.52
    escalate_threshold: float = 0.35

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("Ranking policy version must not be empty.")
        weights = (
            self.relevance_weight,
            self.freshness_weight,
            self.confidence_weight,
            self.trust_weight,
            self.provenance_weight,
            self.conflict_weight,
        )
        if any(weight < 0 or weight > 1 for weight in weights):
            raise ValueError("Ranking weights must be within [0, 1].")
        if not math.isclose(sum(weights), 1.0, abs_tol=1e-6):
            raise ValueError("Ranking weights must sum to 1.")
        if self.freshness_half_life_days <= 0:
            raise ValueError("Freshness half-life must be positive.")
        if not 0 <= self.escalate_threshold <= self.confirm_threshold <= self.apply_threshold <= 1:
            raise ValueError("Disposition thresholds must be ordered within [0, 1].")


@dataclass(frozen=True, slots=True)
class RankedMemory:
    """A retrieved memory with normalized signals and a safe disposition."""

    result: RetrievedMemory
    score: float
    disposition: Disposition
    score_breakdown: dict[str, float] = field(default_factory=dict)


def rank_memories(
    results: list[RetrievedMemory],
    *,
    policy: RankingPolicy | None = None,
    now: datetime | None = None,
) -> list[RankedMemory]:
    """Apply the M12 formula and return explainably ordered memories."""
    resolved_policy = policy or RankingPolicy()
    reference_time = now or datetime.now(UTC)
    relevance_values = [result.score for result in results]
    ranked: list[RankedMemory] = []
    for result in results:
        memory = result.memory
        relevance = _min_max(result.score, relevance_values)
        freshness = freshness_decay(
            memory,
            now=reference_time,
            half_life_days=resolved_policy.freshness_half_life_days,
        )
        confidence = _bounded_float(memory.confidence)
        trust = _bounded_float(memory.trust_level)
        provenance = _provenance_score(memory)
        conflict = _conflict_penalty(memory)
        score = (
            resolved_policy.relevance_weight * relevance
            + resolved_policy.freshness_weight * freshness
            + resolved_policy.confidence_weight * confidence
            + resolved_policy.trust_weight * trust
            + resolved_policy.provenance_weight * provenance
            - resolved_policy.conflict_weight * conflict
        )
        score = round(max(0.0, min(1.0, score)), 6)
        ranked.append(
            RankedMemory(
                result=result,
                score=score,
                disposition=classify_disposition(
                    score,
                    conflict_penalty=conflict,
                    policy=resolved_policy,
                ),
                score_breakdown={
                    "relevance": round(relevance, 6),
                    "freshness": round(freshness, 6),
                    "confidence": round(confidence, 6),
                    "trust": round(trust, 6),
                    "provenance": round(provenance, 6),
                    "conflict_penalty": round(conflict, 6),
                    "score": score,
                },
            )
        )
    ranked.sort(key=lambda item: (-item.score, str(item.result.memory.id)))
    return ranked


def freshness_decay(
    memory: object,
    *,
    now: datetime,
    half_life_days: float,
) -> float:
    """Return an exponential freshness signal in normalized [0, 1]."""
    timestamp = getattr(memory, "last_validated_at", None) or getattr(memory, "created_at", None)
    if timestamp is None:
        return 0.5
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    age_days = max(0.0, (now - timestamp).total_seconds() / 86400)
    return max(0.0, min(1.0, math.exp(-math.log(2) * age_days / half_life_days)))


def classify_disposition(
    score: float,
    *,
    conflict_penalty: float = 0.0,
    policy: RankingPolicy | None = None,
) -> Disposition:
    """Map a governed score to a conservative action recommendation."""
    resolved_policy = policy or RankingPolicy()
    if conflict_penalty >= 0.5:
        return "escalate"
    if score >= resolved_policy.apply_threshold:
        return "apply"
    if score >= resolved_policy.confirm_threshold:
        return "confirm"
    if score >= resolved_policy.escalate_threshold:
        return "escalate"
    return "ignore"


def _min_max(value: float, values: list[float]) -> float:
    if not values:
        return 0.0
    low = min(values)
    high = max(values)
    if math.isclose(low, high):
        return 1.0
    return max(0.0, min(1.0, (value - low) / (high - low)))


def _bounded_float(value: object) -> float:
    try:
        numeric = float(str(value))
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, numeric))


def _provenance_score(memory: object) -> float:
    metadata = getattr(memory, "extra_metadata", {}) or {}
    if isinstance(metadata, dict) and "provenance_score" in metadata:
        return _bounded_float(metadata["provenance_score"])
    return 1.0


def _conflict_penalty(memory: object) -> float:
    metadata = getattr(memory, "extra_metadata", {}) or {}
    if isinstance(metadata, dict) and "conflict_penalty" in metadata:
        return _bounded_float(metadata["conflict_penalty"])
    return 1.0 if getattr(memory, "status", "") == "flagged" else 0.0
