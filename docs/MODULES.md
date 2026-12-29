# MemGuard — Implementation Modules (`MODULES.md`)

> Build tracker and module-by-module execution plan aligned with [MemGuard_Project_Context_and_Implementation_Blueprint.md](./MemGuard_Project_Context_and_Implementation_Blueprint.md) (v2.0).
>
> **Strategy:** Vertical slices over horizontal layers. Complete modules in order, keep CI green on every commit, and tag runnable milestones. Do not create empty placeholder modules ahead of their assigned step.

---

## Workflow Rules

1. **One module = one focused branch/PR (or 1–2 atomic Conventional Commits).**
   - Branch naming: `feat/m01-fastapi-skeleton`, `feat/m04-core-schema`, etc.
   - Commit format: `type(scope): short summary` (e.g., `feat(db): add core schema and rls helper`).
2. **Definition of Done (DoD) for every module:**
   - Code implements only the module's scope (no unrequested side-quests).
   - Required tests (unit / integration / security / architecture) pass locally and in CI.
   - `ruff check`, `mypy`, and the core import-boundary test pass (once added in `M01`).
   - Status checkbox updated in this file and commit hash recorded.
3. **Non-negotiable invariants enforced across all modules:**
   - Core modules never import `langgraph`, `langchain*`, or `mcp`.
   - Never trust request-body `tenant_id`, `owner_id`, or `agent_id`.
   - All tenant-scoped DB queries run inside explicit transactions with `set_config('app.tenant_id', ..., true)` as non-superuser `memguard_app`.
   - Return uniform `404` for cross-tenant ID probes (no existence oracle).
   - Screen secrets/PII *before* outbound LLM/embedding calls, storage, and logs.
   - Use `extra_metadata` (never `metadata`) on SQLAlchemy ORM models.
4. **Milestone Git tags:**
   - `v0.1.0-foundation` after `M05`
   - `v0.2.0-cross-thread-mvp` after `M11`
   - `v0.3.0-governed-retrieval` after `M14`
   - `v0.4.0-consolidation-mcp` after `M16`
   - `v0.5.0-benchmarked` after `M19`
5. **High-ROI priority rule:** If time is tight, complete `M00`–`M17` cleanly (core engine, RLS/security tests, hybrid retrieval + measured benchmarks, LangGraph, MCP) before spending time on `M18` (dashboard polish) or extra LLM providers.

---

## Master Progress Tracker

| ID | Module | Milestone | Depends On | Status | Commit / PR |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `M00` | Decisions Lock & Repo Bootstrap | `v0.1.0` | — | `[x]` | `main` (M00 commit) |
| `M01` | FastAPI Skeleton, Settings & CI Gates | `v0.1.0` | `M00` | `[x]` | `feat/m01-fastapi-skeleton` |
| `M02` | Docker Compose & Health Probes | `v0.1.0` | `M01` | `[x]` | `main` (M02 commit) |
| `M03` | Async DB Engine, Dual Roles, RLS & Alembic | `v0.1.0` | `M02` | `[x]` | `main` (M03 commit) |
| `M04` | Core Schema Migration & Seed Script | `v0.1.0` | `M03` | `[x]` | `7301e26` |
| `M05` | Repositories, Auth Bootstrap & RLS Tests | `v0.1.0` | `M04` | `[x]` | `main` |
| `M06` | Provider Contracts & First Provider Pair | `v0.2.0` | `M01`, `M05` | `[x]` | `main` |
| `M07` | Pre-LLM Guardrails & Candidate Extraction | `v0.2.0` | `M06` | `[x]` | `main` |
| `M08` | Initial Admission Engine | `v0.2.0` | `M05`, `M07` | `[x]` | `main` |
| `M09` | Dimension-Typed Vector Store & Hybrid Search | `v0.2.0` | `M06`, `M08` | `[x]` | `main` |
| `M10` | Core REST API (`/api/v1`) & Anti-Oracle Tests | `v0.2.0` | `M08`, `M09` | `[x]` | `main` |
| `M11` | LangGraph Adapter, Cross-Thread Demo & `smoke_v1` | `v0.2.0` | `M10` | `[x]` | `main` |
| `M12` | Adaptive Weighted Ranking & Dispositions | `v0.3.0` | `M11` | `[x]` | `main` |
| `M13` | Conflict Detection, Review & Resolution APIs | `v0.3.0` | `M12` | `[x]` | `main` |
| `M14` | Access Policies, Expiry Worker & Erasure Propagation | `v0.3.0` | `M13` | `[x]` | `main` |
| `M15` | Background Consolidation Worker (Celery + Lineage) | `v0.4.0` | `M14` | `[x]` | `main` |
| `M16` | Least-Privilege MCP Server & LangChain Adapter | `v0.4.0` | `M14` | `[x]` | `main` |
| `M17` | Full Benchmark Harness, Baselines & Ablations | `v0.5.0` | `M15` | `[~]` | — |
| `M18` | React Management Dashboard | `v0.5.0` | `M14` | `[x]` | `9f8c0fe` |
| `M19` | Hardening Docs, Demo Assets & Release Packaging | `v0.5.0` | `M16`, `M17` | `[~]` | — |

