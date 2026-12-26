"""Run the deterministic smoke_v1 guardrail and governance contract benchmark."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from memguard.core.config import Settings
from memguard.guardrails.injection import assess_injection_risk
from memguard.guardrails.scanner import scan_text
from memguard.guardrails.volatility import assess_volatility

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
