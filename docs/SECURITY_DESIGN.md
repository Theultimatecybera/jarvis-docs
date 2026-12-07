# Security Design and Threat Model

## 1. Security objectives
Confidentiality, integrity, availability, user control, device isolation and traceability.

## 2. Threat model
Each threat has an ID, the main controls and the test scenarios (S-xx, Testing Strategy) that verify them.

| ID | Threat | Main controls | Tests |
|---|---|---|---|
| T-01 | Stolen session or device | Short-lived access tokens, rotating refresh tokens with reuse detection, device revocation, step-up for sensitive actions | S-28, S-06, S-33 |
| T-02 | Prompt injection from webpages, emails, documents | Data-not-instructions, taint tracking, quarantined summarization, schema validation | S-09, S-18, S-20, S-22 |
| T-03 | Malicious or malformed tool arguments | JSON schema validation, typed tools, normalization, output validation | S-03, S-16, S-35 |
| T-04 | Compromised desktop bridge | Least-privilege user-session process, path/app allowlists, per-device permissions, signed results, emergency stop | S-15, S-06 |
| T-05 | Replay of task messages | Nonces, expiry, args_hash, single-use approvals, clock tolerance | S-15, S-17, S-26 |
| T-06 | Unauthorized file access | Canonical path policy, allowlists, size/type limits, re-check at execution | S-16, S-10 |
| T-07 | Leaked provider or integration credentials | Server-side keys only, vault, redaction, secret scanning | S-36 |
| T-08 | Dependency or supply-chain compromise | Pinned dependencies, SBOM, dependency scanning, signed builds | S-37 |
| T-09 | Excessive agent permissions | Per-agent allowlists, deny by default, no dynamic tools | S-03, S-20 |
| T-10 | Accidental destructive action | Risk levels, previews, undo journal, Recycle Bin only, clarification | S-05, S-02, S-33 |
| T-11 | SSRF and unsafe fetching in the cloud browser | Block private/metadata IPs and redirects to them, allowlists, isolated profile | S-21 |
| T-12 | Data exfiltration through tainted context (private data + untrusted content + outbound channel) | Egress flag, taint overlay, exact-data approval, no auto-loaded remote content | S-18 |
| T-13 | Voice spoofing or ambient-audio commands | Voice can never approve L2/L3; confirmation by tap | S-19 |
| T-14 | Approval fatigue, spoofed or confusing approvals | Exact args shown from normalized data, single-use, rate-limited approval requests, bounded batches | S-17, S-38 |
| T-15 | Cost exhaustion (denial of wallet) | Per-user and per-task budgets, rate limits, quotas | S-23 |
| T-16 | Malicious uploaded documents (malware, zip bombs, hidden instructions) | Size/type limits, parsing in a sandbox, quarantine state, injection treated as data | S-22 |
| T-17 | Audit tampering | Append-only role, per-user hash chain, off-host log shipping | S-30 |
| T-18 | Cross-user data leakage | Ownership checks, RLS, scoped retrieval | S-10 |
| T-19 | Local IPC or webview compromise on desktop | Named pipe ACL, strict CSP, no remote scripts, minimal Tauri capabilities | S-39 |

## 3. Controls
### Identity
- Use established authentication (OIDC/OAuth or a reputable auth service).
- Short-lived access tokens (about 10–15 minutes) and rotating refresh tokens bound to the device (`<user_id>.<secret>` opaque format, stored as SHA-256 `refresh_token_hash` so `app.user_id` RLS stays fail-closed during refresh lookup); reuse of an old refresh token revokes the whole session family.
- MFA/passkeys where available.
- Device pairing and revocation.
- Pairing: one-time token valid 5 minutes, created from an authenticated session with step-up, redeemed once; the new device generates its own key pair and sends only the public key; the private key stays in Windows Credential Manager/DPAPI (TPM-backed where available) or Android Keystore.
- WebSocket opened with a single-use ticket, never a token in the URL.
- Step-up authentication for L3, clearing memory, resuming after emergency stop, deleting the account and approving pairing.

### Authorization
- Deny by default.
- Server-side policy checks.
- Local bridge checks independently (its own local risk floor and allowlists).
- Narrow scopes and path allowlists.
- Approval bound to exact action arguments, single-use, expiring.
- Integration scopes are minimal and separate (for example read-only mail and send are different grants; request send only when the user enables it).

### Secrets
- Provider keys server-side only.
- Secret manager or encrypted vault for integration tokens.
- Never commit `.env`; provide `.env.example`.
- Redact secrets from logs and model context.
- Credential rotation procedure documented and rehearsed.

### Transport and storage
- TLS for network traffic.
- Encryption at rest.
- Signed device task envelopes (Ed25519).
- Nonces, timestamps and replay protection.
- Private object storage with short-lived download URLs.
- CORS limited to known origins; no cookies for API auth (bearer tokens only), so no CSRF surface.

### Execution
- No arbitrary model-generated shell.
- Sandboxed coding tasks.
- Explicit command profiles.
- File operation previews.
- Rate limits, timeouts and kill switch (emergency stop, section 5).

### Untrusted content handling
- Taint tracking and exact-data approval for egress (see Agent Design section 5).
- Model output never auto-loads remote images or links.
- Cloud browser: isolated profile with no user cookies, domain allowlist, DNS and IP checks on every redirect, download size limits.

### Data
- Per-user ownership checks.
- RLS where appropriate.
- Retention and deletion policy.
- Minimal collection and audio retention off by default.
- Tamper-evident audit log.

## 4. Approval policy
L0 read-only: automatic within scope.
L1 reversible: only if pre-approved and the task is not tainted; otherwise approval is required.
L2 external side effect: approval required.
L3 destructive/high-impact: explicit confirmation with step-up every time, or disabled (default in V1).
Taint overlay: tainted tasks need approval for any egress tool regardless of level.

## 5. Emergency stop
Server flag plus `bridge.estop` to all devices; local hotkey and tray control on the PC work even if the cloud is unreachable. Resume needs step-up. Every use is audited.

## 6. Incident response
- Revoke sessions and devices.
- Rotate affected credentials.
- Disable affected tools/integration (tool permission `DISABLED`).
- Preserve relevant audit evidence.
- Notify user where appropriate.
- Restore from verified backup.
- Document root cause and corrective actions.
Severity levels (SEV1 credential or bridge compromise, SEV2 unauthorized action blocked but control failed open, SEV3 other) define response targets.

## 7. Security testing
Threat-model review, dependency scanning, secret scanning, authorization tests, path traversal tests, replay tests, prompt-injection tests, SSRF tests, and desktop bridge fuzzing. Run the automated subset in CI on every change and an external-style penetration test in Phase 8.