Status legend: `[ ]` Pending · `[~]` In progress · `[x]` Done · `[-]` Deferred

---

## Milestone 1 — Foundation (`v0.1.0-foundation`)

### `M00` — Decisions Lock & Repo Bootstrap
- **Goal:** Lock the 5 Week 1–2 defaults from blueprint §21 and initialize a clean single-root `uv` workspace repository.
- **Depends on:** None
- **Files:**
  - `pyproject.toml` (virtual `uv` workspace pointing to `backend`)
  - `backend/pyproject.toml` (`memguard` package + optional extras)
  - `uv.lock`
  - `.gitignore`, `.env.example`, `README.md`
  - `docs/decisions/0001-week1-defaults.md`
- **Tasks:**
  - [x] Decide whether to rename local directory `MemGaurd` → `MemGuard` *(keeping `MemGaurd` locally for now; does not affect GitHub remote `MemGuard` or package `memguard`)*.
  - [x] Lock the 5 §21 defaults in `0001-week1-defaults.md` (auth bootstrap, first provider pair & embedding dimension, `uv` workspace layout, default `scope = user_private`, async vs. sync writeback).
  - [x] Initialize Git (`git init`), configure branch protection conventions, add Python/Node/env entries to `.gitignore`.
  - [x] Create root `pyproject.toml` + `backend/pyproject.toml` with lean core deps and optional extras (`worker`, `openai`, `gemini`, `local`, `langchain`, `langgraph`, `mcp`, `dev`).
  - [x] Run `uv sync` and verify clean lockfile *(verified with `uv lock` + `uv lock --check`; `uv sync` installs the editable package once `M01` adds `src/memguard/__init__.py`)*.
- **Out of scope:** Application code, Dockerfiles, frontend scaffold, empty placeholder directories.
- **DoD:** `git status` clean, `uv lock --check` succeeds, `0001-week1-defaults.md` committed.
- **Suggested commit:** `chore(repo): bootstrap uv workspace and lock week-1 defaults`

---

### `M01` — FastAPI Skeleton, Settings & CI Gates
- **Goal:** Runnable FastAPI app with typed configuration, structured logging, error envelope, linting, typing, and the automated core import-boundary test.
- **Depends on:** `M00`
- **Files:**
  - `backend/src/memguard/__init__.py`
  - `backend/src/memguard/core/config.py`
  - `backend/src/memguard/core/exceptions.py`
  - `backend/src/memguard/core/logging.py`
  - `backend/src/memguard/api/app.py`
  - `backend/src/memguard/api/errors.py`
  - `backend/src/memguard/api/routes/health.py`
  - `backend/tests/architecture/test_import_boundaries.py`
  - `backend/tests/unit/test_config_and_health.py`
  - `.github/workflows/ci.yml`
- **Tasks:**
  - [x] Add Pydantic Settings config (env validation, no hardcoded secrets).
  - [x] Configure `structlog` JSON/console logging with request-ID correlation and sensitive-field redaction keys.
  - [x] Create FastAPI app factory with standard error envelope (`code`, `message`, `request_id`, `details`).
  - [x] Add `/api/v1/health/live` endpoint.
  - [x] Write AST/import test verifying core packages never import `langgraph`, `langchain*`, or `mcp`.
  - [x] Add GitHub Actions CI running `ruff`, `mypy`, and `pytest`.
