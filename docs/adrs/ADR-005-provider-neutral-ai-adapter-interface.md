# ADR-005: Provider-neutral AI adapter interface

- **Status:** Proposed
- **Date:** 2026-12-07
- **References:** `docs/HLD.md` §2, §6; `docs/PRD.md` §9, §11; `docs/SRS.md` §3 NFR-007, §4

## Context
JARVIS must support Hindi (Devanagari), English, and Hinglish interactions while avoiding vendor lock-in, protecting API keys server-side, tracking token/cost usage accurately (`usage_records`), and failing honestly when a provider is unavailable (S-12).

## Decision
Define a strict **provider-neutral `AIProvider` interface** in `backend/src/jarvis/ai/providers/` covering streaming chat deltas, structured completion, and usage reporting. Implement:
1. `MockAIProvider` for deterministic local development, offline testing, and CI evaluations.
2. `OpenAICompatibleAIProvider` (HTTP/SSE over `httpx`) as the initial concrete cloud adapter configured purely via server-side environment variables (`AI_PROVIDER`, `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`).

## Vendor Verification Note
All vendor-specific API endpoint paths, model IDs, token pricing tables, rate limits, and Hinglish/Devanagari quality benchmarks **must be verified against current vendor documentation** during configuration and Phase 0/2 provider evaluation spikes; no vendor pricing or capability claims are hardcoded as authoritative facts.

## Consequences
- **Positive:** Swapping or adding cloud providers (e.g., Gemini, Anthropic, or self-hosted endpoints) requires zero changes to `api` or `orchestrator`.
- **Negative:** Provider-specific advanced features (e.g., realtime voice transports) require dedicated capability interfaces in Phase 2.
