"""LLM Response Cache Module.

Purpose:
    Computes deterministic SHA-256 cache keys from provider, model, prompt messages,
    and parameters. Provides lookup and storage against PostgreSQL `llm_cache` table
    with an in-memory fallback for isolated testing and offline execution (ADR-006).

Architecture Fit:
    Located in `router/cache.py`. Intercepts calls within `router/router.py` before
    any external network request is made.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from db.models import LLMCache


@dataclass
class CachedResponse:
    """Represents a cached LLM completion."""

    text: str
    provider: str
    model_id: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    raw_response: dict[str, Any]


def compute_cache_key(
    provider: str,
    model_id: str,
    messages: list[dict[str, Any]],
    temperature: float = 0.0,
    max_tokens: int = 1024,
) -> str:
    """Generate a deterministic SHA-256 hash key for an LLM call."""
    canonical_payload = {
        "provider": provider.lower().strip(),
        "model_id": model_id.strip(),
        "messages": messages,
        "temperature": round(temperature, 4),
        "max_tokens": max_tokens,
    }
    serialized = json.dumps(canonical_payload, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class ResponseCache:
    """Persistent and memory-backed LLM response cache."""

    def __init__(self, db_session: Session | None = None) -> None:
        """Initialize the ResponseCache with optional SQLAlchemy session."""
        self.db = db_session
        self._memory_cache: dict[str, CachedResponse] = {}

    def get(self, cache_key: str) -> CachedResponse | None:
        """Look up response by cache key.

        Checks memory cache first, then PostgreSQL if session is provided.
        """
        # Memory lookup
        if cache_key in self._memory_cache:
            return self._memory_cache[cache_key]

        # Database lookup
        if self.db is not None:
            try:
                record = self.db.query(LLMCache).filter(LLMCache.cache_key == cache_key).first()
                if record:
                    cached = CachedResponse(
                        text=record.response.get("text", ""),
                        provider=record.provider,
                        model_id=record.model_id,
                        tokens_in=record.tokens_in,
                        tokens_out=record.tokens_out,
                        latency_ms=record.latency_ms,
                        raw_response=record.response,
                    )
                    self._memory_cache[cache_key] = cached
                    return cached
            except Exception:
                # Fail gracefully to un-cached if DB query fails
                pass

        return None

    def set(
        self,
        cache_key: str,
        provider: str,
        model_id: str,
        prompt_hash: str,
        response_text: str,
        raw_response: dict[str, Any],
        tokens_in: int = 0,
        tokens_out: int = 0,
        latency_ms: float = 0.0,
    ) -> None:
        """Store completion in cache."""
        cached = CachedResponse(
            text=response_text,
            provider=provider,
            model_id=model_id,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            raw_response=raw_response,
        )
        self._memory_cache[cache_key] = cached

        if self.db is not None:
            try:
                record = LLMCache(
                    cache_key=cache_key,
                    provider=provider,
                    model_id=model_id,
                    prompt_hash=prompt_hash,
                    response={"text": response_text, **raw_response},
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    latency_ms=latency_ms,
                )
                self.db.add(record)
                self.db.commit()
            except Exception:
                self.db.rollback()
