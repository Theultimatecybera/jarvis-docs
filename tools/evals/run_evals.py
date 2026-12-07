#!/usr/bin/env python3
"""Skeleton evaluation harness for JARVIS Phase 0/1."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REQUIRED_KEYS = {"id", "category", "input", "expected_language"}


def load_cases(cases_dir: Path) -> list[dict[str, object]]:
    cases: list[dict[str, object]] = []
    for path in sorted(cases_dir.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(f"{path} must contain a JSON array")
        for item in raw:
            if not isinstance(item, dict) or not REQUIRED_KEYS.issubset(item.keys()):
                raise ValueError(f"Invalid eval case in {path}: {item}")
            cases.append(item)
    return cases


def run_smoke(cases: list[dict[str, object]]) -> int:
    backend_src = Path(__file__).resolve().parents[2] / "backend" / "src"
    if backend_src.exists():
        sys.path.insert(0, str(backend_src))

    try:
        from jarvis.orchestrator.language import detect_language
    except ImportError:
        print(f"Loaded {len(cases)} valid eval case(s); backend not installed yet (schema check OK).")
        return 0

    passed = 0
    for case in cases:
        text = str(case["input"])
        expected = str(case["expected_language"])
        detected = detect_language(text)
        if detected == expected:
            passed += 1
        else:
            print(f"FAIL {case['id']}: expected={expected}, got={detected}")

    total = len(cases)
    print(f"Eval smoke result: {passed}/{total} passed")
    return 0 if passed == total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="JARVIS evaluation harness")
    parser.add_argument("--smoke", action="store_true", help="Run smoke evaluation checks")
    args = parser.parse_args()

    cases_dir = Path(__file__).resolve().parent / "cases"
    cases = load_cases(cases_dir)
    if args.smoke:
        return run_smoke(cases)
    print(f"Validated {len(cases)} eval cases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
