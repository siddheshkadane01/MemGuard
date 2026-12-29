# Production hardening checklist

MemGuard's Compose setup is for local development. Do not expose it as a production deployment without completing the controls below for the chosen hosting environment.

## Identity and secrets

- Replace bootstrap API keys with the organization's OIDC or service-identity flow. Keep the server-derived `AuthContext` as the trust boundary.
- Generate a unique, high-entropy `MEMGUARD_API_KEY_PEPPER` from a secrets manager. Do not reuse the development default or put it in source control.
- Issue least-privilege keys with explicit scopes, expiration, owner, and agent binding. Define rotation, revocation, and incident-response procedures.
- Keep provider credentials in a managed secret store. Never place API keys in frontend build variables, URLs, logs, benchmark reports, screenshots, or demo recordings.
- Separate migration credentials from runtime credentials. Run Alembic with the owner role; run the API and workers with the non-superuser application role.

## Network and runtime

- Terminate TLS at a maintained ingress and restrict database, Redis, and worker ports to private networks.
- Set resource limits, worker concurrency, request limits, timeouts, and rate limits at the ingress and service layers.
- Keep Redis private and ephemeral. PostgreSQL remains the durable source of truth.
- Pin and review container base images and dependencies. Scan images and Python/Node dependencies in CI.
- Run the API and workers as unprivileged users with read-only filesystems where supported.
- Configure structured logs, metrics, traces, alerts, and request IDs. Redact credentials and sensitive payloads.

## Data protection and recovery

- Encrypt database storage and backups. Restrict backup access and set retention according to the deployment's data policy.
- Exercise restore procedures and verify RLS, extensions, migrations, and worker behavior after restore.
- Document retention, expiration, erasure propagation, derived embedding deletion, and backup-retention behavior.
- Review tenant isolation, scope enforcement, cross-tenant `404` behavior, audit append-only guarantees, and key revocation before each release.

## Release gate

- Start from a clean checkout and run the documented migrations, seed/demo flow, backend checks, frontend build, and API smoke checks.
- Review benchmark dataset provenance, hash, model/provider versions, policy settings, limitations, and all unmeasured metrics.
- Verify the UI uses only authenticated API routes and never includes credentials in built assets.
- Record the release commit and deployment configuration. Create a milestone tag only after the complete module DoD is met.

This checklist records release work; it does not claim that every production control is already deployed.