- **Out of scope:** Database connections, auth, memory domain models.
- **DoD:** `uv run pytest`, `uv run ruff check .`, and `uv run mypy backend/src` all pass; `/api/v1/health/live` returns `200`.
- **Suggested commit:** `feat(api): add fastapi skeleton, typed settings, and ci gates`

---

### `M02` — Docker Compose & Readiness Probes
- **Goal:** One-command local PostgreSQL (`pgvector` 0.8+) and Redis startup with DB/Redis readiness checking.
- **Depends on:** `M01`
- **Files:**
  - `docker-compose.yml`
  - `docker/postgres/init-roles.sql` *(creates `memguard_owner` and non-superuser `NOBYPASSRLS` `memguard_app`, enables `vector` & `pgcrypto` extensions)*
  - `backend/Dockerfile` *(optional dev target)*
  - `backend/src/memguard/api/routes/health.py` (add `/health/ready`)
  - `backend/tests/integration/test_infra_readiness.py`
- **Tasks:**
  - [x] Define `postgres` (`pgvector/pgvector:pg16` with pgvector ≥ 0.8 verified), `redis`, and optional `backend` services with healthchecks and named volumes.
  - [x] Script distinct DB roles: `memguard_owner` (migrations only) vs. `memguard_app` (non-superuser, `NOBYPASSRLS`).
  - [x] Implement `/api/v1/health/ready` probing Postgres (including `vector` extension) and Redis without exposing credentials or stack traces.
- **Out of scope:** Production hardening, Celery workers, frontend container.
- **DoD:** `docker compose up -d postgres redis` turns healthy; integration test confirms `memguard_app` has `rolsuper = false` and `rolbypassrls = false`, and `pgvector` version is logged/verified.
- **Suggested commit:** `feat(infra): add docker compose with pgvector, redis, and dual db roles`

---

### `M03` — Async DB Engine, Explicit RLS Helper & Alembic
- **Goal:** Safe async SQLAlchemy 2.x session management with mandatory transaction-local RLS context helpers and Alembic configured for `memguard_owner`.
- **Depends on:** `M02`
- **Files:**
  - `backend/src/memguard/core/context.py` (`AuthContext` frozen dataclass)
  - `backend/src/memguard/storage/base.py` (SQLAlchemy DeclarativeBase + common mixins)
  - `backend/src/memguard/storage/database.py` (async engine, pool config, `scoped_session(auth_ctx)` running `set_config` inside `async with session.begin():`)
  - `backend/alembic.ini`
  - `backend/migrations/env.py` (async migration runner using `memguard_owner`)
  - `backend/tests/integration/test_rls_session_helper.py`
- **Tasks:**
  - [x] Implement `AuthContext(tenant_id, user_id, agent_id, roles, scopes, request_id)`.
  - [x] Implement `rls_transaction(ctx)` setting `app.tenant_id`, `app.user_id`, and `app.agent_id` via `SELECT set_config(..., true)` inside an explicit transaction.
  - [x] Configure Alembic to read `MIGRATION_DATABASE_URL` (`memguard_owner`) while runtime uses `DATABASE_URL` (`memguard_app`).
  - [x] Verify pooled-connection reuse does **not** leak `app.tenant_id` across sequential transactions.
- **Out of scope:** Domain tables (handled in `M04`).
- **DoD:** `uv run alembic current` connects cleanly; session-helper test proves `app.tenant_id` resets to empty/null after transaction commit/rollback on pooled connections.
- **Suggested commit:** `feat(storage): add async engine, rls transaction helper, and alembic`

---

### `M04` — Core Schema Migration & Seed Script
- **Goal:** First complete Alembic migration implementing the v2.0 core relational model, constraints, FTS column, RLS policies, and append-only audit protections.
- **Depends on:** `M03`
- **Files:**
  - `backend/src/memguard/storage/models/` (`identity.py`, `memory.py`, `audit.py`, `embeddings.py`)
  - `backend/migrations/versions/0001_initial_core_schema.py`
  - `backend/scripts/seed_data.py` *(2 tenants, 2 users, 1 agent, sample API keys, active `embedding_models` entry)*
  - `backend/scripts/create_api_key.py`
  - `backend/tests/integration/test_core_schema.py`
  - `backend/tests/unit/test_api_keys.py`
