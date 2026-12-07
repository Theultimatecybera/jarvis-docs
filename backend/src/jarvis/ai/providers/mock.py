"""Deterministic local mock AI provider for offline dev, tests, and CI."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from decimal import Decimal

from jarvis.ai.providers.base import AICompletionResult, AIProvider, AIStreamChunk, ChatMessage
from jarvis.orchestrator.language import detect_language


class MockAIProvider(AIProvider):
    """Deterministic multi-language mock adapter (never claims tool side effects)."""

    provider_name = "mock"
    model_name = "jarvis-mock-v1"

    def _build_planner_json(self, goal: str) -> str:
        lower = goal.strip().lower()
        if any(kw in lower for kw in ("list app", "show app", "installed app", "available app")):
            return json.dumps(
                {
                    "kind": "plan",
                    "summary": "List allowlisted desktop applications",
                    "steps": [
                        {
                            "step_id": "s1",
                            "agent": "desktop_agent",
                            "tool_id": "app.list",
                            "args": {},
                            "depends_on": [],
                            "rationale": "Inspect available allowlisted desktop apps",
                        }
                    ],
                    "clarification_question": None,
                    "answer": None,
                }
            )

        match = re.search(
            r"\b(?:open|launch|start)\s+([a-zA-Z0-9._-]+)\b",
            lower,
        )
        if not match:
            hindi_match = re.search(
                r"\b([a-zA-Z0-9._-]+)\s+(?:kholo|khol|chalao|chalu)\b",
                lower,
            )
            match = hindi_match
        if match:
            target = match.group(1)
            if target in {"something", "anything", "app", "it", "this"}:
                return json.dumps(
                    {
                        "kind": "clarify",
                        "summary": "Need specific application name",
                        "steps": [],
                        "clarification_question": "Which application would you like me to open?",
                        "answer": None,
                    }
                )
            return json.dumps(
                {
                    "kind": "plan",
                    "summary": f"Launch {target}",
                    "steps": [
                        {
                            "step_id": "s1",
                            "agent": "desktop_agent",
                            "tool_id": "app.launch",
                            "args": {"app_id": target},
                            "depends_on": [],
                            "rationale": f"User asked to launch {target}",
                        }
                    ],
                    "clarification_question": None,
                    "answer": None,
                }
            )

        if any(kw in lower for kw in ("open", "launch", "start")):
            return json.dumps(
                {
                    "kind": "clarify",
                    "summary": "Application name missing",
                    "steps": [],
                    "clarification_question": "Which application should I launch?",
                    "answer": None,
                }
            )

        return json.dumps(
            {
                "kind": "direct_answer",
                "summary": "Direct response without tool execution",
                "steps": [],
                "clarification_question": None,
                "answer": self._build_reply([ChatMessage(role="user", content=goal)], "auto"),
            }
        )

    def _build_reply(self, messages: list[ChatMessage], preferred_language: str) -> str:
        sys_msg = next((m.content for m in messages if m.role == "system"), "")
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        if sys_msg.startswith("[JARVIS_PLANNER_V1]"):
            return self._build_planner_json(last_user)
        lang = preferred_language if preferred_language != "auto" else detect_language(last_user)

        if lang == "hi":
            return f"नमस्ते! मैंने आपका संदेश प्राप्त किया: {last_user}"
        if lang == "hi-Latn":
            return f"Haan ji, maine aapka message padh liya: {last_user}"
        return (
            f"I received your message: {last_user}. "
            "Note: desktop/tool execution is not enabled in Phase 1 chat mode."
        )

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        preferred_language: str = "auto",
    ) -> AsyncIterator[AIStreamChunk]:
        reply = self._build_reply(messages, preferred_language)
        words = reply.split(" ")
        for idx, word in enumerate(words):
            suffix = " " if idx < len(words) - 1 else ""
            yield AIStreamChunk(delta=f"{word}{suffix}", done=False)

        in_units = max(1, sum(len(m.content.split()) for m in messages))
        out_units = max(1, len(words))
        cost = Decimal(in_units + out_units) * Decimal("0.000010")
        yield AIStreamChunk(
            delta="",
            done=True,
            input_units=in_units,
            output_units=out_units,
            estimated_cost=cost.quantize(Decimal("0.000001")),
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
