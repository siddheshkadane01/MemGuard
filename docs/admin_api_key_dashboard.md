# Admin API-key dashboard

The single-owner admin area manages existing tenants' `mg_live_…` API keys. It does not create tenants, users, or agents; those identities must exist before a key can be issued.

## Configure admin access

Set these backend environment variables through the deployment platform's secret manager:

- `MEMGUARD_ADMIN_USERNAME`
- `MEMGUARD_ADMIN_PASSWORD` — use a unique, high-entropy password.
- `MEMGUARD_ADMIN_JWT_SECRET` — generate at least 32 random characters; changing it invalidates issued admin tokens.
- `MEMGUARD_ADMIN_JWT_EXPIRY_MINUTES` — optional, defaults to 480 minutes.

Production/staging admin login uses Redis for a five-attempt, 15-minute limit. Never place the password, signing secret, or API-key pepper in frontend `VITE_*` variables or source control.

Apply database changes using the migration role before deploying the API:

```sh
alembic upgrade head
```

For Vercel, set `VITE_MEMGUARD_API_BASE_URL` to the Render API origin. Configure Render CORS with the exact dashboard origin.

## Issue and manage keys

Sign in to the dashboard, enter the tenant UUID supplied with the request, and load that tenant. The interface then lists active users, agents, and existing key records.

Create a key by selecting a user, optional agent, scopes, and optional expiry. The full `mg_live_…` value is returned only during creation or rotation and is shown once. The database stores the peppered digest and a short identifying prefix, never the plaintext value. Key creation, rotation, and revocation are recorded in the tenant audit log.

Rotation creates a replacement and revokes the old key in the same database transaction. Revocation takes effect immediately.

Available scopes:

- `memory:read` — default user-bound access.
- `memory:tenant_shared` — expands memory visibility to tenant-shared memories.
- `memory:admin` — bypasses memory visibility filters.
- `memory:destructive` — enables destructive MCP tools only when those tools are configured.

Use the narrowest scopes required. Existing keys created before the metadata migration appear with the default name and without a display prefix.
