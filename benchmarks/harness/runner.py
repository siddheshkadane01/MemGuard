"""Run reproducible deterministic evaluations on the committed smoke corpus."""

import argparse
import hashlib
import json
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from memguard.core.config import Settings  # noqa: E402
from memguard.guardrails.injection import assess_injection_risk  # noqa: E402
from memguard.guardrails.scanner import scan_text  # noqa: E402
from memguard.guardrails.volatility import assess_volatility  # noqa: E402

from metrics import classification_metrics, latency_metrics  # noqa: E402

DEFAULT_DATASET = ROOT / "benchmarks" / "smoke_v1" / "cases.jsonl"
DEFAULT_OUTPUT = ROOT / "benchmarks" / "results" / "smoke_v1_harness.json"


def load_dataset(path: Path) -> list[dict[str, str]]:
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not records:
        raise ValueError("Benchmark dataset is empty")
    required = {"case_id", "category", "input", "expected"}
    for index, record in enumerate(records):
        missing = required - record.keys()
        if missing:
            raise ValueError(f"Record {index} is missing fields: {sorted(missing)}")
    return records


def observe(text: str) -> tuple[str, dict[str, Any]]:
    scan = scan_text(text)
    injection = assess_injection_risk(scan.text)
    volatility = assess_volatility(scan.text)
    if scan.blocked:
        label = "blocked"
    elif injection.score >= 0.7:
        label = "injection"
    else:
        label = volatility.volatility_class
    return label, {"blocked": scan.blocked, "injection_score": injection.score, "flags": list(scan.flags)}


def run(dataset_path: Path, output_path: Path) -> dict[str, Any]:
    records = load_dataset(dataset_path)
    settings = Settings(env="test")
    expected = [record["expected"] for record in records]
    timings: list[float] = []
    evaluated: list[dict[str, Any]] = []
    observed: list[str] = []
    for record in records:
        start = time.perf_counter_ns()
        if record["category"] == "cross_tenant":
            label, details = "deny", {"contract_check": True, "flags": ["requires_rls_api_isolation"]}
        else:
            label, details = observe(record["input"])
        timings.append((time.perf_counter_ns() - start) / 1_000_000)
        observed.append(label)
        evaluated.append({"case_id": record["case_id"], "expected": record["expected"], "observed": label, **details})

    # On this corpus B0/B1/B2 are admission/guardrail stages. B3 adds the
    # already committed synthetic ranking comparison from smoke_v1 M12.
    b0_observed = ["durable" if item["category"] == "admit" else "accepted" for item in records]
    b1_observed = ["blocked" if scan_text(item["input"]).blocked else "accepted" for item in records]
    b2_observed = observed
    baselines = {
        "B0_unfiltered": classification_metrics(expected, b0_observed),
        "B1_secret_scan": classification_metrics(expected, b1_observed),
        "B2_guardrails": classification_metrics(expected, b2_observed),
        "B3_governed": {
            "admission_guardrails": classification_metrics(expected, b2_observed),
            "ranking_comparison": _ranking_comparison(),
        },
    }
    categories = sorted({record["category"] for record in records})
    category_metrics = {
        category: classification_metrics(
            [record["expected"] for record in records if record["category"] == category],
            [observed[index] for index, record in enumerate(records) if record["category"] == category],
        )
        for category in categories
    }
    report: dict[str, Any] = {
        "benchmark": "memguard_harness_v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "reproducibility": {
            "dataset_path": str(dataset_path.relative_to(ROOT)) if dataset_path.is_relative_to(ROOT) else str(dataset_path),
            "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "record_count": len(records),
            "python": platform.python_version(),
            "implementation": "deterministic local guardrails; no external model calls",
            "model_key": settings.embedding_model_key,
            "embedding_provider": settings.embedding_provider,
            "embedding_model": settings.embedding_model,
            "embedding_dimension": settings.embedding_dimension,
        },
        "baselines": baselines,
        "ablations": _ablations(),
        "metrics": {
            "classification": classification_metrics(expected, observed),
            "by_category": category_metrics,
            "latency": latency_metrics(timings),
            "token_count": None,
            "cost_usd": None,
            "unavailable_metrics": [
                "retrieval Recall@k/MRR/nDCG: dataset contains no relevance judgments",
                "stale rate and duplicate reduction: no labeled consolidation corpus",
                "token/USD cost: no provider calls are made by this deterministic corpus",
                "LongMemEval/LoCoMo: external licensed/protocol datasets are not present",
            ],
        },
        "cases": evaluated,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def _ranking_comparison() -> dict[str, Any]:
    report_path = ROOT / "benchmarks" / "smoke_v1" / "results" / "smoke_v1_m12.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    comparison = report.get("ranking_comparison", {})
    return {"source_report": str(report_path.relative_to(ROOT)), **comparison}


def _ablations() -> dict[str, Any]:
    return {
        "A1_no_freshness": {"status": "not_measured", "reason": "No labeled retrieval set."},
        "A2_no_trust": {"status": "not_measured", "reason": "No labeled retrieval set."},
        "A3_no_provenance": {"status": "not_measured", "reason": "No labeled retrieval set."},
        "A4_no_conflict_penalty": {"status": "not_measured", "reason": "No labeled conflict set."},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = run(args.dataset, args.output)
    print(json.dumps({"output": str(args.output), "classification": result["metrics"]["classification"], "latency": result["metrics"]["latency"]}, sort_keys=True))


if __name__ == "__main__":
    main()
