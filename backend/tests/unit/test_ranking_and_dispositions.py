"""Unit tests for normalized M12 ranking and disposition classification."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from memguard.memory.ranking import (
    RankingPolicy,
    classify_disposition,
    freshness_decay,
    rank_memories,
)
from memguard.memory.retrieval import RetrievedMemory
from memguard.storage.models import Memory


def _memory(*, age_days: int, confidence: float, trust: float, provenance: float) -> Memory:
    created_at = datetime.now(UTC) - timedelta(days=age_days)
    return Memory(
        id=uuid4(),
        tenant_id=uuid4(),
        owner_id=uuid4(),
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        content="ranking fixture",
        content_hash="a" * 64,
        confidence=confidence,
        trust_level=trust,
        created_at=created_at,
        updated_at=created_at,
        valid_from=created_at,
        extra_metadata={"provenance_score": provenance},
    )


def _result(memory: Memory, score: float) -> RetrievedMemory:
    return RetrievedMemory(
        memory=memory,
        score=score,
        vector_score=score,
        text_score=score,
        vector_rank=1,
        text_rank=1,
    )


def test_ranking_normalizes_signals_and_demotes_stale_high_similarity() -> None:
    stale = _memory(age_days=365, confidence=0.3, trust=0.3, provenance=0.2)
    fresh = _memory(age_days=0, confidence=0.95, trust=0.95, provenance=1.0)
    ranked = rank_memories([_result(stale, 0.95), _result(fresh, 0.70)])

    assert ranked[0].result.memory.id == fresh.id
    assert 0 <= ranked[0].score <= 1
    assert set(ranked[0].score_breakdown) == {
        "relevance",
        "freshness",
        "confidence",
        "trust",
        "provenance",
        "conflict_penalty",
        "score",
    }


def test_freshness_decay_and_disposition_thresholds_are_deterministic() -> None:
    memory = _memory(age_days=30, confidence=0.8, trust=0.8, provenance=1.0)
    now = datetime.now(UTC)
    signal = freshness_decay(memory, now=now, half_life_days=30)
    assert 0.49 < signal < 0.51
    assert classify_disposition(0.9) == "apply"
    assert classify_disposition(0.6) == "confirm"
    assert classify_disposition(0.4) == "escalate"
    assert classify_disposition(0.2) == "ignore"
    assert classify_disposition(0.9, conflict_penalty=0.8) == "escalate"


def test_ranking_policy_requires_normalized_weights() -> None:
    with pytest.raises(ValueError, match="sum to 1"):
        RankingPolicy(relevance_weight=0.9)
