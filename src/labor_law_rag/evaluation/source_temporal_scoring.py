"""Chấm quyết định temporal C1 theo gold cố định và alignment nguồn."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from labor_law_rag.temporal.eligibility import query_plan_sha256

from .cohort_sources import canonical, digest, strict_json
from .scoring import _mean
from .source_binding import _safe
from .source_scoring import _aggregate, _content_span, _span_covered

_SYSTEMS = {"B0", "C1"}
_STATUSES = {"TRUE", "FALSE", "UNKNOWN"}
_SCOPES = {"CASE_APPLICABILITY", "TEMPORAL_VALIDITY"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} phải là chuỗi không rỗng")
    return value


def _iso_date(value, field):
    if not isinstance(value, str):
        raise TypeError(f"{field} phải là chuỗi ngày ISO")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field} phải là ngày ISO") from error
    if parsed.isoformat() != value:
        raise ValueError(f"{field} phải là ngày ISO")
    return value


def _gold_anchor(check):
    has_date = "legal_date" in check
    has_interval = "legal_interval" in check
    if has_date == has_interval:
        raise ValueError("Gold temporal phải có đúng một legal_date hoặc legal_interval")
    if has_date:
        value = _iso_date(check["legal_date"], "legal_date")
        return {"legal_date": value}, ("legal_date", value)
    interval = check["legal_interval"]
    if not isinstance(interval, dict) or not {"start", "end"} <= interval.keys():
        raise ValueError("legal_interval gold thiếu start/end")
    start = _iso_date(interval["start"], "legal_interval.start")
    end = _iso_date(interval["end"], "legal_interval.end")
    if start >= end:
        raise ValueError("legal_interval gold phải có cận cuối exclusive sau cận đầu")
    return {"legal_interval": {"start": start, "end": end}}, ("legal_interval", start, end)


def _validate_gold(labels):
    if not isinstance(labels, list) or not labels:
        raise ValueError("Gold phải là danh sách không rỗng")
    by_query = {}
    prepared = defaultdict(list)
    for label in labels:
        if not isinstance(label, dict):
            raise TypeError("Gold label phải là object")
        query_id = _text(label.get("query_id"), "query_id")
        if query_id in by_query:
            raise ValueError(f"Gold query_id trùng: {query_id}")
        _text(label.get("family_id"), "family_id")
        issues = label.get("issues")
        if not isinstance(issues, list):
            raise TypeError(f"issues phải là danh sách: {query_id}")
        by_query[query_id] = label
        issue_ids, query_gold_keys = set(), set()
        for issue in issues:
            if not isinstance(issue, dict):
                raise TypeError(f"Issue phải là object: {query_id}")
            issue_id = _text(issue.get("issue_id"), "issue_id")
            if issue_id in issue_ids:
                raise ValueError(f"Gold issue_id trùng: {query_id}/{issue_id}")
            issue_ids.add(issue_id)
            question_span = issue.get("question_span")
            if not isinstance(question_span, dict) or _content_span(question_span) is None:
                raise ValueError(f"question_span không hợp lệ: {query_id}/{issue_id}")
            checks = issue.get("temporal_applicability_gold")
            if not isinstance(checks, list):
                raise TypeError(
                    f"temporal_applicability_gold phải là danh sách: {query_id}/{issue_id}"
                )
            for check in checks:
                if not isinstance(check, dict) or check.get("expected") not in _STATUSES:
                    raise ValueError(f"Gold temporal sai schema: {query_id}/{issue_id}")
                candidate_id = _text(check.get("candidate_clause_id"), "candidate_clause_id")
                scope = check.get("decision_scope", "CASE_APPLICABILITY")
                if scope not in _SCOPES:
                    raise ValueError(f"decision_scope không hợp lệ: {query_id}/{issue_id}")
                anchor, anchor_key = _gold_anchor(check)
                key = candidate_id, scope, anchor_key
                if key in query_gold_keys:
                    raise ValueError(
                        f"Gold candidate/scope/anchor trùng: {query_id}/{candidate_id}/{scope}"
                    )
                query_gold_keys.add(key)
                prepared[query_id].append(
                    {
                        "issue_id": issue_id,
                        "candidate_clause_id": candidate_id,
                        "scope": scope,
                        "anchor": anchor,
                        "expected": check["expected"],
                        "question_span": question_span,
                        "question_bounds": _content_span(question_span),
                    }
                )
    return by_query, prepared


def _validate_predictions(predictions):
    if not isinstance(predictions, list):
        raise TypeError("Predictions phải là danh sách")
    outputs = {}
    for prediction in predictions:
        if not isinstance(prediction, dict):
            raise TypeError("Prediction phải là object")
        system = prediction.get("system")
        query_id = _text(prediction.get("query_id"), "prediction.query_id")
        if system not in _SYSTEMS:
            raise ValueError(f"system không hợp lệ: {system}")
        key = system, query_id
        if key in outputs:
            raise ValueError(f"Prediction trùng system/query: {system}/{query_id}")
        outputs[key] = prediction
    return outputs


def _validate_alignment(alignment):
    if (
        not isinstance(alignment, dict)
        or alignment.get("namespace") != "expand"
        or alignment.get("artifact_kind") != "SOURCE_TEMPORAL_VERSION_ALIGNMENT"
    ):
        raise ValueError("Alignment temporal sai namespace hoặc artifact_kind")
    bindings = alignment.get("clause_bindings")
    if not isinstance(bindings, dict) or set(bindings) != _SYSTEMS:
        raise ValueError("Alignment phải có clause_bindings cho B0 và C1")
    for system in _SYSTEMS:
        if not isinstance(bindings[system], dict):
            raise TypeError(f"clause_bindings.{system} phải là object")
        for clause_id, binding in bindings[system].items():
            _text(clause_id, f"clause_bindings.{system} key")
            if not isinstance(binding, dict) or binding.get("status") not in {
                "SINGLE",
                "UNRESOLVED",
                "AMBIGUOUS",
            }:
                raise ValueError(f"Alignment binding sai schema: {system}/{clause_id}")
            versions = binding.get("candidate_version_ids")
            if (
                not isinstance(versions, list)
                or any(not isinstance(item, str) or not item.strip() for item in versions)
                or len(versions) != len(set(versions))
            ):
                raise ValueError(f"candidate_version_ids sai schema: {system}/{clause_id}")
            if binding["status"] == "SINGLE" and len(versions) != 1:
                raise ValueError(f"SINGLE phải bind đúng một version: {system}/{clause_id}")
            if binding["status"] == "AMBIGUOUS" and len(versions) < 2:
                raise ValueError(f"AMBIGUOUS cần ít nhất hai version: {system}/{clause_id}")
            if binding["status"] == "UNRESOLVED" and versions:
                raise ValueError(f"UNRESOLVED không được có version: {system}/{clause_id}")
    return bindings["C1"]


def _anchor_matches(native, anchor):
    if "legal_date" in anchor:
        return (
            native.get("legal_as_of") == anchor["legal_date"]
            and native.get("legal_interval") is None
        )
    interval = native.get("legal_interval")
    if native.get("legal_as_of") is not None or not isinstance(interval, dict):
        return False
    start, end = anchor["legal_interval"]["start"], anchor["legal_interval"]["end"]
    # QueryPlan giữ cận cuối inclusive; gold dùng cận cuối exclusive.
    runtime_end = (date.fromisoformat(end) - timedelta(days=1)).isoformat()
    return interval.get("start") == start and interval.get("end") == runtime_end


def _native_issue(plan, gold_row):
    gold_start, gold_end = gold_row["question_bounds"]
    span_matches = []
    for native in plan["issues"]:
        source_span = native.get("source_span")
        bounds = _content_span(source_span) if isinstance(source_span, dict) else None
        if bounds is None:
            continue
        start, end = bounds
        if start < end and (
            start <= gold_start < gold_end <= end or gold_start <= start < end <= gold_end
        ):
            span_matches.append(native)
    exact = [native for native in span_matches if _anchor_matches(native, gold_row["anchor"])]
    if len(exact) == 1:
        return exact[0], "MATCH"
    if len(exact) > 1:
        return None, "AMBIGUOUS_NATIVE_ISSUE_BINDING"
    return None, "WRONG_TIME_OR_PRECISION" if span_matches else "UNBOUND_GOLD_ISSUE"


def _trace_observation(events):
    if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
        return None, None, "INVALID_TRACE_EVENTS"
    plans = [event for event in events if event.get("stage") == "QUERY_PLAN"]
    receipts = [event for event in events if event.get("stage") == "ELIGIBILITY"]
    if len(plans) != 1:
        return None, None, "MISSING_QUERY_PLAN" if not plans else "DUPLICATE_QUERY_PLAN_EVENTS"
    if len(receipts) != 1:
        return (
            None,
            None,
            "MISSING_ELIGIBILITY_EVENT" if not receipts else "DUPLICATE_ELIGIBILITY_EVENTS",
        )
    plan = plans[0].get("query_plan")
    if not isinstance(plan, dict) or not isinstance(plan.get("issues"), list):
        return None, None, "INVALID_QUERY_PLAN"
    for native in plan["issues"]:
        if (
            not isinstance(native, dict)
            or not isinstance(native.get("issue_id"), str)
            or not native["issue_id"].strip()
        ):
            return None, None, "INVALID_QUERY_PLAN"
    try:
        plan_hash = query_plan_sha256(plan)
    except (TypeError, ValueError):
        return None, None, "INVALID_QUERY_PLAN"
    eligibility = receipts[0].get("eligibility")
    if not isinstance(eligibility, dict):
        return None, None, "INVALID_ELIGIBILITY_RECEIPT"
    if eligibility.get("query_plan_sha256") != plan_hash:
        return None, None, "STALE_QUERY_PLAN_HASH"
    decisions = eligibility.get("decisions")
    if not isinstance(decisions, list):
        return None, None, "INVALID_ELIGIBILITY_RECEIPT"
    by_key = {}
    for row in decisions:
        if not isinstance(row, dict):
            return None, None, "INVALID_ELIGIBILITY_RECEIPT"
        issue_id, source_id = row.get("issue_id"), row.get("source_entity_id")
        temporal = row.get("temporal_validity")
        if (
            not isinstance(issue_id, str)
            or not issue_id.strip()
            or not isinstance(source_id, str)
            or not source_id.strip()
            or row.get("status") not in _STATUSES
            or not isinstance(temporal, dict)
            or temporal.get("status") not in _STATUSES
            or not isinstance(temporal.get("reason_code"), str)
            or not temporal["reason_code"].strip()
        ):
            return None, None, "INVALID_ELIGIBILITY_RECEIPT"
        key = issue_id, source_id
        if key in by_key:
            return None, None, "DUPLICATE_ELIGIBILITY_DECISION_ROWS"
        by_key[key] = row
    return plan, by_key, None


def _summary(rows):
    bound = [row for row in rows if row["version_bound"]]
    confusion = {
        status: {guess: 0 for guess in (*sorted(_STATUSES), "NO_OBSERVATION")}
        for status in sorted(_STATUSES)
    }
    for row in bound:
        confusion[row["expected"]][row["predicted_status"] or "NO_OBSERVATION"] += 1
    alignments = Counter(row["alignment_status"] for row in rows)
    return {
        "gold_decision_success": _mean([float(row["correct"]) for row in rows]),
        "conditional_bound_accuracy": _mean([float(row["correct"]) for row in bound]),
        "version_decision_denominator": len(bound),
        "unmapped_gold_decision_count": len(rows) - len(bound),
        "alignment_status_counts": {
            key: alignments[key] for key in ("SINGLE", "UNRESOLVED", "AMBIGUOUS")
        },
        "confusion": confusion,
        "unknown_over_true_count": sum(row["unknown_over_true"] for row in bound),
        "unknown_over_false_count": sum(row["unknown_over_false"] for row in bound),
        "reason_counts": dict(Counter(row["reason"] for row in rows)),
    }


def score_temporal_decisions(labels, predictions, trace_by_key, alignment):
    """Chấm từng candidate, anchor và scope; mọi gold giữ nguyên mẫu số."""
    labels_by_query, prepared = _validate_gold(labels)
    outputs = _validate_predictions(predictions)
    c1_bindings = _validate_alignment(alignment)
    if not isinstance(trace_by_key, dict):
        raise TypeError("trace_by_key phải là object")

    rows = []
    for query_id, label in labels_by_query.items():
        prediction = outputs.get(("C1", query_id))
        completed = prediction is not None and prediction.get("run_status") == "COMPLETED"
        plan, decisions, trace_reason = (None, None, "RUN_FAILURE_OR_MISSING_OUTPUT")
        if completed:
            plan, decisions, trace_reason = _trace_observation(
                trace_by_key.get(("C1", query_id), [])
            )
        for gold in prepared[query_id]:
            binding = c1_bindings.get(gold["candidate_clause_id"])
            alignment_status = binding.get("status") if binding else "UNRESOLVED"
            version_ids = binding.get("candidate_version_ids", []) if binding else []
            version_bound = alignment_status == "SINGLE" and len(version_ids) == 1
            source_id = version_ids[0] if version_bound else None
            native, binding_reason = (None, "NO_VALID_TRACE")
            if version_bound and completed and trace_reason is None:
                native, binding_reason = _native_issue(plan, gold)
            decision = (
                decisions.get((native["issue_id"], source_id))
                if native is not None and version_bound and decisions is not None
                else None
            )
            if alignment_status == "AMBIGUOUS":
                reason = "AMBIGUOUS_VERSION_ALIGNMENT"
            elif not version_bound:
                reason = "UNRESOLVED_VERSION_ALIGNMENT"
            elif not completed:
                reason = "RUN_FAILURE_OR_MISSING_OUTPUT"
            elif trace_reason is not None:
                reason = trace_reason
            elif native is None:
                reason = binding_reason
            elif decision is None:
                reason = "NO_DECISION_OBSERVATION"
            else:
                predicted = (
                    decision["temporal_validity"]["status"]
                    if gold["scope"] == "TEMPORAL_VALIDITY"
                    else decision["status"]
                )
                binding_reason = "MATCH"
                reason = "MATCH" if predicted == gold["expected"] else "WRONG_DECISION"
            predicted = None
            if decision is not None and completed and trace_reason is None and native is not None:
                predicted = (
                    decision["temporal_validity"]["status"]
                    if gold["scope"] == "TEMPORAL_VALIDITY"
                    else decision["status"]
                )
            correct = bool(predicted == gold["expected"] and version_bound)
            rows.append(
                {
                    "query_id": query_id,
                    "family_id": label["family_id"],
                    "issue_id": gold["issue_id"],
                    "native_issue_id": native["issue_id"] if native is not None else None,
                    "candidate_clause_id": gold["candidate_clause_id"],
                    "source_entity_id": source_id,
                    "candidate_version_ids": list(version_ids),
                    "alignment_status": alignment_status,
                    "version_bound": version_bound,
                    "decision_scope": gold["scope"],
                    "anchor": gold["anchor"],
                    "expected": gold["expected"],
                    "predicted_status": predicted,
                    "correct": correct,
                    "unknown_over_true": bool(
                        gold["expected"] == "TRUE" and predicted == "UNKNOWN"
                    ),
                    "unknown_over_false": bool(
                        gold["expected"] == "FALSE" and predicted == "UNKNOWN"
                    ),
                    "reason": reason,
                }
            )

    by_scope = {
        scope: _summary([row for row in rows if row["decision_scope"] == scope])
        for scope in ("CASE_APPLICABILITY", "TEMPORAL_VALIDITY")
    }
    per_query = []
    for query_id, label in labels_by_query.items():
        query_rows = [row for row in rows if row["query_id"] == query_id]
        per_query.append(
            {
                "query_id": query_id,
                "family_id": label["family_id"],
                "gold_decision_success": _mean([float(row["correct"]) for row in query_rows]),
                "decision_count": len(query_rows),
                "decisions": query_rows,
            }
        )
    family_queries = defaultdict(list)
    for query in per_query:
        if query["decision_count"]:
            family_queries[query["family_id"]].append(query)
    per_family = [
        {
            "family_id": family_id,
            "gold_decision_success": _mean(
                [query["gold_decision_success"]["value"] for query in queries]
            ),
            "query_count": len(queries),
        }
        for family_id, queries in sorted(family_queries.items())
    ]
    query_macro = _aggregate(
        [
            {"metrics": {"gold_decision_success": query["gold_decision_success"]["value"]}}
            for query in per_query
            if query["decision_count"]
        ]
    )
    family_macro = _aggregate(
        [
            {"metrics": {"gold_decision_success": family["gold_decision_success"]["value"]}}
            for family in per_family
        ]
    )
    systems = {
        "B0": {"status": "NOT_EVALUATED_BY_B0"},
        "C1": {
            **_summary(rows),
            "query_count": len(labels_by_query),
            "temporal_query_count": sum(bool(query["decision_count"]) for query in per_query),
            "family_count": len(family_queries),
            "query_macro": query_macro,
            "family_macro": family_macro,
            "per_scope": by_scope,
            "per_query": per_query,
            "per_family": per_family,
            "per_decision": rows,
        },
    }
    return {
        "scope": "C1_TEMPORAL_DECISION_ACCURACY",
        "query_count": len(labels_by_query),
        "temporal_query_count": sum(bool(query["decision_count"]) for query in per_query),
        "gold_decision_count": len(rows),
        "systems": systems,
    }


def score_temporal_contexts(labels, clauses, predictions, alignment):
    """Đo phiên bản nguồn trong prompt chung; không suy sử dụng quy phạm từ sự hiện diện."""
    labels_by_query, prepared = _validate_gold(labels)
    outputs = _validate_predictions(predictions)
    _validate_alignment(alignment)
    bindings = alignment["clause_bindings"]
    candidates = [
        (qid, gold)
        for qid, checks in prepared.items()
        for gold in checks
        if gold["scope"] == "TEMPORAL_VALIDITY"
    ]
    if not isinstance(clauses, dict):
        raise TypeError("Clauses phải là object")
    shared = {}
    for _, gold in candidates:
        key = gold["candidate_clause_id"]
        clause = clauses.get(key)
        if not isinstance(clause, dict) or "article_key" not in clause:
            raise ValueError(f"Thiếu điều khoản nguồn: {key}")
        _text(clause.get("text"), f"clauses.{key}.text")
        shared[key] = all(bindings[s].get(key, {}).get("status") == "SINGLE" for s in _SYSTEMS)
        if shared[key]:
            for system in _SYSTEMS:
                _text(bindings[system][key].get("projected_text"), f"{system}/{key}.projected_text")

    systems = {}
    for system in ("B0", "C1"):
        prompts_by_query, completed_ids = {}, set()
        for qid in {qid for qid, _ in candidates}:
            prediction = outputs.get((system, qid))
            prompts = defaultdict(list)
            if prediction is not None and prediction.get("run_status") == "COMPLETED":
                completed_ids.add(qid)
                contexts = prediction.get("contexts")
                if not isinstance(contexts, list):
                    raise TypeError("Prediction hoàn tất phải có contexts dạng list")
                for context in contexts:
                    if not isinstance(context, dict) or not isinstance(context.get("text"), str):
                        raise TypeError("Context phải là object có text dạng chuỗi")
                    _text(context["text"], "context.text")
                    if "citation" in context and not isinstance(context["citation"], dict):
                        raise TypeError("Citation context phải là object")
                    prompt_id = _text(context.get("context_sha256"), "context_sha256")
                    prompts[prompt_id].append(context)
            prompts_by_query[qid] = prompts

        rows = []
        for qid, gold in candidates:
            key = gold["candidate_clause_id"]
            prompts = prompts_by_query[qid]
            present, matching_prompt = None, None
            if not shared[key]:
                reason = "GOLD_SOURCE_VERSION_ALIGNMENT_NOT_UNIQUE"
            elif qid not in completed_ids:
                reason = "RUN_FAILURE_OR_MISSING_OUTPUT"
            else:
                binding = bindings[system][key]
                version = binding["candidate_version_ids"][0]
                clause = {**clauses[key], "text": binding["projected_text"]}
                matching_prompt = next(
                    (
                        prompt_id
                        for prompt_id, contexts in prompts.items()
                        if _span_covered(
                            clause, [c for c in contexts if c.get("version_id") == version]
                        )
                    ),
                    None,
                )
                present = matching_prompt is not None
                reason = (
                    "BOUND_SOURCE_SPAN_IN_PROMPT"
                    if present
                    else "BOUND_SOURCE_SPAN_NOT_IN_PROMPT"
                    if prompts
                    else "NO_PROMPT_CONTEXT"
                )
            rows.append(
                {
                    "query_id": qid,
                    "family_id": labels_by_query[qid]["family_id"],
                    "issue_id": gold["issue_id"],
                    "candidate_clause_id": key,
                    "anchor": gold["anchor"],
                    "expected": gold["expected"],
                    "shared_single_binding": shared[key],
                    "present": present,
                    "reason": reason,
                    "prompt_observed": bool(prompts),
                    "context_sha256": matching_prompt,
                    "binding_statuses": {
                        s: bindings[s].get(key, {}).get("status", "UNRESOLVED")
                        for s in ("B0", "C1")
                    },
                }
            )
        measurable = [row for row in rows if row["shared_single_binding"]]
        observed = [row for row in measurable if row["prompt_observed"]]
        systems[system] = {
            "true_candidate_context_coverage": _mean(
                [float(row["present"] is True) for row in measurable if row["expected"] == "TRUE"]
            ),
            "false_candidate_context_exposure": _mean(
                [float(row["present"] is True) for row in observed if row["expected"] == "FALSE"]
            ),
            "unknown_candidate_context_exposure": _mean(
                [float(row["present"] is True) for row in observed if row["expected"] == "UNKNOWN"]
            ),
            "unmeasured_alignment_decisions": len(rows) - len(measurable),
            "failed_or_missing_decisions": sum(
                row["query_id"] not in completed_ids for row in rows
            ),
            "no_prompt_decisions": sum(
                row["query_id"] in completed_ids and not row["prompt_observed"] for row in rows
            ),
            "observed_prompt_queries": len({row["query_id"] for row in observed}),
            "per_decision": rows,
        }
    return {
        "scope": "QUERY_PROMPT_BOUND_SOURCE_EXPOSURE_NOT_NORMATIVE_USE",
        "scorable_policy": "SHARED_SINGLE_BINDINGS_FOR_B0_AND_C1",
        "exposure_denominator": "COMPLETED_WITH_OBSERVED_PROMPT_CONTEXT",
        "true_coverage_denominator": "ALL_SHARED_BOUND_TRUE_ASSERTIONS_INCLUDING_FAILURES",
        "query_count": len(labels_by_query),
        "temporal_query_count": len({qid for qid, _ in candidates}),
        "family_count": len({labels_by_query[qid]["family_id"] for qid, _ in candidates}),
        "gold_decision_count": len(candidates),
        "case_applicability_assertions_not_scored": sum(
            gold["scope"] == "CASE_APPLICABILITY" for checks in prepared.values() for gold in checks
        ),
        "not_measured": ["normative_use", "temporal_decision_accuracy", "semantic_entailment"],
        "systems": systems,
    }


def _read_run_receipt(run_dir):
    """Đọc đúng receipt run; kiểm hash payload được giữ ở trust boundary caller."""
    path = _safe(Path(run_dir) / "execution_receipt.json")
    raw = path.read_bytes()
    receipt = strict_json(raw)
    if not isinstance(receipt, dict):
        raise TypeError("Execution receipt phải là object")
    return raw, receipt


def _is_sha256(value):
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _project_path(root, value, kind):
    """Resolve đường dẫn input dưới project root, từ chối symlink và baseline."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Đường dẫn lineage phải là chuỗi không rỗng")
    raw = Path(value)
    candidate = raw if raw.is_absolute() else root / raw
    try:
        relative = candidate.relative_to(root)
    except ValueError as error:
        raise ValueError("Input lineage nằm ngoài project_root") from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Input lineage không được đi qua symlink")
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError) as error:
        raise ValueError(
            f"Input lineage không tồn tại hoặc nằm ngoài project_root: {value}"
        ) from error
    _safe(resolved)
    if kind == "file" and not resolved.is_file():
        raise ValueError("Input lineage phải là file")
    if kind == "dir" and not resolved.is_dir():
        raise ValueError("Input lineage phải là thư mục")
    return resolved


