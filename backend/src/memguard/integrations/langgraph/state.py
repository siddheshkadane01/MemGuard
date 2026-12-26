"""Checkpoint-safe execution state for a LangGraph memory turn."""

from typing import TypedDict


class ToolCallState(TypedDict):
    name: str
    arguments: dict[str, object]


class ToolResultState(TypedDict):
    name: str
    output: str


class MemGuardState(TypedDict, total=False):
    """Only thread execution data belongs in checkpoints.

    Tenant, user, and agent identity are deliberately absent. They are supplied
    by ``TrustedRuntimeContext`` for each invocation.
    """

    thread_id: str
    user_text: str
    framed_memories: list[str]
    recalled_memory_ids: list[str]
    tool_calls: list[ToolCallState]
    tool_results: list[ToolResultState]
    assistant_text: str
    writeback_status: str
