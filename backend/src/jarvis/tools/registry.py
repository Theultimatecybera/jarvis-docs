"""Code-defined Tool Registry and strict JSON schema validation (app.list & app.launch only)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.database.models import ToolDefinition
from jarvis.errors import ErrorCode, JarvisError

RiskLevel = Literal["L0", "L1", "L2", "L3"]
PermissionLevel = Literal["DISABLED", "AUTO", "PRE_APPROVED", "ASK_EACH_TIME"]

_APP_ID_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    version: str
    agent: str
    target_surface: str
    risk_level: RiskLevel
    requires_egress: bool
    default_permission: PermissionLevel
    description: str
    capabilities: tuple[str, ...]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    input_validator: Callable[[dict[str, Any]], dict[str, Any]]
    output_validator: Callable[[dict[str, Any]], dict[str, Any]]
    summarizer: Callable[[dict[str, Any]], tuple[str, str]]

    def validate_input(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.input_validator(args)

    def validate_output(self, output: dict[str, Any]) -> dict[str, Any]:
        return self.output_validator(output)

    def summarize_action(self, args: dict[str, Any]) -> tuple[str, str]:
        return self.summarizer(args)

    def to_definition_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "version": self.version,
            "agent": self.agent,
            "target_surface": self.target_surface,
            "risk_level": self.risk_level,
            "requires_egress": self.requires_egress,
            "default_permission": self.default_permission,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
        }


def _validate_app_list_input(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise JarvisError(ErrorCode.INVALID_TOOL_INPUT, "app.list input must be an object.")
    unknown = set(raw.keys()) - {"filter"}
    if unknown:
        raise JarvisError(
            ErrorCode.INVALID_TOOL_INPUT,
            f"Unexpected argument(s) for app.list: {', '.join(sorted(unknown))}",
        )
    normalized: dict[str, Any] = {}
    if "filter" in raw and raw["filter"] is not None:
        flt = raw["filter"]
        if not isinstance(flt, str) or len(flt) > 64:
            raise JarvisError(
                ErrorCode.INVALID_TOOL_INPUT,
                "app.list 'filter' must be a string <= 64 chars.",
            )
        normalized["filter"] = flt.strip()
    return normalized


def _validate_app_list_output(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise JarvisError(ErrorCode.INVALID_TOOL_OUTPUT, "app.list output must be an object.")
    if set(raw.keys()) - {"apps"} or "apps" not in raw or not isinstance(raw["apps"], list):
        raise JarvisError(ErrorCode.INVALID_TOOL_OUTPUT, "app.list output requires 'apps' list.")
    cleaned_apps: list[dict[str, Any]] = []
    for item in raw["apps"]:
        if not isinstance(item, dict):
            raise JarvisError(ErrorCode.INVALID_TOOL_OUTPUT, "app.list item must be an object.")
        app_id = item.get("app_id")
        display_name = item.get("display_name")
        if not isinstance(app_id, str) or not app_id or not isinstance(display_name, str):
            raise JarvisError(
                ErrorCode.INVALID_TOOL_OUTPUT,
                "Each app.list entry requires string app_id and display_name.",
            )
        entry: dict[str, Any] = {"app_id": app_id, "display_name": display_name}
        if "installed" in item:
            if not isinstance(item["installed"], bool):
                raise JarvisError(
                    ErrorCode.INVALID_TOOL_OUTPUT,
                    "app.list 'installed' must be boolean.",
                )
            entry["installed"] = item["installed"]
        cleaned_apps.append(entry)
    return {"apps": cleaned_apps}


def _summarize_app_list(args: dict[str, Any]) -> tuple[str, str]:
    flt = args.get("filter")
    if flt:
        return ("desktop:apps", f"List allowlisted desktop applications matching '{flt}'")
    return ("desktop:apps", "List allowlisted desktop applications")


def _validate_app_launch_input(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise JarvisError(ErrorCode.INVALID_TOOL_INPUT, "app.launch input must be an object.")
    unknown = set(raw.keys()) - {"app_id", "args"}
    if unknown:
        raise JarvisError(
            ErrorCode.INVALID_TOOL_INPUT,
            f"Unexpected argument(s) for app.launch: {', '.join(sorted(unknown))}",
        )
    app_id = raw.get("app_id")
    if not isinstance(app_id, str) or not _APP_ID_RE.match(app_id.strip()):
        raise JarvisError(
            ErrorCode.INVALID_TOOL_INPUT,
            "app.launch requires valid 'app_id' matching ^[a-zA-Z0-9._-]{1,64}$.",
        )
    normalized: dict[str, Any] = {"app_id": app_id.strip()}
    if "args" in raw and raw["args"] is not None:
        arg_list = raw["args"]
        if not isinstance(arg_list, list) or len(arg_list) > 16:
            raise JarvisError(
                ErrorCode.INVALID_TOOL_INPUT,
                "app.launch 'args' must be a list of at most 16 strings.",
            )
        cleaned_args: list[str] = []
        for a in arg_list:
            if not isinstance(a, str) or len(a) > 256:
                raise JarvisError(
                    ErrorCode.INVALID_TOOL_INPUT,
                    "Each app.launch arg must be a string <= 256 chars.",
                )
            cleaned_args.append(a)
        if cleaned_args:
            normalized["args"] = cleaned_args
    return normalized


def _validate_app_launch_output(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise JarvisError(ErrorCode.INVALID_TOOL_OUTPUT, "app.launch output must be an object.")
    unknown = set(raw.keys()) - {"launched", "app_id", "pid", "executable"}
    if unknown:
        raise JarvisError(ErrorCode.INVALID_TOOL_OUTPUT, "Unexpected keys in app.launch output.")
    launched = raw.get("launched")
    app_id = raw.get("app_id")
    if not isinstance(launched, bool) or not isinstance(app_id, str) or not app_id:
        raise JarvisError(
            ErrorCode.INVALID_TOOL_OUTPUT,
            "app.launch output requires boolean 'launched' and string 'app_id'.",
        )
    pid = raw.get("pid")
    if pid is not None and not isinstance(pid, int):
        raise JarvisError(ErrorCode.INVALID_TOOL_OUTPUT, "app.launch 'pid' must be int or null.")
    executable = raw.get("executable")
    if executable is not None and not isinstance(executable, str):
        raise JarvisError(
            ErrorCode.INVALID_TOOL_OUTPUT,
            "app.launch 'executable' must be string or null.",
        )
    return {
        "launched": launched,
        "app_id": app_id,
        "pid": pid,
        "executable": executable,
    }


def _summarize_app_launch(args: dict[str, Any]) -> tuple[str, str]:
    app_id = str(args.get("app_id", ""))
    extra = args.get("args") or []
    if extra:
        return (
            f"app:{app_id}",
            f"Launch allowlisted application '{app_id}' with {len(extra)} arg(s)",
        )
    return (f"app:{app_id}", f"Launch allowlisted application '{app_id}'")


class ToolRegistry:
    """In-code canonical registry for the vertical slice tools (app.list, app.launch)."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {
            "app.list": ToolSpec(
                tool_id="app.list",
                version="1.0.0",
                agent="desktop_agent",
                target_surface="desktop",
                risk_level="L0",
                requires_egress=False,
                default_permission="AUTO",
                description="List allowlisted local desktop applications without launching them.",
                capabilities=("desktop.apps.read",),
                input_schema={
                    "type": "object",
                    "properties": {"filter": {"type": "string", "maxLength": 64}},
                    "additionalProperties": False,
                },
                output_schema={
                    "type": "object",
                    "required": ["apps"],
                    "properties": {
                        "apps": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["app_id", "display_name"],
                                "properties": {
                                    "app_id": {"type": "string"},
                                    "display_name": {"type": "string"},
                                    "installed": {"type": "boolean"},
                                },
                            },
                        }
                    },
                    "additionalProperties": False,
                },
                input_validator=_validate_app_list_input,
                output_validator=_validate_app_list_output,
                summarizer=_summarize_app_list,
            ),
            "app.launch": ToolSpec(
                tool_id="app.launch",
                version="1.0.0",
                agent="desktop_agent",
                target_surface="desktop",
                risk_level="L1",
                requires_egress=False,
                default_permission="ASK_EACH_TIME",
                description="Launch an allowlisted desktop application without shell execution.",
                capabilities=("desktop.apps.launch",),
                input_schema={
                    "type": "object",
                    "required": ["app_id"],
                    "properties": {
                        "app_id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 64,
                            "pattern": "^[a-zA-Z0-9._-]+$",
                        },
                        "args": {
                            "type": "array",
                            "items": {"type": "string", "maxLength": 256},
                            "maxItems": 16,
                        },
                    },
                    "additionalProperties": False,
                },
                output_schema={
                    "type": "object",
                    "required": ["launched", "app_id"],
                    "properties": {
                        "launched": {"type": "boolean"},
                        "app_id": {"type": "string"},
                        "pid": {"type": ["integer", "null"]},
                        "executable": {"type": ["string", "null"]},
                    },
                    "additionalProperties": False,
                },
                input_validator=_validate_app_launch_input,
                output_validator=_validate_app_launch_output,
                summarizer=_summarize_app_launch,
            ),
        }

    def list_tools(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def get(self, tool_id: str) -> ToolSpec:
        spec = self._tools.get(tool_id)
        if spec is None:
            raise JarvisError(ErrorCode.TOOL_NOT_FOUND, f"Unknown tool: {tool_id}")
        return spec

    def contains(self, tool_id: str) -> bool:
        return tool_id in self._tools

    async def sync_to_db(self, session: AsyncSession) -> None:
        now = datetime.now(UTC)
        for spec in self._tools.values():
            existing = (
                await session.execute(
                    select(ToolDefinition).where(
                        ToolDefinition.tool_id == spec.tool_id,
                        ToolDefinition.version == spec.version,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    ToolDefinition(
                        tool_id=spec.tool_id,
                        version=spec.version,
                        definition=spec.to_definition_dict(),
                        enabled=True,
                        created_at=now,
                    )
                )
            else:
                existing.definition = spec.to_definition_dict()
                existing.enabled = True
        await session.flush()
