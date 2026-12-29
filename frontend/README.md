# MemGuard dashboard

React and TypeScript management UI for the MemGuard `/api/v1` service.

## Run locally

```sh
pnpm install
pnpm dev
```

The Vite server listens on port `5173` and proxies `/api` to `http://127.0.0.1:8000`. Start the MemGuard API first, then open the Vite URL and connect with an API key. The key stays in the current browser session and is sent only as a bearer credential to the API. Tenant, owner, and agent identity are resolved by the backend.

## Dashboard areas

- Overview and page-level metrics from the latest API responses
- Scoped memory explorer with status filters, version history, lineage metadata, and flag-for-review action
- Candidate review queue and conflict review actions
- Audit event list with event details

The API currently limits memory and audit reads to 100 records. Metrics and activity charts are labeled as loaded-set counts, not tenant-wide totals. Lineage appears when source memory IDs are present in a memory's `extra_metadata`.
