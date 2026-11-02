from __future__ import annotations

import hashlib

import pytest

from labor_law_rag.retrieval.c1_evidence import (
    C1EvidenceError,
    build_source_role_assignments,
    select_c1_evidence,
)


def _node(
    evidence_id: str,
    unit_id: str,
    source_id: str,
    *,
    role: str,
    issue_id: str,
    origin: str,
    text: str,
    applicable_segments: list[dict] | None = None,
) -> dict:
    retrieval_text = f"[UNIT] {unit_id}\n[TEXT] {text}"
    node = {
        "evidence_id": evidence_id,
        "unit_id": unit_id,
        "unit_type": "PROVISION_VERSION",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": source_id,
        "version_id": source_id,
        "snapshot_cutoff": "2026-09-04",
        "text_raw": text,
        "excerpt": text,
        "content_hash": hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest(),
        "provenance": {
            "official_source_url": f"https://vbpl.vn/{source_id}",
            "source_locator": f"$.provisions.{source_id}",
        },
        "temporal": {},
        "roles": [role],
        "issue_ids": [issue_id],
        "origin": origin,
        "seed_id": "seed-1",
        "eligibility_decision": "ACCEPTED",
    }
    if applicable_segments is not None:
        node["applicable_segments"] = applicable_segments
    return node


def _metadata(unit_id: str, article: str) -> dict:
    return {
        "unit_id": unit_id,
        "document": {"number": "45/2013/NĐ-CP", "title": "Nghị định mẫu"},
        "structure": {"path": ["ARTICLE:10", f"CLAUSE:{article}"]},
    }


def _law_metadata(unit_id: str, path: list[str]) -> dict:
    return {
        "unit_id": unit_id,
        "document": {"number": "45/2019/QH14", "title": "Bộ luật Lao động"},
        "structure": {"path": path},
    }


def _renderer(evidence: list[dict]) -> str:
    return "\n\n".join(f"[{row['evidence_id']}]\n{row['text']}" for row in evidence)


def _counter(evidence: list[dict]) -> int:
    return len(_renderer(evidence).split())


def _role_unit(text: str, entity_id: str = "version-source") -> dict:
    retrieval_text = f"[UNIT] unit-source\n[TEXT] {text}"
    return {
        "unit_id": "unit-source",
        "unit_type": "PROVISION_VERSION",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": entity_id,
        "text_raw": text,
        "retrieval_text": retrieval_text,
        "content_hash": hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest(),
    }


def _role_unit_with_source_header(
    text: str, entity_id: str, document_number: str, structure_path: list[str]
) -> dict:
    unit = _role_unit(text, entity_id)
    unit["context_header"] = (
        f"[DOCUMENT] {document_number}\n[STRUCTURE] {' > '.join(structure_path)}"
    )
    return unit


