"""Cross-thread governed-memory demo using the M11 adapter facade.

This demo uses deterministic vectors and reasoning so it runs without an
external model key. It still exercises PostgreSQL RLS, pgvector retrieval,
trusted runtime identity, and separate thread IDs.
"""

import asyncio
from uuid import UUID, uuid4

from pydantic import SecretStr

from memguard.core.config import Settings
from memguard.integrations.langgraph.context import TrustedRuntimeContext
from memguard.integrations.langgraph.workflow import LangGraphMemoryWorkflow
from memguard.providers.base import EmbeddingModelSpec, EmbeddingResult
from memguard.storage.database import rls_transaction
from memguard.storage.models import Memory
from memguard.storage.repositories.embeddings import EmbeddingRepository

TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
USER_ONE = UUID("00000000-0000-4000-8000-000000000011")
AGENT_ONE = UUID("00000000-0000-4000-8000-000000000021")


class DemoEmbeddingProvider:
    spec = EmbeddingModelSpec(
        model_key="openai:text-embedding-3-small:v1",
        provider="demo",
        model_name="deterministic-demo",
        dimension=1536,
    )

    async def embed_query(self, text: str) -> EmbeddingResult:
        vector = [1.0] + [0.0] * 1535
        return EmbeddingResult(vectors=[vector], spec=self.spec)

    async def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        return EmbeddingResult(
            vectors=[[1.0] + [0.0] * 1535 for _ in texts],
            spec=self.spec,
        )


async def main() -> None:
    settings = Settings(
        env="test",
        database_url=SecretStr(
            "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5433/memguard"
        ),
        migration_database_url=SecretStr(
            "postgresql+asyncpg://memguard_owner:change-me-owner@127.0.0.1:5433/memguard"
        ),
    )
    trusted = TrustedRuntimeContext(TENANT_ONE, USER_ONE, AGENT_ONE, request_id="demo")
    context = trusted.as_auth_context()
    async with rls_transaction(context, settings=settings) as session:
        memory = Memory(
            id=uuid4(),
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            content="The demo user prefers concise explanations.",
            content_hash=uuid4().hex + uuid4().hex,
            confidence=0.9,
            trust_level=0.9,
        )
        session.add(memory)
        await session.flush()
        await EmbeddingRepository(session).upsert(
            memory.id,
            [1.0] + [0.0] * 1535,
            spec=DemoEmbeddingProvider.spec,
            context=context,
        )
        workflow = LangGraphMemoryWorkflow(
            session,
            embedding_provider=DemoEmbeddingProvider(),
            reasoning=_reason,
        )
        first = await workflow.run_turn(
            thread_id="thread-a",
            user_text="How should you explain this?",
            context=context,
        )
        second = await workflow.run_turn(
            thread_id="thread-b",
            user_text="How should you explain this?",
            context=context,
        )
        print({"thread_a": first.recalled_memory_ids, "thread_b": second.recalled_memory_ids})


async def _reason(user_text: str, memories: list[str], tools: list[str]) -> str:
    return f"I used {len(memories)} untrusted memory item(s) to answer the turn."


if __name__ == "__main__":
    asyncio.run(main())
