# ADR-003: Postgres source of truth with outbox

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/HLD.md` §1, §6, §7; `docs/DATABASE_DESIGN.md` §1; `docs/LLD.md` §12

## Context
Redis is fast for pub/sub, rate limiting, WebSocket tickets, and worker wakeups, but treating Redis as durable state risks losing tasks or duplicating side effects on cache flush or restart (S-34).

## Decision
Use **PostgreSQL (+ pgvector)** as the sole authoritative system of record for users, conversations, messages, tasks, steps, approvals, idempotency keys, usage records, and audit hash chains. Queue notifications use a Postgres transactional outbox dispatched to Redis, paired with a periodic reconciler that requeues stale work from Postgres if Redis is flushed or restarted.

## Consequences
- **Positive:** Redis can be completely lost or restarted without losing committed conversations, tasks, or audit trails.
- **Negative:** Slightly higher DB write volume for outbox/state checkpoints and periodic reconciler polling.
