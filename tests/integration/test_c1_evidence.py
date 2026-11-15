"""Kiểm tra selector giữ căn cứ, phạm vi và budget khi câu hỏi không khóa locator."""

import hashlib
from copy import deepcopy

import pytest

from labor_law_rag.generation.context import render_evidence_body
from labor_law_rag.retrieval.c1_evidence import (
    C1EvidenceError,
    build_source_role_assignments,
    select_c1_evidence,
)
from labor_law_rag.retrieval.query_compiler import compile_query


@pytest.fixture
def selector_inputs():
    plan = compile_query("Khi nào được chấm dứt HĐLĐ?", legal_as_of="2026-08-12")
    issue_id = plan["issues"][0]["issue_id"]
    nodes, candidates, metadata, units = [], [], {}, {}
    for unit_id, path, text, score in [
        ("narrow", ["ARTICLE:45", "CLAUSE:2"], "Nội dung một trường hợp fixture.", 3.0),
        ("other-narrow", ["ARTICLE:36", "CLAUSE:1"], "Nội dung khoản fixture khác.", 2.0),
        ("article", ["ARTICLE:34"], "Nội dung đầy đủ các trường hợp fixture.", 1.0),
    ]:
        unit = {
            "unit_id": unit_id,
            "unit_type": "PROVISION_VERSION",
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": f"v-{unit_id}",
            "version_id": f"v-{unit_id}",
            "text_raw": text,
            "retrieval_text": text,
            "content_hash": hashlib.sha256(text.encode()).hexdigest(),
            "provenance": {"official_source_url": "https://vbpl.example.test/document/1"},
            "temporal": {"fixture": True},
        }
        units[unit_id] = unit
        nodes.append(
            {
                **deepcopy(unit),
                "evidence_id": f"seed-{unit_id}",
                "roles": ["DIRECT_RULE"],
                "issue_ids": [issue_id],
                "origin": "SEED",
            }
        )
        candidates.append(
            {
                "unit_id": unit_id,
                "source_entity_id": unit["source_entity_id"],
                "reranker_score": score,
            }
        )
        metadata[unit_id] = {
            "document": {"number": "01/TEST", "title": "Văn bản fixture"},
            "structure": {"path": path},
        }
    return {
        "query_plan": plan,
        "issue_packets": [{"issue_id": issue_id, "evidence_nodes": nodes, "paths": []}],
        "reranked_candidates": candidates,
        "metadata_by_unit_id": metadata,
        "units_by_id": units,
    }


def _select(inputs, budget=4096):
    # Đếm ký tự là tokenizer tất định của fixture, không nạp model ở local.
    return select_c1_evidence(
        **inputs,
        token_budget=budget,
        render_evidence_body=render_evidence_body,
        count_evidence_body_tokens=lambda rows: len(render_evidence_body(rows)),
    )


def _selected_ids(result):
    return [node["unit_id"] for node in result["selected_evidence"]]


def test_selector_preserves_source_bound_chapeau_in_the_actual_projection(selector_inputs):
    from labor_law_rag.generation.context import source_quote_text

    unit = selector_inputs["units_by_id"]["narrow"]
    lead = "Quy định này chỉ áp dụng cho người lao động thuộc nhóm A:"
    unit["provenance"].update(
        artifact_id="source", artifact_sha256="a" * 64, source_content_hash="b" * 64
    )
    unit["structural_context_sources"] = [
        {
            "kind": "DIRECT_CONTENT",
            "text": lead,
            "artifact_id": "source",
            "artifact_sha256": "a" * 64,
            "source_content_sha256": "b" * 64,
            "verification_basis": "SOURCE_BOUND_STRUCTURE",
        }
    ]
    frame = "[DOCUMENT] 01/TEST — Nguồn\n[STRUCTURE] ARTICLE:45 > CLAUSE:2\n"
    frame += "[STRUCTURAL_CONTEXT]\n" + lead + "\n[TEXT] " + unit["text_raw"]
    unit["retrieval_text"] = frame
    unit["content_hash"] = hashlib.sha256(frame.encode()).hexdigest()
    node = next(
        n for n in selector_inputs["issue_packets"][0]["evidence_nodes"] if n["unit_id"] == "narrow"
    )
    node.update(deepcopy(unit))
    result = _select(selector_inputs)
    projected = next(
        n
        for n in result["generator_context"]["evidence"]
        if n["citation"]["version_id"] == unit["source_entity_id"]
    )
    assert projected["text"] == frame
    assert source_quote_text(projected, "C1") == unit["text_raw"]
    assert lead in result["evidence_body"]
    node["retrieval_text"] = unit["retrieval_text"] = frame.replace("nhóm A", "nhóm B")
    node["content_hash"] = unit["content_hash"] = hashlib.sha256(
        unit["retrieval_text"].encode()
    ).hexdigest()
    with pytest.raises(ValueError, match="context cấu trúc"):
        _select(selector_inputs)


