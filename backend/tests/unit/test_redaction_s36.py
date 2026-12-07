"""Scenario S-36: Structured JSON log redaction and secret scrubbing."""

from __future__ import annotations

import json
import logging

from jarvis.monitoring.logging import JsonRedactingFormatter
from jarvis.security.redaction import redact_mapping, redact_text


def test_s36_redact_text_and_mapping() -> None:
    fake_jwt = "eyJhbGciOiJIUzI1NiJ9" + ".abcdef123456" + ".sig123"
    fake_key = "sk-" + "proj-" + ("c" * 20)
    raw = f"Authorization: Bearer {fake_jwt} {fake_key}"
    cleaned = redact_text(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "sk-proj-" not in cleaned
    assert "secret_ws_ticket_123" not in redact_text(
        "GET /ws/v1/session?ticket=secret_ws_ticket_123"
    )
    assert "my_jwt_val" not in redact_text(
        "GET /ws/v1/session?token=my_jwt_val&last_event_id=evt_1"
    )
    assert "secret_ws_ticket_123" not in redact_text("GET /ws/v1/session?ticket=secret_ws_ticket_123")
    assert "my_jwt_val" not in redact_text("GET /ws/v1/session?token=my_jwt_val&last_event_id=evt_1")

    nested = redact_mapping(
        {
            "refresh_token": "secret-refresh-value",
            "content": "Sensitive user prompt",
            "nested": {"api_key": "sk-" + ("d" * 24), "safe": "ok"},
        }
    )
    assert nested["refresh_token"] == "[REDACTED]"
    assert nested["content"] == "[REDACTED]"
    assert nested["nested"]["api_key"] == "[REDACTED]"
    assert nested["nested"]["safe"] == "ok"


def test_s36_json_formatter_scrubs_secrets() -> None:
    fmt = JsonRedactingFormatter()
    fake_live = "sk-" + "live-" + ("e" * 20)
    rec = logging.LogRecord(
        name="jarvis.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=f"Failed auth with Bearer mysecrettoken123 and {fake_live}",
        args=(),
        exc_info=None,
    )
    rec.extra_fields = {"authorization": "Bearer abcdef", "path": "/api/v1/me"}
    rendered = fmt.format(rec)
    parsed = json.loads(rendered)
    assert "mysecrettoken123" not in rendered
    assert "sk-live-" not in rendered
    assert parsed["fields"]["authorization"] == "[REDACTED]"
    assert parsed["fields"]["path"] == "/api/v1/me"
