"""Integration tests for OIDC login, device records, logout, and S-28 refresh reuse detection."""

from __future__ import annotations

from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from jarvis.database.models import ExecutionLog, Session
from jarvis.database.session import set_rls_user


async def test_auth_login_me_logout_and_register_disabled(client: AsyncClient) -> None:
    email = f"owner_{uuid4().hex[:8]}@jarvis.local"
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "device_name": "PC", "platform": "windows"},
    )
    assert reg.status_code == 403
    assert reg.json()["error"]["code"] == "PERMISSION_DENIED"

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "device_name": "Workstation", "platform": "windows"},
    )
    assert login.status_code == 200
    data = login.json()["data"]
    access = data["access_token"]
    headers = {"Authorization": f"Bearer {access}"}

    me = await client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["email"] == email

    patched = await client.patch("/api/v1/me", headers=headers, json={"locale": "hi"})
    assert patched.status_code == 200
    assert patched.json()["data"]["locale"] == "hi"

    devices = await client.get("/api/v1/devices", headers=headers)
    assert devices.status_code == 200
    assert len(devices.json()["data"]["items"]) == 1

    logout = await client.post("/api/v1/auth/logout", headers=headers)
    assert logout.status_code == 200

    after_logout = await client.get("/api/v1/me", headers=headers)
    assert after_logout.status_code == 401
    assert after_logout.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_s28_refresh_token_reuse_revokes_session_family(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    email = f"s28_{uuid4().hex[:8]}@jarvis.local"
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "device_name": "Phone", "platform": "android"},
    )
    assert login.status_code == 200
    d1 = login.json()["data"]
    user_id = UUID(d1["user_id"])
    rt1 = d1["refresh_token"]

    # Normal rotation rt1 -> rt2
    rot1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert rot1.status_code == 200
    d2 = rot1.json()["data"]
    rt2 = d2["refresh_token"]
    at2 = d2["access_token"]
    assert rt2 != rt1

    # Attacker/stale client reuses rt1 -> entire family revoked
    reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "AUTH_REQUIRED"

    # Legitimate rt2 and its access token are now revoked too
    rot2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt2})
    assert rot2.status_code == 401
    me2 = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {at2}"})
    assert me2.status_code == 401

    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sf() as db, db.begin():
        await set_rls_user(db, user_id)
        sessions = (
            (await db.execute(select(Session).where(Session.user_id == user_id))).scalars().all()
        )
        assert len(sessions) == 2
        assert all(s.revoked_at is not None for s in sessions)
        logs = (
            (await db.execute(select(ExecutionLog).where(ExecutionLog.user_id == user_id)))
            .scalars()
            .all()
        )
        assert any(log.action == "auth.refresh_reuse" and log.outcome == "DENIED" for log in logs)


async def test_device_revocation_blocks_access_and_refresh(client: AsyncClient) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": f"devrev_{uuid4().hex[:8]}@jarvis.local",
            "device_name": "Pixel",
            "platform": "android",
        },
    )
    d = login.json()["data"]
    headers = {"Authorization": f"Bearer {d['access_token']}"}
    rev = await client.delete(f"/api/v1/devices/{d['device_id']}", headers=headers)
    assert rev.status_code == 200
    assert rev.json()["data"]["revoked_at"] is not None

    me = await client.get("/api/v1/me", headers=headers)
    assert me.status_code == 403
    assert me.json()["error"]["code"] == "DEVICE_REVOKED"

    ref = await client.post("/api/v1/auth/refresh", json={"refresh_token": d["refresh_token"]})
    assert ref.status_code == 403
    assert ref.json()["error"]["code"] == "DEVICE_REVOKED"
