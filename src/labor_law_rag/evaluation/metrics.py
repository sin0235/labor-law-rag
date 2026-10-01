"""Fixture metrics with explicit denominators and unsupported handling."""

from __future__ import annotations

from collections import Counter


def _ratio(numerator: int, denominator: int) -> dict:
    return {
        "value": numerator / denominator if denominator else None,
        "numerator": numerator,
        "denominator": denominator,
        "reason": None if denominator else "ZERO_DENOMINATOR",
    }


def case_metrics(packet: dict, expected: dict) -> dict:
    if packet.get("status") == "UNSUPPORTED":
        return {
            "required_role_recall": _ratio(0, 0),
            "required_path_recall": _ratio(0, 0),
            "complete_evidence_recall": _ratio(0, 0),
        }
    query = packet.get("query_context", {})
    required_roles = set(query.get("required_evidence_roles", []))
    required_roles.update(issue["evidence_role"] for issue in query.get("issues", []))
    role_hits = set(packet.get("covered_roles", [])) & required_roles
    alternatives = expected.get("required_paths_any", [])
    path_signatures = [
        tuple(
            (step["edge_id"], step["edge_type"], step["traversal_direction"])
            for step in path["steps"]
        )
        for path in packet.get("paths", [])
    ]
    path_hit = any(
        tuple((step["edge_id"], step["edge_type"], step["traversal_direction"]) for step in option)
        in path_signatures
        for option in alternatives
    )
    expected_sets = expected.get("complete_evidence_alternatives", [])
    present = {row["source_entity_id"] for row in packet.get("evidence_nodes", [])}
    complete_hit = any(set(option).issubset(present) for option in expected_sets)
    return {
        "required_role_recall": _ratio(len(role_hits), len(required_roles)),
        "required_path_recall": _ratio(int(path_hit), int(bool(alternatives))),
        "complete_evidence_recall": _ratio(int(complete_hit), int(bool(expected_sets))),
        "candidate_count": packet.get("budget", {}).get("candidate_count", 0),
        "evidence_count": len(packet.get("evidence_nodes", [])),
        "path_count": len(packet.get("paths", [])),
    }


def evaluate(packet: dict, expected: dict) -> tuple[dict, dict, str]:
    actual = {
        "packet_status": packet["status"],
        "reason_code": packet.get("reason_code"),
        "evidence_entity_ids": sorted(
            row["source_entity_id"] for row in packet.get("evidence_nodes", [])
        ),
        "covered_roles": sorted(packet.get("covered_roles", [])),
    }
    checks = {"packet_status": actual["packet_status"] == expected.get("packet_status")}
    if "reason_code" in expected:
        checks["reason_code"] = actual["reason_code"] == expected["reason_code"]
    if "evidence_entity_ids" in expected:
        checks["evidence_entity_ids"] = actual["evidence_entity_ids"] == sorted(
            expected["evidence_entity_ids"]
        )
    if "covered_roles" in expected:
        checks["covered_roles"] = actual["covered_roles"] == sorted(expected["covered_roles"])
    metrics = case_metrics(packet, expected)
    if expected.get("required_paths_any"):
        checks["required_paths_any"] = metrics["required_path_recall"]["value"] == 1
    if expected.get("complete_evidence_alternatives"):
        checks["complete_evidence_alternatives"] = metrics["complete_evidence_recall"]["value"] == 1
    if not all(checks.values()):
        outcome = "FAIL"
    elif packet["status"] == "UNSUPPORTED":
        outcome = "SKIPPED_UNSUPPORTED"
    else:
        outcome = "PASS"
    return actual, checks, outcome


def summarize(records: list[dict]) -> dict:
    counts = {
        status: sum(row["outcome"] == status for row in records)
        for status in ("PASS", "FAIL", "ERROR", "SKIPPED_UNSUPPORTED")
    }
    supported = counts["PASS"] + counts["FAIL"] + counts["ERROR"]
    stages: dict[str, dict[str, int]] = {}
    for row in records:
        for decision in row.get("decisions", []):
            stage = decision.get("stage", "UNKNOWN")
            reason = decision.get("reason_code", "UNKNOWN")
            stages.setdefault(stage, {})[reason] = stages.setdefault(stage, {}).get(reason, 0) + 1
    decision_metrics = {}
    for stage in ("LOADER", "RUNTIME_GATE", "TRAVERSAL", "MATERIALIZATION"):
        labelled = [
            row
            for row in records
            if (row.get("expected_checks") or {}).get("decision_labels_complete") is True
            and stage in (row["expected_checks"].get("decision_labels") or {})
        ]
        if not labelled:
            decision_metrics[stage] = {
                "precision": _ratio(0, 0),
                "recall": _ratio(0, 0),
                "status": "NOT_COMPUTED",
                "reason": "NO_COMPLETE_DECISION_LABELS",
            }
            continue
        expected_accept = Counter()
        actual_accept = Counter()
        for row in labelled:

            def signature(decision: dict, case_id: str = row["case_id"]) -> tuple:
                return (
                    case_id,
                    decision.get("edge_id"),
                    decision.get("direction"),
                    decision.get("from_entity_id"),
                    decision.get("to_entity_id"),
                )

            expected_accept.update(
                signature(decision)
                for decision in row["expected_checks"]["decision_labels"][stage]
                if decision.get("reason_code") == "ACCEPTED"
            )
            actual_accept.update(
                signature(decision)
                for decision in row.get("decisions", [])
                if decision.get("stage") == stage and decision.get("reason_code") == "ACCEPTED"
            )
        true_positive = sum((expected_accept & actual_accept).values())
        decision_metrics[stage] = {
            "precision": _ratio(true_positive, sum(actual_accept.values())),
            "recall": _ratio(true_positive, sum(expected_accept.values())),
            "status": "COMPUTED",
            "reason": None,
        }
    return {
        "case_count": len(records),
        "outcomes": counts,
        "supported_pass_rate": _ratio(counts["PASS"], supported),
        "decision_counts_by_stage": stages,
        "decision_metrics_by_stage": decision_metrics,
        "note": "Fixture metrics test pipeline logic; they are not legal benchmark scores.",
    }
