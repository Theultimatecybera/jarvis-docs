"""Unit tests for the pure-Python JARVIS desktop bridge (S-15, S-26, S-36)."""

from __future__ import annotations

import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from jarvis_bridge.allowlist import AllowedApp, AppAllowlist
from jarvis_bridge.audit import BridgeAuditLogger
from jarvis_bridge.crypto import (
    ed25519_sign,
    ed25519_verify,
    generate_keypair,
    protect_secret_bytes,
    sign_canonical_frame,
    unprotect_secret_bytes,
    verify_canonical_frame,
)
from jarvis_bridge.executor import BridgeExecutor
from jarvis_bridge.nonce_store import SqliteNonceStore
from jarvis_bridge.rfc8785 import compute_args_hash
from jarvis_bridge.verifier import BridgeEnvelopeVerifier, EnvelopeVerificationError


def _make_server_signed_envelope(
    server_priv: Ed25519PrivateKey,
    *,
    device_id: str = "dev-1",
    tool: str = "app.launch",
    args: dict[str, Any] | None = None,
    nonce: str = "nonce-1234567890",
    issued_at: datetime | None = None,
    expires_at: datetime | None = None,
    args_hash_override: str | None = None,
) -> dict[str, Any]:
    from jarvis_bridge.rfc8785 import canonicalize_json

    now = datetime.now(UTC)
    resolved_args = {"app_id": "test_ok"} if args is None else args
    payload: dict[str, Any] = {
        "v": 1,
        "type": "tool.invoke",
        "task_id": "task-1",
        "step_id": "step-1",
        "approval_id": "app-1",
        "tool": tool,
        "tool_version": "1.0.0",
        "args": resolved_args,
        "args_hash": args_hash_override or compute_args_hash(resolved_args),
        "device_id": device_id,
        "nonce": nonce,
        "issued_at": (issued_at or now).isoformat(),
        "expires_at": (expires_at or (now + timedelta(seconds=120))).isoformat(),
        "server_key_id": "srv-1",
    }
    msg = canonicalize_json(payload).encode("utf-8")
    payload["sig"] = base64.b64encode(server_priv.sign(msg)).decode("ascii")
    return payload


def test_pure_python_ed25519_interop_and_dpapi_protection() -> None:
    seed, pub = generate_keypair()
    msg = b"bridge-interop-check"
    sig = ed25519_sign(seed, msg)

    # Pure-Python verifies self and cryptography verifies pure-Python
    assert ed25519_verify(pub, msg, sig) is True
    Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
    assert ed25519_verify(pub, b"tampered", sig) is False

    # Pure-Python verifies cryptography signature
    srv_priv = Ed25519PrivateKey.generate()
    srv_pub_raw = srv_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    frame = _make_server_signed_envelope(srv_priv)
    srv_pub_b64 = base64.b64encode(srv_pub_raw).decode("ascii")
    assert verify_canonical_frame(frame, srv_pub_b64) is True

    # Device canonical frame signing verified by cryptography
    signed_res = sign_canonical_frame({"v": 1, "type": "tool.result", "ok": True}, seed)
    assert verify_canonical_frame(signed_res, base64.b64encode(pub).decode("ascii")) is True

    # Secret protection roundtrip (uses CryptProtectData on Windows)
    scheme, blob = protect_secret_bytes(seed)
    assert unprotect_secret_bytes(scheme, blob) == seed


