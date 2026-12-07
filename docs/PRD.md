# Product Requirements Document (PRD)

## 1. Product summary
JARVIS is a personal AI assistant available on Windows desktop and Android. It combines cloud-based language intelligence with local, permission-controlled device execution.

Naming note: "JARVIS" is a fictional character name owned by a third party. It is fine as an internal codename. Choose a distinct product name before any public release, store listing or distribution.

## 2. Goals
- Natural Hindi, English, and Hinglish interaction (Devanagari and Roman script; mixed-language sentences).
- Persistent, user-controlled memory.
- Reliable task planning and multi-agent delegation.
- Safe Windows desktop automation.
- Mobile-to-desktop task initiation, approval and status.
- Research, coding, knowledge, and productivity assistance.
- Clear audit history and cost visibility.

## 3. Non-goals for initial release
- Unrestricted autonomous operation.
- Unattended financial transactions.
- Bypassing operating-system security controls.
- Always-on Android microphone listening.
- Replacing a full IDE or general-purpose operating system.
- Running arbitrary model-generated shell commands without validation.
- Multi-user or multi-tenant operation.
- iOS, macOS or Linux clients.
- Vision/screen understanding, smart home and proactive workflows (post-V1).

## 4. Target users
Primary: one individual using a Windows PC and Android phone.
Secondary: future multi-user support, only after tenant isolation and authorization are designed. Database and API already carry `user_id` ownership everywhere so this stays possible.

## 5. Core user journeys
### Voice task
1. User activates voice session (push-to-talk, hotkey, or opt-in wake word on desktop).
2. Speech is transcribed or processed by a realtime voice service.
3. Assistant interprets the request and retrieves relevant context.
4. If the request is ambiguous and high-impact, the assistant asks a clarifying question first.
5. Planner proposes a structured task.
6. Policy engine evaluates every action.
7. User approves actions requiring approval, by tapping Approve in the UI (a spoken "yes" is never sufficient for L2/L3).
8. Tools execute and return structured results.
9. Assistant summarizes the real outcome (including failures) and records an audit event.

### Phone-to-PC task
1. User signs in on Android and pairs the desktop (QR/one-time code, confirmed on an already signed-in device).
2. User submits a task from the phone.
3. Backend checks device availability and permissions.
4. Desktop bridge receives a signed, scoped task.
5. Bridge validates and executes locally.
6. Result is returned to the phone. If the PC is offline the task reports `DEVICE_OFFLINE` instead of queuing silently.

### Approval journey
Push notification or in-app card → open approval screen showing exact action, target, arguments, risk and expiry → Approve once / Reject / Cancel task → execution or stop. L3 needs step-up authentication.

### Emergency stop journey
User presses Emergency stop (desktop tray, hotkey, or phone). Queued and eligible running steps are cancelled, dispatch is blocked, bridge confirms. Resuming needs an explicit user action with step-up.

### Memory journey
User says "remember this" → memory stored as active. Inferred candidates (only if capture is enabled) go to a pending inbox for user confirmation. User can search, edit, delete, export.

## 6. Functional scope
- Chat and voice.
- Memory and knowledge base.
- Task planner and agent runtime.
- Windows application, browser, file and terminal-profile adapters.
- Android companion and push notifications.
- Email/calendar integrations and reminders.
- Activity history, approvals, cancellation and emergency stop.
- Admin/settings screens for provider, devices, privacy and permissions.

## 7. Quality goals
- No false success claims.
- All side effects auditable.
- Idempotent task submission where possible.
- Secure device pairing and revocation.
- Graceful provider and device failure.
- User can inspect, export and delete stored data.
- Accessible, responsive UI.

## 8. Success measures
Targets below are initial hypotheses; calibrate them after the Phase 0 spikes and the first test corpus.

| Measure | Initial target |
|---|---|
| Voice intent success on test corpus | ≥ 90% overall; ≥ 85% for each of Hindi, English, Hinglish |
| Task completion rate (core categories) | ≥ 85% |
| Text response: first token | p50 ≤ 1.5 s, p95 ≤ 4 s |
| Voice: end of speech to first audio | p50 ≤ 2 s, p95 ≤ 4 s |
| Phone-to-PC dispatch (device online) | p95 ≤ 3 s |
| Tool error and retry rates | tracked per tool, alert on regression |
| Approval rejection rate | tracked; high rate means poor planning |
| Cost per completed task | tracked; per-user monthly budget with alert at 80% |
| Unauthorized-action tests blocked | 100% |
| Audit coverage for side-effecting operations | 100% |
| False success reports in evaluation set | 0 |

## 9. Risks
- Cloud API cost and vendor dependency.
- Speech recognition errors in Hinglish.
- Desktop automation fragility (UI changes, focus, locked screen).
- Prompt injection through web pages, emails and documents.
- Excessive scope for a solo developer; mitigated by the P0/P1/P2 split and a vertical slice first.
- Android background execution restrictions and OEM battery managers.
- Provider terms, pricing or API changes (verify against vendor docs at implementation time).
- Privacy/legal: personal data handling. For single-owner use this is a personal tool; if it is ever offered to other people, review obligations under India's Digital Personal Data Protection Act, 2023 and any app-store policies first.
- Naming/trademark (see section 1).

## 10. Release strategy
V1 = P0 + P1 from the roadmap.
- P0: authentication, chat, voice, memory, policy, audit, emergency stop, desktop bridge.
- P1: five core agents (Personal, Research, Coding, Browser, Desktop), Android remote tasks and approvals, knowledge base, browser automation, and the Productivity, Communication and Memory agents delivered with integrations.
- Later (P2): Vision and System agents, smart home, advanced proactive workflows, broader integrations.

## 11. Open questions (decide via ADRs in Phase 0)
- Which realtime voice/STT/TTS provider handles Hinglish best (decide from the Phase 0 spike).
- Managed OIDC provider versus self-hosted.
- Bridge runtime (Python versus Rust).
- Monthly budget ceiling and default per-task cost cap.
