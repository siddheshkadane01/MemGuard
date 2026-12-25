"""Tenant-safe vector, full-text, and reciprocal-rank-fused memory retrieval."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from memguard.core.context import AuthContext
from memguard.core.exceptions import ValidationError
from memguard.storage.models import Memory, MemoryEmbedding1536
from memguard.storage.repositories.access import memory_access_filter

_RRF_K = 60


@dataclass(frozen=True, slots=True)
class RetrievedMemory:
    """A memory plus explainable retrieval components."""

    memory: Memory
    score: float
    vector_score: float
    text_score: float
    vector_rank: int | None
    text_rank: int | None


async def search_memories(
    session: AsyncSession,
    query_vector: list[float],
    *,
    model_key: str,
    context: AuthContext,
    query_text: str | None = None,
    top_k: int = 10,
) -> list[RetrievedMemory]:
    """Search only currently visible memories, then fuse vector and FTS ranks."""
    if len(query_vector) != 1536:
        raise ValidationError(
            "M09 query vectors must have exactly 1536 dimensions.",
            details={"expected": 1536, "actual": len(query_vector)},
        )
    if not query_vector or not all(isinstance(value, (int, float)) for value in query_vector):
        raise ValidationError("Query vector must contain numeric values.")
    if top_k < 1:
        raise ValidationError("top_k must be positive.")

    # pgvector 0.8+ supports iterative scans, which prevents filtered HNSW
    # searches from returning too few rows when the visible tenant is sparse.
    await session.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))
    now = datetime.now(UTC)
    fetch_k = max(top_k * 4, 20)
    vector_distance = MemoryEmbedding1536.embedding.cosine_distance(query_vector)
    vector_query = (
        select(
            Memory,
            (1 - vector_distance).label("vector_score"),
        )
        .select_from(MemoryEmbedding1536)
        .join(
            Memory,
            (Memory.tenant_id == MemoryEmbedding1536.tenant_id)
            & (Memory.id == MemoryEmbedding1536.memory_id),
        )
        .where(
            *_memory_filters(
                context=context,
                now=now,
                model_key=model_key,
            )
        )
        .order_by(vector_distance)
        .limit(fetch_k)
    )
    vector_rows = (await session.execute(vector_query)).all()
    vector_ranked: dict[UUID, tuple[Memory, float, int]] = {
        cast(Memory, memory).id: (
            cast(Memory, memory),
            float(cast(float | None, vector_score) or 0.0),
            rank,
        )
        for rank, (memory, vector_score) in enumerate(vector_rows, start=1)
    }

    text_ranked: dict[UUID, tuple[Memory, float, int]] = {}
    if query_text and query_text.strip():
        ts_query = func.plainto_tsquery("english", query_text)
        text_rank_expr = func.ts_rank_cd(Memory.search_tsv, ts_query)
        text_query = (
            select(Memory, text_rank_expr.label("text_score"))
            .select_from(MemoryEmbedding1536)
            .join(
                Memory,
                (Memory.tenant_id == MemoryEmbedding1536.tenant_id)
                & (Memory.id == MemoryEmbedding1536.memory_id),
            )
            .where(
                *_memory_filters(
                    context=context,
                    now=now,
                    model_key=model_key,
                ),
                Memory.search_tsv.op("@@")(ts_query),
            )
            .order_by(text_rank_expr.desc())
            .limit(fetch_k)
        )
        text_rows = (await session.execute(text_query)).all()
        text_ranked = {
            cast(Memory, memory).id: (
                cast(Memory, memory),
                float(cast(float | None, rank_score) or 0.0),
                rank,
            )
            for rank, (memory, rank_score) in enumerate(text_rows, start=1)
        }

    memory_ids = set(vector_ranked) | set(text_ranked)
    fused: list[RetrievedMemory] = []
    for memory_id in memory_ids:
        vector_entry = vector_ranked.get(memory_id)
        text_entry = text_ranked.get(memory_id)
        memory = vector_entry[0] if vector_entry else cast(tuple[Memory, float, int], text_entry)[0]
        vector_score = vector_entry[1] if vector_entry else 0.0
        text_score = text_entry[1] if text_entry else 0.0
        vector_rank = vector_entry[2] if vector_entry else None
        text_rank = text_entry[2] if text_entry else None
        fused.append(
            RetrievedMemory(
                memory=memory,
                score=_rrf_score(vector_rank, text_rank),
                vector_score=vector_score,
                text_score=text_score,
                vector_rank=vector_rank,
                text_rank=text_rank,
            )
        )
    fused.sort(key=lambda item: (-item.score, str(item.memory.id)))
    return fused[:top_k]


def _memory_filters(
    *,
    context: AuthContext,
    now: datetime,
    model_key: str,
) -> tuple[ColumnElement[bool], ...]:
    return (
        MemoryEmbedding1536.tenant_id == context.tenant_id,
        MemoryEmbedding1536.model_key == model_key,
        Memory.tenant_id == context.tenant_id,
        memory_access_filter(context),
        Memory.status == "active",
        Memory.valid_from <= now,
        (Memory.valid_until.is_(None) | (Memory.valid_until > now)),
        (Memory.expires_at.is_(None) | (Memory.expires_at > now)),
    )


def _rrf_score(vector_rank: int | None, text_rank: int | None) -> float:
    score = 0.0
    if vector_rank is not None:
        score += 1 / (_RRF_K + vector_rank)
    if text_rank is not None:
        score += 1 / (_RRF_K + text_rank)
    return score
