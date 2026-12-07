"""OpenRouter Provider Adapter Module.

Purpose:
    Executes chat completions against OpenRouter free-tier endpoints with standardized
    token logging, latency measurement, and error classification.

Architecture Fit:
    Located in `router/providers/openrouter.py`. Registered with `router/router.py`.
"""

import os
import time
from typing import Any

import httpx

from router.providers.base import (
    BaseProvider,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderResponse,
    ProviderServerError,
)

OPENROUTER_API_URL: str = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterProvider(BaseProvider):
    """Provider implementation for OpenRouter API."""

    def __init__(self, api_key: str | None = None) -> None:
        """Initialize OpenRouterProvider with optional API key."""
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY", "")

    @property
    def name(self) -> str:
        """Return provider identifier."""
        return "openrouter"

    def complete(
        self,
        model_id: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout_seconds: float = 30.0,
    ) -> ProviderResponse:
        """Send chat completion request to OpenRouter."""
        if not self.api_key:
            raise ProviderAuthError("OPENROUTER_API_KEY is not set.")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "HTTP-Referer": "https://github.com/fastapi/fastapi",
            "X-Title": "RepoSage Evaluation",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        start_time = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.post(OPENROUTER_API_URL, headers=headers, json=payload)
        except httpx.TimeoutException as e:
            raise ProviderServerError(
                f"OpenRouter request timed out after {timeout_seconds}s: {e}"
            ) from e
        except Exception as e:
            raise ProviderServerError(f"OpenRouter connection error: {e}") from e

        latency_ms = (time.perf_counter() - start_time) * 1000.0

        if resp.status_code == 429:
            raise ProviderRateLimitError(f"OpenRouter 429 rate limit reached: {resp.text}")
        elif resp.status_code in (401, 403):
            raise ProviderAuthError(
                f"OpenRouter authentication error ({resp.status_code}): {resp.text}"
            )
        elif resp.status_code >= 500:
            raise ProviderServerError(f"OpenRouter server error ({resp.status_code}): {resp.text}")
        elif resp.status_code != 200:
            raise ProviderServerError(
                f"OpenRouter unexpected status ({resp.status_code}): {resp.text}"
            )

        data = resp.json()
        choice = data["choices"][0]
        content = choice["message"]["content"]
        usage = data.get("usage", {})
        tokens_in = usage.get("prompt_tokens", 0)
        tokens_out = usage.get("completion_tokens", 0)

        return ProviderResponse(
            text=content,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            raw_response=data,
        )