- **Tables created:**
  - `tenants`, `users`, `agents`, `api_keys`
  - `embedding_models`
  - `memory_candidates`
  - `memories` (`agent_id`, `scope`, `memory_type`, `volatility_class`, `subject_key`, `content_hash`, `extra_metadata`, `search_tsv` + GIN, `version`, CHECK constraints)
  - `memory_sources`
  - `memory_versions`
  - `memory_relations`
  - `audit_events` (UPDATE/DELETE revoked from `memguard_app` + immutability trigger)
- **Tasks:**
  - [x] Define SQLAlchemy models using `extra_metadata` (never `metadata`).
  - [x] Enable `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` on all tenant-scoped tables.
  - [x] Grant minimal DML permissions to `memguard_app` (`audit_events` INSERT/SELECT only).
  - [x] Verify upgrade **and** downgrade migrations cleanly.
  - [x] Add idempotent seed script.
- **Out of scope:** `memory_embeddings_*` table (created with exact locked model dimension in `M09`), `access_policies`, `conflict_cases`, `consolidation_jobs`, `erasure_requests`.
- **DoD:** `alembic upgrade head && alembic downgrade base && alembic upgrade head` passes; `seed_data.py` is idempotent across two runs.
- **Suggested commit:** `feat(db): add v2 core schema, rls policies, and seed scripts`

---

### `M05` — Repositories, Optimistic Locking, Auth Bootstrap & RLS Tests
- **Goal:** Working governed persistence layer, hashed API-key authentication, optimistic concurrency checks, and proof of non-superuser tenant isolation.
- **Depends on:** `M04`
- **Files:**
  - `backend/src/memguard/memory/types.py` (domain enums, state transition validator)
  - `backend/src/memguard/storage/repositories/` (`candidates.py`, `memories.py`, `audit.py`, `api_keys.py`)
  - `backend/src/memguard/api/auth.py` (hashed API-key verifier → `AuthContext` FastAPI dependency)
  - `backend/migrations/versions/0002_api_key_auth_lookup.py` (digest-scoped lookup before tenant context)
  - `backend/tests/unit/test_auth.py`
  - `backend/tests/unit/test_state_transitions.py`
  - `backend/tests/integration/test_repositories_and_locking.py`
  - `backend/tests/security/test_rls_isolation.py`
- **Tasks:**
  - [x] Encode allowed state transitions for both `memory_candidates` and `memories` with explicit actor authority checks.
  - [x] Implement repositories supporting optimistic locking (`WHERE id = :id AND version = :expected_version` → typed conflict error).
  - [x] Capture `memory_versions` snapshot automatically on every canonical memory update.
  - [x] Implement SHA-256/HMAC hashed API-key verification returning trusted `AuthContext`.
  - [x] Write security tests running as `memguard_app`:
    - Unset `app.tenant_id` returns zero rows.
    - Tenant B cannot read/update/delete Tenant A's rows even knowing UUIDs.
    - Cross-tenant `INSERT` with spoofed `tenant_id` fails RLS `WITH CHECK`.
    - `UPDATE` / `DELETE` on `audit_events` fails at DB level.
- **DoD:** All unit, integration, and security tests pass. **Tag `v0.1.0-foundation`.**
- **Suggested commit:** `feat(security): add repositories, api-key auth, and rls isolation tests`

---

## Milestone 2 — First Working Vertical Slice (`v0.2.0-cross-thread-mvp`)

### `M06` — Provider Contracts & First Working Provider Pair
- **Goal:** Provider-independent `LLMProvider` and `EmbeddingProvider` protocols plus one working implementation pair returning typed usage/latency metadata.
- **Depends on:** `M01`, `M05`
- **Files:**
  - `backend/src/memguard/providers/base.py` (`EmbeddingModelSpec`, `LLMResult`, `EmbeddingResult`, protocols)
  - `backend/src/memguard/providers/llm/` (chosen first provider, e.g. `openai.py` or `gemini.py`)
  - `backend/src/memguard/providers/embeddings/` (matching embedding provider)
  - `backend/src/memguard/providers/factory.py`
  - `backend/tests/unit/test_provider_contracts.py`
- **Tasks:**
  - [x] Implement structured Pydantic output parsing, timeouts, and retry/backoff for transient errors.
  - [x] Enforce returned vector dimension equals `spec.dimension`.
  - [x] Register the active `model_key` in `embedding_models` *(the existing idempotent seed registration is aligned with the provider factory spec)*.
  - [x] Add unit tests with mocked responses (no live API key required in CI).
