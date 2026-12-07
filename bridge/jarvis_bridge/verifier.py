"""Zero-Trust envelope verification (Ed25519 sig, +-30s skew, nonce, args_hash, estop)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from jarvis_bridge.crypto import verify_canonical_frame
from jarvis_bridge.nonce_store import SqliteNonceStore
from jarvis_bridge.rfc8785 import compute_args_hash

ALLOWED_BRIDGE_TOOLS = frozenset({"app.list", "app.launch"})


@dataclass(frozen=True)
class EnvelopeVerificationError(Exception):
    code: str
    message: str


def _parse_iso(ts_raw: Any) -> datetime | None:
    if not isinstance(ts_raw, str) or not ts_raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts_raw.strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        return None


class BridgeEnvelopeVerifier:
    """Validates every inbound signed envelope before local tool execution."""

    def __init__(
        self,
        *,
        device_id: str,
        server_public_key_b64: str,
        nonce_store: SqliteNonceStore,
        clock_skew_seconds: int = 30,
    ) -> None:
        self.device_id = device_id
        self.server_public_key_b64 = server_public_key_b64
        self.nonce_store = nonce_store
        self.clock_skew = timedelta(seconds=clock_skew_seconds)
        self.emergency_stop_active = False

    def verify(self, envelope: dict[str, Any], *, now: datetime | None = None) -> None:
        if self.emergency_stop_active:
            raise EnvelopeVerificationError(
                "EMERGENCY_STOP_ACTIVE",
                "Bridge local emergency stop is active.",
            )

        if envelope.get("v") != 1 or envelope.get("type") != "tool.invoke":
            raise EnvelopeVerificationError("VALIDATION_ERROR", "Unsupported envelope frame.")

        if str(envelope.get("device_id") or "") != self.device_id:
            raise EnvelopeVerificationError(
                "PERMISSION_DENIED",
                "Envelope device_id does not match this bridge.",
            )

        tool = str(envelope.get("tool") or "")
        if tool not in ALLOWED_BRIDGE_TOOLS:
            raise EnvelopeVerificationError(
                "PERMISSION_DENIED",
                f"Tool '{tool}' is not permitted on this bridge.",
            )

        # Verify Ed25519 signature FIRST using pinned server public key
        if not verify_canonical_frame(envelope, self.server_public_key_b64):
            raise EnvelopeVerificationError(
                "AUTH_REQUIRED",
                "Invalid Ed25519 signature on tool envelope.",
            )

        # Verify issued_at and expires_at within +-30s clock skew
        current = now or datetime.now(UTC)
        issued_at = _parse_iso(envelope.get("issued_at"))
        expires_at = _parse_iso(envelope.get("expires_at"))
        if issued_at is None or expires_at is None:
            raise EnvelopeVerificationError("VALIDATION_ERROR", "Invalid envelope timestamps.")
        if issued_at > current + self.clock_skew:
            raise EnvelopeVerificationError("APPROVAL_EXPIRED", "Envelope issued_at is in future.")
        if expires_at + self.clock_skew < current:
            raise EnvelopeVerificationError("APPROVAL_EXPIRED", "Envelope has expired.")

        # Verify args_hash matches canonical JSON of args
        args = envelope.get("args")
        if not isinstance(args, dict):
            raise EnvelopeVerificationError(
                "INVALID_TOOL_INPUT", "Envelope args must be an object."
            )
        expected_hash = compute_args_hash(args)
        if str(envelope.get("args_hash") or "") != expected_hash:
            raise EnvelopeVerificationError(
                "APPROVAL_MISMATCH",
                "Envelope args_hash does not match canonical args.",
            )

        # Replay check using persisted SQLite nonce store
        nonce = str(envelope.get("nonce") or "")
        if not self.nonce_store.check_and_record(nonce):
            raise EnvelopeVerificationError(
                "REPLAY_DETECTED",
                "Envelope nonce was missing, malformed, or already consumed.",
            )
