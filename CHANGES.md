# What changed in the JARVIS docs (v1.0 to v1.1)

All 16 files were kept in the same structure. Correct content was preserved; the items below were fixed or added.

## Wrong or contradictory, now fixed
| Where | Problem | Fix |
|---|---|---|
| HLD | Bridge described as a "dedicated local service". A Windows service runs in Session 0 and cannot drive the desktop UI. | Bridge is an unelevated user-session process (tray app) with named-pipe IPC; Tauri UI is separate. |
| PRD / Agent Design / Roadmap | PRD said V1 has five agents, Agent Design listed ten as "initial", Roadmap built five. | Three tiers: 5 core (Phase 6), 3 with integrations (Phase 7), 2 post-V1. |
| Memory vs Database | Memory doc used `category`, database used `memory_type`. | One name, `category`, with enum `episodic/semantic/project`; working memory is not persisted. |
| LLD | Task state machine allowed approval only before the first step, had no clarification, denial or cancel paths. | Full loop `RUNNING → POLICY_CHECK` per step, plus `CLARIFICATION_NEEDED`, `DENIED`, cancel edges, step and approval state machines. |
| SRS | Said a task can end "awaiting approval". | Terminal vs waiting states separated. |
| Tool Registry | `browser.navigate` had two locations; agents referenced tools that did not exist (memory, repo, git, vision, system, file.create, etc.). | One location per tool; 39 tools, all on at least one agent allowlist. |
| Database | `messages` and `task_steps` had no `user_id` (RLS needed joins); approvals lacked args hash, nonce, step, device; no embedding dimension. | Added columns, `vector(N)` plus `embedding_model`, all user tables carry `user_id`. |
| API | Approval endpoint ambiguous when several approvals pending; no tokens-in-URL protection for WebSocket. | `approval_id` + echoed `args_hash`; single-use WS ticket. |
| Roadmap | Push notifications in Phase 7 although approvals need them in Phase 4/5; security, observability and usage tracking deferred to Phase 8; Android task initiation missing from the bridge phase. | Moved and made continuous; added risk spikes and a part-time multiplier. |
| UI/UX | Inter has no Devanagari glyphs; no text, border or focus tokens; violet accent was 4.01:1 on the elevated surface. | Noto Sans Devanagari fallback, added tokens, accent lightened to `#8A7FFF` (4.92:1). |
| Deployment | `.env.example` list incomplete (no signing key ref, push, CORS, budget, embedding, voice, telemetry). | Full placeholder file, health endpoints, CI/CD, rollback. |

## Missing pieces now filled
- Signed envelope spec (Ed25519, nonce, 120 s expiry, args hash, key rotation) and bridge verification steps.
- Emergency stop (server flag, bridge message, local hotkey, step-up to resume).
- Taint tracking and exact-data approval for egress tools; quarantined summarization; no auto-loaded remote content.
- Policy decision algorithm with ordered rules; permission levels (`DISABLED/AUTO/PRE_APPROVED/ASK_EACH_TIME`) tied to risk floors.
- Voice can never approve L2/L3; voice session states; latency and corpus targets.
- Windows path attack list (UNC, alternate data streams, reserved names, 8.3 names, junctions); command profile definition; undo journal.
- Threat model T-01 to T-19 each mapped to tests; 42 test scenarios S-01 to S-42; every FR/NFR mapped to tests.
- New tables: `user_settings`, `sessions`, `device_pairings`, `tool_definitions`, `push_tokens`, `voice_sessions`, `user_budgets`, `idempotency_keys`, `deletion_jobs`, `conversation_summaries`, `projects`; audit hash chain.
- New endpoints: emergency stop, approvals list, step-up, WS ticket, settings, usage and budgets, activity, tool permissions, agents, reminders, projects, push tokens, account export/delete, pairing confirm, bridge WebSocket.
- Measurable targets in PRD/SRS (initial hypotheses to validate), retention defaults, memory ranking and expiry rules, agent step and time limits, ADR list, failure-mode table.

## How it was checked
`tools/check_docs.py` (run with `python3 -I tools/check_docs.py .`) verifies: tool IDs vs agent allowlists, error codes and states across LLD/DB/API/SRS, memory enums, FR/NFR/threat to test traceability, README links, agent tiers vs roadmap, required design elements, WCAG contrast of UI tokens, and markdown hygiene. Iteration 1 found 3 issues (1 real contrast failure, 1 checker bug, so 2 doc-visible), iteration 2: all checks pass.

Limits of the check: it proves the documents agree with each other, not that the design is correct for the real world. Numbers (latency, RPO/RTO, ranking weights, budgets) are starting points, and provider capabilities (Hinglish speech, realtime voice, pricing) must be verified against current vendor documentation in the Phase 0 spikes.

## Decisions still yours
1. Realtime voice/STT/TTS provider (Phase 0 Hinglish spike decides).
2. Managed OIDC provider vs self-hosted.
3. Bridge runtime: Python vs Rust.
4. Monthly budget and per-task cost cap.
5. Product name before any public release ("JARVIS" belongs to a third party).
6. Scope: this is a large plan for one developer; the roadmap now says to build a thin end-to-end slice first and cut P1 breadth, never P0 security items, if time runs short.

## Phase 1 doc alignments (2026-12-07)
- Documented the `<user_id>.<secret>` opaque refresh token format (for fail-closed `app.user_id` RLS lookup) in `docs/API_SPECIFICATION.md` and `docs/SECURITY_DESIGN.md`.
- Tracked deferred foreign key migrations (`execution_logs.task_id`, `usage_records.task_id` in Phase 4; `conversations.project_id` in Phase 7) in `docs/DEVELOPMENT_ROADMAP.md`.
- Updated `docs/DEPLOYMENT.md` §2 to defer local S3-compatible object storage emulation to Phase 7 (noting MinIO public images are no longer available) and listed Phase 7 evaluation candidates in `docs/adrs/README.md`.