- **Out of scope:** Second/third providers, fallback routing.
- **DoD:** Unit tests pass in CI; optional live smoke command confirms valid structured JSON output and exact embedding vector length.
- **Suggested commit:** `feat(providers): add typed llm/embedding protocols and initial provider`

---

### `M07` — Pre-LLM Guardrails & Structured Candidate Extraction
- **Goal:** Screen raw text for secrets, disallowed PII, size limits, injection heuristics, and volatile facts *before* external provider calls, then extract structured candidate memories.
- **Depends on:** `M06`
- **Files:**
  - `backend/src/memguard/guardrails/scanner.py` (secret/API-key/OTP patterns, basic PII detection/redaction, bounds)
  - `backend/src/memguard/guardrails/injection.py` (heuristic risk scorer)
  - `backend/src/memguard/guardrails/volatility.py` (`volatile_ephemeral` detector)
  - `backend/src/memguard/memory/extraction.py` (structured extraction prompt + Pydantic schema + `content_hash` normalizer)
  - `backend/tests/security/test_pre_llm_canaries.py`
  - `backend/tests/unit/test_candidate_extraction.py`
- **Tasks:**
  - [x] Implement deterministic pre-LLM scanner returning redacted text, flags, and block/pass decision.
  - [x] Verify canary secrets (e.g., synthetic API keys, OTPs) are **never** forwarded to the mocked `LLMProvider`.
  - [x] Implement `content_hash` normalization and structured candidate schema (`memory_type`, `volatility_class`, `subject_key`, `content`, `confidence`, `evidence_excerpt`).
- **Out of scope:** Enterprise NER/KMS redaction stack.
- **DoD:** Canary & volatility tests prove blocked inputs never invoke the provider; extraction tests pass cleanly.
- **Suggested commit:** `feat(guardrails): add pre-llm secret/pii/volatility checks and extraction`

---

### `M08` — Initial Admission Engine
- **Goal:** Evaluate extracted or submitted candidates through the two-stage admission funnel and persist full decision provenance in `memory_candidates`.
- **Depends on:** `M05`, `M07`
- **Files:**
  - `backend/src/memguard/memory/admission.py`
  - `backend/src/memguard/core/manager.py` (initial `MemoryManager` orchestration)
  - `backend/tests/unit/test_admission_engine.py`
  - `backend/tests/integration/test_admission_flow.py`
- **Tasks:**
- [x] Implement Stage 1 deterministic gates (secret block, `volatile_ephemeral` reject, exact `content_hash` dedup → `duplicate` + confirmation bump).
- [x] Implement Stage 2 configurable weighted formula `A(c)` with normalized `[0, 1]` signals and `policy_version`.
- [x] Route decisions to `admitted` (creates `memories` + `memory_sources` + initial `memory_versions` snapshot), `needs_review`, `rejected`, or `duplicate`.
- [x] Emit erasure-safe `audit_events` for every decision (IDs/hashes/scores only).
- **DoD:** Integration tests confirm admitted items appear in `memories`, while rejected/volatile/needs_review items stay exclusively in `memory_candidates` and emit audit records.
- **Suggested commit:** `feat(admission): implement two-stage candidate admission and audit flow`

---

### `M09` — Dimension-Typed Vector Store & Hybrid Search
- **Goal:** Store embeddings in a dedicated dimension-typed `pgvector` table with partial HNSW index, enforce hard access/validity filters, and support filtered vector + FTS retrieval.
- **Depends on:** `M06`, `M08`
- **Files:**
  - `backend/migrations/versions/0003_memory_embeddings_1536.py`
  - `backend/src/memguard/storage/repositories/embeddings.py`
  - `backend/src/memguard/memory/retrieval.py` (hard filters + vector cosine + `tsvector` + basic RRF fusion)
  - `backend/tests/integration/test_filtered_vector_recall.py`
- **Tasks:**
  - [x] Create dimension-specific table (e.g., `memory_embeddings_1536`) with RLS, `UNIQUE(memory_id, model_key)`, and partial HNSW index.
  - [x] Enable `SET LOCAL hnsw.iterative_scan = relaxed_order` (on `pgvector` 0.8+) inside retrieval transactions.
  - [x] Enforce hard SQL filters: `tenant_id`, scope/owner/agent rules, `status = 'active'`, `valid_from`, `valid_until`, `expires_at`.
  - [x] Write skew test (e.g., 95% Tenant A / 5% Tenant B rows) verifying Tenant B still achieves expected Recall@k without under-fetching or cross-tenant bleed.
