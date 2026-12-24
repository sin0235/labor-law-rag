"""Chấm cohort nguồn với mẫu số cố định, không suy gold temporal hoặc đủ bằng chứng."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from labor_law_rag.indexing.metadata import normalize_reference_key

from .cohort_sources import canonical, digest, normalized, strict_json
from .scoring import _answer_scores, _gold_articles, _latency_summary, _mean, _retrieval_scores
from .source_binding import _safe
from .source_evidence import score_source_label
from .source_runtime import _context_rows, _retrieval_keys, load_source_queries


def _aggregate(rows):
    keys = sorted({key for row in rows for key in row["metrics"]})
    return {
        key: _mean([row["metrics"][key] for row in rows if key in row["metrics"]]) for key in keys
    }


def _missing_fact_expected(label):
    states = [f["state"] for issue in label["issues"] for f in issue["fact_requirements"]]
    if "MISSING" in states:
        return True
    if (
        states
        and label["issue_coverage"] == "COMPLETE"
        and all(issue["fact_requirements"] for issue in label["issues"])
        and all(state in {"PRESENT", "NOT_REQUIRED"} for state in states)
    ):
        return False
    return None


def gold_label_coverage(queries, labels, clauses):
    """Kiểm kê mẫu số và facet từ nhãn đã khóa, không tự chứng nhận đủ mọi năng lực."""
    query_ids = {query["query_id"] for query in queries}
    label_ids = {label["query_id"] for label in labels}
    if (
        len(query_ids) != len(queries)
        or len(label_ids) != len(labels)
        or not label_ids <= query_ids
    ):
        raise ValueError("Coverage có ID trùng hoặc gold ngoài cohort")
    facets, time_values, time_scopes = defaultdict(set), Counter(), Counter()
    for label in labels:
        qid = label["query_id"]
        facets[
            "COMPLETE_ISSUE_ANNOTATION"
            if label["issue_coverage"] == "COMPLETE"
            else "PARTIAL_ISSUE_ANNOTATION"
        ].add(qid)
        facets[
            {
                True: "MISSING_FACT_POSITIVE",
                False: "MISSING_FACT_NEGATIVE",
                None: "FACT_REQUIREMENT_UNCLASSIFIED",
            }[_missing_fact_expected(label)]
        ].add(qid)
        if len(label["issues"]) > 1:
            facets["MULTI_ISSUE"].add(qid)
        anchors = set()
        for issue in label["issues"]:
            facets[issue["intent"]].add(qid)
            if len(issue["alternative_evidence_sets"]) > 1:
                facets["ALTERNATIVE_SUFFICIENT_SETS"].add(qid)
            for alternative in issue["alternative_evidence_sets"]:
                if len(alternative) > 1:
                    facets["MULTI_CLAUSE_OBLIGATION"].add(qid)
                documents = {clauses[item["clause_id"]]["document_number"] for item in alternative}
                if len(documents) > 1:
                    facets["CROSS_DOCUMENT_OBLIGATION"].add(qid)
                for item in alternative:
                    facets["EVIDENCE_ROLE:" + item["role"]].add(qid)
            for check in issue["temporal_applicability_gold"]:
                scope = check.get("decision_scope", "CASE_APPLICABILITY")
                time_values[check["expected"]] += 1
                time_scopes[scope] += 1
                facets["TEMPORAL:" + scope + ":" + check["expected"]].add(qid)
                anchor = {k: check[k] for k in ("legal_date", "legal_interval") if k in check}
                anchors.add(canonical(anchor))
                precision = "DAY_PRECISION"
                if "legal_interval" in check:
                    start, end = (
                        date.fromisoformat(check["legal_interval"][key]) for key in ("start", "end")
                    )
                    precision = "MONTH_PRECISION"
                    if (
                        start.month == end.month == 1
                        and start.day == end.day == 1
                        and end.year > start.year
                    ):
                        precision = (
                            "YEAR_RANGE_PRECISION"
                            if end.year - start.year > 1
                            else "YEAR_PRECISION"
                        )
                facets[precision].add(qid)
        if len(anchors) > 1:
            facets["MULTIPLE_LABELED_TIME_ANCHORS"].add(qid)
    required = (
        "RULE_LOOKUP",
        "CASE_APPLICATION",
        "MULTI_ISSUE",
        "ALTERNATIVE_SUFFICIENT_SETS",
        "MULTI_CLAUSE_OBLIGATION",
        "CROSS_DOCUMENT_OBLIGATION",
        "MISSING_FACT_POSITIVE",
        "MISSING_FACT_NEGATIVE",
        "DAY_PRECISION",
        "MONTH_PRECISION",
        "MULTIPLE_LABELED_TIME_ANCHORS",
        "EVIDENCE_ROLE:DEFINITION_SCOPE",
        "EVIDENCE_ROLE:CONDITION_EXCEPTION",
        "EVIDENCE_ROLE:TRANSITION",
        "EVIDENCE_ROLE:HISTORICAL_BACKGROUND",
    )
    families = {label["query_id"]: label["family_id"] for label in labels}
    facet_counts = {
        key: {
            "queries": len(ids),
            "families": len({families[qid] for qid in ids}),
            "query_ids": sorted(ids),
        }
        for key, ids in sorted({key: facets[key] for key in set(required) | set(facets)}.items())
    }
    return {
        "scope": "LOCKED_LABEL_COVERAGE_NOT_SEMANTIC_CERTIFICATION",
        "source_queries": len(queries),
        "gold_queries": len(labels),
        "label_gap_queries": len(query_ids - label_ids),
        "label_gap_query_ids": sorted(query_ids - label_ids),
        "facets": facet_counts,
        "empty_facets": sorted(key for key in required if not facets[key]),
        "temporal_assertion_values": dict(time_values),
        "temporal_decision_scopes": dict(time_scopes),
        "semantic_dimensions_not_certified": [
            "EXHAUSTIVE_ISSUE_AND_EVIDENCE_COMPLETENESS",
            "LEGAL_INTERPRETATION_CORRECTNESS",
            "CHANGE_HISTORY_ACTION_PATH_GOLD",
            "CASE_ELIGIBILITY_WITH_SOURCE_COVERAGE",
        ],
        "normative_gold_certified": False,
        "comprehensive_evaluation_ready": False,
    }


def _content_span(span):
    start, end = span.get("start"), span.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        return None
    text = span.get("text")
    if isinstance(text, str) and len(text) == end - start:
        punctuation = " \t\r\n.,;:?!…"
        return start + len(text) - len(text.lstrip(punctuation)), start + len(
            text.rstrip(punctuation)
        )
    return start, end


def score_query_time_bindings(labels, predictions, trace_by_key):
    """Đối chiếu mốc của issue; không dùng ngày đúng để suy applicability đúng."""
    outputs = {(p["system"], p["query_id"]): p for p in predictions}
    rows = []
    for label in labels:
        key = ("C1", label["query_id"])
        completed = outputs.get(key, {}).get("run_status") == "COMPLETED"
        plans = [
            e.get("query_plan") for e in trace_by_key.get(key, []) if e.get("stage") == "QUERY_PLAN"
        ]
        plan = plans[0] if len(plans) == 1 and isinstance(plans[0], dict) else None
        for issue in label["issues"]:
            anchors = {
                canonical({k: c[k] for k in ("legal_date", "legal_interval") if k in c}): c
                for c in issue.get("temporal_applicability_gold", [])
            }
            for check in anchors.values():
                gold_bounds = _content_span(issue["question_span"])
                if gold_bounds is None:
                    raise ValueError("Issue gold thiếu question_span hợp lệ")
                gold_start, gold_end = gold_bounds
                candidates = []
                for native in (plan or {}).get("issues", []):
                    source_span = native.get("source_span")
                    bounds = _content_span(source_span) if isinstance(source_span, dict) else None
                    if bounds is not None:
                        start, end = bounds
                        if start < end and (
                            start <= gold_start < gold_end <= end
                            or gold_start <= start < end <= gold_end
                        ):
                            candidates.append(native)
                bound = candidates[0] if len(candidates) == 1 else None
                reason, correct = "MISSING_OR_AMBIGUOUS_PLAN", False
                if not completed:
                    reason = "RUN_FAILURE_OR_MISSING_OUTPUT"
                elif plan is not None and bound is None:
                    reason = "UNBOUND_OR_AMBIGUOUS_GOLD_ISSUE"
                elif plan is not None and bound is not None:
                    interval = bound.get("legal_interval")
                    interval = (
                        {k: interval.get(k) for k in ("start", "end")}
                        if isinstance(interval, dict)
                        else None
                    )
                    expected_interval = check.get("legal_interval")
                    if expected_interval is not None:
                        # Gold dùng cận cuối exclusive; QueryPlan giữ ngày cuối inclusive.
                        expected_interval = {
                            "start": expected_interval["start"],
                            "end": (
                                date.fromisoformat(expected_interval["end"]) - timedelta(days=1)
                            ).isoformat(),
                        }
                    correct = (
                        plan.get("intent")
                        in {"LEGAL_STATE", "APPLICABILITY_WITH_FACTS", "INTERDOCUMENT_APPLICATION"}
                        and bound.get("legal_as_of") == check.get("legal_date")
                        and interval == expected_interval
                    )
                    reason = "MATCH" if correct else "WRONG_TIME_OR_PRECISION"
                warning = None
                if (
                    completed
                    and plan is not None
                    and bound is not None
                    and plan.get("intent")
                    in {
                        "LEGAL_STATE",
                        "APPLICABILITY_WITH_FACTS",
                        "INTERDOCUMENT_APPLICATION",
                    }
                ):
                    native_id = bound.get("issue_id")
                    if (
                        isinstance(native_id, str)
                        and native_id
                        and sum(i.get("issue_id") == native_id for i in plan["issues"]) == 1
                    ):
                        # Chỉ đối chứng cảnh báo của issue đã ghép, không dùng reason toàn câu.
                        warning = any(
                            field.get("issue_id") == native_id
                            and field.get("reason") == "MISSING_LEGAL_TIME"
                            for field in plan.get("unresolved_fields", [])
                        )
                rows.append(
                    {
                        "query_id": label["query_id"],
                        "issue_id": issue["issue_id"],
                        "family_id": label["family_id"],
                        "evaluation_role": label["evaluation_role"],
                        "expected": {
                            k: check[k] for k in ("legal_date", "legal_interval") if k in check
                        },
                        "correct": correct,
                        "reason": reason,
                        "missing_time_warning": warning,
                    }
                )
    warnings = [r["missing_time_warning"] for r in rows if r["missing_time_warning"] is not None]
    return {
        "scope": "QUERY_PLAN_ANCHOR_PROJECTION_NOT_ELIGIBILITY",
        "systems": {
            "B0": {"status": "NOT_EVALUATED_BY_B0"},
            "C1": {
                "anchor_count": len(rows),
                "query_count": len({r["query_id"] for r in rows}),
                "time_anchor_accuracy": _mean([float(r["correct"]) for r in rows]),
                "reason_counts": dict(Counter(r["reason"] for r in rows)),
                "per_anchor": rows,
                "missing_legal_time": {
                    "scope": "ISSUE_LEVEL_EXPLICIT_GOLD_TIME_CONTROLS",
                    "assessed_negative_anchors": len(warnings),
                    "unassessed_anchors": len(rows) - len(warnings),
                    "false_positive_count": sum(warnings),
                    "false_positive_rate": _mean([float(w) for w in warnings]),
                    "positive_case_recall_status": "NOT_MEASURED_NO_POSITIVE_CONTROLS",
                },
            },
        },
    }


def _span_covered(clause, contexts):
    expected = normalized(clause["text"])
    words = expected.split()
    versions = defaultdict(list)
    for index, value in enumerate(contexts):
        matches = value.get("article_key") == clause["article_key"]
        if clause["article_key"] is None:
            number = value.get("citation", {}).get("document_number")
            expected_number = clause.get("document_number")
            matches = bool(
                isinstance(number, str)
                and number.strip()
                and isinstance(expected_number, str)
                and expected_number.strip()
                and normalize_reference_key(number) == normalize_reference_key(expected_number)
            )
        if matches and isinstance(value.get("text"), str):
            versions[value.get("version_id") or ("UNBOUND_CHUNK", index)].append(
                normalized(value["text"])
            )
    for texts in versions.values():
        if any(expected in text for text in texts):
            return True
        # shortcut: span ngắn cần nguyên văn trong một chunk; chỉ ghép khi có anchor >= 8 từ duy nhất.
        covered = [False] * len(words)
        for text in texts:
            for block in SequenceMatcher(
                None, words, text.split(), autojunk=False
            ).get_matching_blocks():
                if block.size < 8:
                    continue
                anchor = words[block.a : block.a + block.size]
                if (
                    sum(
                        words[i : i + block.size] == anchor
                        for i in range(len(words) - block.size + 1)
                    )
                    != 1
                ):
                    continue
                covered[block.a : block.a + block.size] = [True] * block.size
        if covered and all(covered):
            return True
    return False


def score_gold_obligations(labels: list[dict], clauses: dict, predictions: list[dict]) -> dict:
    """Chấm yêu cầu span đã khóa và cảnh báo facts; không tự chấm Eligible từ context."""
    by_id = {row["query_id"]: row for row in labels}
    if not by_id or len(by_id) != len(labels):
        raise ValueError("Gold rỗng hoặc trùng query")
    outputs = {}
    for row in predictions:
        if row["query_id"] not in by_id:
            continue
        key = (row["system"], row["query_id"])
        if key[0] not in {"B0", "C1"} or key in outputs:
            raise ValueError("Prediction gold trùng hoặc sai system")
        outputs[key] = row
    systems = {}
    for system in ("B0", "C1"):
        completion, per_query = [], []
        negatives = completed_negatives = false_positives = positives = true_positives = 0
        for query_id, label in by_id.items():
            row = outputs.get((system, query_id))
            completed = row is not None and row["run_status"] == "COMPLETED"
            contexts = row.get("contexts", []) if completed and row is not None else []
            prompts = defaultdict(list)
            for index, value in enumerate(contexts):
                prompts[value.get("context_sha256") or ("UNBOUND_CHUNK", index)].append(value)
            prompt_hits = [
                {key for key, clause in clauses.items() if _span_covered(clause, values)}
                for values in prompts.values()
            ]
            issue_completion = [
                float(
                    completed
                    and any(
                        all(item["clause_id"] in hits for item in alternative)
                        for hits in prompt_hits
                        for alternative in issue["alternative_evidence_sets"]
                    )
                )
                for issue in label["issues"]
            ]
            completion.extend(issue_completion)
            expected_warning = _missing_fact_expected(label)
            positive = expected_warning is True
            negative = expected_warning is False
            warned = bool(
                completed
                and row is not None
                and row.get("status") == "NEED_CASE_FACT_CLARIFICATION"
            )
            positives += positive
            negatives += negative
            completed_negatives += negative and completed
            false_positives += negative and warned
            true_positives += positive and warned
            per_query.append(
                {
                    "query_id": query_id,
                    "family_id": label["family_id"],
                    "evaluation_role": label["evaluation_role"],
                    "completed": completed,
                    "issue_completion": issue_completion,
                    "missing_case_fact_expected": True if positive else False if negative else None,
                    "warned_missing_case_fact": warned,
                    "metrics": {
                        "grounded_obligation_completion": sum(issue_completion)
                        / len(issue_completion),
                        **(
                            {
                                "grounded_query_obligation_completion": float(
                                    completed
                                    and any(
                                        all(
                                            any(
                                                all(
                                                    item["clause_id"] in hits
                                                    for item in alternative
                                                )
                                                for alternative in issue[
                                                    "alternative_evidence_sets"
                                                ]
                                            )
                                            for issue in label["issues"]
                                        )
                                        for hits in prompt_hits
                                    )
                                )
                            }
                            if label["issue_coverage"] == "COMPLETE"
                            else {}
                        ),
                        **(
                            {"no_false_warning_success": float(completed and not warned)}
                            if negative
                            else {}
                        ),
                        **({"missing_fact_recall": float(warned)} if positive else {}),
                    },
                }
            )
        families, roles = defaultdict(list), defaultdict(list)
        for row in per_query:
            families[row["family_id"]].append(row)
            roles[row["evaluation_role"]].append(row)
        systems[system] = {
            "grounded_obligation_completion": _mean(completion),
            "grounded_query_obligation_completion": _mean(
                [
                    r["metrics"]["grounded_query_obligation_completion"]
                    for r in per_query
                    if "grounded_query_obligation_completion" in r["metrics"]
                ]
            ),
            "family_count": len(families),
            "family_macro": _aggregate(
                [
                    {"metrics": {key: value["value"] for key, value in _aggregate(rows).items()}}
                    for rows in families.values()
                ]
            ),
            "by_evaluation_role": {role: _aggregate(rows) for role, rows in roles.items()},
            "missing_case_fact": {
                "positive_cases": positives,
                "negative_cases": negatives,
                "unclassified_cases": len(by_id) - positives - negatives,
                "completed_negatives": completed_negatives,
                "false_positive_count": false_positives,
                "false_positive_rate": false_positives / completed_negatives
                if completed_negatives
                else None,
                "missing_fact_recall": true_positives / positives if positives else None,
                "no_false_warning_success": _mean(
                    [
                        float(r["completed"] and not r["warned_missing_case_fact"])
                        for r in per_query
                        if r["missing_case_fact_expected"] is False
                    ]
                ),
            },
            "per_query": per_query,
        }
    return {
        "query_count": len(labels),
        "evaluation_role": "DEVELOPMENT_GOLD_SEED_PENDING_EXTENDED_FAMILY_AUDIT",
        "systems": systems,
        "evidence_metric_scope": "EXACT_SOURCE_TEXT_UNION_SAME_PROMPT_AND_VERSION_UNIQUE_TOKEN_ANCHORS",
        "not_measured": [
            "temporal_applicability_accuracy",
            "semantic_entailment",
            "full_case_conclusion_completeness",
            "predicted_issue_role_accuracy",
        ],
        "family_audit_required": True,
        "normative_gold_certified": False,
    }


def score_source_records(queries: list[dict], labels: list[dict], predictions: list[dict]) -> dict:
    """Chấm đủ input đã khóa; missing output/failure có điểm 0 và giữ mẫu số."""
    query_ids = [row["query_id"] for row in queries]
    if not query_ids or len(query_ids) != len(set(query_ids)):
        raise ValueError("Cohort rỗng hoặc query ID trùng")
    by_id = {row["query_id"]: row for row in labels}
    if len(by_id) != len(labels) or set(by_id) != set(query_ids):
        raise ValueError("Label thiếu, trùng hoặc có query ngoài cohort")
    for label in labels:
        if (
            not isinstance(label.get("references"), list)
            or not label["references"]
            or any(not isinstance(value, str) or not value.strip() for value in label["references"])
            or not label.get("family_id")
            or label.get("evaluation_role")
            not in {"NO_MATCH_DECLARED_INVENTORY", "DEVELOPMENT_EXPOSED"}
        ):
            raise ValueError("Label nguồn thiếu reference/family/role")
    outputs = {}
    for row in predictions:
        key = (row["system"], row["query_id"])
        if key[0] not in {"B0", "C1"} or key[1] not in by_id:
            raise ValueError("Prediction có system/query ngoài cohort")
        if key in outputs:
            raise ValueError("Prediction trùng system/query")
        if (
            row.get("run_status") not in {"COMPLETED", "RUN_FAILURE"}
            or type(row.get("abstained")) is not bool
            or not isinstance(row.get("answer"), str)
            or row.get("reason_code") is not None
            and not isinstance(row["reason_code"], str)
        ):
            raise ValueError("Prediction sai contract")
        latency = row.get("latency_seconds")
        if latency is not None and (
            isinstance(latency, bool)
            or not isinstance(latency, (int, float))
            or not math.isfinite(latency)
            or latency < 0
        ):
            raise ValueError("Latency phải hữu hạn và không âm")
        if (
            not isinstance(row.get("retrieval"), dict)
            or set(row["retrieval"]) != {"pre_rerank", "post_rerank"}
            or any(
                not isinstance(values, list)
                or any(
                    value is not None and (not isinstance(value, str) or not value.strip())
                    for value in values
                )
                for values in row["retrieval"].values()
            )
        ):
            raise ValueError("Retrieval checkpoint sai contract")
        outputs[key] = row
    systems, per_system = {}, {}
    for system in ("B0", "C1"):
        rows, reasons, statuses, latencies = [], Counter(), Counter(), []
        for query_id in query_ids:
            label, prediction = by_id[query_id], outputs.get((system, query_id))
            completed = prediction is not None and prediction["run_status"] == "COMPLETED"
            answer = prediction["answer"] if completed and prediction is not None else ""
            abstained = not completed or prediction is None or prediction["abstained"]
            metrics: dict[str, float | None] = dict(
                _answer_scores(answer, label["references"], abstained)
            )
            metrics.update(score_source_label(label, prediction))
            metrics["failure_rate"] = float(not completed)
            metrics["answer_coverage"] = float(completed and not abstained and bool(answer.strip()))
            gold = _gold_articles(label["source_article_keys"], None)
            if gold:
                for stage in ("pre_rerank", "post_rerank"):
                    ranked = (
                        prediction["retrieval"][stage]
                        if completed and prediction is not None
                        else []
                    )
                    recall, mrr = _retrieval_scores(ranked, gold)
                    metrics[f"article_recall_{stage}@10"] = recall
                    metrics[f"mrr_{stage}@10"] = mrr
            reason = prediction.get("reason_code") if prediction else "MISSING_PREDICTION"
            status = prediction.get("status") if prediction else "RUN_FAILURE"
            reasons[reason or "NONE"] += 1
            statuses[status or "RUN_FAILURE"] += 1
            if prediction and prediction.get("latency_seconds") is not None:
                latencies.append(prediction["latency_seconds"])
            rows.append(
                {
                    "query_id": query_id,
                    "family_id": label["family_id"],
                    "evaluation_role": label["evaluation_role"],
                    "reason_code": reason,
                    "status": status,
                    "metrics": metrics,
                }
            )
        families = defaultdict(list)
        roles = defaultdict(list)
        for row in rows:
            families[row["family_id"]].append(row)
            roles[row["evaluation_role"]].append(row)
        family_scores = [
            {"metrics": {key: item["value"] for key, item in _aggregate(members).items()}}
            for members in families.values()
        ]
        systems[system] = {
            "metrics": _aggregate(rows),
            "family_macro": _aggregate(family_scores),
            "family_count": len(families),
            "by_evaluation_role": {role: _aggregate(members) for role, members in roles.items()},
            "status_counts": dict(statuses),
            "reason_counts": dict(reasons),
            "latency_seconds": _latency_summary(latencies),
            "per_query": rows,
        }
        per_system[system] = rows
    differences = [
        {"metrics": {key: right["metrics"][key] - value for key, value in left["metrics"].items()}}
        for left, right in zip(per_system["B0"], per_system["C1"], strict=True)
    ]
    return {
        "schema_version": 1,
        "namespace": "expand",
        "query_count": len(query_ids),
        "setting": "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
        "systems": systems,
        "paired_difference_c1_minus_b0": _aggregate(differences),
        "family_independence": "NOT_CERTIFIED",
        "normative_gold_certified": False,
        "not_measured": [
            "temporal_applicability",
            "evidence_completeness",
            "issue_status_accuracy",
            "false_positive_rate",
        ],
        "latency_scope": "PIPELINE_RUN_CALL",
        "responsible_person": "Trần Phúc Toàn",
    }


def score_source_run(
    dataset_dir: Path,
    binding_path: Path,
    run_dir: Path,
    output_path: Path,
    *,
    gold_dir: Path | None = None,
    family_audit_dir: Path | None = None,
    project_root: Path | None = None,
) -> dict:
    """Kiểm lineage và tái chiếu trace trước khi chấm output thực đã ghi."""
    dataset, run = _safe(dataset_dir), _safe(run_dir)
    manifest, queries = load_source_queries(dataset)
    source_hash = digest((dataset / "manifest.json").read_bytes())
    labels_raw = _safe(dataset / "labels.jsonl").read_bytes()
    if digest(labels_raw) != manifest["files_sha256"]["labels.jsonl"]:
        raise ValueError("Label sai checksum")
    labels = [strict_json(line) for line in labels_raw.splitlines()]
    receipt_path = _safe(run / "execution_receipt.json")
    receipt = strict_json(receipt_path.read_bytes())
    binding_raw = _safe(binding_path).read_bytes()
    binding = strict_json(binding_raw)
    if (
        receipt.get("status") != "CONSUMER_RUN_FINISHED"
        or receipt.get("namespace") != "expand"
        or receipt.get("source_manifest_sha256") != source_hash
        or receipt.get("queries_sha256") != manifest["files_sha256"]["queries.jsonl"]
        or receipt.get("binding_sha256") != digest(binding_raw)
        or binding.get("source_manifest_sha256") != source_hash
    ):
        raise ValueError("Receipt không khớp cohort/binding")
    from .source_runtime import _execution_queries

    cohort_query_ids = {q["query_id"] for q in queries}
    queries = _execution_queries(queries, manifest, receipt, run)
    selected_query_ids = {q["query_id"] for q in queries}
    labels = [label for label in labels if label["query_id"] in selected_query_ids]
    names = {"predictions.jsonl", "consumer_trace.jsonl"}
    if set(receipt["output_sha256"]) != names:
        raise ValueError("Receipt sai allowlist output")
    payloads = {}
    for name in names:
        raw = _safe(run / name).read_bytes()
        if digest(raw) != receipt["output_sha256"][name]:
            raise ValueError("Output sai checksum")
        payloads[name] = [strict_json(line) for line in raw.splitlines()]
    metadata = {}
    for system in ("B0", "C1"):
        index = binding["index_inputs"][system]
        directory = _safe(index["metadata_dir"])
        raw = _safe(directory / "metadata.jsonl").read_bytes()
        if (
            digest(raw) != index["metadata_sha256"]
            or digest(_safe(directory / "index_manifest.json").read_bytes())
            != index["index_manifest_sha256"]
        ):
            raise ValueError("Index đã thay đổi so với binding")
        metadata[system] = [strict_json(line) for line in raw.splitlines()]
    trace_by_key = {}
    questions = {row["query_id"]: row["question"] for row in queries}
    for row in payloads["consumer_trace.jsonl"]:
        key = (row["system"], row["query_id"])
        if key in trace_by_key or key[0] not in metadata or key[1] not in questions:
            raise ValueError("Trace trùng hoặc ngoài system/query cohort")
        trace_by_key[key] = row["events"]
    predictions = payloads["predictions.jsonl"]
    for prediction in predictions:
        key = (prediction["system"], prediction["query_id"])
        if key not in trace_by_key:
            raise ValueError("Prediction thiếu trace")
        events = trace_by_key[key]
        if prediction["run_status"] == "COMPLETED":
            for event in events:
                if (
                    event.get("stage") == "QUERY_PLAN"
                    and event.get("query_plan") is not None
                    and event["query_plan"].get("question") != questions[key[1]]
                ):
                    raise ValueError("Trace QueryPlan trộn input từ câu hỏi khác")
                if event.get("stage") == "GENERATOR_CONTEXT" and (
                    event["context"]["question"] != questions[key[1]]
                    or event["context"]["system"] != key[0]
                ):
                    raise ValueError("Trace trộn context từ input khác")
            if prediction["contexts"] != _context_rows(events) or prediction[
                "retrieval"
            ] != _retrieval_keys(events, metadata[key[0]]):
                raise ValueError("Prediction không khớp trace context/retrieval thực")
        elif prediction["contexts"] or any(prediction["retrieval"].values()):
            raise ValueError("Run failure không được tính hit context/retrieval")
    commitment = receipt.get("evaluation_label_commitment")
    gold, audit = None, None
    by_query: dict[str, dict] = {}
    if gold_dir is not None or family_audit_dir is not None or commitment is not None:
        from .source_families import verify_family_audit
        from .source_gold import verify_source_gold

        if not commitment:
            raise ValueError("Gold/family chưa được khóa trước inference")
        expected_code = {
            name: digest(Path(__file__).with_name(name).read_bytes())
            for name in ("source_scoring.py", "scoring.py", "source_evidence.py")
        }
        if commitment.get("scoring_code_sha256") != expected_code:
            raise ValueError("Code chấm khác bản khóa trước inference")
        if gold_dir is None or family_audit_dir is None:
            raise ValueError("Báo cáo cần đúng gold và family đã khóa trước inference")
        gold, audit = _safe(gold_dir), _safe(family_audit_dir)
        if commitment.get("gold_manifest_sha256") != digest(
            (gold / "manifest.json").read_bytes()
        ) or commitment.get("family_audit_manifest_sha256") != digest(
            (audit / "manifest.json").read_bytes()
        ):
            raise ValueError("Gold/family khác hash đã khóa trước inference")
        verify_source_gold(gold, dataset, project_root or Path.cwd())
        verify_family_audit(audit, dataset, gold)
        assignments = [
            strict_json(line) for line in (audit / "query_roles.jsonl").read_bytes().splitlines()
        ]
        by_query = {r["query_id"]: r for r in assignments}
        if len(by_query) != len(assignments) or set(by_query) != cohort_query_ids:
            raise ValueError("Family audit thiếu hoặc trùng query")
        labels = [
            {
                **label,
                "family_id": by_query[label["query_id"]]["family_id"],
                "evaluation_role": by_query[label["query_id"]]["evaluation_role"],
            }
            for label in labels
        ]
    result = score_source_records(queries, labels, predictions)
    if receipt.get("execution_query_ids") is not None:
        result["execution_scope"] = {
            "status": "PRECOMMITTED_QUERY_SUBSET",
            "cohort_query_count": len(cohort_query_ids),
            "executed_query_count": len(queries),
            "execution_query_ids": receipt["execution_query_ids"],
            "selection_commitment_sha256": receipt["execution_selection_sha256"],
        }
    result["inputs_sha256"] = {
        "source_manifest": source_hash,
        "binding": digest(binding_raw),
        "execution_receipt": digest(receipt_path.read_bytes()),
        **receipt["output_sha256"],
    }
    result["code_sha256"] = digest(Path(__file__).read_bytes())
    if gold is not None and audit is not None:
        gold_labels = [
            {
                **label,
                "family_id": by_query[label["query_id"]]["family_id"],
                "evaluation_role": by_query[label["query_id"]]["evaluation_role"],
            }
            for label in map(strict_json, (gold / "labels.jsonl").read_bytes().splitlines())
            if label["query_id"] in selected_query_ids
        ]
        gold_clauses = strict_json((gold / "clauses.json").read_bytes())
        result["gold_label_coverage"] = gold_label_coverage(queries, gold_labels, gold_clauses)
        result["gold_supplement"] = score_gold_obligations(
            gold_labels,
            gold_clauses,
            predictions,
        )
        result["query_time_bindings"] = score_query_time_bindings(
            gold_labels, predictions, trace_by_key
        )
        result["inputs_sha256"]["gold_manifest"] = digest((gold / "manifest.json").read_bytes())
        result["inputs_sha256"]["family_audit_manifest"] = digest(
            (audit / "manifest.json").read_bytes()
        )
        result["family_assignment_source"] = "PRECOMMITTED_GOLD_TARGET_FAMILY_CLOSURE"
        result["gold_supplement"]["family_audit_required"] = False
        result["gold_supplement"]["evaluation_role"] = "AUDITED_DECLARED_INVENTORY_NOT_CERTIFIED"
    path = _safe(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(canonical(result))
    return result


def main(argv=None):
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--binding", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path)
    parser.add_argument("--family-audit", type=Path)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    report = score_source_run(
        args.dataset,
        args.binding,
        args.run_dir,
        args.output,
        gold_dir=args.gold_dir,
        family_audit_dir=args.family_audit,
        project_root=args.project_root,
    )
    print(
        json.dumps(
            {"queries": report["query_count"], "output": str(args.output)}, ensure_ascii=False
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
