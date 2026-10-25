"""Bối cảnh tra cứu có provenance; không biến ngày đăng thành ngày sự kiện."""

from copy import deepcopy
from datetime import date


def apply_query_time_context(plan: dict, context: dict | None) -> dict:
    """Bổ sung mốc tra cứu theo từng ý; compiler sở hữu việc gắn ngày sự kiện."""
    if context is None:
        return plan
    required = {"lookup_date", "basis", "source_url", "source_sha256"}
    if not isinstance(context, dict) or set(context) != required:
        raise ValueError("query_time_context thiếu ngày, loại nguồn hoặc provenance")
    value = context["lookup_date"]
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("lookup_date phải là ngày ISO đầy đủ")
    if context["basis"] not in {
        "USER_REQUEST_DATE",
        "AS_OF_PUBLICATION_SCENARIO",
        "AS_OF_SNAPSHOT_SCENARIO",
    }:
        raise ValueError("Không nhận loại mốc thời gian ngầm định")
    import re

    if (
        not isinstance(context["source_url"], str)
        or not context["source_url"].startswith("https://")
        or not isinstance(context["source_sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", context["source_sha256"])
    ):
        raise ValueError("Provenance bối cảnh thời gian không hợp lệ")
    result = deepcopy(plan)
    result["query_time_context"] = dict(context)
    # Chỉ compiler biết ngày thuộc ý nào; regex toàn câu nhầm cả số hiệu văn bản.
    resolved = set()
    for issue in result.get("issues", []):
        interval = issue.get("legal_interval")
        if (
            context["basis"] == "AS_OF_PUBLICATION_SCENARIO"
            and result.get("intent") != "CHANGE_HISTORY"
            and issue.get("time_basis_source") == "question_period"
            and issue.get("legal_period_qualifier") == "đầu"
            and issue.get("legal_period_assertion") == "ASSERTED"
            and interval
            and interval["start"] <= value < interval["end"]
        ):
            # Sự việc đầu kỳ đã nêu trong bài không kéo dài sang tương lai sau ngày đăng.
            issue.update(
                legal_interval={**interval, "end": value},
                original_legal_interval=dict(interval),
                interval_end_context=dict(context),
                time_basis=f"LEGAL_INTERVAL:{interval['start']}..{value} (question_period+{context['basis']})",
                time_basis_source=f"question_period+{context['basis']}",
            )
            resolved.add(issue["issue_id"])
            continue
        fields = [
            item
            for item in result.get("unresolved_fields", [])
            if item.get("issue_id") == issue["issue_id"]
        ]
        if issue.get("time_basis") != "UNRESOLVED" or not fields:
            continue
        if issue.get("legal_time_scope") == "OPEN_PERIOD" and all(
            item.get("reason") == "OPEN_LEGAL_PERIOD_END" for item in fields
        ):
            start = issue["legal_period_start"]
            if date.fromisoformat(start).isoformat() != start or start > value:
                continue
            interval = {"start": start, "end": value}
            issue.update(
                legal_as_of=None,
                legal_interval=interval,
                time_basis=f"LEGAL_INTERVAL:{start}..{value} (question_period+{context['basis']})",
                time_basis_source=f"question_period+{context['basis']}",
                time_basis_source_spans=issue.get("pending_legal_period", {}).get(
                    "source_spans", []
                ),
                time_basis_fact_ids=[],
                interval_end_context=dict(context),
            )
        elif result.get("intent") != "CHANGE_HISTORY" and all(
            item.get("reason") == "MISSING_LEGAL_TIME" for item in fields
        ):
            issue.update(
                legal_as_of=value,
                legal_interval=None,
                time_basis=f"LEGAL_AS_OF:{value} ({context['basis']})",
                time_basis_source=context["basis"],
                time_basis_source_spans=[],
                time_basis_fact_ids=[],
            )
        else:
            continue
        resolved.add(issue["issue_id"])
    result["unresolved_fields"] = [
        item for item in result.get("unresolved_fields", []) if item.get("issue_id") not in resolved
    ]
    if resolved and all(issue.get("legal_as_of") == value for issue in result["issues"]):
        result.update(legal_as_of=value, legal_as_of_source=context["basis"])
    elif resolved and len(result["issues"]) == 1:
        issue = result["issues"][0]
        result.update(
            legal_as_of=issue.get("legal_as_of"),
            legal_interval=issue.get("legal_interval"),
            legal_as_of_source=issue.get("time_basis_source"),
        )
    return result
