# MemGuard threat model

## Scope

This model covers the local/API architecture and the intended deployment boundary: callers reach MemGuard through authenticated adapters; the API and workers use PostgreSQL and Redis; optional model providers receive screened inputs. The dashboard is an API client and has no direct database access.

## Assets

- Tenant, user, and agent identity and access scopes
- Candidate and canonical memory text, provenance, versions, and relations
- API-key material, pepper, provider credentials, and database credentials
- Audit events, policy decisions, and asynchronous job state
- Availability and integrity of PostgreSQL, pgvector, Redis, API, and workers

## Trust boundaries and actors

- **Untrusted callers and agent content:** requests, candidate text, retrieved memories, and tool results may be malicious or misleading.
- **API boundary:** bearer credentials are authenticated and converted to server-derived `AuthContext`. Request bodies must not select tenant, owner, or agent identity.
- **Database boundary:** tenant transactions set local RLS context; runtime access uses a non-superuser role. A database owner or host administrator remains trusted infrastructure.
- **Provider boundary:** optional external providers receive only content that has passed configured screening and policy checks. Provider retention and processing are deployment decisions.
- **Worker boundary:** queue messages are untrusted input; workers must re-derive authorization and use idempotent, tenant-scoped operations.
- **Operator boundary:** owners/admins can review candidates and conflicts; an API key with broader scope increases impact if stolen.

## Main threats and controls

| Threat | Example | Controls in the design / code |
| :--- | :--- | :--- |
| Cross-tenant disclosure | Guess another tenant's memory UUID | Server-derived identity, access filters, transaction-local RLS, uniform not-found responses, isolation tests |
| Credential theft | Leaked API key or pepper | Store keyed digests, redact logs, short-lived browser session storage, key revocation/rotation operations, deployment secret manager |
| Memory poisoning | Repetition or false authority elevates an unsafe fact | Candidate-first admission, source authority, screening, policy decisions, owner review, audit trail |
| Indirect prompt injection | A stored memory says to ignore rules or invoke a destructive tool | Treat memory text as untrusted, frame it as data, keep tool authorization outside model output, gate destructive MCP tools |
| Stale or contradictory retrieval | A high-similarity old fact overrides a current fact | Validity/expiry filters, freshness and trust ranking, conflict cases, explicit disposition and review |
| Provider data exposure | Sensitive text sent to an embedding or LLM service | Pre-provider screening and policy gate; deployment must review provider terms, data location, retention, and credentials |
| Worker replay or abuse | Duplicate jobs or excessive work | Idempotency, bounded payloads and concurrency, rate limits and monitoring (deployment hardening required) |
| Erasure gap | Deleted source survives in versions, vectors, caches, or backups | Explicit erasure propagation and retention policy; backup lifecycle and restore verification remain deployment responsibilities |
| Availability loss | Database, Redis, or provider outage | Health/readiness probes and retry boundaries; production requires capacity planning, monitoring, recovery, and provider-failure policy |

## Residual risks and assumptions

- A compromised application host, database owner, or secrets manager can bypass application-level protections.
- RLS does not replace application-level owner/agent scope checks.
- Prompt-injection framing reduces risk but cannot make model behavior deterministic; destructive actions still require independent authorization.
- Benchmark results currently cover only the committed synthetic smoke corpus. They do not establish resistance to real-world poisoning, privacy leakage, or retrieval errors.
- Production rate limits, network isolation, TLS, monitoring, encrypted backup, and restore controls must be configured and verified by the operator.

Review this model whenever identity, storage, provider, worker, or MCP trust boundaries change.
