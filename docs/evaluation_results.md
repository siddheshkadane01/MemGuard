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

## LongMemEval-S cleaned session retrieval

The [local report](../benchmarks/results/longmemeval_s_cleaned.json) scores
470 questions and skips 30 abstention questions. It uses the
[cleaned dataset](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned)
at revision `98d7416c24c778c2fee6e6f3006e7a073259d48f` with SHA-256
`d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`.
The dataset is kept outside Git. See the [reproduction instructions](../benchmarks/README.md#longmemeval-s-session-retrieval).

| Local baseline | Recall@5 | Recall@10 | MRR | nDCG@10 |
| :--- | ---: | ---: | ---: | ---: |
| BM25 | 0.914 | 0.949 | 0.909 | 0.897 |
| Reverse history order | 0.137 | 0.263 | 0.155 | 0.140 |

These are macro averages over questions with evidence labels. MRR uses the
full ranking. Repeated session IDs are collapsed before scoring. BM25 ranking
took p50 16.492 ms and p95 18.330 ms on this run, including tokenization and
index construction but excluding JSON parsing and duplicate merging. The run
made no provider calls; provider cost is unavailable. These results do not
measure MemGuard governed ranking or its ablations. The separate comparison
below evaluates the ranker on the same questions.

## MemGuard reranking on LongMemEval-S

The [governed comparison report](../benchmarks/results/longmemeval_s_governed.json)
uses the same 470 scored questions and the same BM25 candidate sessions.
It calls the existing `rank_memories` function with the default policy.

| Metric | BM25 | MemGuard | Difference |
| :--- | ---: | ---: | ---: |
| Recall@5 | 0.9136 | 0.9158 | +0.0022 |
| Recall@10 | 0.9488 | 0.9508 | +0.0020 |
| MRR | 0.9093 | 0.9104 | +0.0011 |
| nDCG@10 | 0.8967 | 0.8969 | +0.0002 |
| nDCG@3 | 0.8655 | 0.8646 | −0.0009 |

MRR improved on 14 questions, declined on 8, and was unchanged on 448.
The small aggregate changes do not establish a general quality improvement.
The dataset provides dates but no MemGuard confidence, trust, provenance, or
conflict labels. Those signals were held constant, so this experiment mainly
measures the effect of adding freshness to BM25 relevance. It does not assess
the full production retrieval pipeline or the value of varying those signals.

Reranking took p50 **0.922 ms** and p95 **1.117 ms**, including date parsing and
temporary memory construction. These timings exclude BM25 and dataset parsing.
No provider calls were made. See the [reproduction instructions](../benchmarks/README.md#memguard-governed-ranking-comparison).

## Individual ranking ablations

The [ablation report](../benchmarks/results/longmemeval_s_ablations.json) covers
the same 470 scored questions. Each variant removes one weight and rescales
the remaining weights proportionally. The deltas below are the variant minus
the full policy.

| Variant | Recall@5 | Δ Recall@5 | MRR | Δ MRR | nDCG@10 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Full policy | 0.9158 | — | 0.9104 | — | 0.8969 |
| Without freshness | 0.9136 | −0.0022 | 0.9093 | −0.0011 | 0.8967 |
| Without trust | 0.9158 | 0.0000 | 0.9104 | 0.0000 | 0.8969 |
| Without provenance | 0.9158 | 0.0000 | 0.9104 | 0.0000 | 0.8969 |
| Without conflict penalty | 0.9158 | 0.0000 | 0.9104 | 0.0000 | 0.8969 |

Removing freshness improved MRR on 8 questions, reduced it on 14, and left
it unchanged on 448. The other removals left the reported metrics unchanged
on all 470 questions. Their inputs were constant by construction, so these
results cannot establish their contribution on data where the signals vary.
See the [ablation instructions](../benchmarks/README.md#individual-ranking-ablations).

## Consolidation benchmark

The [synthetic consolidation report](../benchmarks/results/consolidation.json)
evaluates 12 labeled expiry cases. The shared expiry predicate selected all
4 expired active memories with no false positives in this fixture. Exact
content-hash matching found 6 of 11 equivalent pairs with no false positives.
The consolidated text retained all 9 repeated fact entries, for **0% duplicate
reduction**. The merge preserves source text and does not deduplicate semantic
paraphrases. These measurements cover the shared predicate and text builder,
not the full database worker or lifecycle transitions.

In a separate ten-case staleness fixture, explicit expiry selected 2 of 5 stale
active memories. Three outdated facts had no expiry and remained active. After
simulated expiry, the labeled stale rate changed from 5/9 to 3/7 active memories.
The selection rule cannot infer that an unexpired fact was superseded.

## Synthetic labeled ranking

The [labeled ranking report](../benchmarks/results/labeled_ranking.json) covers
32 authored scenarios with variable signals. Relevance judgments are assigned
separately from the numeric inputs. These are controlled examples, not labels
collected from independent human annotators.

| Variant | MRR | Recall@1 | nDCG@3 |
| :--- | ---: | ---: | ---: |
| Relevance only | 0.7500 | 0.5000 | 0.8194 |
| Full policy | 0.7969 | 0.5781 | 0.8495 |
| Without freshness | 0.8125 | 0.6094 | 0.8610 |
| Without confidence | 0.7813 | 0.5469 | 0.8380 |
| Without trust | 0.7969 | 0.5781 | 0.8495 |
| Without provenance | 0.7969 | 0.5781 | 0.8495 |
| Without conflict penalty | 0.7969 | 0.5781 | 0.8495 |

Trust, provenance, and conflict removals each improved MRR on one case and
degraded it on one case. Their aggregate changes cancel. Removing freshness
improved MRR on three cases and degraded it on two. These small, deliberately
constructed cases cannot establish real-world signal quality.

## LoCoMo session retrieval

The [LoCoMo report](../benchmarks/results/locomo.json) scores 1,973 questions
from 10 conversations. Four questions had no evidence and nine had unresolved
evidence. Dialog evidence is mapped to sessions. The experiment uses the final
session date as the reference time and holds confidence, trust, provenance, and
conflict constant.

| Metric | BM25 | MemGuard |
| :--- | ---: | ---: |
| Recall@5 | 0.8308 | 0.8057 |
| Recall@10 | 0.9079 | 0.8844 |
| MRR | 0.7420 | 0.7172 |
| nDCG@10 | 0.7662 | 0.7405 |

The governed reranker performed worse on this setup. These scores measure
session retrieval, not answer generation. LoCoMo is by Maharana et al. (2024)
and is available under [CC BY-NC 4.0](https://github.com/snap-research/locomo/blob/main/LICENSE.txt).
See [reproduction instructions](../benchmarks/README.md#locomo-session-retrieval).

## Not measured

The smoke corpus does not support retrieval or consolidation metrics. Real-world
effects of independently annotated signals and full lifecycle behavior remain
unmeasured. The deterministic harness makes no provider calls, so token
and USD cost do not apply. No unsupported values are filled with proxies.

To run the separate vertical-slice smoke report:

```sh
uv run python benchmarks/smoke_v1/run.py
```

Cross-tenant rows in these corpora are contract checks; they do not replace the Docker-backed RLS/API isolation tests. Follow the official benchmark protocols and dataset licenses when adding external data. Keep those datasets outside Git unless their terms explicitly allow redistribution.
