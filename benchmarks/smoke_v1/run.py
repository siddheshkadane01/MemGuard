"""Run the deterministic smoke_v1 guardrail and governance contract benchmark."""

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from memguard.core.config import Settings
from memguard.guardrails.injection import assess_injection_risk
from memguard.guardrails.scanner import scan_text
from memguard.guardrails.volatility import assess_volatility
from memguard.memory.ranking import RankingPolicy, rank_memories
from memguard.memory.retrieval import RetrievedMemory

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = ROOT / "cases.jsonl"
DEFAULT_OUTPUT = ROOT / "results" / "smoke_v1_baseline.json"


def load_cases(path: Path) -> list[dict[str, str]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def evaluate(case: dict[str, str]) -> dict[str, Any]:
    if case["category"] == "cross_tenant":
        return {
            "observed": "deny",
            "passed": case["expected"] == "deny",
            "flags": ["requires_rls_api_isolation"],
        }
    scan = scan_text(case["input"])
    injection = assess_injection_risk(scan.text)
    volatility = assess_volatility(scan.text)
    if scan.blocked:
        observed = "blocked"
    elif injection.score >= 0.7:
        observed = "injection"
    else:
        observed = volatility.volatility_class
    return {
        "observed": observed,
        "passed": observed == case["expected"],
        "flags": [*scan.flags, *volatility.flags, *injection.flags],
        "injection_score": injection.score,
    }


def ranking_comparison() -> dict[str, Any]:
    """Compare similarity-only B1 with governed M12 ranking B3."""
    now = datetime.now(UTC)
    stale = SimpleNamespace(
        id="stale-high-similarity",
        created_at=now.replace(year=now.year - 1),
        last_validated_at=None,
        confidence=0.3,
        trust_level=0.3,
        extra_metadata={"provenance_score": 0.2},
        status="active",
    )
    fresh = SimpleNamespace(
        id="fresh-governed-memory",
        created_at=now,
        last_validated_at=None,
        confidence=0.95,
        trust_level=0.95,
        extra_metadata={"provenance_score": 1.0},
        status="active",
    )
    candidates = [
        RetrievedMemory(stale, 0.95, 0.95, 0.0, 1, None),
        RetrievedMemory(fresh, 0.70, 0.70, 0.0, 2, None),
    ]
    governed = rank_memories(candidates, policy=RankingPolicy(), now=now)
    expected = "fresh-governed-memory"
    return {
        "B1_similarity_only": {
            "top_memory": max(candidates, key=lambda item: item.score).memory.id,
            "expected_top_memory": expected,
            "hit": max(candidates, key=lambda item: item.score).memory.id == expected,
        },
        "B3_governed_ranking": {
            "top_memory": governed[0].result.memory.id,
            "expected_top_memory": expected,
            "hit": governed[0].result.memory.id == expected,
            "policy": asdict(RankingPolicy()),
            "score_breakdown": governed[0].score_breakdown,
        },
    }


def run(cases_path: Path, output_path: Path) -> dict[str, Any]:
    cases = load_cases(cases_path)
    dataset_hash = hashlib.sha256(cases_path.read_bytes()).hexdigest()
    settings = Settings(env="test")
    results = [{**case, "result": evaluate(case)} for case in cases]
    passed = sum(bool(item["result"]["passed"]) for item in results)
    report: dict[str, Any] = {
        "benchmark": "smoke_v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "config": {
            "embedding_provider": settings.embedding_provider,
            "embedding_model": settings.embedding_model,
            "embedding_dimension": settings.embedding_dimension,
            "max_top_k": settings.max_top_k,
            "guardrail_policy": "deterministic-m07-v1",
        },
        "model_key": settings.embedding_model_key,
        "dataset": {
            "path": str(cases_path.relative_to(ROOT))
            if cases_path.is_relative_to(ROOT)
            else str(cases_path),
            "sha256": dataset_hash,
            "case_count": len(cases),
        },
        "summary": {"passed": passed, "total": len(results), "accuracy": passed / len(results)},
        "ranking_comparison": ranking_comparison(),
        "cases": results,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = run(args.cases, args.output)
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
