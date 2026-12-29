# Local demo walkthrough

This walkthrough uses the local Compose stack and the committed `smoke_v1` corpus. It does not require an external model provider.

## 1. Start services and migrate

From the repository root:

```sh
cp .env.example .env
uv sync --locked --dev
docker compose --profile app up -d --build
uv run alembic -c backend/alembic.ini upgrade head
uv run python backend/scripts/seed_data.py
```

Save the printed `demo-user-one API key (shown once)` securely. Seeding is idempotent; if the seed identities already exist, it does not reveal the previous plaintext key. Create a fresh key using the command documented in the root README if needed.

If the default host ports are busy, set `POSTGRES_PORT`, `REDIS_PORT`, and `API_PORT` in `.env` and align the host-side `MEMGUARD_DATABASE_URL` and `MEMGUARD_MIGRATION_DATABASE_URL` ports with the selected PostgreSQL port.

## 2. Start the dashboard

```sh
cd frontend
pnpm install
pnpm dev
```

Open `http://localhost:5173` and enter the demo API key. The browser stores it in session storage and sends it as a bearer token to the proxied local API. The dashboard does not connect directly to PostgreSQL.

## 3. Walk the UI

1. Review loaded memory, candidate, conflict, and audit counts on Overview.
2. Open Memories, search or filter records, and inspect version history and lineage metadata.
3. Review a candidate or conflict only if the seeded environment contains an item in that queue. Actions write through the authenticated API and may change demo data.
4. Check Metrics and note that counts are limited to the records returned by the current API requests.
5. Open Audit log to inspect recorded decisions.

## 4. Run deterministic smoke benchmarks

From the repository root:

```sh
uv run python benchmarks/smoke_v1/run.py
uv run python benchmarks/harness/runner.py
```

The commands write reports under `benchmarks/smoke_v1/results/` and `benchmarks/results/`. Keep generated reports with the dataset hash and explain their small-corpus limitations when sharing the demo.

## 5. Stop local services

```sh
docker compose --profile app down
```

This leaves the named PostgreSQL volume in place. To remove local database data as well, use `docker compose --profile app down -v` only when that data is disposable.
