"""Evaluate ranking against separately specified synthetic relevance judgments."""

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from governed_ranking import ablation_policies
from longmemeval import paired_comparison, summarize
from metrics import retrieval_metrics

from memguard.memory.ranking import RankingPolicy, rank_memories
from memguard.memory.retrieval import RetrievedMemory
from memguard.storage.models import Memory

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "benchmarks/fixtures/labeled_ranking.json"
NOW = datetime(2025, 1, 15, 12, tzinfo=UTC)


def evaluate_case(case: dict, policies: dict[str, RankingPolicy]) -> dict:
    relevant = set(case["relevant"])
    rows = case["candidates"]
    names = [row[0] for row in rows]
    if not relevant or not relevant.issubset(names) or len(names) != len(set(names)):
        raise ValueError(f"Invalid labels or candidate IDs in {case['id']}")
    ids = {name: UUID(int=index) for index, name in enumerate(sorted(names), 1)}
    names_by_id = {value: key for key, value in ids.items()}
    candidates = []
    for name, relevance, age, confidence, trust, provenance, conflict in rows:
        memory = Memory(
            id=ids[name],
            created_at=NOW - timedelta(days=age),
            last_validated_at=None,
            confidence=confidence,
            trust_level=trust,
            status="active",
            extra_metadata={"provenance_score": provenance, "conflict_penalty": conflict},
        )
        candidates.append(
            RetrievedMemory(
                memory=memory,
                score=relevance,
                vector_score=0,
                text_score=relevance,
                vector_rank=None,
                text_rank=None,
            )
        )
    rankings = {
        "relevance_only": [
            names_by_id[item.memory.id]
            for item in sorted(candidates, key=lambda item: (-item.score, str(item.memory.id)))
        ]
    }
    for name, policy in policies.items():
        rankings[name] = [
            names_by_id[item.result.memory.id]
            for item in rank_memories(candidates, policy=policy, now=NOW)
        ]
    baselines = {}
    for name, ranked in rankings.items():
        metrics = {
            "mrr": next(
                (1 / index for index, item in enumerate(ranked, 1) if item in relevant), 0.0
            )
        }
        for k in (1, 3):
            at_k = retrieval_metrics(relevant, ranked, k=k)
            metrics[f"recall@{k}"] = at_k[f"recall@{k}"]
            metrics[f"ndcg@{k}"] = at_k[f"ndcg@{k}"]
        baselines[name] = {"metrics": metrics, "elapsed_ms": 0.0, "ranking": ranked}
    return {"question_id": case["id"], "baselines": baselines}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "benchmarks/results/labeled_ranking.json"
    )
    args = parser.parse_args()
    fixture = json.loads(FIXTURE.read_text())
    policies = {"memguard_governed": RankingPolicy(), **ablation_policies(include_confidence=True)}
    cases = [evaluate_case(case, policies) for case in fixture["cases"]]
    summary = summarize(cases)
    # No timing was collected for this fixture, so do not report placeholder latency.
    for result in summary.values():
        result.pop("latency")
    for case in cases:
        for result in case["baselines"].values():
            result.pop("elapsed_ms")
    report = {
        "benchmark": "synthetic_labeled_ranking_v1",
        "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "reference_time": NOW.isoformat(),
        "policies": {name: asdict(policy) for name, policy in policies.items()},
        "limitations": (
            "Synthetic judgments and hand-specified signals, not independently collected "
            "human annotations or real-world estimates."
        ),
        "summary": summary,
        "variants_minus_full": {
            name: paired_comparison(cases, "memguard_governed", name)
            for name in ("relevance_only", *list(policies)[1:])
        },
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {"output": str(args.output), "count": len(cases), "summary": summary}, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
