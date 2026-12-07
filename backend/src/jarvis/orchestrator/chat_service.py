"""Conversation, message persistence, idempotency, budget, usage, and WS replay service."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal
from uuid import UUID, uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

if TYPE_CHECKING:
    from fastapi import WebSocket

from jarvis.ai.providers.base import AIProvider, ChatMessage
from jarvis.config import Settings
from jarvis.database.models import Conversation, Message
from jarvis.database.repositories import (
    AuditLogRepository,
    ConversationRepository,
    IdempotencyRepository,
    MessageRepository,
    SettingsRepository,
    UsageRepository,
)
from jarvis.database.session import set_rls_user
from jarvis.errors import ErrorCode, JarvisError
from jarvis.monitoring.otel import get_tracer
from jarvis.orchestrator.language import detect_language
from jarvis.permissions.budget import BudgetService
from jarvis.schemas import (
    ActivityLogData,
    BudgetData,
    ConversationCreateRequest,
    ConversationData,
    ConversationUpdateRequest,
    MessageCreateRequest,
    MessageData,
    MessageExchangeData,
    UpdateBudgetRequest,
    UpdateUserSettingsRequest,
    UsageRecordData,
    UsageSummaryData,
    UserSettingsData,
    WsServerEvent,
)

_tracer = get_tracer("jarvis.orchestrator")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _hash_request(req: MessageCreateRequest) -> str:
    canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _to_conv_data(row: Conversation) -> ConversationData:
    return ConversationData(
        id=row.id,
        title=row.title,
        project_id=row.project_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
    )


def _to_msg_data(row: Message) -> MessageData:
    role_val: Literal["user", "assistant", "tool"] = (
        row.role if row.role in {"user", "assistant", "tool"} else "assistant"  # type: ignore[assignment]
    )
    return MessageData(
        id=row.id,
        conversation_id=row.conversation_id,
        role=role_val,
        content=row.content,
        language=row.language,
        metadata=row.metadata_json,
        created_at=row.created_at,
    )


class WsEventBuffer:
    """Bounded per-user WS event history for last_event_id/last_id replay (S-24)."""

    def __init__(self, *, max_events_per_user: int = 200, redis: Redis | None = None) -> None:
        self._max = max_events_per_user
        self._redis = redis
        self._local: dict[UUID, deque[WsServerEvent]] = defaultdict(lambda: deque(maxlen=self._max))
        self._sockets: dict[UUID, set[WebSocket]] = defaultdict(set)

    def register_socket(self, user_id: UUID, ws: WebSocket) -> None:
        self._sockets[user_id].add(ws)

    def unregister_socket(self, user_id: UUID, ws: WebSocket) -> None:
        conns = self._sockets.get(user_id)
        if conns is not None:
            conns.discard(ws)

    async def publish(self, user_id: UUID, event: WsServerEvent) -> None:
        await self.record(user_id, event)
        stale: list[WebSocket] = []
        for ws in list(self._sockets.get(user_id, ())):
            try:
                await ws.send_json(event.model_dump(mode="json"))
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.unregister_socket(user_id, ws)

    async def record(self, user_id: UUID, event: WsServerEvent) -> None:
        self._local[user_id].append(event)
        if self._redis is not None:
            key = f"jarvis:wsevents:{user_id}"
            try:
                await self._redis.rpush(key, event.model_dump_json())
                await self._redis.ltrim(key, -self._max, -1)
                await self._redis.expire(key, 3600)
            except RedisError:
                pass

    async def events_after(self, user_id: UUID, last_event_id: str | None) -> list[WsServerEvent]:
        if not last_event_id:
            return []

        events: list[WsServerEvent] = []
        if self._redis is not None:
            key = f"jarvis:wsevents:{user_id}"
            try:
                raw_items = await self._redis.lrange(key, 0, -1)
                if raw_items:
                    events = [WsServerEvent.model_validate_json(item) for item in raw_items]
            except RedisError:
                events = []

        if not events:
            events = list(self._local.get(user_id, ()))

        for idx, ev in enumerate(events):
            if ev.event_id == last_event_id:
                return events[idx + 1 :]
        return []


class ChatService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        ai_provider: AIProvider,
        event_buffer: WsEventBuffer,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.ai_provider = ai_provider
        self.event_buffer = event_buffer
        self.convs = ConversationRepository()
        self.msgs = MessageRepository()
        self.settings_repo = SettingsRepository()
        self.usage_repo = UsageRepository()
        self.idempotency = IdempotencyRepository()
        self.budget_service = BudgetService(self.usage_repo)
        self.audit = AuditLogRepository()

    async def create_conversation(
        self, user_id: UUID, req: ConversationCreateRequest
    ) -> ConversationData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = await self.convs.create(
                db, user_id=user_id, title=req.title, project_id=req.project_id
            )
            return _to_conv_data(row)

    async def list_conversations(self, user_id: UUID, *, limit: int = 50) -> list[ConversationData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            rows = await self.convs.list_conversations(db, user_id, limit=limit)
            return [_to_conv_data(r) for r in rows]

    async def get_conversation(self, user_id: UUID, conversation_id: UUID) -> ConversationData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = await self.convs.get(db, user_id, conversation_id)
            if row is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Conversation not found.")
            return _to_conv_data(row)

    async def update_conversation(
        self, user_id: UUID, conversation_id: UUID, req: ConversationUpdateRequest
    ) -> ConversationData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = await self.convs.update(
                db, user_id, conversation_id, title=req.title, archived=req.archived
            )
            if row is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Conversation not found.")
            return _to_conv_data(row)

    async def delete_conversation(self, user_id: UUID, conversation_id: UUID) -> None:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            deleted = await self.convs.delete(db, user_id, conversation_id)
            if not deleted:
                raise JarvisError(ErrorCode.NOT_FOUND, "Conversation not found.")

    async def list_messages(
        self, user_id: UUID, conversation_id: UUID, *, limit: int = 50
    ) -> list[MessageData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            conv = await self.convs.get(db, user_id, conversation_id)
            if conv is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Conversation not found.")
            rows = await self.msgs.list_messages(db, user_id, conversation_id, limit=limit)
            return [_to_msg_data(r) for r in rows]

    async def send_message_rest(
        self,
        *,
        user_id: UUID,
        conversation_id: UUID,
        idempotency_key: str,
        req: MessageCreateRequest,
    ) -> MessageExchangeData:
        with _tracer.start_as_current_span("chat.send_message_rest") as span:
            span.set_attribute("jarvis.user_id", str(user_id))
            span.set_attribute("jarvis.conversation_id", str(conversation_id))
            req_hash = _hash_request(req)

            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                existing = await self.idempotency.get(db, user_id, idempotency_key)
                if existing is not None:
                    if existing.request_hash != req_hash:
                        raise JarvisError(
                            ErrorCode.IDEMPOTENCY_CONFLICT,
                            "Idempotency-Key already used with a different request payload.",
                        )
                    return MessageExchangeData.model_validate(existing.response_ref)

                conv = await self.convs.get(db, user_id, conversation_id)
                if conv is None:
                    raise JarvisError(ErrorCode.NOT_FOUND, "Conversation not found.")

                await self.budget_service.check_within_monthly_budget(
                    db,
                    user_id,
                    default_monthly_limit=self.settings.parsed_monthly_budget,
                )

                user_lang = (
                    detect_language(req.content)
                    if req.language_hint == "auto"
                    else req.language_hint
                )
                user_settings = await self.settings_repo.get(db, user_id)
                preferred = (
                    req.language_hint
                    if req.language_hint != "auto"
                    else (user_settings.preferred_language if user_settings else "auto")
                )

                user_msg = await self.msgs.create(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    role="user",
                    content=req.content,
                    language=user_lang,
                    metadata={
                        "client_message_id": str(req.client_message_id),
                        "input_mode": req.input_mode,
                    },
                )
                history = await self.msgs.list_messages(db, user_id, conversation_id, limit=20)
                chat_turns = [
                    ChatMessage(
                        role="assistant" if m.role == "assistant" else "user",
                        content=m.content,
                    )
                    for m in history
                ]

            completion = await self.ai_provider.complete_chat(
                chat_turns, preferred_language=preferred
            )
            assistant_lang = detect_language(completion.content)

            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                assistant_msg = await self.msgs.create(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    role="assistant",
                    content=completion.content,
                    language=assistant_lang,
                    metadata={"provider": completion.provider, "model": completion.model},
                )
                usage_row = await self.usage_repo.add_record(
                    db,
                    user_id=user_id,
                    provider=completion.provider,
                    model=completion.model,
                    input_units=completion.input_units,
                    output_units=completion.output_units,
                    estimated_cost=completion.estimated_cost,
                )
                await self.convs.touch(db, user_id, conversation_id)
                await self.audit.append(
                    db,
                    user_id=user_id,
                    action="chat.message",
                    outcome="SUCCEEDED",
                    metadata={
                        "conversation_id": str(conversation_id),
                        "provider": completion.provider,
                        "model": completion.model,
                    },
                )

                exchange = MessageExchangeData(
                    user_message=_to_msg_data(user_msg),
                    assistant_message=_to_msg_data(assistant_msg),
                    usage={
                        "usage_record_id": str(usage_row.id),
                        "provider": completion.provider,
                        "model": completion.model,
                        "input_units": completion.input_units,
                        "output_units": completion.output_units,
                        "estimated_cost": str(completion.estimated_cost),
                    },
                )
                await self.idempotency.save(
                    db,
                    user_id=user_id,
                    key=idempotency_key,
                    request_hash=req_hash,
                    response_ref=exchange.model_dump(mode="json"),
                )
                return exchange

    async def stream_message_ws(
        self,
        *,
        user_id: UUID,
        conversation_id: UUID,
        req: MessageCreateRequest,
        seq_counter: list[int],
    ) -> AsyncIterator[WsServerEvent]:
        """Persist user turn, stream message.delta events from AIProvider, and record usage."""
        with _tracer.start_as_current_span("chat.stream_message_ws") as span:
            span.set_attribute("jarvis.user_id", str(user_id))
            span.set_attribute("jarvis.conversation_id", str(conversation_id))

            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                conv = await self.convs.get(db, user_id, conversation_id)
                if conv is None:
                    raise JarvisError(ErrorCode.NOT_FOUND, "Conversation not found.")
                await self.budget_service.check_within_monthly_budget(
                    db,
                    user_id,
                    default_monthly_limit=self.settings.parsed_monthly_budget,
                )
                user_lang = (
                    detect_language(req.content)
                    if req.language_hint == "auto"
                    else req.language_hint
                )
                user_settings = await self.settings_repo.get(db, user_id)
                preferred = (
                    req.language_hint
                    if req.language_hint != "auto"
                    else (user_settings.preferred_language if user_settings else "auto")
                )
                await self.msgs.create(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    role="user",
                    content=req.content,
                    language=user_lang,
                    metadata={
                        "client_message_id": str(req.client_message_id),
                        "input_mode": req.input_mode,
                    },
                )
                history = await self.msgs.list_messages(db, user_id, conversation_id, limit=20)
                chat_turns = [
                    ChatMessage(
                        role="assistant" if m.role == "assistant" else "user",
                        content=m.content,
                    )
                    for m in history
                ]

            assistant_msg_id = uuid4()
            parts: list[str] = []
            in_units = 0
            out_units = 0
            cost = Decimal("0")

            async for chunk in self.ai_provider.stream_chat(
                chat_turns, preferred_language=preferred
            ):
                if chunk.delta:
                    parts.append(chunk.delta)
                if chunk.done:
                    in_units = chunk.input_units
                    out_units = chunk.output_units
                    cost = chunk.estimated_cost
                seq_counter[0] += 1
                ev = WsServerEvent(
                    type="message.delta",
                    event_id=f"evt_{uuid4().hex}",
                    seq=seq_counter[0],
                    timestamp=_utcnow(),
                    conversation_id=conversation_id,
                    payload={
                        "message_id": str(assistant_msg_id),
                        "delta": chunk.delta,
                        "done": chunk.done,
                        "language": detect_language("".join(parts)) if chunk.done else user_lang,
                    },
                )
                await self.event_buffer.record(user_id, ev)
                yield ev

            full_reply = "".join(parts)
            async with self.session_factory() as db, db.begin():
                await set_rls_user(db, user_id)
                row = Message(
                    id=assistant_msg_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    role="assistant",
                    content=full_reply,
                    language=detect_language(full_reply),
                    metadata_json={
                        "provider": self.ai_provider.provider_name,
                        "model": self.ai_provider.model_name,
                    },
                    created_at=_utcnow(),
                )
                db.add(row)
                await self.usage_repo.add_record(
                    db,
                    user_id=user_id,
                    provider=self.ai_provider.provider_name,
                    model=self.ai_provider.model_name,
                    input_units=in_units,
                    output_units=out_units,
                    estimated_cost=cost,
                )
                await self.convs.touch(db, user_id, conversation_id)
                await self.audit.append(
                    db,
                    user_id=user_id,
                    action="chat.stream",
                    outcome="SUCCEEDED",
                    metadata={
                        "conversation_id": str(conversation_id),
                        "provider": self.ai_provider.provider_name,
                        "model": self.ai_provider.model_name,
                    },
                )

    async def get_settings(self, user_id: UUID) -> UserSettingsData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = await self.settings_repo.get(db, user_id)
            if row is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Settings not found.")
            lang_val: Literal["auto", "hi", "en", "hi-Latn"] = (
                row.preferred_language
                if row.preferred_language in {"auto", "hi", "en", "hi-Latn"}
                else "auto"  # type: ignore[assignment]
            )
            return UserSettingsData(
                preferred_language=lang_val,
                memory_capture_enabled=row.memory_capture_enabled,
                proactive_notifications_enabled=row.proactive_notifications_enabled,
                audio_retention_enabled=row.audio_retention_enabled,
                audio_retention_days=row.audio_retention_days,
                log_retention_days=row.log_retention_days,
                wake_word_enabled=row.wake_word_enabled,
                updated_at=row.updated_at,
            )

    async def update_settings(
        self, user_id: UUID, req: UpdateUserSettingsRequest
    ) -> UserSettingsData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            row = await self.settings_repo.update_settings(
                db, user_id, req.model_dump(exclude_none=True)
            )
            if row is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Settings not found.")
            lang_val: Literal["auto", "hi", "en", "hi-Latn"] = (
                row.preferred_language
                if row.preferred_language in {"auto", "hi", "en", "hi-Latn"}
                else "auto"  # type: ignore[assignment]
            )
            return UserSettingsData(
                preferred_language=lang_val,
                memory_capture_enabled=row.memory_capture_enabled,
                proactive_notifications_enabled=row.proactive_notifications_enabled,
                audio_retention_enabled=row.audio_retention_enabled,
                audio_retention_days=row.audio_retention_days,
                log_retention_days=row.log_retention_days,
                wake_word_enabled=row.wake_word_enabled,
                updated_at=row.updated_at,
            )

    async def get_usage_summary(self, user_id: UUID) -> UsageSummaryData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            budget = await self.usage_repo.get_budget(db, user_id)
            monthly_limit = budget.monthly_limit if budget else self.settings.parsed_monthly_budget
            per_task_limit = (
                budget.per_task_limit if budget else self.settings.parsed_per_task_budget
            )
            warn_at = budget.warn_at_percent if budget else 80
            spent = await self.usage_repo.monthly_spend(db, user_id)
            records = await self.usage_repo.list_records(db, user_id, limit=50)
            pct = float((spent / monthly_limit) * Decimal("100")) if monthly_limit > 0 else 100.0
            return UsageSummaryData(
                total_cost=spent,
                monthly_limit=monthly_limit,
                per_task_limit=per_task_limit,
                warn_at_percent=warn_at,
                percent_used=round(pct, 2),
                warning_triggered=pct >= warn_at,
                items=[
                    UsageRecordData(
                        id=r.id,
                        provider=r.provider,
                        model=r.model,
                        input_units=r.input_units,
                        output_units=r.output_units,
                        estimated_cost=r.estimated_cost,
                        task_id=r.task_id,
                        created_at=r.created_at,
                    )
                    for r in records
                ],
            )

    async def get_budget(self, user_id: UUID) -> BudgetData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            budget = await self.usage_repo.get_budget(db, user_id)
            if budget is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Budget record not found.")
            return BudgetData(
                monthly_limit=budget.monthly_limit,
                per_task_limit=budget.per_task_limit,
                warn_at_percent=budget.warn_at_percent,
                updated_at=budget.updated_at,
            )

    async def update_budget(self, user_id: UUID, req: UpdateBudgetRequest) -> BudgetData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            budget = await self.usage_repo.update_budget(
                db,
                user_id,
                monthly_limit=req.monthly_limit,
                per_task_limit=req.per_task_limit,
                warn_at_percent=req.warn_at_percent,
            )
            return BudgetData(
                monthly_limit=budget.monthly_limit,
                per_task_limit=budget.per_task_limit,
                warn_at_percent=budget.warn_at_percent,
                updated_at=budget.updated_at,
            )

    async def list_activity(self, user_id: UUID, *, limit: int = 50) -> list[ActivityLogData]:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            rows = await self.audit.list_logs(db, user_id, limit=limit)
            return [
                ActivityLogData(
                    id=r.id,
                    seq=r.seq,
                    task_id=r.task_id,
                    step_id=r.step_id,
                    device_id=r.device_id,
                    tool_id=r.tool_id,
                    action=r.action,
                    outcome=r.outcome,
                    metadata=r.metadata_json,
                    created_at=r.created_at,
                )
                for r in rows
            ]

    async def get_activity(self, user_id: UUID, log_id: UUID) -> ActivityLogData:
        async with self.session_factory() as db, db.begin():
            await set_rls_user(db, user_id)
            r = await self.audit.get_log(db, user_id, log_id)
            if r is None:
                raise JarvisError(ErrorCode.NOT_FOUND, "Activity record not found.")
            return ActivityLogData(
                id=r.id,
                seq=r.seq,
                task_id=r.task_id,
                step_id=r.step_id,
                device_id=r.device_id,
                tool_id=r.tool_id,
                action=r.action,
                outcome=r.outcome,
                metadata=r.metadata_json,
                created_at=r.created_at,
            )
