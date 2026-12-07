"""Per-user tamper-evident audit hash chain (DATABASE_DESIGN.md section 3, S-30)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

GENESIS_PREV_HASH: bytes = b"\x00" * 32


@dataclass(frozen=True)
class AuditChainEntry:
    id: UUID
    user_id: UUID
    seq: int
    task_id: UUID | None
    step_id: UUID | None
    device_id: UUID | None
    tool_id: str | None
    action: str
    outcome: str
    metadata_json: dict[str, Any]
    prev_hash: bytes
    hash: bytes
    created_at: datetime


def _normalize_dt(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_audit_json(
    *,
    entry_id: UUID,
    user_id: UUID,
    seq: int,
    task_id: UUID | None,
    step_id: UUID | None,
    device_id: UUID | None,
    tool_id: str | None,
    action: str,
    outcome: str,
    metadata: dict[str, Any],
    created_at: datetime,
) -> bytes:
    """Serialize audit row fields deterministically as UTF-8 canonical JSON."""
    payload = {
        "action": action,
        "created_at": _normalize_dt(created_at),
        "device_id": str(device_id) if device_id else None,
        "id": str(entry_id),
        "metadata": metadata,
        "outcome": outcome,
        "seq": seq,
        "step_id": str(step_id) if step_id else None,
        "task_id": str(task_id) if task_id else None,
        "tool_id": tool_id,
        "user_id": str(user_id),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def compute_audit_hash(
    prev_hash: bytes,
    *,
    entry_id: UUID,
    user_id: UUID,
    seq: int,
    task_id: UUID | None,
    step_id: UUID | None,
    device_id: UUID | None,
    tool_id: str | None,
    action: str,
    outcome: str,
    metadata: dict[str, Any],
    created_at: datetime,
) -> bytes:
    """Compute SHA-256(prev_hash || canonical JSON of the row)."""
    canonical = canonical_audit_json(
        entry_id=entry_id,
        user_id=user_id,
        seq=seq,
        task_id=task_id,
        step_id=step_id,
        device_id=device_id,
        tool_id=tool_id,
        action=action,
        outcome=outcome,
        metadata=metadata,
        created_at=created_at,
    )
    return hashlib.sha256(prev_hash + canonical).digest()


def verify_hash_chain(entries: Sequence[AuditChainEntry]) -> tuple[bool, int | None]:
    """Verify sequential integrity and hashes of a user's execution_logs ordered by seq ASC."""
    expected_prev = GENESIS_PREV_HASH
    expected_seq = 1

    for row in entries:
        if row.seq != expected_seq or row.prev_hash != expected_prev:
            return False, row.seq
        expected_hash = compute_audit_hash(
            row.prev_hash,
            entry_id=row.id,
            user_id=row.user_id,
            seq=row.seq,
            task_id=row.task_id,
            step_id=row.step_id,
            device_id=row.device_id,
            tool_id=row.tool_id,
            action=row.action,
            outcome=row.outcome,
            metadata=row.metadata_json,
            created_at=row.created_at,
        )
        if row.hash != expected_hash:
            return False, row.seq
        expected_prev = row.hash
        expected_seq += 1

    return True, None
