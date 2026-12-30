"""Evaluate session retrieval on the cleaned LongMemEval JSON dataset."""

import argparse
import hashlib
import json
import math
import platform
import re
import time
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from metrics import latency_metrics, retrieval_metrics

SOURCE_REPOSITORY = "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned"
TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
BM25_K1 = 1.2
BM25_B = 0.75


def iter_json_array(stream: TextIO) -> Iterator[dict[str, Any]]:
    """Read one object at a time from the dataset's top-level JSON array."""
    decoder = json.JSONDecoder()
    buffer = ""

    def read_more() -> bool:
        nonlocal buffer
        chunk = stream.read(1024 * 1024)
        buffer += chunk
        return bool(chunk)

    def skip_space() -> None:
        nonlocal buffer
        buffer = buffer.lstrip()
        while not buffer and read_more():
            buffer = buffer.lstrip()

    skip_space()
    if not buffer.startswith("["):
        raise ValueError("Expected a JSON array")
    buffer = buffer[1:]
    skip_space()
    if buffer.startswith("]"):
        buffer = buffer[1:]
    else:
        while True:
            while True:
                try:
                    item, end = decoder.raw_decode(buffer)
                    break
                except json.JSONDecodeError as exc:
                    if not read_more():
                        raise ValueError("Incomplete or invalid JSON dataset") from exc
            if not isinstance(item, dict):
                raise ValueError("Each dataset entry must be an object")
            buffer = buffer[end:]
            yield item
            skip_space()
            if buffer.startswith("]"):
                buffer = buffer[1:]
                break
            if not buffer.startswith(","):
                raise ValueError("Expected a comma between dataset entries")
            buffer = buffer[1:]
            skip_space()
    skip_space()
    if buffer:
        raise ValueError("Unexpected content after JSON array")


def tokenize(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text.casefold())


def bm25_scored(
    question: str, sessions: Sequence[str], session_ids: Sequence[str]
) -> list[tuple[str, float]]:
    """Rank sessions with a deterministic, per-question BM25 index."""
    documents = [Counter(tokenize(session)) for session in sessions]
    lengths = [sum(document.values()) for document in documents]
    average_length = sum(lengths) / len(lengths) if lengths else 0.0
    query_terms = set(tokenize(question))
    frequencies = Counter(
        term for document in documents for term in document if term in query_terms
    )
    scores: list[tuple[float, str]] = []
    for document, length, session_id in zip(documents, lengths, session_ids, strict=True):
        score = 0.0
        for term in sorted(query_terms):
            frequency = document[term]
            if not frequency or not average_length:
                continue
            document_frequency = frequencies[term]
            idf = math.log1p(
                (len(documents) - document_frequency + 0.5) / (document_frequency + 0.5)
            )
            norm = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / average_length)
            score += idf * frequency * (BM25_K1 + 1) / norm
        scores.append((score, session_id))
    return [
        (session_id, score)
        for score, session_id in sorted(scores, key=lambda pair: (-pair[0], pair[1]))
    ]


def bm25_rank(question: str, sessions: Sequence[str], session_ids: Sequence[str]) -> list[str]:
    return [session_id for session_id, _ in bm25_scored(question, sessions, session_ids)]


def session_text(turns: object) -> str:
    if not isinstance(turns, list):
        raise ValueError("A session must be a list of turns")
    contents = []
    for turn in turns:
        if not isinstance(turn, dict) or not isinstance(turn.get("content"), str):
            raise ValueError("Each turn must contain text content")
        contents.append(turn["content"])
    return "\n".join(contents)


def evaluate_case(
    record: dict[str, Any], ks: Sequence[int], *, governed: bool = False, ablations: bool = False
) -> dict[str, Any] | None:
    """Return metrics without copying question, answer, or conversation text into reports."""
    question_id = record["question_id"]
    if not isinstance(question_id, str):
        raise ValueError("question_id must be a string")
    gold = set(record["answer_session_ids"])
    if question_id.endswith("_abs") or not gold:
        return None
    ids = record["haystack_session_ids"]
    turns = record["haystack_sessions"]
    if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
        raise ValueError(f"{question_id}: invalid session IDs")
    if not isinstance(turns, list) or len(ids) != len(turns):
        raise ValueError(f"{question_id}: sessions and IDs must align")
    if not gold.issubset(ids):
        raise ValueError(f"{question_id}: evidence IDs must occur in the history")
    question = record["question"]
    if not isinstance(question, str):
        raise ValueError(f"{question_id}: question must be text")

    # The cleaned dataset can repeat a session ID. Score each ID once and use
    # its last occurrence for history order. Merge distinct text if needed.
    texts_by_id: dict[str, list[str]] = {}
    for session_id, session in zip(ids, turns, strict=True):
        contents = texts_by_id.pop(session_id, [])
        content = session_text(session)
        if content not in contents:
            contents.append(content)
        texts_by_id[session_id] = contents
    unique_ids = list(texts_by_id)
    sessions = ["\n".join(texts_by_id[session_id]) for session_id in unique_ids]

    if governed or ablations:
        from governed_ranking import ablation_policies, rerank_sessions

        policies = ablation_policies() if ablations else {}

    results: dict[str, Any] = {}
    scored: list[tuple[str, float]] = []
    names = ["bm25", "reverse_history_order"]
    if governed or ablations:
        names.append("memguard_governed")
        names.extend(policies)
    for name in names:
        start = time.perf_counter_ns()
        if name == "bm25":
            scored = bm25_scored(question, sessions, unique_ids)
            ranked = [session_id for session_id, _ in scored]
        elif name == "reverse_history_order":
            ranked = list(reversed(unique_ids))
        else:
            dates = record["haystack_dates"]
            if not isinstance(dates, list) or len(dates) != len(ids):
                raise ValueError(f"{question_id}: session dates and IDs must align")
            dates_by_id = dict(zip(ids, dates, strict=True))
            ranked = rerank_sessions(
                scored, dates_by_id, record["question_date"], policy=policies.get(name)
            )
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        metrics: dict[str, float | None] = {
            "mrr": next((1 / index for index, item in enumerate(ranked, 1) if item in gold), 0.0)
        }
        for k in ks:
            at_k = retrieval_metrics(gold, ranked, k=k)
            metrics[f"recall@{k}"] = at_k[f"recall@{k}"]
            metrics[f"ndcg@{k}"] = at_k[f"ndcg@{k}"]
        results[name] = {
            "metrics": metrics,
            "elapsed_ms": elapsed_ms,
            "top_session_ids": ranked[: max(ks)],
        }
    return {
        "question_id": question_id,
        "question_type": record["question_type"],
        "duplicate_session_entries": len(ids) - len(unique_ids),
        "baselines": results,
    }