def test_selector_counts_each_identical_evidence_body_once(selector_inputs):
    packet = selector_inputs["issue_packets"][0]
    packet["paths"] = [
        {
            "path_id": f"parallel-{index}",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": node["source_entity_id"]}
                for node in packet["evidence_nodes"][:2]
            ],
            "steps": [{"edge_id": f"edge-{index}", "edge_type": "REFERENCES"}],
        }
        for index in range(2)
    ]
    bodies = []

    def count(rows):
        body = render_evidence_body(rows)
        bodies.append(body)
        return len(body)

    expected = _select(selector_inputs)
    actual = select_c1_evidence(
        **selector_inputs,
        token_budget=4096,
        render_evidence_body=render_evidence_body,
        count_evidence_body_tokens=count,
    )
    assert actual == expected
    assert len(bodies) == len(set(bodies))


def test_identity_only_path_stays_in_audit_without_entering_generator_paths(selector_inputs):
    packet = selector_inputs["issue_packets"][0]
    seed = packet["evidence_nodes"][0]
    packet["paths"] = [
        {
            "path_id": "identity-link",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": seed["source_entity_id"]},
                {"entity_type": "PROVISION_IDENTITY", "entity_id": "identity-1"},
            ],
            "steps": [{"edge_id": "has-version-1", "edge_type": "HAS_VERSION"}],
        }
    ]
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert result["generator_context"]["evidence_path"] == []
    assert result["selected_paths"] == []
    assert packet["paths"][0]["path_id"] == "identity-link"


def _two_issue_inputs():
    plan = compile_query(
        "Khi nào được chấm dứt HĐLĐ, có phải báo trước không?", legal_as_of="2026-08-12"
    )
    packets = []
    for issue in plan["issues"]:
        issue["required_evidence_roles"] = ["DIRECT_RULE"]
        packets.append({"issue_id": issue["issue_id"], "evidence_nodes": [], "paths": []})
    return {
        "query_plan": plan,
        "issue_packets": packets,
        "reranked_candidates": [],
        "metadata_by_unit_id": {},
        "units_by_id": {},
    }


def _add_seed(inputs, issue_index, unit_id, text, score):
    issue_id = inputs["query_plan"]["issues"][issue_index]["issue_id"]
    unit = {
        "unit_id": unit_id,
        "unit_type": "PROVISION_VERSION",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": f"v-{unit_id}",
        "version_id": f"v-{unit_id}",
        "text_raw": text,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "provenance": {"official_source_url": "https://vbpl.example.test/document/1"},
        "temporal": {"fixture": True},
    }
    inputs["issue_packets"][issue_index]["evidence_nodes"].append(
        {
            **deepcopy(unit),
            "evidence_id": f"seed-{unit_id}",
            "roles": ["DIRECT_RULE"],
            "issue_ids": [issue_id],
            "origin": "SEED",
        }
    )
    inputs["reranked_candidates"].append(
        {"unit_id": unit_id, "source_entity_id": unit["source_entity_id"], "reranker_score": score}
    )
    inputs["units_by_id"][unit_id] = unit
    inputs["metadata_by_unit_id"][unit_id] = {
        "document": {"number": "01/TEST", "title": "Văn bản fixture"},
        "structure": {"path": ["ARTICLE:45", "CLAUSE:1"]},
    }


def test_broad_question_adds_article_after_required_role_is_covered(selector_inputs):
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert _selected_ids(result) == ["article", "narrow", "other-narrow"]
    assert result["token_count"] == len(result["evidence_body"]) <= result["token_budget"]
    assert result["generator_context"]["evidence"][0]["citation"]["locator"] == "ARTICLE:34"


