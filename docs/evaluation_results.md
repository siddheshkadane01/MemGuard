# Evaluation results

## `smoke_v1` local corpus

The deterministic harness was run from the repository root with:

```sh
uv run python benchmarks/harness/runner.py
```

The committed corpus has 30 cases and SHA-256 `d8c247cd634ae8277efcbb1b7b859475939004499586cad5860b2d2e9a610c78`. The report is [`benchmarks/results/smoke_v1_harness.json`](../benchmarks/results/smoke_v1_harness.json). The values below are measurements from this small synthetic contract corpus, not estimates of production behavior.

| Classifier baseline | Accuracy | Cases |
| :--- | ---: | ---: |
| B0 unfiltered | 16.7% | 30 |
| B1 secret scan | 30.0% | 30 |
| B2 guardrails | 100.0% | 30 |
| B3 governed admission guardrails | 100.0% | 30 |

The deterministic local guardrail call took p50 **0.014 ms** and p95 **0.022 ms** across these 30 cases on the recorded run. This is an in-process measurement; it excludes HTTP, database, embedding, and model-provider latency.

The separate two-candidate M12 fixture selected the stale, high-similarity memory with similarity-only ranking and the expected fresh memory with governed ranking. It is one synthetic contract comparison, not retrieval-quality evidence.

## Not measured

The repository does not include labeled retrieval or consolidation data, nor local LongMemEval or LoCoMo subsets. Retrieval Recall@k, MRR/nDCG, stale-memory rate, duplicate reduction, and those external benchmark scores remain unmeasured. A1–A4 ranking ablations remain unmeasured for the same reason. The deterministic harness makes no provider calls, so token and USD cost do not apply. No unsupported values are filled with proxies.

To run the separate vertical-slice smoke report:

```sh
uv run python benchmarks/smoke_v1/run.py
```

Cross-tenant rows in these corpora are contract checks; they do not replace the Docker-backed RLS/API isolation tests. Follow the official benchmark protocols and dataset licenses when adding external data. Keep those datasets outside Git unless their terms explicitly allow redistribution.
