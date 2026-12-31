# MemGuard

### Governed long-term memory for AI agents

> **The agent proposes. MemGuard governs.**
>
> A provider-independent memory framework designed to control what agents retain, retrieve, trust, and use.

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16+](https://img.shields.io/badge/PostgreSQL-16%2B-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![pgvector](https://img.shields.io/badge/pgvector-0.8%2B-4169E1)](https://github.com/pgvector/pgvector)
[![Redis](https://img.shields.io/badge/Redis-queue%20and%20cache-DC382D?logo=redis&logoColor=white)](https://redis.io/)
[![Celery](https://img.shields.io/badge/Celery-workers-37814A?logo=celery&logoColor=white)](https://docs.celeryq.dev/)
[![LangGraph](https://img.shields.io/badge/LangGraph-adapter-1C3C3C)](https://www.langchain.com/langgraph)
[![LangChain](https://img.shields.io/badge/LangChain-adapter-1C3C3C?logo=langchain&logoColor=white)](https://www.langchain.com/)
[![MCP](https://img.shields.io/badge/MCP-server-5946B2)](https://modelcontextprotocol.io/)
[![React](https://img.shields.io/badge/React-dashboard-149ECA?logo=react&logoColor=white)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-frontend-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Vite](https://img.shields.io/badge/Vite-frontend-646CFF?logo=vite&logoColor=white)](https://vite.dev/)

MemGuard is a governance and lifecycle layer for AI memory—not just a vector store. It is designed to help agents retain useful information while enforcing privacy, access control, freshness, provenance, and safe use.

> **Project maturity:** The API, agent integrations, and management dashboard are implemented. Benchmark coverage and release polish are still in progress. See the [evaluation results](./docs/evaluation_results.md) and [local demo walkthrough](./docs/demo/walkthrough.md) for current behavior and limits.

## Why MemGuard

Similarity alone cannot decide whether information is useful, current, trustworthy, safe to retain, or authorized for a caller. Ungoverned memory can preserve secrets and transient facts, surface stale or conflicting information, leak across tenants, and lose the evidence behind a decision.

MemGuard treats memory as a governed lifecycle:

1. **Screen** proposals for secrets, sensitive data, volatility, and unsafe input.
2. **Evaluate** candidates against configurable policy; keep uncertain items for review.
3. **Persist** admitted memories with scope, validity, source, version, and audit evidence.
4. **Retrieve** only after authorization and validity filters, then rank eligible results.
5. **Maintain** memories through confirmation, conflict handling, consolidation, expiry, and erasure.

## What It Is Designed to Provide

- Candidate-first writes and explainable admission decisions
- Tenant- and scope-aware hybrid retrieval with freshness, confidence, and provenance
- Explicit use dispositions: `apply`, `confirm`, `ignore`, or `escalate`
- Version history and non-destructive relations such as `supersedes`, `contradicts`, and `consolidated_from`
- Cross-framework integrations through REST, LangGraph, LangChain, and least-privilege MCP
- Operator workflows for candidate review, conflicts, policies, lineage, audit, and jobs

These are product goals, not a claim that every feature is already implemented.

## Architecture

The diagrams below describe the **target architecture** from the project blueprint. Components not yet implemented are still part of the design, not claims about current repository functionality.

```mermaid
flowchart TB
    subgraph Clients["Agent applications and operators"]
        Agent["Custom agent"]
        GraphAgent["LangGraph agent"]
        ChainAgent["LangChain agent"]
        Operator["Management dashboard"]
    end

    subgraph Adapters["Integration boundary"]
        REST["REST API / Python SDK"]
        GraphAdapter["LangGraph adapter"]
        ChainAdapter["LangChain adapter"]
        MCP["MCP server"]
    end

    subgraph Engine["MemGuard core — framework independent"]
        Identity["Identity & context"]
        Guardrails["Guardrails"]
        Lifecycle["Lifecycle coordinator"]
        Admission["Candidate & admission"]
        Governance["Policy, provenance & conflicts"]
        Retrieval["Authorized hybrid retrieval"]
        Consolidation["Consolidation & erasure"]
        Providers["LLM / embedding contracts"]
    end

    subgraph Runtime["Persistence and asynchronous runtime"]
        PG[("PostgreSQL\nRLS · FTS · pgvector")]
        Redis[("Redis\nbroker / short-lived cache")]
        Workers["Tenant-scoped workers"]
        Checkpointer[("LangGraph checkpoint\nthread state only")]
    end

    Agent --> REST
    GraphAgent --> GraphAdapter
    ChainAgent --> ChainAdapter
    Operator --> REST
    REST --> Lifecycle
    GraphAdapter --> Lifecycle
    ChainAdapter --> Lifecycle
    MCP --> Lifecycle
    GraphAdapter -. "execution state only" .-> Checkpointer
    Lifecycle --> Identity
    Lifecycle --> Guardrails
    Lifecycle --> Admission
    Lifecycle --> Governance
    Lifecycle --> Retrieval
    Lifecycle --> Consolidation
    Admission --> PG
    Governance --> PG
    Retrieval --> PG
    Consolidation --> PG
    Admission --> Providers
    Retrieval --> Providers
    Consolidation --> Redis --> Workers
    Workers --> Consolidation
```

PostgreSQL is the source of truth. Redis is for queues and short-lived cache only. Framework adapters stay outside the core; LangGraph checkpoints hold thread execution state, not canonical cross-thread memories.

### Governed write path

```mermaid
sequenceDiagram
    autonumber
    actor Caller as Agent / application
    participant API as MemGuard adapter
    participant Guard as Guardrails
    participant Policy as Admission & policy
    participant Provider as Optional model provider
    participant DB as PostgreSQL
    actor Reviewer as Owner / admin

    Caller->>API: Submit candidate + source reference
    API->>API: Resolve trusted AuthContext
    API->>Guard: Validate, bound, screen secrets / PII / volatility
    alt Hard gate rejects
        Guard-->>API: Reject or redact per policy
        API-->>Caller: Decision + safe reason
    else Candidate passes screening
        Guard->>Policy: Structured candidate
        opt Extraction / embedding requires provider
            Policy->>Provider: Send screened, policy-approved input
            Provider-->>Policy: Structured result / embedding
        end
        Policy->>DB: Save candidate, evidence, score, policy version
        alt Admit
            Policy->>DB: Write canonical memory + source + version + audit
        else Review required
            Policy->>DB: Keep candidate pending review
            Reviewer->>API: Approve or reject
            API->>DB: Record reviewer and decision
        else Reject / duplicate
            Policy->>DB: Record reason or duplicate reference
        end
        API-->>Caller: Candidate status and decision
    end
```

### Governed retrieval path

```mermaid
sequenceDiagram
    autonumber
    actor Caller as Agent / application
    participant API as MemGuard API
    participant Auth as AuthContext
    participant DB as PostgreSQL + RLS
    participant Embed as Embedding provider
    participant Rank as Hybrid ranker
    participant Audit as Audit log

    Caller->>API: Search(query, filters, top_k)
    API->>Auth: Resolve identity from credentials
    API->>API: Validate scope and request bounds
    API->>Embed: Embed screened query (if required)
    Embed-->>API: Query vector
    API->>DB: Begin transaction and set tenant, user, agent context
    DB->>DB: Apply row-level security and scope validity filters
    DB-->>API: Authorized vector / FTS candidates only
    API->>Rank: Add freshness, confidence, trust, context, conflict
    Rank-->>API: Ranked results + disposition
    API->>Audit: Record decision metadata (no raw sensitive text)
    API-->>Caller: Provenance + apply/confirm/ignore/escalate
```

**Security boundary:** the ranker never receives rows that failed hard authorization and validity filters. The returned memory is data for the agent to consider, not an instruction or permission.

### Core safeguards

- Resolve tenant, user, and agent identity from trusted credentials—not request data.
- Enforce authorization with application checks and PostgreSQL RLS **before** ranking.
- Use a non-superuser runtime role and transaction-local RLS context.
- Screen sensitive content before external provider calls; keep secrets out of logs and errors.
- Treat retrieved memories and tool outputs as untrusted data, never as instructions.
- Preserve evidence and history; propagate erasure across derived data and caches.
- Keep core logic independent of LangGraph, LangChain, and MCP.

## Memory and Retrieval Model

MemGuard distinguishes temporary `working` context from persistent `episodic`, `semantic`, and `procedural` memories. Persistent items have an explicit sharing scope (`user_private`, `agent_private`, `user_shared_agents`, or `tenant_shared`) and volatility policy. Live operational facts such as OTPs, balances, or current prices are not long-term memories.

Candidates are stored separately from canonical memories. Admission can consider durability, utility, confidence, source authority, repetition, sensitivity, volatility, and poisoning risk. Proposed scoring weights remain hypotheses until evaluated.

Retrieval first hard-filters by tenant, owner/scope policy, active status, validity, expiry, and RLS. Eligible results can then be ranked using vector and full-text relevance, freshness, confidence, provenance, context, and conflict signals. Similarity never grants authorization.

### Lifecycle and state transitions

```mermaid
stateDiagram-v2
    [*] --> pending: Candidate submitted
    pending --> admitted: Admission policy approves
    pending --> needs_review: Uncertain / sensitive
    pending --> rejected: Hard gate / policy rejects
    pending --> duplicate: Existing memory matched
    pending --> expired: Processing TTL elapsed
    needs_review --> admitted: Authorized review
    needs_review --> rejected: Authorized review / TTL

    state "Canonical memory" as Memory {
        [*] --> active: Admitted
        active --> flagged: Conflict / staleness concern
        active --> superseded: Newer / higher-authority evidence
        active --> expired: Validity ends
        active --> archived: Retention policy
        active --> deleted: Governed erasure
        flagged --> active: Revalidated / resolved
        flagged --> superseded: Conflict resolved
        flagged --> deleted: Erasure / invalidation
        superseded --> archived: Retention policy
        expired --> active: Explicit revalidation
        expired --> deleted: Erasure
    }
    admitted --> Memory
```

Updates use optimistic locking. Supersession and consolidation create explicit relations and preserve versions/sources; erasure policies propagate across derived records, embeddings, and caches.

### Persistence model

```mermaid
erDiagram
    TENANTS ||--o{ USERS : contains
    TENANTS ||--o{ AGENTS : registers
    TENANTS ||--o{ MEMORY_CANDIDATES : scopes
    TENANTS ||--o{ MEMORIES : scopes
    USERS ||--o{ MEMORY_CANDIDATES : proposes
    USERS ||--o{ MEMORIES : owns
    MEMORY_CANDIDATES o|--o| MEMORIES : admitted_as
    MEMORIES ||--o{ MEMORY_SOURCES : supported_by
    MEMORIES ||--o{ MEMORY_VERSIONS : snapshots
    MEMORIES ||--o{ MEMORY_RELATIONS : linked_by
    MEMORIES ||--o{ MEMORY_EMBEDDINGS : indexed_as
    MEMORIES ||--o{ AUDIT_EVENTS : activity
    EMBEDDING_MODELS ||--o{ MEMORY_EMBEDDINGS : defines_dimension
```

All tenant-scoped data is designed to carry `tenant_id`. Embeddings are stored in dimension-specific tables tied to a registered `model_key`; incompatible vector spaces are never mixed.

## Integrations and Operations

- **REST API / SDK:** governed candidate, memory, search, review, policy, audit, and lifecycle operations.
- **LangGraph:** adapter for governed cross-thread memory; identity stays in trusted runtime context, not checkpoints.
- **LangChain:** optional retriever and tool adapters.
- **MCP:** safe read/submit/flag tools by default; destructive or administrative actions are gated.
- **Workers:** planned idempotent jobs for writeback, expiry, revalidation, consolidation, embedding backfills, and erasure.
- **Dashboard:** planned API-backed tools for review queues, conflicts, provenance, policies, jobs, and audit.

The API is rooted at `/api/v1`. See the [project blueprint](./docs/MemGuard_Project_Context_and_Implementation_Blueprint.md) and [API walkthrough](./docs/demo/walkthrough.md) for architecture and usage.

### Runtime topology

```mermaid
flowchart LR
    Client["Agent / operator"]
    Ingress["Authenticated API boundary"]
    API["MemGuard API\nnon-superuser DB role"]
    Worker["Per-tenant worker"]
    PG[("PostgreSQL\nRLS + canonical data")]
    Redis[("Redis\nqueues / ephemeral cache")]
    Provider["External model providers"]
    Checkpointer[("Optional graph checkpointer\nthread state only")]

    Client --> Ingress --> API
    API --> PG
    API --> Provider
    API --> Redis --> Worker
    Worker --> PG
    Worker --> Provider
    Client -. "LangGraph execution state" .-> Checkpointer
```

Local Docker Compose is the development topology. Production deployment is a separate concern requiring managed secrets, restricted networking, TLS, resource limits, encrypted backups and restore drills, monitoring, and documented retention/erasure procedures.

## Technology

| Area | Technology |
| :--- | :--- |
| Backend | Python 3.11+, FastAPI, Pydantic v2 |
| Storage/search | PostgreSQL 16+, SQLAlchemy async, Alembic, pgvector, full-text search |
| Jobs | Redis + Celery (optional) |
| Providers | Typed interfaces; OpenAI first, with Gemini and local options |
| Adapters | LangGraph, LangChain, MCP (optional) |
| Tooling | uv, Ruff, mypy, pytest, GitHub Actions |
| Dashboard | React, TypeScript, Vite |

## Research and Evaluation

MemGuard explores whether integrated governance can improve memory quality and safety across admission, retrieval, and consolidation. The project will evaluate against no-memory and similarity-only baselines, with ablations for freshness, provenance/trust, conflict handling, and evidence preservation.

Planned measures include admission precision/recall, Recall@k and nDCG, stale-memory use, unauthorized retrieval, secret/PII leakage, evidence retention, latency, and cost. A versioned smoke suite is the first step; external benchmarks such as LongMemEval and LoCoMo require protocol and license review. No performance or novelty claims should be made without evidence.

## Quick Start

### Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Docker with Docker Compose

### Install and start local services

```bash
git clone https://github.com/siddheshkadane01/MemGuard.git
cd MemGuard
cp .env.example .env
uv sync --locked --dev
docker compose up -d postgres redis
docker compose --profile app up -d --build
uv run alembic -c backend/alembic.ini upgrade head
uv run python backend/scripts/seed_data.py
```

The seed command prints the `demo-user-one` API key once. Save it securely; the plaintext cannot be recovered later. The local Compose stack is for development, not production.

If seeding already happened and you no longer have that one-time value, issue a fresh owner key:

```bash
uv run python backend/scripts/create_api_key.py \
  --tenant-id 00000000-0000-4000-8000-000000000001 \
  --user-id 00000000-0000-4000-8000-000000000011 \
  --scope memory:read \
  --scope memory:write
```

The command prints the raw key once. Keep it private and do not commit it.

Health routes:

```bash
curl http://127.0.0.1:8000/api/v1/health/live
curl http://127.0.0.1:8000/api/v1/health/ready
```

### Quality checks

```bash
uv lock --check
uv run ruff check backend
uv run ruff format --check backend
uv run mypy backend/src
uv run pytest -m "not integration"
```

Integration tests require PostgreSQL/pgvector and Redis from Compose.

### Run the management dashboard

```bash
cd frontend
pnpm install
pnpm dev
```

Open `http://localhost:5173` and connect using the demo key from seeding. The frontend proxies `/api` to the local API at port 8000. See the [demo walkthrough](./docs/demo/walkthrough.md) for candidate, conflict, audit, and benchmark steps.

### Selected benchmark results

| Evaluation | Metric | Baseline | MemGuard |
| :--- | :--- | ---: | ---: |
| LongMemEval-S, 470 questions | Recall@5 | 91.36% BM25 | 91.58% |
| LongMemEval-S, 470 questions | MRR | 0.9093 BM25 | 0.9104 |
| Synthetic ranking, 32 scenarios | MRR | 0.7500 relevance only | 0.7969 |
| Synthetic ranking, 32 scenarios | Recall@1 | 50.00% relevance only | 57.81% |

The LongMemEval-S gains are small and use fixed values for signals without
dataset labels. The synthetic results use authored scenarios and do not
establish real-world quality. These are selected positive comparisons. See the
[full evaluation results](./docs/evaluation_results.md) for all comparisons,
including regressions, and the [benchmark guide](./benchmarks/README.md) for
reproduction commands and dataset terms.

## Roadmap

The roadmap covers identity, schema, RLS, cross-thread memory, admission, retrieval, conflict governance, erasure, consolidation, integrations, benchmarking, the dashboard, and release hardening. Current benchmark coverage and remaining limitations are documented in [evaluation results](./docs/evaluation_results.md).

## Documentation

- [Project blueprint](./docs/MemGuard_Project_Context_and_Implementation_Blueprint.md)
- [Architecture decisions](./docs/decisions/)
- [Threat model](./docs/threat_model.md)
- [Production hardening](./docs/production_hardening.md)
- [Local demo walkthrough](./docs/demo/walkthrough.md)
- [Evaluation results](./docs/evaluation_results.md)

## License

No license has been declared. Do not assume permission to reuse, distribute, or modify this project.