def _source_proof(text: str) -> dict:
    return {"version_content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def _select(plan, packets, candidates, metadata, budget=100):
    units = {
        node["unit_id"]: {
            "unit_type": node["unit_type"],
            "source_entity_type": node["source_entity_type"],
            "source_entity_id": node["source_entity_id"],
            "text_raw": node["text_raw"],
            "content_hash": node["content_hash"],
            "provenance": node["provenance"],
            "temporal": node["temporal"],
            "retrieval_text": f"[UNIT] {node['unit_id']}\n[TEXT] {node['text_raw']}",
        }
        for packet in packets
        for node in packet["evidence_nodes"]
    }
    return select_c1_evidence(
        plan,
        packets,
        candidates,
        metadata,
        units,
        token_budget=budget,
        render_evidence_body=_renderer,
        count_evidence_body_tokens=_counter,
    )


def test_c1_selector_keeps_issue_time_and_full_graph_path():
    plan = {
        "question": "Điều kiện và thủ tục áp dụng ở hai thời điểm?",
        "legal_as_of": None,
        "case_facts": [{"case_fact_id": "f1", "type": "EVENT", "value": "2020-01-01"}],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Điều kiện?",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "LEGAL_STATE",
                "legal_as_of": "2020-01-01",
                "legal_interval": None,
                "case_fact_ids": ["f1"],
            },
            {
                "issue_id": "issue-2",
                "text": "Thủ tục?",
                "evidence_role": "PROCEDURE",
                "required_evidence_roles": ["DIRECT_RULE", "PROCEDURE"],
                "time_basis": "LEGAL_STATE",
                "legal_as_of": "2025-01-01",
                "legal_interval": None,
                "case_fact_ids": [],
            },
        ],
    }
    first = _node(
        "evidence-a",
        "unit-a",
        "version-a",
        role="DIRECT_RULE",
        issue_id="issue-1",
        origin="SEED",
        text="Quy định áp dụng ở ngày thứ nhất.",
    )
    seed = _node(
        "evidence-b",
        "unit-b",
        "version-b",
        role="DIRECT_RULE",
        issue_id="issue-2",
        origin="SEED",
        text="Điều kiện cần đáp ứng.",
    )
    endpoint = _node(
        "evidence-c",
        "unit-c",
        "version-c",
        role="PROCEDURE",
        issue_id="issue-2",
        origin="EXPANSION",
        text="Thủ tục được thực hiện theo quy định.",
    )
    packets = [
        {"issue_id": "issue-1", "status": "READY", "evidence_nodes": [first], "paths": []},
        {
            "issue_id": "issue-2",
            "status": "READY",
            "evidence_nodes": [seed, endpoint],
            "paths": [
                {
                    "path_id": "path-2",
                    "node_refs": [
                        {"entity_type": "PROVISION_VERSION", "entity_id": "version-b"},
                        {"entity_type": "PROVISION_VERSION", "entity_id": "version-c"},
                    ],
                    "steps": [{"edge_id": "edge-2", "edge_type": "IMPLEMENTS"}],
                }
            ],
        },
    ]
    candidates = [
        {"unit_id": "unit-a", "source_entity_id": "version-a", "reranker_score": 0.9},
        {"unit_id": "unit-b", "source_entity_id": "version-b", "reranker_score": 0.8},
        {"unit_id": "unit-c", "source_entity_id": "version-c", "reranker_score": 0.7},
    ]

    result = _select(
        plan,
        packets,
        candidates,
        {
            "unit-a": _metadata("unit-a", "1"),
            "unit-b": _metadata("unit-b", "2"),
            "unit-c": _metadata("unit-c", "3"),
        },
    )

    context = result["generator_context"]
    assert result["status"] == "READY"
    assert context["issues"][0]["legal_as_of"] == "2020-01-01"
    assert context["issues"][1]["legal_as_of"] == "2025-01-01"
    assert context["case_facts"] == [{"fact_id": "f1", "text": "EVENT: 2020-01-01"}]
    assert context["issues"][0]["text"] == "Điều kiện?"
    assert context["issues"][1]["required_evidence_roles"] == ["DIRECT_RULE", "PROCEDURE"]
    assert len(context["evidence_path"]) == 1
    assert context["evidence_path"][0]["issue_ids"] == ["issue-2"]
    assert set(context["evidence_path"][0]["evidence_ids"]) <= {
        row["evidence_id"] for row in context["evidence"]
    }
    assert context["evidence_path"][0]["edge_ids"] == ["edge-2"]
    assert all(row["citation"]["version_id"] for row in context["evidence"])
    assert result["token_count"] == _counter(context["evidence"])


def test_source_role_assignments_use_exact_verified_source_cues_and_seed_only_direct_rule():
    text = (
        "Người lao động được hiểu là người làm việc theo hợp đồng. "
        "Trừ trường hợp pháp luật có quy định khác, hồ sơ gồm đơn và giấy tờ liên quan. "
        "Điều khoản chuyển tiếp tiếp tục được áp dụng."
    )
    unit = _role_unit(text)
    query = {
        "issues": [
            {
                "issue_id": "issue-1",
                "required_evidence_roles": [
                    "DIRECT_RULE",
                    "DEFINITION_SCOPE",
                    "CONDITION_EXCEPTION",
                    "PROCEDURE_BENEFIT",
                    "TRANSITION",
                ],
            }
        ]
    }

    assignments, proofs = build_source_role_assignments(
        query,
        [unit],
        {"issue-1": frozenset({"version-source"})},
        {"version-source": _source_proof(text)},
        {"issue-1": {"version-source"}},
    )

    roles = assignments["issue-1"]["version-source"]
    assert roles == [
        "CONDITION_EXCEPTION",
        "DEFINITION_SCOPE",
        "DIRECT_RULE",
        "PROCEDURE_BENEFIT",
        "TRANSITION",
    ]
    assert sum(row["assignment_basis"] == "FUSED_SEED" for row in proofs["issue-1"]) == 1
    cue_proofs = [row for row in proofs["issue-1"] if row["assignment_basis"] == "SOURCE_CUE"]
    assert {row["roles"][0] for row in cue_proofs} == {
        "CONDITION_EXCEPTION",
        "DEFINITION_SCOPE",
        "PROCEDURE_BENEFIT",
        "TRANSITION",
    }
    assert all(
        text[row["source_span"]["start"] : row["source_span"]["end"]] == row["source_span"]["text"]
        for row in cue_proofs
    )