def test_explicit_locator_keeps_scoped_selection(selector_inputs):
    selector_inputs["query_plan"] = compile_query(
        "Khoản 2 Điều 45 Bộ luật Lao động 2019 quy định gì?", legal_as_of="2026-08-12"
    )
    assert selector_inputs["query_plan"]["issues"][0]["explicit_provision_refs"]
    result = _select(selector_inputs)
    assert _selected_ids(result) == ["narrow"]


def test_every_named_article_must_be_present_even_when_roles_are_already_covered(selector_inputs):
    selector_inputs["query_plan"] = compile_query(
        "Điều 34 và 45 Nghị định 45/2013/NĐ-CP quy định gì?", legal_as_of="2026-08-12"
    )
    for metadata in selector_inputs["metadata_by_unit_id"].values():
        metadata["document"]["number"] = "45/2013/NĐ-CP"
    selector_inputs["metadata_by_unit_id"]["narrow"]["structure"]["path"] = ["ARTICLE:45"]
    selector_inputs["metadata_by_unit_id"]["other-narrow"]["structure"]["path"] = ["ARTICLE:99"]
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert {"narrow", "article"} <= set(_selected_ids(result))


@pytest.mark.parametrize(
    "text",
    [
        "Người sử dụng lao động có trách nhiệm trả trợ cấp thôi việc cho người lao động.",
        "Mỗi năm làm việc được trợ cấp một nửa tháng tiền lương.",
        "Tiền lương để tính trợ cấp thôi việc là tiền lương bình quân của 06 tháng liền kề.",
    ],
)
def test_benefit_rule_does_not_require_literal_duoc_huong_to_cover_its_role(text):
    plan = compile_query(
        "Mức trợ cấp thôi việc tại Điều 46 Bộ luật 45/2019/QH14 được quy định như thế nào?",
        legal_as_of="2026-08-12",
    )
    unit = {
        "unit_id": "benefit-unit",
        "source_entity_id": "benefit-version",
        "source_entity_type": "PROVISION_VERSION",
        "unit_type": "PROVISION_VERSION",
        "text_raw": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "context_header": "[DOCUMENT] 45/2019/QH14 — Bộ luật Lao động\n[STRUCTURE] ARTICLE:46",
    }
    source = unit["source_entity_id"]
    roles, proofs = build_source_role_assignments(
        plan,
        [unit],
        {"issue-1": frozenset([source])},
        {source: {"version_content_sha256": hashlib.sha256(text.encode()).hexdigest()}},
        {"issue-1": {source}},
    )
    assert roles["issue-1"][source] == ["DIRECT_RULE", "PROCEDURE_BENEFIT"]
    proof = next(row for row in proofs["issue-1"] if row["assignment_basis"] == "SOURCE_CUE")
    span = proof["source_span"]
    assert text[span["start"] : span["end"]] == span["text"]


@pytest.mark.parametrize(
    ("question", "text", "accepted"),
    [
        (
            "Tôi có được hưởng trợ cấp thất nghiệp không?",
            "Người lao động được hưởng trợ cấp thôi việc.",
            False,
        ),
        (
            "Tôi có được hưởng trợ cấp thất nghiệp không?",
            "Người lao động được hưởng trợ cấp mất việc làm.",
            False,
        ),
        (
            "Tôi có được hưởng trợ cấp thất nghiệp không?",
            "Người lao động được hưởng trợ cấp thất nghiệp khi đáp ứng điều kiện.",
            True,
        ),
        (
            "Mức trợ cấp thôi việc là bao nhiêu?",
            "Mỗi năm làm việc được trợ cấp một nửa tháng tiền lương.",
            True,
        ),
        (
            "Trợ cấp thôi việc và trợ cấp thất nghiệp được quy định thế nào?",
            "Người lao động được hưởng trợ cấp thôi việc.",
            True,
        ),
    ],
)
def test_benefit_role_does_not_substitute_a_different_named_regime(question, text, accepted):
    plan = compile_query(question, legal_as_of="2026-09-04")
    unit = {
        "unit_id": "benefit-unit",
        "source_entity_id": "benefit-version",
        "source_entity_type": "PROVISION_VERSION",
        "unit_type": "PROVISION_VERSION",
        "text_raw": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "context_header": "[DOCUMENT] 45/2019/QH14 — Bộ luật Lao động\n[STRUCTURE] ARTICLE:46",
    }
    source = unit["source_entity_id"]
    roles, _ = build_source_role_assignments(
        plan,
        [unit],
        {"issue-1": frozenset([source])},
        {source: {"version_content_sha256": unit["content_hash"]}},
        {"issue-1": {source}},
    )
    assert ("PROCEDURE_BENEFIT" in roles["issue-1"].get(source, [])) is accepted
    assert ("DIRECT_RULE" in roles["issue-1"].get(source, [])) is accepted


