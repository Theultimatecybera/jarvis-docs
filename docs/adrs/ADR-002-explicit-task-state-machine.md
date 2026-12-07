# ADR-002: Explicit task state machine

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/HLD.md` §6; `docs/LLD.md` §5; `docs/SRS.md` §6

## Context
Autonomous or agentic frameworks often hold task state implicitly in memory or opaque graph checkpoints, making approval pauses, step-level re-authorization, cooperative cancellation, and crash recovery fragile.

## Decision
Implement an **explicit deterministic state machine** persisted in PostgreSQL (`tasks`, `task_steps`, `approvals`) with server-side transition validation and compare-and-set status updates inside transactions. Any agent reasoning framework (e.g., LangGraph) may only operate inside a single bounded reasoning step and is never the source of truth for task state.

## Consequences
- **Positive:** Every task ends in exactly one terminal state (`SUCCEEDED`, `FAILED`, `CANCELLED`, `TIMED_OUT`, `REJECTED`, `EXPIRED`, `DENIED`), and `RUNNING → POLICY_CHECK` enforces policy before every step.
- **Negative:** More upfront schema and transition-guard code than an ad-hoc agent loop.
