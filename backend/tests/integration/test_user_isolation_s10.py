"""Scenario S-10: Cross-user isolation across conversations, messages, devices, and logs."""

from __future__ import annotations

from uuid import uuid4

from httpx import AsyncClient


async def _login(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "device_name": f"{email}-pc", "platform": "windows"},
    )
    assert resp.status_code == 200
    d = resp.json()["data"]
    return {"Authorization": f"Bearer {d['access_token']}"}, d["device_id"]


async def test_s10_user_a_data_isolated_from_user_b(client: AsyncClient) -> None:
    suffix = uuid4().hex[:8]
    headers_a, dev_a = await _login(client, f"usera_{suffix}@jarvis.local")
    headers_b, _ = await _login(client, f"userb_{suffix}@jarvis.local")

    conv = await client.post(
        "/api/v1/conversations", headers=headers_a, json={"title": "User A Private"}
    )
    conv_id = conv.json()["data"]["id"]

    await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers_a, "Idempotency-Key": str(uuid4())},
        json={
            "client_message_id": str(uuid4()),
            "content": "Secret note for User A",
            "input_mode": "text",
            "language_hint": "en",
        },
    )

    # User B cannot list, get, patch, delete, or read/write messages in User A's conversation
    assert (await client.get("/api/v1/conversations", headers=headers_b)).json()["data"][
        "items"
    ] == []
    assert (
        await client.get(f"/api/v1/conversations/{conv_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/conversations/{conv_id}", headers=headers_b, json={"title": "Hijack"}
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/conversations/{conv_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/conversations/{conv_id}/messages", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers={**headers_b, "Idempotency-Key": str(uuid4())},
            json={
                "client_message_id": str(uuid4()),
                "content": "Injection",
                "input_mode": "text",
                "language_hint": "en",
            },
        )
    ).status_code == 404

    # User B cannot access or revoke User A's device
    assert (await client.get(f"/api/v1/devices/{dev_a}", headers=headers_b)).status_code == 404
    assert (await client.delete(f"/api/v1/devices/{dev_a}", headers=headers_b)).status_code == 404

    # User B cannot read User A's activity logs
    acts_a = (await client.get("/api/v1/activity", headers=headers_a)).json()["data"]["items"]
    assert len(acts_a) >= 1
    log_a_id = acts_a[0]["id"]
    assert (await client.get(f"/api/v1/activity/{log_a_id}", headers=headers_b)).status_code == 404
