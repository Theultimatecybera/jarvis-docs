"""Scenario S-24: WebSocket ticket auth, streaming message.delta, and reconnect replay."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from tests.oidc_stub import TestOIDCProvider, TestStepUpProvider

from jarvis.ai.providers import MockAIProvider
from jarvis.api.app import create_app
from jarvis.config import Settings


def test_s24_ws_ticket_auth_streaming_and_reconnect_replay(
    test_settings: Settings, db_engine: object
) -> None:
    _ = db_engine  # ensure SQLite tables are initialized when not running against Postgres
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
                "email": f"ws_{uuid4().hex[:8]}@jarvis.local",
                "device_name": "Desktop",
                "platform": "windows",
            },
        )
        assert login.status_code == 200
        access_token = login.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {access_token}"}

        conv = client.post("/api/v1/conversations", headers=headers, json={"title": "WS Stream"})
        assert conv.status_code == 201
        conv_id = conv.json()["data"]["id"]

        # Reject raw bearer token in URL (SECURITY_DESIGN.md section 3)
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(f"/ws/v1/session?token={access_token}"),
        ):
            pass

        # Issue single-use ticket
        t1_resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
        assert t1_resp.status_code == 200
        ticket1 = t1_resp.json()["data"]["ticket"]

        received_events = []
        with client.websocket_connect(f"/ws/v1/session?ticket={ticket1}") as ws:
            ws.send_json(
                {
                    "type": "message.create",
                    "conversation_id": conv_id,
                    "payload": {
                        "client_message_id": str(uuid4()),
                        "content": "नमस्ते जार्विस",
                        "input_mode": "text",
                        "language_hint": "auto",
                    },
                }
            )
            while True:
                ev = ws.receive_json()
                received_events.append(ev)
                if ev["type"] == "message.delta" and ev["payload"]["done"] is True:
                    break

        assert len(received_events) >= 2
        assert [e["seq"] for e in received_events] == list(range(1, len(received_events) + 1))

        # Ticket cannot be reused
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(f"/ws/v1/session?ticket={ticket1}"),
        ):
            pass

        # Simulate reconnect after receiving first event -> replay returns exact remaining events
        first_event_id = received_events[0]["event_id"]
        expected_missed_ids = [e["event_id"] for e in received_events[1:]]

        t2_resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
        ticket2 = t2_resp.json()["data"]["ticket"]
        replayed = []
        with client.websocket_connect(
            f"/ws/v1/session?ticket={ticket2}&last_event_id={first_event_id}"
        ) as ws:
            for _ in expected_missed_ids:
                replayed.append(ws.receive_json())

        assert [e["event_id"] for e in replayed] == expected_missed_ids
        assert [e["seq"] for e in replayed] == list(range(1, len(replayed) + 1))
