#!/usr/bin/env python3
"""Live-server WebSocket smoke test against a running JARVIS backend (no TestClient)."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from uuid import uuid4

import httpx
import websockets
from websockets.exceptions import InvalidHandshake, InvalidStatus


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


async def run_smoke(base_url: str, ws_base_url: str) -> None:
    async with httpx.AsyncClient(timeout=15.0) as client:
        hz = await client.get(f"{base_url}/healthz")
        hz.raise_for_status()
        rz = await client.get(f"{base_url}/readyz")
        rz.raise_for_status()
        assert rz.json()["data"]["status"] == "ready"

        email = f"livews_{uuid4().hex[:8]}@jarvis.local"
        login_resp = await client.post(
            f"{base_url}/api/v1/auth/login",
            json={
                "provider": "mock",
                "email": email,
                "display_name": "Live WS Smoke",
                "device_name": "Live Container Smoke",
                "platform": "windows",
            },
        )
        login_resp.raise_for_status()
        access_token = login_resp.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {access_token}"}

        conv_resp = await client.post(
            f"{base_url}/api/v1/conversations",
            headers=headers,
            json={"title": "Live WS Smoke Chat"},
        )
        conv_resp.raise_for_status()
        conv_id = conv_resp.json()["data"]["id"]

        # Verify raw token in URL is rejected over real wire WebSocket
        rejected_token_url = False
        try:
            async with websockets.connect(f"{ws_base_url}/ws/v1/session?token={access_token}"):
                pass
        except (InvalidHandshake, InvalidStatus, websockets.exceptions.ConnectionClosed):
            rejected_token_url = True
        assert rejected_token_url, "Raw token in WS URL must be rejected"

        t1_resp = await client.post(f"{base_url}/api/v1/auth/ws-ticket", headers=headers)
        t1_resp.raise_for_status()
        ticket1 = t1_resp.json()["data"]["ticket"]

        received_events: list[dict[str, object]] = []
        async with websockets.connect(f"{ws_base_url}/ws/v1/session?ticket={ticket1}") as ws:
            await ws.send(
                json.dumps(
                    {
                        "type": "message.create",
                        "conversation_id": conv_id,
                        "payload": {
                            "client_message_id": str(uuid4()),
                            "content": "नमस्ते जार्विस, aaj ka plan?",
                            "input_mode": "text",
                            "language_hint": "auto",
                        },
                    }
                )
            )
            while True:
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=15.0)
                ev = json.loads(raw_msg)
                received_events.append(ev)
                if ev.get("type") == "message.delta" and ev.get("payload", {}).get("done") is True:
                    break

        assert len(received_events) >= 2, (
            f"Expected >=2 streamed deltas, got {len(received_events)}"
        )
        assert [ev["seq"] for ev in received_events] == list(range(1, len(received_events) + 1))
        deltas = "".join(
            str(ev["payload"]["delta"])
            for ev in received_events
            if isinstance(ev.get("payload"), dict)
        )
        assert deltas.strip(), "Expected non-empty streamed assistant reply"

        # Single-use ticket cannot be reused
        reused_rejected = False
        try:
            async with websockets.connect(f"{ws_base_url}/ws/v1/session?ticket={ticket1}"):
                pass
        except (InvalidHandshake, InvalidStatus, websockets.exceptions.ConnectionClosed):
            reused_rejected = True
        assert reused_rejected, "Used ws-ticket must be rejected on reuse"

        # Reconnect with first event's last_event_id and confirm replay (no loss/duplication)
        first_event_id = str(received_events[0]["event_id"])
        expected_missed_ids = [str(ev["event_id"]) for ev in received_events[1:]]

        t2_resp = await client.post(f"{base_url}/api/v1/auth/ws-ticket", headers=headers)
        t2_resp.raise_for_status()
        ticket2 = t2_resp.json()["data"]["ticket"]

        replayed: list[dict[str, object]] = []
        async with websockets.connect(
            f"{ws_base_url}/ws/v1/session?ticket={ticket2}&last_event_id={first_event_id}"
        ) as ws2:
            for _ in expected_missed_ids:
                raw_msg = await asyncio.wait_for(ws2.recv(), timeout=15.0)
                replayed.append(json.loads(raw_msg))

        replayed_ids = [str(ev["event_id"]) for ev in replayed]
        assert replayed_ids == expected_missed_ids, (
            f"Replay mismatch: expected {expected_missed_ids}, got {replayed_ids}"
        )
        assert first_event_id not in replayed_ids, "First event was duplicated on replay"
        assert [ev["seq"] for ev in replayed] == list(range(1, len(replayed) + 1))

        print(
            f"LIVE WS SMOKE PASSED: streamed {len(received_events)} delta(s), "
            f"replayed {len(replayed)} missed event(s) with 0 duplicates."
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Real WebSocket smoke test against running backend"
    )
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--wait-seconds", type=float, default=30.0)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    ws_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)

    async def _runner() -> None:
        await wait_for_ready(base, args.wait_seconds)
        await run_smoke(base, ws_base)

    asyncio.run(_runner())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
