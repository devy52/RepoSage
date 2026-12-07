"""Base Model Provider Interface.

Purpose:
    Defines abstract interface and common error classes for LLM provider adapters.

Architecture Fit:
    Located in `router/providers/base.py`. Implemented by `openrouter.py`, `nvidia.py`,
    and fake test providers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class ProviderError(Exception):
    """Base exception for all model provider errors."""

    pass


class ProviderRateLimitError(ProviderError):
    """Raised when an HTTP 429 Too Many Requests response is received."""

    pass


class ProviderServerError(ProviderError):
    """Raised when an HTTP 5xx Server Error response is received."""

    pass


class ProviderAuthError(ProviderError):
    """Raised when an HTTP 401 or 403 Authentication Error response is received."""

    pass


@dataclass
class ProviderResponse:
    """Standardized response output from a provider completion call."""

    text: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    raw_response: dict[str, Any] = field(default_factory=dict)


class BaseProvider(ABC):
    """Abstract base class for all LLM providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Name identifier of the provider."""
        pass

    @abstractmethod
    def complete(
        self,
        model_id: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout_seconds: float = 30.0,
    ) -> ProviderResponse:
        """Execute chat completion request."""
        pass
