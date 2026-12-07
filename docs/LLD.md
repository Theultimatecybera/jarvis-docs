# Low-Level Design (LLD)

## 1. Backend package boundaries
- api: REST and WebSocket routes; no business logic.
- orchestrator: planning, clarification and workflow state.
- agents: domain-specific task strategies.
- ai/providers: provider adapters.
- tools: typed tool implementations and registry.
- permissions: policy decisions and approvals.
- security: envelope signing, key management, step-up, redaction.
- bridge_gateway: device channel, presence, nonce handling.
- memory: memory lifecycle and retrieval.
- integrations: OAuth flows, email and calendar clients.
- notifications: push delivery.
- database: models, repositories and migrations.
- workers: asynchronous and scheduled jobs (executor, scheduler, reconciler, retention, ingestion).
- monitoring: traces, metrics and structured logs.

## 2. Agent contract
Each agent receives a validated request and returns a validated result.
Request fields: task_id, user_id, instruction, scoped_context, allowed_tool_ids, max_steps, deadline, tainted (bool).
Result fields: task_id, status, structured_output, error_code, retryable.
Agents must declare their allowed tool IDs and must not dynamically create tools. Agents never call each other; delegation goes through the orchestrator.

## 3. Planner output
The planner returns JSON validated against a schema. Unknown fields and unknown tool IDs are rejected (`INVALID_PLAN`).
```json
{
  "goal": "Open project folder and list files",
  "needs_clarification": false,
  "clarifying_question": null,
  "steps": [
    {"step_index": 0, "agent": "desktop", "tool_id": "app.launch",
     "args": {"app_id": "vscode", "path": "D:\\projects\\jarvis"}, "depends_on": []},
    {"step_index": 1, "agent": "desktop", "tool_id": "file.list",
     "args": {"path": "D:\\projects\\jarvis"}, "depends_on": [0]}
  ]
}
```
Maximum 40 steps per task. Dependencies must form a DAG. Steps run in index order unless `depends_on` permits parallelism for L0 cloud tools only.

## 4. Orchestrator state
ConversationState:
- conversation_id
- user_id
- current_message
- language
- retrieved_memories
- plan
- current_step
- approval_ids
- tool_results
- task_status
- token_usage
- tainted
- clarification
- budget_remaining

Do not store secrets or unrestricted raw credentials in workflow state. Workflow state is reconstructible from Postgres.

## 5. State machines
### Task state machine
```
CREATED → PLANNING
PLANNING → CLARIFICATION_NEEDED | POLICY_CHECK | FAILED
CLARIFICATION_NEEDED → PLANNING (user answered) | EXPIRED | CANCELLED
POLICY_CHECK → WAITING_APPROVAL (when required) | QUEUED (allowed) | DENIED
WAITING_APPROVAL → QUEUED (approved) | REJECTED | EXPIRED | CANCELLED
QUEUED → RUNNING | CANCELLED
RUNNING → POLICY_CHECK (next step) | SUCCEEDED | FAILED | CANCELLED | TIMED_OUT
```
Terminal states: `SUCCEEDED`, `FAILED`, `CANCELLED`, `TIMED_OUT`, `REJECTED`, `EXPIRED`, `DENIED`.
The earlier single pass (approval only before the first step) is replaced by the loop RUNNING → POLICY_CHECK so every step is checked and may need its own approval.
Transitions must be validated server-side and persisted transactionally (compare-and-set on status inside the transaction).

