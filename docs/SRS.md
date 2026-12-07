# Software Requirements Specification (SRS)

## 1. System context
Clients: Windows desktop app and Android app.
Cloud: API, orchestration, AI provider adapters, database, queue and storage.
Local: Windows desktop bridge with narrowly scoped capabilities, running in the signed-in user's session.

## 2. Functional requirements
Each requirement lists the test scenarios (S-xx, see Testing Strategy) that verify it.

- FR-001: Users can authenticate and revoke sessions. (tests: S-28, S-06)
- FR-002: Users can create and continue conversations. (tests: S-24)
- FR-003: Assistant supports Hindi (Devanagari), English and Hinglish text interaction. (tests: S-01)
- FR-004: Voice sessions support speech input and spoken output. (tests: S-01, S-12)
- FR-005: User can create, search, edit and delete memories. (tests: S-14, S-27)
- FR-006: Assistant can create structured task plans. (tests: S-03, S-35)
- FR-007: Agents can invoke only registered tools on their allowlist. (tests: S-03, S-20)
- FR-008: Policy engine classifies tool actions by risk. (tests: S-18, S-33)
- FR-009: Approval-required actions pause until approval or expiry; approval is bound to exact arguments and is single-use. (tests: S-04, S-05, S-17)
- FR-010: User can cancel eligible running tasks. (tests: S-25)
- FR-011: Desktop bridge authenticates and receives scoped tasks. (tests: S-06, S-15)
- FR-012: Desktop bridge validates every command locally. (tests: S-15, S-16, S-39)
- FR-013: Android can initiate tasks, approve actions and receive status notifications. (tests: S-24, S-07)
- FR-014: User can inspect execution logs. (tests: S-30)
- FR-015: User can connect and disconnect supported integrations. (tests: S-40)
- FR-016: User can upload and search permitted documents. (tests: S-22, S-10)
- FR-017: System records usage and estimated provider cost and enforces budgets. (tests: S-23)
- FR-018: User can disable proactive notifications and memory capture. (tests: S-27)
- FR-019: User can trigger an emergency stop that blocks further dispatch. (tests: S-11)
- FR-020: Ambiguous high-impact commands require clarification, and voice alone cannot approve L2/L3 actions. (tests: S-02, S-19)
- FR-021: Device pairing uses a one-time token and can be revoked at any time. (tests: S-29, S-06)
- FR-022: User can create, list and cancel reminders that fire once at the right local time. (tests: S-41)
- FR-023: User can export and delete all of their data. (tests: S-14)
- FR-024: Task submission is idempotent and survives infrastructure restarts without duplicate side effects. (tests: S-08, S-34)
- FR-025: Failed or unverifiable tool results are never reported as success. (tests: S-13, S-35)
- FR-026: Provider outage triggers a safe, honest fallback. (tests: S-12)
- FR-027: L3 actions, bulk memory clearing and emergency-stop resume require step-up authentication. (tests: S-33)
- FR-028: Audit records are tamper-evident. (tests: S-30)
- FR-029: Retention periods for logs, audio and memories are configurable and enforced. (tests: S-42)
- FR-030: Language is detected per utterance and the user can set a preferred response language. (tests: S-01)

## 3. Non-functional requirements
Targets are initial and must be validated by measurement.

- NFR-001 Security: TLS in transit; encryption at rest where supported. (tests: S-36)
- NFR-002 Authorization: deny by default; least privilege. (tests: S-03, S-10)
- NFR-003 Reliability: retries only for retry-safe operations; Redis loss never loses task state. (tests: S-34)
- NFR-004 Observability: correlation IDs across client, API, worker and bridge. Content and secrets redacted by default. (tests: S-36)
- NFR-005 Privacy: retention and deletion controls. (tests: S-14, S-42)
- NFR-006 Performance: stream responses; avoid blocking API workers; non-LLM API p95 ≤ 300 ms. (tests: S-24)
- NFR-007 Portability: provider adapters isolate vendor-specific behavior. (tests: S-12)
- NFR-008 Accessibility: WCAG 2.2 AA target; keyboard navigation, contrast, screen-reader labels, reduced motion, Devanagari rendering. (tests: S-32)
- NFR-009 Recoverability: managed point-in-time recovery, RPO ≤ 15 min, RTO ≤ 4 h, restore drill before beta. (tests: S-31)
- NFR-010 Cost: quotas, rate limits and per-user budgets. (tests: S-23)
- NFR-011 Supply chain: pinned dependencies, dependency and secret scanning in CI. (tests: S-36, S-37)

## 4. Constraints
- Android background microphone and execution are restricted by OS policy; use user-started foreground sessions and push-to-talk.
- Windows UI automation needs an interactive, unlocked user session for some operations; the bridge cannot run as a Session-0 service for UI work.
- Desktop automation requires the local device to be online.
- Cloud AI outputs are untrusted and cannot bypass authorization.
- Provider capabilities, pricing and API contracts must be verified against current vendor documentation during implementation.

## 5. Assumptions
- Initial deployment serves one owner account; self-registration is disabled by default.
- Windows is the first desktop operating system.
- Android is the first mobile platform.
- Cloud AI credentials are stored only server-side.
- User explicitly pairs devices.

## 6. Acceptance criteria
- Every protected action is blocked without permission.
- Every external side effect has a durable audit event.
- A task always ends in exactly one terminal state: `SUCCEEDED`, `FAILED`, `CANCELLED`, `TIMED_OUT`, `REJECTED`, `EXPIRED` or `DENIED`. `WAITING_APPROVAL` and `CLARIFICATION_NEEDED` are non-terminal waiting states with expiry.
- UI reflects actual backend task state, including after reconnect.
- User can revoke a paired device and integration, and the revoked device cannot reconnect.
- All FR items have at least one passing test scenario, and all quality gates in the Testing Strategy are met.
