"""PII and Secret Redaction Module.

Purpose:
    Scrubs emails, API keys, OAuth/GitHub/provider tokens, authorization headers,
    PEM private keys, and high-entropy hex/base64 secrets from arbitrary text and
    nested JSON-serializable payloads before logging, auditing, or tracing (GUARDRAILS.md).

Inputs:
    Raw text strings or nested Python structures (`dict`, `list`, `tuple`, `set`).

Outputs:
    Redacted copies with sensitive material replaced by typed placeholders
    (`[REDACTED_EMAIL]`, `[REDACTED_SECRET]`, `[REDACTED_HEADER]`), while
    preserving non-secret documentation URLs and allowlisted hash fields.

Architecture Fit:
    Located in `security/redaction.py`. Leaf security module with zero internal
    dependencies beyond Python stdlib; consumed by `security/audit.py` and
    `agent/tracing.py`.
"""

import re
from collections.abc import Mapping
from typing import Any

REDACTED_EMAIL: str = "[REDACTED_EMAIL]"
REDACTED_SECRET: str = "[REDACTED_SECRET]"
REDACTED_HEADER: str = "[REDACTED_HEADER]"

SENSITIVE_HEADER_KEYS: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
    }
)

SENSITIVE_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "password",
        "passwd",
        "secret",
        "client_secret",
        "private_key",
        "openrouter_api_key",
        "nvidia_api_key",
        "github_token",
        "langfuse_secret_key",
    }
)

SAFE_HASH_KEYS: frozenset[str] = frozenset(
    {
        "payload_hash",
        "content_hash",
        "commit_sha",
        "trace_id",
        "span_id",
        "chunk_id",
        "document_id",
    }
)

_PEM_KEY_PATTERN = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)
_AUTH_SCHEME_PATTERN = re.compile(r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_PROVIDER_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"gh[pousr]_[A-Za-z0-9_]{12,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|sk-(?:or-v1-|ant-|proj-|lf-)?[A-Za-z0-9_-]{8,}"
    r"|pk-lf-[A-Za-z0-9_-]{8,}"
    r"|nvapi-[A-Za-z0-9_-]{12,}"
    r"|AKIA[0-9A-Z]{16}"
    r")(?![A-Za-z0-9_-])"
)
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_HEX_SECRET_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])[0-9a-fA-F]{40,}(?![A-Za-z0-9_-])")
_BASE64_CANDIDATE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/]{30,}[A-Za-z0-9+/=]{2,}(?![A-Za-z0-9+/=_-])"
)
_URL_PATTERN = re.compile(r"https?://\S+")
_HEX_CHARS: frozenset[str] = frozenset("0123456789abcdefABCDEF")


def _is_pure_hex(token: str) -> bool:
    """Return True if every character in `token` is a hexadecimal digit."""
    return bool(token) and all(char in _HEX_CHARS for char in token)


def _redact_base64_candidates(text: str, *, redact_generic_hex: bool) -> str:
    """Redact high-entropy base64-like tokens while sparing URLs and safe hashes."""
    url_spans = [(match.start(), match.end()) for match in _URL_PATTERN.finditer(text)]

    def _replace(match: re.Match[str]) -> str:
        start, end = match.span()
        token = match.group(0)
        if any(start < url_end and end > url_start for url_start, url_end in url_spans):
            return token
        if not redact_generic_hex and _is_pure_hex(token):
            return token
        has_alpha = any(char.isalpha() for char in token)
        has_entropy_marker = any(char.isdigit() or char in "+/=" for char in token)
        if has_alpha and has_entropy_marker:
            return REDACTED_SECRET
        return token

    return _BASE64_CANDIDATE_PATTERN.sub(_replace, text)


def redact_text(text: str, *, redact_generic_hex: bool = True) -> str:
    """Scrub secrets, auth headers, provider keys, emails, and entropy tokens from text."""
    if not text:
        return text

    scrubbed = _PEM_KEY_PATTERN.sub(REDACTED_SECRET, text)
    scrubbed = _AUTH_SCHEME_PATTERN.sub(REDACTED_HEADER, scrubbed)
    scrubbed = _PROVIDER_TOKEN_PATTERN.sub(REDACTED_SECRET, scrubbed)
    scrubbed = _EMAIL_PATTERN.sub(REDACTED_EMAIL, scrubbed)
    if redact_generic_hex:
        scrubbed = _HEX_SECRET_PATTERN.sub(REDACTED_SECRET, scrubbed)
    scrubbed = _redact_base64_candidates(scrubbed, redact_generic_hex=redact_generic_hex)
    return scrubbed


def redact_payload(payload: Any, *, _key: str | None = None) -> Any:
    """Recursively redact secrets and PII across nested strings, mappings, and sequences."""
    normalized_key = _key.strip().lower() if _key is not None else None

    if normalized_key in SENSITIVE_HEADER_KEYS:
        if payload is None or payload == "":
            return payload
        return REDACTED_HEADER

    if normalized_key in SENSITIVE_SECRET_KEYS:
        if payload is None or payload == "":
            return payload
        return REDACTED_SECRET

    if isinstance(payload, str):
        redact_hex = normalized_key not in SAFE_HASH_KEYS
        return redact_text(payload, redact_generic_hex=redact_hex)

    if isinstance(payload, Mapping):
        return {
            key: redact_payload(value, _key=key if isinstance(key, str) else None)
            for key, value in payload.items()
        }

    if isinstance(payload, list):
        return [redact_payload(item, _key=_key) for item in payload]

    if isinstance(payload, tuple):
        return tuple(redact_payload(item, _key=_key) for item in payload)

    if isinstance(payload, set):
        return {redact_payload(item, _key=_key) for item in payload}

    return payload


def contains_unredacted_secret(text: str) -> bool:
    """Return True if `redact_text` detects unredacted PII or secret patterns in `text`."""
    return redact_text(text) != text
