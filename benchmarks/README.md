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

## LongMemEval-S session retrieval

The adapter reads the cleaned JSON array one question at a time. It scores
session IDs against `answer_session_ids` using binary relevance. The two local
baselines are BM25 over session text and reverse history order. Abstention
questions and records without evidence IDs are skipped, following the
[official retrieval protocol](https://github.com/xiaowu0162/LongMemEval#memory-retrieval).
Repeated session IDs are scored once. Distinct text for the same ID is merged,
and the last occurrence determines its history order. The adapter does not use
answer text or `has_answer` labels as retrieval inputs.

Download the [cleaned dataset](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned)
outside the repository and run the pinned revision from the repository root:

```sh
curl -fL -o /tmp/longmemeval_s_cleaned.json \
  https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/98d7416c24c778c2fee6e6f3006e7a073259d48f/longmemeval_s_cleaned.json
python3 benchmarks/harness/longmemeval.py \
  --dataset /tmp/longmemeval_s_cleaned.json \
  --source-revision 98d7416c24c778c2fee6e6f3006e7a073259d48f \
  --expected-sha256 d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442 \
  --output benchmarks/results/longmemeval_s_cleaned.json
```

Use `--limit N` for a partial preview and `--k 1 3 5 10` to select cutoffs.
The report records the file hash, revision, settings, per-question rankings,
macro Recall@k and nDCG@k, full-ranking MRR, and latency by baseline and
question type. Timing covers ranking after session preparation, including
BM25 tokenization and indexing. It excludes JSON reading and duplicate merging.
No provider calls are made, so provider cost is unavailable. These are local
retrieval baselines. MemGuard governed ranking and its ablations have not been
measured by this adapter. Cite Wu et al., *LongMemEval*, in any published results.

## MemGuard governed ranking comparison

Add `--governed` and use the workspace Python environment to call MemGuard's
`rank_memories` function on the same BM25-scored sessions. For the pinned data:

```sh
uv run python benchmarks/harness/longmemeval.py \
  --dataset /tmp/longmemeval_s_cleaned.json \
  --source-revision 98d7416c24c778c2fee6e6f3006e7a073259d48f \
  --expected-sha256 d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442 \
  --governed --output benchmarks/results/longmemeval_s_governed.json
```

The comparison uses all unique history sessions as candidates and raw BM25
scores as relevance inputs. The ranker uses the question and session dates for
freshness. The dataset has no MemGuard confidence, trust, provenance, or conflict
labels, so those inputs are held constant at 0.5, 0.5, 0.5, and 0 respectively.
The report records the full default policy and paired changes versus BM25.
This is an in-process reranking experiment. It does not measure the production
API's vector search, reciprocal rank fusion, provider behavior, or effects of
varying the other signals. Reranking latency includes constructing temporary
memory objects and parsing dates, and excludes BM25 and dataset parsing.

## Individual ranking ablations

Use `--ablations` in place of `--governed` to run the full policy and four
single-signal removals on the same questions and candidates:

```sh
uv run python benchmarks/harness/longmemeval.py \
  --dataset /tmp/longmemeval_s_cleaned.json \
  --source-revision 98d7416c24c778c2fee6e6f3006e7a073259d48f \
  --expected-sha256 d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442 \
  --ablations --output benchmarks/results/longmemeval_s_ablations.json
```

Each removal sets its weight to zero and rescales the remaining weights in
their original proportions. The report includes each policy and paired metric
changes relative to the full policy. Positive deltas favor the ablated policy.
Because trust, provenance, and conflict inputs are constant in this dataset
adapter, their removals cannot establish how those signals behave when they
vary across memories. A labeled dataset with independent signal values is
needed for that comparison.

## Consolidation and labeled ranking

Run the synthetic lifecycle and ranking evaluations with the workspace environment:

```sh
uv run python benchmarks/harness/consolidation_eval.py
uv run python benchmarks/harness/labeled_ranking_eval.py
```

The consolidation fixture labels expiry decisions and equivalent facts. The
runner evaluates the shared expiry SQL predicate on an in-memory SQLite table,
the production content hash, and the consolidated text builder. It reports
pairwise duplicate precision and recall and counts repeated facts in merged
text. It does not run database lifecycle transitions or the full worker.

The ranking fixture contains 32 synthetic scenarios with separately specified
relevance judgments and signal values. It includes controlled cases where a
signal agrees or disagrees with the question. The runner compares relevance
alone, the full policy, and one-signal removals. These are authored examples,
not independently collected human annotations. Use a separately annotated
real-world corpus before making general quality claims.

## LoCoMo session retrieval

LoCoMo is distributed under [CC BY-NC 4.0](https://github.com/snap-research/locomo/blob/main/LICENSE.txt).
Use it only for permitted noncommercial purposes with attribution. The dataset
is not committed. Cite Maharana et al., *Evaluating Very Long-Term Conversational
Memory of LLM Agents* (2024).

```sh
curl -fL -o /tmp/locomo10.json \
  https://raw.githubusercontent.com/snap-research/locomo/3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376/data/locomo10.json
uv run python benchmarks/harness/locomo_eval.py --dataset /tmp/locomo10.json
```

The runner verifies SHA-256
`79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4`.
It maps annotated dialog IDs to sessions, skips missing or unresolved evidence,
and reports session Recall@k, MRR, and nDCG@k. The last session date is the
reference time for freshness. Other MemGuard signals use the same constants as
the LongMemEval adapter. This is retrieval evaluation and does not measure
answer generation. LoCoMo content is excluded from reports.
