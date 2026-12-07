"""Redacted local audit logger for desktop bridge actions (S-36)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.IGNORECASE)
_SECRET_RE = re.compile(r"(token|secret|password|private_key)=([^&\s]+)", re.IGNORECASE)


def redact_value(val: Any) -> Any:
    if isinstance(val, str):
        out = _BEARER_RE.sub(r"\1[REDACTED]", val)
        return _SECRET_RE.sub(r"\1=[REDACTED]", out)
    if isinstance(val, dict):
        return {
            k: "[REDACTED]"
            if str(k).lower() in {"token", "secret", "password", "seed", "private_key"}
            else redact_value(v)
            for k, v in val.items()
        }
    if isinstance(val, list):
        return [redact_value(v) for v in val]
    return val


class BridgeAuditLogger:
    """Append-only local JSONL audit trail with automatic secret redaction."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def write(
        self,
        *,
        action: str,
        outcome: str,
        task_id: str | None = None,
        step_id: str | None = None,
        tool_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "action": action,
            "outcome": outcome,
            "task_id": task_id,
            "step_id": step_id,
            "tool_id": tool_id,
            "detail": redact_value(detail or {}),
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, separators=(",", ":")) + "\n")