def test_s15_and_s26_bridge_verifier_blocks_tamper_expiry_replay_and_estop(
    tmp_path: Path,
) -> None:
    srv_priv = Ed25519PrivateKey.generate()
    srv_pub_b64 = base64.b64encode(
        srv_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    db_path = tmp_path / "nonces.db"

    store1 = SqliteNonceStore(db_path)
    verifier = BridgeEnvelopeVerifier(
        device_id="dev-1",
        server_public_key_b64=srv_pub_b64,
        nonce_store=store1,
        clock_skew_seconds=30,
    )

    valid_env = _make_server_signed_envelope(srv_priv, nonce="unique-nonce-001")
    verifier.verify(valid_env)

    # S-26 Replay across bridge restarts (new SqliteNonceStore instance reading same SQLite DB)
    store1.close()
    store2 = SqliteNonceStore(db_path)
    verifier2 = BridgeEnvelopeVerifier(
        device_id="dev-1",
        server_public_key_b64=srv_pub_b64,
        nonce_store=store2,
        clock_skew_seconds=30,
    )
    with pytest.raises(EnvelopeVerificationError) as replay_exc:
        verifier2.verify(valid_env)
    assert replay_exc.value.code == "REPLAY_DETECTED"

    # S-15 Invalid signature
    bad_sig = dict(valid_env)
    bad_sig["args"] = {"app_id": "calc"}
    with pytest.raises(EnvelopeVerificationError) as sig_exc:
        verifier2.verify(bad_sig)
    assert sig_exc.value.code == "AUTH_REQUIRED"

    # S-15 Expired outside +-30s clock skew
    expired_env = _make_server_signed_envelope(
        srv_priv,
        nonce="unique-nonce-002",
        expires_at=datetime.now(UTC) - timedelta(seconds=31),
    )
    with pytest.raises(EnvelopeVerificationError) as exp_exc:
        verifier2.verify(expired_env)
    assert exp_exc.value.code == "APPROVAL_EXPIRED"

    # Inside +10s of skew window passes
    skew_ok_env = _make_server_signed_envelope(
        srv_priv,
        nonce="unique-nonce-003",
        expires_at=datetime.now(UTC) - timedelta(seconds=10),
    )
    verifier2.verify(skew_ok_env)

    # Local args_hash mismatch
    mismatch_env = _make_server_signed_envelope(
        srv_priv,
        nonce="unique-nonce-004",
        args_hash_override="sha256:0000",
    )
    with pytest.raises(EnvelopeVerificationError) as mm_exc:
        verifier2.verify(mismatch_env)
    assert mm_exc.value.code == "APPROVAL_MISMATCH"

    # Local emergency stop blocks all envelopes immediately
    verifier2.emergency_stop_active = True
    estop_env = _make_server_signed_envelope(srv_priv, nonce="unique-nonce-005")
    with pytest.raises(EnvelopeVerificationError) as es_exc:
        verifier2.verify(estop_env)
    assert es_exc.value.code == "EMERGENCY_STOP_ACTIVE"
    store2.close()


def test_executor_allowlist_no_shell_and_redacted_audit(tmp_path: Path) -> None:
    allowlist = AppAllowlist(
        {
            "python_noop": AllowedApp(
                app_id="python_noop",
                display_name="Python Noop",
                executable=sys.executable,
                fixed_args=("-c", "print('ok')"),
                dry_run=False,
            )
        }
    )
    executor = BridgeExecutor(allowlist)

    listed = executor.execute(tool="app.list", args={})
    assert listed["apps"][0]["app_id"] == "python_noop"
    assert listed["apps"][0]["installed"] is True

    launched = executor.execute(tool="app.launch", args={"app_id": "python_noop"})
    assert launched["launched"] is True
    assert isinstance(launched["pid"], int)

    with pytest.raises(EnvelopeVerificationError) as denied:
        executor.execute(tool="app.launch", args={"app_id": "powershell.exe"})
    assert denied.value.code == "PERMISSION_DENIED"

    audit_path = tmp_path / "audit.jsonl"
    logger = BridgeAuditLogger(audit_path)
    logger.write(
        action="bridge.exec.app.launch",
        outcome="SUCCEEDED",
        task_id="t1",
        step_id="s1",
        tool_id="app.launch",
        detail={"authorization": "Bearer super-secret-jwt-value", "secret": "raw"},
    )
    line = json.loads(audit_path.read_text(encoding="utf-8").strip())
    assert "super-secret-jwt-value" not in json.dumps(line)
    assert line["detail"]["secret"] == "[REDACTED]"  # noqa: S105
