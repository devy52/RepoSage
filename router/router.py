"""Model Router Module.

Purpose:
    Provides role-based model routing with hash-keyed caching, automatic retries,
    ordered provider fallbacks (e.g. OpenRouter -> NVIDIA Build), and detailed
    latency/token accounting (R12, ADR-006).

Architecture Fit:
    Located in `router/router.py`. Central dispatch for all LLM calls from `agent/planner.py`,
    `agent/responder.py`, `agent/sufficiency.py`, and `evals/judge/`.
"""

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from router.cache import ResponseCache, compute_cache_key
from router.providers.base import (
    BaseProvider,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponse,
    ProviderServerError,
)
from router.providers.nvidia import NVIDIAProvider
from router.providers.openrouter import OpenRouterProvider

logger = logging.getLogger("reposage-router")

DEFAULT_MAX_RETRIES: int = 2
DEFAULT_BACKOFF_FACTOR: float = 0.5


class RouterExhausted(Exception):  # noqa: N818
    """Raised when all configured providers for a role fail after retries."""

    pass


@dataclass
class RouterResult:
    """Standardized result returned to the caller by ModelRouter."""

    text: str
    provider: str
    model_id: str
    cached: bool
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0
    attempts: int = 1
    raw_response: dict[str, Any] = field(default_factory=dict)


class ModelRouter:
    """Dispatches model requests to configured roles with caching and fallbacks."""

    def __init__(
        self,
        config_path: Path | str | None = None,
        cache: ResponseCache | None = None,
        providers: dict[str, BaseProvider] | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        """Initialize ModelRouter with configurations, cache, and providers."""
        self.config = self._load_config(config_path)
        self.cache = cache or ResponseCache()
        self.max_retries = max_retries

        # Register providers
        if providers is not None:
            self.providers = providers
        else:
            self.providers = {
                "openrouter": OpenRouterProvider(),
                "nvidia": NVIDIAProvider(),
            }

    def _load_config(self, config_path: Path | str | None) -> dict[str, Any]:
        """Load role and model mappings from YAML."""
        if config_path:
            path = Path(config_path)
        else:
            path = Path(__file__).resolve().parent.parent / "configs" / "models.yaml"

        if path.exists():
            with open(path, encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def get_role_targets(self, role: str) -> list[dict[str, Any]]:
        """Retrieve the ordered list of provider targets for a given role."""
        roles_cfg = self.config.get("roles", {})
        if role not in roles_cfg:
            raise ValueError(f"Unknown role '{role}'. Configured roles: {list(roles_cfg.keys())}")

        role_info = roles_cfg[role]
        targets = []
        for tier in ("primary", "fallback", "tertiary"):
            if tier in role_info:
                targets.append(role_info[tier])
        return targets

    def call(
        self,
        role: str,
        messages: list[dict[str, Any]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> RouterResult:
        """Execute a role-based LLM completion call with cache and fallback.

        Args:
            role: The role name ('generator', 'judge', 'planner', 'sufficiency').
            messages: List of chat messages (role + content).
            temperature: Optional override for sampling temperature.
            max_tokens: Optional override for max generation tokens.

        Returns:
            RouterResult containing text, provider info, and latency/token stats.

        Raises:
            RouterExhausted: If all providers fail.
        """
        targets = self.get_role_targets(role)
        if not targets:
            raise RouterExhausted(f"No configured provider targets found for role '{role}'.")

        # Use primary target's defaults for caching if not overridden
        primary_target = targets[0]
        temp = temperature if temperature is not None else primary_target.get("temperature", 0.0)
        max_tok = max_tokens if max_tokens is not None else primary_target.get("max_tokens", 1024)

        # 1. Cache Check across primary target
        primary_provider = primary_target["provider"]
        primary_model = primary_target["model_id"]
        cache_key = compute_cache_key(primary_provider, primary_model, messages, temp, max_tok)

        if cached := self.cache.get(cache_key):
            logger.debug("Cache hit for role=%s key=%s", role, cache_key)
            return RouterResult(
                text=cached.text,
                provider=cached.provider,
                model_id=cached.model_id,
                cached=True,
                tokens_in=cached.tokens_in,
                tokens_out=cached.tokens_out,
                latency_ms=cached.latency_ms,
                raw_response=cached.raw_response,
            )

        # 2. Iterate through provider fallback targets
        prompt_hash = hashlib.sha256(json.dumps(messages).encode("utf-8")).hexdigest()
        attempts = 0
        last_error = None

        for target in targets:
            provider_name = target["provider"]
            model_id = target["model_id"]
            timeout = target.get("timeout_seconds", 30.0)
            target_temp = temperature if temperature is not None else target.get("temperature", 0.0)
            target_max_tok = (
                max_tokens if max_tokens is not None else target.get("max_tokens", 1024)
            )

            provider = self.providers.get(provider_name)
            if not provider:
                logger.warning("Provider '%s' not registered, skipping.", provider_name)
                continue

            # Retries with backoff on transient errors
            for attempt in range(1 + self.max_retries):
                attempts += 1
                try:
                    logger.debug(
                        "Calling role=%s provider=%s model=%s (attempt %d)",
                        role,
                        provider_name,
                        model_id,
                        attempt + 1,
                    )
                    resp: ProviderResponse = provider.complete(
                        model_id=model_id,
                        messages=messages,
                        temperature=target_temp,
                        max_tokens=target_max_tok,
                        timeout_seconds=timeout,
                    )

                    # Store in cache
                    self.cache.set(
                        cache_key=cache_key,
                        provider=provider_name,
                        model_id=model_id,
                        prompt_hash=prompt_hash,
                        response_text=resp.text,
                        raw_response=resp.raw_response,
                        tokens_in=resp.tokens_in,
                        tokens_out=resp.tokens_out,
                        latency_ms=resp.latency_ms,
                    )

                    return RouterResult(
                        text=resp.text,
                        provider=provider_name,
                        model_id=model_id,
                        cached=False,
                        tokens_in=resp.tokens_in,
                        tokens_out=resp.tokens_out,
                        latency_ms=resp.latency_ms,
                        attempts=attempts,
                        raw_response=resp.raw_response,
                    )

                except (ProviderRateLimitError, ProviderServerError) as err:
                    last_error = err
                    logger.warning(
                        "Provider %s failed with %s; retrying...", provider_name, type(err).__name__
                    )
                    time.sleep(DEFAULT_BACKOFF_FACTOR * (attempt + 1))
                except ProviderError as err:
                    # Non-retryable error (e.g. auth), fall through to next provider immediately
                    last_error = err
                    logger.warning("Provider %s non-retryable error: %s", provider_name, err)
                    break

        raise RouterExhausted(
            f"All providers exhausted for role '{role}' after {attempts} attempts. "
            f"Last error: {last_error}"
        ) from last_error
