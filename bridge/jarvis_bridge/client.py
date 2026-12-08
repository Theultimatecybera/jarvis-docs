"""Bridge state storage, pairing client, and outbound WS loop."""

from __future__ import annotations

import base64
import json
import secrets
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis_bridge.allowlist import AppAllowlist
from jarvis_bridge.audit import BridgeAuditLogger
from jarvis_bridge.crypto import (
    ed25519_sign,
    generate_keypair,
    protect_secret_bytes,
    sign_canonical_frame,
    unprotect_secret_bytes,
)
from jarvis_bridge.executor import BridgeExecutor
from jarvis_bridge.nonce_store import SqliteNonceStore
from jarvis_bridge.verifier import BridgeEnvelopeVerifier, EnvelopeVerificationError
from jarvis_bridge.ws_transport import StdlibWebSocket, WebSocketClosed, WebSocketProtocolError


@dataclass
class BridgeState:
    server_url: str
    user_id: str
    device_id: str
    device_name: str
    server_key_id: str
    server_public_key: str
    key_scheme: str
    protected_seed_b64: str
    local_estop: bool = False

    def load_seed(self) -> bytes:
        return unprotect_secret_bytes(self.key_scheme, self.protected_seed_b64)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "server_url": self.server_url,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "server_key_id": self.server_key_id,
            "server_public_key": self.server_public_key,
            "key_scheme": self.key_scheme,
            "protected_seed_b64": self.protected_seed_b64,
            "local_estop": self.local_estop,
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> BridgeState:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            server_url=str(raw["server_url"]).rstrip("/"),
            user_id=str(raw["user_id"]),
            device_id=str(raw["device_id"]),
            device_name=str(raw.get("device_name") or "Windows Desktop Bridge"),
            server_key_id=str(raw["server_key_id"]),
            server_public_key=str(raw["server_public_key"]),
            key_scheme=str(raw["key_scheme"]),
            protected_seed_b64=str(raw["protected_seed_b64"]),
            local_estop=bool(raw.get("local_estop", False)),
        )


def _to_ws_url(http_url: str, ws_path: str) -> str:
    base = http_url.rstrip("/")
    if base.startswith("https://"):
        ws_base = "wss://" + base[len("https://") :]
    elif base.startswith("http://"):
        ws_base = "ws://" + base[len("http://") :]
    elif base.startswith(("ws://", "wss://")):
        ws_base = base
    else:
        raise ValueError(f"Invalid server URL: {http_url}")
    return f"{ws_base}{ws_path}"


def pair_device(
    *,
    server_url: str,
    pairing_token: str,
    state_path: Path,
    device_name: str | None = None,
) -> BridgeState:
    """Generate an on-device Ed25519 keypair and confirm pairing with backend."""
    base_url = server_url.rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("server_url must start with http:// or https://")

    seed, pub_raw = generate_keypair()
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")
    resolved_name = device_name or f"Windows Bridge ({socket.gethostname()})"

    body = json.dumps(
        {
            "pairing_token": pairing_token.strip(),
            "public_key": pub_b64,
            "device_name": resolved_name,
            "platform": "windows",
        }
    ).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        f"{base_url}/api/v1/devices/pair/confirm",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
            resp_json = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Pairing confirm failed ({exc.code}): {err_body}") from exc

    data = resp_json["data"]
    scheme, protected_seed = protect_secret_bytes(seed)
    state = BridgeState(
        server_url=base_url,
        user_id=str(data["user_id"]),
        device_id=str(data["device_id"]),
        device_name=str(data["device_name"]),
        server_key_id=str(data["server_key_id"]),
        server_public_key=str(data["server_public_key"]),
        key_scheme=scheme,
        protected_seed_b64=protected_seed,
        local_estop=False,
    )
    state.save(state_path)
    return state


def build_bridge_auth_headers(state: BridgeState, seed: bytes) -> dict[str, str]:
    ts = str(int(datetime.now(UTC).timestamp()))
    nonce = secrets.token_hex(16)
    msg = f"bridge-auth:{state.user_id}:{state.device_id}:{ts}:{nonce}".encode()
    sig = base64.b64encode(ed25519_sign(seed, msg)).decode("ascii")
    return {
        "X-User-Id": state.user_id,
        "X-Device-Id": state.device_id,
        "X-Device-Timestamp": ts,
        "X-Device-Nonce": nonce,
        "X-Device-Signature": sig,
    }


