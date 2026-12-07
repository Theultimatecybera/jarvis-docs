"""Canonical error codes and exceptions matching docs/LLD.md section 10."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ErrorCode(StrEnum):
    """Stable error codes defined in docs/LLD.md section 10."""

    AUTH_REQUIRED = "AUTH_REQUIRED"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"  # noqa: S105
    PERMISSION_DENIED = "PERMISSION_DENIED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    APPROVAL_MISMATCH = "APPROVAL_MISMATCH"
    REPLAY_DETECTED = "REPLAY_DETECTED"
    DEVICE_OFFLINE = "DEVICE_OFFLINE"
    DEVICE_REVOKED = "DEVICE_REVOKED"
    TOOL_NOT_FOUND = "TOOL_NOT_FOUND"
    INVALID_TOOL_INPUT = "INVALID_TOOL_INPUT"
    INVALID_TOOL_OUTPUT = "INVALID_TOOL_OUTPUT"
    INVALID_PLAN = "INVALID_PLAN"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
    EXECUTION_TIMEOUT = "EXECUTION_TIMEOUT"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    TASK_CANCELLED = "TASK_CANCELLED"
    EMERGENCY_STOP_ACTIVE = "EMERGENCY_STOP_ACTIVE"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


@dataclass(frozen=True)
class ErrorSpec:
    http_status: int
    default_retryable: bool


ERROR_SPECS: dict[ErrorCode, ErrorSpec] = {
    ErrorCode.AUTH_REQUIRED: ErrorSpec(401, False),
    ErrorCode.TOKEN_EXPIRED: ErrorSpec(401, True),
    ErrorCode.PERMISSION_DENIED: ErrorSpec(403, False),
    ErrorCode.APPROVAL_REQUIRED: ErrorSpec(409, False),
    ErrorCode.APPROVAL_EXPIRED: ErrorSpec(410, False),
    ErrorCode.APPROVAL_REJECTED: ErrorSpec(409, False),
    ErrorCode.APPROVAL_MISMATCH: ErrorSpec(409, False),
    ErrorCode.REPLAY_DETECTED: ErrorSpec(409, False),
    ErrorCode.DEVICE_OFFLINE: ErrorSpec(503, True),
    ErrorCode.DEVICE_REVOKED: ErrorSpec(403, False),
    ErrorCode.TOOL_NOT_FOUND: ErrorSpec(404, False),
    ErrorCode.INVALID_TOOL_INPUT: ErrorSpec(422, False),
    ErrorCode.INVALID_TOOL_OUTPUT: ErrorSpec(502, False),
    ErrorCode.INVALID_PLAN: ErrorSpec(422, True),
    ErrorCode.CLARIFICATION_REQUIRED: ErrorSpec(409, False),
    ErrorCode.PROVIDER_UNAVAILABLE: ErrorSpec(503, True),
    ErrorCode.RATE_LIMITED: ErrorSpec(429, True),
    ErrorCode.QUOTA_EXCEEDED: ErrorSpec(402, False),
    ErrorCode.EXECUTION_TIMEOUT: ErrorSpec(504, False),
    ErrorCode.EXECUTION_FAILED: ErrorSpec(500, False),
    ErrorCode.TASK_CANCELLED: ErrorSpec(409, False),
    ErrorCode.EMERGENCY_STOP_ACTIVE: ErrorSpec(423, False),
    ErrorCode.VALIDATION_ERROR: ErrorSpec(422, False),
    ErrorCode.NOT_FOUND: ErrorSpec(404, False),
    ErrorCode.CONFLICT: ErrorSpec(409, False),
    ErrorCode.IDEMPOTENCY_CONFLICT: ErrorSpec(409, False),
    ErrorCode.INTERNAL_ERROR: ErrorSpec(500, True),
}


class JarvisError(Exception):
    """Domain/application error serialized using API_SPECIFICATION.md section 11."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        retryable: bool | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        spec = ERROR_SPECS[code]
        self.code = code
        self.http_status = spec.http_status
        self.message = message
        self.retryable = spec.default_retryable if retryable is None else retryable
        self.headers = headers or {}
