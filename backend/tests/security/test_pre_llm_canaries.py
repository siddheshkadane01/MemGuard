"""Security tests proving blocked canaries never reach an LLM provider."""

from types import SimpleNamespace

import pytest

from memguard.guardrails.scanner import scan_text
from memguard.memory.extraction import GuardrailBlockedError, extract_candidate


class CountingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, messages: list[dict[str, str]], **_: object) -> object:
        self.calls += 1
        return SimpleNamespace(parsed=None)


@pytest.mark.asyncio
async def test_secret_canary_is_blocked_before_provider_call() -> None:
    provider = CountingProvider()

    with pytest.raises(GuardrailBlockedError):
        await extract_candidate(
            "Remember this API key: sk-test-1234567890123456",
            provider=provider,  # type: ignore[arg-type]
        )

    assert provider.calls == 0


@pytest.mark.asyncio
async def test_otp_and_volatile_fact_are_blocked_before_provider_call() -> None:
    provider = CountingProvider()

    with pytest.raises(GuardrailBlockedError):
        await extract_candidate(
            "The OTP is 123456.",
            provider=provider,  # type: ignore[arg-type]
        )
    with pytest.raises(GuardrailBlockedError):
        await extract_candidate(
            "My current account balance is $100.",
            provider=provider,  # type: ignore[arg-type]
        )

    assert provider.calls == 0


def test_secret_scan_output_does_not_preserve_canary() -> None:
    result = scan_text("Bearer super-secret-token-value-123456")

    assert result.blocked is True
    assert "super-secret-token-value-123456" not in result.text