def _verify_alignment_lineage(root, alignment):
    """Tái kiểm hash corpus/index bằng cùng loader producer alignment."""
    from .source_temporal_alignment import _load_index

    corpus_manifest_path = _project_path(root, alignment.get("corpus_manifest_path"), "file")
    corpus_raw = corpus_manifest_path.read_bytes()
    corpus_hash = digest(corpus_raw)
    if alignment.get("corpus_manifest_sha256") != corpus_hash:
        raise ValueError("Alignment khác corpus manifest")
    corpus = strict_json(corpus_raw)
    cutoff = corpus.get("snapshot_cutoff")
    if corpus.get("namespace") != "expand" or not isinstance(cutoff, str) or not cutoff:
        raise ValueError("Corpus manifest không thuộc snapshot expand")
    all_inputs = {}
    verified_indexes = {}
    index_inputs = alignment.get("index_inputs")
    if not isinstance(index_inputs, dict) or set(index_inputs) != _SYSTEMS:
        raise ValueError("Alignment thiếu index_inputs B0/C1")
    for system in ("B0", "C1"):
        index = index_inputs[system]
        if not isinstance(index, dict):
            raise TypeError(f"index_inputs.{system} phải là object")
        metadata_dir = _project_path(root, index.get("metadata_dir"), "dir")
        _units, verified = _load_index(
            system, metadata_dir, corpus, corpus_manifest_path, cutoff, root
        )
        if verified != index:
            raise ValueError(f"Index/corpus inputs đã đổi so với alignment: {system}")
        for item in verified["corpus_inputs"].values():
            all_inputs[item["path"]] = item["sha256"]
        verified_indexes[system] = {
            key: verified[key]
            for key in (
                "index_manifest_sha256",
                "metadata_sha256",
                "logical_retrieval_units_sha256",
            )
        }

    if alignment.get("corpus_input_sha256") != all_inputs:
        raise ValueError("Alignment corpus_input_sha256 khác các index inputs")
    return corpus_hash, verified_indexes, all_inputs