- **DoD:** Integration and skew-recall tests pass; expired/non-active rows never appear in search results.
- **Suggested commit:** `feat(retrieval): add dimension-typed pgvector store and filtered hybrid search`

---

### `M10` — Core REST API (`/api/v1`) & Anti-Oracle Tests
- **Goal:** Expose governed REST endpoints for candidate submission, memories CRUD, search, history, confirm, flag, and audit events.
- **Depends on:** `M08`, `M09`
- **Files:**
  - `backend/src/memguard/api/schemas/` (Pydantic v2 request/response DTOs)
  - `backend/src/memguard/api/routes/` (`candidates.py`, `memories.py`, `audit.py`)
  - `backend/tests/integration/test_api_v1.py`
  - `backend/tests/security/test_api_isolation.py`
- **Tasks:**
  - [x] Implement `POST /memories/candidates` (with `Idempotency-Key`), `GET /memories`, `GET /memories/{id}`, `PATCH /memories/{id}` (`expected_version` → `409`), `DELETE /memories/{id}`, `POST /memories/search`, `GET /memories/{id}/history`, `POST /memories/{id}/confirm`, `POST /memories/{id}/flag`, `GET /audit/events`.
  - [x] Bound `top_k` (max 50), pagination `limit` (max 100), and payload sizes.
  - [x] Ignore/reject spoofed identity fields in request bodies.
  - [x] Prove uniform `404` response envelope for nonexistent UUID vs. another tenant's UUID.
- **DoD:** Full API integration & security isolation test suite green; OpenAPI schema renders cleanly.
- **Suggested commit:** `feat(api): expose v1 memory, candidate, search, and audit endpoints`

---

### `M11` — LangGraph Adapter, Cross-Thread Demo & `smoke_v1`
- **Goal:** Complete the first end-to-end vertical slice: LangGraph recalls memories across separate threads independently of checkpoints, rejects volatile/secret facts, denies cross-tenant access, and produces the first measured smoke benchmark.
- **Depends on:** `M10`
- **Files:**
  - `backend/src/memguard/integrations/langgraph/` (`context.py`, `state.py`, `nodes.py`, `workflow.py`)
  - `examples/langgraph_agent/demo.py`
  - `benchmarks/smoke_v1/cases.jsonl` *(30–50 labeled cases: admit/reject, volatile, stale, contradiction, injection, canary, cross-tenant)*
  - `benchmarks/smoke_v1/run.py`
  - `benchmarks/smoke_v1/README.md`
  - `backend/tests/integration/test_langgraph_cross_thread.py`
- **Tasks:**
  - [x] Keep `tenant_id`, `user_id`, `agent_id` strictly inside `TrustedRuntimeContext` (never in persisted `MemGuardState`).
  - [x] Implement untrusted-data framing (`<memory_data>...</memory_data>`), bounded tool loop (`execute_tool -> agent_reasoning`), and async post-turn writeback.
  - [x] Build and run `benchmarks/smoke_v1/` saving timestamped JSON results (exact config, `model_key`, dataset hash).
  - [x] Verify import-boundary test still passes (`core` ↛ `langgraph`).
- **DoD:** Cross-thread demo passes end to end; isolation test denies User B / Tenant B; `smoke_v1` baseline report committed. **Tag `v0.2.0-cross-thread-mvp`.**
- **Suggested commit:** `feat(langgraph): add cross-thread adapter, demo, and smoke_v1 benchmark`

---

## Milestone 3 — Adaptive Governance & Intelligence (`v0.3.0-governed-retrieval`)

### `M12` — Adaptive Weighted Ranking & Dispositions
- **Goal:** Upgrade retrieval ranking to the full normalized hypothesis formula $S(m, q) = w_r R + w_f F + w_c C + w_t T + w_p P - w_x X$ with explainable score breakdowns and `apply`/`confirm`/`ignore`/`escalate` dispositions.
- **Depends on:** `M11`
- **Files:**
  - `backend/src/memguard/memory/ranking.py` (RRF normalization, half-life freshness decay, trust/provenance score, conflict penalty, disposition classifier)
  - `backend/src/memguard/api/routes/memories.py` (add `include_score_breakdown` debug flag)
  - `backend/tests/unit/test_ranking_and_dispositions.py`
  - `backend/tests/evaluation/test_ranking_vs_similarity.py`