def summarize(cases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for baseline in cases[0]["baselines"] if cases else ():
        values: dict[str, list[float]] = defaultdict(list)
        timings = []
        for case in cases:
            result = case["baselines"][baseline]
            timings.append(result["elapsed_ms"])
            for metric, value in result["metrics"].items():
                if value is not None:
                    values[metric].append(value)
        summary[baseline] = {
            "count": len(cases),
            "macro_average": {
                key: sum(items) / len(items) for key, items in sorted(values.items())
            },
            "latency": latency_metrics(timings),
        }
    return summary


def paired_comparison(
    cases: Sequence[dict[str, Any]],
    baseline_name: str = "bm25",
    comparison_name: str = "memguard_governed",
) -> dict[str, Any]:
    """Compare two sets of metrics on the same questions."""
    deltas: dict[str, list[float]] = defaultdict(list)
    for case in cases:
        baseline = case["baselines"][baseline_name]["metrics"]
        governed = case["baselines"][comparison_name]["metrics"]
        for metric, value in baseline.items():
            if value is not None and governed[metric] is not None:
                deltas[metric].append(governed[metric] - value)
    return {
        metric: {
            "mean_delta": sum(values) / len(values),
            "improved": sum(value > 1e-12 for value in values),
            "unchanged": sum(abs(value) <= 1e-12 for value in values),
            "degraded": sum(value < -1e-12 for value in values),
        }
        for metric, values in sorted(deltas.items())
    }


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path, help="Local cleaned JSON file")
    parser.add_argument("--source-revision", required=True, help="Full dataset repository revision")
    parser.add_argument("--expected-sha256", help="Reject the file if its SHA-256 differs")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--k", type=int, nargs="+", default=[1, 3, 5, 10])
    parser.add_argument("--limit", type=int, help="Evaluate only the first N records for a preview")
    parser.add_argument(
        "--governed",
        action="store_true",
        help="Also apply MemGuard's ranking policy to BM25 candidates",
    )
    parser.add_argument(
        "--ablations",
        action="store_true",
        help="Compare individual signal removals against the full policy",
    )
    args = parser.parse_args()
    ks = sorted(set(args.k))
    if not ks or ks[0] < 1 or (args.limit is not None and args.limit < 1):
        parser.error("k and limit must be positive")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", args.source_revision):
        parser.error("source revision must be a full 40-character commit hash")
    digest = file_sha256(args.dataset)
    if args.expected_sha256 and digest.lower() != args.expected_sha256.lower():
        parser.error("dataset SHA-256 does not match the expected value")
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    skipped = 0
    count = 0
    with args.dataset.open(encoding="utf-8") as stream:
        for record in iter_json_array(stream):
            question_id = record["question_id"]
            if question_id in seen:
                raise ValueError(f"Duplicate question ID: {question_id}")
            seen.add(question_id)
            count += 1
            case = evaluate_case(record, ks, governed=args.governed, ablations=args.ablations)
            if case is None:
                skipped += 1
            else:
                cases.append(case)
            if args.limit is not None and count >= args.limit:
                break
    if not cases:
        parser.error("no scorable questions found")
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in cases:
        groups[case["question_type"]].append(case)
    report = {
        "benchmark": "longmemeval_cleaned_session_retrieval_v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "dataset": {
            "repository": SOURCE_REPOSITORY,
            "source_revision": args.source_revision,
            "filename": args.dataset.name,
            "sha256": digest,
            "records_read": count,
            "skipped_abstention_or_unlabeled": skipped,
            "limit": args.limit,
        },
        "configuration": {
            "k": ks,
            "bm25_k1": BM25_K1,
            "bm25_b": BM25_B,
            "tokenization": "casefolded Unicode alphanumeric tokens",
            "tie_break": "session ID ascending",
            "python": platform.python_version(),
            "provider_calls": 0,
            "cost_usd": None,
        },
        "summary": summarize(cases),
        "by_question_type": {key: summarize(group) for key, group in sorted(groups.items())},
        "cases": cases,
    }
    if args.governed or args.ablations:
        from governed_ranking import comparison_configuration

        report["configuration"]["governed_ranking"] = comparison_configuration()
        report["governed_minus_bm25"] = paired_comparison(cases)
    if args.ablations:
        from dataclasses import asdict

        from governed_ranking import ablation_policies

        policies = ablation_policies()
        report["configuration"]["ablation_policies"] = {
            name: asdict(policy) for name, policy in policies.items()
        }
        report["ablations_minus_governed"] = {
            name: paired_comparison(cases, "memguard_governed", name) for name in policies
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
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