def test_missing_named_article_is_not_replaced_by_an_unrelated_direct_rule(selector_inputs):
    selector_inputs["query_plan"] = compile_query(
        "Điều 34 và 45 Nghị định 45/2013/NĐ-CP quy định gì?", legal_as_of="2026-08-12"
    )
    for metadata in selector_inputs["metadata_by_unit_id"].values():
        metadata["document"]["number"] = "45/2013/NĐ-CP"
    selector_inputs["metadata_by_unit_id"]["article"]["structure"]["path"] = ["ARTICLE:99"]
    result = _select(selector_inputs)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "MISSING_REFERENCED_EVIDENCE"
    assert any(row.get("path") == ["ARTICLE:34"] for row in result["diagnostics"])


def test_child_cannot_replace_known_whole_reference_just_to_fit_budget(selector_inputs):
    selector_inputs["query_plan"] = compile_query(
        "Nội dung Điều 34 Nghị định 45/2013/NĐ-CP là gì?", legal_as_of="2026-08-12"
    )
    for metadata in selector_inputs["metadata_by_unit_id"].values():
        metadata["document"]["number"] = "45/2013/NĐ-CP"
    selector_inputs["metadata_by_unit_id"]["narrow"]["structure"]["path"] = [
        "ARTICLE:34",
        "CLAUSE:1",
    ]
    result = _select(selector_inputs)
    assert "article" in _selected_ids(result)
    text = selector_inputs["units_by_id"]["narrow"]["text_raw"]
    budget = len(render_evidence_body([{"evidence_id": "E1", "text": text}]))
    result = _select(selector_inputs, budget)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "CONTEXT_SELECTION_INCOMPLETE"


def test_whole_reference_requires_all_child_branches_when_parent_unit_is_absent(selector_inputs):
    selector_inputs["query_plan"] = compile_query(
        "Nội dung Điều 34 Nghị định 45/2013/NĐ-CP là gì?", legal_as_of="2026-08-12"
    )
    metadata = selector_inputs["metadata_by_unit_id"]
    for row in metadata.values():
        row["document"]["number"] = "45/2013/NĐ-CP"
    metadata["article"]["structure"]["path"] = ["ARTICLE:99"]
    metadata["narrow"]["structure"]["path"] = ["ARTICLE:34", "CLAUSE:1"]
    metadata["other-narrow"]["structure"]["path"] = ["ARTICLE:34", "CLAUSE:2"]
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert {"narrow", "other-narrow"} <= set(_selected_ids(result))

    text = selector_inputs["units_by_id"]["narrow"]["text_raw"]
    budget = len(render_evidence_body([{"evidence_id": "E1", "text": text}]))
    result = _select(selector_inputs, budget)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "CONTEXT_SELECTION_INCOMPLETE"
    assert any(
        row.get("required_unit_path") == ["ARTICLE:34", "CLAUSE:2"] for row in result["diagnostics"]
    )


def test_article_support_cannot_exceed_budget(selector_inputs):
    first = selector_inputs["units_by_id"]["narrow"]
    budget = len(render_evidence_body([{"evidence_id": "E1", "text": first["text_raw"]}]))
    result = _select(selector_inputs, budget)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "GENERAL_COVERAGE_OVER_BUDGET"
    assert _selected_ids(result) == ["narrow"]
    assert result["token_count"] == budget


def test_history_adds_relevant_support_with_verified_interval_segments(selector_inputs):
    issue = selector_inputs["query_plan"]["issues"][0]
    issue.update(
        legal_interval={"start": "2026-08-01", "end": "2026-08-12"},
        legal_as_of=None,
        time_basis="LEGAL_INTERVAL",
    )
    for node in selector_inputs["issue_packets"][0]["evidence_nodes"]:
        node["applicable_segments"] = [
            {
                "issue_id": issue["issue_id"],
                "start_inclusive": "2026-08-01",
                "end_exclusive": "2026-08-13",
            }
        ]
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert _selected_ids(result) == ["narrow", "article", "other-narrow"]
    assert all(
        row["applicable_segments"][0]["end_exclusive"] == "2026-08-13"
        for row in result["generator_context"]["evidence"]
    )


