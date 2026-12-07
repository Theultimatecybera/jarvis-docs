"""Short-lived JWT access tokens, opaque rotating refresh tokens, and single-use WS tickets."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from jarvis.config import Settings
from jarvis.errors import ErrorCode, JarvisError


@dataclass(frozen=True)
class AccessClaims:
    user_id: UUID
    session_id: UUID
    device_id: UUID | None
    jti: str


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a high-entropy URL-safe opaque token."""
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    """Hash a refresh token or pairing token using SHA-256."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: UUID,
    session_id: UUID,
    device_id: UUID | None,
    settings: Settings,
) -> str:
    """Create a short-lived signed JWT access token (10-15 min)."""
    now = datetime.now(UTC)
    exp = now + timedelta(seconds=settings.access_token_ttl_seconds)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "sid": str(session_id),
        "did": str(device_id) if device_id else None,
        "jti": str(uuid4()),
        "iss": settings.auth_issuer,
        "aud": settings.auth_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return str(jwt.encode(payload, settings.resolve_jwt_secret(), algorithm="HS256"))


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    """Verify and decode a short-lived JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.resolve_jwt_secret(),
            algorithms=["HS256"],
            audience=settings.auth_audience,
            issuer=settings.auth_issuer,
        )
    except ExpiredSignatureError as exc:
        raise JarvisError(ErrorCode.TOKEN_EXPIRED, "Access token expired. Please refresh.") from exc
    except InvalidTokenError as exc:
        raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid authentication credentials.") from exc

    try:
        user_id = UUID(str(payload["sub"]))
        session_id = UUID(str(payload["sid"]))
        raw_did = payload.get("did")
        device_id = UUID(str(raw_did)) if raw_did else None
        jti = str(payload["jti"])
    except (KeyError, ValueError, TypeError) as exc:
        raise JarvisError(ErrorCode.AUTH_REQUIRED, "Malformed authentication token.") from exc

    return AccessClaims(user_id=user_id, session_id=session_id, device_id=device_id, jti=jti)


@dataclass(frozen=True)
class WsTicketPayload:
    user_id: UUID
    session_id: UUID
    device_id: UUID | None
    expires_at: datetime


class WsTicketStore:
    """Single-use 30-second WebSocket ticket store (Redis primary, memory fallback)."""

    def __init__(self, *, ttl_seconds: int = 30, redis: Redis | None = None) -> None:
        self.ttl_seconds = ttl_seconds
        self._redis = redis
        self._local: dict[str, tuple[WsTicketPayload, float]] = {}

    async def issue(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        device_id: UUID | None,
    ) -> tuple[str, datetime]:
        ticket = generate_opaque_token(24)
        expires_at = datetime.now(UTC) + timedelta(seconds=self.ttl_seconds)
        payload = WsTicketPayload(
            user_id=user_id,
            session_id=session_id,
            device_id=device_id,
            expires_at=expires_at,
        )
        serialized = json.dumps(
            {
                "user_id": str(user_id),
                "session_id": str(session_id),
                "device_id": str(device_id) if device_id else None,
                "expires_at": expires_at.isoformat(),
            }
        )
        stored_in_redis = False
        if self._redis is not None:
            try:
                await self._redis.setex(f"jarvis:wsticket:{ticket}", self.ttl_seconds, serialized)
                stored_in_redis = True
            except RedisError:
                stored_in_redis = False
        if not stored_in_redis:
            self._local[ticket] = (payload, time.monotonic() + self.ttl_seconds)
        return ticket, expires_at

    async def consume(self, ticket: str) -> WsTicketPayload:
        if not ticket:
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "WebSocket ticket is required.")

        if self._redis is not None:
            key = f"jarvis:wsticket:{ticket}"
            try:
                raw = await self._redis.getdel(key)
                if raw is not None:
                    data = json.loads(raw)
                    return WsTicketPayload(
                        user_id=UUID(data["user_id"]),
                        session_id=UUID(data["session_id"]),
                        device_id=UUID(data["device_id"]) if data.get("device_id") else None,
                        expires_at=datetime.fromisoformat(data["expires_at"]),
                    )
            except RedisError:
                pass

        entry = self._local.pop(ticket, None)
        if entry is None:
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid or already used WebSocket ticket.")
        payload, deadline = entry
        if time.monotonic() > deadline:
            raise JarvisError(ErrorCode.TOKEN_EXPIRED, "WebSocket ticket has expired.")
        return payload
