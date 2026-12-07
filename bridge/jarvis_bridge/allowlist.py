"""Local application allowlist enforced independently by the desktop bridge."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class AllowedApp:
    app_id: str
    display_name: str
    executable: str
    fixed_args: tuple[str, ...] = field(default_factory=tuple)
    dry_run: bool = False


def default_allowed_apps() -> dict[str, AllowedApp]:
    if os.name == "nt":
        return {
            "notepad": AllowedApp(
                app_id="notepad",
                display_name="Windows Notepad",
                executable="notepad.exe",
            ),
            "calc": AllowedApp(
                app_id="calc",
                display_name="Windows Calculator",
                executable="calc.exe",
            ),
        }
    return {
        "notepad": AllowedApp(
            app_id="notepad",
            display_name="Dry-Run Notepad (Headless)",
            executable=sys.executable,
            fixed_args=("-c", "import time; time.sleep(0.05)"),
            dry_run=True,
        ),
        "calc": AllowedApp(
            app_id="calc",
            display_name="Dry-Run Calculator (Headless)",
            executable=sys.executable,
            fixed_args=("-c", "print(0)"),
            dry_run=True,
        ),
    }


class AppAllowlist:
    """Strictly resolves only explicitly allowlisted local executables."""

    def __init__(self, entries: dict[str, AllowedApp] | None = None) -> None:
        self._apps: dict[str, AllowedApp] = dict(entries or default_allowed_apps())

    @classmethod
    def from_file(cls, path: Path | None) -> AppAllowlist:
        apps = default_allowed_apps()
        if path is not None and path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("apps", raw) if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                raise ValueError("Allowlist JSON must be a list or {'apps': [...]}.")
            apps = {}
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError("Allowlist entry must be a JSON object.")
                app_id = str(item["app_id"]).strip()
                display_name = str(item.get("display_name") or app_id)
                executable = str(item["executable"]).strip()
                fixed = tuple(str(x) for x in (item.get("fixed_args") or []))
                dry_run = bool(item.get("dry_run", False))
                apps[app_id] = AllowedApp(
                    app_id=app_id,
                    display_name=display_name,
                    executable=executable,
                    fixed_args=fixed,
                    dry_run=dry_run,
                )
        return cls(apps)

    def get(self, app_id: str) -> AllowedApp | None:
        return self._apps.get(app_id)

    def list_apps(self, *, name_filter: str | None = None) -> list[dict[str, object]]:
        flt = (name_filter or "").strip().lower()
        items: list[dict[str, object]] = []
        for app in sorted(self._apps.values(), key=lambda a: a.app_id):
            if flt and flt not in app.app_id.lower() and flt not in app.display_name.lower():
                continue
            installed = bool(
                app.dry_run
                or Path(app.executable).exists()
                or shutil.which(app.executable) is not None
            )
            items.append(
                {
                    "app_id": app.app_id,
                    "display_name": app.display_name,
                    "installed": installed,
                }
            )
        return items
