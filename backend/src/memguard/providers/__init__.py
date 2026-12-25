"""Provider-independent model contracts and configured provider factories."""

from memguard.providers.base import (
    EmbeddingModelSpec,
    EmbeddingProvider,
    EmbeddingResult,
    LLMProvider,
    LLMResult,
)

__all__ = [
    "EmbeddingModelSpec",
    "EmbeddingProvider",
    "EmbeddingResult",
    "LLMProvider",
    "LLMResult",
]
