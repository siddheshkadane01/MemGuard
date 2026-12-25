"""Provider-independent contracts for language models and embeddings."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
DistanceMetric = Literal["cosine", "l2", "inner_product"]


@dataclass(frozen=True, slots=True)
class EmbeddingModelSpec:
    """Immutable identity and shape contract for one embedding model."""

    model_key: str
    provider: str
    model_name: str
    dimension: int
    distance_metric: DistanceMetric = "cosine"

    def __post_init__(self) -> None:
        if not self.model_key.strip():
            raise ValueError("model_key must not be empty.")
        if not self.provider.strip():
            raise ValueError("provider must not be empty.")
        if not self.model_name.strip():
            raise ValueError("model_name must not be empty.")
        if self.dimension < 1:
            raise ValueError("dimension must be positive.")


@dataclass(frozen=True, slots=True)
class LLMResult:
    """Normalized language-model output with usage and latency metadata."""

    content: str | None
    parsed: BaseModel | None
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    """Normalized embedding output tied to its exact model specification."""

    vectors: list[list[float]]
    spec: EmbeddingModelSpec
    input_tokens: int = 0
    latency_ms: float = 0.0


class LLMProvider(Protocol):
    """Provider-independent interface for structured or plain generation."""

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        schema: type[T] | None = None,
        temperature: float = 0.0,
        timeout_s: float = 30.0,
    ) -> LLMResult: ...


class EmbeddingProvider(Protocol):
    """Provider-independent interface for document and query embeddings."""

    @property
    def spec(self) -> EmbeddingModelSpec: ...

    async def embed_documents(self, texts: list[str]) -> EmbeddingResult: ...

    async def embed_query(self, text: str) -> EmbeddingResult: ...
