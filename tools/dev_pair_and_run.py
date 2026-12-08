#!/usr/bin/env python3
"""Dev-only helper: login, step-up, pair device, save key, and start jarvis_bridge.

Refuses to execute unless APP_ENV=local. Uses Python stdlib only at runtime.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_DIR = REPO_ROOT / "bridge"
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

from jarvis_bridge.cli import DEFAULT_HOME
from jarvis_bridge.client import pair_device, run_bridge_session


def require_local_env() -> None:
    """Fail closed unless APP_ENV is explicitly set to 'local'."""
    app_env = os.environ.get("APP_ENV", "").strip()
    if app_env != "local":
        raise RuntimeError(
            f"Refusing to run dev_pair_and_run.py: APP_ENV must be 'local' (got {app_env!r})."
        )


def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"Unsupported URL scheme: {url}")
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} calling {url}: {body}") from exc


def main(argv: list[str] | None = None) -> int:
    try:
        require_local_env()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(
        description="Local dev helper to login, step-up, pair, and start the Windows bridge."
    )
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--email", default="dev@jarvis.local")
    parser.add_argument("--display-name", default="Local Dev User")
    parser.add_argument("--device-name", default="Windows Dev Bridge")
    parser.add_argument("--state", default=str(DEFAULT_HOME / "bridge_state.json"))
    parser.add_argument("--nonce-db", default=str(DEFAULT_HOME / "nonces.db"))
    parser.add_argument("--audit-log", default=str(DEFAULT_HOME / "audit.jsonl"))
    parser.add_argument("--allowlist", default=None)
    parser.add_argument("--max-envelopes", type=int, default=None)
    args = parser.parse_args(argv)

    base = args.base_url.rstrip("/")

    login_res = _post_json(
        f"{base}/api/v1/auth/login",
        {
            "provider": "mock",
            "email": args.email,
            "display_name": args.display_name,
            "device_name": "Dev Pairing Helper",
            "platform": "windows",
        },
    )
    access_token = str(login_res["data"]["access_token"])
    auth_headers = {"Authorization": f"Bearer {access_token}"}

    step_up_res = _post_json(
        f"{base}/api/v1/auth/step-up",
        {"method": "mock", "assertion": "mock-step-up"},
        headers=auth_headers,
    )
    step_up_token = str(step_up_res["data"]["step_up_token"])

    pair_res = _post_json(
        f"{base}/api/v1/devices/pair",
        {"device_name": args.device_name, "platform": "windows"},
        headers={**auth_headers, "X-Step-Up-Token": step_up_token},
    )
    pairing_token = str(pair_res["data"]["pairing_token"])

    state_path = Path(args.state)
    state = pair_device(
        server_url=base,
        pairing_token=pairing_token,
        state_path=state_path,
        device_name=args.device_name,
    )
    print(
        f"Paired bridge device_id={state.device_id} for user={args.email} "
        f"(key_scheme={state.key_scheme}, state={state_path})"
    )
    print(f"Connecting outbound bridge to {base}/ws/v1/bridge (Ctrl+C to stop)...")

    try:
        handled = asyncio.run(
            run_bridge_session(
                state_path=state_path,
                nonce_db_path=Path(args.nonce_db),
                audit_log_path=Path(args.audit_log),
                allowlist_path=Path(args.allowlist) if args.allowlist else None,
                server_url_override=base,
                max_envelopes=args.max_envelopes,
            )
        )
        print(f"Bridge session exited cleanly (handled={handled}).")
    except KeyboardInterrupt:
        print("\nBridge stopped by user.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
