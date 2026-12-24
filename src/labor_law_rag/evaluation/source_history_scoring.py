"""Chấm mức độ hỗ trợ văn bản nguồn cho các nhóm lịch sử đã gán nhãn."""

from collections import defaultdict

from .scoring import _mean
from .source_scoring import _span_covered

SYSTEMS = ("B0", "C1")
SCOPE = "EXACT_PRIMARY_TEXT_NOT_HISTORY_ENTAILMENT_OR_ELIGIBILITY"
NOT_MEASURED = [
    "full_temporal_applicability",
    "semantic_entailment",
    "version_alignment",
    "full_query_completeness",
]


def _validate_clause_ids(values, field, clauses):
    if (
        not isinstance(values, list)
        or not values
        or any(not isinstance(value, str) or not value.strip() for value in values)
    ):
        raise ValueError(f"{field} phải là danh sách ID điều khoản hợp lệ")
    for clause_id in values:
        clause = clauses.get(clause_id)
        if (
            not isinstance(clause, dict)
            or not isinstance(clause.get("text"), str)
            or not clause["text"].strip()
            or "article_key" not in clause
        ):
            raise ValueError(f"Điều khoản nguồn không hợp lệ: {clause_id}")
    return values


def _stage_groups(stage, clauses):
    groups = {
        "rule_clause_ids": _validate_clause_ids(
            stage["rule_clause_ids"], "rule_clause_ids", clauses
        ),
        "start_basis": _validate_clause_ids(stage["start_basis"], "start_basis", clauses),
    }
    if stage["end_status"] == "SOURCE_SUPPORTED":
        groups["end_basis"] = _validate_clause_ids(stage["end_basis"], "end_basis", clauses)
    elif stage["end_status"] != "UNKNOWN":
        raise ValueError("end_status phải là SOURCE_SUPPORTED hoặc UNKNOWN")
    return groups


def _action_groups(action, clauses):
    return {
        "basis": _validate_clause_ids(action["basis"], "basis", clauses),
        "effective_basis": _validate_clause_ids(
            action["effective_basis"], "effective_basis", clauses
        ),
    }


def _coverage(groups, prompt_contexts, clauses, bindings=None):
    covered_fn = None
    if bindings is not None:
        from .source_history_binding import covered_history_clause

        covered_fn = covered_history_clause

    missing_by_group = {name: list(ids) for name, ids in groups.items()}
    for context_sha256, contexts in prompt_contexts.items():
        missing = {
            name: [
                clause_id
                for clause_id in ids
                if not (
                    covered_fn(clauses[clause_id], contexts, bindings[clause_id])
                    if bindings is not None and covered_fn is not None
                    else _span_covered(clauses[clause_id], contexts)
                )
            ]
            for name, ids in groups.items()
        }
        if not any(missing.values()):
            return context_sha256, missing
        if sum(map(len, missing.values())) < sum(map(len, missing_by_group.values())):
            missing_by_group = missing
    return None, missing_by_group


def _prompt_contexts(prediction):
    prompts = defaultdict(list)
    for context in prediction["contexts"]:
        if not isinstance(context, dict):
            raise TypeError("Context phải là object")
        context_sha256 = context.get("context_sha256")
        if not isinstance(context_sha256, str) or not context_sha256.strip():
            raise ValueError("context_sha256 không hợp lệ")
        if not isinstance(context.get("text"), str):
            raise TypeError("text context phải là chuỗi")
        prompts[context_sha256].append(context)
    return prompts


