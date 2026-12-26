"""Governed memory CRUD, search, provenance, confirmation, and flag routes."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.api.schemas.memories import (
    HistoryResponse,
    MemoryFlag,
    MemoryPatch,
    MemoryResponse,
    SearchRequest,
    SearchResult,
)
from memguard.core.config import Settings
from memguard.core.exceptions import NotFoundError, ValidationError
from memguard.memory.extraction import content_hash
from memguard.memory.ranking import rank_memories
from memguard.memory.retrieval import search_memories
from memguard.memory.types import ActorRole, TransitionActor
from memguard.providers.factory import create_provider_pair
from memguard.storage.models import AuditEvent, MemorySource
from memguard.storage.repositories.memories import MemoryRepository

router = APIRouter(prefix="/memories", tags=["memories"])


@router.get("", response_model=list[MemoryResponse])
async def list_memories(
    session: DbSession,
    context: CurrentAuth,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[MemoryResponse]:
    memories = await MemoryRepository(session).list_memories(
        context=context,
        limit=limit,
        offset=offset,
    )
    return [MemoryResponse.model_validate(memory) for memory in memories]


@router.post("/search", response_model=list[SearchResult])
async def search_memory_route(
    payload: SearchRequest,
    session: DbSession,
    context: CurrentAuth,
) -> list[SearchResult]:
    if payload.query_vector is None and not (payload.query_text and payload.query_text.strip()):
        raise ValidationError("query_text or query_vector is required.")
    settings_value = session.info.get("settings")
    settings = settings_value if isinstance(settings_value, Settings) else None
    if payload.query_vector is None:
        if settings is None:
            raise ValidationError("A query_vector is required for this deployment.")
        provider_pair = create_provider_pair(settings)
        embedding_result = await provider_pair.embeddings.embed_query(payload.query_text or "")
        query_vector = embedding_result.vectors[0]
        model_key = embedding_result.spec.model_key
    else:
        query_vector = payload.query_vector
        model_key = (
            settings.embedding_model_key
            if settings is not None
            else ("openai:text-embedding-3-small:v1")
        )
    results = await search_memories(
        session,
        query_vector,
        model_key=model_key,
        context=context,
        query_text=payload.query_text,
        top_k=payload.top_k,
    )
    ranked_results = rank_memories(results)
    return [
        SearchResult(
            memory=MemoryResponse.model_validate(ranked.result.memory),
            score=ranked.score,
            vector_score=ranked.result.vector_score,
            text_score=ranked.result.text_score,
            vector_rank=ranked.result.vector_rank,
            text_rank=ranked.result.text_rank,
            disposition=ranked.disposition,
            score_breakdown=(ranked.score_breakdown if payload.include_score_breakdown else None),
        )
        for ranked in ranked_results
    ]


@router.get("/{memory_id}/history", response_model=list[HistoryResponse])
async def get_memory_history(
    memory_id: UUID,
    session: DbSession,
    context: CurrentAuth,
) -> list[HistoryResponse]:
    repository = MemoryRepository(session)
    if await repository.get(memory_id, context=context) is None:
        raise NotFoundError()
    versions = await repository.list_versions(memory_id, context=context)
    return [HistoryResponse.model_validate(version) for version in versions]


@router.post("/{memory_id}/confirm", response_model=MemoryResponse)
async def confirm_memory(
    memory_id: UUID,
    session: DbSession,
    context: CurrentAuth,
) -> MemoryResponse:
    memory = await MemoryRepository(session).get(memory_id, context=context)
    if memory is None:
        raise NotFoundError()
    session.add(
        MemorySource(
            tenant_id=context.tenant_id,
            memory_id=memory.id,
            source_type="user_confirmation",
            source_ref=context.request_id or None,
            source_authority=1.0,
            content_hash=memory.content_hash,
            observed_at=datetime.now(UTC),
        )
    )
    session.add(
        AuditEvent(
            tenant_id=context.tenant_id,
            memory_id=memory.id,
            actor_id=context.user_id,
            event_type="memory.confirmed",
            event_data={"content_hash": memory.content_hash},
            request_id=context.request_id,
        )
    )
    await session.flush()
    return MemoryResponse.model_validate(memory)


@router.post("/{memory_id}/flag", response_model=MemoryResponse)
async def flag_memory(
    memory_id: UUID,
    payload: MemoryFlag,
    session: DbSession,
    context: CurrentAuth,
) -> MemoryResponse:
    memory = await MemoryRepository(session).update(
        memory_id,
        expected_version=payload.expected_version,
        changes={"status": "flagged"},
        change_reason=payload.reason,
        actor=TransitionActor(ActorRole.OWNER, context.user_id),
        context=context,
        request_id=context.request_id,
    )
    return MemoryResponse.model_validate(memory)


@router.get("/{memory_id}", response_model=MemoryResponse)
async def get_memory(
    memory_id: UUID,
    session: DbSession,
    context: CurrentAuth,
) -> MemoryResponse:
    memory = await MemoryRepository(session).get(memory_id, context=context)
    if memory is None:
        raise NotFoundError()
    return MemoryResponse.model_validate(memory)


@router.patch("/{memory_id}", response_model=MemoryResponse)
async def patch_memory(
    memory_id: UUID,
    payload: MemoryPatch,
    session: DbSession,
    context: CurrentAuth,
) -> MemoryResponse:
    changes = payload.model_dump(
        exclude={"expected_version", "change_reason"},
        exclude_none=True,
    )
    if "content" in changes:
        changes["content_hash"] = content_hash(str(changes["content"]))
    if not changes:
        raise ValidationError("At least one memory field must be updated.")
    memory = await MemoryRepository(session).update(
        memory_id,
        expected_version=payload.expected_version,
        changes=changes,
        change_reason=payload.change_reason,
        actor=TransitionActor(ActorRole.OWNER, context.user_id),
        context=context,
        request_id=context.request_id,
    )
    return MemoryResponse.model_validate(memory)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(
    memory_id: UUID,
    expected_version: Annotated[int, Query(ge=1)],
    session: DbSession,
    context: CurrentAuth,
) -> Response:
    await MemoryRepository(session).update(
        memory_id,
        expected_version=expected_version,
        changes={"status": "deleted"},
        change_reason="Owner deleted memory",
        actor=TransitionActor(ActorRole.OWNER, context.user_id),
        context=context,
        request_id=context.request_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