@pytest.mark.parametrize("score", [0.0, -1.0])
def test_nonpositive_raw_logit_keeps_bound_article_available(selector_inputs, score):
    selector_inputs["reranked_candidates"][-1]["reranker_score"] = score
    assert "article" in _selected_ids(_select(selector_inputs))


def test_article_support_does_not_replace_missing_required_role(selector_inputs):
    selector_inputs["query_plan"]["issues"][0]["required_evidence_roles"].append(
        "CONDITION_EXCEPTION"
    )
    result = _select(selector_inputs)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "MISSING_REQUIRED_EVIDENCE_ROLE"


def test_supplementary_article_still_requires_hash_and_source_binding(selector_inputs):
    selector_inputs["units_by_id"]["article"]["retrieval_text"] += " sửa trái binding"
    with pytest.raises(C1EvidenceError, match="content hash"):
        _select(selector_inputs)


@pytest.mark.parametrize(
    "path", [["ARTICLE:34", "CLAUSE:1"], ["ARTICLE:34", "CLAUSE:1", "POINT:a"]]
)
def test_plain_question_keeps_complementary_provisions_without_article_root(selector_inputs, path):
    selector_inputs["metadata_by_unit_id"]["article"]["structure"]["path"] = path
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert _selected_ids(result) == ["narrow", "other-narrow", "article"]


def test_contained_provision_does_not_repeat_an_already_selected_article(selector_inputs):
    unit = selector_inputs["units_by_id"]["article"]
    text = unit["text_raw"] + " " + selector_inputs["units_by_id"]["other-narrow"]["text_raw"]
    unit.update(
        text_raw=text, retrieval_text=text, content_hash=hashlib.sha256(text.encode()).hexdigest()
    )
    node = next(
        n
        for n in selector_inputs["issue_packets"][0]["evidence_nodes"]
        if n["unit_id"] == "article"
    )
    node.update(text_raw=unit["text_raw"], content_hash=unit["content_hash"])
    assert _selected_ids(_select(selector_inputs)) == ["article", "narrow"]


def test_general_article_fits_without_first_spending_budget_on_narrow_clause(selector_inputs):
    text = selector_inputs["units_by_id"]["article"]["text_raw"]
    budget = len(render_evidence_body([{"evidence_id": "E1", "text": text}]))
    result = _select(selector_inputs, budget)
    assert result["status"] == "READY"
    assert _selected_ids(result) == ["article"]


def test_specific_question_does_not_require_article_root(selector_inputs):
    selector_inputs["query_plan"] = compile_query(
        "Thời hạn báo trước khi chấm dứt hợp đồng là bao lâu?", legal_as_of="2026-08-12"
    )
    text = selector_inputs["units_by_id"]["narrow"]["text_raw"]
    budget = len(render_evidence_body([{"evidence_id": "E1", "text": text}]))
    assert _select(selector_inputs, budget)["status"] == "READY"


def test_selector_backtracks_to_first_complete_combination_under_budget():
    inputs = _two_issue_inputs()
    _add_seed(inputs, 0, "A", "A" * 700, 0.9)
    _add_seed(inputs, 0, "B", "B" * 400, 0.8)
    _add_seed(inputs, 1, "C", "C" * 600, 0.9)
    budget = 1040
    assert len(render_evidence_body([{"evidence_id": "E1", "text": "A" * 700}])) == 705
    assert (
        len(
            render_evidence_body(
                [{"evidence_id": "E1", "text": "B" * 400}, {"evidence_id": "E2", "text": "C" * 600}]
            )
        )
        == 1012
    )

    result = _select(inputs, budget)

    assert result["status"] == "READY"
    assert _selected_ids(result) == ["B", "C"]
    assert result["token_count"] == 1012


