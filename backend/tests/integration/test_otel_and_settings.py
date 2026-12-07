"""Tests for OpenTelemetry spans, settings/health endpoints, and SSE streaming adapter."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, patch
from uuid import uuid4

from httpx import AsyncClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from jarvis.ai.providers import ChatMessage, OpenAICompatibleAIProvider


async def test_health_ready_settings_and_otel_spans(client: AsyncClient) -> None:
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.add_span_processor(SimpleSpanProcessor(exporter))

    hz = await client.get("/healthz")
    assert hz.status_code == 200
    assert hz.json()["data"]["status"] == "ok"

    rz = await client.get("/readyz")
    assert rz.status_code == 200
    assert rz.json()["data"]["status"] == "ready"

    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": f"otel_{uuid4().hex[:8]}@jarvis.local",
            "device_name": "PC",
            "platform": "windows",
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['data']['access_token']}"}

    s1 = await client.get("/api/v1/settings", headers=headers)
    assert s1.status_code == 200
    assert s1.json()["data"]["memory_capture_enabled"] is False
    assert s1.json()["data"]["audio_retention_enabled"] is False

    s2 = await client.patch(
        "/api/v1/settings",
        headers=headers,
        json={"preferred_language": "hi-Latn"},
    )
    assert s2.status_code == 200
    assert s2.json()["data"]["preferred_language"] == "hi-Latn"

    conv = await client.post("/api/v1/conversations", headers=headers, json={"title": "Trace"})
    conv_id = conv.json()["data"]["id"]

    msg = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={
            "client_message_id": str(uuid4()),
            "content": "secret_prompt_should_not_be_in_span",
            "input_mode": "text",
            "language_hint": "auto",
        },
    )
    assert msg.status_code == 200

    spans = exporter.get_finished_spans()
    assert any(sp.name == "chat.send_message_rest" for sp in spans)
    for sp in spans:
        attrs = dict(sp.attributes or {})
        assert "secret_prompt_should_not_be_in_span" not in str(attrs)


async def test_openai_compatible_sse_streaming_parses_deltas_and_usage() -> None:
    provider = OpenAICompatibleAIProvider(
        provider_name="openai",
        model_name="gpt-4o-mini",
        api_key="sk-" + "test-" + ("a" * 24),
        base_url="https://api.example.invalid/v1",
    )

    lines = [
        'data: {"choices":[{"delta":{"content":"Namaste "}}]}',
        'data: {"choices":[{"delta":{"content":"dost"}}]}',
        'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5}}',
        "data: [DONE]",
    ]

    class FakeResponse:
        status_code = 200

        async def aiter_lines(self) -> AsyncIterator[str]:
            for line in lines:
                yield line

    class FakeClient:
        @asynccontextmanager
        async def stream(self, *_args: object, **_kwargs: object) -> AsyncIterator[FakeResponse]:
            yield FakeResponse()

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    with patch("httpx.AsyncClient", return_value=FakeClient()):
        result = await provider.complete_chat([ChatMessage(role="user", content="Hi")])

    assert result.content == "Namaste dost"
    assert result.input_units == 12
    assert result.output_units == 5
    assert result.estimated_cost > 0
    assert isinstance(MagicMock(), MagicMock)
