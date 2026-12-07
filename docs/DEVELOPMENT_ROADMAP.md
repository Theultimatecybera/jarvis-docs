# Development Roadmap

An ambitious solo-developer plan. The schedule is indicative; do not trade security and test coverage for dates. The week numbers assume full-time work; for part-time work multiply by about 1.5. Security, observability and evaluation are continuous activities and start in Phase 0/1; they are not deferred to Phase 8.

## Phase 0 — Scope and setup (Week 1)
- Confirm V1 requirements and non-goals.
- Create monorepo and coding standards.
- Create architecture decision records (ADR-001 to ADR-007).
- Configure linting, formatting, type checking and CI (including secret and dependency scanning).
- Create threat model (Security Design T-xx).
- Risk spikes: (1) Hinglish speech recognition and TTS quality on about 50 utterances; (2) Windows bridge outbound WSS plus UI Automation from an unelevated user-session process; (3) Android push-to-talk foreground service and push delivery.
- Evaluation harness skeleton and `.env.example`, docker-compose.

Exit: clean repository, documented decisions, passing CI, spike results recorded in ADRs.

## Phase 1 — Foundation (Weeks 2–3)
- FastAPI app and database migrations (including RLS and the audit hash chain).
- Authentication and device records.
- React desktop shell and Android shell.
- Chat API and one cloud model adapter.
- Conversation persistence.
- Observability baseline (request IDs, structured logs, OpenTelemetry), rate limiting, idempotency keys.
- Usage records and budget skeleton; settings API.
- Push token registration.

Exit: authenticated text chat on desktop and Android, with traces and usage recorded.

## Phase 2 — Voice (Weeks 4–5)
- Voice session lifecycle.
- Hindi-English speech input/output.
- Transcript display and interruption.
- Android push-to-talk.
- Voice failure fallbacks.
- Voice test corpus and first measurements.

Exit: reliable user-initiated voice interaction meeting the PRD voice targets on the corpus.

## Phase 3 — Memory (Weeks 6–7)
- Memory schema and lifecycle (including pending inbox and proposals).
- User-controlled save/edit/delete.
- Embeddings and retrieval.
- Conversation summarization.
- Privacy and retention settings and deletion jobs.

Exit: inspectable, editable memory; deletion removes vectors and derived data (S-14, S-27).

## Phase 4 — Policy and tasks (Weeks 8–9)
- Task state machine.
- Tool registry and schemas.
- Risk classification, taint tracking and egress rules.
- Approval UI and expiry, approval push notifications (moved here from the integrations phase because approvals need them).
- Step-up authentication.
- Server-side emergency stop.
- Audit logs, idempotency, cancellation and budget enforcement.
- Add foreign key constraints on `execution_logs.task_id` and `usage_records.task_id` referencing `tasks(id)` (deferred from Phase 1 migration until `tasks` exists).

Exit: no tool can execute outside policy (S-03, S-04, S-05, S-11, S-17, S-18, S-33 pass).

## Phase 5 — Desktop bridge (Weeks 10–12)
- Secure pairing and outbound connection.
- Signed envelopes, nonce store and replay protection.
- App launcher.
- Allowlisted file listing and reading.
- Safe move/copy/create operations with undo journal.
- Browser automation (cloud sandbox and desktop automation profile).
- Local command profiles.
- Local audit, local emergency stop and L3 confirmation dialog.
- Android task initiation and approvals for phone-to-PC tasks.

Exit: phone can initiate a safe task on paired Windows PC (S-06, S-07, S-15, S-16 pass).

## Phase 6 — Agents (Weeks 13–14)
- Personal agent (with reminder scheduler).
- Research agent.
- Coding agent in sandbox/worktree.
- Browser agent.
- Desktop agent.
- Bounded delegation and evaluations.

Exit: five core agents complete tested tasks through the policy engine and meet the evaluation gates.

## Phase 7 — Integrations and knowledge (Weeks 15–16)
- Document ingestion and RAG.
- Email read/draft/send and calendar read/create/update (OAuth with PKCE, minimal scopes).
- Productivity, Communication and Memory agents.
- Usage and cost dashboard.
- Add foreign key constraint on `conversations.project_id` referencing `projects(id)` (deferred from Phase 1 migration until `projects` exists).

Exit: useful personal productivity workflows (S-22, S-40, S-41 pass).

## Phase 8 — Hardening and beta (Weeks 17–18+)
- Security review and penetration testing.
- Load and failure testing (including Redis loss and provider outage).
- Backup restore test.
- Signed desktop build and Android APK.
- Documentation and onboarding.
- Limited private beta.

Exit: release candidate with known limitations documented and all quality gates in the Testing Strategy met.

## Prioritization
P0: authentication, chat, voice, memory, policy, audit, emergency stop, desktop bridge.
P1: agents, Android remote tasks, knowledge base, browser, integrations.
P2: vision, system agent, smart home, proactive workflows, advanced analytics.

Vertical slice first: reach a thin end-to-end path early (chat → plan → policy → approval → bridge `app.launch` → audited result) before widening, because the bridge and policy are the riskiest parts. If the schedule slips, cut P1 breadth (for example Communication agent or knowledge base), never P0 security items.

## Definition of done
A feature is done only when implementation, authorization, tests, audit behavior, failure handling, documentation and user-facing states are complete.
