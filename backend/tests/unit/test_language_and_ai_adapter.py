"""Unit tests for language detection and AI provider adapters."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from jarvis.ai.providers import ChatMessage, MockAIProvider, OpenAICompatibleAIProvider
from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.language import detect_language


def test_detect_language_hindi_hinglish_english() -> None:
    assert detect_language("नमस्ते जार्विस, आज मेरा प्लान क्या है?") == "hi"
    assert detect_language("Jarvis, aaj ka schedule aur pending kaam batao.") == "hi-Latn"
    assert detect_language("Summarize the Phase 1 API contract.") == "en"


async def test_mock_ai_provider_streams_and_completes() -> None:
    provider = MockAIProvider()
    chunks = [
        c
        async for c in provider.stream_chat(
            [ChatMessage(role="user", content="Jarvis, aaj ka kaam batao")]
        )
    ]
    assert chunks[-1].done is True
    assert chunks[-1].input_units > 0
    assert chunks[-1].output_units > 0
    assert chunks[-1].estimated_cost > 0
    text = "".join(c.delta for c in chunks)
    assert "message padh liya" in text


async def test_openai_compatible_fails_honestly_when_unconfigured() -> None:
    provider = OpenAICompatibleAIProvider(
        provider_name="openai",
        model_name="gpt-4o-mini",
        api_key="replace-me",
        base_url="https://api.openai.com/v1",
    )
    with pytest.raises(JarvisError) as exc_info:
        await provider.complete_chat([ChatMessage(role="user", content="hello")])
    assert exc_info.value.code == ErrorCode.PROVIDER_UNAVAILABLE


async def test_openai_compatible_handles_provider_network_error_safely() -> None:
    fake_key = "sk-" + "test-" + ("b" * 24)
    provider = OpenAICompatibleAIProvider(
        provider_name="openai",
        model_name="gpt-4o-mini",
        api_key=fake_key,
        base_url="https://api.example.invalid/v1",
    )
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_client.stream = MagicMock(side_effect=httpx.ConnectError("connection refused"))

    with (
        patch("httpx.AsyncClient", return_value=mock_client),
        pytest.raises(JarvisError) as exc_info,
    ):
        await provider.complete_chat([ChatMessage(role="user", content="hello")])
    assert exc_info.value.code == ErrorCode.PROVIDER_UNAVAILABLE
    assert "sk-test-" not in exc_info.value.message