def test_source_role_assignments_reject_reference_only_cue_and_unverified_content():
    text = "Theo quy định chi tiết tại Điều 12, áp dụng theo hồ sơ của cơ quan."
    unit = _role_unit(text)
    query = {
        "issues": [
            {
                "issue_id": "issue-1",
                "required_evidence_roles": [
                    "DIRECT_RULE",
                    "DETAIL_GUIDANCE",
                    "PROCEDURE_BENEFIT",
                ],
            }
        ]
    }

    assignments, proofs = build_source_role_assignments(
        query,
        [unit],
        {"issue-1": frozenset({"version-source"})},
        {"version-source": _source_proof(text)},
        {"issue-1": {"version-source"}},
    )
    assert assignments["issue-1"] == {"version-source": ["DIRECT_RULE"]}
    assert proofs["issue-1"] == [
        {
            "source_entity_id": "version-source",
            "unit_id": "unit-source",
            "roles": ["DIRECT_RULE"],
            "assignment_basis": "FUSED_SEED",
            "policy_version": "c1_source_role_cues_v4",
            "content_hash": unit["content_hash"],
            "source_span": None,
            "resolved_reference": None,
        }
    ]

    unverified, unverified_proofs = build_source_role_assignments(
        query,
        [unit],
        {"issue-1": frozenset({"version-source"})},
        {"version-source": {"version_content_sha256": "0" * 64}},
        {"issue-1": {"version-source"}},
    )
    assert unverified["issue-1"] == {}
    assert unverified_proofs["issue-1"] == []


def test_fused_seed_direct_rule_is_bound_to_explicit_document_and_provision_path():
    target_text = "Người lao động được giao kết hợp đồng lao động theo quy định tại điểm a khoản 1."
    unrelated_text = "Nghề đào tạo;"
    target = _role_unit_with_source_header(
        target_text,
        "version-law-36",
        "45/2019/QH14",
        ["CHAPTER:III", "SECTION:3", "ARTICLE:36", "CLAUSE:1", "POINT:a"],
    )
    wrong_path = _role_unit_with_source_header(
        unrelated_text,
        "version-law-62",
        "45/2019/QH14",
        ["CHAPTER:III", "SECTION:3", "ARTICLE:62", "CLAUSE:2", "POINT:a"],
    )
    wrong_document = _role_unit_with_source_header(
        target_text,
        "version-other-law-36",
        "145/2020/NĐ-CP",
        ["CHAPTER:III", "SECTION:3", "ARTICLE:36", "CLAUSE:1", "POINT:a"],
    )
    document_ref = {
        "number": "45/2019/QH14",
        "source_span": {"start": 37, "end": 50, "text": "45/2019/QH14"},
    }
    provision_ref = {
        "document_number": "45/2019/QH14",
        "path": ["ARTICLE:36", "CLAUSE:1"],
        "source_span": {"start": 10, "end": 34, "text": "Điều 36 khoản 1"},
    }
    query = {
        "question": "Theo Điều 36 khoản 1 điểm a của Luật 45/2019/QH14?",
        "issues": [
            {
                "issue_id": "issue-1",
                "required_evidence_roles": ["DIRECT_RULE"],
                "explicit_document_refs": [document_ref],
                "explicit_provision_refs": [provision_ref],
            }
        ],
    }
    units = [target, wrong_path, wrong_document]
    proofs = {unit["source_entity_id"]: _source_proof(unit["text_raw"]) for unit in units}

    assignments, role_proofs = build_source_role_assignments(
        query,
        units,
        {"issue-1": frozenset(proofs)},
        proofs,
        {"issue-1": set(proofs)},
    )

    assert assignments["issue-1"] == {"version-law-36": ["DIRECT_RULE"]}
    assert role_proofs["issue-1"] == [
        {
            "source_entity_id": "version-law-36",
            "unit_id": target["unit_id"],
            "roles": ["DIRECT_RULE"],
            "assignment_basis": "FUSED_SEED",
            "policy_version": "c1_source_role_cues_v4",
            "content_hash": target["content_hash"],
            "source_span": None,
            "resolved_reference": {
                "kind": "PROVISION",
                "document_number": "45/2019/QH14",
                "path": ["ARTICLE:36", "CLAUSE:1"],
                "source_span": provision_ref["source_span"],
            },
        }
    ]


