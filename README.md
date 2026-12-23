# MemGuard

**Governed Adaptive Memory Framework for General-Purpose AI Agents**

> Making AI agents remember the right information, retrieve it at the right time, and use it safely.

**Status:** `M03` — Foundation complete through async storage, transaction-local RLS context, and Alembic; proceeding with module-by-module implementation in [`MODULES.md`](./MODULES.md).

---

## Core Principle

**The agent proposes; MemGuard governs.**

An agent may nominate candidate memories and request authorised reads. MemGuard enforces:
- Pre-LLM secret, PII, and volatile-fact screening before outbound provider calls.
- Two-stage adaptive admission into canonical memory (keeping rejected/pending items in `memory_candidates`).
- Hard-filtered multi-tenant retrieval (`tenant_id`, scope, status, validity, expiry + PostgreSQL RLS with a non-superuser role) *before* hybrid semantic/FTS ranking.
- Provenance, optimistic-locked versioning, and non-destructive lineage relations (`supersedes`, `contradicts`, `consolidated_from`).
- Framework independence: core domain modules never import `langgraph`, `langchain*`, or `mcp`.

## Documentation

- **Architecture & Research Blueprint:** [`MemGuard_Project_Context_and_Implementation_Blueprint.md`](./MemGuard_Project_Context_and_Implementation_Blueprint.md)
- **Implementation Modules & Progress:** [`MODULES.md`](./MODULES.md)
- **Architecture Decision Records:** [`docs/decisions/`](./docs/decisions/)

## Stack (Locked Baseline)

| Layer | Technology |
| :--- | :--- |
| Core & API | Python 3.11+, `uv` workspace, FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic |
| Storage & Search | PostgreSQL 16+ (RLS, FTS `tsvector`), `pgvector` (0.8+ recommended) |
| Background Jobs | Redis + Celery *(idempotent, per-tenant RLS-scoped)* |
| Providers | Provider-independent interfaces (OpenAI, Gemini, optional local) |
| Adapters | LangGraph, LangChain, least-privilege MCP server *(optional extras)* |
| Dashboard *(later)* | React + TypeScript + Tailwind CSS |

## Local Development

Prerequisites: Python 3.11+, [`uv`](https://docs.astral.sh/uv/), and Docker (from `M02` onward).

```bash
cp .env.example .env
uv lock --check
```

Full setup, migrations, demo, and benchmark commands will be added as milestones `M01`–`M19` land.
