#!/usr/bin/env python3
"""Lightweight repository secret scanner for local & CI verification."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".ruff_cache", "dist", "build", "target"}
SKIP_FILES = {".env.example", "secret_scan.py"}

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/provider key", re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
]


def _is_git_ignored(root: Path, rel: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", str(rel)],
            capture_output=True,
            check=False,
        )
        return proc.returncode == 0
    except OSError:
        return False


def scan_repo(root: Path) -> list[str]:
    findings: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.name in SKIP_FILES:
            continue
        rel = path.relative_to(root)
        if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example"):
            if not _is_git_ignored(root, rel):
                findings.append(f"Forbidden env file tracked/unignored: {rel}")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pat in PATTERNS:
                if pat.search(line):
                    findings.append(f"{rel}:{lineno}: matched {label}")
    return findings


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    findings = scan_repo(root)
    if findings:
        print("SECRET SCAN FAILED:")
        for item in findings:
            print(f" - {item}")
        return 1
    print("SECRET SCAN PASSED (0 findings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
