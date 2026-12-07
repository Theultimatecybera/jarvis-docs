"""OpenAI-compatible HTTP/SSE AI provider adapter (verify API/pricing against vendor docs)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx

from jarvis.ai.providers.base import AICompletionResult, AIProvider, AIStreamChunk, ChatMessage
from jarvis.ai.providers.mock import MockAIProvider
from jarvis.config import Settings
from jarvis.errors import ErrorCode, JarvisError


def _language_system_prompt(preferred_language: str) -> str:
    base = (
        "You are JARVIS, a helpful personal AI assistant for Hindi, English, and Hinglish. "
        "Never claim to have executed local files, apps, or external actions "
        "unless verified tool results exist."
    )
    if preferred_language == "hi":
        return f"{base} Reply in clear Hindi (Devanagari script)."
    if preferred_language == "hi-Latn":
        return f"{base} Reply in natural Hinglish (Roman script)."
    if preferred_language == "en":
        return f"{base} Reply in clear English."
    return f"{base} Match the user's language (Hindi, English, or Hinglish)."


class OpenAICompatibleAIProvider(AIProvider):
    """Concrete cloud AI adapter targeting OpenAI-compatible /chat/completions endpoints."""

    def __init__(
        self,
        *,
        provider_name: str,
        model_name: str,
        api_key: str,
        base_url: str,
        timeout_seconds: float = 45.0,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model_name
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def _headers(self) -> dict[str, str]:
        if not self._api_key or self._api_key == "replace-me":
            raise JarvisError(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "AI provider credentials are not configured on the server.",
            )
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def _payload(
        self,
        messages: list[ChatMessage],
        *,
        preferred_language: str,
        stream: bool,
    ) -> dict[str, Any]:
        sys_msg = {"role": "system", "content": _language_system_prompt(preferred_language)}
        formatted = [sys_msg] + [{"role": m.role, "content": m.content} for m in messages]
        body: dict[str, Any] = {
            "model": self.model_name,
            "messages": formatted,
            "stream": stream,
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        return body

    @staticmethod
    def _estimate_cost(input_units: int, output_units: int) -> Decimal:
        # Placeholder server estimate; verify actual vendor token pricing in ADR-005.
        raw = (Decimal(input_units) * Decimal("0.000001")) + (
            Decimal(output_units) * Decimal("0.000002")
        )
        return raw.quantize(Decimal("0.000001"))

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        preferred_language: str = "auto",
    ) -> AsyncIterator[AIStreamChunk]:
        url = f"{self._base_url}/chat/completions"
        headers = self._headers()
        payload = self._payload(messages, preferred_language=preferred_language, stream=True)

        in_units = 0
        out_units = 0
        try:
            async with (
                httpx.AsyncClient(timeout=self._timeout) as client,
                client.stream("POST", url, headers=headers, json=payload) as resp,
            ):
                if resp.status_code == 429:
                    raise JarvisError(
                        ErrorCode.RATE_LIMITED,
                        "AI provider rate limit reached. Please retry shortly.",
                    )
                if resp.status_code >= 400:
                    raise JarvisError(
                        ErrorCode.PROVIDER_UNAVAILABLE,
                        "AI provider is temporarily unavailable.",
                    )
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    chunk_json = json.loads(data_str)
                    usage = chunk_json.get("usage")
                    if isinstance(usage, dict):
                        in_units = int(usage.get("prompt_tokens", in_units) or 0)
                        out_units = int(usage.get("completion_tokens", out_units) or 0)
                    choices = chunk_json.get("choices") or []
                    if choices:
                        delta_obj = choices[0].get("delta") or {}
                        text = delta_obj.get("content")
                        if isinstance(text, str) and text:
                            yield AIStreamChunk(delta=text, done=False)
        except JarvisError:
            raise
        except httpx.HTTPError as exc:
            raise JarvisError(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "AI provider connection failed. Please try again later.",
            ) from exc

        if in_units == 0:
            in_units = max(1, sum(len(m.content.split()) for m in messages))
        if out_units == 0:
            out_units = 1

        yield AIStreamChunk(
            delta="",
            done=True,
            input_units=in_units,
            output_units=out_units,
            estimated_cost=self._estimate_cost(in_units, out_units),
        )

    async def complete_chat(
        self,
        messages: list[ChatMessage],
        *,
        preferred_language: str = "auto",
    ) -> AICompletionResult:
        parts: list[str] = []
        in_units = 0
        out_units = 0
        cost = Decimal("0")
        async for chunk in self.stream_chat(messages, preferred_language=preferred_language):
            if chunk.delta:
                parts.append(chunk.delta)
            if chunk.done:
                in_units = chunk.input_units
                out_units = chunk.output_units
                cost = chunk.estimated_cost
        return AICompletionResult(
            provider=self.provider_name,
            model=self.model_name,
            content="".join(parts),
            input_units=in_units,
            output_units=out_units,
            estimated_cost=cost,
        )


def build_ai_provider(settings: Settings) -> AIProvider:
    """Instantiate configured server-side AI adapter."""
    name = settings.ai_provider.strip().lower()
    if name in {"mock", "provider-name", ""}:
        return MockAIProvider()
    return OpenAICompatibleAIProvider(
        provider_name=name,
        model_name=settings.ai_model,
        api_key=settings.ai_api_key,
        base_url=settings.ai_base_url,
    )
