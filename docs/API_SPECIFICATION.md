# API Specification

Base URL: `/api/v1`
Transport: HTTPS REST; authenticated WebSocket for streaming.
All endpoints require authentication unless explicitly marked public.

## 0. Conventions
- JSON bodies, UTC ISO 8601 timestamps, UUID identifiers.
- Header `Idempotency-Key` (UUID) is required on `POST /tasks`, `POST /conversations/{id}/messages`, approval decisions and other side-effecting POSTs. Same key and same body returns the original response; same key and different body returns `IDEMPOTENCY_CONFLICT`.
- Lists use cursor pagination: `?limit=50&cursor=...`; the response includes `next_cursor`.
- Rate limits are returned in `RateLimit-*` headers; exceeding them returns `RATE_LIMITED`.
- Endpoints marked "step-up" require a fresh step-up assertion (`POST /auth/step-up`), passed via the `X-Step-Up-Token` request header.
- Public endpoints: `GET /healthz`, `GET /readyz` (no data beyond status). Metrics and admin endpoints are not public.

## 1. Authentication and devices
- POST `/auth/register` — create account (disabled by default; single-owner setup only).
- POST `/auth/login` — authenticate.
- POST `/auth/refresh` — rotate refresh token (reuse revokes the session family). Refresh tokens use the opaque `<user_id>.<secret>` format so the server can bind PostgreSQL RLS (`app.user_id`) before verifying the SHA-256 `refresh_token_hash`.
- POST `/auth/logout` — revoke current session.
- POST `/auth/step-up` — passkey/biometric assertion; returns a short-lived step-up token.
- POST `/auth/ws-ticket` — single-use 30 s ticket for opening the WebSocket (no tokens in URLs).
- GET `/me`, PATCH `/me` — profile and locale.
- GET `/devices` — list paired devices.
- POST `/devices/pair` — begin pairing (from an authenticated session); returns one-time token and QR payload.
- POST `/devices/pair/confirm` — new device submits the token and its public key.
- GET `/devices/{device_id}` — device detail and presence.
- DELETE `/devices/{device_id}` — revoke device.

## 2. Conversations
- POST `/conversations`
- GET `/conversations`
- GET `/conversations/{id}`
- PATCH `/conversations/{id}` — rename, archive.
- GET `/conversations/{id}/messages`
- POST `/conversations/{id}/messages`
- DELETE `/conversations/{id}`

Message request:
```json
{
  "client_message_id": "7d0c8a3e-0000-4000-8000-000000000001",
  "content": "Jarvis, open my project",
  "input_mode": "text",
  "language_hint": "auto"
}
```
`input_mode`: `text` or `voice`. `language_hint`: `auto`, `hi`, `en`, `hi-Latn`.

## 3. Tasks, approvals, safety
- POST `/tasks` — create task.
- GET `/tasks/{task_id}` — task status.
- GET `/tasks/{task_id}/steps` — steps and their outcomes.
- GET `/tasks` — list tasks with filters (`status`, `from`, `to`).
- POST `/tasks/{task_id}/cancel` — request cancellation.
- GET `/approvals?status=PENDING` — pending approvals.
- GET `/approvals/{approval_id}`
- POST `/tasks/{task_id}/approve` — approve a pending action.
- POST `/tasks/{task_id}/reject` — reject a pending action.
- POST `/emergency-stop` — set the emergency stop.
- DELETE `/emergency-stop` — resume (step-up).

Approval decision request:
```json
{
  "approval_id": "b1c7e0de-0000-4000-8000-000000000002",
  "args_hash": "sha256:9f2c...",
  "decision_reason": "optional"
}
```
The client echoes the `args_hash` it displayed; if the server's current hash differs, the call fails with `APPROVAL_MISMATCH`. L3 approvals also require a step-up token. Approving an expired, consumed or invalidated approval fails with `APPROVAL_EXPIRED`, `APPROVAL_MISMATCH` or `CONFLICT`.

## 4. Memory
- GET `/memory?q=...&category=...`
- GET `/memory/{memory_id}`
- POST `/memory`
- PATCH `/memory/{memory_id}`
- DELETE `/memory/{memory_id}`
- POST `/memory/{memory_id}/confirm` and `/reject` — pending proposals.
- DELETE `/memory?category=...` — clear a category (step-up); `DELETE /memory?all=true` clears everything (step-up).
- POST `/memory/export`

## 5. Voice
- POST `/voice/sessions` — create short-lived voice session (returns session_id, scoped ephemeral credential, transport, expires_at).
- DELETE `/voice/sessions/{session_id}` — close session.
- POST `/voice/transcriptions` — transcription fallback.
- POST `/voice/speech` — speech synthesis fallback.

Voice provider credentials must be short-lived and scoped. Never expose a permanent server API key to a client.

## 6. Knowledge
- POST `/documents` — upload or request upload URL.
- GET `/documents`
- GET `/documents/{id}`
- DELETE `/documents/{id}`
- POST `/knowledge/search`

## 7. Integrations, reminders, projects
- GET `/integrations`
- POST `/integrations/{provider}/connect` (OAuth with PKCE)
- POST `/integrations/{provider}/callback`
- DELETE `/integrations/{provider}`
- GET/POST `/reminders`, DELETE `/reminders/{id}`
- GET/POST `/projects`, PATCH/DELETE `/projects/{id}`

## 8. Agents, tools and permissions
- GET `/agents` — agent definitions and status.
- GET `/tools` — registry (read-only).
- GET `/tool-permissions`
- PUT `/tool-permissions/{tool_id}` — set permission level and constraints (cannot loosen below the tool's risk floor).

## 9. Activity, usage, settings, data
- GET `/activity`, GET `/activity/{id}` — execution logs (redacted).
- GET `/usage`, GET `/usage/budget`, PUT `/usage/budget`.
- GET `/settings`, PATCH `/settings` — language, memory capture, proactive notifications, audio retention, retention days, wake word.
- POST `/push/tokens`, DELETE `/push/tokens/{id}`.
- POST `/account/export` — full data export.
- DELETE `/account` — delete all data (step-up).

## 10. WebSocket
`/ws/v1/session` (user clients, opened with a ticket)
Events:
- client: `message.create`, `task.cancel`, `voice.activity`, `session.ping`
- server: `message.delta`, `task.updated`, `approval.required`, `approval.decided`, `tool.progress`, `voice.transcript`, `device.status`, `emergency_stop.changed`, `memory.proposal`, `error`

Each event includes event_id, seq (monotonic per connection), timestamp, conversation_id or task_id, and payload. Validate every event against a schema. On reconnect the client sends `last_event_id` and the server replays missed `task.updated` and `approval.required` events, so UI state always reflects the backend.

`/ws/v1/bridge` (desktop bridge only): authenticated with device credentials; carries signed task envelopes down and signed results, heartbeats and `bridge.estop` acknowledgements up. Not usable with user tokens.

## 11. Standard response and errors
Use JSON with `request_id`, `data`, and optional `error`.
Errors include stable code, safe user-facing message and retryable boolean. Codes and HTTP statuses are defined in the LLD error table.
```json
{
  "request_id": "req_01HZ...",
  "data": null,
  "error": {
    "code": "APPROVAL_EXPIRED",
    "message": "This approval has expired. Ask me to run the action again.",
    "retryable": false
  }
}
```
Do not expose stack traces, secrets or provider raw error payloads.
