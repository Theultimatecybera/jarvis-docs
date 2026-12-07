#!/usr/bin/env python3
"""Live docker-compose smoke test for the full Phase 4/5 vertical slice."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx
import websockets

REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

from jarvis_bridge.client import pair_device, run_bridge_session


async def wait_for_ready(base_url: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(timeout=5.0) as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get(f"{base_url}/readyz")
                if resp.status_code == 200 and resp.json()["data"]["status"] == "ready":
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1.0)
    raise RuntimeError(f"Backend at {base_url} did not become ready within {timeout_s}s")


async def run_vertical_slice_smoke(base_url: str, ws_base_url: str) -> None:
    with tempfile.TemporaryDirectory(prefix="jarvis_bridge_smoke_") as tmpdir:
        tmp = Path(tmpdir)
        state_path = tmp / "bridge_state.json"
        nonce_db_path = tmp / "nonces.db"
        audit_log_path = tmp / "audit.jsonl"
        allowlist_path = tmp / "allowlist.json"
        allowlist_path.write_text(
            json.dumps(
                {
                    "apps": [
                        {
                            "app_id": "notepad",
                            "display_name": "Smoke Test Notepad",
                            "executable": sys.executable,
                            "fixed_args": ["-c", "print('smoke launched')"],
                            "dry_run": False,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        async with httpx.AsyncClient(timeout=20.0) as client:
            email = f"livebridge_{uuid4().hex[:8]}@jarvis.local"
            login = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={
                    "provider": "mock",
                    "email": email,
                    "display_name": "Live Bridge Smoke",
                    "device_name": "Smoke Controller",
                    "platform": "windows",
                },
            )
            login.raise_for_status()
            token = login.json()["data"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            # 1. Step-up + pairing token creation
            su = await client.post(
                f"{base_url}/api/v1/auth/step-up",
                headers=headers,
                json={"method": "mock", "assertion": "mock-step-up"},
            )
            su.raise_for_status()
            su_token = su.json()["data"]["step_up_token"]

            pair_req = await client.post(
                f"{base_url}/api/v1/devices/pair",
                headers={**headers, "X-Step-Up-Token": su_token},
                json={"device_name": "Live Python Bridge", "platform": "windows"},
            )
            pair_req.raise_for_status()
            pairing_token = pair_req.json()["data"]["pairing_token"]

            # 2. Bridge generates Ed25519 keypair and confirms pairing
            bridge_state = await asyncio.to_thread(
                pair_device,
                server_url=base_url,
                pairing_token=pairing_token,
                state_path=state_path,
                device_name="Live Python Bridge",
            )
            device_id = bridge_state.device_id

            # 3. Connect /ws/v1/session and launch live jarvis_bridge outbound WS session
            ws_ticket = await client.post(f"{base_url}/api/v1/auth/ws-ticket", headers=headers)
            ws_ticket.raise_for_status()
            ticket = ws_ticket.json()["data"]["ticket"]

            bridge_task = asyncio.create_task(
                run_bridge_session(
                    state_path=state_path,
                    nonce_db_path=nonce_db_path,
                    audit_log_path=audit_log_path,
                    allowlist_path=allowlist_path,
                    max_envelopes=1,
                )
            )

            async with websockets.connect(f"{ws_base_url}/ws/v1/session?ticket={ticket}") as ws:
                # Wait for bridge online notification
                deadline = time.monotonic() + 15.0
                online = False
                while time.monotonic() < deadline and not online:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15.0)
                    ev = json.loads(raw)
                    if (
                        ev.get("type") == "device.status"
                        and ev.get("payload", {}).get("device_id") == device_id
                        and ev.get("payload", {}).get("status") == "online"
                    ):
                        online = True
                assert online, "Bridge did not report online on /ws/v1/session"

                # 4. Create L1 task ("open notepad") -> WAITING_APPROVAL
                task_resp = await client.post(
                    f"{base_url}/api/v1/tasks",
                    headers={**headers, "Idempotency-Key": str(uuid4())},
                    json={"goal": "open notepad", "device_id": device_id},
                )
                task_resp.raise_for_status()
                tdata = task_resp.json()["data"]
                assert tdata["status"] == "WAITING_APPROVAL"
                pending = tdata["pending_approval"]
                assert pending is not None

                # 5. Approve with echoed args_hash -> bridge executes signed envelope
                app_resp = await client.post(
                    f"{base_url}/api/v1/tasks/{tdata['id']}/approve",
                    headers=headers,
                    json={"approval_id": pending["id"], "args_hash": pending["args_hash"]},
                )
                app_resp.raise_for_status()
                assert app_resp.json()["data"]["status"] == "RUNNING"

                # Wait for SUCCEEDED task.updated on live /ws/v1/session
                done = False
                while not done:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15.0)
                    ev = json.loads(raw)
                    if (
                        ev.get("type") == "task.updated"
                        and ev.get("task_id") == tdata["id"]
                        and ev.get("payload", {}).get("status") == "SUCCEEDED"
                    ):
                        done = True

            handled = await asyncio.wait_for(bridge_task, timeout=15.0)
            assert handled == 1, f"Expected bridge to handle 1 envelope, got {handled}"

            # 6. Verify persisted task output, audit logs, and emergency stop
            check_task = await client.get(f"{base_url}/api/v1/tasks/{tdata['id']}", headers=headers)
            check_task.raise_for_status()
            assert check_task.json()["data"]["status"] == "SUCCEEDED"
            assert check_task.json()["data"]["result"]["launched"] is True

            activity = await client.get(f"{base_url}/api/v1/activity", headers=headers)
            activity.raise_for_status()
            actions = [item["action"] for item in activity.json()["data"]["items"]]
            assert "approval.consumed" in actions
            assert "tool.app.launch" in actions

            estop_on = await client.post(f"{base_url}/api/v1/emergency-stop", headers=headers)
            estop_on.raise_for_status()
            blocked = await client.post(
                f"{base_url}/api/v1/tasks",
                headers=headers,
                json={"goal": "open notepad", "device_id": device_id},
            )
            assert blocked.status_code == 423
            assert blocked.json()["error"]["code"] == "EMERGENCY_STOP_ACTIVE"

            su2 = await client.post(
                f"{base_url}/api/v1/auth/step-up",
                headers=headers,
                json={"method": "mock", "assertion": "mock-step-up"},
            )
            estop_off = await client.delete(
                f"{base_url}/api/v1/emergency-stop",
                headers={**headers, "X-Step-Up-Token": su2.json()["data"]["step_up_token"]},
            )
            estop_off.raise_for_status()
            assert estop_off.json()["data"]["active"] is False

            assert audit_log_path.exists()
            print("LIVE BRIDGE VERTICAL SLICE SMOKE TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser(description="Live docker-compose vertical slice smoke test")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--wait-seconds", type=float, default=60.0)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    ws_base = (
        base.replace("https://", "wss://", 1)
        if base.startswith("https://")
        else base.replace("http://", "ws://", 1)
    )

    async def _run() -> None:
        await wait_for_ready(base, args.wait_seconds)
        await run_vertical_slice_smoke(base, ws_base)

    asyncio.run(_run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
