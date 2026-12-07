# Architecture Decision Records (ADRs)

All initial Phase 0 ADRs begin with status **Proposed** per `docs/HLD.md` §6 and `docs/DEVELOPMENT_ROADMAP.md`.

- [ADR-001: Modular monolith with separate worker deployment](ADR-001-modular-monolith-with-separate-worker.md)
- [ADR-002: Explicit task state machine](ADR-002-explicit-task-state-machine.md)
- [ADR-003: Postgres source of truth with outbox](ADR-003-postgres-source-of-truth-with-outbox.md)
- [ADR-004: Bridge runtime and user-session model](ADR-004-bridge-runtime-and-user-session-model.md)
- [ADR-005: Provider-neutral AI adapter interface](ADR-005-provider-neutral-ai-adapter-interface.md)
- [ADR-006: Ed25519 signed envelopes with server key rotation](ADR-006-ed25519-signed-envelopes-with-key-rotation.md)
- [ADR-007: Managed OIDC provider with passkeys](ADR-007-managed-oidc-provider-with-passkeys.md)

## Client Runtime Notes

### Android Runtime: Expo Development Build (`expo prebuild`)
- **Decision**: Use **Expo development builds** (`expo-dev-client` + `expo prebuild` Continuous Native Generation) rather than Expo Go or bare React Native from scratch.
- **Reason**: Later roadmap phases require custom native Android capabilities—Android Keystore secure token storage (Phase 1 via `expo-secure-store`), Firebase Cloud Messaging push notifications (Phase 4/5), and a microphone foreground service for push-to-talk voice sessions (Phase 2/9). Expo Go cannot load custom native modules, while Expo dev builds with `prebuild` give a solo developer reproducible native `android/` Gradle projects with config plugins while still allowing custom native Kotlin/Java modules when needed.

## Deferred Phase 7 Infrastructure Notes

### Local Object Storage Emulator (Phase 7 — No Replacement Selected Yet)
- **Status**: Deferred to Phase 7 (document ingestion & object storage). Phase 1 does not use object storage, and MinIO's public Docker Hub images (`minio/minio`, `minio/mc`) are no longer available.
- **Candidates to evaluate in Phase 7**:
  - **RustFS**
  - **SeaweedFS** (S3 gateway mode)
  - **Garage**
  - **LocalStack** (S3 service)
- **Verification rule**: Do not commit to a specific replacement before Phase 7; each candidate's image availability, license, S3 compatibility (presigned URLs, bucket ACLs), and operational limits must be **verified against current vendor docs** at Phase 7 start.
