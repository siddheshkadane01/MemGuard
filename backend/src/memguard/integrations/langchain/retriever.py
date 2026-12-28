"""A context-bound retriever that delegates retrieval to MemGuard governance."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from memguard.core.context import AuthContext

SessionFactory = Callable[[AuthContext], Awaitable[Any]]
Embedder = Callable[[str], Awaitable[list[float]]]


@dataclass(frozen=True, slots=True)
class MemGuardDocument:
    page_content: str
    metadata: dict[str, Any]


class MemGuardRetriever:
    """Framework-light retriever; AuthContext is injected by the host, never user text."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        embedder: Embedder,
        context: AuthContext,
        top_k: int = 5,
    ) -> None:
        self._session_factory = session_factory
        self._embedder = embedder
        self._context = context
        self._top_k = top_k

    async def aget_relevant_documents(self, query: str) -> list[MemGuardDocument]:
        from memguard.integrations.mcp.tools import search_tool

        query_vector = await self._embedder(query)
        async with await self._session_factory(self._context) as session:
            rows = await search_tool(
                session,
                context=self._context,
                query_vector=query_vector,
                query_text=query,
                top_k=self._top_k,
            )
        return [
            MemGuardDocument(
                page_content=row["memory"]["content"],
                metadata={
                    "memory_id": row["memory"]["id"],
                    "score": row["score"],
                    "disposition": row["disposition"],
                },
            )
            for row in rows
        ]

    def as_langchain_retriever(self) -> Any:
        try:
            from langchain_core.retrievers import BaseRetriever  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Install the 'langchain' extra to build a LangChain retriever."
            ) from exc

        parent = self

        class Adapter(BaseRetriever):  # type: ignore[misc]
            async def _aget_relevant_documents(
                self, query: str, *, run_manager: Any = None
            ) -> list[Any]:
                return [
                    type(
                        "Document",
                        (),
                        {"page_content": item.page_content, "metadata": item.metadata},
                    )()
                    for item in await parent.aget_relevant_documents(query)
                ]

        return Adapter()
