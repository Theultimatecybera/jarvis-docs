# High-Level Design (HLD)

## 1. Architecture principles
1. Cloud-intelligent, locally controlled.
2. Model proposes; policy engine authorizes.
3. Desktop bridge is the only route to local PC actions.
4. Clients never hold provider master keys.
5. Tools are allowlisted and typed.
6. Every task is traceable and cancellable where feasible.
7. Untrusted by default: model output, web, email, documents and tool results are data, and tasks that touch them are tainted.
8. Fail closed: if policy, device, schema or signature checks cannot be completed, the action does not run.
9. Postgres is the source of truth; Redis can be lost without losing tasks.

## 2. Logical components
- Desktop client: Tauri shell, React UI, local IPC to the bridge.
- Android client: React Native UI, push notifications, secure device storage.
- API gateway: REST, WebSocket, authentication, rate limiting.
- Orchestrator: intent routing, planning, workflow state, agent selection, clarification.
- AI adapters: provider-neutral chat, tool calling, embeddings, transcription and speech.
- Agent services: personal, research, coding, browser, desktop, memory, productivity, vision, communication, system.
- Policy service: permission checks, approval requirements, risk classification, taint overlay.
- Execution service: task queue, tool dispatch, retries and cancellation.
- Bridge gateway: cloud side of the device channel (envelope signing, nonce, device presence).
- Desktop bridge: Windows automation adapters and local enforcement.
- Cloud browser sandbox: isolated headless browser for `browser.search`, `browser.fetch`, `browser.navigate`.
- Scheduler: reminders, retention jobs, reconcilers.
- Notification service: push (FCM) for approvals, task updates and reminders.
- Ingestion pipeline: document parsing, chunking, embedding, malware/size checks.
- Secrets and token vault: integration tokens, signing keys.
- Data: PostgreSQL, pgvector, Redis, object storage.
- Observability: logs, traces, metrics, alerts.

```mermaid
flowchart LR
  subgraph Clients
    D[Desktop UI - Tauri/React]
    A[Android - React Native]
  end
  D & A -->|HTTPS/WSS| G[API gateway]
  G --> O[Orchestrator]
  O --> AI[AI adapters]
  O --> P[Policy service]
  O --> M[Memory/Knowledge]
  O --> Q[(Postgres + Redis queue)]
  Q --> W[Workers]
  W -->|cloud tools| CB[Cloud browser sandbox / integrations]
  W --> BG[Bridge gateway]
  BG -->|outbound WSS, signed envelopes| B[Desktop bridge - user session]
  B --> OS[Windows apps and files]
  D -.local IPC.-> B
  G --> N[Notification service] --> A
```

## 3. Deployment topology
Clients connect outbound to the cloud API over HTTPS/WSS.
Desktop bridge maintains an authenticated outbound channel. Do not expose RDP, raw shell, or an unauthenticated local-control port to the public internet.
Cloud workers execute cloud-safe tools. Local tools are dispatched to the paired desktop bridge.

Windows bridge runtime (corrects the earlier "dedicated local service" wording): Windows services run in Session 0 and cannot drive the interactive desktop, so UI Automation from a service does not work. The bridge is therefore a signed background process that runs unelevated in the signed-in user's session, started at logon, with a tray icon showing connection state and an emergency stop control. The Tauri UI talks to it over a named pipe whose ACL allows only the current user. The bridge never requests UAC elevation.

## 4. Trust boundaries
- TB1: Client ↔ Cloud API.
- TB2: Cloud AI provider ↔ Orchestrator.
- TB3: Orchestrator ↔ Tool execution.
- TB4: Cloud ↔ Desktop bridge.
- TB5: User documents/web content ↔ AI context.
- TB6: Desktop bridge ↔ Windows OS and user files.
- TB7: Cloud browser sandbox ↔ public internet.
Treat all model output, webpage content, uploaded files and tool results as untrusted input.

## 5. Core request flow
1. Authenticate user/device.
2. Normalize request and detect language per utterance.
3. Check user budget and emergency-stop flag.
4. Retrieve scoped conversation and memory context (wrapped as data with provenance).
5. Ask planner for structured plan; if ambiguous and high-impact, create a clarification instead.
6. Validate plan schema, tool names and the agent's allowlist.
7. Policy-check each step (risk, scopes, constraints, taint).
8. Create approval request if required; notify the user.
9. Dispatch approved steps (signed envelope for desktop tools).
10. Validate tool results against the output schema.
11. After each step, re-enter policy check for the next step. Persist task state and audit events transactionally.
12. Respond to client with the real outcome.

Phone-to-PC sequence:
```mermaid
sequenceDiagram
  participant Ph as Android
  participant API as API/Orchestrator
  participant Pol as Policy
  participant BG as Bridge gateway
  participant Br as Desktop bridge
  Ph->>API: POST /tasks (Idempotency-Key)
  API->>Pol: check step (tool, args, taint)
  Pol-->>API: REQUIRE_APPROVAL
  API-->>Ph: push approval.required
  Ph->>API: approve (approval_id, args_hash)
  API->>BG: signed envelope (nonce, exp 120s)
  BG->>Br: envelope over WSS
  Br->>Br: verify signature, nonce, expiry, args_hash, local allowlists
  Br-->>BG: signed result
  BG-->>API: validated result
  API-->>Ph: task.updated SUCCEEDED
```

## 6. Technology choices and decisions
| Area | Choice |
|---|---|
| Desktop UI | Tauri 2 + React + TypeScript (strict CSP, no remote scripts, minimal Tauri capability allowlist) |
| Android | React Native + TypeScript |
| Backend | Python + FastAPI |
| Workflow | Custom explicit state machine persisted in Postgres (ADR-002). LangGraph may be used only inside an agent's reasoning loop, never as the task source of truth. |
| Database | PostgreSQL + pgvector |
| Queue | Postgres transactional outbox + Redis-backed worker (Celery or Arq); a reconciler requeues stale work (ADR-003) |
| Storage | Private S3-compatible object storage |
| Browser automation | Playwright (cloud sandbox profile has no user cookies; desktop automation profile is separate from the user's main browser profile) |
| Windows automation | UI Automation (pywinauto/uiautomation or Rust windows crate) in the user-session bridge (ADR-004) |
| Push | Firebase Cloud Messaging for Android |
| Monitoring | OpenTelemetry + Sentry with content scrubbing |

Architecture decisions to record as ADRs in Phase 0 (all start as Proposed):
- ADR-001 Modular monolith with separate worker deployment.
- ADR-002 Explicit task state machine.
- ADR-003 Postgres source of truth with outbox.
- ADR-004 Bridge runtime and user-session model.
- ADR-005 Provider-neutral AI adapter interface.
- ADR-006 Ed25519 signed envelopes with server key rotation.
- ADR-007 Managed OIDC provider with passkeys.

## 7. Failure modes
| Failure | Expected behavior |
|---|---|
| Redis down or flushed | Workers stop; on recovery the reconciler requeues from Postgres; no duplicate side effects (idempotency) |
| Bridge offline | Desktop steps fail with `DEVICE_OFFLINE`; no silent queuing |
| AI provider down | Text-only fallback or second provider; honest degraded message |
| DB failover | API returns retryable errors; no partial state transitions (transactions) |
| Clock skew on device | Envelope rejected beyond tolerance with a clear error |
| Push delivery fails | In-app pending approvals still visible; approvals expire safely |

## 8. Scaling strategy
Start as a modular monolith with separately deployable workers. Split services only when load, security boundaries or team ownership justify it. Avoid premature microservices.
