# Benchmark harness

Run the deterministic committed corpus from the repository root:

```bash
uv run python benchmarks/harness/runner.py
```

The runner writes a JSON report containing the dataset SHA-256, configuration,
per-case outputs, confusion matrices, and measured local p50/p95 execution
times. Unavailable metrics are emitted as `null` or `not_measured`; the runner
does not estimate values that the dataset cannot support.

Datasets passed with `--dataset` use JSONL records with `case_id`, `category`,
`input`, and `expected`. Retrieval metrics are exposed as reusable primitives in
`harness/metrics.py`; retrieval evaluation requires explicit relevance labels.
