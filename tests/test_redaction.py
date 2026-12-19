"""PII redaction and structured log formatting."""

from __future__ import annotations

import json
import logging

from app.core.logging import JsonFormatter, set_trace_context
from app.guardrails.redaction import redact_mapping, redact_text


def test_redact_text_masks_pii_and_tokens() -> None:
    text = (
        "Contact camille.martin@example.test IBAN FR76 3000 6000 0112 3456 7890 189 "
        "carte 4111 1111 1111 1111 tel 06 12 34 56 78 "
        "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature"
    )
    redacted = redact_text(text)
    for raw in (
        "camille.martin@example.test",
        "FR76 3000 6000 0112 3456 7890 189",
        "4111 1111 1111 1111",
        "06 12 34 56 78",
        "eyJhbGciOiJIUzI1NiJ9",
    ):
        assert raw not in redacted
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_IBAN]" in redacted
    assert "[REDACTED_CARD]" in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "[REDACTED_TOKEN]" in redacted


def test_redact_mapping_hides_sensitive_keys_recursively() -> None:
    payload = {
        "password": "Demo-Agent-2026!",
        "nested": {"api_key": "secret", "email": "x@example.test", "safe": 3},
        "items": [{"iban": "FR7630006000011234567890189"}],
    }
    redacted = redact_mapping(payload)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert redacted["nested"]["email"] == "[REDACTED_EMAIL]"
    assert redacted["nested"]["safe"] == 3
    assert redacted["items"][0]["iban"] == "[REDACTED]"


def test_json_formatter_contains_trace_id_and_redacts_extras() -> None:
    formatter = JsonFormatter(service="guichet-ia", environment="test", version="0.2.0")
    record = logging.LogRecord(
        name="guichet.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="login for camille.martin@example.test",
        args=(),
        exc_info=None,
    )
    record.password = "should-not-leak"
    set_trace_context(trace_id="a" * 32, span_id="b" * 16, request_id="req-1")
    payload = json.loads(formatter.format(record))
    assert payload["trace_id"] == "a" * 32
    assert payload["request_id"] == "req-1"
    assert payload["service"] == "guichet-ia"
    assert payload["password"] == "[REDACTED]"
    assert "camille.martin@example.test" not in payload["message"]
    set_trace_context(trace_id=None, span_id=None, request_id=None)
