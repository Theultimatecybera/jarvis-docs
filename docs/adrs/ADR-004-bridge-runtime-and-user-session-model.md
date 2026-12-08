# ADR-004: Bridge runtime and user-session model

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/HLD.md` §3, §6; `docs/LLD.md` §8; `docs/SECURITY_DESIGN.md` §2

## Context
A Windows service running in Session 0 cannot interact with the user's desktop window station, launch interactive GUI apps reliably, or drive Windows UI Automation. Meanwhile, exposing inbound ports or running with UAC elevation increases attack surface.

## Decision (Updated for Phase 5 Vertical Slice)
- **Runtime**: **Python** (`bridge/jarvis_bridge/`), started as an unelevated user-session process using the host's installed `python.exe`, avoiding compiled third-party wheels where possible (pure-Python RFC 8032 Ed25519 + RFC 8785 JCS + RFC 6455 WebSocket + Windows `crypt32.dll` DPAPI via `ctypes`) so Windows Smart App Control does not block unsigned native extensions.
- **Temporary Prototype Cryptography & Transport Constraint**: The hand-written pure-Python Ed25519 (`bridge/jarvis_bridge/crypto.py`) and RFC 6455 WebSocket (`bridge/jarvis_bridge/ws_transport.py`) modules exist **only** to avoid compiled native extensions under Windows Smart App Control during local development. Both **must be replaced by vetted libraries** (such as `cryptography` and `websockets` distributed in a signed package/binary) before any real-world or production deployment. In particular, the **device-key signing path (`ed25519_sign`)** is the component most at risk because arbitrary-precision Python integer arithmetic does not guarantee constant-time execution and is vulnerable to timing side-channel attacks.
- Run the desktop bridge as an **unelevated signed/trusted background process in the signed-in user's interactive Windows session**, started at logon with a tray/status indicator and local emergency stop control. It connects outbound over WSS (`/ws/v1/bridge`) to the cloud gateway and accepts local IPC over a user-ACL-restricted named pipe in later iterations.

## Consequences
- **Positive:** Interactive desktop automation works reliably without UAC elevation or Session-0 isolation failures, and pure-Python bridge execution avoids Smart App Control binary blocks.
- **Negative:** Desktop automation is only available while the user's interactive session is signed in and unlocked (`DEVICE_OFFLINE` otherwise); production distribution requires code-signing / vetted native crypto dependencies before release.
