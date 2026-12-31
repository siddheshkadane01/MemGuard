"""Adapt LongMemEval sessions to MemGuard's existing in-process ranking function."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from memguard.memory.ranking import RankingPolicy, rank_memories
from memguard.memory.retrieval import RetrievedMemory
from memguard.storage.models.memory import Memory

NEUTRAL_CONFIDENCE = 0.5
NEUTRAL_TRUST = 0.5
NEUTRAL_PROVENANCE = 0.5
CONFLICT_PENALTY = 0.0


def parse_date(value: str) -> datetime:
    """Treat the dataset's timezone-free timestamps as UTC for age differences."""
    without_weekday = re.sub(r"\s+\([A-Za-z]{3}\)", "", value)
    return datetime.strptime(without_weekday, "%Y/%m/%d %H:%M").replace(tzinfo=UTC)


def rerank_sessions(
    scored: Sequence[tuple[str, float]],
    dates: Mapping[str, str],
    question_date: str,
    *,
    policy: RankingPolicy | None = None,
) -> list[str]:
    """Apply the real policy to the same BM25 candidates, without a database."""
    # Ordered IDs make equal governed scores break ties like the BM25 baseline.
    ids = {session_id: UUID(int=index) for index, session_id in enumerate(sorted(dates), 1)}
    session_by_uuid = {value: key for key, value in ids.items()}
    candidates = []
    for rank, (session_id, score) in enumerate(scored, 1):
        memory = Memory(
            id=ids[session_id],
            created_at=parse_date(dates[session_id]),
            last_validated_at=None,
            confidence=NEUTRAL_CONFIDENCE,
            trust_level=NEUTRAL_TRUST,
            status="active",
            extra_metadata={
                "provenance_score": NEUTRAL_PROVENANCE,
                "conflict_penalty": CONFLICT_PENALTY,
            },
        )
        candidates.append(
            RetrievedMemory(
                memory=memory,
                score=score,
                vector_score=0.0,
                text_score=score,
                vector_rank=None,
                text_rank=rank,
            )
        )
    ranked = rank_memories(
        candidates, policy=policy or RankingPolicy(), now=parse_date(question_date)
    )
    return [session_by_uuid[item.result.memory.id] for item in ranked]


def ablation_policies(*, include_confidence: bool = False) -> dict[str, RankingPolicy]:
    """Remove one signal at a time and preserve the remaining weight ratios."""
    base = RankingPolicy()
    weights = (
        "relevance_weight",
        "freshness_weight",
        "confidence_weight",
        "trust_weight",
        "provenance_weight",
        "conflict_weight",
    )
    policies = {}
    signals = ["freshness", "trust", "provenance", "conflict"]
    if include_confidence:
        signals.append("confidence")
    for signal in signals:
        removed = f"{signal}_weight"
        remaining = 1 - getattr(base, removed)
        adjusted = {
            weight: 0.0 if weight == removed else getattr(base, weight) / remaining
            for weight in weights
        }
        policies[f"without_{signal}"] = replace(
            base, version=f"{base.version}-without-{signal}", **adjusted
        )
    return policies


def comparison_configuration() -> dict[str, Any]:
    return {
        "policy": asdict(RankingPolicy()),
        "candidate_pool": "all unique history sessions, scored with the same BM25 as the baseline",
        "relevance": "raw BM25 score, normalized by the MemGuard ranker",
        "freshness": "session date relative to question date, interpreted as UTC",
        "confidence": NEUTRAL_CONFIDENCE,
        "trust": NEUTRAL_TRUST,
        "provenance": NEUTRAL_PROVENANCE,
        "conflict_penalty": CONFLICT_PENALTY,
        "signal_limitations": (
            "Dataset has no MemGuard confidence, trust, provenance, or conflict labels. "
            "Constants are assumptions."
        ),
        "latency_scope": (
            "Reranking includes timestamp parsing and transient memory construction. "
            "It excludes BM25 and dataset parsing."
        ),
        "integration": "in-process rank_memories; no API, vector search, or provider calls",
    }
