# ADR-0001: Week 1–2 Baseline Defaults

- **Status:** Accepted (Week 1–2 Baseline)
- **Date:** 2026-12-23
- **Reference:** Blueprint §21 ("Recommended Week 1–2 Defaults")

## Context

To execute Milestone 1 (`v0.1.0-foundation`) and Milestone 2 (`v0.2.0-cross-thread-mvp`) without ambiguity or silent assumptions, five foundational choices needed to be locked before writing application code or database migrations.

## Decisions

| # | Area | Locked Default (W1–W2) | Rationale | Upgrade Path |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **Auth bootstrap** | Hashed `api_keys` table mapping key → `(tenant_id, user_id, agent_id, scopes)` | Enforces server-derived identity from Day 1 without blocking on external IdP/OIDC setup | Add OIDC / JWT verification in Phase 4 behind the same `AuthContext` |
| 2 | **First provider pair & embedding dimension** | OpenAI `gpt-4o-mini` + `text-embedding-3-small` (`1536` dims, `openai:text-embedding-3-small:v1`) | Mature structured-output support, low cost for smoke benchmarks, clean 1536-dim HNSW target | Add Gemini / local providers and separate `memory_embeddings_<dim>` tables in Phase 3+ |
| 3 | **Packaging layout** | Single root virtual `uv` workspace (`pyproject.toml` + `backend/pyproject.toml` + single `uv.lock`) | Avoids conflicting `pyproject.toml` files; keeps `langgraph`, `langchain`, `mcp`, `worker`, and providers as optional extras | Publish core `memguard` wheel + optional extras when APIs stabilise |
| 4 | **Default ownership & sharing scope** | `scope = user_private` | Safest least-privilege default; prevents accidental cross-agent or tenant-wide exposure | Expand RBAC/ABAC sharing rules via `access_policies` in `M14` |
| 5 | **Memory writeback mode** | Async post-turn extraction (`MEMGUARD_ASYNC_WRITEBACK=true`) | Keeps LLM extraction and admission off the critical response latency path; explicit *"remember this"* commands may still trigger synchronous candidate admission | Policy-configurable per agent/tenant |

## Consequences

- `M09` will create `memory_embeddings_1536` as the first dimension-typed embedding table.
- `M06` will implement the OpenAI provider pair first (mocked in CI; live key only needed for live smoke runs).
- `psycopg[binary,pool]` stays isolated inside the `[langgraph]` optional extra; core SQLAlchemy async uses `asyncpg`.
- Local workspace directory name (`MemGaurd` vs. `MemGuard`) does not affect the GitHub remote (`siddheshkadane01/MemGuard`) or Python package name (`memguard`). Renaming the local folder is optional and can be done manually outside the IDE session.

## Revisit Triggers

- Revisit #2 if switching primary provider before `M09` migration (change embedding table dimension *before* running `M09`).
- Revisit #1 before exposing the API to external/browser users (`M18` or Phase 4).