@pytest.mark.parametrize(
    ("locked", "expected"),
    [
        # Locator đã khóa: chỉ giữ Điều 36 khoản 1, seed lạc đường dẫn không được thêm.
        (True, ["version-law-36"]),
        # Câu hỏi chưa khóa locator: selector bổ sung seed còn nội dung, nhưng seed
        # có điểm rerank cao nhất vẫn đứng trước dù tốn nhiều token hơn.
        (False, ["version-law-36", "version-law-62"]),
    ],
)
def test_c1_selector_uses_reranker_relevance_before_token_savings_for_equal_role_gain(
    locked, expected
):
    plan = {
        "question": "Theo Điều 36 khoản 1 điểm a của Luật 45/2019/QH14?",
        "legal_as_of": "2026-09-04",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Nội dung tại Điều 36 khoản 1 điểm a?",
                "explicit_provision_refs": [
                    {
                        "document_number": "45/2019/QH14",
                        "path": ["ARTICLE:36", "CLAUSE:1"],
                        "source_span": {"start": 10, "end": 34, "text": "Điều 36 khoản 1"},
                    }
                ]
                if locked
                else [],
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "LEGAL_AS_OF",
                "legal_as_of": "2026-09-04",
                "legal_interval": None,
                "case_fact_ids": [],
            }
        ],
    }
    target_text = (
        "Điều 36 quy định nội dung áp dụng cho người lao động và người sử dụng lao động. "
        "Quyền, nghĩa vụ và điều kiện giao kết hợp đồng được xác định theo đúng khoản 1, "
        "điểm a của điều này, làm rõ phạm vi của quy tắc được hỏi."
    )
    target = _node(
        "evidence-law-36",
        "unit-law-36",
        "version-law-36",
        role="DIRECT_RULE",
        issue_id="issue-1",
        origin="SEED",
        text=target_text,
    )
    short_off_topic = _node(
        "evidence-law-62",
        "unit-law-62",
        "version-law-62",
        role="DIRECT_RULE",
        issue_id="issue-1",
        origin="SEED",
        text="Nghề đào tạo;",
    )
    result = _select(
        plan,
        [
            {
                "issue_id": "issue-1",
                "status": "READY",
                "evidence_nodes": [target, short_off_topic],
                "paths": [],
            }
        ],
        [
            {
                "unit_id": "unit-law-36",
                "source_entity_id": "version-law-36",
                "reranker_score": 3.375,
            },
            {
                "unit_id": "unit-law-62",
                "source_entity_id": "version-law-62",
                "reranker_score": -0.544,
            },
        ],
        {
            "unit-law-36": _law_metadata("unit-law-36", ["ARTICLE:36", "CLAUSE:1", "POINT:a"]),
            "unit-law-62": _law_metadata("unit-law-62", ["ARTICLE:62", "CLAUSE:2", "POINT:a"]),
        },
        budget=4096,
    )

    assert result["status"] == "READY"
    assert [row["source_entity_id"] for row in result["selected_evidence"]] == expected
    assert result["generator_context"]["evidence"][0]["text"] == target_text


def test_interval_role_coverage_requires_the_full_half_open_query_window():
    plan = {
        "question": "Quy định trong toàn giai đoạn?",
        "legal_as_of": None,
        "case_facts": [],
        "issues": [
            {
                "issue_id": "history-1",
                "text": "Quy tắc trong toàn giai đoạn?",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "LEGAL_INTERVAL",
                "legal_as_of": None,
                "legal_interval": {"start": "2020-01-01", "end": "2020-01-10"},
                "case_fact_ids": [],
            }
        ],
    }
    first = _node(
        "history-evidence-a",
        "history-unit-a",
        "history-version-a",
        role="DIRECT_RULE",
        issue_id="history-1",
        origin="SEED",
        text="Quy định giai đoạn đầu.",
        applicable_segments=[
            {
                "issue_id": "history-1",
                "start_inclusive": "2020-01-01",
                "end_exclusive": "2020-01-06",
            }
        ],
    )
    second = _node(
        "history-evidence-b",
        "history-unit-b",
        "history-version-b",
        role="DIRECT_RULE",
        issue_id="history-1",
        origin="SEED",
        text="Quy định giai đoạn sau.",
        applicable_segments=[
            {
                "issue_id": "history-1",
                "start_inclusive": "2020-01-06",
                "end_exclusive": "2020-01-11",
            }
        ],
    )
    packets = [
        {"issue_id": "history-1", "status": "READY", "evidence_nodes": [first, second], "paths": []}
    ]
    candidates = [
        {
            "unit_id": "history-unit-a",
            "source_entity_id": "history-version-a",
            "reranker_score": 0.9,
        },
        {
            "unit_id": "history-unit-b",
            "source_entity_id": "history-version-b",
            "reranker_score": 0.8,
        },
    ]
    metadata = {
        "history-unit-a": _metadata("history-unit-a", "1"),
        "history-unit-b": _metadata("history-unit-b", "2"),
    }

    complete = _select(plan, packets, candidates, metadata)
    assert complete["status"] == "READY"
    assert complete["missing_issue_roles"] == []
    assert all(row.get("applicable_segments") for row in complete["generator_context"]["evidence"])

    second["applicable_segments"] = [
        {
            "issue_id": "history-1",
            "start_inclusive": "2020-01-07",
            "end_exclusive": "2020-01-11",
        }
    ]
    incomplete = _select(plan, packets, candidates, metadata)
    assert incomplete["status"] == "INSUFFICIENT_EVIDENCE"
    assert incomplete["reason_code"] == "HISTORY_COVERAGE_GAP"
    gap = next(
        row for row in incomplete["diagnostics"] if row["reason_code"] == "HISTORY_COVERAGE_GAP"
    )
    assert gap["missing_segments"] == [
        {"start_inclusive": "2020-01-06", "end_exclusive": "2020-01-07"}
    ]


