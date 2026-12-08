"""Integration scenarios S-03, S-05, S-06, S-07, S-11, S-13, S-17, S-29, S-33, S-35."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect
from tests.oidc_stub import TestOIDCProvider, TestStepUpProvider

from jarvis.ai.providers import MockAIProvider
from jarvis.api.app import create_app
from jarvis.config import Settings
from jarvis.security.envelopes import verify_canonical_signature
from jarvis.security.rfc8785 import canonicalize_json, compute_args_hash


def _bridge_auth_headers(
    *,
    user_id: str,
    device_id: str,
    priv_key: Ed25519PrivateKey,
    nonce: str | None = None,
) -> dict[str, str]:
    ts = str(int(datetime.now(UTC).timestamp()))
    used_nonce = nonce or uuid4().hex
    msg = f"bridge-auth:{user_id}:{device_id}:{ts}:{used_nonce}".encode()
    sig = base64.b64encode(priv_key.sign(msg)).decode("ascii")
    return {
        "X-User-Id": user_id,
        "X-Device-Id": device_id,
        "X-Device-Timestamp": ts,
        "X-Device-Nonce": used_nonce,
        "X-Device-Signature": sig,
    }


def _sign_frame(frame: dict[str, object], priv_key: Ed25519PrivateKey) -> dict[str, object]:
    signable = {k: v for k, v in frame.items() if k != "sig"}
    sig = base64.b64encode(priv_key.sign(canonicalize_json(signable).encode("utf-8"))).decode(
        "ascii"
    )
    out = dict(signable)
    out["sig"] = sig
    return out


def _pair_device(
    client: TestClient, headers: dict[str, str]
) -> tuple[str, str, Ed25519PrivateKey, str]:
    # Pair requires step-up (S-33)
    no_stepup = client.post(
        "/api/v1/devices/pair",
        headers=headers,
        json={"device_name": "My Win PC", "platform": "windows"},
    )
    assert no_stepup.status_code == 403
    assert no_stepup.json()["error"]["code"] == "PERMISSION_DENIED"

    su = client.post(
        "/api/v1/auth/step-up",
        headers=headers,
        json={"method": "mock", "assertion": "test-step-up-valid"},
    )
    assert su.status_code == 200
    su_token = su.json()["data"]["step_up_token"]

    pair_resp = client.post(
        "/api/v1/devices/pair",
        headers={**headers, "X-Step-Up-Token": su_token},
        json={"device_name": "My Win PC", "platform": "windows"},
    )
    assert pair_resp.status_code == 201
    pairing_token = pair_resp.json()["data"]["pairing_token"]

    dev_priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(
        dev_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")

    confirm = client.post(
        "/api/v1/devices/pair/confirm",
        json={"pairing_token": pairing_token, "public_key": pub_b64},
    )
    assert confirm.status_code == 200
    cdata = confirm.json()["data"]

    # Pairing token is single-use
    replay_confirm = client.post(
        "/api/v1/devices/pair/confirm",
        json={"pairing_token": pairing_token, "public_key": pub_b64},
    )
    assert replay_confirm.status_code == 409

    return cdata["user_id"], cdata["device_id"], dev_priv, cdata["server_public_key"]


def test_vertical_slice_pairing_approval_signed_envelope_and_bridge_ws(
    test_settings: Settings, db_engine: object
) -> None:
    """Covers S-03, S-05, S-11, S-17, S-29, S-33, S-35 end-to-end with real /ws/v1/bridge."""
    _ = db_engine
    local_app = create_app(
        settings=test_settings,
        ai_provider=MockAIProvider(),
        oidc_provider=TestOIDCProvider(),
        step_up_provider=TestStepUpProvider(),
        enable_redis=bool(test_settings.redis_url),
    )

    with TestClient(local_app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={
                "email": f"vs_{uuid4().hex[:8]}@jarvis.local",
                "device_name": "Phone",
                "platform": "android",
            },
        )
        assert login.status_code == 200
        access_token = login.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {access_token}"}

        user_id, device_id, dev_priv, server_pub = _pair_device(client, headers)

        # S-03 clarify when goal lacks app target
        clarify = client.post("/api/v1/tasks", headers=headers, json={"goal": "open something"})
        assert clarify.status_code == 201
        assert clarify.json()["data"]["status"] == "CLARIFICATION_NEEDED"

        # Bridge WS rejects user bearer tokens
        try:
            with client.websocket_connect(
                "/ws/v1/bridge",
                headers={"Authorization": f"Bearer {access_token}"},
            ):
                raise AssertionError("Bridge should reject user bearer token")
        except WebSocketDisconnect:
            pass

        # Connect authenticated /ws/v1/bridge AND /ws/v1/session
        ws_ticket_resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
        ticket = ws_ticket_resp.json()["data"]["ticket"]
        bridge_headers = _bridge_auth_headers(
            user_id=user_id, device_id=device_id, priv_key=dev_priv
        )

        with (
            client.websocket_connect(f"/ws/v1/session?ticket={ticket}") as session_ws,
            client.websocket_connect("/ws/v1/bridge", headers=bridge_headers) as bridge_ws,
        ):
            # Initial estop sync + device.status online
            init_estop = bridge_ws.receive_json()
            assert init_estop == {**init_estop, "type": "bridge.estop", "active": False}
            bridge_ws.send_json({"v": 1, "type": "bridge.hello", "installed_apps": []})
            assert bridge_ws.receive_json()["type"] == "bridge.ack"

            dev_ev = session_ws.receive_json()
            assert dev_ev["type"] == "device.status"
            assert dev_ev["payload"]["status"] == "online"

            # L0 app.list auto-executes (S-05)
            l0_task = client.post(
                "/api/v1/tasks",
                headers=headers,
                json={"goal": "list apps", "device_id": device_id},
            )
            assert l0_task.status_code == 201
            l0_data = l0_task.json()["data"]
            assert l0_data["status"] == "RUNNING"

            l0_env = bridge_ws.receive_json()
            assert l0_env["tool"] == "app.list"
            assert verify_canonical_signature(l0_env, l0_env["sig"], server_pub) is True
            l0_result = _sign_frame(
                {
                    "v": 1,
                    "type": "tool.result",
                    "task_id": l0_env["task_id"],
                    "step_id": l0_env["step_id"],
                    "nonce": uuid4().hex,
                    "outcome": "SUCCEEDED",
                    "output": {"apps": [{"app_id": "notepad", "display_name": "Notepad"}]},
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                dev_priv,
            )
            bridge_ws.send_json(l0_result)

            # Drain events until SUCCEEDED for L0
            seen_types = []
            for _ in range(5):
                ev = session_ws.receive_json()
                seen_types.append((ev["type"], ev["payload"].get("status")))
                if ev["type"] == "task.updated" and ev["payload"].get("status") == "SUCCEEDED":
                    break
            assert ("task.updated", "SUCCEEDED") in seen_types

            # S-29 Idempotent POST /tasks + S-05/S-11 L1 app.launch approval flow
            idem_key = str(uuid4())
            t_resp1 = client.post(
                "/api/v1/tasks",
                headers={**headers, "Idempotency-Key": idem_key},
                json={"goal": "open notepad", "device_id": device_id},
            )
            assert t_resp1.status_code == 201
            t_resp2 = client.post(
                "/api/v1/tasks",
                headers={**headers, "Idempotency-Key": idem_key},
                json={"goal": "open notepad", "device_id": device_id},
            )
            assert t_resp2.status_code == 201
            assert t_resp1.json()["data"]["id"] == t_resp2.json()["data"]["id"]

            task_data = t_resp1.json()["data"]
            assert task_data["status"] == "WAITING_APPROVAL"
            pending = task_data["pending_approval"]
            assert pending["tool_id"] == "app.launch"
            assert pending["args"] == {"app_id": "notepad"}
            assert pending["args_hash"] == compute_args_hash({"app_id": "notepad"})

            # Check GET /approvals inbox
            inbox = client.get("/api/v1/approvals", headers=headers)
            assert inbox.status_code == 200
            assert any(item["id"] == pending["id"] for item in inbox.json()["data"]["items"])

            # Wrong args_hash -> APPROVAL_MISMATCH (409)
            mismatch = client.post(
                f"/api/v1/tasks/{task_data['id']}/approve",
                headers=headers,
                json={"approval_id": pending["id"], "args_hash": "sha256:tampered"},
            )
            assert mismatch.status_code == 409
            assert mismatch.json()["error"]["code"] == "APPROVAL_MISMATCH"

            # Valid approve -> sends Ed25519 signed envelope to bridge
            app_resp = client.post(
                f"/api/v1/tasks/{task_data['id']}/approve",
                headers=headers,
                json={"approval_id": pending["id"], "args_hash": pending["args_hash"]},
            )
            assert app_resp.status_code == 200
            assert app_resp.json()["data"]["status"] == "RUNNING"

            # S-11: Second approve must fail (single-use)
            reuse_app = client.post(
                f"/api/v1/tasks/{task_data['id']}/approve",
                headers=headers,
                json={"approval_id": pending["id"], "args_hash": pending["args_hash"]},
            )
            assert reuse_app.status_code == 409

            # Bridge receives envelope, checks server sig + args_hash, executes, signs result
            envelope = bridge_ws.receive_json()
            assert envelope["type"] == "tool.invoke"
            assert envelope["tool"] == "app.launch"
            assert envelope["args"] == {"app_id": "notepad"}
            assert verify_canonical_signature(envelope, envelope["sig"], server_pub) is True

            signed_res = _sign_frame(
                {
                    "v": 1,
                    "type": "tool.result",
                    "task_id": envelope["task_id"],
                    "step_id": envelope["step_id"],
                    "nonce": uuid4().hex,
                    "outcome": "SUCCEEDED",
                    "output": {
                        "launched": True,
                        "app_id": "notepad",
                        "pid": 4321,
                        "executable": "notepad.exe",
                    },
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                dev_priv,
            )
            bridge_ws.send_json(signed_res)

            # Drain WS events to final SUCCEEDED
            got_done = False
            for _ in range(8):
                ev = session_ws.receive_json()
                if (
                    ev["type"] == "task.updated"
                    and ev.get("task_id") == task_data["id"]
                    and ev["payload"].get("status") == "SUCCEEDED"
                ):
                    got_done = True
                    break
            assert got_done is True

            final_task = client.get(f"/api/v1/tasks/{task_data['id']}", headers=headers)
            assert final_task.status_code == 200
            assert final_task.json()["data"]["status"] == "SUCCEEDED"
            assert final_task.json()["data"]["result"]["launched"] is True

            # Activity logs contain audited steps and tools
            act = client.get("/api/v1/activity", headers=headers)
            assert act.status_code == 200
            actions = [row["action"] for row in act.json()["data"]["items"]]
            assert "approval.consumed" in actions
            assert "tool.app.launch" in actions


def test_emergency_stop_expiry_reject_offline_and_disabled_tool(
    test_settings: Settings, db_engine: object
) -> None:
    """Covers S-05 DISABLED, S-06 emergency stop, S-07 expiry/reject, S-13 device offline."""
    _ = db_engine
    local_app = create_app(
        settings=test_settings,
        ai_provider=MockAIProvider(),
        oidc_provider=TestOIDCProvider(),
        step_up_provider=TestStepUpProvider(),
        enable_redis=bool(test_settings.redis_url),
    )

    with TestClient(local_app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={
                "email": f"estop_{uuid4().hex[:8]}@jarvis.local",
                "device_name": "Phone",
                "platform": "android",
            },
        )
        headers = {"Authorization": f"Bearer {login.json()['data']['access_token']}"}
        user_id, device_id, dev_priv, _srv = _pair_device(client, headers)

        # S-13: Dispatching while paired bridge is disconnected fails with DEVICE_OFFLINE
        offline_l0 = client.post(
            "/api/v1/tasks",
            headers=headers,
            json={"goal": "list apps", "device_id": device_id},
        )
        assert offline_l0.status_code == 503
        assert offline_l0.json()["error"]["code"] == "DEVICE_OFFLINE"

        # S-07: Create task -> reject
        t1 = client.post(
            "/api/v1/tasks", headers=headers, json={"goal": "open notepad", "device_id": device_id}
        )
        assert t1.status_code == 201
        t1_id = t1.json()["data"]["id"]
        app1 = t1.json()["data"]["pending_approval"]
        rej = client.post(
            f"/api/v1/tasks/{t1_id}/reject",
            headers=headers,
            json={"approval_id": app1["id"], "args_hash": app1["args_hash"], "reason": "No"},
        )
        assert rej.status_code == 200
        assert rej.json()["data"]["status"] == "REJECTED"

        # S-07: Create task -> expire approval in DB -> APPROVAL_EXPIRED
        t2 = client.post(
            "/api/v1/tasks", headers=headers, json={"goal": "open notepad", "device_id": device_id}
        )
        t2_id = t2.json()["data"]["id"]
        app2 = t2.json()["data"]["pending_approval"]

        import asyncio

        from sqlalchemy import update
        from sqlalchemy.ext.asyncio import create_async_engine
        from sqlalchemy.pool import NullPool

        from jarvis.database.models import Approval
        from jarvis.database.session import normalize_async_database_url

        async def _expire_approval() -> None:
            temp_engine = create_async_engine(
                normalize_async_database_url(test_settings.database_url),
                future=True,
                poolclass=NullPool,
            )
            try:
                async with temp_engine.begin() as conn:
                    if test_settings.database_url.startswith("postgres"):
                        await conn.execute(
                            text("SELECT set_config('app.user_id', :uid, true)"),
                            {"uid": user_id},
                        )
                    await conn.execute(
                        update(Approval)
                        .where(Approval.id == UUID(app2["id"]))
                        .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
                    )
            finally:
                await temp_engine.dispose()

        asyncio.run(_expire_approval())
        exp_resp = client.post(
            f"/api/v1/tasks/{t2_id}/approve",
            headers=headers,
            json={"approval_id": app2["id"], "args_hash": app2["args_hash"]},
        )
        assert exp_resp.status_code == 410
        assert exp_resp.json()["error"]["code"] == "APPROVAL_EXPIRED"

        # S-05: Tool DISABLED rejects immediately with PERMISSION_DENIED
        put_perm = client.put(
            "/api/v1/tool-permissions/app.launch",
            headers=headers,
            json={
                "device_id": device_id,
                "permission_level": "DISABLED",
                "constraints": {},
                "enabled": True,
            },
        )
        assert put_perm.status_code == 200
        denied_task = client.post(
            "/api/v1/tasks",
            headers=headers,
            json={"goal": "open notepad", "device_id": device_id},
        )
        assert denied_task.status_code == 403
        assert denied_task.json()["error"]["code"] == "PERMISSION_DENIED"

        # Re-enable, then test S-06 emergency stop with connected bridge receiving bridge.estop
        client.put(
            "/api/v1/tool-permissions/app.launch",
            headers=headers,
            json={
                "device_id": device_id,
                "permission_level": "ASK_EACH_TIME",
                "constraints": {},
                "enabled": True,
            },
        )
        bridge_headers = _bridge_auth_headers(
            user_id=user_id, device_id=device_id, priv_key=dev_priv
        )
        with client.websocket_connect("/ws/v1/bridge", headers=bridge_headers) as bridge_ws:
            assert bridge_ws.receive_json()["active"] is False

            # Pending task should get cancelled when emergency stop is activated
            t3 = client.post(
                "/api/v1/tasks",
                headers=headers,
                json={"goal": "open notepad", "device_id": device_id},
            )
            assert t3.status_code == 201
            t3_id = t3.json()["data"]["id"]

            estop_on = client.post("/api/v1/emergency-stop", headers=headers)
            assert estop_on.status_code == 200
            assert estop_on.json()["data"]["active"] is True

            estop_frame = bridge_ws.receive_json()
            assert estop_frame["type"] == "bridge.estop"
            assert estop_frame["active"] is True

            t3_check = client.get(f"/api/v1/tasks/{t3_id}", headers=headers)
            assert t3_check.json()["data"]["status"] == "CANCELLED"

            blocked = client.post(
                "/api/v1/tasks",
                headers=headers,
                json={"goal": "open notepad", "device_id": device_id},
            )
            assert blocked.status_code == 423
            assert blocked.json()["error"]["code"] == "EMERGENCY_STOP_ACTIVE"

            # Clear requires step-up
            clr_no_su = client.delete("/api/v1/emergency-stop", headers=headers)
            assert clr_no_su.status_code == 403
            assert clr_no_su.json()["error"]["code"] == "PERMISSION_DENIED"

            su = client.post(
                "/api/v1/auth/step-up",
                headers=headers,
                json={"method": "mock", "assertion": "test-step-up-valid"},
            )
            clr_ok = client.delete(
                "/api/v1/emergency-stop",
                headers={**headers, "X-Step-Up-Token": su.json()["data"]["step_up_token"]},
            )
            assert clr_ok.status_code == 200
            assert clr_ok.json()["data"]["active"] is False
            assert bridge_ws.receive_json()["active"] is False
