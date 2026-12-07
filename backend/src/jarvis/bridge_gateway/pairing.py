"""One-time pairing token creation and Ed25519 device key confirmation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jarvis.database.models import Device, DevicePairing
from jarvis.database.repositories import AuditLogRepository
from jarvis.database.session import set_rls_user
from jarvis.errors import ErrorCode, JarvisError
from jarvis.security.envelopes import ServerKeyset, validate_ed25519_public_key
from jarvis.security.tokens import generate_opaque_token, hash_token

PAIRING_TTL_SECONDS = 300


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def extract_user_id_from_pairing_token(raw_token: str) -> UUID:
    if "." not in raw_token:
        raise JarvisError(ErrorCode.VALIDATION_ERROR, "Invalid pairing token format.")
    prefix, _ = raw_token.split(".", 1)
    try:
        return UUID(prefix)
    except ValueError as exc:
        raise JarvisError(ErrorCode.VALIDATION_ERROR, "Invalid pairing token.") from exc


class PairingService:
    """Manages short-lived one-time pairing tokens and Ed25519 device registration."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        server_keyset: ServerKeyset,
    ) -> None:
        self._session_factory = session_factory
        self._server_keyset = server_keyset
        self._audit = AuditLogRepository()

    async def create_pairing(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        device_name: str,
        platform: str,
    ) -> tuple[str, int, datetime]:
        raw_token = f"{user_id}.{generate_opaque_token(32)}"
        token_hash = hash_token(raw_token)
        now = _utcnow()
        expires_at = now + timedelta(seconds=PAIRING_TTL_SECONDS)

        async with self._session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = DevicePairing(
                id=uuid4(),
                user_id=user_id,
                token_hash=token_hash,
                expires_at=expires_at,
                used_at=None,
                created_by_session_id=session_id,
                device_id=None,
            )
            db.add(row)
            await self._audit.append(
                db,
                user_id=user_id,
                action="device.pair.created",
                outcome="SUCCEEDED",
                metadata={"device_name": device_name, "platform": platform},
            )
        return raw_token, PAIRING_TTL_SECONDS, expires_at

    async def confirm_pairing(
        self,
        *,
        pairing_token: str,
        public_key_b64: str,
        device_name: str = "Windows Desktop Bridge",
        platform: str = "windows",
    ) -> dict[str, object]:
        user_id = extract_user_id_from_pairing_token(pairing_token)
        norm_pub_b64, key_fp = validate_ed25519_public_key(public_key_b64)
        token_hash = hash_token(pairing_token)
        now = _utcnow()

        async with self._session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            pairing = (
                await db.execute(
                    select(DevicePairing).where(
                        DevicePairing.user_id == user_id,
                        DevicePairing.token_hash == token_hash,
                    )
                )
            ).scalar_one_or_none()
            if pairing is None or pairing.used_at is not None:
                raise JarvisError(
                    ErrorCode.CONFLICT,
                    "Pairing token is invalid or has already been consumed.",
                )
            if _ensure_utc(pairing.expires_at) <= now:
                raise JarvisError(ErrorCode.AUTH_REQUIRED, "Pairing token has expired.")

            resolved_name = device_name.strip() or "Windows Desktop Bridge"
            resolved_platform = platform or "windows"
            device = Device(
                id=uuid4(),
                user_id=user_id,
                device_name=resolved_name,
                platform=resolved_platform,
                public_key=norm_pub_b64,
                key_fingerprint=key_fp,
                last_seen_at=now,
                revoked_at=None,
                created_at=now,
            )
            db.add(device)
            await db.flush()

            cas = await db.execute(
                update(DevicePairing)
                .where(
                    DevicePairing.id == pairing.id,
                    DevicePairing.user_id == user_id,
                    DevicePairing.used_at.is_(None),
                )
                .values(used_at=now, device_id=device.id)
            )
            if (cas.rowcount or 0) != 1:
                raise JarvisError(ErrorCode.CONFLICT, "Pairing token already consumed.")
            await self._audit.append(
                db,
                user_id=user_id,
                device_id=device.id,
                action="device.pair.confirmed",
                outcome="SUCCEEDED",
                metadata={
                    "device_name": resolved_name,
                    "platform": resolved_platform,
                    "key_fingerprint": key_fp,
                },
            )

        return {
            "device_id": device.id,
            "user_id": user_id,
            "device_name": resolved_name,
            "platform": resolved_platform,
            "key_fingerprint": key_fp,
            "server_key_id": self._server_keyset.key_id,
            "server_public_key": self._server_keyset.public_key_b64,
            "bridge_ws_path": "/ws/v1/bridge",
        }