def process_envelope_sync(
    *,
    frame: dict[str, Any],
    seed: bytes,
    verifier: BridgeEnvelopeVerifier,
    executor: BridgeExecutor,
    audit: BridgeAuditLogger,
) -> dict[str, Any]:
    task_id = str(frame.get("task_id") or "")
    step_id = str(frame.get("step_id") or "")
    tool = str(frame.get("tool") or "")
    try:
        verifier.verify(frame)
        output = executor.execute(tool=tool, args=dict(frame.get("args") or {}))
        audit.write(
            action=f"bridge.exec.{tool}",
            outcome="SUCCEEDED",
            task_id=task_id,
            step_id=step_id,
            tool_id=tool,
            detail={"output": output},
        )
        result_frame: dict[str, Any] = {
            "v": 1,
            "type": "tool.result",
            "task_id": task_id,
            "step_id": step_id,
            "nonce": secrets.token_hex(16),
            "outcome": "SUCCEEDED",
            "output": output,
            "error_code": None,
            "error_message": None,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    except EnvelopeVerificationError as exc:
        audit.write(
            action=f"bridge.reject.{tool or 'unknown'}",
            outcome="DENIED",
            task_id=task_id or None,
            step_id=step_id or None,
            tool_id=tool or None,
            detail={"code": exc.code, "message": exc.message},
        )
        result_frame = {
            "v": 1,
            "type": "tool.result",
            "task_id": task_id,
            "step_id": step_id,
            "nonce": secrets.token_hex(16),
            "outcome": "FAILED",
            "output": None,
            "error_code": exc.code,
            "error_message": exc.message,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    return sign_canonical_frame(result_frame, seed)


async def run_bridge_session(
    *,
    state_path: Path,
    nonce_db_path: Path,
    audit_log_path: Path,
    allowlist_path: Path | None = None,
    server_url_override: str | None = None,
    max_envelopes: int | None = None,
) -> int:
    """Connect outbound to /ws/v1/bridge and execute verified envelopes."""
    state = BridgeState.load(state_path)
    seed = state.load_seed()
    allowlist = AppAllowlist.from_file(allowlist_path)
    nonce_store = SqliteNonceStore(nonce_db_path)
    audit = BridgeAuditLogger(audit_log_path)
    verifier = BridgeEnvelopeVerifier(
        device_id=state.device_id,
        server_public_key_b64=state.server_public_key,
        nonce_store=nonce_store,
    )
    verifier.emergency_stop_active = state.local_estop
    executor = BridgeExecutor(allowlist)

    ws_url = _to_ws_url(server_url_override or state.server_url, "/ws/v1/bridge")
    headers = build_bridge_auth_headers(state, seed)
    handled = 0

    ws = await StdlibWebSocket.connect(ws_url, headers=headers)
    try:
        await ws.send_text(
            json.dumps(
                {
                    "v": 1,
                    "type": "bridge.hello",
                    "device_id": state.device_id,
                    "installed_apps": allowlist.list_apps(),
                }
            )
        )
        audit.write(action="bridge.ws.connected", outcome="SUCCEEDED")

        while True:
            raw = await ws.recv_text()
            frame = json.loads(raw)
            if not isinstance(frame, dict):
                continue
            msg_type = frame.get("type")
            if msg_type == "bridge.estop":
                active = bool(frame.get("active"))
                verifier.emergency_stop_active = active or state.local_estop
                audit.write(
                    action="bridge.estop",
                    outcome="SUCCEEDED",
                    detail={"active": verifier.emergency_stop_active},
                )
            elif msg_type == "bridge.revoked":
                audit.write(action="bridge.revoked", outcome="DENIED")
                break
            elif msg_type == "tool.invoke":
                # Re-read local estop flag from state file in case local CLI toggled it
                latest_state = BridgeState.load(state_path)
                if latest_state.local_estop:
                    verifier.emergency_stop_active = True
                signed_result = process_envelope_sync(
                    frame=frame,
                    seed=seed,
                    verifier=verifier,
                    executor=executor,
                    audit=audit,
                )
                await ws.send_text(json.dumps(signed_result))
                handled += 1
                if max_envelopes is not None and handled >= max_envelopes:
                    break
    except WebSocketClosed:
        pass
    except WebSocketProtocolError as exc:
        audit.write(
            action="bridge.ws.protocol_error",
            outcome="DENIED",
            detail={"code": exc.close_code, "message": str(exc)},
        )
    finally:
        await ws.close()
        nonce_store.close()
    return handled
