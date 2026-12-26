"""Cross-thread LangGraph workflow facade and optional graph compiler."""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.integrations.langgraph.nodes import (
    ReasoningFn,
    ToolExecutor,
    execute_bounded_tool_loop,
    recall_memory_node,
)
from memguard.integrations.langgraph.state import MemGuardState
from memguard.providers.base import EmbeddingProvider


@dataclass(frozen=True, slots=True)
class TurnResult:
    """Adapter result containing only execution output and governed recall."""

    state: MemGuardState
    recalled_memory_ids: tuple[str, ...]


class LangGraphMemoryWorkflow:
    """Run governed recall independently of checkpoint/thread identity."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        embedding_provider: EmbeddingProvider,
        reasoning: ReasoningFn,
        tool_executor: ToolExecutor | None = None,
        max_tool_steps: int = 3,
    ) -> None:
        self._session = session
        self._embedding_provider = embedding_provider
        self._reasoning = reasoning
        self._tool_executor = tool_executor or _no_tools
        self._max_tool_steps = max_tool_steps

    async def run_turn(
        self,
        *,
        thread_id: str,
        user_text: str,
        context: AuthContext,
        query_text: str | None = None,
        top_k: int = 5,
    ) -> TurnResult:
        """Recall canonical memories and reason in a checkpoint-safe state."""
        embedding = await self._embedding_provider.embed_query(query_text or user_text)
        results, framed = await recall_memory_node(
            self._session,
            query_vector=embedding.vectors[0],
            query_text=query_text or user_text,
            model_key=embedding.spec.model_key,
            context=context,
            top_k=top_k,
        )
        assistant_text, tool_calls, tool_results = await execute_bounded_tool_loop(
            user_text=user_text,
            framed_memories=framed,
            reasoning=self._reasoning,
            tool_executor=self._tool_executor,
            max_steps=self._max_tool_steps,
        )
        state: MemGuardState = {
            "thread_id": thread_id,
            "user_text": user_text,
            "framed_memories": framed,
            "recalled_memory_ids": [str(result.memory.id) for result in results],
            "tool_calls": tool_calls,
            "tool_results": tool_results,
            "assistant_text": assistant_text,
        }
        return TurnResult(
            state=state,
            recalled_memory_ids=tuple(state["recalled_memory_ids"]),
        )


async def _no_tools(name: str, arguments: dict[str, object]) -> str:
    return f"Tool '{name}' is not enabled."


def build_langgraph_workflow(*args: object, **kwargs: object) -> object:
    """Build an actual StateGraph when the optional LangGraph extra is installed."""
    try:
        from langgraph.graph import END, START, StateGraph  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "The optional 'langgraph' dependency is required to compile a StateGraph."
        ) from exc

    LangGraphMemoryWorkflow(*args, **kwargs)  # type: ignore[arg-type]
    graph = StateGraph(MemGuardState)

    async def turn_node(state: MemGuardState) -> MemGuardState:
        raise RuntimeError(
            "Compiled StateGraph invocation requires a TrustedRuntimeContext; "
            "use LangGraphMemoryWorkflow.run_turn with trusted context."
        )

    graph.add_node("governed_turn", turn_node)
    graph.add_edge(START, "governed_turn")
    graph.add_edge("governed_turn", END)
    return graph.compile()
