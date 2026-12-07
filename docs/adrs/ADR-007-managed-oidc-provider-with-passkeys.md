# ADR-007: Managed OIDC provider with passkeys

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/SECURITY_DESIGN.md` §3; `docs/API_SPECIFICATION.md` §1; `docs/PRD.md` §11

## Context
Building custom password storage and WebAuthn/passkey ceremonies from scratch increases security risk. However, local development and CI need reproducible authentication without external cloud dependencies.

## Decision
Place authentication behind an **`OIDCProvider` abstraction** in `backend/src/jarvis/security/oidc.py`:
- Production/staging targets a **managed OIDC provider supporting passkeys/WebAuthn** (for login and step-up assertions) configured via `AUTH_ISSUER` and `AUTH_AUDIENCE`.
- Local development (`APP_ENV=local` / `test`) uses `MockOIDCProvider` behind the exact same interface, issuing short-lived backend access tokens (15 min) and rotating opaque refresh tokens with family reuse detection (S-28) and single-use WebSocket tickets.

## Open Decision (Confirm Before Production)
- Final choice of managed OIDC vendor vs self-hosted IdP (e.g., Auth0, Clerk, Cognito, Keycloak) will be verified against current vendor passkey/step-up documentation before staging deployment.

## Consequences
- **Positive:** Identical session, refresh-rotation, device-binding, and WebSocket ticket semantics across local dev, CI, and production.
- **Negative:** Step-up assertion verification needs provider-specific ACR/AMR claim mapping when integrating the chosen managed OIDC provider in Phase 4.
