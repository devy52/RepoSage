"""NVIDIA Build Provider Adapter Module.

Purpose:
    Executes chat completions against NVIDIA Build API endpoints as a fallback provider.

Architecture Fit:
    Located in `router/providers/nvidia.py`. Registered with `router/router.py`.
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

NVIDIA_BUILD_API_URL: str = "https://integrate.api.nvidia.com/v1/chat/completions"


class NVIDIAProvider(BaseProvider):
    """Provider implementation for NVIDIA Build API."""

    def __init__(self, api_key: str | None = None) -> None:
        """Initialize NVIDIAProvider with optional API key."""
        self.api_key = api_key or os.getenv("NVIDIA_BUILD_API_KEY", "")

    @property
    def name(self) -> str:
        """Return provider identifier."""
        return "nvidia"

    def complete(
        self,
        model_id: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout_seconds: float = 30.0,
    ) -> ProviderResponse:
        """Send chat completion request to NVIDIA Build."""
        if not self.api_key:
            raise ProviderAuthError("NVIDIA_BUILD_API_KEY is not set.")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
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
                resp = client.post(NVIDIA_BUILD_API_URL, headers=headers, json=payload)
        except httpx.TimeoutException as e:
            raise ProviderServerError(
                f"NVIDIA request timed out after {timeout_seconds}s: {e}"
            ) from e
        except Exception as e:
            raise ProviderServerError(f"NVIDIA connection error: {e}") from e

        latency_ms = (time.perf_counter() - start_time) * 1000.0

        if resp.status_code == 429:
            raise ProviderRateLimitError(f"NVIDIA 429 rate limit reached: {resp.text}")
        elif resp.status_code in (401, 403):
            raise ProviderAuthError(
                f"NVIDIA authentication error ({resp.status_code}): {resp.text}"
            )
        elif resp.status_code >= 500:
            raise ProviderServerError(f"NVIDIA server error ({resp.status_code}): {resp.text}")
        elif resp.status_code != 200:
            raise ProviderServerError(f"NVIDIA unexpected status ({resp.status_code}): {resp.text}")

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
