"""OpenAI embedding adapter with strict dimension validation."""

import asyncio
import time
from typing import Any

from memguard.core.exceptions import ConfigurationError, ValidationError
from memguard.providers.base import EmbeddingModelSpec, EmbeddingResult


class OpenAIEmbeddingProvider:
    """Async OpenAI embedding adapter normalized to MemGuard contracts."""

    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None,
        spec: EmbeddingModelSpec,
        client: Any | None = None,
        max_retries: int = 2,
        retry_backoff_s: float = 0.25,
    ) -> None:
        if spec.provider != self.provider_name:
            raise ConfigurationError("OpenAI embedding specs must use provider='openai'.")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative.")
        if retry_backoff_s < 0:
            raise ValueError("retry_backoff_s must not be negative.")
        self._spec = spec
        self._max_retries = max_retries
        self._retry_backoff_s = retry_backoff_s
        self._client = client if client is not None else self._build_client(api_key)

    @staticmethod
    def _build_client(api_key: str | None) -> Any:
        if not api_key or not api_key.strip():
            raise ConfigurationError("OPENAI_API_KEY is required for the OpenAI provider.")
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise ConfigurationError(
                "The OpenAI provider requires the optional 'openai' dependency."
            ) from exc
        return AsyncOpenAI(api_key=api_key, max_retries=0)

    @property
    def spec(self) -> EmbeddingModelSpec:
        return self._spec

    async def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        if not texts or any(not text.strip() for text in texts):
            raise ValidationError("At least one non-empty document is required.")
        return await self._embed(texts)

    async def embed_query(self, text: str) -> EmbeddingResult:
        if not text.strip():
            raise ValidationError("Query text must not be empty.")
        result = await self._embed([text])
        return result

    async def _embed(self, inputs: list[str]) -> EmbeddingResult:
        started = time.perf_counter()
        response = await self._with_retries(
            lambda: self._client.embeddings.create(
                model=self.spec.model_name,
                input=inputs,
            ),
            timeout_s=30.0,
        )
        data = getattr(response, "data", None)
        if not isinstance(data, list) or len(data) != len(inputs):
            raise ValidationError("OpenAI returned an unexpected number of embeddings.")
        ordered = sorted(data, key=lambda item: getattr(item, "index", 0))
        vectors: list[list[float]] = []
        for item in ordered:
            vector = getattr(item, "embedding", None)
            if not isinstance(vector, list) or len(vector) != self.spec.dimension:
                raise ValidationError(
                    "Embedding dimension does not match the configured model specification."
                )
            if not all(isinstance(value, (int, float)) for value in vector):
                raise ValidationError("Embedding vector contains a non-numeric value.")
            vectors.append([float(value) for value in vector])

        usage = getattr(response, "usage", None)
        return EmbeddingResult(
            vectors=vectors,
            spec=self.spec,
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    async def _with_retries(self, operation: Any, *, timeout_s: float) -> Any:
        for attempt in range(self._max_retries + 1):
            try:
                return await asyncio.wait_for(operation(), timeout=timeout_s)
            except Exception as exc:
                if attempt >= self._max_retries or not self._is_transient(exc):
                    raise
                delay = self._retry_backoff_s * (2**attempt)
                if delay:
                    await asyncio.sleep(delay)
        raise RuntimeError("Provider retry loop did not return or raise.")

    @staticmethod
    def _is_transient(exc: Exception) -> bool:
        status_code = getattr(exc, "status_code", None)
        return (
            isinstance(exc, (TimeoutError, ConnectionError, asyncio.TimeoutError))
            or status_code in {408, 409, 429}
            or isinstance(status_code, int)
            and status_code >= 500
        )
