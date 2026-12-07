"""Unit tests for LLD section 10 error codes and API_SPECIFICATION section 11 response format."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis.errors import ERROR_SPECS, ErrorCode


def test_all_27_lld_error_codes_defined() -> None:
    assert len(ErrorCode) == 27
    assert len(ERROR_SPECS) == 27
    assert ERROR_SPECS[ErrorCode.AUTH_REQUIRED].http_status == 401
    assert ERROR_SPECS[ErrorCode.TOKEN_EXPIRED].http_status == 401
    assert ERROR_SPECS[ErrorCode.TOKEN_EXPIRED].default_retryable is True
    assert ERROR_SPECS[ErrorCode.APPROVAL_EXPIRED].http_status == 410
    assert ERROR_SPECS[ErrorCode.QUOTA_EXCEEDED].http_status == 402
    assert ERROR_SPECS[ErrorCode.EMERGENCY_STOP_ACTIVE].http_status == 423
    assert ERROR_SPECS[ErrorCode.IDEMPOTENCY_CONFLICT].http_status == 409


def test_request_id_present_and_unhandled_exception_does_not_leak_trace(app: FastAPI) -> None:
    @app.get("/_test_boom")
    async def boom() -> None:
        raise RuntimeError("secret-db-password=supersecret")

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/_test_boom")
    assert resp.status_code == 500
    body = resp.json()
    assert body["request_id"].startswith("req_")
    assert resp.headers["X-Request-ID"] == body["request_id"]
    assert body["data"] is None
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["retryable"] is True
    assert "supersecret" not in resp.text
    assert "Traceback" not in resp.text
