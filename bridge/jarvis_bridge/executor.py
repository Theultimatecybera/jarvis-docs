"""Unelevated desktop tool executor (app.list & app.launch only, never shell strings)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from jarvis_bridge.allowlist import AppAllowlist
from jarvis_bridge.verifier import EnvelopeVerificationError


class BridgeExecutor:
    """Executes verified allowlisted tools using explicit argv lists (shell=False)."""

    def __init__(self, allowlist: AppAllowlist) -> None:
        self.allowlist = allowlist

    def execute(self, *, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "app.list":
            flt = args.get("filter")
            if flt is not None and not isinstance(flt, str):
                raise EnvelopeVerificationError("INVALID_TOOL_INPUT", "filter must be a string.")
            return {"apps": self.allowlist.list_apps(name_filter=flt)}

        if tool == "app.launch":
            app_id = str(args.get("app_id") or "").strip()
            if not app_id:
                raise EnvelopeVerificationError("INVALID_TOOL_INPUT", "app_id is required.")
            entry = self.allowlist.get(app_id)
            if entry is None:
                raise EnvelopeVerificationError(
                    "PERMISSION_DENIED",
                    f"Application '{app_id}' is not in the local bridge allowlist.",
                )

            extra_raw = args.get("args") or []
            if not isinstance(extra_raw, list):
                raise EnvelopeVerificationError("INVALID_TOOL_INPUT", "args must be a list.")
            extra_args: list[str] = []
            for item in extra_raw:
                if not isinstance(item, str) or "\x00" in item:
                    raise EnvelopeVerificationError("INVALID_TOOL_INPUT", "Invalid launch arg.")
                extra_args.append(item)

            resolved = (
                entry.executable
                if Path(entry.executable).exists()
                else shutil.which(entry.executable)
            )
            if entry.dry_run and not resolved:
                return {
                    "launched": True,
                    "app_id": entry.app_id,
                    "pid": None,
                    "executable": entry.executable,
                }
            if resolved is None:
                raise EnvelopeVerificationError(
                    "EXECUTION_FAILED",
                    f"Allowlisted executable '{entry.executable}' was not found on PATH.",
                )

            argv = [resolved, *entry.fixed_args, *extra_args]
            # S603: argv contains only allowlisted executable + sanitized args; shell=False always
            proc = subprocess.Popen(  # noqa: S603
                argv,
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return {
                "launched": True,
                "app_id": entry.app_id,
                "pid": int(proc.pid),
                "executable": resolved,
            }

        raise EnvelopeVerificationError("TOOL_NOT_FOUND", f"Unsupported tool: {tool}")
