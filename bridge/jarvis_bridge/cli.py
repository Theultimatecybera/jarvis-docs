"""Command-line entrypoint for the JARVIS Windows desktop bridge."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from jarvis_bridge.client import BridgeState, pair_device, run_bridge_session

DEFAULT_HOME = Path.home() / ".jarvis-bridge"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jarvis-bridge")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pair = sub.add_parser("pair", help="Pair this bridge with the JARVIS backend")
    p_pair.add_argument("--server", required=True, help="Backend HTTP(S) base URL")
    p_pair.add_argument("--token", required=True, help="One-time pairing token")
    p_pair.add_argument("--name", default=None, help="Device display name")
    p_pair.add_argument(
        "--state",
        default=str(DEFAULT_HOME / "bridge_state.json"),
        help="Path to bridge state file",
    )

    p_run = sub.add_parser("run", help="Connect outbound to /ws/v1/bridge and serve envelopes")
    p_run.add_argument("--server", default=None, help="Optional backend URL override")
    p_run.add_argument(
        "--state",
        default=str(DEFAULT_HOME / "bridge_state.json"),
        help="Path to bridge state file",
    )
    p_run.add_argument(
        "--nonce-db",
        default=str(DEFAULT_HOME / "nonces.db"),
        help="Path to persisted SQLite nonce store",
    )
    p_run.add_argument(
        "--audit-log",
        default=str(DEFAULT_HOME / "audit.jsonl"),
        help="Path to redacted local audit JSONL",
    )
    p_run.add_argument(
        "--allowlist",
        default=None,
        help="Optional JSON allowlist file",
    )
    p_run.add_argument(
        "--max-envelopes",
        type=int,
        default=None,
        help="Exit cleanly after processing N tool.invoke envelopes",
    )

    p_estop = sub.add_parser("estop", help="Toggle bridge local emergency stop kill switch")
    p_estop.add_argument(
        "--state",
        default=str(DEFAULT_HOME / "bridge_state.json"),
        help="Path to bridge state file",
    )
    p_estop.add_argument(
        "--active",
        choices=("true", "false"),
        required=True,
        help="Set local emergency stop active flag",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "pair":
        state = pair_device(
            server_url=args.server,
            pairing_token=args.token,
            state_path=Path(args.state),
            device_name=args.name,
        )
        print(f"Paired device {state.device_id} ({state.device_name}) key_id={state.server_key_id}")
        return 0

    if args.command == "run":
        handled = asyncio.run(
            run_bridge_session(
                state_path=Path(args.state),
                nonce_db_path=Path(args.nonce_db),
                audit_log_path=Path(args.audit_log),
                allowlist_path=Path(args.allowlist) if args.allowlist else None,
                server_url_override=args.server,
                max_envelopes=args.max_envelopes,
            )
        )
        print(f"Bridge session ended cleanly (handled={handled})")
        return 0

    if args.command == "estop":
        st_path = Path(args.state)
        state = BridgeState.load(st_path)
        state.local_estop = args.active == "true"
        state.save(st_path)
        print(f"Bridge local emergency stop active={state.local_estop}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
