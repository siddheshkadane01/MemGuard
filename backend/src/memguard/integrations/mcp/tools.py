"""Governed MCP tool implementations with untrusted-data framing."""

from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from memguard.api.schemas.memories import CandidateCreate
from memguard.core.context import AuthContext
from memguard.core.exceptions import AuthorizationError, NotFoundError, ValidationError
from memguard.governance.policies import effective_policies
from memguard.memory.admission import AdmissionEngine
from memguard.memory.extraction import content_hash
from memguard.memory.ranking import rank_memories
from memguard.memory.retrieval import search_memories
from memguard.memory.types import ActorRole, TransitionActor
from memguard.storage.models import Memory, MemoryCandidate
from memguard.storage.repositories.candidates import CandidateRepository
from memguard.storage.repositories.memories import MemoryRepository

SAFE_TOOL_NAMES = frozenset(
    {
        "search",
        "submit_candidate",
        "get_memory",
        "get_history",
        "flag_memory",
        "get_effective_policy",
    }
)
DESTRUCTIVE_TOOL_NAMES = frozenset({"update", "delete", "request_consolidation"})
DESTRUCTIVE_SCOPE = "memory:destructive"


def frame_untrusted_data(value: str) -> str:
    """Make memory text inert before it crosses an agent/tool boundary."""
    safe = value.replace("</memory_data>", "&lt;/memory_data&gt;")
    return f"<memory_data>{safe}</memory_data>"


def _frame_memory(memory: Memory) -> dict[str, Any]:
    payload = {
        "id": str(memory.id),
        "subject_key": memory.subject_key,
        "content": frame_untrusted_data(memory.content),
        "summary": frame_untrusted_data(memory.summary) if memory.summary else None,
        "status": memory.status,
        "version": memory.version,
        "confidence": float(memory.confidence),
        "trust_level": float(memory.trust_level),
    }
    return payload


async def search_tool(
    session: AsyncSession,
    *,
    context: AuthContext,
    query_vector: list[float],
    query_text: str | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    results = await search_memories(
        session,
        query_vector,
        model_key="openai:text-embedding-3-small:v1",
        context=context,
        query_text=query_text,
        top_k=top_k,
    )
    return [
        {
            "memory": _frame_memory(ranked.result.memory),
            "score": ranked.score,
            "disposition": ranked.disposition,
            "score_breakdown": ranked.score_breakdown,
        }
        for ranked in rank_memories(results)
    ]


async def submit_candidate_tool(
    session: AsyncSession,
    *,
    context: AuthContext,
    payload: CandidateCreate,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    repository = CandidateRepository(session)
    normalized_key = idempotency_key.strip() if idempotency_key else None
    if normalized_key:
        existing = await repository.get_by_idempotency_key(normalized_key, context=context)
        if existing is not None:
            if existing.content_hash != content_hash(payload.content):
                raise ValidationError("Idempotency-Key was already used for different content.")
            return {"candidate_id": str(existing.id), "status": existing.status, "replayed": True}
    candidate = MemoryCandidate(
        tenant_id=context.tenant_id,
        owner_id=context.user_id,
        agent_id=context.agent_id,
        scope="user_private",
        memory_type=payload.memory_type,
        volatility_class=payload.volatility_class,
        subject_key=payload.subject_key,
        content=payload.content,
        content_hash=content_hash(payload.content),
        source_type=payload.source_type,
        source_ref=payload.source_ref,
        evidence_excerpt=payload.evidence_excerpt,
        source_authority=payload.source_authority,
        admission_score=payload.confidence,
        idempotency_key=normalized_key,
    )
    await repository.add(candidate)
    decision = await AdmissionEngine(session).admit(
        candidate.id,
        context=context,
        explicit_request=payload.explicit_request,
        valid_until=payload.valid_until,
        request_id=context.request_id,
    )
    return {
        "candidate_id": str(candidate.id),
        "status": decision.status.value,
        "reason": decision.reason,
        "memory_id": str(decision.memory_id) if decision.memory_id else None,
        "content": frame_untrusted_data(payload.content),
    }


async def get_memory_tool(
    session: AsyncSession, *, context: AuthContext, memory_id: UUID
) -> dict[str, Any]:
    memory = await MemoryRepository(session).get(memory_id, context=context)
    if memory is None:
        raise NotFoundError()
    return _frame_memory(memory)


async def get_history_tool(
    session: AsyncSession, *, context: AuthContext, memory_id: UUID
) -> list[dict[str, Any]]:
    repository = MemoryRepository(session)
    if await repository.get(memory_id, context=context) is None:
        raise NotFoundError()
    versions = await repository.list_versions(memory_id, context=context)
    output: list[dict[str, Any]] = []
    for version in versions:
        snapshot = deepcopy(version.snapshot)
        if isinstance(snapshot.get("content"), str):
            snapshot["content"] = frame_untrusted_data(snapshot["content"])
        if isinstance(snapshot.get("summary"), str):
            snapshot["summary"] = frame_untrusted_data(snapshot["summary"])
        output.append(
            {
                "id": str(version.id),
                "version_number": version.version_number,
                "snapshot": snapshot,
                "change_reason": version.change_reason,
            }
        )
    return output


async def flag_memory_tool(
    session: AsyncSession,
    *,
    context: AuthContext,
    memory_id: UUID,
    expected_version: int,
    reason: str,
) -> dict[str, Any]:
    memory = await MemoryRepository(session).update(
        memory_id,
        expected_version=expected_version,
        changes={"status": "flagged"},
        change_reason=reason,
        actor=TransitionActor(ActorRole.OWNER, context.user_id),
        context=context,
        request_id=context.request_id,
    )
    return _frame_memory(memory)


async def get_effective_policy_tool(
    session: AsyncSession, *, context: AuthContext
) -> list[dict[str, Any]]:
    policies = await effective_policies(session, context=context)
    return [
        {
            "id": str(policy.id),
            "scope": policy.scope,
            "owner_id": str(policy.owner_id) if policy.owner_id else None,
            "agent_id": str(policy.agent_id) if policy.agent_id else None,
            "memory_type": policy.memory_type,
            "allow_read": policy.allow_read,
            "allow_write": policy.allow_write,
            "policy_version": policy.policy_version,
            "metadata": policy.policy_metadata,
        }
        for policy in policies
    ]


def require_destructive_scope(context: AuthContext, *, enabled: bool) -> None:
    if not enabled or DESTRUCTIVE_SCOPE not in context.scopes:
        raise AuthorizationError(
            "Destructive MCP tools require explicit enablement and memory:destructive scope."
        )