def test_c1_selector_never_selects_half_a_required_path_over_budget():
    plan = {
        "question": "Thủ tục?",
        "legal_as_of": "2025-01-01",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Thủ tục?",
                "evidence_role": "PROCEDURE",
                "required_evidence_roles": ["DIRECT_RULE", "PROCEDURE"],
                "time_basis": "LEGAL_STATE",
                "legal_as_of": "2025-01-01",
                "legal_interval": None,
                "case_fact_ids": [],
            }
        ],
    }
    seed = _node(
        "evidence-seed",
        "unit-seed",
        "version-seed",
        role="DIRECT_RULE",
        issue_id="issue-1",
        origin="SEED",
        text="seed proof",
    )
    endpoint = _node(
        "evidence-endpoint",
        "unit-endpoint",
        "version-endpoint",
        role="PROCEDURE",
        issue_id="issue-1",
        origin="EXPANSION",
        text="expanded procedure proof",
    )
    packet = {
        "issue_id": "issue-1",
        "status": "READY",
        "evidence_nodes": [seed, endpoint],
        "paths": [
            {
                "path_id": "path-1",
                "node_refs": [
                    {"entity_type": "PROVISION_VERSION", "entity_id": "version-seed"},
                    {"entity_type": "PROVISION_VERSION", "entity_id": "version-endpoint"},
                ],
                "steps": [{"edge_id": "edge-1", "edge_type": "IMPLEMENTS"}],
            }
        ],
    }
    candidates = [
        {"unit_id": "unit-seed", "source_entity_id": "version-seed", "reranker_score": 0.9},
        {
            "unit_id": "unit-endpoint",
            "source_entity_id": "version-endpoint",
            "reranker_score": 1.0,
        },
    ]
    metadata = {
        "unit-seed": _metadata("unit-seed", "1"),
        "unit-endpoint": _metadata("unit-endpoint", "2"),
    }

    result = _select(
        plan,
        [packet],
        candidates,
        metadata,
        budget=_counter([{"evidence_id": "E1", "text": "seed proof"}]),
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "CONTEXT_SELECTION_INCOMPLETE"
    assert result["missing_issue_roles"] == [("issue-1", "PROCEDURE")]
    assert result["generator_context"]["evidence_path"] == []
    assert [row["text"] for row in result["generator_context"]["evidence"]] == ["seed proof"]


def test_c1_selector_rejects_path_without_every_provision_endpoint():
    plan = {
        "question": "Thủ tục?",
        "issues": [
            {
                "issue_id": "issue-1",
                "evidence_role": "PROCEDURE",
                "required_evidence_roles": ["PROCEDURE"],
            }
        ],
    }
    seed = _node(
        "evidence-seed",
        "unit-seed",
        "version-seed",
        role="PROCEDURE",
        issue_id="issue-1",
        origin="SEED",
        text="proof",
    )
    packet = {
        "issue_id": "issue-1",
        "status": "READY",
        "evidence_nodes": [seed],
        "paths": [
            {
                "path_id": "path-1",
                "node_refs": [
                    {"entity_type": "PROVISION_VERSION", "entity_id": "version-seed"},
                    {"entity_type": "PROVISION_VERSION", "entity_id": "missing-version"},
                ],
                "steps": [{"edge_id": "edge-1", "edge_type": "IMPLEMENTS"}],
            }
        ],
    }

    with pytest.raises(C1EvidenceError, match="thiếu evidence"):
        _select(
            plan,
            [packet],
            [{"unit_id": "unit-seed", "source_entity_id": "version-seed", "reranker_score": 1.0}],
            {"unit-seed": _metadata("unit-seed", "1")},
        )