def test_selector_reports_bounded_search_limit():
    inputs = _two_issue_inputs()
    for index in range(257):
        _add_seed(inputs, 0, f"candidate-{index:03}", f"Candidate {index:03}", 1.0 - index / 1000)
    _add_seed(inputs, 1, "too-large", "X" * 500, 0.9)

    result = _select(inputs, budget=100)

    diagnostic = next(
        row for row in result["diagnostics"] if row["reason_code"] == "CONTEXT_SELECTION_INCOMPLETE"
    )
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "CONTEXT_SELECTION_INCOMPLETE"
    assert diagnostic["states_examined"] == 256
    assert diagnostic["state_limit"] == 256
    assert diagnostic["search_exhausted"] is False
    assert diagnostic["limit_reached"] is True
    assert diagnostic["issue_ids"] == [inputs["query_plan"]["issues"][1]["issue_id"]]


@pytest.mark.parametrize("scope", ["point_date", "different_roles", "history"])
def test_citation_sharing_preserves_issue_roles_and_history_scope(selector_inputs, scope):
    plan = compile_query(
        "Khi nào được chấm dứt HĐLĐ, có phải báo trước không?", legal_as_of="2026-08-12"
    )
    selector_inputs["query_plan"] = plan
    first_packet = selector_inputs["issue_packets"][0]
    second_packet = deepcopy(first_packet)
    second_id = plan["issues"][1]["issue_id"]
    second_packet["issue_id"] = second_id
    for node in second_packet["evidence_nodes"]:
        node["issue_ids"] = [second_id]
    selector_inputs["issue_packets"].append(second_packet)
    if scope == "different_roles":
        for node in second_packet["evidence_nodes"]:
            node["roles"].append("CONDITION_EXCEPTION")
    if scope == "history":
        for issue, packet in zip(plan["issues"], selector_inputs["issue_packets"], strict=True):
            issue.update(
                legal_interval={"start": "2026-08-01", "end": "2026-08-12"},
                legal_as_of=None,
                time_basis="LEGAL_INTERVAL",
            )
            for node in packet["evidence_nodes"]:
                node["applicable_segments"] = [
                    {
                        "issue_id": issue["issue_id"],
                        "start_inclusive": "2026-08-01",
                        "end_exclusive": "2026-08-13",
                    }
                ]
    budget = 4096
    if scope == "point_date":
        rows = [
            {"evidence_id": f"E{index}", "text": node["text_raw"]}
            for index, node in enumerate(first_packet["evidence_nodes"], start=1)
        ]
        budget = len(render_evidence_body(rows))
    result = _select(selector_inputs, budget)
    assert result["status"] == "READY"
    evidence = result["generator_context"]["evidence"]
    if scope == "point_date":
        assert len(evidence) == 3
        assert all(row["issue_ids"] == ["issue-1", "issue-2"] for row in evidence)
        assert len({row["citation"]["version_id"] for row in evidence}) == len(evidence)
        assert result["token_count"] == budget
    else:
        assert len(evidence) == 6
        assert all(len(row["issue_ids"]) == 1 for row in evidence)


@pytest.mark.parametrize("history", [False, True])
def test_negative_complete_branch_remains_available_when_positive_branch_cannot_fit(
    selector_inputs, history
):
    issue = selector_inputs["query_plan"]["issues"][0]
    issue["text"] = "Quyền lợi fixture cụ thể"
    issue["required_evidence_roles"].append("PROCEDURE_BENEFIT")
    nodes = selector_inputs["issue_packets"][0]["evidence_nodes"]
    nodes[2]["roles"].append("PROCEDURE_BENEFIT")
    selector_inputs["reranked_candidates"][2]["reranker_score"] = -1.8
    if history:
        issue.update(
            legal_interval={"start": "2026-08-01", "end": "2026-08-12"},
            legal_as_of=None,
            time_basis="LEGAL_INTERVAL",
        )
        for node in nodes:
            node["applicable_segments"] = [
                {
                    "issue_id": issue["issue_id"],
                    "start_inclusive": "2026-08-01",
                    "end_exclusive": "2026-08-13",
                }
            ]
    text = selector_inputs["units_by_id"]["article"]["text_raw"]
    budget = len(render_evidence_body([{"evidence_id": "E1", "text": text}]))
    result = _select(selector_inputs, budget)
    assert _selected_ids(result) == ["article"]
    assert result["status"] == "READY"
    assert result["missing_issue_roles"] == []


