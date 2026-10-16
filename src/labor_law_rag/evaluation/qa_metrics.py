"""Evidence/QA metrics using independent, output-bound labels (schema v1)."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from datetime import date

from labor_law_rag.temporal.interval_coverage import uncovered_segments

from .qa_projection import ranked_candidates
from .retrieval_metrics import evaluate_ranked_retrieval

GOLD_SCHEMA = "evidence-qa-gold.v1"


def unavailable(reason: str) -> dict:
    return {
        "status": "NOT_COMPUTED",
        "value": None,
        "numerator": None,
        "denominator": None,
        "reason": reason,
    }


def ratio(numerator: int, denominator: int) -> dict:
    if not denominator:
        return unavailable("ZERO_DENOMINATOR")
    return {
        "status": "COMPUTED",
        "value": numerator / denominator,
        "numerator": numerator,
        "denominator": denominator,
        "reason": None,
    }


def _ids(rows: list, key: str) -> dict:
    if not isinstance(rows, list) or any(
        not isinstance(r, dict) or not isinstance(r.get(key), str) or not r[key] for r in rows
    ):
        raise ValueError(f"invalid {key} inventory")
    result = {r[key]: r for r in rows}
    if len(result) != len(rows):
        raise ValueError(f"duplicate {key}")
    return result


def _boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be boolean")


def _scope(scope):
    if not isinstance(scope, dict):
        raise TypeError("invalid temporal scope")
    if scope.get("kind") == "POINT" and set(scope) == {"kind", "legal_as_of"}:
        date.fromisoformat(scope["legal_as_of"])
    elif scope.get("kind") == "INTERVAL" and set(scope) == {
        "kind",
        "start_inclusive",
        "end_exclusive",
    }:
        if date.fromisoformat(scope["start_inclusive"]) >= date.fromisoformat(
            scope["end_exclusive"]
        ):
            raise ValueError("empty/reversed temporal interval")
    else:
        raise ValueError("invalid temporal scope")


def validate_gold(gold: dict) -> dict:
    """Reject malformed/ambiguous annotations rather than inventing negative labels."""
    if not isinstance(gold, dict) or set(gold) != {"schema", "evaluation_mode", "cases"}:
        raise ValueError("invalid gold envelope")
    if gold["schema"] != GOLD_SCHEMA or gold["evaluation_mode"] not in {"SYNTHETIC", "REVIEWED"}:
        raise ValueError("unsupported gold schema/mode")
    if not isinstance(gold["cases"], list):
        raise TypeError("gold cases must be a list")
    by_key = {}
    for row in gold["cases"]:
        if not isinstance(row, dict) or set(row) - {
            "case_id",
            "system",
            "evidence",
            "requirements",
            "qa_review",
            "decision",
            "retrieval",
        }:
            raise ValueError("invalid gold case fields")
        if (
            not isinstance(row.get("case_id"), str)
            or not row["case_id"]
            or row.get("system") not in {"B0", "C1"}
        ):
            raise ValueError("invalid gold case identity")
        key = (row["case_id"], row["system"])
        if key in by_key:
            raise ValueError("duplicate gold case/system")
        by_key[key] = row
        evidence = row.get("evidence", {})
        if not isinstance(evidence, dict) or set(evidence) - {
            "alternatives",
            "paths",
            "feasible_in_budget",
        }:
            raise ValueError("invalid evidence labels")
        if "feasible_in_budget" in evidence:
            _boolean(evidence["feasible_in_budget"], "feasible_in_budget")
        alternatives = evidence.get("alternatives", [])
        if not isinstance(alternatives, list):
            raise TypeError("alternatives must be a list")
        for option in alternatives:
            if not isinstance(option, list) or not option:
                raise ValueError("empty evidence alternative")
            for slot in option:
                if (
                    not isinstance(slot, dict)
                    or set(slot)
                    - {"source_entity_id", "issue_id", "role", "temporal_scope", "source_span"}
                    or not isinstance(slot.get("source_entity_id"), str)
                    or not slot["source_entity_id"]
                ):
                    raise ValueError("invalid evidence slot")
                if row["system"] == "C1":
                    for field in ("issue_id", "role"):
                        if not isinstance(slot.get(field), str) or not slot[field]:
                            raise ValueError(f"C1 slot missing {field}")
                    _scope(slot.get("temporal_scope"))
                elif set(slot) - {"source_entity_id", "source_span"}:
                    raise ValueError("B0 labels cannot invent issue/role/temporal bindings")
                if "source_span" in slot:
                    span = slot["source_span"]
                    if not isinstance(span, dict) or set(span) != {
                        "unit_id",
                        "start",
                        "end",
                        "text_sha256",
                        "span_sha256",
                    }:
                        raise ValueError("invalid source span")
                    if (
                        not isinstance(span["unit_id"], str)
                        or not span["unit_id"]
                        or type(span["start"]) is not int
                        or type(span["end"]) is not int
                        or not 0 <= span["start"] < span["end"]
                    ):
                        raise ValueError("invalid source span offsets/unit")
                    for field in ("text_sha256", "span_sha256"):
                        if (
                            not isinstance(span[field], str)
                            or len(span[field]) != 64
                            or any(c not in "0123456789abcdef" for c in span[field])
                        ):
                            raise ValueError("invalid span checksum")
            if len({json.dumps(s, sort_keys=True) for s in option}) != len(option):
                raise ValueError("duplicate evidence slot")
        paths = evidence.get("paths", [])
        if not isinstance(paths, list):
            raise TypeError("paths must be a list")
        for path in paths:
            if (
                not isinstance(path, dict)
                or set(path) != {"issue_id", "steps"}
                or not isinstance(path["issue_id"], str)
                or not path["issue_id"]
                or not isinstance(path["steps"], list)
                or not path["steps"]
            ):
                raise ValueError("invalid gold path")
            for step in path["steps"]:
                if (
                    not isinstance(step, dict)
                    or set(step) != {"edge_id", "edge_type", "traversal_direction"}
                    or any(not isinstance(v, str) or not v for v in step.values())
                ):
                    raise ValueError("invalid gold path step")
        if len({json.dumps(p, sort_keys=True) for p in paths}) != len(paths):
            raise ValueError("duplicate required path")
        requirements = _ids(row.get("requirements", []), "requirement_id")
        for requirement in requirements.values():
            if set(requirement) != {"requirement_id", "temporal"}:
                raise ValueError("invalid requirement")
            _boolean(requirement["temporal"], "temporal")
        if "decision" in row:
            decision = row["decision"]
            if (
                not isinstance(decision, dict)
                or set(decision) - {"status", "reason_code"}
                or not isinstance(decision.get("status"), str)
            ):
                raise ValueError("invalid decision label")
        if "qa_review" in row:
            review = row["qa_review"]
            if (
                not isinstance(review, dict)
                or set(review) - {"output_sha256", "claims", "citations", "answer_correct"}
                or not isinstance(review.get("output_sha256"), str)
                or len(review["output_sha256"]) != 64
            ):
                raise ValueError("invalid output review")
            if "answer_correct" in review:
                _boolean(review["answer_correct"], "answer_correct")
            for kind, id_key in (("claims", "claim_id"), ("citations", "evidence_id")):
                if kind not in review:
                    continue
                labels = _ids(review[kind], id_key)
                for label in labels.values():
                    required = {id_key, "correct", "requirement_ids"} | (
                        {"supported"} if kind == "claims" else {"classification"}
                    )
                    if not required <= set(label) or set(label) - required - (
                        {"temporal_correct"} if kind == "claims" else set()
                    ):
                        raise ValueError(f"invalid {kind} label")
                    for field in ("correct", "supported", "temporal_correct"):
                        if field in label:
                            _boolean(label[field], field)
                    if kind == "citations" and label["classification"] not in {
                        "SUPPORTING",
                        "CONTEXT",
                        "PROVENANCE",
                    }:
                        raise ValueError("invalid citation classification")
                    ids = label["requirement_ids"]
                    if (
                        not isinstance(ids, list)
                        or any(not isinstance(i, str) for i in ids)
                        or len(set(ids)) != len(ids)
                        or not set(ids) <= set(requirements)
                    ):
                        raise ValueError("unknown/duplicate requirement in review")
    return by_key


def _span_match(row, span):
    text = row["text_raw"]
    return (
        row["unit_id"] == span["unit_id"]
        and span["end"] <= len(text)
        and hashlib.sha256(text.encode("utf-8")).hexdigest() == span["text_sha256"]
        and hashlib.sha256(text[span["start"] : span["end"]].encode("utf-8")).hexdigest()
        == span["span_sha256"]
    )


def _matches(slot, rows, *, temporal=True, span=True):
    candidates = [
        r
        for r in rows
        if r["source_entity_id"] == slot["source_entity_id"]
        and ("issue_id" not in slot or r["issue_id"] == slot["issue_id"])
        and ("role" not in slot or slot["role"] in r["roles"])
        and (not span or "source_span" not in slot or _span_match(r, slot["source_span"]))
    ]
    if not candidates:
        return False
    if not temporal or "temporal_scope" not in slot:
        return True
    scope = slot["temporal_scope"]
    scopes = [s for r in candidates for s in r["temporal_scopes"]]
    if scope["kind"] == "POINT":
        return any(
            s == scope
            or (
                s["kind"] == "INTERVAL"
                and s["start_inclusive"] <= scope["legal_as_of"] < s["end_exclusive"]
            )
            for s in scopes
        )
    target = (
        date.fromisoformat(scope["start_inclusive"]),
        date.fromisoformat(scope["end_exclusive"]),
    )
    intervals = [
        (date.fromisoformat(s["start_inclusive"]), date.fromisoformat(s["end_exclusive"]))
        for s in scopes
        if s["kind"] == "INTERVAL"
    ]
    return not uncovered_segments(target, intervals)


def evidence_metrics(observation, gold):
    labels = gold.get("evidence", {})
    alternatives = labels.get("alternatives")
    missing = observation["mapping_error"] or (None if alternatives else "MISSING_EVIDENCE_GOLD")
    metrics = {}
    for name, options in (
        ("evidence_slot_recall", {}),
        ("role_recall", {"temporal": False, "span": False}),
        ("temporal_coverage", {"span": False}),
        ("span_grounded_recall", {}),
    ):
        reason = missing
        if observation["system"] == "B0" and name in {"role_recall", "temporal_coverage"}:
            reason = "B0_HAS_NO_ROLE_TEMPORAL_BINDING"
        if (
            not reason
            and name == "span_grounded_recall"
            and any("source_span" not in s for option in alternatives for s in option)
        ):
            reason = "MISSING_SPAN_GOLD"
        if reason:
            metrics[name] = unavailable(reason)
        else:
            values = [
                ratio(
                    sum(_matches(s, observation["evidence"], **options) for s in option),
                    len(option),
                )
                for option in alternatives
            ]
            metrics[name] = max(values, key=lambda m: m["value"])
    tokens, budget = observation["tokens"], observation["token_budget"]
    valid_tokens = type(tokens) is int and tokens >= 0 and type(budget) is int and budget > 0
    metrics["budget_violation"] = (
        ratio(int(tokens > budget), 1) if valid_tokens else unavailable("MISSING_TOKEN_COUNT")
    )
    complete = metrics["evidence_slot_recall"]
    metrics["feasible_selection_rejection"] = (
        ratio(int(observation["selection"].get("status") != "READY"), 1)
        if labels.get("feasible_in_budget") is True and observation["selection"].get("status")
        else unavailable("MISSING_FEASIBILITY_LABEL_OR_SELECTION_STATUS")
    )
    paths = labels.get("paths")
    if paths is None:
        metrics["ordered_path_recall"] = unavailable("MISSING_PATH_GOLD")
    elif observation.get("path_mapping_error") or observation["mapping_error"]:
        metrics["ordered_path_recall"] = unavailable("MISSING_ORDERED_PATH_MAPPING")
    else:

        def signature(path):
            return (
                path["issue_id"],
                tuple(
                    (s["edge_id"], s["edge_type"], s["traversal_direction"]) for s in path["steps"]
                ),
            )

        actual = {
            signature({"issue_id": p["issue_id"], "steps": p["path"]["steps"]})
            for p in observation["paths"]
        }
        metrics["ordered_path_recall"] = ratio(
            sum(signature(p) in actual for p in paths), len(paths)
        )
    path_metric = metrics["ordered_path_recall"]
    required_path_error = bool(paths) and path_metric["status"] != "COMPUTED"
    match_reason = missing or ("MISSING_ORDERED_PATH_MAPPING" if required_path_error else None)
    matched = complete["value"] == 1 and (not paths or path_metric["value"] == 1)
    metrics["alternative_set_match"] = (
        unavailable(match_reason) if match_reason else ratio(int(matched), 1)
    )
    metrics["complete_evidence_in_budget"] = (
        unavailable(match_reason)
        if match_reason
        else ratio(0, 1)
        if not matched
        else unavailable("MISSING_TOKEN_COUNT")
        if not valid_tokens
        else ratio(int(matched and tokens <= budget), 1)
    )
    return metrics


def qa_metrics(observation, gold):
    response = observation["response"]
    answered = response.get("status") == "ANSWERED"
    decision = gold.get("decision")
    metrics = {
        "answered": ratio(int(answered), 1),
        "execution_error": ratio(int(bool(observation["execution_error"])), 1),
    }
    metrics["status_accuracy"] = (
        ratio(int(response.get("status") == decision["status"]), 1)
        if decision
        else unavailable("MISSING_DECISION_GOLD")
    )
    metrics["reason_accuracy"] = (
        ratio(
            int(
                response.get("status") == decision["status"]
                and response.get("reason_code") == decision["reason_code"]
            ),
            1,
        )
        if decision and "reason_code" in decision
        else unavailable("MISSING_REASON_GOLD")
    )
    requirements = {r["requirement_id"] for r in gold.get("requirements", [])}
    temporal = {r["requirement_id"] for r in gold.get("requirements", []) if r["temporal"]}
    review = gold.get("qa_review")
    reason = (
        "MISSING_OUTPUT_REVIEW"
        if review is None
        else "OUTPUT_REVIEW_HASH_MISMATCH"
        if review["output_sha256"] != observation["output_sha256"]
        else None
    )
    metrics["answer_correctness"] = (
        unavailable("NOT_ANSWERED")
        if not answered
        else unavailable(reason or "MISSING_ANSWER_LABEL")
        if reason or "answer_correct" not in review
        else ratio(int(review["answer_correct"]), 1)
    )
    inventories = {
        "claims": {c["claim_id"] for c in observation["claims"]},
        "citations": {c["evidence_id"] for c in response.get("citations", [])},
    }
    valid = {}
    for kind, key in (("claims", "claim_id"), ("citations", "evidence_id")):
        why = reason
        if not why and (kind not in review or {r[key] for r in review[kind]} != inventories[kind]):
            why = f"INCOMPLETE_{kind.upper()}_LABELS"
        valid[kind] = (why, [] if why else review[kind])
    why, claims = valid["claims"]
    for metric, field, invert in (
        ("generated_claim_support", "supported", False),
        ("generated_claim_correctness", "correct", False),
        ("unsupported_claim_rate", "supported", True),
    ):
        metrics[metric] = (
            unavailable(why)
            if why
            else ratio(sum((not c[field]) if invert else c[field] for c in claims), len(claims))
        )
    covered = {i for c in claims if c["correct"] and c["supported"] for i in c["requirement_ids"]}
    metrics["generated_requirement_recall"] = (
        unavailable(why) if why else ratio(len(covered & requirements), len(requirements))
    )
    # An abstention/error delivers none of the requested answer, regardless of diagnostic claims.
    for name, required in (
        ("answer_requirement_recall", requirements),
        ("temporal_answer_completeness", temporal),
    ):
        metrics[name] = (
            unavailable("MISSING_REQUIREMENT_GOLD")
            if not required
            else ratio(0, len(required))
            if not answered
            else unavailable(why)
            if why
            else ratio(len(covered & required), len(required))
        )
    temporal_ids = {
        c["claim_id"]
        for c in observation["claims"]
        if c.get("temporal_assertion") is not None
        or c.get("temporal_scope", {}).get("kind") == "INTERVAL"
    }
    temporal_claims = [
        c for c in claims if c["claim_id"] in temporal_ids and "temporal_correct" in c
    ]
    metrics["temporal_claim_correctness"] = (
        unavailable(why)
        if why
        else unavailable("INCOMPLETE_TEMPORAL_LABELS")
        if len(temporal_claims) != len(temporal_ids)
        else ratio(sum(c["temporal_correct"] for c in temporal_claims), len(temporal_claims))
    )
    why, citations = valid["citations"]
    metrics["citation_correctness"] = (
        unavailable(why) if why else ratio(sum(c["correct"] for c in citations), len(citations))
    )
    supporting = {
        i
        for c in citations
        if c["correct"] and c["classification"] == "SUPPORTING"
        for i in c["requirement_ids"]
    }
    metrics["citation_completeness"] = (
        unavailable("MISSING_REQUIREMENT_GOLD")
        if not requirements
        else ratio(0, len(requirements))
        if not answered
        else unavailable(why)
        if why
        else ratio(len(supporting & requirements), len(requirements))
    )
    return metrics


def evaluate_observation(
    observation: dict, gold: dict, article_mapping: dict | None = None
) -> dict:
    metrics = {**evidence_metrics(observation, gold), **qa_metrics(observation, gold)}
    candidates = ranked_candidates(observation, article_mapping or {})
    retrieval = evaluate_ranked_retrieval(candidates or [], gold.get("retrieval", {}))
    for key, value in retrieval["metrics"].items():
        metrics["retrieval." + key] = (
            value if candidates is not None else unavailable("MISSING_RANKED_RETRIEVAL")
        )
    trace = observation["trace"]
    stage = trace.get("stage", "EXECUTION")
    if stage in {"RETRIEVAL", "CONTEXT_BINDING"} and observation["selection"].get("status") not in {
        None,
        "READY",
    }:
        layer = "SELECTION"
    elif stage == "RETRIEVAL":
        layer = "RETRIEVAL"
    elif stage in {"CONTEXT_BINDING", "SEMANTIC_SUPPORT", "ANSWER_COMPLETENESS"}:
        layer = "VERIFICATION"
    elif stage in {"TOKEN_COUNT", "GENERATION", "CLAIM_BINDING"}:
        layer = "GENERATION"
    else:
        layer = stage
    return {
        "metrics": metrics,
        "decision_layer": layer,
        "status": observation["response"].get("status", "ERROR"),
        "reason_code": observation["response"].get("reason_code"),
        "runtime_citation_classifications": trace.get("citation_classifications"),
        "labelled_citation_classifications": (gold.get("qa_review") or {}).get("citations")
        if (gold.get("qa_review") or {}).get("output_sha256") == observation["output_sha256"]
        else None,
    }


def risk_coverage(records: list[dict]) -> dict:
    answered = [r for r in records if r.get("status") == "ANSWERED"]
    if not answered:
        return unavailable("NO_ANSWERED_QUERIES")
    policies = set()
    for row in answered:
        confidence = row.get("confidence")
        if (
            not isinstance(confidence, dict)
            or set(confidence) != {"value", "policy", "higher_is_better"}
            or not isinstance(confidence["policy"], str)
            or not confidence["policy"]
            or type(confidence["higher_is_better"]) is not bool
            or isinstance(confidence["value"], bool)
            or not isinstance(confidence["value"], (int, float))
            or not math.isfinite(confidence["value"])
        ):
            return unavailable("MISSING_DEFINED_CONFIDENCE")
        policies.add((confidence["policy"], confidence["higher_is_better"]))
        if row["metrics"]["answer_correctness"]["status"] != "COMPUTED":
            return unavailable("MISSING_INDEPENDENT_CORRECTNESS")
    if len(policies) != 1:
        return unavailable("INCOMPARABLE_CONFIDENCE_POLICIES")
    policy, higher = next(iter(policies))
    thresholds = sorted({r["confidence"]["value"] for r in answered}, reverse=higher)
    points = []
    for threshold in thresholds:
        selected = [
            r
            for r in answered
            if (
                r["confidence"]["value"] >= threshold
                if higher
                else r["confidence"]["value"] <= threshold
            )
        ]
        errors = sum(r["metrics"]["answer_correctness"]["value"] == 0 for r in selected)
        points.append(
            {
                "threshold": threshold,
                "coverage": ratio(len(selected), len(records)),
                "risk": ratio(errors, len(selected)),
            }
        )
    return {"status": "COMPUTED", "policy": policy, "higher_is_better": higher, "points": points}


def summarize(records: list[dict]) -> dict:
    systems = {}
    for system in sorted({r["system"] for r in records}):
        rows = [r for r in records if r["system"] == system]
        metrics = {}
        for key in sorted({k for row in rows for k in row.get("metrics", {})}):
            values = [r.get("metrics", {}).get(key, unavailable("EVALUATION_ERROR")) for r in rows]
            computed = [v for v in values if v["status"] == "COMPUTED"]
            additive = bool(computed) and all(
                v.get("denominator")
                and v.get("numerator") is not None
                and math.isclose(v["value"], v["numerator"] / v["denominator"])
                for v in computed
            )
            metrics[key] = {
                "status": "COMPUTED" if computed else "NOT_COMPUTED",
                "macro_value": sum(v["value"] for v in computed) / len(computed)
                if computed
                else None,
                "eligible_queries": len(computed),
                "total_queries": len(rows),
                "not_computed": dict(
                    Counter(v["reason"] for v in values if v["status"] != "COMPUTED")
                ),
                "numerator": sum(v["numerator"] for v in computed) if additive else None,
                "denominator": sum(v["denominator"] for v in computed) if additive else None,
            }
        systems[system] = {
            "query_count": len(rows),
            "statuses": dict(Counter(r.get("status", "ERROR") for r in rows)),
            "metrics": metrics,
            "risk_coverage": risk_coverage(rows),
        }
    pairs = {}
    for row in records:
        pairs.setdefault(row["case_id"], {})[row["system"]] = row
    paired = {}
    for metric in (
        "complete_evidence_in_budget",
        "answer_requirement_recall",
        "answer_correctness",
        "citation_completeness",
    ):
        deltas = []
        for pair in pairs.values():
            if not all(pair.get(s, {}).get("paired_comparable") for s in ("B0", "C1")):
                continue
            if metric in {"answer_requirement_recall", "citation_completeness"} and not all(
                pair[s].get("paired_requirements_comparable") for s in ("B0", "C1")
            ):
                continue
            a = pair.get("B0", {}).get("metrics", {}).get(metric, {})
            b = pair.get("C1", {}).get("metrics", {}).get(metric, {})
            if a.get("status") == b.get("status") == "COMPUTED":
                deltas.append(b["value"] - a["value"])
        paired[metric] = {
            "status": "COMPUTED" if deltas else "NOT_COMPUTED",
            "c1_minus_b0": sum(deltas) / len(deltas) if deltas else None,
            "eligible_pairs": len(deltas),
            "total_case_ids": len(pairs),
        }
    return {"record_count": len(records), "systems": systems, "paired": paired}
