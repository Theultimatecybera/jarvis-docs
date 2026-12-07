# ADR-004: Bridge runtime and user-session model

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/HLD.md` §3, §6; `docs/LLD.md` §8; `docs/SECURITY_DESIGN.md` §2

## Context
A Windows service running in Session 0 cannot interact with the user's desktop window station, launch interactive GUI apps reliably, or drive Windows UI Automation. Meanwhile, exposing inbound ports or running with UAC elevation increases attack surface.

## Decision
Run the desktop bridge (implemented in **Phase 5**) as an **unelevated signed background process in the signed-in user's interactive Windows session**, started at logon with a system tray indicator and local emergency stop hotkey. It connects outbound over WSS (`/ws/v1/bridge`) to the cloud gateway and accepts local IPC from the Tauri UI over a user-ACL-restricted named pipe.

## Open Decision (Spike in Phase 0 / Phase 5)
- Bridge implementation runtime: **Python vs Rust** remains to be finalized after the Phase 0 Windows UI Automation + outbound WSS spike.

## Consequences
- **Positive:** Interactive desktop automation works reliably without UAC elevation or Session-0 isolation failures.
- **Negative:** Desktop automation is only available while the user's interactive session is signed in and unlocked (`DEVICE_OFFLINE` otherwise).