def score_history_evidence(
    labels: list[dict], clauses: dict, predictions: list[dict], *, source_alignment=None
) -> dict:
    """Chấm độ phủ văn bản nguồn cho lịch sử trong từng query."""
    if not isinstance(labels, list) or not labels or not isinstance(clauses, dict):
        raise ValueError("Gold phải có nhãn và clauses dạng object")

    labels_by_query = {}
    prepared = {}
    for label in labels:
        query_id = label.get("query_id") if isinstance(label, dict) else None
        if not isinstance(query_id, str) or not query_id.strip() or query_id in labels_by_query:
            raise ValueError("Gold query_id rỗng hoặc trùng")
        if (
            label.get("issue_coverage") not in ("PARTIAL", "COMPLETE")
            or not isinstance(label.get("issues"), list)
            or not label["issues"]
        ):
            raise ValueError(
                f"Gold history phải có issue_coverage PARTIAL hoặc COMPLETE: {query_id}"
            )
        labels_by_query[query_id] = label
        prepared[query_id] = []
        for issue in label["issues"]:
            if (
                not isinstance(issue, dict)
                or issue.get("intent") != "CHANGE_HISTORY"
                or not isinstance(issue.get("stages"), list)
                or not issue["stages"]
                or not isinstance(issue.get("actions"), list)
                or not isinstance(issue.get("issue_id"), str)
            ):
                raise ValueError(f"Issue history sai schema: {query_id}")
            for stage in issue["stages"]:
                if not isinstance(stage, dict) or not isinstance(stage.get("stage_id"), str):
                    raise TypeError(f"Stage history sai schema: {query_id}/{issue['issue_id']}")
                prepared[query_id].append(
                    ("stage", issue["issue_id"], stage["stage_id"], _stage_groups(stage, clauses))
                )
            for action in issue["actions"]:
                if not isinstance(action, dict) or not isinstance(action.get("action_id"), str):
                    raise TypeError(f"Action history sai schema: {query_id}/{issue['issue_id']}")
                prepared[query_id].append(
                    (
                        "action",
                        issue["issue_id"],
                        action["action_id"],
                        _action_groups(action, clauses),
                    )
                )

    if not isinstance(predictions, list):
        raise TypeError("Predictions phải là danh sách")
    outputs = {}
    for prediction in predictions:
        if not isinstance(prediction, dict):
            raise TypeError("Prediction phải là object")
        system = prediction.get("system")
        query_id = prediction.get("query_id")
        if system not in SYSTEMS:
            raise ValueError(f"system không hợp lệ: {system}")
        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError("Prediction query_id không hợp lệ")
        if query_id not in labels_by_query:
            raise ValueError(f"Prediction có query không thuộc gold: {query_id}")
        key = (system, query_id)
        if key in outputs:
            raise ValueError(f"Prediction trùng system/query: {system}/{query_id}")
        if prediction.get("run_status") not in ("COMPLETED", "RUN_FAILURE"):
            raise ValueError(f"run_status không hợp lệ ở query {query_id}")
        if not isinstance(prediction.get("contexts"), list):
            raise TypeError(f"contexts phải là danh sách ở query {query_id}")
        outputs[key] = prediction

    systems = {}
    for system in SYSTEMS:
        stage_values, action_values, joint_values, per_query = [], [], [], []
        for query_id, label in labels_by_query.items():
            prediction = outputs.get((system, query_id))
            run_status = prediction["run_status"] if prediction else "MISSING_PREDICTION"
            completed = run_status == "COMPLETED"
            prompts = _prompt_contexts(prediction) if completed else {}
            stage_rows, action_rows, all_groups = [], [], {}
            for kind, issue_id, item_id, groups in prepared[query_id]:
                for ids in groups.values():
                    all_groups[f"group-{len(all_groups)}"] = ids
                context_sha256, missing = (
                    _coverage(groups, prompts, clauses)
                    if completed
                    else (
                        None,
                        {name: list(ids) for name, ids in groups.items()},
                    )
                )
                reason = (
                    "SUPPORTED"
                    if context_sha256 is not None
                    else "MISSING_SOURCE_SPAN"
                    if completed
                    else run_status
                )
                row = {
                    "issue_id": issue_id,
                    f"{kind}_id": item_id,
                    "source_completion": float(context_sha256 is not None),
                    "reason": reason,
                    "missing_clause_ids": missing,
                    "context_sha256": context_sha256,
                }
                if kind == "stage":
                    stage_rows.append(row)
                    stage_values.append(row["source_completion"])
                else:
                    action_rows.append(row)
                    action_values.append(row["source_completion"])

            joint_context, _ = _coverage(all_groups, prompts, clauses) if completed else (None, {})
            joint_value = float(joint_context is not None)
            joint_reason = (
                "SUPPORTED_IN_ONE_PROMPT"
                if joint_context is not None
                else run_status
                if not completed
                else "NO_SINGLE_PROMPT_COVERS_ALL_HISTORY_GROUPS"
            )
            joint_values.append(joint_value)
            per_query.append(
                {
                    "query_id": query_id,
                    "family_id": label.get("family_id"),
                    "evaluation_role": label.get("evaluation_role"),
                    "history_stage_source_completion": _mean(
                        [row["source_completion"] for row in stage_rows]
                    ),
                    "history_action_source_completion": _mean(
                        [row["source_completion"] for row in action_rows]
                    ),
                    "history_joint_source_completion": _mean([joint_value]),
                    "joint_reason": joint_reason,
                    "stages": stage_rows,
                    "actions": action_rows,
                }
            )
        systems[system] = {
            "history_stage_source_completion": _mean(stage_values),
            "history_action_source_completion": _mean(action_values),
            "history_joint_source_completion": _mean(joint_values),
            "per_query": per_query,
        }

    result = {
        "scope": SCOPE,
        "joint_query_scope": "HISTORY_ISSUES_ONLY",
        "not_measured": NOT_MEASURED,
        "query_count": len(labels_by_query),
        "systems": systems,
    }
    if source_alignment is not None:
        result["source_version_evidence"] = _score_version_evidence(
            prepared, outputs, clauses, source_alignment
        )
    return result


