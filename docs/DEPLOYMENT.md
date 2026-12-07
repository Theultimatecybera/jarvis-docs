# Deployment and Operations

## 1. Environments
- Local development.
- Shared staging.
- Production.

Use separate databases, credentials, storage buckets and provider keys for each environment. Staging uses synthetic data only.

## 2. Local development
Suggested services (a `docker-compose.yml` should provide them):
- FastAPI backend.
- PostgreSQL with pgvector.
- Redis.
- Worker process.
- Local object storage: any S3-compatible emulator, added in Phase 7 (note: MinIO's public Docker Hub images are no longer available).

Desktop bridge runs on the Windows host, not inside the cloud backend container.

## 3. Configuration
Provide `.env.example` with placeholders only:
```
APP_ENV=local
DATABASE_URL=postgresql://user:password@localhost:5432/jarvis
REDIS_URL=redis://localhost:6379/0
AUTH_ISSUER=https://auth.example.com/
AUTH_AUDIENCE=jarvis-api
AI_PROVIDER=provider-name
AI_API_KEY=replace-me            # server only
EMBEDDING_MODEL=model-name
VOICE_PROVIDER=provider-name
OBJECT_STORAGE_ENDPOINT=http://localhost:9000
OBJECT_STORAGE_BUCKET=jarvis-local
SECRETS_BACKEND=vault            # where integration tokens and signing keys live
ENVELOPE_SIGNING_KEY_REF=secret://jarvis/envelope-signing
PUSH_CREDENTIALS_REF=secret://jarvis/fcm
CORS_ALLOWED_ORIGINS=http://localhost:1420
DEFAULT_MONTHLY_BUDGET=replace-me
SENTRY_DSN=
OTEL_EXPORTER_OTLP_ENDPOINT=
LOG_LEVEL=INFO
```
Never commit `.env`, certificates, private keys or real tokens. Enable secret scanning in CI and a pre-commit hook.

## 4. Deployment
- Build containers with pinned dependencies and run as non-root.
- Run migrations as a controlled release step (backup first, forward-only, restore plan documented).
- Deploy API and workers separately.
- Use managed PostgreSQL and backups.
- Use private object storage.
- Configure HTTPS and secure WebSocket.
- Restrict admin endpoints (network allowlist or separate auth).
- Configure health checks (`/healthz` liveness, `/readyz` readiness including DB and Redis) and alerts.
- CI/CD: build, test, scan, push image, deploy to staging, smoke test, manual promotion to production, one-command rollback to the previous image.
- Secrets come from the secret manager at runtime, not from images.

## 5. Desktop release
- Build and sign Windows installer with a code-signing certificate; keep the signing key outside the repository and CI logs.
- Request only required OS permissions; the bridge runs unelevated in the user session and starts at logon.
- Pair device through authenticated flow.
- Provide bridge health and connection status (tray icon) and a local emergency stop.
- Support secure update (signed update manifests, Tauri updater keys) and rollback.
- Ship the bridge, UI and profile files with integrity checks.

## 6. Android release
- Build signed APK for initial private testing; use an Android App Bundle if a store release is ever planned.
- Protect tokens with platform secure storage (Android Keystore).
- Use push notifications (FCM) for task updates and approvals.
- Request microphone, notification and file permissions only when needed.
- Test background behavior on supported Android versions and the OEM devices you own.
- Keep the upload/signing keystore backed up offline.

## 7. Backups and recovery
- Automated encrypted database backups with point-in-time recovery.
- Object storage versioning where appropriate.
- Defined recovery point and recovery time objectives (initial targets: RPO ≤ 15 minutes, RTO ≤ 4 hours).
- Regular restore drills (at least before beta and quarterly afterwards).
- Backup retention 35 days, matching the documented deletion lag.
- Document credential rotation and incident procedures.

## 8. Observability
Track request IDs, task IDs, provider latency, queue depth, error rates, token/audio usage, approval wait time and desktop bridge health. Redact content and secrets by default. Alerts: provider error rate, queue depth, stale `RUNNING` steps, bridge offline for a long period, budget at 80%, repeated policy denials (possible attack), backup failure.

## 9. Cost control
Per-user monthly budget with alert at 80% and hard stop at 100% (`QUOTA_EXCEEDED`), per-task cost cap, and a provider usage dashboard fed by `usage_records`.
