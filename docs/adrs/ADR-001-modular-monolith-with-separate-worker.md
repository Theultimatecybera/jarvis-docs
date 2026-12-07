# ADR-001: Modular monolith with separate worker deployment

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/HLD.md` §2, §8; `docs/LLD.md` §1; `docs/DEPLOYMENT.md` §4

## Context
JARVIS is initially built and operated by a solo developer for a single primary owner, yet spans REST/WebSocket APIs, orchestration, policy evaluation, memory retrieval, tool execution, scheduled jobs, and bridge communication.

## Decision
Structure the Python FastAPI backend as a **modular monolith** with strict package boundaries (`api`, `orchestrator`, `agents`, `ai/providers`, `tools`, `permissions`, `security`, `bridge_gateway`, `memory`, `integrations`, `notifications`, `database`, `workers`, `monitoring`), deployed as two separate processes/containers sharing the codebase:
1. **API service** serving HTTPS REST and WebSocket connections (`uvicorn`).
2. **Worker service** running background/scheduled tasks (`jarvis.workers.main`).

## Consequences
- **Positive:** Simple local development, atomic cross-module database transactions, clear package imports without premature microservices RPC/serialization overhead.
- **Negative:** Discipline is required to enforce module boundaries (`api` routes must contain zero business logic) so modules can be extracted later if load or trust boundaries require it.
