"""Rebuild the checked-in synthetic examples deterministically."""

from __future__ import annotations

import copy
import json
from pathlib import Path

HERE = Path(__file__).parent
CUTOFF = "2026-09-04"
DAY = "2025-06-01"


def unit(
    name: str, text: str, *, kind: str = "PROVISION_VERSION", artifact: str | None = None
) -> dict:
    artifact = artifact or name
    interval = {
        "valid_from": "2025-01-01",
        "valid_to": "2026-01-01",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED",
    }
    temporal = {"legal_interval": interval}
    if kind == "LEGISLATIVE_ACTION":
        temporal = {
            "legal_interval": None,
            "event_date": "2025-01-01",
            "effective_date": "2025-01-01",
            "effective_date_bound_state": "KNOWN",
        }
    return {
        "unit_id": f"fixture:unit:{name}",
        "unit_type": kind,
        "source_entity_id": f"fixture:entity:{name}",
        "text_raw": text,
        "retrieval_text": f"[UNIT_TYPE] {kind}\n[TEXT] {text}",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION"
        if kind != "RELATION_SUMMARY"
        else "VERIFIED",
        "normative_retrieval_eligible": True,
        "normative_gold_eligible": False,
        "snapshot_cutoff": CUTOFF,
        "provenance": {
            "artifact_id": f"fixture:artifact:{artifact}",
            "source_locator": f"$.synthetic.{name}",
            "official_source_url": None,
            "content_origin": "SYNTHETIC",
        },
        "temporal": temporal,
    }


def evidence(u: dict, number: int) -> dict:
    return {
        "evidence_id": f"ev-{number}",
        "unit_id": u["unit_id"],
        "unit_type": u["unit_type"],
        "source_entity_id": u["source_entity_id"],
        "excerpt": u["text_raw"],
        "verification_status": u["verification_status"],
        "normative_retrieval_eligible": u["normative_retrieval_eligible"],
        "provenance": copy.deepcopy(u["provenance"]),
        "temporal": copy.deepcopy(u["temporal"]),
    }


def citation(u: dict, number: int) -> dict:
    return {
        "citation_id": f"cit-{number}",
        "marker": f"[{number}]",
        "evidence_ids": [f"ev-{number}"],
        "label": f"Văn bản mô phỏng {u['source_entity_id']}",
        "source_locator": u["provenance"]["source_locator"],
        "official_source_url": u["provenance"]["official_source_url"],
    }


def answer(claims: list[tuple[str, list[dict]]]) -> dict:
    evs: list[dict] = []
    citations: list[dict] = []
    paths: list[dict] = []
    pieces: list[str] = []
    for index, (claim, units) in enumerate(claims, 1):
        numbers: list[int] = []
        steps: list[dict] = []
        for u in units:
            number = len(evs) + 1
            numbers.append(number)
            evs.append(evidence(u, number))
            citations.append(citation(u, number))
            role = {
                "PROVISION_VERSION": "RULE",
                "LEGISLATIVE_ACTION": "ACTION",
                "RELATION_SUMMARY": "RELATION",
            }[u["unit_type"]]
            steps.append({"order": len(steps) + 1, "role": role, "evidence_id": f"ev-{number}"})
        pieces.append(claim + " " + "".join(f"[{number}]" for number in numbers))
        paths.append(
            {
                "claim_id": f"cl-{index}",
                "claim_text": claim,
                "steps": steps,
                "citation_ids": [f"cit-{number}" for number in numbers],
            }
        )
    return {
        "answer": ". ".join(pieces),
        "evidence": evs,
        "citations": citations,
        "evidence_path": paths,
        "status": "ANSWERED",
    }


def abstain(status: str, units: list[dict] | None = None) -> dict:
    return {
        "answer": None,
        "evidence": [evidence(u, i) for i, u in enumerate(units or [], 1)],
        "citations": [],
        "evidence_path": [],
        "status": status,
    }


def case(
    name: str,
    description: str,
    units: list[dict],
    response: dict | None,
    *,
    day: str | None = DAY,
    links: list[dict] | None = None,
    candidate: dict | None = None,
    candidate_codes: list[str] | None = None,
    assertions: list[dict] | None = None,
) -> dict:
    result = {
        "contract_version": "qa.v1",
        "case_id": name,
        "description": description,
        "request": {
            "question": "Theo văn bản mô phỏng, quy tắc áp dụng là gì?",
            "legal_as_of": day,
            "snapshot_cutoff": CUTOFF,
        },
        "retrieved_units": units,
        "support_links": links or [],
        "expected": {
            "qa_response": response,
            "qa_response_verifier": {"verdict": "PASS", "error_codes": []},
            "semantic_assertions": assertions or [{"kind": "status", "text": response["status"]}]
            if response
            else [],
        },
    }
    if candidate is not None:
        result["candidate_response"] = candidate
        result["expected"]["candidate_response_verifier"] = {
            "verdict": "FAIL" if candidate_codes else "PASS",
            "error_codes": candidate_codes or [],
        }
        result["expected"]["candidate_semantic_verdict"] = (
            "FAIL" if not assertions and candidate["status"] != response["status"] else "PASS"
        )
    return result


