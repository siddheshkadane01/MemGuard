"""Configured provider construction for the locked first OpenAI pair."""

from dataclasses import dataclass
from typing import Any

from memguard.core.config import Settings
from memguard.core.exceptions import ConfigurationError
from memguard.providers.base import EmbeddingModelSpec, EmbeddingProvider, LLMProvider
from memguard.providers.embeddings.openai import OpenAIEmbeddingProvider
from memguard.providers.llm.openai import OpenAILLMProvider


@dataclass(frozen=True, slots=True)
class ProviderPair:
    """The active LLM and embedding providers used by the MVP."""

    llm: LLMProvider
    embeddings: EmbeddingProvider


def embedding_spec_from_settings(settings: Settings) -> EmbeddingModelSpec:
    """Build the registry-compatible embedding spec from trusted settings."""
    if settings.embedding_provider != "openai":
        raise ConfigurationError(f"Unsupported embedding provider: {settings.embedding_provider}.")
    return EmbeddingModelSpec(
        model_key=settings.embedding_model_key,
        provider=settings.embedding_provider,
        model_name=settings.embedding_model,
        dimension=settings.embedding_dimension,
        distance_metric="cosine",
    )


def create_provider_pair(
    settings: Settings,
    *,
    llm_client: Any | None = None,
    embedding_client: Any | None = None,
) -> ProviderPair:
    """Construct the configured provider pair without leaking SDK objects."""
    if settings.llm_provider != "openai":
        raise ConfigurationError(f"Unsupported LLM provider: {settings.llm_provider}.")
    api_key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
    return ProviderPair(
        llm=OpenAILLMProvider(
            api_key=api_key,
            model=settings.llm_model,
            client=llm_client,
        ),
        embeddings=OpenAIEmbeddingProvider(
            api_key=api_key,
            spec=embedding_spec_from_settings(settings),
            client=embedding_client,
        ),
    )