- **DoD:** Component unit tests pass; `smoke_v1` re-run compares similarity-only (`B1`) vs. governed ranking (`B3`) with committed output JSON.
- **Suggested commit:** `feat(retrieval): add weighted scoring, freshness decay, and dispositions`

---

### `M13` — Conflict Detection, Review & Resolution APIs
- **Goal:** Detect contradictory memories non-destructively using `subject_key` + semantic mismatch, create `conflict_cases`, and expose owner/admin review APIs for both conflicts and `needs_review` candidates.
- **Depends on:** `M12`
- **Files:**
  - `backend/migrations/versions/0003_conflict_cases.py`
  - `backend/src/memguard/governance/conflicts.py` (authority matrix + `contradicts`/`supersedes` edge creation)
  - `backend/src/memguard/api/routes/conflicts.py`
  - `backend/src/memguard/api/routes/candidates.py` (`GET /candidates`, `GET /candidates/{id}`, `POST /candidates/{id}/review`)
  - `backend/tests/integration/test_conflicts_and_review.py`
- **DoD:** Untrusted tool output never auto-overwrites higher-trust memory; explicit user correction supersedes while keeping prior snapshot + `supersedes` edge.
- **Suggested commit:** `feat(governance): add conflict detection, review queue, and resolution apis`

---

### `M14` — Access Policies, Expiry Worker & Erasure Propagation
- **Goal:** Database-backed `access_policies`, automated expiry/revalidation sweeps, and end-to-end `erasure_requests` deletion propagation across canonical records, candidates, embeddings, sources, snapshots, and caches.
- **Depends on:** `M13`
- **Files:**
  - `backend/migrations/versions/0004_policies_and_erasure.py`
  - `backend/src/memguard/governance/policies.py`
  - `backend/src/memguard/governance/erasure.py`
  - `backend/src/memguard/api/routes/` (`policies.py`, `erasure.py`)
  - `backend/src/memguard/consolidation/expiry.py`
  - `backend/tests/security/test_erasure_propagation.py`
- **DoD:** Admin-only policy mutation verified; canary-text erasure test proves zero remaining raw canary bytes across `memories`, `memory_candidates`, `memory_embeddings_*`, `memory_sources`, `memory_versions`, and Redis caches while `audit_events` stays intact and PII-free. **Tag `v0.3.0-governed-retrieval`.**
- **Suggested commit:** `feat(governance): add access policies, expiry sweep, and erasure propagation`

---

## Milestone 4 — Consolidation & Ecosystem (`v0.4.0-consolidation-mcp`)

### `M15` — Background Consolidation Worker (Celery + Lineage)
- **Goal:** Idempotent, per-tenant RLS-scoped Celery jobs for deduplication, evidence-preserving summarisation, expiry, and async post-turn extraction.
- **Depends on:** `M14`
- **Files:**
  - `backend/migrations/versions/0005_consolidation_jobs.py`
  - `backend/src/memguard/consolidation/` (`celery_app.py`, `tasks.py`, `dedup.py`, `consolidator.py`)
  - `backend/src/memguard/api/routes/consolidation.py`
  - `docker-compose.yml` (add `celery-worker` & `celery-beat`)
  - `backend/tests/integration/test_consolidation_lineage.py`
- **Tasks:**
  - [ ] Implement per-tenant job dispatch (no global `BYPASSRLS` worker).
  - [ ] Enforce optimistic locking + scope compatibility check (never merge across tenants/scopes).
  - [ ] Commit consolidated memory, embedding, and `consolidated_from` lineage edges *before* marking originals superseded/archived.
- **DoD:** Repeated task execution with same `Idempotency-Key` produces zero duplicate consolidated records; lineage queries trace back to every original source.
- **Suggested commit:** `feat(consolidation): add idempotent celery worker with lineage preservation`

---

