"""PII and secret redaction shared by logs, audit payloads and LLM prompts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+33|0)[1-9](?:[ .-]?\d{2}){4}(?!\d)")
TOKEN_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
ID_DOCUMENT_RE = re.compile(
    r"\b(?:num[eé]ro\s+de\s+)?"
    r"(?:pi[eè]ce\s+d(?:['\u2019])?identit[eé]|carte\s+d(?:['\u2019])?identit[eé]|cni|passeport|"
    r"titre\s+de\s+s[eé]jour|permis\s+de\s+conduire)"
    r"\s*(?:n\s*[°o]|num[eé]ro|no\.?)?\s*[:#-]?\s*"
    r"(?=[A-Z0-9-]*\d)(?:[A-Z]{0,4}\d[A-Z0-9-]{3,18}|[A-Z0-9][A-Z0-9-]{4,19})\b",
    re.IGNORECASE,
)
NATIONAL_ID_RE = re.compile(
    r"\b[12]\s?\d{2}\s?(?:0[1-9]|1[0-2])\s?(?:\d{2}|2[AB])\s?\d{3}\s?\d{3}\s?\d{2}\b"
)

SENSITIVE_KEY_PARTS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "iban",
    "card",
    "cvv",
    "piece_identite",
    "identity_number",
    "document_number",
)

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("token", TOKEN_RE),
    ("iban", IBAN_RE),
    ("identity_document", ID_DOCUMENT_RE),
    ("national_id", NATIONAL_ID_RE),
    ("card", CARD_RE),
    ("email", EMAIL_RE),
    ("phone", PHONE_RE),
)

_PLACEHOLDERS: dict[str, str] = {
    "token": "[REDACTED_TOKEN]",
    "iban": "[REDACTED_IBAN]",
    "identity_document": "[REDACTED_ID]",
    "national_id": "[REDACTED_ID]",
    "card": "[REDACTED_CARD]",
    "email": "[REDACTED_EMAIL]",
    "phone": "[REDACTED_PHONE]",
}


def find_pii_types(value: str) -> list[str]:
    """Return the ordered, de-duplicated PII types found in ``value``."""
    found: list[str] = []
    for name, pattern in _PII_PATTERNS:
        if pattern.search(value) and name not in found:
            found.append(name)
    return found


def redact_text(value: str) -> str:
    """Mask tokens and common PII while keeping text readable."""
    redacted = value
    for name, pattern in _PII_PATTERNS:
        redacted = pattern.sub(_PLACEHOLDERS[name], redacted)
    return redacted


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    if lowered.endswith("_last4"):
        return False
    if lowered in {
        "input_tokens",
        "output_tokens",
        "prompt_tokens",
        "completion_tokens",
    }:
        return False
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


def redact_mapping(value: Any) -> Any:
    """Recursively redact mappings and strings for structured payloads."""
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if _is_sensitive_key(key_str):
                result[key_str] = "[REDACTED]"
            else:
                result[key_str] = redact_mapping(item)
        return result
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    if isinstance(value, tuple):
        return [redact_mapping(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
