"""Bridge tests: RFC 8032 vectors, cross-signing, failure audit logs, S-15, S-26, S-36."""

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
from jarvis_bridge.client import process_envelope_sync
from jarvis_bridge.crypto import (
    ed25519_public_from_seed,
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
from jarvis_bridge.rfc8785 import canonicalize_json, compute_args_hash
from jarvis_bridge.verifier import BridgeEnvelopeVerifier

# Official RFC 8032 section 7.1 Ed25519 test vectors (Tests 1, 2, 3)
RFC8032_VECTORS: tuple[tuple[str, str, str, str], ...] = (
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
    (
        "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
        "af82",
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
    ),
)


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
    now = datetime.now(UTC)
    resolved_args = {"app_id": "python_noop"} if args is None else args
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


def test_rfc8032_official_ed25519_vectors_sign_and_verify() -> None:
    for sk_hex, pk_hex, msg_hex, expected_sig_hex in RFC8032_VECTORS:
        seed = bytes.fromhex(sk_hex)
        expected_pk = bytes.fromhex(pk_hex)
        msg = bytes.fromhex(msg_hex)
        expected_sig = bytes.fromhex(expected_sig_hex)

        assert ed25519_public_from_seed(seed) == expected_pk
        actual_sig = ed25519_sign(seed, msg)
        assert actual_sig == expected_sig
        assert ed25519_verify(expected_pk, msg, expected_sig) is True
        assert ed25519_verify(expected_pk, msg + b"\x00", expected_sig) is False
        tampered_sig = bytearray(expected_sig)
        tampered_sig[63] ^= 0x01
        assert ed25519_verify(expected_pk, msg, bytes(tampered_sig)) is False

        # Independent cross-check against cryptography library
        Ed25519PublicKey.from_public_bytes(expected_pk).verify(actual_sig, msg)


def test_bidirectional_cross_signing_and_dpapi_protection() -> None:
    seed, pub = generate_keypair()
    pub_b64 = base64.b64encode(pub).decode("ascii")

    # Backend (cryptography) signs -> Bridge (pure Python) verifies
    srv_priv = Ed25519PrivateKey.generate()
    srv_pub_raw = srv_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    srv_pub_b64 = base64.b64encode(srv_pub_raw).decode("ascii")
    envelope = _make_server_signed_envelope(srv_priv)
    assert verify_canonical_frame(envelope, srv_pub_b64) is True

    # Bridge (pure Python) signs -> Backend (cryptography) verifies
    result_payload = {
        "v": 1,
        "type": "tool.result",
        "task_id": "task-1",
        "step_id": "step-1",
        "nonce": "res-nonce-0001",
        "outcome": "SUCCEEDED",
        "output": {"launched": True, "app_id": "python_noop", "pid": 123, "executable": "py"},
        "error_code": None,
        "error_message": None,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    signed_res = sign_canonical_frame(result_payload, seed)
    signable = {k: v for k, v in signed_res.items() if k != "sig"}
    Ed25519PublicKey.from_public_bytes(pub).verify(
        base64.b64decode(signed_res["sig"]),
        canonicalize_json(signable).encode("utf-8"),
    )
    assert verify_canonical_frame(signed_res, pub_b64) is True

    # Secret protection roundtrip (DPAPI on Windows)
    scheme, blob = protect_secret_bytes(seed)
    assert unprotect_secret_bytes(scheme, blob) == seed


@pytest.mark.parametrize(
    ("case_name", "expected_code"),
    [
        ("tampered_signature", "AUTH_REQUIRED"),
        ("expired_envelope", "APPROVAL_EXPIRED"),
        ("clock_skew_future_issued", "APPROVAL_EXPIRED"),
        ("clock_skew_past_expired", "APPROVAL_EXPIRED"),
        ("replayed_nonce_after_restart", "REPLAY_DETECTED"),
        ("wrong_args_hash", "APPROVAL_MISMATCH"),
        ("app_not_allowlisted", "PERMISSION_DENIED"),
        ("emergency_stop_active", "EMERGENCY_STOP_ACTIVE"),
        ("wrong_device_id", "PERMISSION_DENIED"),
    ],
)
def test_bridge_failure_modes_fail_closed_with_clear_error_and_audit(
    tmp_path: Path, case_name: str, expected_code: str
) -> None:
    srv_priv = Ed25519PrivateKey.generate()
    srv_pub_b64 = base64.b64encode(
        srv_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    dev_seed, dev_pub = generate_keypair()
    dev_pub_b64 = base64.b64encode(dev_pub).decode("ascii")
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
    db_path = tmp_path / f"{case_name}_nonces.db"
    audit_path = tmp_path / f"{case_name}_audit.jsonl"
    audit = BridgeAuditLogger(audit_path)

    store = SqliteNonceStore(db_path)
    verifier = BridgeEnvelopeVerifier(
        device_id="dev-1",
        server_public_key_b64=srv_pub_b64,
        nonce_store=store,
        clock_skew_seconds=30,
    )

    now = datetime.now(UTC)
    if case_name == "tampered_signature":
        frame = _make_server_signed_envelope(srv_priv, nonce=f"n-{case_name}")
        frame["args"] = {"app_id": "calc"}
    elif case_name == "expired_envelope":
        frame = _make_server_signed_envelope(
            srv_priv,
            nonce=f"n-{case_name}",
            expires_at=now - timedelta(minutes=5),
        )
    elif case_name == "clock_skew_future_issued":
        frame = _make_server_signed_envelope(
            srv_priv,
            nonce=f"n-{case_name}",
            issued_at=now + timedelta(seconds=31),
        )
    elif case_name == "clock_skew_past_expired":
        frame = _make_server_signed_envelope(
            srv_priv,
            nonce=f"n-{case_name}",
            expires_at=now - timedelta(seconds=31),
        )
    elif case_name == "replayed_nonce_after_restart":
        first = _make_server_signed_envelope(srv_priv, nonce="replayed-across-restart-01")
        first_res = process_envelope_sync(
            frame=first, seed=dev_seed, verifier=verifier, executor=executor, audit=audit
        )
        assert first_res["outcome"] == "SUCCEEDED"
        # Simulate full bridge process restart with fresh SqliteNonceStore & Verifier
        store.close()
        store = SqliteNonceStore(db_path)
        verifier = BridgeEnvelopeVerifier(
            device_id="dev-1",
            server_public_key_b64=srv_pub_b64,
            nonce_store=store,
            clock_skew_seconds=30,
        )
        frame = first
    elif case_name == "wrong_args_hash":
        frame = _make_server_signed_envelope(
            srv_priv,
            nonce=f"n-{case_name}",
            args_hash_override="sha256:badhash",
        )
    elif case_name == "app_not_allowlisted":
        frame = _make_server_signed_envelope(
            srv_priv,
            nonce=f"n-{case_name}",
            args={"app_id": "powershell.exe"},
        )
    elif case_name == "emergency_stop_active":
        verifier.emergency_stop_active = True
        frame = _make_server_signed_envelope(srv_priv, nonce=f"n-{case_name}")
    elif case_name == "wrong_device_id":
        frame = _make_server_signed_envelope(
            srv_priv,
            nonce=f"n-{case_name}",
            device_id="other-device-99",
        )
    else:  # pragma: no cover
        raise AssertionError(f"Unhandled case {case_name}")

    result = process_envelope_sync(
        frame=frame,
        seed=dev_seed,
        verifier=verifier,
        executor=executor,
        audit=audit,
    )
    store.close()

    # Must fail closed with signed FAILED result + clear error_code/message + local DENIED audit row
    assert verify_canonical_frame(result, dev_pub_b64) is True
    assert result["outcome"] == "FAILED"
    assert result["error_code"] == expected_code
    assert isinstance(result["error_message"], str) and len(result["error_message"]) > 5

    entries = [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    denied = [e for e in entries if e["outcome"] == "DENIED"]
    assert len(denied) == 1
    assert denied[0]["detail"]["code"] == expected_code
    assert len(denied[0]["detail"]["message"]) > 5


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
