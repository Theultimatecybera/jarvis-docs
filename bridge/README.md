# Desktop Bridge (Phase 5)

The Windows desktop bridge will be implemented in **Phase 5** (`docs/DEVELOPMENT_ROADMAP.md`).
It runs unelevated in the signed-in Windows user's session (not Session 0) and connects outbound over WSS to `/ws/v1/bridge`.
In Phase 0/1 this directory is reserved as part of the monorepo layout.
