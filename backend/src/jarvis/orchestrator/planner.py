"""Structured planner, LLD section 3 JSON schema validation, and DAG validation."""

from __future__ import annotations

import json
from collections import deque
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jarvis.ai.providers.base import AIProvider, ChatMessage
from jarvis.errors import ErrorCode, JarvisError
from jarvis.tools.registry import ToolRegistry

MAX_PLAN_STEPS = 40


class PlannedStepSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=64)
    agent: str = Field(min_length=1, max_length=64)
    tool_id: str = Field(min_length=1, max_length=128)
    args: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1, max_length=500)


class PlannerOutputSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["plan", "clarify", "direct_answer"]
    summary: str = Field(min_length=1, max_length=500)
    steps: list[PlannedStepSchema] = Field(default_factory=list, max_length=MAX_PLAN_STEPS)
    clarification_question: str | None = None
    answer: str | None = None


def _extract_json_object(raw_text: str) -> Any:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return json.loads(text)


def _validate_dag(steps: list[PlannedStepSchema]) -> list[PlannedStepSchema]:
    by_id: dict[str, PlannedStepSchema] = {}
    for step in steps:
        if step.step_id in by_id:
            raise JarvisError(
                ErrorCode.INVALID_PLAN,
                f"Duplicate step_id in plan: {step.step_id}",
            )
        by_id[step.step_id] = step

    indegree: dict[str, int] = {s.step_id: 0 for s in steps}
    dependents: dict[str, list[str]] = {s.step_id: [] for s in steps}
    for step in steps:
        for dep in step.depends_on:
            if dep not in by_id:
                raise JarvisError(
                    ErrorCode.INVALID_PLAN,
                    f"Step '{step.step_id}' depends on unknown step '{dep}'.",
                )
            indegree[step.step_id] += 1
            dependents[dep].append(step.step_id)

    queue: deque[str] = deque(sid for sid, deg in indegree.items() if deg == 0)
    ordered: list[PlannedStepSchema] = []
    while queue:
        sid = queue.popleft()
        ordered.append(by_id[sid])
        for child in dependents[sid]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)

    if len(ordered) != len(steps):
        raise JarvisError(ErrorCode.INVALID_PLAN, "Plan dependency graph contains a cycle.")
    return ordered


class TaskPlanner:
    """Produces and validates structured execution plans using the configured AIProvider."""

    def __init__(self, *, ai_provider: AIProvider, registry: ToolRegistry) -> None:
        self._ai = ai_provider
        self._registry = registry

    def _build_system_prompt(self) -> str:
        tools_meta = [t.to_definition_dict() for t in self._registry.list_tools()]
        return (
            "[JARVIS_PLANNER_V1]\n"
            "You are the JARVIS planner. Output ONLY one JSON object matching this schema:\n"
            '{"kind":"plan"|"clarify"|"direct_answer","summary":"...","steps":[...],'
            '"clarification_question":null|"...","answer":null|"..."}\n'
            f"Allowed tools: {json.dumps(tools_meta)}\n"
            "Never invent tool IDs outside Allowed tools."
        )

    async def plan(self, *, goal: str) -> PlannerOutputSchema:
        messages = [
            ChatMessage(role="system", content=self._build_system_prompt()),
            ChatMessage(role="user", content=goal),
        ]
        completion = await self._ai.complete_chat(messages, preferred_language="auto")
        return self.validate_raw_plan(completion.content)

    def validate_raw_plan(self, raw_json: str) -> PlannerOutputSchema:
        try:
            parsed = _extract_json_object(raw_json)
            plan = PlannerOutputSchema.model_validate(parsed)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise JarvisError(
                ErrorCode.INVALID_PLAN,
                "Planner output did not match required structured schema.",
            ) from exc

        if plan.kind == "plan":
            if not plan.steps:
                raise JarvisError(
                    ErrorCode.INVALID_PLAN,
                    "A plan with kind='plan' must include at least one step.",
                )
            ordered_steps = _validate_dag(plan.steps)
            validated_steps: list[PlannedStepSchema] = []
            for step in ordered_steps:
                if not self._registry.contains(step.tool_id):
                    raise JarvisError(
                        ErrorCode.INVALID_PLAN,
                        f"Plan references unknown tool_id '{step.tool_id}'.",
                    )
                spec = self._registry.get(step.tool_id)
                normalized_args = spec.validate_input(step.args)
                validated_steps.append(
                    step.model_copy(update={"args": normalized_args, "agent": spec.agent})
                )
            return plan.model_copy(update={"steps": validated_steps})

        if plan.kind == "clarify" and not (plan.clarification_question or "").strip():
            raise JarvisError(
                ErrorCode.INVALID_PLAN,
                "Clarify plan must provide clarification_question.",
            )
        if plan.kind == "direct_answer" and plan.answer is None:
            raise JarvisError(
                ErrorCode.INVALID_PLAN,
                "Direct answer plan must include answer text.",
            )
        return plan
