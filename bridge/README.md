# JARVIS Desktop Bridge

Unelevated user-session Python daemon that connects outbound over WebSocket/WSS to `/ws/v1/bridge`, verifies Ed25519-signed tool envelopes (RFC 8785 canonical JSON, 128-bit nonce replay guard, expiry window, `args_hash`, local app allowlist, local emergency stop), executes allowlisted apps with `shell=False`, and returns Ed25519-signed `tool.result` frames.

Uses Python standard library only at runtime (no compiled C extensions) so it runs directly with host `python.exe` without triggering Windows Smart App Control.

## CLI Usage

```powershell
# 1. Pair using one-time pairing token from POST /api/v1/devices/pair
$env:PYTHONPATH = "bridge"
py -3 -m jarvis_bridge pair --server http://localhost:8000 --token "<PAIRING_TOKEN>" --state .jarvis_bridge_state.json

# 2. Run outbound bridge loop
py -3 -m jarvis_bridge run --server http://localhost:8000 --state .jarvis_bridge_state.json
```
