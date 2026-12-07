"""RFC 8785 JSON Canonicalization Scheme (JCS) and args_hash helpers (LLD section 8)."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def _canonical_number(value: int | float) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("RFC 8785 canonical JSON does not permit NaN or Infinity.")
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) < (1 << 53):
        return str(int(value))
    return json.dumps(value, allow_nan=False)


def canonicalize_json(value: Any) -> str:
    """Serialize a JSON-compatible value into deterministic RFC 8785 canonical JSON."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _canonical_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonicalize_json(item) for item in value) + "]"
    if isinstance(value, dict):
        items: list[tuple[str, Any]] = []
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError("RFC 8785 object keys must be strings.")
            items.append((k, v))
        items.sort(key=lambda pair: pair[0].encode("utf-16-be"))
        parts = [f"{canonicalize_json(k)}:{canonicalize_json(v)}" for k, v in items]
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"Unsupported type for RFC 8785 canonical JSON: {type(value).__name__}")


def compute_args_hash(args: dict[str, Any]) -> str:
    """Compute SHA-256 over RFC 8785 canonical JSON of normalized tool arguments."""
    canonical = canonicalize_json(args)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"
