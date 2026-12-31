"""Evaluate session retrieval using LoCoMo's annotated dialog evidence."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from governed_ranking import rerank_sessions
from longmemeval import bm25_scored
from metrics import retrieval_metrics

ROOT = Path(__file__).resolve().parents[2]
REVISION = "3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376"
SHA256 = "79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4"
SOURCE = "https://github.com/snap-research/locomo"


def metrics(gold: set[str], ranked: list[str]) -> dict[str, float | None]:
    result = {"mrr": next((1 / i for i, item in enumerate(ranked, 1) if item in gold), 0.0)}
    for k in (1, 3, 5, 10):
        values = retrieval_metrics(gold, ranked, k=k)
        result[f"recall@{k}"] = values[f"recall@{k}"]
        result[f"ndcg@{k}"] = values[f"ndcg@{k}"]
    return result


def evaluate(samples: list[dict]) -> tuple[list[dict], Counter]:
    cases = []
    skipped: Counter = Counter()
    for sample in samples:
        conversation = sample["conversation"]
        session_keys = sorted(
            (key for key in conversation if re.fullmatch(r"session_\d+", key)),
            key=lambda key: int(key.split("_")[1]),
        )
        if not session_keys:
            raise ValueError("Conversation has no sessions")
        sessions = []
        dates = {}
        evidence_to_session = {}
        for key in session_keys:
            turns = conversation[key]
            sessions.append("\n".join(f"{turn['speaker']}: {turn['text']}" for turn in turns))
            date = datetime.strptime(conversation[f"{key}_date_time"], "%I:%M %p on %d %B, %Y")
            dates[key] = date.strftime("%Y/%m/%d (%a) %H:%M")
            for turn in turns:
                if turn["dia_id"] in evidence_to_session:
                    raise ValueError("Duplicate dialog ID in conversation")
                evidence_to_session[turn["dia_id"]] = key
        reference_date = dates[session_keys[-1]]
        for index, qa in enumerate(sample["qa"]):
            evidence = qa.get("evidence", [])
            if not evidence:
                skipped["no_evidence"] += 1
                continue
            if any(item not in evidence_to_session for item in evidence):
                skipped["unresolved_evidence"] += 1
                continue
            gold = {evidence_to_session[item] for item in evidence}
            scored = bm25_scored(qa["question"], sessions, session_keys)
            rankings = {
                "bm25": [key for key, _ in scored],
                "reverse_history_order": list(reversed(session_keys)),
                "memguard_governed": rerank_sessions(scored, dates, reference_date),
            }
            cases.append(
                {
                    "sample_id": sample["sample_id"],
                    "question_index": index,
                    "category": qa["category"],
                    "baselines": {
                        name: {"metrics": metrics(gold, ranked)}
                        for name, ranked in rankings.items()
                    },
                }
            )
    return cases, skipped


def aggregate(cases: list[dict]) -> dict:
    result = {}
    for name in ("bm25", "reverse_history_order", "memguard_governed"):
        values: dict[str, list[float]] = defaultdict(list)
        for case in cases:
            for key, value in case["baselines"][name]["metrics"].items():
                if value is not None:
                    values[key].append(value)
        result[name] = {
            "count": len(cases),
            "macro_average": {
                key: sum(items) / len(items) for key, items in sorted(values.items())
            },
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks/results/locomo.json")
    args = parser.parse_args()
    digest = hashlib.sha256(args.dataset.read_bytes()).hexdigest()
    if digest != SHA256:
        parser.error("dataset SHA-256 does not match the pinned LoCoMo release")
    samples = json.loads(args.dataset.read_text())
    cases, skipped = evaluate(samples)
    groups: dict[str, list[dict]] = defaultdict(list)
    for case in cases:
        groups[str(case["category"])].append(case)
    report = {
        "benchmark": "locomo_session_retrieval_v1",
        "source": SOURCE,
        "revision": REVISION,
        "sha256": digest,
        "license": "CC BY-NC 4.0",
        "conversations": len(samples),
        "scored": len(cases),
        "skipped": dict(skipped),
        "summary": aggregate(cases),
        "by_category": {key: aggregate(group) for key, group in sorted(groups.items())},
        "method": "Dialog evidence mapped to sessions. Reference time is the final session date. "
        "Other MemGuard signals are held at the LongMemEval neutral values. "
        "This measures retrieval, not answer generation. No provider calls.",
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "scored": len(cases),
                "skipped": skipped,
                "summary": report["summary"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
