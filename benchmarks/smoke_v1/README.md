# smoke_v1

`smoke_v1` is the first reproducible MemGuard vertical-slice benchmark. It
checks deterministic pre-provider contracts for durable admission, secrets,
volatile facts, stale/time-bounded language, prompt injection, canary blocking,
and cross-tenant denial.

Run it from the repository root:

```bash
uv run python benchmarks/smoke_v1/run.py
```

The runner records the exact embedding configuration, `model_key`, dataset
SHA-256, timestamp, per-case flags, and summary in
`benchmarks/smoke_v1/results/smoke_v1_baseline.json`. Cross-tenant cases are
contract checks; the Docker-backed API and RLS suites provide the database
isolation proof.
