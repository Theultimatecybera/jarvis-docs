"""Integration tests for conversations, S-08 idempotency, S-23 budget quota, and usage."""

from __future__ import annotations

from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from jarvis.database.models import Message, UsageRecord
from jarvis.database.session import set_rls_user


async def _login(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "device_name": "Desktop", "platform": "windows"},
    )
    assert resp.status_code == 200
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}, resp.json()["data"]["user_id"]


async def test_s08_idempotency_and_usage_records(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, uid_str = await _login(client, f"s08_{uuid4().hex[:8]}@jarvis.local")
    user_id = UUID(uid_str)

    conv_resp = await client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"title": "Hinglish chat"},
    )
    assert conv_resp.status_code == 201
    conv_id = conv_resp.json()["data"]["id"]

    # Missing Idempotency-Key fails closed
    missing = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers=headers,
        json={
            "client_message_id": str(uuid4()),
            "content": "Jarvis aaj ka kaam batao",
            "input_mode": "text",
            "language_hint": "auto",
        },
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "VALIDATION_ERROR"

    idem_key = str(uuid4())
    payload = {
        "client_message_id": str(uuid4()),
        "content": "Jarvis aaj ka kaam batao",
        "input_mode": "text",
        "language_hint": "auto",
    }
    first = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Idempotency-Key": idem_key},
        json=payload,
    )
    assert first.status_code == 200
    first_data = first.json()["data"]
    assert first_data["user_message"]["language"] == "hi-Latn"

    # Duplicate retry returns exact same response with no extra messages or usage rows
    second = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Idempotency-Key": idem_key},
        json=payload,
    )
    assert second.status_code == 200
    assert second.json()["data"] == first_data

    # Different body with same Idempotency-Key yields 409 IDEMPOTENCY_CONFLICT
    conflict = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Idempotency-Key": idem_key},
        json={**payload, "content": "Different body"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sf() as db, db.begin():
        await set_rls_user(db, user_id)
        msg_count = (
            await db.execute(
                select(func.count()).select_from(Message).where(Message.user_id == user_id)
            )
        ).scalar_one()
        usage_count = (
            await db.execute(
                select(func.count()).select_from(UsageRecord).where(UsageRecord.user_id == user_id)
            )
        ).scalar_one()
        assert msg_count == 2
        assert usage_count == 1

    usage_resp = await client.get("/api/v1/usage", headers=headers)
    assert usage_resp.status_code == 200
    assert len(usage_resp.json()["data"]["items"]) == 1


async def test_s23_budget_exceeded_blocks_model_call(client: AsyncClient) -> None:
    headers, _ = await _login(client, f"budget_{uuid4().hex[:8]}@jarvis.local")
    conv_resp = await client.post("/api/v1/conversations", headers=headers, json={"title": "B"})
    conv_id = conv_resp.json()["data"]["id"]

    # Set tiny budget so second request exceeds monthly limit
    put_b = await client.put(
        "/api/v1/usage/budget",
        headers=headers,
        json={"monthly_limit": "0.000010", "per_task_limit": "0.000010", "warn_at_percent": 80},
    )
    assert put_b.status_code == 200

    first = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={
            "client_message_id": str(uuid4()),
            "content": "Hello Jarvis",
            "input_mode": "text",
            "language_hint": "en",
        },
    )
    assert first.status_code == 200

    second = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={
            "client_message_id": str(uuid4()),
            "content": "Second message should hit quota",
            "input_mode": "text",
            "language_hint": "en",
        },
    )
    assert second.status_code == 402
    assert second.json()["error"]["code"] == "QUOTA_EXCEEDED"
