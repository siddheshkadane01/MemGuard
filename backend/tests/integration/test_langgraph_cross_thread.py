"""M11 cross-thread recall, isolation, and guarded-writeback tests."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from memguard.core.config import Settings
from memguard.core.context import AuthContext
from memguard.integrations.langgraph.nodes import guarded_post_turn_writeback
from memguard.integrations.langgraph.workflow import LangGraphMemoryWorkflow
from memguard.memory.extraction import CandidateExtraction, GuardrailBlockedError
from memguard.providers.base import EmbeddingModelSpec, EmbeddingResult, LLMResult
from memguard.storage.database import rls_transaction
from memguard.storage.models import Memory
from memguard.storage.repositories.embeddings import EmbeddingRepository

DEFAULT_APP_DB_URL = "postgresql+asyncpg://memguard_app:change-me-app@127.0.0.1:5432/memguard"
DEFAULT_MIGRATION_DB_URL = (
    "postgresql+asyncpg://memguard_owner:change-me-owner@127.0.0.1:5432/memguard"
)
TENANT_ONE = UUID("00000000-0000-4000-8000-000000000001")
TENANT_TWO = UUID("00000000-0000-4000-8000-000000000002")
USER_ONE = UUID("00000000-0000-4000-8000-000000000011")
USER_TWO = UUID("00000000-0000-4000-8000-000000000012")
AGENT_ONE = UUID("00000000-0000-4000-8000-000000000021")
MODEL_KEY = "openai:text-embedding-3-small:v1"
SEED_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_data.py"


class FakeEmbeddingProvider:
    spec = EmbeddingModelSpec(
        model_key=MODEL_KEY,
        provider="test",
        model_name="deterministic-test",
        dimension=1536,
    )

    async def embed_query(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(vectors=[[1.0] + [0.0] * 1535], spec=self.spec)

    async def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        return EmbeddingResult(
            vectors=[[1.0] + [0.0] * 1535 for _ in texts],
            spec=self.spec,
        )


class FakeLLMProvider:
    async def generate(self, messages: list[dict[str, str]], **kwargs: object) -> LLMResult:
        return LLMResult(
            content=None,
            parsed=CandidateExtraction(
                memory_type="semantic",
                volatility_class="durable",
                content="The user prefers concise answers.",
                confidence=0.9,
            ),
            provider="test",
            model="deterministic-test",
        )


def _settings() -> Settings:
    return Settings(
        env="test",
        database_url=SecretStr(os.getenv("MEMGUARD_DATABASE_URL", DEFAULT_APP_DB_URL)),
        migration_database_url=SecretStr(
            os.getenv("MEMGUARD_MIGRATION_DATABASE_URL", DEFAULT_MIGRATION_DB_URL)
        ),
        api_key_pepper=SecretStr(
            os.getenv(
                "MEMGUARD_API_KEY_PEPPER",
                "integration-test-pepper-not-a-production-secret",
            )
        ),
    )


def _context(tenant_id: UUID, user_id: UUID, agent_id: UUID | None) -> AuthContext:
    return AuthContext(tenant_id=tenant_id, user_id=user_id, agent_id=agent_id)


async def _seed(settings: Settings) -> None:
    environment = os.environ.copy()
    environment.update(
        {
            "MEMGUARD_ENV": "test",
            "MEMGUARD_DATABASE_URL": settings.database_url.get_secret_value(),
            "MEMGUARD_MIGRATION_DATABASE_URL": settings.migration_database_url.get_secret_value(),
            "MEMGUARD_API_KEY_PEPPER": settings.api_key_pepper.get_secret_value(),
        }
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(SEED_SCRIPT),
        env=environment,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode("utf-8")


@pytest.mark.integration
async def test_cross_thread_recall_is_checkpoint_independent_and_tenant_isolated() -> None:
    settings = _settings()
    await _seed(settings)
    owner_context = _context(TENANT_ONE, USER_ONE, AGENT_ONE)
    memory_id = uuid4()
    search_token = uuid4().hex
    async with rls_transaction(owner_context, settings=settings) as session:
        memory = Memory(
            id=memory_id,
            tenant_id=TENANT_ONE,
            owner_id=USER_ONE,
            agent_id=AGENT_ONE,
            scope="user_private",
            memory_type="semantic",
            volatility_class="durable",
            content=f"Cross-thread preference {search_token}",
            content_hash=uuid4().hex + uuid4().hex,
            confidence=0.9,
            trust_level=0.9,
        )
        session.add(memory)
        await session.flush()
        await EmbeddingRepository(session).upsert(
            memory_id,
            [1.0] + [0.0] * 1535,
            spec=FakeEmbeddingProvider.spec,
            context=owner_context,
        )
        workflow = LangGraphMemoryWorkflow(
            session,
            embedding_provider=FakeEmbeddingProvider(),
            reasoning=_reasoning,
        )
        first = await workflow.run_turn(
            thread_id="thread-a",
            user_text=search_token,
            context=owner_context,
            top_k=1,
        )
        second = await workflow.run_turn(
            thread_id="thread-b",
            user_text=search_token,
            context=owner_context,
            top_k=1,
        )
        assert first.recalled_memory_ids == second.recalled_memory_ids == (str(memory_id),)
        assert {"tenant_id", "user_id", "agent_id"}.isdisjoint(first.state)
        assert all(item.startswith("<memory_data>") for item in first.state["framed_memories"])

    tenant_two_context = _context(TENANT_TWO, USER_TWO, None)
    async with rls_transaction(tenant_two_context, settings=settings) as session:
        workflow = LangGraphMemoryWorkflow(
            session,
            embedding_provider=FakeEmbeddingProvider(),
            reasoning=_reasoning,
        )
        denied = await workflow.run_turn(
            thread_id="tenant-b-thread",
            user_text=search_token,
            context=tenant_two_context,
        )
        assert str(memory_id) not in denied.recalled_memory_ids


@pytest.mark.integration
async def test_langgraph_writeback_rejects_secret_and_volatile_facts_before_provider() -> None:
    settings = _settings()
    await _seed(settings)
    context = _context(TENANT_ONE, USER_ONE, AGENT_ONE)
    async with rls_transaction(context, settings=settings) as session:
        for text in ("password=MEMGUARD_CANARY_001", "What is my current account balance?"):
            with pytest.raises(GuardrailBlockedError):
                await guarded_post_turn_writeback(
                    session,
                    user_text=text,
                    provider=FakeLLMProvider(),
                    context=context,
                    source_ref="m11-test",
                )


async def _reasoning(user_text: str, memories: list[str], tools: list[str]) -> str:
    return f"Answer based on {len(memories)} framed memories."
