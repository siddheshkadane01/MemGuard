"""Unit tests for provider contracts and the locked OpenAI provider pair."""

from types import SimpleNamespace

import pytest
from pydantic import BaseModel, SecretStr

from memguard.core.config import Settings
from memguard.core.exceptions import ConfigurationError, ValidationError
from memguard.providers.base import EmbeddingModelSpec
from memguard.providers.embeddings.openai import OpenAIEmbeddingProvider
from memguard.providers.factory import create_provider_pair, embedding_spec_from_settings
from memguard.providers.llm.openai import OpenAILLMProvider


class ExtractedMemory(BaseModel):
    subject_key: str
    content: str


class FakeChatCompletions:
    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return self.response


class FakeEmbeddings:
    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return self.response


def _settings() -> Settings:
    return Settings(
        env="test",
        openai_api_key=SecretStr("test-openai-key"),
    )


@pytest.mark.asyncio
async def test_openai_llm_parses_structured_pydantic_output_and_usage() -> None:
    chat = FakeChatCompletions(
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(
                        content='{"subject_key":"user.pref.editor","content":"vim"}'
                    ),
                )
            ],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=7),
        )
    )
    provider = OpenAILLMProvider(
        api_key="unused-with-injected-client",
        model="gpt-4o-mini",
        client=SimpleNamespace(chat=SimpleNamespace(completions=chat)),
    )

    result = await provider.generate(
        [{"role": "user", "content": "Extract this preference."}],
        schema=ExtractedMemory,
    )

    assert isinstance(result.parsed, ExtractedMemory)
    assert result.parsed.content == "vim"
    assert result.input_tokens == 12
    assert result.output_tokens == 7
    assert result.latency_ms >= 0
    assert chat.calls[0]["model"] == "gpt-4o-mini"
    assert chat.calls[0]["response_format"]["type"] == "json_schema"  # type: ignore[index]


@pytest.mark.asyncio
async def test_openai_embedding_enforces_exact_dimension_and_orders_results() -> None:
    spec = EmbeddingModelSpec(
        model_key="openai:test:v1",
        provider="openai",
        model_name="text-embedding-test",
        dimension=3,
    )
    embeddings = FakeEmbeddings(
        SimpleNamespace(
            data=[
                SimpleNamespace(index=1, embedding=[4, 5, 6]),
                SimpleNamespace(index=0, embedding=[1, 2, 3]),
            ],
            usage=SimpleNamespace(prompt_tokens=5),
        )
    )
    provider = OpenAIEmbeddingProvider(
        api_key="unused-with-injected-client",
        spec=spec,
        client=SimpleNamespace(embeddings=embeddings),
    )

    result = await provider.embed_documents(["first", "second"])

    assert result.vectors == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
    assert result.spec == spec
    assert result.input_tokens == 5


@pytest.mark.asyncio
async def test_openai_embedding_rejects_dimension_mismatch() -> None:
    spec = EmbeddingModelSpec(
        model_key="openai:test:v1",
        provider="openai",
        model_name="text-embedding-test",
        dimension=3,
    )
    provider = OpenAIEmbeddingProvider(
        api_key="unused-with-injected-client",
        spec=spec,
        client=SimpleNamespace(
            embeddings=FakeEmbeddings(
                SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1, 2])])
            )
        ),
    )

    with pytest.raises(ValidationError, match="dimension"):
        await provider.embed_query("query")


@pytest.mark.asyncio
async def test_transient_provider_error_retries_then_succeeds() -> None:
    class FlakyCompletions:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **_: object) -> object:
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("temporary timeout")
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                usage=None,
            )

    completions = FlakyCompletions()
    provider = OpenAILLMProvider(
        api_key="unused-with-injected-client",
        model="gpt-4o-mini",
        client=SimpleNamespace(chat=SimpleNamespace(completions=completions)),
        retry_backoff_s=0,
    )

    result = await provider.generate([{"role": "user", "content": "hello"}])

    assert result.content == "ok"
    assert completions.calls == 2


def test_factory_uses_locked_openai_pair_and_embedding_registry_spec() -> None:
    settings = _settings()
    spec = embedding_spec_from_settings(settings)
    pair = create_provider_pair(
        settings,
        llm_client=SimpleNamespace(),
        embedding_client=SimpleNamespace(),
    )

    assert spec.model_key == "openai:text-embedding-3-small:v1"
    assert spec.dimension == 1536
    assert pair.embeddings.spec == spec


def test_provider_factory_rejects_unconfigured_openai_key() -> None:
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        create_provider_pair(Settings(env="test"))
