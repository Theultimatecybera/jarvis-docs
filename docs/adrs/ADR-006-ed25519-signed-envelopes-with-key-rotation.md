# ADR-006: Ed25519 signed envelopes with server key rotation

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/LLD.md` §8; `docs/SECURITY_DESIGN.md` §2 T-04, T-05; `docs/TOOL_REGISTRY.md` §7

## Context
Local desktop actions are high impact. Relying solely on TLS transport between the cloud and the bridge would not bind individual tool invocations to an immutable argument hash, expiry, or single-use nonce.

## Decision
Every desktop tool dispatch (starting in Phase 5) will use an **RFC 8785 canonical JSON envelope signed with Ed25519** (`server_key_id`, `signature`), carrying `args_hash` (SHA-256 of canonical arguments), `issued_at`, `expires_at` (`+120s`, `±30s` clock tolerance), `nonce` (128-bit random), and `approval_id`/`approval_nonce` when required. The bridge pins server public keys received during pairing and rotates via a signed key set; device results are signed back with the device's key stored in Windows Credential Manager/DPAPI.

## Consequences
- **Positive:** Strong cryptographic integrity, non-repudiation, and replay protection even across untrusted intermediaries.
- **Negative:** Requires canonical JSON (RFC 8785) implementation on both backend and bridge plus disciplined key rotation runbooks.
