"""Shared API request/response schemas matching docs/API_SPECIFICATION.md."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from jarvis.errors import ErrorCode


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str
    retryable: bool


class ApiResponse[T](BaseModel):
    """Standard JSON response envelope from API_SPECIFICATION.md section 11."""

    request_id: str
    data: T | None = None
    error: ErrorBody | None = None


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "mock"
    authorization_code: str | None = None
    email: str | None = None
    display_name: str | None = None
    device_name: str = Field(default="Desktop Shell", min_length=1, max_length=120)
    platform: Literal["windows", "android", "web"] = "windows"
    public_key: str | None = None


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(min_length=16)


class AuthTokensData(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105
    expires_in: int
    user_id: UUID
    device_id: UUID
    session_id: UUID


class WsTicketData(BaseModel):
    ticket: str
    expires_in: int
    expires_at: datetime


class UserProfileData(BaseModel):
    id: UUID
    email: str
    display_name: str
    locale: str
    status: str
    emergency_stop_at: datetime | None
    created_at: datetime


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    locale: str | None = Field(default=None, min_length=2, max_length=32)


class DeviceData(BaseModel):
    id: UUID
    device_name: str
    platform: str
    key_fingerprint: str | None
    last_seen_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class DeviceListData(BaseModel):
    items: list[DeviceData]
    next_cursor: str | None = None


class ConversationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="New conversation", min_length=1, max_length=200)
    project_id: UUID | None = None


class ConversationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    archived: bool | None = None


class ConversationData(BaseModel):
    id: UUID
    title: str
    project_id: UUID | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class ConversationListData(BaseModel):
    items: list[ConversationData]
    next_cursor: str | None = None


class MessageCreateRequest(BaseModel):
    """Exact message request contract from API_SPECIFICATION.md section 2."""

    model_config = ConfigDict(extra="forbid")

    client_message_id: UUID
    content: str = Field(min_length=1, max_length=16000)
    input_mode: Literal["text", "voice"] = "text"
    language_hint: Literal["auto", "hi", "en", "hi-Latn"] = "auto"


class MessageData(BaseModel):
    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant", "tool"]
    content: str
    language: str
    metadata: dict[str, Any]
    created_at: datetime


class MessageExchangeData(BaseModel):
    user_message: MessageData
    assistant_message: MessageData
    usage: dict[str, Any]


class MessageListData(BaseModel):
    items: list[MessageData]
    next_cursor: str | None = None


class UserSettingsData(BaseModel):
    preferred_language: Literal["auto", "hi", "en", "hi-Latn"]
    memory_capture_enabled: bool
    proactive_notifications_enabled: bool
    audio_retention_enabled: bool
    audio_retention_days: int
    log_retention_days: int
    wake_word_enabled: bool
    updated_at: datetime


class UpdateUserSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_language: Literal["auto", "hi", "en", "hi-Latn"] | None = None
    memory_capture_enabled: bool | None = None
    proactive_notifications_enabled: bool | None = None
    audio_retention_enabled: bool | None = None
    audio_retention_days: int | None = Field(default=None, ge=0, le=30)
    log_retention_days: int | None = Field(default=None, ge=1, le=3650)
    wake_word_enabled: bool | None = None


class UsageRecordData(BaseModel):
    id: UUID
    provider: str
    model: str
    input_units: int
    output_units: int
    estimated_cost: Decimal
    task_id: UUID | None
    created_at: datetime


class UsageSummaryData(BaseModel):
    total_cost: Decimal
    monthly_limit: Decimal
    per_task_limit: Decimal
    warn_at_percent: int
    percent_used: float
    warning_triggered: bool
    items: list[UsageRecordData]


class BudgetData(BaseModel):
    monthly_limit: Decimal
    per_task_limit: Decimal
    warn_at_percent: int
    updated_at: datetime


class UpdateBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_limit: Decimal = Field(gt=0)
    per_task_limit: Decimal = Field(gt=0)
    warn_at_percent: int = Field(default=80, ge=1, le=100)


class ActivityLogData(BaseModel):
    id: UUID
    seq: int
    task_id: UUID | None
    step_id: UUID | None
    device_id: UUID | None
    tool_id: str | None
    action: str
    outcome: str
    metadata: dict[str, Any]
    created_at: datetime


class ActivityListData(BaseModel):
    items: list[ActivityLogData]
    next_cursor: str | None = None


class WsClientMessage(BaseModel):
    """WebSocket client event from API_SPECIFICATION.md section 10."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["message.create", "task.cancel", "voice.activity", "session.ping"]
    event_id: str | None = None
    conversation_id: UUID | None = None
    task_id: UUID | None = None
    last_event_id: str | None = None
    last_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class WsServerEvent(BaseModel):
    """WebSocket server event from API_SPECIFICATION.md section 10."""

    type: Literal[
        "message.delta",
        "task.updated",
        "approval.required",
        "approval.decided",
        "tool.progress",
        "voice.transcript",
        "device.status",
        "emergency_stop.changed",
        "memory.proposal",
        "error",
    ]
    event_id: str
    seq: int
    timestamp: datetime
    conversation_id: UUID | None = None
    task_id: UUID | None = None
    payload: dict[str, Any]
