"""Authentication, session rotation with reuse detection, and device lifecycle service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jarvis.config import Settings
from jarvis.database.repositories import (
    AuditLogRepository,
    DeviceRepository,
    SessionRepository,
    UserRepository,
)
from jarvis.database.session import set_rls_user
from jarvis.errors import ErrorCode, JarvisError
from jarvis.schemas import (
    AuthTokensData,
    DeviceData,
    LoginRequest,
    UpdateProfileRequest,
    UserProfileData,
    WsTicketData,
)
from jarvis.security.oidc import OIDCProvider
from jarvis.security.tokens import (
    WsTicketPayload,
    WsTicketStore,
    create_access_token,
    generate_opaque_token,
    hash_token,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def make_refresh_token(user_id: UUID) -> str:
    return f"{user_id}.{generate_opaque_token(32)}"


def extract_user_id_from_refresh_token(raw_token: str) -> UUID:
    if "." not in raw_token:
        raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid refresh token.")
    prefix, _ = raw_token.split(".", 1)
    try:
        return UUID(prefix)
    except ValueError as exc:
        raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid refresh token.") from exc


class AuthService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        oidc_provider: OIDCProvider,
        ws_ticket_store: WsTicketStore,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.oidc_provider = oidc_provider
        self.ws_ticket_store = ws_ticket_store
        self.users = UserRepository()
        self.devices = DeviceRepository()
        self.sessions = SessionRepository()
        self.audit = AuditLogRepository()

    async def login(self, req: LoginRequest) -> AuthTokensData:
        identity = await self.oidc_provider.authenticate(req)
        async with self.session_factory() as db, db.begin():
            user = await self.users.get_or_create_user(
                db,
                email=identity.email,
                display_name=identity.display_name,
                locale=identity.locale,
                default_monthly_budget=self.settings.parsed_monthly_budget,
                default_per_task_budget=self.settings.parsed_per_task_budget,
            )
            device = await self.devices.upsert_device(
                db,
                user_id=user.id,
                device_name=req.device_name,
                platform=req.platform,
                public_key=req.public_key,
            )
            family_id = uuid4()
            raw_refresh = make_refresh_token(user.id)
            expires_at = _utcnow() + timedelta(seconds=self.settings.refresh_token_ttl_seconds)
            sess = await self.sessions.create_session(
                db,
                user_id=user.id,
                device_id=device.id,
                refresh_token_hash=hash_token(raw_refresh),
                family_id=family_id,
                expires_at=expires_at,
            )
            await self.audit.append(
                db,
                user_id=user.id,
                device_id=device.id,
                action="auth.login",
                outcome="SUCCEEDED",
                metadata={"platform": req.platform, "provider": req.provider},
            )
            access = create_access_token(
                user_id=user.id,
                session_id=sess.id,
                device_id=device.id,
                settings=self.settings,
            )
            return AuthTokensData(
                access_token=access,
                refresh_token=raw_refresh,
                expires_in=self.settings.access_token_ttl_seconds,
                user_id=user.id,
                device_id=device.id,
                session_id=sess.id,
            )

    async def refresh(self, raw_refresh_token: str) -> AuthTokensData:
        user_id = extract_user_id_from_refresh_token(raw_refresh_token)
        token_digest = hash_token(raw_refresh_token)
        now = _utcnow()

        reuse_detected = False
        device_revoked = False
        expired = False
        result: AuthTokensData | None = None

        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            sess = await self.sessions.get_by_refresh_hash(db, user_id, token_digest)
            if sess is None:
                raise JarvisError(ErrorCode.AUTH_REQUIRED, "Invalid refresh token.")

            if sess.device_id is not None:
                dev = await self.devices.get_device(db, user_id, sess.device_id)
                if dev is None or dev.revoked_at is not None:
                    device_revoked = True
                    await self.sessions.revoke_session(db, user_id, sess.id)
                    await self.audit.append(
                        db,
                        user_id=user_id,
                        device_id=sess.device_id,
                        action="auth.refresh",
                        outcome="DENIED",
                        metadata={"reason": "device_revoked"},
                    )

            if not device_revoked and (
                sess.revoked_at is not None or sess.reuse_detected_at is not None
            ):
                reuse_detected = True
                await self.sessions.revoke_family_on_reuse(db, user_id, sess.family_id, sess.id)
                await self.audit.append(
                    db,
                    user_id=user_id,
                    device_id=sess.device_id,
                    action="auth.refresh_reuse",
                    outcome="DENIED",
                    metadata={"family_id": str(sess.family_id)},
                )

            if not reuse_detected and not device_revoked:
                if _ensure_utc(sess.expires_at) <= now:
                    expired = True
                    await self.sessions.revoke_session(db, user_id, sess.id)
                else:
                    sess.revoked_at = now
                    sess.last_used_at = now
                    new_refresh = make_refresh_token(user_id)
                    new_expires = now + timedelta(seconds=self.settings.refresh_token_ttl_seconds)
                    new_sess = await self.sessions.create_session(
                        db,
                        user_id=user_id,
                        device_id=sess.device_id,
                        refresh_token_hash=hash_token(new_refresh),
                        family_id=sess.family_id,
                        expires_at=new_expires,
                    )
                    await self.audit.append(
                        db,
                        user_id=user_id,
                        device_id=sess.device_id,
                        action="auth.refresh",
                        outcome="SUCCEEDED",
                        metadata={"family_id": str(sess.family_id)},
                    )
                    access = create_access_token(
                        user_id=user_id,
                        session_id=new_sess.id,
                        device_id=new_sess.device_id,
                        settings=self.settings,
                    )
                    result = AuthTokensData(
                        access_token=access,
                        refresh_token=new_refresh,
                        expires_in=self.settings.access_token_ttl_seconds,
                        user_id=user_id,
                        device_id=(
                            new_sess.device_id if new_sess.device_id is not None else uuid4()
                        ),
                        session_id=new_sess.id,
                    )

        if reuse_detected:
            raise JarvisError(
                ErrorCode.AUTH_REQUIRED,
                "Refresh token reuse detected. Session family has been revoked.",
            )
        if device_revoked:
            raise JarvisError(ErrorCode.DEVICE_REVOKED, "This device has been revoked.")
        if expired or result is None:
            raise JarvisError(ErrorCode.TOKEN_EXPIRED, "Refresh token expired. Sign in again.")
        return result

    async def validate_active_session(
        self, user_id: UUID, session_id: UUID, device_id: UUID | None
    ) -> None:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            if device_id is not None:
                dev = await self.devices.get_device(db, user_id, device_id)
                if dev is None or dev.revoked_at is not None:
                    raise JarvisError(ErrorCode.DEVICE_REVOKED, "This device has been revoked.")
            sess = await self.sessions.get_by_id(db, user_id, session_id)
            if sess is None or sess.revoked_at is not None or sess.reuse_detected_at is not None:
                raise JarvisError(ErrorCode.AUTH_REQUIRED, "Session is no longer active.")
            if _ensure_utc(sess.expires_at) <= _utcnow():
                raise JarvisError(ErrorCode.TOKEN_EXPIRED, "Session has expired.")

    async def logout(self, user_id: UUID, session_id: UUID, device_id: UUID | None) -> None:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            await self.sessions.revoke_session(db, user_id, session_id)
            await self.audit.append(
                db,
                user_id=user_id,
                device_id=device_id,
                action="auth.logout",
                outcome="SUCCEEDED",
                metadata={"session_id": str(session_id)},
            )

    async def issue_ws_ticket(
        self, user_id: UUID, session_id: UUID, device_id: UUID | None
    ) -> WsTicketData:
        await self.validate_active_session(user_id, session_id, device_id)
        ticket, expires_at = await self.ws_ticket_store.issue(
            user_id=user_id,
            session_id=session_id,
            device_id=device_id,
        )
        return WsTicketData(
            ticket=ticket,
            expires_in=self.settings.ws_ticket_ttl_seconds,
            expires_at=expires_at,
        )

    async def consume_ws_ticket(self, ticket: str) -> WsTicketPayload:
        payload = await self.ws_ticket_store.consume(ticket)
        await self.validate_active_session(payload.user_id, payload.session_id, payload.device_id)
        return payload

    async def get_profile(self, user_id: UUID) -> UserProfileData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            user = await self.users.get_by_id(db, user_id)
            if user is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "User profile not found.")
            return UserProfileData(
                id=user.id,
                email=user.email,
                display_name=user.display_name,
                locale=user.locale,
                status=user.status,
                emergency_stop_at=user.emergency_stop_at,
                created_at=user.created_at,
            )

    async def update_profile(self, user_id: UUID, req: UpdateProfileRequest) -> UserProfileData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            user = await self.users.update_profile(
                db,
                user_id,
                display_name=req.display_name,
                locale=req.locale,
            )
            if user is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "User profile not found.")
            return UserProfileData(
                id=user.id,
                email=user.email,
                display_name=user.display_name,
                locale=user.locale,
                status=user.status,
                emergency_stop_at=user.emergency_stop_at,
                created_at=user.created_at,
            )

    async def list_devices(self, user_id: UUID, *, limit: int = 50) -> list[DeviceData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            rows = await self.devices.list_devices(db, user_id, limit=limit)
            return [
                DeviceData(
                    id=d.id,
                    device_name=d.device_name,
                    platform=d.platform,
                    key_fingerprint=d.key_fingerprint,
                    last_seen_at=d.last_seen_at,
                    revoked_at=d.revoked_at,
                    created_at=d.created_at,
                )
                for d in rows
            ]

    async def get_device(self, user_id: UUID, device_id: UUID) -> DeviceData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            d = await self.devices.get_device(db, user_id, device_id)
            if d is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Device not found.")
            return DeviceData(
                id=d.id,
                device_name=d.device_name,
                platform=d.platform,
                key_fingerprint=d.key_fingerprint,
                last_seen_at=d.last_seen_at,
                revoked_at=d.revoked_at,
                created_at=d.created_at,
            )

    async def revoke_device(self, user_id: UUID, device_id: UUID) -> DeviceData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            d = await self.devices.revoke_device(db, user_id, device_id)
            if d is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Device not found.")
            await self.audit.append(
                db,
                user_id=user_id,
                device_id=d.id,
                action="device.revoked",
                outcome="SUCCEEDED",
                metadata={"device_name": d.device_name, "platform": d.platform},
            )
            return DeviceData(
                id=d.id,
                device_name=d.device_name,
                platform=d.platform,
                key_fingerprint=d.key_fingerprint,
                last_seen_at=d.last_seen_at,
                revoked_at=d.revoked_at,
                created_at=d.created_at,
            )