def link(left: dict, right: dict, relation: str = "AMENDS") -> dict:
    return {"from_unit_id": left["unit_id"], "to_unit_id": right["unit_id"], "relation": relation}


def build() -> list[dict]:
    rule = unit("rule-a", "Thời hạn gửi thông báo là 10 ngày kể từ ngày nhận yêu cầu.")
    direct = answer([("Thời hạn gửi thông báo là 10 ngày kể từ ngày nhận yêu cầu", [rule])])
    action = unit(
        "action-a", "Văn bản mô phỏng B sửa Điều 2 của văn bản A.", kind="LEGISLATIVE_ACTION"
    )
    second = unit("rule-b", "Thời hạn phản hồi là 5 ngày kể từ ngày nhận thông báo.")
    multi = answer(
        [("Thời hạn gửi thông báo là 10 ngày", [rule]), ("Thời hạn phản hồi là 5 ngày", [second])]
    )
    two = answer([("Thời hạn gửi thông báo sau sửa đổi là 10 ngày", [action, rule])])
    result = [
        case(
            "direct_answer",
            "Một quy tắc có nguồn và khoảng đã xác minh.",
            [rule],
            direct,
            assertions=[{"kind": "contains", "text": "10 ngày"}],
        ),
        case(
            "two_step_amendment",
            "Action nối tới version bằng cạnh giả lập minh thị.",
            [action, rule],
            two,
            links=[link(action, rule)],
            assertions=[
                {"kind": "contains", "text": "10 ngày"},
                {"kind": "contains", "text": "sau sửa đổi"},
            ],
        ),
        case(
            "multiple_claims",
            "Hai mệnh đề có hai đường và hai nguồn riêng.",
            [rule, second],
            multi,
            assertions=[
                {"kind": "contains", "text": "10 ngày"},
                {"kind": "contains", "text": "5 ngày"},
            ],
        ),
        case("no_results", "Retrieval không trả unit.", [], abstain("INSUFFICIENT_EVIDENCE")),
    ]
    missing = copy.deepcopy(rule)
    missing["provenance"]["artifact_id"] = None
    missing["provenance"]["source_locator"] = None
    bad_missing = answer([("Thời hạn gửi thông báo là 10 ngày", [missing])])
    result.append(
        case(
            "missing_provenance",
            "Text có nhưng thiếu artifact và locator.",
            [missing],
            abstain("INSUFFICIENT_EVIDENCE", [missing]),
            candidate=bad_missing,
            candidate_codes=["SOURCE_MISMATCH"],
        )
    )
    unknown = copy.deepcopy(rule)
    unknown["temporal"]["legal_interval"].update(
        {
            "valid_to": None,
            "end_bound_state": "UNKNOWN",
            "verification_status": "VERIFIED_START_END_UNKNOWN",
        }
    )
    result.append(
        case(
            "unknown_end_bound",
            "End bound chưa biết.",
            [unknown],
            abstain("TEMPORAL_UNCERTAIN", [unknown]),
        )
    )
    before = copy.deepcopy(rule)
    result.append(
        case(
            "outside_interval",
            "Ngày hỏi trước valid_from.",
            [before],
            abstain("TEMPORAL_UNCERTAIN", [before]),
            day="2024-12-31",
        )
    )
    result.append(
        case(
            "after_interval",
            "Ngày hỏi sau valid_to nhưng trước snapshot.",
            [rule],
            abstain("TEMPORAL_UNCERTAIN", [rule]),
            day="2026-02-01",
        )
    )
    result.append(
        case(
            "valid_to_exclusive",
            "Ngày hỏi đúng valid_to bị loại theo [from,to).",
            [rule],
            abstain("TEMPORAL_UNCERTAIN", [rule]),
            day="2026-01-01",
        )
    )
    opened = copy.deepcopy(rule)
    opened["temporal"]["legal_interval"].update(
        {
            "valid_to": None,
            "end_bound_state": "OPEN_ENDED_VERIFIED",
            "verification_status": "OPEN_ENDED_VERIFIED",
        }
    )
    opened["temporal"]["closure_verified_through"] = CUTOFF
    opened_answer = answer(
        [("Thời hạn gửi thông báo là 10 ngày kể từ ngày nhận yêu cầu", [opened])]
    )
    result.append(
        case("open_ended_verified", "Open end có chứng nhận đến snapshot.", [opened], opened_answer)
    )
    result.append(
        case(
            "after_snapshot",
            "Ngày hỏi sau snapshot.",
            [opened],
            abstain("TEMPORAL_UNCERTAIN", [opened]),
            day="2026-09-05",
        )
    )
    limited = copy.deepcopy(opened)
    limited["temporal"]["closure_verified_through"] = "2025-05-31"
    limited_answer = answer([("Thời hạn gửi thông báo là 10 ngày", [limited])])
    result.append(
        case(
            "after_closure",
            "Ngày hỏi sau chứng nhận mở khoảng nhưng trước snapshot.",
            [limited],
            abstain("TEMPORAL_UNCERTAIN", [limited]),
            candidate=limited_answer,
            candidate_codes=["TEMPORAL_MISMATCH"],
        )
    )
    relation = unit(
        "relation-a",
        "Văn bản mô phỏng C hướng dẫn quy tắc thông báo của văn bản A.",
        kind="RELATION_SUMMARY",
    )
    relation["temporal"]["legal_interval"]["verification_status"] = "VERIFIED"
    relation_answer = answer(
        [("Thời hạn gửi thông báo theo hướng dẫn là 10 ngày", [relation, rule])]
    )
    result.append(
        case(
            "relation_guidance",
            "Relation bounded giữ trạng thái interval đúng upstream.",
            [relation, rule],
            relation_answer,
            links=[link(relation, rule, "DETAILS_OR_GUIDES")],
            assertions=[
                {"kind": "contains", "text": "10 ngày"},
                {"kind": "contains", "text": "hướng dẫn"},
            ],
        )
    )
    contradiction = unit(
        "rule-opposite", "Thời hạn gửi thông báo là 20 ngày kể từ ngày nhận yêu cầu."
    )
    result.append(
        case(
            "conflicting_units",
            "Hai quy tắc giả lập cùng thời gian trái nhau.",
            [rule, contradiction],
            abstain("CONFLICTING_EVIDENCE", [rule, contradiction]),
        )
    )
    result.append(
        case("out_of_scope", "Câu hỏi ngoài ba cụm của README.", [], abstain("OUT_OF_SCOPE"))
    )
    result[-1]["request"]["question"] = "Quy định về thuế nhập khẩu hàng hóa là gì?"
    forged = copy.deepcopy(direct)
    forged["citations"][0]["source_locator"] = "$.synthetic.forged"
    result.append(
        case(
            "bad_citation",
            "Candidate bịa locator.",
            [rule],
            direct,
            candidate=forged,
            candidate_codes=["SOURCE_MISMATCH"],
        )
    )
    extra = copy.deepcopy(direct)
    extra["answer"] += ". Người nhận được miễn mọi nghĩa vụ"
    result.append(
        case(
            "unsupported_claim",
            "Candidate thêm mệnh đề không có path.",
            [rule],
            direct,
            candidate=extra,
            candidate_codes=["UNSUPPORTED_CLAIM"],
        )
    )
    result.append(
        case(
            "start_boundary",
            "Ngày hỏi đúng valid_from được nhận.",
            [rule],
            direct,
            day="2025-01-01",
        )
    )
    result.append(
        case(
            "missing_date",
            "Thiếu ngày hỏi áp dụng.",
            [rule],
            abstain("TEMPORAL_UNCERTAIN", [rule]),
            day=None,
        )
    )
    mismatch = case("snapshot_mismatch", "Unit và request khác cutoff.", [rule], None)
    mismatch["retrieved_units"][0] = copy.deepcopy(rule)
    mismatch["retrieved_units"][0]["snapshot_cutoff"] = "2026-09-03"
    mismatch["expected"] = {
        "input_validation": {"verdict": "FAIL", "error_codes": ["SNAPSHOT_MISMATCH"]}
    }
    result.append(mismatch)
    tampered = copy.deepcopy(direct)
    tampered["evidence"][0]["normative_retrieval_eligible"] = False
    result.append(
        case(
            "metadata_tampering",
            "Candidate sửa eligibility của evidence.",
            [rule],
            direct,
            candidate=tampered,
            candidate_codes=["EVIDENCE_METADATA_MISMATCH"],
        )
    )
    irrelevant = copy.deepcopy(unknown)
    irrelevant["unit_id"] = "fixture:unit:irrelevant"
    irrelevant["source_entity_id"] = "fixture:entity:irrelevant"
    irrelevant["verification_status"] = "UNKNOWN"
    irrelevant["normative_retrieval_eligible"] = False
    irrelevant["text_raw"] = "Màu bìa hồ sơ mô phỏng là màu xanh."
    irrelevant["retrieval_text"] = irrelevant["text_raw"]
    result.append(
        case(
            "mixed_candidates",
            "Một đường hợp lệ và unit UNKNOWN không liên quan.",
            [rule, irrelevant],
            direct,
        )
    )
    wrong = copy.deepcopy(two)
    result.append(
        case(
            "wrong_support_link",
            "Candidate dùng cạnh action sang sai version.",
            [action, rule, second],
            direct,
            links=[link(action, second)],
            candidate=wrong,
            candidate_codes=["SUPPORT_LINK_MISMATCH"],
        )
    )
    result.append(
        case(
            "action_without_rule",
            "Action đứng một mình không chứng minh nội dung quy tắc.",
            [action],
            abstain("INSUFFICIENT_EVIDENCE", [action]),
        )
    )
    future = copy.deepcopy(action)
    future["temporal"]["effective_date"] = "2025-07-01"
    future_response = answer([("Thời hạn gửi thông báo sau sửa đổi là 10 ngày", [future, rule])])
    result.append(
        case(
            "future_action",
            "Candidate dùng action chưa hiệu lực.",
            [future, rule],
            direct,
            links=[link(future, rule)],
            candidate=future_response,
            candidate_codes=["TEMPORAL_MISMATCH"],
        )
    )
    cross = copy.deepcopy(two)
    cross["citations"] = [copy.deepcopy(cross["citations"][0])]
    cross["citations"][0]["evidence_ids"] = ["ev-1", "ev-2"]
    cross["evidence_path"][0]["citation_ids"] = ["cit-1"]
    cross["answer"] = "Thời hạn gửi thông báo sau sửa đổi là 10 ngày [1]"
    result.append(
        case(
            "cross_source_citation",
            "Candidate gộp hai artifact vào citation.",
            [action, rule],
            two,
            links=[link(action, rule)],
            candidate=cross,
            candidate_codes=["SOURCE_MISMATCH"],
        )
    )
    semantic = copy.deepcopy(direct)
    semantic["answer"] = "Thời hạn gửi thông báo là 20 ngày kể từ ngày nhận yêu cầu [1]"
    semantic["evidence_path"][0]["claim_text"] = (
        "Thời hạn gửi thông báo là 20 ngày kể từ ngày nhận yêu cầu"
    )
    result.append(
        case(
            "unsupported_semantics",
            "Path hợp hình dạng nhưng sai con số.",
            [rule],
            direct,
            candidate=semantic,
            candidate_codes=[],
            assertions=[
                {"kind": "contains", "text": "10 ngày"},
                {"kind": "not_contains", "text": "20 ngày"},
            ],
        )
    )
    result[-1]["expected"]["candidate_semantic_verdict"] = "FAIL"
    result.append(
        case(
            "diagnostic_evidence",
            "Evidence bị loại vẫn được giữ để chẩn đoán.",
            [unknown],
            abstain("TEMPORAL_UNCERTAIN", [unknown]),
        )
    )
    # Explicit fixture-authored facts, independent of validator decisions.
    for item in result:
        if item["case_id"] in {
            "start_boundary",
            "open_ended_verified",
            "bad_citation",
            "unsupported_claim",
            "metadata_tampering",
            "mixed_candidates",
            "wrong_support_link",
            "future_action",
            "cross_source_citation",
        }:
            item["expected"]["semantic_assertions"] = [{"kind": "contains", "text": "10 ngày"}]
    result_by_id = {item["case_id"]: item for item in result}
    result_by_id["mixed_candidates"]["expected"]["scenario"] = {
        "scope": "IN_SCOPE",
        "relevant_unit_ids": [rule["unit_id"]],
        "irrelevant_unit_ids": [irrelevant["unit_id"]],
        "reason": "Câu hỏi về thời hạn thông báo; màu bìa hồ sơ không liên quan.",
    }
    result_by_id["wrong_support_link"]["expected"]["scenario"] = {
        "reason": "Provision đủ trả lời trực tiếp; chỉ candidate khẳng định đường sửa đổi sai bị loại.",
    }
    return result


def main() -> None:
    directory = HERE / "fixtures"
    directory.mkdir(parents=True, exist_ok=True)
    for item in build():
        (directory / f"{item['case_id']}.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
