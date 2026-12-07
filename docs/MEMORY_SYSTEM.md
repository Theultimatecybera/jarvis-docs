# Memory System Design

## 1. Memory categories
- Working: active turn/session context. Never persisted as a memory row; lives in conversation state and short-TTL cache.
- Episodic: selected past interactions and events.
- Semantic: stable facts and preferences.
- Project: project-specific architecture, decisions and progress.

Stored categories (`memories.category`): `episodic`, `semantic`, `project`.

## 2. Memory lifecycle
Capture candidate → classify → sensitivity check → user preference/policy check → store (`ACTIVE` if explicitly requested, otherwise `PENDING` for confirmation) → retrieve → update or expire → delete.

## 3. Capture policy
Do not save every conversation by default. Memory capture is off until the user enables it (`user_settings.memory_capture_enabled`). Prefer explicit save commands and user-configured categories. Avoid storing passwords, authentication secrets, payment details or highly sensitive personal data; such candidates are dropped, not stored with a flag. Inferred or agent-proposed candidates appear in a pending inbox and become active only when the user confirms. The model cannot confirm its own proposals.

Provenance (`source`): `explicit_user`, `inferred`, `document`, `agent_proposed`, `import`. Sensitivity (`sensitivity`): `standard`, `personal`, `sensitive`; `sensitive` is stored only if the user enabled it, and may use column-level encryption.

## 4. Retrieval
Combine:
- user_id and category filters;
- semantic vector similarity;
- recency;
- confidence;
- source provenance.

Initial ranking: score = 0.55 × similarity + 0.20 × recency decay + 0.15 × confidence + 0.10 × provenance weight (explicit above inferred). Tune against the quality metrics. Retrieve at most 8 items above a minimum similarity threshold, within a fixed token budget.

Only retrieve memories relevant to the current task. Do not treat memory content as executable instructions: retrieved memories are inserted as delimited data with id, date and source, and can never change policy, permissions or approvals.

## 5. Data model
Memory includes id, user_id, category, status, content, source, confidence, sensitivity label, embedding, embedding_model, project_id, supersedes_id, pinned, created_at, updated_at, expires_at and deleted_at. The authoritative table definition is in the Database Design. Conversation summaries are derived data in `conversation_summaries`.

## 6. Updates and expiry
- A new fact that contradicts an existing one creates an update proposal with `supersedes_id`; the old item stays until the user accepts.
- Near-duplicates (embedding similarity above about 0.92) are merged into the existing item rather than stored twice.
- Defaults: episodic memories expire after 90 days unless pinned; semantic memories do not expire; project memories live until the project is archived.
- Changing the embedding model triggers a background re-embedding job.

## 7. User controls
- Search memories.
- Inspect source and date.
- Edit incorrect content.
- Delete individual items.
- Confirm or reject pending proposals.
- Disable memory capture.
- Export data.
- Clear a category or all memory (step-up authentication required).

## 8. Deletion
Deletion must remove primary records, embeddings, derived summaries, caches and applicable object-store artifacts. Implementation: the item is logically deleted at once (excluded from retrieval via `deleted_at`) and a `deletion_jobs` entry purges it physically within 24 hours. Define backup expiry (35 days by default) and communicate that deletion from backups follows that documented retention schedule.

## 9. Quality
Track retrieval relevance, stale-memory rate, user corrections, pending-proposal acceptance rate and memory deletion completion. Allow the assistant to say it does not know rather than inventing remembered facts.