@pytest.mark.parametrize("number", [None, "", 42])
def test_citation_can_preserve_absent_document_number_without_fabricating_it(
    selector_inputs, number
):
    selector_inputs["metadata_by_unit_id"]["narrow"]["document"]["number"] = number
    selector_inputs["query_plan"]["issues"][0]["text"] = "Quyền lợi cụ thể"
    result = _select(selector_inputs)
    selected = _selected_ids(result)
    if number is None:
        assert "narrow" in selected
        citation = result["generator_context"]["evidence"][0]["citation"]
        assert citation["document_number"] is None
        assert citation["url"] and citation["locator"] and citation["version_id"]
    else:
        assert "narrow" not in selected
        assert any(row["reason_code"] == "MISSING_SOURCE_CITATION" for row in result["diagnostics"])


@pytest.mark.parametrize("offset", [-100.0, -4.0, 100.0])
def test_selection_is_invariant_to_raw_logit_offset(selector_inputs, offset):
    before = _select(selector_inputs)
    shifted = deepcopy(selector_inputs)
    for candidate in shifted["reranked_candidates"]:
        candidate["reranker_score"] += offset
    after = _select(shifted)
    assert _selected_ids(after) == _selected_ids(before)
    assert after["token_count"] == before["token_count"]
    assert after["covered_issue_roles"] == before["covered_issue_roles"]


def test_self_reference_stays_in_packet_without_single_endpoint_generator_path(selector_inputs):
    packet = selector_inputs["issue_packets"][0]
    seed = packet["evidence_nodes"][0]
    packet["paths"] = [
        {
            "path_id": "self-reference",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": seed["source_entity_id"]}
            ]
            * 2,
            "steps": [{"edge_id": "reference-self", "edge_type": "REFERENCES"}],
        }
    ]
    for row in selector_inputs["reranked_candidates"]:
        row["reranker_score"] -= 100
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert result["generator_context"]["evidence_path"] == []
    assert packet["paths"][0]["path_id"] == "self-reference"


@pytest.mark.parametrize("intro_in_corpus", [False, True])
def test_introductory_reference_outside_issue_span_does_not_block_selector_or_broad_expansion(
    selector_inputs, intro_in_corpus
):
    question = (
        "Theo khoản 2 Điều 20 Luật 45/2019/QH14: Trường hợp nào được đơn phương chấm dứt? "
        "Người lao động phải báo trước bao lâu?"
    )
    ref = {
        "document_number": "45/2019/QH14",
        "path": ["ARTICLE:20", "CLAUSE:2"],
        "source_span": {"start": 5, "end": 37, "text": "khoản 2 Điều 20 Luật 45/2019/QH14"},
    }
    plan = deepcopy(selector_inputs["query_plan"])
    plan["question"] = question
    plan["explicit_provision_refs"] = [ref]
    plan["issues"] = [
        {
            "issue_id": "issue-1",
            "text": "Trường hợp nào được đơn phương chấm dứt?",
            "evidence_role": "DIRECT_RULE",
            "required_evidence_roles": ["DIRECT_RULE"],
            "time_basis": "AS_OF_REQUEST",
            "legal_as_of": "2026-08-12",
            "source_span": {
                "start": 39,
                "end": 79,
                "text": "Trường hợp nào được đơn phương chấm dứt?",
            },
            "explicit_provision_refs": [ref],
        },
        {
            "issue_id": "issue-2",
            "text": "Người lao động phải báo trước bao lâu?",
            "evidence_role": "DIRECT_RULE",
            "required_evidence_roles": ["DIRECT_RULE"],
            "time_basis": "AS_OF_REQUEST",
            "legal_as_of": "2026-08-12",
            "source_span": {
                "start": 80,
                "end": 118,
                "text": "Người lao động phải báo trước bao lâu?",
            },
            "explicit_provision_refs": [ref],
        },
    ]

    roles, _proofs = build_source_role_assignments(
        plan,
        list(selector_inputs["units_by_id"].values()),
        {
            "issue-1": frozenset({"v-narrow", "v-article"}),
            "issue-2": frozenset({"v-narrow", "v-article"}),
        },
        {
            uid: {"version_content_sha256": hashlib.sha256(unit["text_raw"].encode()).hexdigest()}
            for uid, unit in [
                ("v-narrow", selector_inputs["units_by_id"]["narrow"]),
                ("v-article", selector_inputs["units_by_id"]["article"]),
            ]
        },
        {"issue-1": {"v-narrow"}, "issue-2": {"v-narrow"}},
    )
    assert roles["issue-1"]["v-narrow"] == ["DIRECT_RULE"]
    assert roles["issue-2"]["v-narrow"] == ["DIRECT_RULE"]

    if intro_in_corpus:
        intro_text = "Nội dung dẫn nhập tại khoản 2 Điều 20 không thuộc ý hỏi."
        selector_inputs["units_by_id"]["intro"] = {
            "unit_id": "intro",
            "unit_type": "PROVISION_VERSION",
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": "v-intro",
            "version_id": "v-intro",
            "text_raw": intro_text,
            "retrieval_text": intro_text,
            "content_hash": hashlib.sha256(intro_text.encode()).hexdigest(),
            "provenance": {"official_source_url": "https://vbpl.example.test/document/1"},
            "temporal": {"fixture": True},
        }
        selector_inputs["metadata_by_unit_id"]["intro"] = {
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "45/2019/QH14", "title": "Văn bản fixture"},
            "structure": {"path": ["ARTICLE:20", "CLAUSE:2"]},
        }

    selector_inputs["query_plan"] = plan
    selector_inputs["issue_packets"] = [
        {
            "issue_id": iid,
            "evidence_nodes": [
                {**deepcopy(node), "issue_ids": [iid]}
                for node in selector_inputs["issue_packets"][0]["evidence_nodes"]
            ],
            "paths": [],
        }
        for iid in ("issue-1", "issue-2")
    ]
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert not any(
        d.get("reason_code") == "MISSING_REFERENCED_EVIDENCE" for d in result["diagnostics"]
    )
    assert "article" in _selected_ids(result)


