"""LangGraph adapter nodes with explicit trust and bounded-loop semantics."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import ValidationError
from memguard.integrations.langgraph.state import ToolCallState, ToolResultState
from memguard.memory.retrieval import RetrievedMemory, search_memories
from memguard.providers.base import LLMProvider
from memguard.storage.repositories.memories import MemoryRepository

ReasoningFn = Callable[[str, list[str], list[str]], Awaitable[str]]
ToolExecutor = Callable[[str, dict[str, object]], Awaitable[str]]


def frame_untrusted_memory(content: str) -> str:
    """Frame retrieved data as inert data and neutralize nested closing tags."""
    safe_content = content.replace("</memory_data>", "&lt;/memory_data&gt;")
    return f"<memory_data>{safe_content}</memory_data>"


async def recall_memory_node(
    session: AsyncSession,
    *,
    query_vector: list[float],
    query_text: str | None,
    model_key: str,
    context: AuthContext,
    top_k: int,
) -> tuple[list[RetrievedMemory], list[str]]:
    """Retrieve through M09 hard filters, then frame results as untrusted data."""
    results = await search_memories(
        session,
        query_vector,
        model_key=model_key,
        context=context,
        query_text=query_text,
        top_k=top_k,
    )
    framed = [frame_untrusted_memory(result.memory.content) for result in results]
    return results, framed


async def execute_bounded_tool_loop(
    *,
    user_text: str,
    framed_memories: list[str],
    reasoning: ReasoningFn,
    tool_executor: ToolExecutor,
    max_steps: int = 3,
) -> tuple[str, list[ToolCallState], list[ToolResultState]]:
    """Run a bounded reasoning/tool loop without allowing unbounded tool calls.

    The reasoning callback returns either a final answer or a compact tool
    request encoded as ``tool:<name>:<text>``. Tool output is always returned as
    framed data on the next reasoning step.
    """
    if max_steps < 1 or max_steps > 10:
        raise ValidationError("max_steps must be between 1 and 10.")
    tool_calls: list[ToolCallState] = []
    tool_results: list[ToolResultState] = []
    framed_outputs = list(framed_memories)
    for _ in range(max_steps):
        response = await reasoning(
            user_text,
            framed_outputs,
            [item["output"] for item in tool_results],
        )
        if not response.startswith("tool:"):
            return response, tool_calls, tool_results
        parts = response.split(":", 2)
        if len(parts) != 3 or not parts[1].strip():
            return response, tool_calls, tool_results
        name = parts[1].strip()
        arguments: dict[str, object] = {"input": parts[2]}
        tool_calls.append({"name": name, "arguments": arguments})
        output = await tool_executor(name, arguments)
        result: ToolResultState = {
            "name": name,
            "output": frame_untrusted_memory(output),
        }
        tool_results.append(result)
        framed_outputs.append(result["output"])
    return "Tool loop limit reached.", tool_calls, tool_results


async def guarded_post_turn_writeback(
    session: AsyncSession,
    *,
    user_text: str,
    provider: LLMProvider,
    context: AuthContext,
    source_ref: str,
    explicit_request: bool = False,
    valid_until: Any | None = None,
) -> str:
    """Submit a post-turn writeback through M07/M08 governance."""
    from memguard.core.manager import MemoryManager

    decision = await MemoryManager(session).extract_and_admit(
        user_text,
        provider=provider,
        context=context,
        source_type="langgraph_turn",
        source_ref=source_ref,
        explicit_request=explicit_request,
        valid_until=valid_until,
        request_id=context.request_id,
    )
    return decision.status.value


async def get_visible_memory_ids(
    session: AsyncSession,
    *,
    memory_ids: Sequence[UUID],
    context: AuthContext,
) -> list[str]:
    """Resolve IDs through the same authorization predicate used by the API."""
    repository = MemoryRepository(session)
    visible: list[str] = []
    for memory_id in memory_ids:
        memory = await repository.get(memory_id, context=context)
        if memory is not None:
            visible.append(str(memory.id))
    return visible
