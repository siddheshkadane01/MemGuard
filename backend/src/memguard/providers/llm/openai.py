"""OpenAI chat-completions adapter normalized to MemGuard contracts."""

import asyncio
import json
import time
from typing import Any

from pydantic import BaseModel

from memguard.core.exceptions import ConfigurationError, ValidationError
from memguard.providers.base import LLMResult, T


class OpenAILLMProvider:
    """Async OpenAI adapter with bounded retries and structured Pydantic parsing."""

    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str,
        client: Any | None = None,
        max_retries: int = 2,
        retry_backoff_s: float = 0.25,
    ) -> None:
        if not model.strip():
            raise ConfigurationError("An LLM model name is required.")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative.")
        if retry_backoff_s < 0:
            raise ValueError("retry_backoff_s must not be negative.")
        self.model = model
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

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        schema: type[T] | None = None,
        temperature: float = 0.0,
        timeout_s: float = 30.0,
    ) -> LLMResult:
        if not messages:
            raise ValidationError("At least one message is required.")
        if timeout_s <= 0:
            raise ValidationError("timeout_s must be positive.")
        if not 0 <= temperature <= 2:
            raise ValidationError("temperature must be between 0 and 2.")

        request: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__.lower(),
                    "strict": True,
                    "schema": schema.model_json_schema(),
                },
            }

        started = time.perf_counter()
        response = await self._with_retries(
            lambda: self._client.chat.completions.create(**request),
            timeout_s=timeout_s,
        )
        choice = self._first_choice(response)
        content = self._content(choice)
        parsed = self._parse_content(content, schema)
        usage = getattr(response, "usage", None)
        return LLMResult(
            content=content,
            parsed=parsed,
            provider=self.provider_name,
            model=self.model,
            input_tokens=self._usage_value(usage, "prompt_tokens"),
            output_tokens=self._usage_value(usage, "completion_tokens"),
            latency_ms=(time.perf_counter() - started) * 1000,
            metadata={"finish_reason": getattr(choice, "finish_reason", None)},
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

    @staticmethod
    def _first_choice(response: Any) -> Any:
        choices = getattr(response, "choices", None)
        if not choices:
            raise ValidationError("OpenAI returned no completion choices.")
        return choices[0]

    @staticmethod
    def _content(choice: Any) -> str | None:
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None)
        if content is not None and not isinstance(content, str):
            raise ValidationError("OpenAI returned an invalid completion content.")
        return content

    @staticmethod
    def _parse_content(content: str | None, schema: type[T] | None) -> BaseModel | None:
        if schema is None:
            return None
        if not content:
            raise ValidationError("OpenAI returned empty structured content.")
        try:
            return schema.model_validate_json(content)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValidationError("OpenAI returned content that failed schema validation.") from exc

    @staticmethod
    def _usage_value(usage: Any, name: str) -> int:
        value = getattr(usage, name, 0) if usage is not None else 0
        return int(value or 0)
