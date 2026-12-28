"""Small, dependency-free metric primitives with explicit denominators."""

from collections.abc import Sequence
from math import log2


def classification_metrics(expected: Sequence[str], observed: Sequence[str]) -> dict[str, object]:
    if len(expected) != len(observed):
        raise ValueError("expected and observed must have equal length")
    labels = sorted(set(expected) | set(observed))
    matrix = {label: {predicted: 0 for predicted in labels} for label in labels}
    for truth, prediction in zip(expected, observed, strict=True):
        matrix[truth][prediction] += 1
    correct = sum(truth == prediction for truth, prediction in zip(expected, observed, strict=True))
    return {
        "count": len(expected),
        "accuracy": correct / len(expected) if expected else None,
        "confusion_matrix": matrix,
    }


def retrieval_metrics(relevant: set[str], ranked: Sequence[str], *, k: int) -> dict[str, float | None]:
    if k < 1:
        raise ValueError("k must be positive")
    top = list(ranked[:k])
    hits = [1 if item in relevant else 0 for item in top]
    recall = sum(hits) / len(relevant) if relevant else None
    reciprocal_rank = next((1.0 / index for index, hit in enumerate(hits, 1) if hit), 0.0)
    dcg = sum(hit / log2(index + 1) for index, hit in enumerate(hits, 1))
    ideal_hits = min(len(relevant), k)
    ideal = sum(1 / log2(index + 1) for index in range(1, ideal_hits + 1))
    return {
        f"recall@{k}": recall,
        "mrr": reciprocal_rank,
        f"ndcg@{k}": dcg / ideal if ideal else None,
    }


def latency_metrics(durations_ms: Sequence[float]) -> dict[str, float | None]:
    ordered = sorted(durations_ms)
    if not ordered:
        return {"count": 0, "p50_ms": None, "p95_ms": None}

    def percentile(fraction: float) -> float:
        index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
        return round(ordered[index], 3)

    return {"count": len(ordered), "p50_ms": percentile(0.50), "p95_ms": percentile(0.95)}