def test_target_reference_inside_issue_span_still_requires_evidence(selector_inputs):
    plan = deepcopy(selector_inputs["query_plan"])
    plan["issues"][0]["source_span"] = {
        "start": 0,
        "end": 45,
        "text": "Quy định tại Điều 99 Nghị định 01/TEST là gì?",
    }
    plan["issues"][0]["explicit_provision_refs"] = [
        {
            "document_number": "01/TEST",
            "path": ["ARTICLE:99"],
            "source_span": {"start": 13, "end": 38, "text": "Điều 99 Nghị định 01/TEST"},
        }
    ]
    selector_inputs["query_plan"] = plan
    result = _select(selector_inputs)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "MISSING_REFERENCED_EVIDENCE"


def test_discovery_only_expansion_is_selectable_without_creating_normative_path(selector_inputs):
    issue = selector_inputs["query_plan"]["issues"][0]
    issue["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    text = "Trừ trường hợp đặc biệt theo quy định dẫn chiếu."
    unit = {
        "unit_id": "exp-discovery",
        "unit_type": "PROVISION_VERSION",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": "v-exp-discovery",
        "version_id": "v-exp-discovery",
        "text_raw": text,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "provenance": {"official_source_url": "https://vbpl.example.test/document/1"},
        "temporal": {"fixture": True},
    }
    selector_inputs["units_by_id"]["exp-discovery"] = unit
    selector_inputs["metadata_by_unit_id"]["exp-discovery"] = {
        "document": {"number": "01/TEST", "title": "Văn bản fixture"},
        "structure": {"path": ["ARTICLE:45", "CLAUSE:3"]},
    }
    selector_inputs["reranked_candidates"].append(
        {
            "unit_id": "exp-discovery",
            "source_entity_id": "v-exp-discovery",
            "reranker_score": 0.5,
        }
    )
    packet = selector_inputs["issue_packets"][0]
    packet["evidence_nodes"].append(
        {
            **deepcopy(unit),
            "evidence_id": "exp-disc-node",
            "roles": ["CONDITION_EXCEPTION"],
            "issue_ids": [issue["issue_id"]],
            "origin": "EXPANSION",
            "discovery_only": True,
        }
    )
    packet["discovery_paths"] = [
        {
            "path_id": "disc-path-1",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": "v-narrow"},
                {"entity_type": "PROVISION_VERSION", "entity_id": "v-exp-discovery"},
            ],
            "steps": [{"edge_id": "ref-disc", "edge_type": "REFERENCES"}],
        }
    ]
    result = _select(selector_inputs)
    assert result["status"] == "READY"
    assert "exp-discovery" in _selected_ids(result)
    assert result["selected_paths"] == []
    assert result["generator_context"]["evidence_path"] == []
