# JARVIS AI — Project Documentation

A cloud-intelligent, locally controlled personal AI assistant for Windows desktop and Android.

Docs version: 1.1 (revised 2026-12-06). Status: design baseline, pre-implementation.

## Product direction
- Cloud-based AI reasoning with Hindi, English and Hinglish interaction.
- Windows desktop control through a separately secured local bridge.
- Android companion for voice, task initiation, approvals, and notifications.
- Long-term memory, multi-agent workflows, knowledge retrieval, and productivity automation.
- Autonomous execution only within explicit user-approved policies.

## Documents
1. [PRD](docs/PRD.md) — what and why, scope, targets
2. [SRS](docs/SRS.md) — numbered requirements (FR/NFR) with test traceability
3. [HLD](docs/HLD.md) — architecture, trust boundaries, decisions
4. [LLD](docs/LLD.md) — state machines, envelope, executor, error codes
5. [Database Design](docs/DATABASE_DESIGN.md) — tables, enums, retention
6. [API Specification](docs/API_SPECIFICATION.md) — REST and WebSocket contract
7. [Agent Design](docs/AGENT_DESIGN.md) — agents, allowlists, injection defense
8. [Tool Registry](docs/TOOL_REGISTRY.md) — tools, risk levels, approval object
9. [Voice System](docs/VOICE_SYSTEM.md)
10. [Memory System](docs/MEMORY_SYSTEM.md)
11. [Security Design](docs/SECURITY_DESIGN.md) — threat model T-xx mapped to tests
12. [UI/UX Design](docs/UI_UX_DESIGN.md)
13. [Testing Strategy](docs/TESTING_STRATEGY.md) — scenarios S-xx
14. [Deployment](docs/DEPLOYMENT.md)
15. [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md)

## Single source of truth (which document owns what)
| Topic | Owner | Others must match |
|---|---|---|
| Tool IDs, risk levels, approval object, path policy | Tool Registry | Agent Design, LLD, Testing |
| Task/step/approval states, error codes, envelope, executor | LLD | Database, API, UI, Testing |
| Tables, enums, retention | Database Design | Memory, API, LLD |
| Endpoints and events | API Specification | UI, Voice, LLD |
| Requirement IDs (FR/NFR) | SRS | Testing, Roadmap |
| Threat IDs (T-xx) | Security Design | Testing |
| Test scenario IDs (S-xx) | Testing Strategy | SRS, Security |
| Agent allowlists (must be a subset of the registry) | Agent Design | Tool Registry |

Change control: when you change an owned item, update every document in the "Others must match" column in the same commit. `tools/check_docs.py` (if you keep it in the repo) verifies the cross-references.

## Recommended implementation order
Foundation and authentication → chat (desktop and Android shells together) → voice → memory → policy/approval/emergency stop → desktop bridge → agents → integrations and knowledge → hardening. Observability, security tests and the evaluation harness start in Phase 0/1 and run continuously.

## Glossary
- **Bridge**: the local Windows process that is the only route to PC actions.
- **Envelope**: signed, scoped, expiring message that carries one tool call to the bridge.
- **Approval**: one-time authorization bound to the exact tool, arguments, target, device and expiry.
- **Taint**: flag on a task whose context contains untrusted content (web, email, documents, repositories).
- **Step-up**: fresh strong authentication (passkey/biometric) required for L3 and other high-impact actions.
- **Emergency stop**: global switch that cancels eligible work and blocks further dispatch.

## Important principle
The AI model proposes plans and tool calls. A deterministic policy engine authorizes them. The local desktop bridge independently validates every local action. The model must never approve its own actions, and a spoken or retrieved instruction can never approve an action.
