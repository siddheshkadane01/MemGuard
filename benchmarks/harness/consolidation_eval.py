"""Evaluate expiry selection, exact duplicate detection, and consolidated text."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime
from itertools import combinations
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, select

from memguard.consolidation.content import consolidated_content
from memguard.consolidation.expiry_rules import expired_memory_filter
from memguard.memory.extraction import content_hash
from memguard.storage.models import Memory

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "benchmarks/fixtures/consolidation.json"


def classification(pairs: list[tuple[bool, bool]]) -> dict[str, int | float | None]:
    tp = sum(expected and actual for expected, actual in pairs)
    fp = sum(not expected and actual for expected, actual in pairs)
    fn = sum(expected and not actual for expected, actual in pairs)
    tn = sum(not expected and not actual for expected, actual in pairs)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
    }


def evaluate_expiry(fixture: dict) -> dict:
    now = datetime.fromisoformat(fixture["reference_time"])
    cases = fixture["expiry_cases"]
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE memories (id TEXT, status TEXT, expires_at DATETIME)"
            )
            rows = []
            for index, case in enumerate(cases, 1):
                expires = datetime.fromisoformat(case["expires_at"]) if case["expires_at"] else None
                stamp = expires.strftime("%Y-%m-%d %H:%M:%S.%f") if expires else None
                rows.append((UUID(int=index).hex, case["status"], stamp))
            connection.exec_driver_sql("INSERT INTO memories VALUES (?, ?, ?)", rows)
            selected = set(connection.scalars(select(Memory.id).where(expired_memory_filter(now))))
    finally:
        engine.dispose()
    pairs = [(case["expired"], UUID(int=index) in selected) for index, case in enumerate(cases, 1)]
    return {
        "selection": classification(pairs),
        "no_expiry_baseline": classification([(x, False) for x, _ in pairs]),
        "remaining_labeled_expired": sum(expected and not actual for expected, actual in pairs),
        "cases": [
            {"id": case["id"], "expected": expected, "selected": actual}
            for case, (expected, actual) in zip(cases, pairs, strict=True)
        ],
    }


def evaluate_duplicates(groups: list[dict]) -> dict:
    exact_pairs = []
    literal_pairs = []
    merge_results = []
    for group in groups:
        items = group["items"]
        for left, right in combinations(items, 2):
            expected = left["fact"] == right["fact"]
            exact_pairs.append(
                (expected, content_hash(left["text"]) == content_hash(right["text"]))
            )
            literal_pairs.append((expected, left["text"] == right["text"]))
        merged = consolidated_content([item["text"] for item in items])
        text_to_fact = {item["text"]: item["fact"] for item in items}
        emitted = [
            text_to_fact[line[2:]]
            for line in merged.splitlines()
            if line.startswith("- ") and line[2:] in text_to_fact
        ]
        before = Counter(item["fact"] for item in items)
        after = Counter(emitted)
        merge_results.append(
            {
                "id": group["id"],
                "input_duplicates": sum(n - 1 for n in before.values()),
                "output_duplicates": sum(n - 1 for n in after.values()),
                "facts_preserved": set(before) <= set(after),
            }
        )
    before = sum(item["input_duplicates"] for item in merge_results)
    after = sum(item["output_duplicates"] for item in merge_results)
    return {
        "exact_hash_pair_detection": classification(exact_pairs),
        "literal_equality_baseline": classification(literal_pairs),
        "consolidation_text": {
            "input_duplicate_entries": before,
            "output_duplicate_entries": after,
            "duplicate_reduction": (before - after) / before if before else None,
            "all_facts_preserved": all(item["facts_preserved"] for item in merge_results),
            "groups": merge_results,
        },
    }


def evaluate_staleness(fixture: dict) -> dict:
    cases = fixture["stale_cases"]
    expiry = evaluate_expiry(
        {
            "reference_time": fixture["reference_time"],
            "expiry_cases": [{**case, "expired": case["stale"]} for case in cases],
        }
    )
    remaining = [
        case
        for case, result in zip(cases, expiry["cases"], strict=True)
        if case["status"] == "active" and not result["selected"]
    ]
    stale_before = sum(case["stale"] and case["status"] == "active" for case in cases)
    active_before = sum(case["status"] == "active" for case in cases)
    stale_after = sum(case["stale"] for case in remaining)
    return {
        "selection_against_stale_labels": expiry["selection"],
        "active_stale_before": stale_before,
        "active_before": active_before,
        "active_stale_after_simulated_expiry": stale_after,
        "active_after_simulated_expiry": len(remaining),
        "stale_rate_before": stale_before / active_before if active_before else None,
        "stale_rate_after": stale_after / len(remaining) if remaining else None,
        "cases": expiry["cases"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "benchmarks/results/consolidation.json"
    )
    args = parser.parse_args()
    data = json.loads(FIXTURE.read_text())
    report = {
        "benchmark": "synthetic_consolidation_v1",
        "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "scope": (
            "Shared expiry SQL predicate on SQLite, content hash and text construction. "
            "No database lifecycle transitions."
        ),
        "expiry": evaluate_expiry(data),
        "staleness": evaluate_staleness(data),
        "duplicates": evaluate_duplicates(data["duplicate_groups"]),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "expiry": report["expiry"]["selection"],
                "duplicates": report["duplicates"]["exact_hash_pair_detection"],
                "merge": report["duplicates"]["consolidation_text"]
                | {"groups": len(data["duplicate_groups"])},
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
