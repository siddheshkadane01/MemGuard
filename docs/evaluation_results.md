# Evaluation results

The committed `smoke_v1` corpus contains deterministic admission, secret,
volatility, injection, canary, and cross-tenant contract cases. The current
harness report is [smoke_v1_harness.json](../benchmarks/results/smoke_v1_harness.json).
It records the dataset digest, per-case observations, confusion matrices, and
local runtime latency from the run that generated it.

This corpus does not contain retrieval relevance judgments, a labeled
consolidation set, or external LongMemEval/LoCoMo data. Retrieval Recall@k,
MRR/nDCG, stale-memory rate, duplicate reduction, and those external benchmark
results are therefore not reported. Token and USD cost are also unavailable
because this deterministic run makes no provider calls. The report marks these
items unavailable instead of assigning proxy values.

The B1 versus B3 ranking fixture in the report is the synthetic, two-candidate
contract comparison committed by M12. It demonstrates policy behavior only; it
is not a corpus-level retrieval quality estimate. The A1-A4 ranking ablations
remain unmeasured until a labeled retrieval/conflict dataset is provided.