### `M16` — Least-Privilege MCP Server & LangChain Adapter
- **Goal:** Expose MemGuard safely to MCP clients (with destructive tools disabled by default) and provide thin LangChain retriever/tool wrappers.
- **Depends on:** `M14`
- **Files:**
  - `backend/src/memguard/integrations/mcp/` (`server.py`, `auth.py`, `tools.py`)
  - `backend/src/memguard/integrations/langchain/` (`retriever.py`, `tools.py`)
  - `examples/mcp_client/`
  - `backend/tests/security/test_mcp_least_privilege.py`
- **DoD:** Safe default tools (`search`, `submit_candidate`, `get_memory`, `get_history`, `flag_memory`, `get_effective_policy`) enforce server-derived `AuthContext` and untrusted-data framing; `update`, `delete`, and `request_consolidation` are rejected unless explicitly enabled by scope; import-boundary test passes. **Tag `v0.4.0-consolidation-mcp`.**
- **Suggested commit:** `feat(integrations): add least-privilege mcp server and langchain adapter`

---

## Milestone 5 — Evaluation & Product (`v0.5.0-benchmarked`)

### `M17` — Full Benchmark Harness, Baselines & Ablations
- **Goal:** Reproducible evaluation comparing `B0`–`B3` baselines and `A1`–`A4` ablations on `smoke_v1`, adversarial security sets, and external benchmarks (LongMemEval / LoCoMo subsets following official protocols).
- **Depends on:** `M15`
- **Files:**
  - `benchmarks/harness/` (runner, metrics, manifest recorder, markdown table generator)
  - `benchmarks/admission/`, `benchmarks/retrieval/`, `benchmarks/consolidation/`, `benchmarks/security/`
  - `benchmarks/longmemeval/`, `benchmarks/locomo/`
  - `docs/evaluation_results.md`
- **DoD:** Reproducible CLI run outputs measured metrics (Recall@k, MRR/nDCG, stale rate, leakage rate, poisoned acceptance, duplicate reduction, p50/p95 latency, token/USD cost) with exact dataset hashes, model versions, and policy weights. Zero fabricated numbers.
- **Current boundary:** the committed `smoke_v1` corpus and harness produce reproducible local guardrail measurements. Retrieval/consolidation labels and licensed LongMemEval/LoCoMo subsets are not in the repository, so those metrics and A1–A4 ranking ablations remain explicitly unmeasured. See `docs/evaluation_results.md`.
- **Suggested commit:** `feat(eval): add baseline/ablation harness and measured results`

---

### `M18` — React Management Dashboard *(Optional / Post-API)*
- **Goal:** Authenticated React + TypeScript + Tailwind UI using `/api/v1` (never bypassing governance).
- **Depends on:** `M14`
- **Files:** `frontend/` (Vite, memory explorer, candidate/conflict review queue, provenance/lineage viewer, audit log, metrics view).
- **DoD:** `pnpm build`, typecheck, and smoke tests pass; UI respects caller scope and displays `404`/permission errors cleanly.
- **Suggested commit:** `feat(frontend): add react governance dashboard`

---

### `M19` — Hardening Docs, Demo Assets & Release Packaging
- **Goal:** Production-readiness documentation, clean README with architecture diagram + measured benchmark table + demo GIF/video, and reproducible fresh-boot walkthrough.
- **Depends on:** `M16`, `M17` *(and `M18` if built)*
- **Files:** `README.md`, `docs/production_hardening.md`, `docs/threat_model.md`, `docs/demo/`
- **DoD:** Fresh clone → `docker compose up` → migrations → seed → demo → `smoke_v1` succeeds using only README instructions. **Tag `v0.5.0-benchmarked`.**
- **Current boundary:** hardening docs and a local walkthrough are in place; the fresh-boot path was validated with an isolated Compose project. A screen-recorded demo asset and the remaining M17 external/labeled benchmark inputs are still outstanding.
- **Suggested commit:** `docs(release): finalize readme, hardening guide, and demo assets`

---

## Defer-Without-Guilt List
To protect execution speed and resume signal, keep these **outside** `v0.2.0`–`v0.4.0` unless explicitly needed:
- Third/local embedding & LLM provider backends beyond the first working pair (add once `M17` exists).
- Enterprise KMS envelope encryption / automated per-owner crypto-shredding.
- Full OIDC/SSO login flow (keep `api_keys` behind `AuthContext` until Phase 4+).
- Complex dashboard animations/analytics before `M17` benchmark tables are complete.
