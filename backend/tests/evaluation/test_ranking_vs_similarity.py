"""Evaluation contract comparing similarity-only and governed ranking."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from memguard.memory.ranking import rank_memories
from memguard.memory.retrieval import RetrievedMemory
from memguard.storage.models import Memory


def _candidate(*, age_days: int, confidence: float, trust: float, provenance: float) -> Memory:
    created_at = datetime.now(UTC) - timedelta(days=age_days)
    return Memory(
        id=uuid4(),
        tenant_id=uuid4(),
        owner_id=uuid4(),
        scope="user_private",
        memory_type="semantic",
        volatility_class="durable",
        content="evaluation fixture",
        content_hash=uuid4().hex + uuid4().hex,
        confidence=confidence,
        trust_level=trust,
        created_at=created_at,
        updated_at=created_at,
        valid_from=created_at,
        extra_metadata={"provenance_score": provenance},
    )


def test_governed_ranking_beats_similarity_only_on_freshness_fixture() -> None:
    stale = _candidate(age_days=365, confidence=0.3, trust=0.3, provenance=0.2)
    fresh = _candidate(age_days=0, confidence=0.95, trust=0.95, provenance=1.0)
    raw = [
        RetrievedMemory(stale, 0.95, 0.95, 0.0, 1, None),
        RetrievedMemory(fresh, 0.70, 0.70, 0.0, 2, None),
    ]
    similarity_only_top = max(raw, key=lambda item: item.score).memory.id
    governed_top = rank_memories(raw)[0].result.memory.id

    assert similarity_only_top == stale.id
    assert governed_top == fresh.id