def _score_version_evidence(prepared, outputs, clauses, alignment):
    """Chấm cùng nhóm nối duy nhất ở cả B0/C1, giữ nhóm chưa đo trong báo cáo."""
    if alignment.get("scope") != "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY" or set(
        alignment.get("clause_bindings", {})
    ) != set(SYSTEMS):
        raise ValueError("Alignment lịch sử sai scope hoặc thiếu cặp B0/C1")
    required = {
        key
        for items in prepared.values()
        for _, _, _, groups in items
        for ids in groups.values()
        for key in ids
    }
    if any(not required <= alignment["clause_bindings"][system].keys() for system in SYSTEMS):
        raise ValueError("Alignment thiếu căn cứ lịch sử bắt buộc")
    systems = {}
    for system in SYSTEMS:
        bindings = alignment["clause_bindings"][system]
        stage_values, action_values, joint_values, per_query = [], [], [], []
        for query_id, items in prepared.items():
            prediction = outputs.get((system, query_id))
            run_status = prediction["run_status"] if prediction else "MISSING_PREDICTION"
            completed = run_status == "COMPLETED"
            prompts = _prompt_contexts(prediction) if completed else {}
            rows, all_groups = [], {}
            for kind, issue_id, item_id, groups in items:
                ids = {key for keys in groups.values() for key in keys}
                unresolved = {
                    key: {
                        peer: alignment["clause_bindings"][peer][key]["status"]
                        for peer in SYSTEMS
                        if alignment["clause_bindings"][peer][key]["status"] != "SINGLE"
                    }
                    for key in sorted(ids)
                    if any(
                        alignment["clause_bindings"][peer][key]["status"] != "SINGLE"
                        for peer in SYSTEMS
                    )
                }
                for keys in groups.values():
                    all_groups[f"group-{len(all_groups)}"] = keys
                context_hash = None
                if unresolved:
                    value, reason = None, "GOLD_SOURCE_VERSION_ALIGNMENT_NOT_UNIQUE"
                else:
                    if completed:
                        context_hash, _missing = _coverage(groups, prompts, clauses, bindings)
                    value = float(context_hash is not None)
                    reason = (
                        "BOUND_SOURCE_SPANS_IN_ONE_PROMPT"
                        if value
                        else "MISSING_BOUND_SOURCE_SPAN"
                        if completed
                        else run_status
                    )
                    (stage_values if kind == "stage" else action_values).append(value)
                rows.append(
                    {
                        "kind": kind,
                        "issue_id": issue_id,
                        "item_id": item_id,
                        "value": value,
                        "reason": reason,
                        "run_status": run_status,
                        "unresolved_gold_bindings": unresolved,
                        "context_sha256": context_hash,
                    }
                )
            joint = None
            if all(row["value"] is not None for row in rows):
                joint = float(
                    completed and _coverage(all_groups, prompts, clauses, bindings)[0] is not None
                )
                joint_values.append(joint)
            per_query.append({"query_id": query_id, "groups": rows, "joint_completion": joint})
        systems[system] = {
            "history_stage_bound_source_completion": _mean(stage_values),
            "history_action_bound_source_completion": _mean(action_values),
            "history_joint_bound_source_completion": _mean(joint_values),
            "required_clause_count": len(required),
            "single_version_clause_count": sum(
                bindings[key]["status"] == "SINGLE" for key in required
            ),
            "unresolved_clause_ids": sorted(
                key for key in required if bindings[key]["status"] != "SINGLE"
            ),
            "stage_group_count": sum(
                kind == "stage" for items in prepared.values() for kind, *_ in items
            ),
            "action_group_count": sum(
                kind == "action" for items in prepared.values() for kind, *_ in items
            ),
            "per_query": per_query,
        }
    return {
        "scope": "PINNED_PRIMARY_SOURCE_VERSION_AND_TEXT_NOT_TEMPORAL_DECISION_ACCURACY",
        "scorable_group_policy": "SHARED_PRECOMMITTED_SINGLE_BINDINGS_FOR_B0_AND_C1",
        "unresolved_gold_policy": "NOT_MEASURED_PRESERVED_IN_GROUP_COUNTS",
        "not_measured": [
            "full_temporal_applicability",
            "semantic_entailment",
            "full_query_completeness",
        ],
        "systems": systems,
    }
