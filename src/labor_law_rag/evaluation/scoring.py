"""Chấm cơ học kết quả `SNAPSHOT_QA` theo nhãn đã khóa."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SYSTEMS = ("B0", "C1")
PREDICTION_FIELDS = {
    "query_id",
    "system",
    "task_mode",
    "run_status",
    "abstained",
    "answer",
    "explanation",
    "citations",
    "retrieval",
    "latency_seconds",
    "reason_code",
}
RETRIEVAL_FIELDS = {"pre_rerank", "post_rerank", "context"}
TOKEN_PATTERN = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def _normalize_text(value: str) -> str:
    # Citation renderer lưu citation ở field riêng; không xóa markup chưa có pattern được khóa.
    normalized = unicodedata.normalize("NFC", value).casefold()
    return re.sub(r"\s+", " ", normalized).strip()


def _tokens(value: str) -> list[str]:
    return TOKEN_PATTERN.findall(_normalize_text(value))


def _f1(overlap: int, prediction_size: int, reference_size: int) -> float:
    if not prediction_size or not reference_size or not overlap:
        return 0.0
    return 2 * overlap / (prediction_size + reference_size)


def _token_f1(prediction: str, reference: str) -> float:
    predicted = Counter(_tokens(prediction))
    expected = Counter(_tokens(reference))
    overlap = sum((predicted & expected).values())
    return _f1(overlap, sum(predicted.values()), sum(expected.values()))


def _lcs_length(left: Sequence[str], right: Sequence[str]) -> int:
    previous = [0] * (len(right) + 1)
    for left_token in left:
        current = [0]
        for index, right_token in enumerate(right, start=1):
            current.append(
                previous[index - 1] + 1
                if left_token == right_token
                else max(previous[index], current[-1])
            )
        previous = current
    return previous[-1]


def _rouge_l_f1(prediction: str, reference: str) -> float:
    predicted = _tokens(prediction)
    expected = _tokens(reference)
    return _f1(_lcs_length(predicted, expected), len(predicted), len(expected))


def _answer_scores(answer: str, references: Sequence[str], abstained: bool) -> dict[str, float]:
    if abstained:
        return {"token_f1": 0.0, "rouge_l_f1": 0.0, "exact_match": 0.0}
    normalized_answer = _normalize_text(answer)
    return {
        "token_f1": max(_token_f1(answer, reference) for reference in references),
        "rouge_l_f1": max(_rouge_l_f1(answer, reference) for reference in references),
        "exact_match": float(
            any(normalized_answer == _normalize_text(reference) for reference in references)
        ),
    }


def _validate_query(query: Any) -> str:
    fields = {"query_id", "question", "task_mode"}
    if not isinstance(query, dict) or set(query) != fields:
        raise ValueError("schema query phải có đúng query_id, question, task_mode")
    query_id = query["query_id"]
    if not isinstance(query_id, str) or not query_id.strip():
        raise ValueError("query_id không hợp lệ trong queries")
    if not isinstance(query["question"], str) or not query["question"].strip():
        raise ValueError(f"question rỗng hoặc sai kiểu ở query {query_id}")
    if query["task_mode"] != "SNAPSHOT_QA":
        raise ValueError(f"task_mode không hợp lệ ở query {query_id}")
    return query_id


def _validate_label(label: Any, query_id: str) -> tuple[list[str], list[str]]:
    fields = {"query_id", "references", "relevant_articles"}
    if not isinstance(label, dict) or set(label) not in (fields, fields | {"metric_membership"}):
        raise ValueError(f"schema label sai ở query {query_id}")
    if label["query_id"] != query_id:
        raise ValueError(f"query_id label không khớp ở query {query_id}")
    references = label["references"]
    membership = label.get("metric_membership", ["QA", "RETRIEVAL"])
    if (
        not isinstance(membership, list)
        or not membership
        or any(item not in {"QA", "RETRIEVAL"} for item in membership)
        or len(membership) != len(set(membership))
    ):
        raise ValueError(f"metric_membership sai schema ở query {query_id}")
    if (
        not isinstance(references, list)
        or ("QA" in membership and not references)
        or ("QA" not in membership and references)
        or any(not isinstance(item, str) or not item.strip() for item in references)
    ):
        raise ValueError(f"reference rỗng hoặc sai kiểu ở query {query_id}")
    relevant_articles = label["relevant_articles"]
    if not isinstance(relevant_articles, list) or any(
        not isinstance(item, str) or not item.strip() for item in relevant_articles
    ):
        raise ValueError(f"relevant_articles sai schema ở query {query_id}")
    if "metric_membership" in label and (
        ("RETRIEVAL" in membership and not relevant_articles)
        or ("RETRIEVAL" not in membership and relevant_articles)
    ):
        raise ValueError(f"membership retrieval khác nhãn ở query {query_id}")
    return references, relevant_articles


def _validate_checkpoint(value: Any, field: str, query_id: str) -> list[str | None]:
    if not isinstance(value, list) or any(
        item is not None and (not isinstance(item, str) or not item.strip()) for item in value
    ):
        raise ValueError(f"retrieval.{field} sai schema ở query {query_id}")
    return value


def _validate_prediction(prediction: Any) -> dict[str, Any]:
    if not isinstance(prediction, dict) or set(prediction) != PREDICTION_FIELDS:
        raise ValueError("schema prediction không khớp runtime contract")
    query_id = prediction["query_id"]
    if not isinstance(query_id, str) or not query_id.strip():
        raise ValueError("query_id prediction không hợp lệ")
    if prediction["system"] not in SYSTEMS:
        raise ValueError(f"system không hợp lệ ở query {query_id}")
    if prediction["task_mode"] != "SNAPSHOT_QA":
        raise ValueError(f"task_mode prediction không hợp lệ ở query {query_id}")
    if not isinstance(prediction["run_status"], str):
        raise TypeError(f"run_status sai kiểu ở query {query_id}")
    if prediction["run_status"] not in {"COMPLETED", "RUN_FAILURE"}:
        raise ValueError(f"run_status không hợp lệ ở query {query_id}")
    if not isinstance(prediction["abstained"], bool):
        raise TypeError(f"abstained sai kiểu ở query {query_id}")
    for field in ("answer", "explanation"):
        if not isinstance(prediction[field], str):
            raise TypeError(f"{field} sai kiểu ở query {query_id}")
    if prediction["reason_code"] is not None and not isinstance(prediction["reason_code"], str):
        raise ValueError(f"reason_code sai kiểu ở query {query_id}")
    latency = prediction["latency_seconds"]
    if latency is not None and (
        isinstance(latency, bool)
        or not isinstance(latency, (int, float))
        or not math.isfinite(latency)
        or latency < 0
    ):
        raise ValueError(f"latency_seconds không hữu hạn hoặc âm ở query {query_id}")
    citations = prediction["citations"]
    if not isinstance(citations, list) or any(
        not isinstance(citation, dict)
        or not isinstance(citation.get("evidence_id"), str)
        or not citation["evidence_id"].strip()
        or not isinstance(citation.get("article_key"), str)
        or not citation["article_key"].strip()
        for citation in citations
    ):
        raise ValueError(f"citations sai schema ở query {query_id}")
    retrieval = prediction["retrieval"]
    if not isinstance(retrieval, dict) or set(retrieval) != RETRIEVAL_FIELDS:
        raise ValueError(f"retrieval sai schema ở query {query_id}")
    for field in RETRIEVAL_FIELDS:
        _validate_checkpoint(retrieval[field], field, query_id)
    return prediction


def _validate_mapping(mapping: Mapping[str, str | None] | None) -> None:
    if mapping is None:
        return
    if not isinstance(mapping, Mapping):
        raise TypeError("mapping phải là object")
    if any(not isinstance(source, str) for source in mapping) or any(
        target is not None and not isinstance(target, str) for target in mapping.values()
    ):
        raise TypeError("mapping key/value phải là chuỗi hoặc null")
    if any(not source.strip() for source in mapping) or any(
        target is not None and not target.strip() for target in mapping.values()
    ):
        raise ValueError("mapping phải ánh xạ source article key sang article_key hoặc null")


def _gold_articles(
    source_keys: Sequence[str], mapping: Mapping[str, str | None] | None
) -> set[tuple[str, str]]:
    articles = set()
    for source_key in source_keys:
        target = source_key if mapping is None else mapping.get(source_key)
        articles.add(("mapped", target) if target is not None else ("unmapped", source_key))
    return articles


def _ranked_articles(checkpoint: Sequence[str | None]) -> list[tuple[str, str] | None]:
    ranked: list[tuple[str, str] | None] = []
    seen: set[str] = set()
    for article_key in checkpoint:
        if article_key is None:
            ranked.append(None)
        elif article_key not in seen:
            seen.add(article_key)
            ranked.append(("mapped", article_key))
    return ranked


def _retrieval_scores(
    checkpoint: Sequence[str | None], gold_articles: set[tuple[str, str]]
) -> tuple[float | None, float | None]:
    if not gold_articles:
        return None, None
    ranked = _ranked_articles(checkpoint)[:10]
    found = {article for article in ranked if article is not None} & gold_articles
    recall = len(found) / len(gold_articles)
    reciprocal_rank = next(
        (1 / rank for rank, article in enumerate(ranked, start=1) if article in gold_articles),
        0.0,
    )
    return recall, reciprocal_rank


def _mean(values: Sequence[float]) -> dict[str, float | int | None]:
    return {"value": sum(values) / len(values) if values else None, "denominator": len(values)}


def _latency_summary(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {"median": None, "p95": None, "denominator": 0}
    ordered = sorted(values)
    p95_index = math.ceil(0.95 * len(ordered)) - 1
    return {
        "median": statistics.median(ordered),
        "p95": ordered[p95_index],
        "denominator": len(ordered),
    }


def score_records(
    queries: Sequence[dict[str, Any]],
    labels: Sequence[dict[str, Any]],
    predictions: Sequence[dict[str, Any]],
    *,
    mapping: Mapping[str, str | None] | None = None,
) -> dict[str, Any]:
    """Chấm đủ queries đã khóa và giữ nguyên mẫu số khi thiếu output hoặc mapping."""
    _validate_mapping(mapping)
    query_ids = [_validate_query(query) for query in queries]
    if len(query_ids) != len(set(query_ids)):
        raise ValueError("query_id trùng trong queries")
    query_set = set(query_ids)

    labels_by_query = {}
    for label in labels:
        if not isinstance(label, dict):
            raise TypeError("schema label phải là object")
        query_id = label.get("query_id")
        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError("query_id label không hợp lệ")
        if query_id not in query_set:
            raise ValueError(f"label có unknown query: {query_id}")
        if query_id in labels_by_query:
            raise ValueError(f"duplicate label cho query {query_id}")
        references, relevant_articles = _validate_label(label, query_id)
        labels_by_query[query_id] = (
            references,
            relevant_articles,
            label.get("metric_membership", ["QA", "RETRIEVAL"]),
        )
    if set(labels_by_query) != query_set:
        missing = sorted(query_set - set(labels_by_query))
        raise ValueError(f"label thiếu query: {missing}")

    predictions_by_system: dict[str, dict[str, dict[str, Any]]] = {system: {} for system in SYSTEMS}
    for raw_prediction in predictions:
        prediction = _validate_prediction(raw_prediction)
        query_id = prediction["query_id"]
        system = prediction["system"]
        if query_id not in query_set:
            raise ValueError(f"unknown query trong predictions: {query_id}")
        if query_id in predictions_by_system[system]:
            raise ValueError(f"duplicate prediction cho {system}/{query_id}")
        predictions_by_system[system][query_id] = prediction

    all_gold_keys = {key for _, article_keys, _ in labels_by_query.values() for key in article_keys}
    mapping_coverage = None
    if mapping is not None:
        mapped_count = sum(isinstance(mapping.get(source_key), str) for source_key in all_gold_keys)
        mapping_coverage = {
            "mapped": mapped_count,
            "total": len(all_gold_keys),
            "value": mapped_count / len(all_gold_keys) if all_gold_keys else None,
        }

    systems = {}
    for system in SYSTEMS:
        rows = []
        run_status_counts = Counter()
        reason_counts = Counter()
        latency_values = []
        metric_values: dict[str, list[float]] = {
            "article_recall_pre_rerank@10": [],
            "article_recall_post_rerank@10": [],
            "mrr_pre_rerank@10": [],
            "mrr_post_rerank@10": [],
            "article_presence_context": [],
            "token_f1": [],
            "rouge_l_f1": [],
            "exact_match": [],
            "answer_coverage": [],
            "failure_rate": [],
        }
        for query_id in query_ids:
            references, source_articles, membership = labels_by_query[query_id]
            prediction = predictions_by_system[system].get(query_id)
            if prediction is None:
                run_status = "RUN_FAILURE"
                abstained = False
                answer = ""
                reason_code = "MISSING_PREDICTION"
                latency = None
                pre_rerank: list[str | None] = []
                post_rerank: list[str | None] = []
                context: list[str | None] = []
            else:
                run_status = prediction["run_status"]
                abstained = prediction["abstained"]
                answer = prediction["answer"]
                reason_code = prediction["reason_code"]
                latency = prediction["latency_seconds"]
                pre_rerank = prediction["retrieval"]["pre_rerank"]
                post_rerank = prediction["retrieval"]["post_rerank"]
                context = prediction["retrieval"]["context"]

            run_status_counts[run_status] += 1
            if reason_code is not None:
                reason_counts[reason_code] += 1
            if latency is not None:
                latency_values.append(float(latency))

            gold_articles = _gold_articles(source_articles, mapping)
            pre_recall, pre_mrr = _retrieval_scores(pre_rerank, gold_articles)
            post_recall, post_mrr = _retrieval_scores(post_rerank, gold_articles)
            context_articles = {
                ("mapped", article_key) for article_key in context if article_key is not None
            }
            context_presence = (
                len(context_articles & gold_articles) / len(gold_articles)
                if gold_articles
                else None
            )
            answer_scores = (
                _answer_scores(answer, references, abstained or run_status == "RUN_FAILURE")
                if "QA" in membership
                else {"token_f1": None, "rouge_l_f1": None, "exact_match": None}
            )
            answer_coverage = float(
                run_status == "COMPLETED" and not abstained and bool(answer.strip())
            )
            failure_rate = float(run_status == "RUN_FAILURE")
            row = {
                "query_id": query_id,
                "run_status": run_status,
                "abstained": abstained,
                "reason_code": reason_code,
                "article_recall_pre_rerank@10": pre_recall,
                "article_recall_post_rerank@10": post_recall,
                "mrr_pre_rerank@10": pre_mrr,
                "mrr_post_rerank@10": post_mrr,
                "article_presence_context": context_presence,
                **answer_scores,
                "answer_coverage": answer_coverage,
                "failure_rate": failure_rate,
                "latency_seconds": latency,
            }
            rows.append(row)
            for metric in (
                "article_recall_pre_rerank@10",
                "article_recall_post_rerank@10",
                "mrr_pre_rerank@10",
                "mrr_post_rerank@10",
                "article_presence_context",
            ):
                if row[metric] is not None:
                    metric_values[metric].append(row[metric])
            for metric in (
                "token_f1",
                "rouge_l_f1",
                "exact_match",
                "answer_coverage",
                "failure_rate",
            ):
                if row[metric] is not None:
                    metric_values[metric].append(row[metric])

        macro = {name: _mean(values) for name, values in metric_values.items()}
        macro["latency_seconds"] = _latency_summary(latency_values)
        systems[system] = {
            "query_count": len(query_ids),
            "macro": macro,
            "status_counts": dict(sorted(run_status_counts.items())),
            "reason_counts": dict(sorted(reason_counts.items())),
            "per_query": rows,
        }

    report = {
        "benchmark_scope": {"task_mode": "SNAPSHOT_QA", "normative_claim": False},
        "query_count": len(query_ids),
        "systems": systems,
    }
    if mapping_coverage is not None:
        report["mapping_coverage"] = mapping_coverage
    return report


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"JSONL không hợp lệ tại {path}:{line_number}") from error
            if not isinstance(row, dict):
                raise TypeError(f"JSONL phải chứa object tại {path}:{line_number}")
            rows.append(row)
    return rows


def _read_mapping(path: Path) -> dict[str, str | None] | None:
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as stream:
        mapping = json.load(stream)
    if not isinstance(mapping, dict):
        raise TypeError("mapping.json phải là object source article key → article_key")
    if "articles" in mapping:
        if mapping.get("schema_version") != 1 or not isinstance(mapping["articles"], dict):
            raise ValueError("mapping corpus sai schema")
        mapping = {key: row.get("article_key") for key, row in mapping["articles"].items()}
    _validate_mapping(mapping)
    return mapping


def _load_dataset(dataset_dir: Path) -> tuple[list[dict], list[dict], dict | None]:
    manifest = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") == 2:
        from .cohort import verify_cohort

        verify_cohort(dataset_dir, require_ready=True)
    else:
        from .dataset import verify_dataset

        verify_dataset(dataset_dir)
    queries = _read_jsonl(dataset_dir / "queries.jsonl")
    labels = _read_jsonl(dataset_dir / "labels.jsonl")
    mapping = _read_mapping(dataset_dir / "mapping.json")
    return queries, labels, mapping


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chấm kết quả retrieval và QA SNAPSHOT_QA.")
    parser.add_argument("--dataset-dir", required=True, type=Path)
    parser.add_argument("--predictions", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        queries, labels, mapping = _load_dataset(args.dataset_dir)
        predictions = _read_jsonl(args.predictions)
        report = score_records(queries, labels, predictions, mapping=mapping)
        report["input_sha256"] = {
            name: hashlib.sha256((args.dataset_dir / name).read_bytes()).hexdigest()
            for name in ("manifest.json", "queries.jsonl", "labels.jsonl", "mapping.json")
        }
        report["predictions_sha256"] = hashlib.sha256(args.predictions.read_bytes()).hexdigest()
        report["code_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        report["responsible_person"] = "Trần Phúc Toàn"
        args.output_dir.mkdir(parents=True, exist_ok=True)
        output_path = args.output_dir / "scoring_report.json"
        with output_path.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
    except (OSError, TypeError, ValueError) as error:
        print(f"Lỗi chấm điểm: {error}", file=sys.stderr)
        return 2
    print(f"Đã ghi báo cáo: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
