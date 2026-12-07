# Database Design

## 1. Database
PostgreSQL is the system of record. Use pgvector for semantic embeddings. Redis is transient cache/queue infrastructure, not the authoritative task store; losing Redis must never lose task state.

## 2. Enumerations
Stored as text with CHECK constraints (easier to migrate than native enums). The state machines are defined in the LLD.

- tasks.status: `CREATED`, `PLANNING`, `CLARIFICATION_NEEDED`, `POLICY_CHECK`, `WAITING_APPROVAL`, `QUEUED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED`, `TIMED_OUT`, `REJECTED`, `EXPIRED`, `DENIED`
- task_steps.status: `PENDING`, `WAITING_APPROVAL`, `QUEUED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `SKIPPED`, `CANCELLED`, `TIMED_OUT`
- approvals.status: `PENDING`, `APPROVED`, `REJECTED`, `EXPIRED`, `INVALIDATED`, `CONSUMED`
- tasks.priority: `LOW`, `NORMAL`, `HIGH`
- approvals.risk_level: `L1`, `L2`, `L3`
- tool_permissions.permission_level: `DISABLED`, `AUTO`, `PRE_APPROVED`, `ASK_EACH_TIME`
- memories.category: `episodic`, `semantic`, `project` (working memory is never persisted)
- memories.status: `PENDING`, `ACTIVE`
- memories.source: `explicit_user`, `inferred`, `document`, `agent_proposed`, `import`
- memories.sensitivity: `standard`, `personal`, `sensitive`
- messages.role: `user`, `assistant`, `tool`
- documents.indexing_status: `PENDING`, `PROCESSING`, `READY`, `FAILED`, `QUARANTINED`
- integrations.status: `ACTIVE`, `NEEDS_REAUTH`, `REVOKED`
- reminders.status: `SCHEDULED`, `FIRED`, `CANCELLED`, `MISSED`
- voice_sessions.status: `CONNECTING`, `LISTENING`, `THINKING`, `SPEAKING`, `ENDED`, `ERROR`
- execution_logs.outcome: `STARTED`, `SUCCEEDED`, `FAILED`, `DENIED`, `CANCELLED`, `TIMED_OUT`

## 3. Core tables
Every table that holds user data carries `user_id` (including child tables such as messages and task_steps) so ownership checks and row-level security never need joins.

### users
id UUID PK, email unique, display_name, locale, created_at, updated_at, status, emergency_stop_at nullable.

### user_settings
user_id PK/FK, preferred_language, memory_capture_enabled (default false), proactive_notifications_enabled, audio_retention_enabled (default false), audio_retention_days, log_retention_days, wake_word_enabled (default false), updated_at.

### sessions
id UUID PK, user_id FK, device_id FK nullable, refresh_token_hash, family_id, issued_at, last_used_at, expires_at, revoked_at, reuse_detected_at. (Refresh rotation with reuse detection revokes the whole family.)

### devices
id UUID PK, user_id FK, device_name, platform, public_key, key_fingerprint, last_seen_at, revoked_at, created_at.

### device_pairings
id UUID PK, user_id FK, token_hash, expires_at (5 minutes), used_at, created_by_session_id, device_id nullable.

### conversations
id UUID PK, user_id FK, title, project_id nullable, created_at, updated_at, archived_at.

### messages
id UUID PK, user_id FK, conversation_id FK, role, content, language, metadata JSONB, created_at.

### conversation_summaries
id UUID PK, user_id FK, conversation_id FK, summary, covers_until_message_id, embedding_model, embedding vector, created_at. Deleted together with the conversation.

### projects
id UUID PK, user_id FK, name, root_path_ref nullable, description, created_at, archived_at.

### tasks
id UUID PK, user_id FK, conversation_id FK nullable, status, priority, idempotency_key, plan JSONB, result JSONB, tainted boolean, error_code, created_at, started_at, completed_at.

### task_steps
id UUID PK, user_id FK, task_id FK, step_index, agent, tool_id, tool_version, args_hash, input JSONB, status, output JSONB, error_code, started_at, completed_at. Unique (task_id, step_index).

### approvals
id UUID PK, task_id FK, step_id FK, user_id FK, device_id nullable, tool_id, tool_version, args_hash, target_resource, action_summary, risk_level, nonce, status, requires_step_up, expires_at, decided_at, decided_by_device_id, decision_reason.

### tool_definitions
tool_id, version (composite PK), definition JSONB (schemas, risk, scopes, location, egress), enabled, created_at. Pins what was in force for audit.

### tool_permissions
id UUID PK, user_id FK, device_id nullable, tool_id, permission_level, constraints JSONB (allowed paths, apps, domains), enabled, updated_at. Unique (user_id, device_id, tool_id).

### execution_logs (append-only)
id UUID PK, user_id FK, seq bigint, task_id FK nullable, step_id nullable, device_id nullable, tool_id nullable, action (for example `tool.dispatch`, `tool.result`, `approval.decided`, `policy.denied`, `device.paired`, `emergency_stop.set`), outcome, metadata JSONB (redacted), prev_hash bytea, hash bytea, created_at.
hash = SHA-256(prev_hash || canonical JSON of the row). The application database role has INSERT and SELECT only; only the retention job role can delete expired rows, and it records a checkpoint hash first.

### memories
id UUID PK, user_id FK, category, status, content, embedding vector(N), embedding_model, source, confidence, sensitivity, project_id nullable, supersedes_id nullable, pinned, expires_at, created_at, updated_at, deleted_at.
N is the dimension of the chosen embedding model, fixed in the migration; changing models requires a re-embedding job (tracked by `embedding_model`).

### documents
id UUID PK, user_id FK, object_key, filename, mime_type, size_bytes, checksum, indexing_status, created_at, deleted_at.

### document_chunks
id UUID PK, document_id FK, user_id FK, chunk_index, content, embedding vector(N), embedding_model, metadata JSONB.

### integrations
id UUID PK, user_id FK, provider, external_account_id, secret_reference, scopes JSONB, status, created_at, revoked_at. `secret_reference` points into the vault; no tokens in this table.

### reminders
id UUID PK, user_id FK, title, body, scheduled_at (UTC), timezone, status, created_at.

### push_tokens
id UUID PK, user_id FK, device_id FK, provider, token, created_at, revoked_at.

### voice_sessions
id UUID PK, user_id FK, device_id FK, status, language_hint, started_at, ended_at, error_code. No audio is stored unless audio retention is enabled.

### usage_records
id UUID PK, user_id FK, provider, model, input_units, output_units, estimated_cost, task_id nullable, created_at.

### user_budgets
user_id PK/FK, monthly_limit, per_task_limit, warn_at_percent (default 80), updated_at.

### idempotency_keys
user_id, key, request_hash, response_ref, created_at, expires_at. Primary key (user_id, key). Used for message and approval endpoints; tasks also use the unique index below.

### deletion_jobs
id UUID PK, user_id FK, scope (`memory_item`, `memory_category`, `conversation`, `document`, `account`), target_id nullable, status, requested_at, completed_at. Drives the purge of rows, embeddings, chunks, summaries, caches and object-store files.

## 4. Indexes
- messages(conversation_id, created_at)
- tasks(user_id, status, created_at)
- task_steps(task_id, step_index) unique
- approvals(user_id, status, expires_at)
- memories(user_id, category) where deleted_at is null
- vector index (HNSW, cosine) on memories.embedding and document_chunks.embedding
- execution_logs(user_id, created_at) and (user_id, seq) unique
- documents(user_id, created_at)
- reminders(status, scheduled_at)
- sessions(refresh_token_hash)
- unique tasks(user_id, idempotency_key) where idempotency_key is not null

## 5. Data rules
- Use UUID identifiers.
- Store timestamps in UTC; preserve user timezone separately.
- Enforce user ownership in every repository query.
- Apply row-level security on every user-owned table: `USING (user_id = current_setting('app.user_id')::uuid)`; the API sets `app.user_id` per request and the application role does not bypass RLS.
- Store OAuth tokens in a secrets manager or encrypted token vault; never plaintext in ordinary rows.
- Avoid storing sensitive personal information unless necessary and explicitly enabled.
- Deletion must cover embeddings, chunks, summaries, cached copies and object storage, executed by `deletion_jobs` within 24 hours of the request.
- Define retention policies for logs and voice artifacts (section 6).
- Encrypt at rest (managed disk encryption; consider column-level encryption for `memories.content` marked sensitive).

## 6. Retention defaults (user-configurable where noted)
| Data | Default |
|---|---|
| Messages and conversations | until user deletes |
| Execution logs (redacted metadata) | 365 days (configurable) |
| Raw voice audio | not retained; if enabled, ≤ 30 days |
| Usage records | 24 months |
| Episodic memories | 90 days unless pinned |
| Idempotency keys | 7 days |
| Nonce cache (server and bridge) | until expiry + tolerance |
| Backups | 35 days, then expired (documented as the deletion lag for backups) |

## 7. Relationships
users 1:N devices, sessions, conversations, tasks, memories, documents, integrations, reminders, push_tokens, projects.
conversations 1:N messages, conversation_summaries.
tasks 1:N task_steps, approvals, execution_logs.
task_steps 1:N approvals (one active at a time).
documents 1:N document_chunks.
projects 1:N conversations, memories.

## 8. Migrations
Use versioned migrations. Test migrations on a disposable database and backup before production changes. Every migration documents its restore strategy; destructive changes use expand-then-contract.
