"""Live /ws/v1/bridge connection registry, device Ed25519 auth, and nonce replay guard."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import WebSocket
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jarvis.config import Settings
from jarvis.database.models import Device
from jarvis.database.session import set_rls_user
from jarvis.errors import ErrorCode, JarvisError
from jarvis.security.envelopes import verify_raw_signature


@dataclass
class BridgeSession:
    user_id: UUID
    device_id: UUID
    public_key: str
    websocket: WebSocket
    connected_at: datetime
    installed_apps: list[dict[str, Any]] = field(default_factory=list)


class BridgeHub:
    """In-memory per-instance live bridge connection manager with replay protection."""

    def __init__(self, *, settings: Settings, redis: Redis | None = None) -> None:
        self._settings = settings
        self._redis = redis
        self._connections: dict[UUID, BridgeSession] = {}
        self._seen_nonces: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def _check_and_record_nonce(self, scope: str, nonce: str) -> bool:
        if not nonce or len(nonce) < 8 or len(nonce) > 128:
            return False
        ttl = max(60, self._settings.envelope_clock_skew_seconds * 4)
        key = f"bridge_nonce:{scope}:{nonce}"
        if self._redis is not None:
            try:
                created = await self._redis.set(key, "1", ex=ttl, nx=True)
                return bool(created)
            except RedisError:
                pass
        now = time.monotonic()
        expired = [k for k, exp in self._seen_nonces.items() if exp <= now]
        for k in expired:
            del self._seen_nonces[k]
        if key in self._seen_nonces:
            return False
        self._seen_nonces[key] = now + ttl
        return True

    async def authenticate_handshake(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        user_id_raw: str,
        device_id_raw: str,
        timestamp_raw: str,
        nonce: str,
        signature_b64: str,
    ) -> tuple[UUID, UUID, str]:
        """Verify bridge device Ed25519 identity without accepting any user OAuth tokens."""
        try:
            user_id = UUID(user_id_raw.strip())
            device_id = UUID(device_id_raw.strip())
            ts_int = int(timestamp_raw.strip())
        except (ValueError, TypeError) as exc:
            raise JarvisError(
                ErrorCode.AUTH_REQUIRED, "Invalid bridge device auth headers."
            ) from exc

        now_ts = int(datetime.now(UTC).timestamp())
        if abs(now_ts - ts_int) > self._settings.envelope_clock_skew_seconds:
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "Bridge auth timestamp outside skew window.")

        if not await self._check_and_record_nonce(f"auth:{device_id}", nonce):
            raise JarvisError(ErrorCode.REPLAY_DETECTED, "Replayed bridge auth nonce.")

        async with session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            dev = (
                await db.execute(
                    select(Device).where(Device.user_id == user_id, Device.id == device_id)
                )
            ).scalar_one_or_none()
            if dev is None or dev.revoked_at is not None or not dev.public_key:
                raise JarvisError(
                    ErrorCode.DEVICE_REVOKED,
                    "Bridge device unknown, unpaired, or revoked.",
                )
            public_key = dev.public_key
            dev.last_seen_at = datetime.now(UTC)

        canonical_auth = f"bridge-auth:{user_id}:{device_id}:{ts_int}:{nonce}".encode()
        if not verify_raw_signature(canonical_auth, signature_b64, public_key):
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid bridge device signature.")

        return user_id, device_id, public_key

    async def register(
        self,
        *,
        user_id: UUID,
        device_id: UUID,
        public_key: str,
        websocket: WebSocket,
    ) -> BridgeSession:
        session = BridgeSession(
            user_id=user_id,
            device_id=device_id,
            public_key=public_key,
            websocket=websocket,
            connected_at=datetime.now(UTC),
        )
        async with self._lock:
            self._connections[device_id] = session
        return session

    async def unregister(self, device_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            existing = self._connections.get(device_id)
            if existing is not None and existing.websocket is websocket:
                del self._connections[device_id]

    def is_online(self, device_id: UUID) -> bool:
        return device_id in self._connections

    def online_device_ids_for_user(self, user_id: UUID) -> list[UUID]:
        return [did for did, sess in self._connections.items() if sess.user_id == user_id]

    def get_session(self, device_id: UUID) -> BridgeSession | None:
        return self._connections.get(device_id)

    async def send_frame(self, device_id: UUID, payload: dict[str, Any]) -> bool:
        sess = self._connections.get(device_id)
        if sess is None:
            return False
        try:
            await sess.websocket.send_json(payload)
            return True
        except Exception:
            await self.unregister(device_id, sess.websocket)
            return False

    async def broadcast_estop_to_user(self, user_id: UUID, *, active: bool) -> int:
        sent = 0
        for did in list(self.online_device_ids_for_user(user_id)):
            ok = await self.send_frame(
                did,
                {
                    "v": 1,
                    "type": "bridge.estop",
                    "active": active,
                    "timestamp": datetime.now(UTC).isoformat(),
                },
            )
            if ok:
                sent += 1
        return sent