def score_temporal_run(
    dataset_dir: Path,
    gold_dir: Path,
    alignment_path: Path,
    run_dir: Path,
    output_path: Path,
    *,
    family_audit_dir: Path,
    project_root: Path | None = None,
) -> dict:
    """Kiểm precommit; chấm quyết định C1 và phiên bản nguồn trong prompt B0/C1."""
    from .source_families import verify_family_audit
    from .source_gold import verify_source_gold
    from .source_runtime import _context_rows, _execution_queries, load_source_queries

    root_input = Path(project_root or Path.cwd())
    if root_input.is_symlink():
        raise ValueError("project_root không được là symlink")
    root = root_input.resolve(strict=True)
    _safe(root)
    if not root.is_dir():
        raise ValueError("project_root phải là thư mục")
    dataset = _project_path(root, str(dataset_dir), "dir")
    gold = _project_path(root, str(gold_dir), "dir")
    alignment_file = _project_path(root, str(alignment_path), "file")
    run = _project_path(root, str(run_dir), "dir")
    family_dir = _project_path(root, str(family_audit_dir), "dir")
    source_manifest, queries = load_source_queries(dataset)
    source_raw = _project_path(root, str(dataset / "manifest.json"), "file").read_bytes()
    source_hash = digest(source_raw)
    gold_verification = verify_source_gold(gold, dataset, root)
    gold_manifest_raw = _project_path(root, str(gold / "manifest.json"), "file").read_bytes()
    gold_manifest = strict_json(gold_manifest_raw)
    gold_hash = digest(gold_manifest_raw)
    gold_labels_raw = _project_path(root, str(gold / "labels.jsonl"), "file").read_bytes()
    if digest(gold_labels_raw) != gold_manifest.get("files_sha256", {}).get("labels.jsonl"):
        raise ValueError("Gold labels sai checksum")
    labels = [strict_json(line) for line in gold_labels_raw.splitlines() if line.strip()]
    clauses_raw = _project_path(root, str(gold / "clauses.json"), "file").read_bytes()
    if digest(clauses_raw) != gold_manifest.get("files_sha256", {}).get("clauses.json"):
        raise ValueError("Gold clauses sai checksum")
    clauses = strict_json(clauses_raw)
    query_texts = {row["query_id"]: row["question"] for row in queries}
    if any(label.get("query_id") not in query_texts for label in labels):
        raise ValueError("Gold có query ngoài cohort")
    family_manifest_path = _project_path(root, str(family_dir / "manifest.json"), "file")
    family_manifest_raw = family_manifest_path.read_bytes()
    family_manifest = strict_json(family_manifest_raw)
    family_hash = digest(family_manifest_raw)
    family_files = {
        "groups.jsonl",
        "query_roles.jsonl",
        "train_exclusions.jsonl",
        "gold_ledger.jsonl",
        "additional_edges.jsonl",
    }
    if family_manifest.get("parent_family_manifest_sha256") is not None:
        if not _is_sha256(family_manifest["parent_family_manifest_sha256"]):
            raise ValueError("Family cha thiếu checksum hợp lệ")
        family_files |= {
            "parent_manifest.json",
            "parent_groups.jsonl",
            "parent_train_exclusions.jsonl",
        }
    if (
        family_manifest.get("namespace") != "expand"
        or family_manifest.get("artifact_kind") != "SOURCE_GOLD_FAMILY_AUDIT"
        or family_manifest.get("status") != "FAMILY_CLOSURE_AUDITED"
        or family_manifest.get("source_manifest_sha256") != source_hash
        or family_manifest.get("gold_manifest_sha256") != gold_hash
        or not isinstance(family_manifest.get("files_sha256"), dict)
        or set(family_manifest["files_sha256"]) != family_files
    ):
        raise ValueError("Family audit khác source/gold hoặc sai schema")
    family_payloads = {}
    for name in sorted(family_files):
        raw = _project_path(root, str(family_dir / name), "file").read_bytes()
        if digest(raw) != family_manifest["files_sha256"][name]:
            raise ValueError(f"Family audit payload sai checksum: {name}")
        family_payloads[name] = raw
    family_verification = verify_family_audit(family_dir, dataset, gold)
    if not isinstance(family_verification, dict) or family_verification.get("valid") is not True:
        raise ValueError("Family audit chưa được xác minh")
    family_roles = [
        strict_json(line)
        for line in family_payloads["query_roles.jsonl"].splitlines()
        if line.strip()
    ]
    roles_by_query = {}
    for role in family_roles:
        if not isinstance(role, dict):
            raise TypeError("Family query role phải là object")
        query_id = role.get("query_id")
        if (
            not isinstance(query_id, str)
            or query_id in roles_by_query
            or query_id not in query_texts
            or not isinstance(role.get("family_id"), str)
            or not role["family_id"].strip()
            or role.get("evaluation_role")
            not in {"DEVELOPMENT_EXPOSED", "NO_MATCH_DECLARED_INVENTORY"}
        ):
            raise ValueError("Family query role thiếu, trùng hoặc ngoài cohort")
        roles_by_query[query_id] = role
    if set(roles_by_query) != set(query_texts):
        raise ValueError("Family query roles không phủ toàn cohort")
    labels = [
        {
            **label,
            "family_id": roles_by_query[label["query_id"]]["family_id"],
            "evaluation_role": roles_by_query[label["query_id"]]["evaluation_role"],
        }
        for label in labels
    ]

    alignment_raw = alignment_file.read_bytes()
    alignment = strict_json(alignment_raw)
    alignment_hash = digest(alignment_raw)
    _validate_alignment(alignment)
    if (
        alignment.get("source_cohort_manifest_sha256") != source_hash
        or alignment.get("gold_manifest_sha256") != gold_hash
        or alignment.get("gold_files_sha256") != gold_manifest.get("files_sha256")
        or gold_manifest.get("source_manifest_sha256") != source_hash
    ):
        raise ValueError("Alignment temporal khác source/gold hoặc thiếu lineage")
    corpus_hash, verified_indexes, corpus_inputs = _verify_alignment_lineage(root, alignment)

    precommit_path = _project_path(root, str(run / "temporal_precommit.json"), "file")
    temporal_receipt_path = _project_path(
        root, str(run / "temporal_execution_receipt.json"), "file"
    )
    precommit_raw = precommit_path.read_bytes()
    precommit = strict_json(precommit_raw)
    temporal_receipt_raw = temporal_receipt_path.read_bytes()
    temporal_receipt = strict_json(temporal_receipt_raw)
    receipt_raw, receipt = _read_run_receipt(run)
    commitment = receipt.get("evaluation_label_commitment")
    if (
        precommit.get("namespace") != "expand"
        or precommit.get("status") != "TEMPORAL_LABELS_AND_ALIGNMENT_PRECOMMITTED"
        or precommit.get("source_manifest_sha256") != source_hash
        or precommit.get("gold_manifest_sha256") != gold_hash
        or precommit.get("family_manifest_sha256") != family_hash
        or precommit.get("alignment_sha256") != alignment_hash
        or precommit.get("scoring_code_sha256") != digest(Path(__file__).read_bytes())
        or precommit.get("runtime_code_sha256")
        != digest((Path(__file__).resolve().parents[1] / "temporal/eligibility.py").read_bytes())
        or temporal_receipt.get("namespace") != "expand"
        or temporal_receipt.get("status") != "TEMPORAL_PRECOMMITTED_CONSUMER_RUN_FINISHED"
        or temporal_receipt.get("precommit_sha256") != digest(precommit_raw)
        or temporal_receipt.get("consumer_execution_receipt_sha256") != digest(receipt_raw)
        or temporal_receipt.get("consumer_status") != "CONSUMER_RUN_FINISHED"
        or receipt.get("namespace") != "expand"
        or receipt.get("status") != "CONSUMER_RUN_FINISHED"
        or receipt.get("source_manifest_sha256") != source_hash
        or receipt.get("code_sha256")
        != digest(Path(__file__).with_name("source_runtime.py").read_bytes())
        or receipt.get("queries_sha256") != source_manifest["files_sha256"]["queries.jsonl"]
        or receipt.get("query_count") != len(queries)
        or receipt.get("execution_query_ids") != precommit.get("execution_query_ids")
        or not isinstance(commitment, dict)
        or commitment.get("gold_manifest_sha256") != gold_hash
        or commitment.get("family_audit_manifest_sha256") != family_hash
        or commitment.get("scoring_code_sha256")
        != {
            name: digest(Path(__file__).with_name(name).read_bytes())
            for name in ("source_scoring.py", "scoring.py", "source_evidence.py")
        }
    ):
        raise ValueError("Precommit/receipt khác source, gold, family, alignment hoặc code")
    execution_queries = _execution_queries(queries, source_manifest, receipt, run)
    execution_ids = {q["query_id"] for q in execution_queries}
    names = {"predictions.jsonl", "consumer_trace.jsonl"}
    if not isinstance(receipt.get("output_sha256"), dict) or set(receipt["output_sha256"]) != names:
        raise ValueError("Run receipt sai allowlist output")
    payloads = {}
    for name in names:
        raw = _project_path(root, str(run / name), "file").read_bytes()
        if digest(raw) != receipt["output_sha256"][name]:
            raise ValueError(f"Run output sai checksum: {name}")
        payloads[name] = [strict_json(line) for line in raw.splitlines() if line.strip()]
    if receipt.get("prediction_count") != len(payloads["predictions.jsonl"]):
        raise ValueError("Prediction count khác receipt")

    traces = {}
    for row in payloads["consumer_trace.jsonl"]:
        if not isinstance(row, dict):
            raise TypeError("Trace row phải là object")
        key = row.get("system"), row.get("query_id")
        if (
            key in traces
            or key[0] not in _SYSTEMS
            or key[1] not in execution_ids
            or not isinstance(row.get("events"), list)
        ):
            raise ValueError("Trace trùng, sai schema hoặc ngoài cohort")
        traces[key] = row["events"]
    for row in payloads["predictions.jsonl"]:
        if not isinstance(row, dict) or row.get("query_id") not in execution_ids:
            raise ValueError("Prediction sai schema hoặc ngoài cohort")
        if row.get("run_status") == "COMPLETED":
            events = traces.get((row.get("system"), row["query_id"]), [])
            if row.get("contexts") != _context_rows(events):
                raise ValueError("Context prediction không khớp prompt thực trong trace")
        if row.get("system") == "C1" and row.get("run_status") == "COMPLETED":
            events = traces.get(("C1", row["query_id"]), [])
            for event in events:
                if isinstance(event, dict) and event.get("stage") == "QUERY_PLAN":
                    plan = event.get("query_plan")
                    if (
                        not isinstance(plan, dict)
                        or plan.get("question") != query_texts[row["query_id"]]
                    ):
                        raise ValueError("QueryPlan không bind với câu hỏi cohort")

    gold_query_ids = {label["query_id"] for label in labels}
    committed_selection = precommit.get("scoring_query_ids")
    if committed_selection is None:
        scoring_query_ids = sorted(gold_query_ids)
    else:
        if (
            not isinstance(committed_selection, list)
            or not committed_selection
            or any(
                not isinstance(query_id, str) or not query_id.strip()
                for query_id in committed_selection
            )
            or len(committed_selection) != len(set(committed_selection))
            or committed_selection != sorted(committed_selection)
            or not set(committed_selection) <= gold_query_ids
        ):
            raise ValueError("Precommit scoring_query_ids phải là subset Gold đã sort/unique")
        scoring_query_ids = committed_selection
    selected_ids = set(scoring_query_ids)
    if not selected_ids <= execution_ids:
        raise ValueError("Scoring selection nằm ngoài execution selection đã khóa")
    scoring_labels = [label for label in labels if label["query_id"] in selected_ids]
    report = score_temporal_decisions(
        scoring_labels, payloads["predictions.jsonl"], traces, alignment
    )
    report["candidate_context_exposure"] = score_temporal_contexts(
        scoring_labels, clauses, payloads["predictions.jsonl"], alignment
    )
    report["scoring_query_ids"] = scoring_query_ids
    if receipt.get("execution_query_ids") is not None:
        report["execution_scope"] = {
            "status": "PRECOMMITTED_QUERY_SUBSET",
            "cohort_query_count": len(queries),
            "executed_query_count": len(execution_queries),
            "execution_query_ids": receipt["execution_query_ids"],
            "selection_commitment_sha256": receipt["execution_selection_sha256"],
        }
    report.update(
        {
            "namespace": "expand",
            "inputs_sha256": {
                "source_manifest": source_hash,
                "gold_manifest": gold_hash,
                "gold_labels": digest(gold_labels_raw),
                "gold_clauses": digest(clauses_raw),
                "temporal_alignment": alignment_hash,
                "family_audit_manifest": precommit["family_manifest_sha256"],
                "corpus_manifest": corpus_hash,
                "corpus_inputs": corpus_inputs,
                "index_inputs": verified_indexes,
                "temporal_precommit": digest(precommit_raw),
                "temporal_execution_receipt": digest(temporal_receipt_raw),
                "execution_receipt": digest(receipt_raw),
                **receipt["output_sha256"],
            },
            "gold_verification": gold_verification,
            "family_verification": family_verification,
            "code_sha256": digest(Path(__file__).read_bytes()),
        }
    )
    output = _safe(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(canonical(report))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--gold", required=True, type=Path)
    parser.add_argument("--alignment", required=True, type=Path)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--family-audit", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    report = score_temporal_run(
        args.dataset,
        args.gold,
        args.alignment,
        args.run,
        args.output,
        family_audit_dir=args.family_audit,
        project_root=args.project_root,
    )
    print(canonical(report).decode().strip())


if __name__ == "__main__":
    main()
