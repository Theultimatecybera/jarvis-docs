"""Repository layer enforcing explicit user_id ownership on every query."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.database.models import (
    Conversation,
    Device,
    ExecutionLog,
    IdempotencyKey,
    Message,
    Session,
    UsageRecord,
    User,
    UserBudget,
    UserSettings,
)
from jarvis.database.session import set_rls_user
from jarvis.security.audit_chain import (
    GENESIS_PREV_HASH,
    AuditChainEntry,
    compute_audit_hash,
    verify_hash_chain,
)
from jarvis.security.redaction import redact_mapping


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UserRepository:
    async def get_by_id(self, session: AsyncSession, user_id: UUID) -> User | None:
        res = await session.execute(select(User).where(User.id == user_id))
        return res.scalar_one_or_none()

    async def get_by_email(self, session: AsyncSession, email: str) -> User | None:
        res = await session.execute(select(User).where(User.email == email.lower()))
        return res.scalar_one_or_none()

    async def get_or_create_user(
        self,
        session: AsyncSession,
        *,
        email: str,
        display_name: str,
        locale: str,
        default_monthly_budget: Decimal,
        default_per_task_budget: Decimal,
    ) -> User:
        norm_email = email.lower().strip()
        user = await self.get_by_email(session, norm_email)
        if user is None:
            now = _utcnow()
            user = User(
                id=uuid4(),
                email=norm_email,
                display_name=display_name,
                locale=locale,
                created_at=now,
                updated_at=now,
                status="ACTIVE",
            )
            session.add(user)
            await session.flush()
            await set_rls_user(session, user.id)
            session.add(UserSettings(user_id=user.id, updated_at=now))
            session.add(
                UserBudget(
                    user_id=user.id,
                    monthly_limit=default_monthly_budget,
                    per_task_limit=default_per_task_budget,
                    warn_at_percent=80,
                    updated_at=now,
                )
            )
            await session.flush()
        else:
            await set_rls_user(session, user.id)
        return user

    async def update_profile(
        self,
        session: AsyncSession,
        user_id: UUID,
        *,
        display_name: str | None = None,
        locale: str | None = None,
    ) -> User | None:
        user = await self.get_by_id(session, user_id)
        if user is None:
            return None
        if display_name is not None:
            user.display_name = display_name
        if locale is not None:
            user.locale = locale
        user.updated_at = _utcnow()
        await session.flush()
        return user


class DeviceRepository:
    async def upsert_device(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        device_name: str,
        platform: str,
        public_key: str | None = None,
    ) -> Device:
        res = await session.execute(
            select(Device).where(
                Device.user_id == user_id,
                Device.device_name == device_name,
                Device.platform == platform,
                Device.revoked_at.is_(None),
            )
        )
        device = res.scalar_one_or_none()
        now = _utcnow()
        if device is None:
            device = Device(
                id=uuid4(),
                user_id=user_id,
                device_name=device_name,
                platform=platform,
                public_key=public_key,
                key_fingerprint=None,
                last_seen_at=now,
                created_at=now,
            )
            session.add(device)
        else:
            device.last_seen_at = now
            if public_key is not None:
                device.public_key = public_key
        await session.flush()
        return device

    async def list_devices(
        self, session: AsyncSession, user_id: UUID, *, limit: int = 50
    ) -> list[Device]:
        res = await session.execute(
            select(Device)
            .where(Device.user_id == user_id)
            .order_by(desc(Device.created_at))
            .limit(limit)
        )
        return list(res.scalars().all())

    async def get_device(
        self, session: AsyncSession, user_id: UUID, device_id: UUID
    ) -> Device | None:
        res = await session.execute(
            select(Device).where(Device.user_id == user_id, Device.id == device_id)
        )
        return res.scalar_one_or_none()

    async def revoke_device(
        self, session: AsyncSession, user_id: UUID, device_id: UUID
    ) -> Device | None:
        device = await self.get_device(session, user_id, device_id)
        if device is None:
            return None
        now = _utcnow()
        if device.revoked_at is None:
            device.revoked_at = now
        await session.execute(
            update(Session)
            .where(
                Session.user_id == user_id,
                Session.device_id == device_id,
                Session.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await session.flush()
        return device


class SessionRepository:
    async def create_session(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        device_id: UUID | None,
        refresh_token_hash: str,
        family_id: UUID,
        expires_at: datetime,
    ) -> Session:
        now = _utcnow()
        row = Session(
            id=uuid4(),
            user_id=user_id,
            device_id=device_id,
            refresh_token_hash=refresh_token_hash,
            family_id=family_id,
            issued_at=now,
            last_used_at=now,
            expires_at=expires_at,
        )
        session.add(row)
        await session.flush()
        return row

    async def get_by_id(
        self, session: AsyncSession, user_id: UUID, session_id: UUID
    ) -> Session | None:
        res = await session.execute(
            select(Session).where(Session.user_id == user_id, Session.id == session_id)
        )
        return res.scalar_one_or_none()

    async def get_by_refresh_hash(
        self, session: AsyncSession, user_id: UUID, refresh_token_hash: str
    ) -> Session | None:
        res = await session.execute(
            select(Session).where(
                Session.user_id == user_id,
                Session.refresh_token_hash == refresh_token_hash,
            )
        )
        return res.scalar_one_or_none()

    async def revoke_session(self, session: AsyncSession, user_id: UUID, session_id: UUID) -> None:
        await session.execute(
            update(Session)
            .where(
                Session.user_id == user_id,
                Session.id == session_id,
                Session.revoked_at.is_(None),
            )
            .values(revoked_at=_utcnow())
        )

    async def revoke_family_on_reuse(
        self, session: AsyncSession, user_id: UUID, family_id: UUID, reused_session_id: UUID
    ) -> None:
        now = _utcnow()
        await session.execute(
            update(Session)
            .where(Session.user_id == user_id, Session.id == reused_session_id)
            .values(reuse_detected_at=now)
        )
        await session.execute(
            update(Session)
            .where(
                Session.user_id == user_id,
                Session.family_id == family_id,
                Session.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await session.flush()


class ConversationRepository:
    async def create(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        title: str,
        project_id: UUID | None = None,
    ) -> Conversation:
        now = _utcnow()
        row = Conversation(
            id=uuid4(),
            user_id=user_id,
            title=title,
            project_id=project_id,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.flush()
        return row

    async def list_conversations(
        self, session: AsyncSession, user_id: UUID, *, limit: int = 50
    ) -> list[Conversation]:
        res = await session.execute(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(desc(Conversation.updated_at))
            .limit(limit)
        )
        return list(res.scalars().all())

    async def get(
        self, session: AsyncSession, user_id: UUID, conversation_id: UUID
    ) -> Conversation | None:
        res = await session.execute(
            select(Conversation).where(
                Conversation.user_id == user_id,
                Conversation.id == conversation_id,
            )
        )
        return res.scalar_one_or_none()

    async def update(
        self,
        session: AsyncSession,
        user_id: UUID,
        conversation_id: UUID,
        *,
        title: str | None = None,
        archived: bool | None = None,
    ) -> Conversation | None:
        conv = await self.get(session, user_id, conversation_id)
        if conv is None:
            return None
        now = _utcnow()
        if title is not None:
            conv.title = title
        if archived is True:
            conv.archived_at = now
        elif archived is False:
            conv.archived_at = None
        conv.updated_at = now
        await session.flush()
        return conv

    async def delete(self, session: AsyncSession, user_id: UUID, conversation_id: UUID) -> bool:
        conv = await self.get(session, user_id, conversation_id)
        if conv is None:
            return False
        await session.delete(conv)
        await session.flush()
        return True

    async def touch(self, session: AsyncSession, user_id: UUID, conversation_id: UUID) -> None:
        await session.execute(
            update(Conversation)
            .where(Conversation.user_id == user_id, Conversation.id == conversation_id)
            .values(updated_at=_utcnow())
        )


class MessageRepository:
    async def create(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        conversation_id: UUID,
        role: str,
        content: str,
        language: str,
        metadata: dict[str, Any] | None = None,
    ) -> Message:
        row = Message(
            id=uuid4(),
            user_id=user_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            language=language,
            metadata_json=metadata or {},
            created_at=_utcnow(),
        )
        session.add(row)
        await session.flush()
        return row

    async def list_messages(
        self,
        session: AsyncSession,
        user_id: UUID,
        conversation_id: UUID,
        *,
        limit: int = 50,
    ) -> list[Message]:
        res = await session.execute(
            select(Message)
            .where(
                Message.user_id == user_id,
                Message.conversation_id == conversation_id,
            )
            .order_by(Message.created_at.asc())
            .limit(limit)
        )
        return list(res.scalars().all())


class SettingsRepository:
    async def get(self, session: AsyncSession, user_id: UUID) -> UserSettings | None:
        res = await session.execute(select(UserSettings).where(UserSettings.user_id == user_id))
        return res.scalar_one_or_none()

    async def update_settings(
        self, session: AsyncSession, user_id: UUID, updates: dict[str, Any]
    ) -> UserSettings | None:
        row = await self.get(session, user_id)
        if row is None:
            return None
        for k, v in updates.items():
            if v is not None and hasattr(row, k):
                setattr(row, k, v)
        row.updated_at = _utcnow()
        await session.flush()
        return row


class UsageRepository:
    async def add_record(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        provider: str,
        model: str,
        input_units: int,
        output_units: int,
        estimated_cost: Decimal,
        task_id: UUID | None = None,
    ) -> UsageRecord:
        row = UsageRecord(
            id=uuid4(),
            user_id=user_id,
            provider=provider,
            model=model,
            input_units=input_units,
            output_units=output_units,
            estimated_cost=estimated_cost,
            task_id=task_id,
            created_at=_utcnow(),
        )
        session.add(row)
        await session.flush()
        return row

    async def get_budget(self, session: AsyncSession, user_id: UUID) -> UserBudget | None:
        res = await session.execute(select(UserBudget).where(UserBudget.user_id == user_id))
        return res.scalar_one_or_none()

    async def update_budget(
        self,
        session: AsyncSession,
        user_id: UUID,
        *,
        monthly_limit: Decimal,
        per_task_limit: Decimal,
        warn_at_percent: int,
    ) -> UserBudget:
        budget = await self.get_budget(session, user_id)
        now = _utcnow()
        if budget is None:
            budget = UserBudget(
                user_id=user_id,
                monthly_limit=monthly_limit,
                per_task_limit=per_task_limit,
                warn_at_percent=warn_at_percent,
                updated_at=now,
            )
            session.add(budget)
        else:
            budget.monthly_limit = monthly_limit
            budget.per_task_limit = per_task_limit
            budget.warn_at_percent = warn_at_percent
            budget.updated_at = now
        await session.flush()
        return budget

    async def monthly_spend(self, session: AsyncSession, user_id: UUID) -> Decimal:
        now = _utcnow()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        res = await session.execute(
            select(func.coalesce(func.sum(UsageRecord.estimated_cost), 0)).where(
                UsageRecord.user_id == user_id,
                UsageRecord.created_at >= month_start,
            )
        )
        val = res.scalar_one()
        return Decimal(str(val))

    async def list_records(
        self, session: AsyncSession, user_id: UUID, *, limit: int = 50
    ) -> list[UsageRecord]:
        res = await session.execute(
            select(UsageRecord)
            .where(UsageRecord.user_id == user_id)
            .order_by(desc(UsageRecord.created_at))
            .limit(limit)
        )
        return list(res.scalars().all())


class IdempotencyRepository:
    async def get(self, session: AsyncSession, user_id: UUID, key: str) -> IdempotencyKey | None:
        res = await session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.user_id == user_id,
                IdempotencyKey.key == key,
            )
        )
        return res.scalar_one_or_none()

    async def save(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        key: str,
        request_hash: str,
        response_ref: dict[str, Any],
        ttl_days: int = 7,
    ) -> IdempotencyKey:
        now = _utcnow()
        row = IdempotencyKey(
            user_id=user_id,
            key=key,
            request_hash=request_hash,
            response_ref=response_ref,
            created_at=now,
            expires_at=now + timedelta(days=ttl_days),
        )
        session.add(row)
        await session.flush()
        return row


class AuditLogRepository:
    async def append(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        action: str,
        outcome: str,
        metadata: dict[str, Any] | None = None,
        task_id: UUID | None = None,
        step_id: UUID | None = None,
        device_id: UUID | None = None,
        tool_id: str | None = None,
    ) -> ExecutionLog:
        # Serialize per-user sequence numbers on Postgres
        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            await session.execute(select(User.id).where(User.id == user_id).with_for_update())

        prev_res = await session.execute(
            select(ExecutionLog)
            .where(ExecutionLog.user_id == user_id)
            .order_by(desc(ExecutionLog.seq))
            .limit(1)
        )
        prev = prev_res.scalar_one_or_none()
        next_seq = 1 if prev is None else int(prev.seq) + 1
        prev_hash = GENESIS_PREV_HASH if prev is None else prev.hash

        entry_id = uuid4()
        created_at = _utcnow()
        safe_metadata = redact_mapping(metadata or {}, redact_content=True)
        entry_hash = compute_audit_hash(
            prev_hash,
            entry_id=entry_id,
            user_id=user_id,
            seq=next_seq,
            task_id=task_id,
            step_id=step_id,
            device_id=device_id,
            tool_id=tool_id,
            action=action,
            outcome=outcome,
            metadata=safe_metadata,
            created_at=created_at,
        )
        row = ExecutionLog(
            id=entry_id,
            user_id=user_id,
            seq=next_seq,
            task_id=task_id,
            step_id=step_id,
            device_id=device_id,
            tool_id=tool_id,
            action=action,
            outcome=outcome,
            metadata_json=safe_metadata,
            prev_hash=prev_hash,
            hash=entry_hash,
            created_at=created_at,
        )
        session.add(row)
        await session.flush()
        return row

    async def list_logs(
        self, session: AsyncSession, user_id: UUID, *, limit: int = 50
    ) -> list[ExecutionLog]:
        res = await session.execute(
            select(ExecutionLog)
            .where(ExecutionLog.user_id == user_id)
            .order_by(desc(ExecutionLog.seq))
            .limit(limit)
        )
        return list(res.scalars().all())

    async def get_log(
        self, session: AsyncSession, user_id: UUID, log_id: UUID
    ) -> ExecutionLog | None:
        res = await session.execute(
            select(ExecutionLog).where(
                ExecutionLog.user_id == user_id,
                ExecutionLog.id == log_id,
            )
        )
        return res.scalar_one_or_none()

    async def verify_user_chain(
        self, session: AsyncSession, user_id: UUID
    ) -> tuple[bool, int | None]:
        res = await session.execute(
            select(ExecutionLog)
            .where(ExecutionLog.user_id == user_id)
            .order_by(ExecutionLog.seq.asc())
        )
        rows = list(res.scalars().all())
        entries = [
            AuditChainEntry(
                id=r.id,
                user_id=r.user_id,
                seq=r.seq,
                task_id=r.task_id,
                step_id=r.step_id,
                device_id=r.device_id,
                tool_id=r.tool_id,
                action=r.action,
                outcome=r.outcome,
                metadata_json=r.metadata_json,
                prev_hash=r.prev_hash,
                hash=r.hash,
                created_at=r.created_at,
            )
            for r in rows
        ]
        return verify_hash_chain(entries)
