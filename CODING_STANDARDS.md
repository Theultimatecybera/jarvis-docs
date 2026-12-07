# JARVIS Coding Standards

## 1. Repository Layout
- `backend/` — FastAPI modular monolith and separate worker process (Python 3.12+)
- `desktop/` — Tauri 2 + React + TypeScript Windows desktop shell
- `android/` — React Native + TypeScript Android companion shell
- `bridge/` — Local Windows desktop bridge (starts in Phase 5; placeholder only in Phase 0/1)
- `docs/` — Single source of truth design documents and `docs/adrs/`
- `tools/` — Consistency checks (`check_docs.py`), secret scan, and evaluation harness (`tools/evals/`)

## 2. General Engineering Rules
- **Docs are the source of truth**: Never introduce an endpoint, error code, status, table, enum, or tool ID without matching the owning doc (or updating the owning doc + cross-references so `python3 -I tools/check_docs.py .` passes).
- **Deny by default**: Explicitly allowlist inputs, origins, capabilities, and permissions.
- **Fail closed**: Missing `app.user_id`, invalid tokens, missing `Idempotency-Key`, or unverified results must fail with the documented `LLD.md` error code.
- **No secrets in repo, logs, or model context**: `.env` is never committed. Structured logs redact tokens, authorization headers, keys, and message content by default.
- **Small reviewable commits**: Use Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `ci:`).

## 3. Python (`backend/`)
- Strict typing with `mypy --strict`; avoid `Any` unless required at serialization boundaries.
- Format and lint with `ruff` (line length 100, target Python 3.12+, sorted imports).
- **Package boundaries** (`docs/LLD.md` §1):
  - `api`: HTTP/WebSocket routing and request/response DTO mapping only — **zero business logic**.
  - `orchestrator`, `security`, `ai/providers`, `monitoring`, `database`, `workers`: own domain logic, auth, provider calls, and persistence.
- **Database rules**:
  - Every user-owned repository query takes `user_id` explicitly AND executes inside a transaction with `SET LOCAL app.user_id = '<uuid>'` for PostgreSQL Row-Level Security (RLS).
  - Never use string formatting to build SQL queries.
  - Every Alembic migration must document its **Restore Strategy** in its module docstring.
- **Async & resilience**:
  - No blocking I/O in FastAPI async handlers.
  - Postgres is the source of truth; Redis failures degrade gracefully without losing persisted messages or state.

## 4. TypeScript / React / React Native (`desktop/`, `android/`)
- Strict TypeScript (`"strict": true`, no `any`, no `@ts-ignore`).
- ESLint + Prettier formatting; zero lint warnings in CI.
- **Design tokens & accessibility** (`docs/UI_UX_DESIGN.md`):
  - Use the documented color palette and contrast ratios (WCAG 2.2 AA).
  - Include `Inter` + `Noto Sans Devanagari` fallback so Hindi/Devanagari never clips or falls back to tofu boxes.
  - Provide keyboard focus outlines (`2px` `#35C8FF` with `2px` offset), ARIA labels, live regions for streaming assistant text, and explicit loading/empty/error/offline states.
- **Security**:
  - Strict CSP in Tauri (`tauri.conf.json`); never load remote scripts or auto-load remote images from model output.
  - Never put tokens in WebSocket URLs; always request a single-use `POST /api/v1/auth/ws-ticket`.

## 5. Testing Requirements
- Write unit, contract, and integration tests alongside every feature (`pytest` for backend, `vitest`/`jest` for clients).
- Critical scenarios (`docs/TESTING_STRATEGY.md`) are tagged with their `S-xx` identifier in test names/docstrings.
- Never skip, weaken, or mock away security assertions to make CI pass.

## 6. Local Host Note (Windows Smart App Control)
- Dependency pins in `backend/pyproject.toml` target CI/Linux production containers.
- If running locally on a Windows host where Windows Application Control blocks unsigned `.pyd` extensions inside `.venv` (e.g., `sqlalchemy` Cython extensions or `mypy`/`librt`), reinstall those dev tools locally as pure-Python without modifying `pyproject.toml`:
  ```powershell
  .\backend\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps --no-binary sqlalchemy "sqlalchemy==2.0.41"
  .\backend\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps --no-binary mypy "mypy==1.15.0"
  ```