### Step states
`PENDING`, `WAITING_APPROVAL`, `QUEUED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `SKIPPED`, `CANCELLED`, `TIMED_OUT`. Task status is derived from step progress and persisted with it.

### Approval states
`PENDING` → `APPROVED` | `REJECTED` | `EXPIRED` | `INVALIDATED`; `APPROVED` → `CONSUMED` (at dispatch, one time). `INVALIDATED` happens when arguments, target, device or tool version change. Default TTL: 10 minutes for L1/L2, 2 minutes for L3 (plus step-up).

## 6. Policy decision algorithm
Inputs: user, device, agent allowlist, tool definition, normalized arguments, taint flag, permission record, emergency-stop flag, budget.
Evaluate in order; first match wins:
1. Emergency stop active → DENY `EMERGENCY_STOP_ACTIVE`.
2. Tool unknown, disabled, or not on the agent allowlist → DENY `TOOL_NOT_FOUND` or `PERMISSION_DENIED`.
3. Arguments fail the JSON schema → DENY `INVALID_TOOL_INPUT`.
4. Desktop tool and device revoked → DENY `DEVICE_REVOKED`; device offline → fail step `DEVICE_OFFLINE`.
5. Scope or resource constraints fail (path, app, domain, recipient) → DENY `PERMISSION_DENIED`.
6. Budget or quota exhausted → DENY `QUOTA_EXCEEDED`.
7. Risk floor: L3 → REQUIRE_APPROVAL with step-up (or DENY if the tool is `DISABLED`); L2 → REQUIRE_APPROVAL; L1 → ALLOW only if permission is `PRE_APPROVED`, constraints match and the task is not tainted, else REQUIRE_APPROVAL; L0 → ALLOW if the scope is granted.
8. Taint overlay: tainted task and the tool has `egress=true` → REQUIRE_APPROVAL regardless of pre-approval, and the approval shows the exact data that would leave.
Users can make permissions stricter than the risk floor, never looser (AUTO is valid only for L0, `PRE_APPROVED` only for L1).
The decision and reasons are written to `execution_logs`.

## 7. Tool executor pipeline
1. Load tool definition and version; reject unregistered tools.
2. Validate input against the JSON schema and normalize arguments.
3. Run the policy decision; create and wait for approval if required.
4. Check idempotency (key = task_id + step_index + args_hash).
5. Write the execution record (`STARTED`) in the same transaction as the step transition.
6. Check cancellation and emergency stop.
7. Dispatch: cloud tool in-process worker, or desktop tool as a signed envelope.
8. Enforce timeout.
9. Validate output against the output schema (`INVALID_TOOL_OUTPUT` on mismatch).
10. Record completion and outcome, append the audit event, update state.
11. Never report success unless step 9 passed.

A tool definition includes:
- tool_id and version
- description
- JSON input schema
- output schema
- risk level
- required scopes
- resource constraints
- timeout and rate limit
- retry policy
- idempotency support
- egress flag (data can leave the user's control)
- execution location: cloud or desktop
- audit requirements

## 8. Device envelope and bridge protocol
Envelope fields (JSON, canonicalized per RFC 8785 before signing): envelope_id, task_id, step_id, user_id, device_id, tool_id, tool_version, args, args_hash (SHA-256 of canonical args), risk_level, approval_id and approval_nonce (when required), issued_at, expires_at (issued_at + 120 s), nonce (128-bit random), server_key_id, signature (Ed25519).

The bridge:
- authenticates using device identity and short-lived credentials over an outbound WSS connection;
- accepts only signed, scoped task envelopes and verifies signature against pinned server public keys received at pairing (key rotation through a signed key set);
- validates schema, expiry (tolerance ±30 s), nonce (persisted until expiry + tolerance) and replay protection;
- recomputes args_hash and compares;
- maps tool IDs to local implementations and applies its own local risk floor, so a cloud compromise cannot lower a risk level;
- applies local path and application allowlists;
- shows a native confirmation dialog for L3 and, if enabled, for L2;
- never accepts arbitrary shell strings from the model;
- honors the local emergency stop flag even when the cloud is unreachable;
- returns structured results signed with the device key, plus audit metadata, and keeps a local audit log.

Device private keys are stored in Windows Credential Manager/DPAPI (TPM-backed where available).

## 9. Undo journal
`file.move`, `file.copy` and `file.create` record an undo entry locally (original path, new path, checksum). An `undo_token` is returned in the result; undo is itself a registered L1 operation available for 7 days. `file.delete` only moves to the Recycle Bin in V1.

## 10. Error handling
Stable error codes (HTTP status, retryable flag):
| Code | HTTP | Retryable |
|---|---|---|
| `AUTH_REQUIRED` | 401 | no |
| `TOKEN_EXPIRED` | 401 | yes (refresh) |
| `PERMISSION_DENIED` | 403 | no |
| `APPROVAL_REQUIRED` | 409 | no |
| `APPROVAL_EXPIRED` | 410 | no |
| `APPROVAL_REJECTED` | 409 | no |
| `APPROVAL_MISMATCH` | 409 | no |
| `REPLAY_DETECTED` | 409 | no |
| `DEVICE_OFFLINE` | 503 | yes |
| `DEVICE_REVOKED` | 403 | no |
| `TOOL_NOT_FOUND` | 404 | no |
| `INVALID_TOOL_INPUT` | 422 | no |
| `INVALID_TOOL_OUTPUT` | 502 | no |
| `INVALID_PLAN` | 422 | yes (replan) |
| `CLARIFICATION_REQUIRED` | 409 | no |
| `PROVIDER_UNAVAILABLE` | 503 | yes |
| `RATE_LIMITED` | 429 | yes |
| `QUOTA_EXCEEDED` | 402 | no |
| `EXECUTION_TIMEOUT` | 504 | depends on idempotency |
| `EXECUTION_FAILED` | 500 | depends on idempotency |
| `TASK_CANCELLED` | 409 | no |
| `EMERGENCY_STOP_ACTIVE` | 423 | no |
| `VALIDATION_ERROR` | 422 | no |
| `NOT_FOUND` | 404 | no |
| `CONFLICT` | 409 | no |
| `IDEMPOTENCY_CONFLICT` | 409 | no |
| `INTERNAL_ERROR` | 500 | yes |

Never retry non-idempotent actions automatically unless a reliable deduplication mechanism exists. Error payloads carry the code, a safe user-facing message and the retryable flag; never stack traces, secrets or raw provider errors.

## 11. Cancellation and emergency stop
Cancellation is cooperative. The executor checks cancellation between steps and before dispatch. Some OS operations may not be interruptible once committed; UI must communicate this accurately ("cancel requested, current step finishing").

Emergency stop (global): sets a persisted flag on the user, cancels `QUEUED` and `WAITING_APPROVAL` steps, requests cancellation of `RUNNING` steps, blocks all new dispatch, and sends `bridge.estop` to every device. The bridge also exposes a local hotkey and tray control that set its own flag. Resume requires an explicit action with step-up authentication.

## 12. Concurrency and recovery
- Workers claim steps with `SELECT ... FOR UPDATE SKIP LOCKED`.
- One in-flight desktop step per device by default.
- Outbox rows are written in the same transaction as state changes; a dispatcher publishes them to Redis.
- Reconciler (every minute): requeues `QUEUED` steps with no live lease, times out stale `RUNNING` steps, expires old approvals and clarifications.
- Every dispatch is idempotent on (task_id, step_index, args_hash).

## 13. Logging
Structured JSON logs with request_id, task_id, device_id and tool_id. Redact secrets and message content by default; never log raw audio. Audit events are appended to `execution_logs` with a per-user hash chain.
