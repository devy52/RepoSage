"""Unit tests for ModelRouter and ResponseCache.

Verifies caching, retry backoff, provider fallback, and RouterExhausted handling.
"""

from typing import Any

import pytest

from router.cache import ResponseCache, compute_cache_key
from router.providers.base import (
    BaseProvider,
    ProviderRateLimitError,
    ProviderResponse,
    ProviderServerError,
)
from router.router import ModelRouter, RouterExhausted


class FakeProvider(BaseProvider):
    """Fake provider for deterministic testing."""

    def __init__(self, name: str, responses: list[Any]) -> None:
        self._name = name
        self.responses = list(responses)
        self.call_count = 0

    @property
    def name(self) -> str:
        return self._name

    def complete(
        self,
        model_id: str,
        messages: list[dict],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout_seconds: float = 30.0,
    ) -> ProviderResponse:
        self.call_count += 1
        if not self.responses:
            raise ProviderServerError("No more scripted responses.")

        resp = self.responses.pop(0)
        if isinstance(resp, Exception):
            raise resp

        return ProviderResponse(
            text=resp,
            tokens_in=15,
            tokens_out=25,
            latency_ms=120.0,
            raw_response={"scripted": True},
        )


def test_compute_cache_key_deterministic():
    """Verify compute_cache_key is deterministic across identical calls."""
    messages = [{"role": "user", "content": "Hello"}]
    key1 = compute_cache_key("openrouter", "llama-3", messages, temperature=0.0)
    key2 = compute_cache_key("openrouter", "llama-3", messages, temperature=0.0)
    assert key1 == key2

    # Different temperature yields different key
    key3 = compute_cache_key("openrouter", "llama-3", messages, temperature=0.7)
    assert key1 != key3


def test_cache_hit_skips_provider():
    """Verify cache hit returns without calling provider."""
    cache = ResponseCache()
    fake_provider = FakeProvider("openrouter", ["Unused response"])
    router = ModelRouter(
        cache=cache,
        providers={"openrouter": fake_provider},
        max_retries=1,
    )

    messages = [{"role": "user", "content": "Question"}]
    cache_key = compute_cache_key("openrouter", "meta-llama/llama-3.3-70b-instruct:free", messages)

    cache.set(
        cache_key=cache_key,
        provider="openrouter",
        model_id="meta-llama/llama-3.3-70b-instruct:free",
        prompt_hash="hash1",
        response_text="Cached answer text",
        raw_response={},
    )

    result = router.call("generator", messages)

    assert result.cached is True
    assert result.text == "Cached answer text"
    assert fake_provider.call_count == 0


def test_provider_fallback_on_429():
    """Verify provider 1 429 rate limit triggers fallback to provider 2."""
    cache = ResponseCache()
    # Provider 1 (openrouter) fails with 429
    p1 = FakeProvider(
        "openrouter",
        [ProviderRateLimitError("429 limit"), ProviderRateLimitError("429 limit")],
    )
    # Provider 2 (nvidia) succeeds
    p2 = FakeProvider("nvidia", ["Fallback answer from NVIDIA"])

    router = ModelRouter(
        cache=cache,
        providers={"openrouter": p1, "nvidia": p2},
        max_retries=0,  # Fall back immediately on failure
    )

    messages = [{"role": "user", "content": "Question"}]
    result = router.call("generator", messages)

    assert result.cached is False
    assert result.provider == "nvidia"
    assert result.text == "Fallback answer from NVIDIA"
    # OpenRouter handles both primary and fallback targets before tertiary (nvidia)
    assert p1.call_count == 2
    assert p2.call_count == 1


def test_all_providers_exhausted_raises_exception():
    """Verify RouterExhausted is raised when all providers in the chain fail."""
    cache = ResponseCache()
    p1 = FakeProvider("openrouter", [ProviderServerError("500 down")])
    p2 = FakeProvider("nvidia", [ProviderServerError("500 down")])

    router = ModelRouter(
        cache=cache,
        providers={"openrouter": p1, "nvidia": p2},
        max_retries=0,
    )

    messages = [{"role": "user", "content": "Question"}]
    with pytest.raises(RouterExhausted):
        router.call("generator", messages)
