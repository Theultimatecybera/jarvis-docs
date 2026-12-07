"""Structured JSON logging with correlation IDs and redaction (LLD section 13, NFR-004)."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from jarvis.security.redaction import redact_mapping, redact_text

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
device_id_var: ContextVar[str | None] = ContextVar("device_id", default=None)
task_id_var: ContextVar[str | None] = ContextVar("task_id", default=None)


class JsonRedactingFormatter(logging.Formatter):
    """Formats log records as single-line JSON with secret/content scrubbing."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "request_id": request_id_var.get(),
            "user_id": user_id_var.get(),
            "device_id": device_id_var.get(),
            "task_id": task_id_var.get(),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload["fields"] = redact_mapping(extra, redact_content=True)
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with JSON formatting and redaction."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler()
    handler.setFormatter(JsonRedactingFormatter())
    root.handlers = [handler]
    for uv_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(uv_name)
        uv_logger.handlers = [handler]
        uv_logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
