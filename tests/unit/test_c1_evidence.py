from __future__ import annotations

import hashlib
from itertools import combinations

import pytest

from labor_law_rag.generation.support import project_support
from labor_law_rag.retrieval.c1_evidence import (
    C1EvidenceError,
    build_source_role_assignments,
    select_c1_evidence,
)
from labor_law_rag.retrieval.query_compiler import compile_query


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


def _select(plan, packets, candidates, metadata, budget=100, **options):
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
        render_evidence_body=options.pop("render_evidence_body", _renderer),
        count_evidence_body_tokens=options.pop("count_evidence_body_tokens", _counter),
        **options,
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
            "policy_version": "c1_source_role_cues_v2",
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
            "policy_version": "c1_source_role_cues_v2",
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


def test_c1_selector_uses_reranker_relevance_before_token_savings_for_equal_role_gain():
    plan = {
        "question": "Theo Điều 36 khoản 1 điểm a của Luật 45/2019/QH14?",
        "legal_as_of": "2026-09-04",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Nội dung tại Điều 36 khoản 1 điểm a?",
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
            "unit-law-36": _metadata("unit-law-36", "36"),
            "unit-law-62": _metadata("unit-law-62", "62"),
        },
        budget=4096,
    )

    assert result["status"] == "READY"
    assert [row["source_entity_id"] for row in result["selected_evidence"]] == ["version-law-36"]
    assert [row["text"] for row in result["generator_context"]["evidence"]] == [target_text]


@pytest.mark.parametrize("history", [False, True])
@pytest.mark.parametrize("budget", [100, 2])
def test_selection_covers_each_explicit_provision_target(history, budget):
    plan = {
        "question": "Điều 10 và Điều 20 quy định gì?",
        "legal_as_of": None if history else "2024-01-01",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Điều 10 và Điều 20 quy định gì?",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "LEGAL_INTERVAL" if history else "LEGAL_AS_OF",
                "legal_as_of": None if history else "2024-01-01",
                "legal_interval": {"start": "2024-01-01", "end": "2024-01-10"} if history else None,
                "case_fact_ids": [],
                "explicit_provision_refs": [
                    {"document_number": "45/2013/NĐ-CP", "path": [f"ARTICLE:{article}"]}
                    for article in (10, 20)
                ],
            }
        ],
    }
    nodes, metadata, candidates = [], {}, []
    for article in (30, 10, 20):
        unit_id = f"unit-{article}"
        nodes.append(
            _node(
                f"evidence-{article}",
                unit_id,
                f"version-{article}",
                role="DIRECT_RULE",
                issue_id="issue-1",
                origin="SEED",
                text="Synthetic rule.",
                applicable_segments=[
                    {
                        "issue_id": "issue-1",
                        "start_inclusive": "2024-01-01",
                        "end_exclusive": "2024-01-11",
                    }
                ]
                if history
                else None,
            )
        )
        metadata[unit_id] = _metadata(unit_id, "1")
        metadata[unit_id]["structure"]["path"] = ["CHAPTER:I", f"ARTICLE:{article}", "CLAUSE:1"]
        candidates.append(
            {
                "unit_id": unit_id,
                "source_entity_id": f"version-{article}",
                "reranker_score": float(article),
            }
        )
    packets = [{"issue_id": "issue-1", "status": "READY", "evidence_nodes": nodes, "paths": []}]
    value = _select(
        plan,
        packets,
        candidates,
        metadata,
        budget=budget,
        count_evidence_body_tokens=lambda rows: len(rows) * 2,
    )
    if budget == 100:
        assert value["status"] == "READY"
        assert {r["source_entity_id"] for r in value["selected_evidence"]} == {
            "version-10",
            "version-20",
        }
        assert value["missing_issue_roles"] == []
        projected = project_support(value["generator_context"], plan)
        assert {r["target"]["version_id"] for r in projected["answer_requirements"]} == {
            "version-10",
            "version-20",
        }
        if history:
            nodes[-1]["applicable_segments"][0]["end_exclusive"] = "2024-01-06"
            gap = _select(plan, packets, candidates, metadata, budget=budget)
            assert gap["status"] == "INSUFFICIENT_EVIDENCE"
            assert gap["reason_code"] == "HISTORY_COVERAGE_GAP"
            assert gap["missing_issue_roles"] == [("issue-1", "DIRECT_RULE")]
            assert gap["diagnostics"][-1]["missing_segments"] == [
                {"start_inclusive": "2024-01-06", "end_exclusive": "2024-01-11"}
            ]
    else:
        assert value["status"] == "INSUFFICIENT_EVIDENCE"
        assert value["reason_code"] == "MANDATORY_PROOF_OVER_BUDGET"
        assert value["missing_issue_roles"] == [("issue-1", "DIRECT_RULE")]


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
    assert result["reason_code"] == "MANDATORY_PROOF_OVER_BUDGET"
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


def test_selector_recovers_feasible_alternative_after_greedy_budget_dead_end():
    plan = {
        "question": "Synthetic rule and exception?",
        "legal_as_of": "2024-01-01",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Synthetic rule and exception?",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE", "CONDITION_EXCEPTION"],
                "time_basis": "LEGAL_AS_OF:2024-01-01",
                "legal_as_of": "2024-01-01",
                "legal_interval": None,
                "case_fact_ids": [],
            }
        ],
    }
    specs = [
        ("A", "DIRECT_RULE", 8, 0.99),
        ("B", "DIRECT_RULE", 4, 0.8),
        ("C", "CONDITION_EXCEPTION", 4, 0.7),
    ]
    nodes = [
        _node(
            f"e-{name}",
            f"u-{name}",
            f"v-{name}",
            role=role,
            issue_id="issue-1",
            origin="SEED",
            text=" ".join([name] * size),
        )
        for name, role, size, _ in specs
    ]
    candidates = [
        {"unit_id": f"u-{name}", "source_entity_id": f"v-{name}", "reranker_score": score}
        for name, _, _, score in specs
    ]
    metadata = {f"u-{name}": _metadata(f"u-{name}", name) for name, *_ in specs}
    packet = {"issue_id": "issue-1", "status": "READY", "evidence_nodes": nodes, "paths": []}
    alternative = _select(
        plan, [{**packet, "evidence_nodes": nodes[1:]}], candidates[1:], metadata, budget=10
    )
    assert alternative["status"] == "READY"
    assert alternative["token_count"] == 10  # Includes each [E#] and delimiter.
    result = _select(plan, [packet], candidates, metadata, budget=10)
    assert result["status"] == "READY"
    assert result["token_count"] == 10
    assert {row["source_entity_id"] for row in result["selected_evidence"]} == {"v-B", "v-C"}


def _search_fixture(specs, roles=("DIRECT_RULE", "CONDITION_EXCEPTION")):
    plan = {
        "question": "Synthetic rule and exception?",
        "legal_as_of": "2024-01-01",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Synthetic rule and exception?",
                "evidence_role": roles[0],
                "required_evidence_roles": list(roles),
                "time_basis": "LEGAL_AS_OF:2024-01-01",
                "legal_as_of": "2024-01-01",
                "legal_interval": None,
                "case_fact_ids": [],
            }
        ],
    }
    nodes = [
        _node(
            f"e-{name}",
            f"u-{name}",
            f"v-{name}",
            role=role,
            issue_id="issue-1",
            origin="SEED",
            text=" ".join([name] * size),
        )
        for name, role, size, _ in specs
    ]
    candidates = [
        {"unit_id": f"u-{name}", "source_entity_id": f"v-{name}", "reranker_score": score}
        for name, _, _, score in specs
    ]
    metadata = {f"u-{name}": _metadata(f"u-{name}", name) for name, *_ in specs}
    packets = [{"issue_id": "issue-1", "status": "READY", "evidence_nodes": nodes, "paths": []}]
    return plan, packets, candidates, metadata


@pytest.mark.parametrize(
    "question",
    ["Điều 1 và khoản 2 Điều 1 quy định gì?", "Điều 1 và Điều 1 quy định gì?"],
)
def test_selector_deduplicates_references_resolving_to_same_target(question):
    _, packets, candidates, metadata = _search_fixture(
        [("A", "DIRECT_RULE", 2, 1)], roles=("DIRECT_RULE",)
    )
    plan = compile_query(question, legal_as_of="2024-01-01")
    assert len(plan["issues"][0]["explicit_provision_refs"]) == 2
    metadata["u-A"]["structure"]["path"] = ["ARTICLE:1", "CLAUSE:2"]
    value = _select(plan, packets, candidates, metadata)
    assert value["status"] == "READY"
    requirements = value["generator_context"]["answer_requirements"]
    assert len(requirements) == 1
    assert requirements[0]["target"]["provision_path"] == ["ARTICLE:1", "CLAUSE:2"]


@pytest.mark.parametrize("budget", [1, 3, 5, 7, 9, 10, 12, 16, 18, 20, 24, 30, 40])
@pytest.mark.parametrize("cost_mode", ["words", "characters"])
def test_bounded_selector_matches_independent_exhaustive_oracle(budget, cost_mode):
    from labor_law_rag.generation.context import count_evidence_body_tokens, render_evidence_body

    fixture = _search_fixture(
        [
            ("A", "DIRECT_RULE", 8, 0.99),
            ("B", "DIRECT_RULE", 2, 0.8),
            ("C", "CONDITION_EXCEPTION", 3, 0.7),
            ("D", "CONDITION_EXCEPTION", 1, -0.3),
        ]
    )
    plan, packets, candidates, metadata = fixture
    nodes = packets[0]["evidence_nodes"]

    class Tokenizer:
        def encode(self, text, add_special_tokens=False):
            return list(range(len(text.split()) if cost_mode == "words" else len(text)))

    counter = lambda rows: count_evidence_body_tokens(rows, Tokenizer())
    feasible_sets = []
    for size in range(1, len(nodes) + 1):
        for subset in combinations(nodes, size):
            roles = {role for node in subset for role in node["roles"]}
            if not {"DIRECT_RULE", "CONDITION_EXCEPTION"} <= roles:
                continue
            ordered = sorted(
                subset,
                key=lambda node: (
                    -next(
                        row["reranker_score"]
                        for row in candidates
                        if row["unit_id"] == node["unit_id"]
                    ),
                    node["source_entity_id"],
                ),
            )
            rows = [
                {"evidence_id": f"E{i}", "text": node["text_raw"]}
                for i, node in enumerate(ordered, 1)
            ]
            if counter(rows) <= budget:
                feasible_sets.append({node["source_entity_id"] for node in subset})
    options = {"render_evidence_body": render_evidence_body, "count_evidence_body_tokens": counter}
    result = _select(*fixture, budget=budget, **options)
    assert (result["status"] == "READY") == bool(feasible_sets)
    if feasible_sets:
        assert {row["source_entity_id"] for row in result["selected_evidence"]} in feasible_sets
    else:
        assert result["reason_code"] == "MANDATORY_PROOF_OVER_BUDGET"
        assert result["search_trace"]["proof_basis"]
    reversed_result = _select(
        plan,
        [{**packets[0], "evidence_nodes": list(reversed(nodes))}],
        list(reversed(candidates)),
        metadata,
        budget=budget,
        **options,
    )
    assert result["generator_context"] == reversed_result["generator_context"]
    assert result["search_trace"] == reversed_result["search_trace"]


@pytest.mark.parametrize("limited_field", ["max_search_states", "max_token_evaluations"])
def test_selector_limits_and_cached_counts_on_one_hundred_admitted_candidates(limited_field):
    from labor_law_rag.retrieval.c1_evidence import DEFAULT_SELECTOR_CONFIG

    fixture = _search_fixture(
        [
            (f"A{i:03}", "DIRECT_RULE" if i < 50 else "CONDITION_EXCEPTION", 8, 1 - i / 100)
            for i in range(100)
        ]
    )
    calls = []

    def counter(rows):
        calls.append(_renderer(rows))
        return _counter(rows)

    config = {**DEFAULT_SELECTOR_CONFIG, limited_field: 8}
    result = _select(
        *fixture, budget=10, selector_config=config, count_evidence_body_tokens=counter
    )
    assert result["reason_code"] == "SELECTION_SEARCH_EXHAUSTED"
    assert result["search_trace"]["stop_reason"] == limited_field.upper()
    assert result["search_trace"]["proof_basis"] is None
    assert result["search_trace"]["search_states"] <= config["max_search_states"]
    assert result["search_trace"]["token_evaluations"] == len(calls)
    assert len(calls) <= config["max_token_evaluations"]
    assert len(calls) == len(set(calls))
    assert result["token_count"] <= 10


def test_selector_keeps_feasible_incumbent_at_the_exact_limit():
    from labor_law_rag.retrieval.c1_evidence import DEFAULT_SELECTOR_CONFIG

    fixture = _search_fixture([("A", "DIRECT_RULE", 2, 1)], roles=("DIRECT_RULE",))
    config = {**DEFAULT_SELECTOR_CONFIG, "max_search_states": 2, "max_token_evaluations": 2}
    result = _select(*fixture, budget=3, selector_config=config)
    assert result["status"] == "READY"
    assert result["search_trace"]["token_evaluations"] == 2


def test_default_limits_stop_fallback_on_one_hundred_admitted_candidates():
    fixture = _search_fixture(
        [
            (f"A{i:03}", "DIRECT_RULE" if i < 50 else "CONDITION_EXCEPTION", 8, 1 - i / 100)
            for i in range(100)
        ]
    )
    result = _select(*fixture, budget=10)
    assert result["reason_code"] == "SELECTION_SEARCH_EXHAUSTED"
    assert result["search_trace"]["fallback_used"] is True
    assert result["search_trace"]["search_states"] == 4096
    assert result["search_trace"]["token_evaluations"] <= 4096


def test_search_does_not_prune_over_budget_subsets_with_nonmonotone_tokenizer():
    fixture = _search_fixture(
        [
            ("A", "DIRECT_RULE", 2, 1),
            ("B", "CONDITION_EXCEPTION", 2, 0.9),
            ("C", "DEFINITION_SCOPE", 2, 0.8),
        ]
    )

    def counter(rows):
        return 0 if not rows else 1 if len(rows) == 3 else 20

    result = _select(*fixture, budget=1, count_evidence_body_tokens=counter)
    assert result["status"] == "READY"
    assert len(result["selected_evidence"]) == 3
    assert result["search_trace"]["pruning"]["token_cost"] == 0


def test_unreachable_expansion_role_is_not_counted_as_available_atom_coverage():
    fixture = _search_fixture(
        [
            ("A", "DIRECT_RULE", 8, 1),
            ("B", "CONDITION_EXCEPTION", 2, 0.8),
        ]
    )
    fixture[1][0]["evidence_nodes"][1]["origin"] = "EXPANSION"
    result = _select(*fixture, budget=1)
    assert result["reason_code"] == "MISSING_REQUIRED_EVIDENCE_ROLE"
    assert result["search_trace"]["pool_missing_issue_roles"] == [
        ("issue-1", "CONDITION_EXCEPTION")
    ]
    assert any(row["reason_code"] == "NO_USABLE_ATOM" for row in result["atom_exclusions"])


def test_selector_reports_source_gate_when_no_atom_has_citation():
    fixture = _search_fixture([("A", "DIRECT_RULE", 2, 1)], roles=("DIRECT_RULE",))
    fixture[3]["u-A"]["document"].pop("number")
    result = _select(*fixture)
    assert result["reason_code"] == "MISSING_SOURCE_CITATION"


def test_replacement_keeps_every_endpoint_of_required_path():
    fixture = _search_fixture(
        [
            ("A", "DIRECT_RULE", 8, 0.99),
            ("B", "DIRECT_RULE", 4, 0.8),
            ("C", "CONDITION_EXCEPTION", 3, 0.7),
            ("D", "DEFINITION_SCOPE", 3, 0.6),
        ]
    )
    packet = fixture[1][0]
    for node in packet["evidence_nodes"][2:]:
        node["origin"] = "EXPANSION"
    packet["paths"] = [
        {
            "path_id": "required-path",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": f"v-{name}"}
                for name in ("C", "D")
            ],
            "steps": [{"edge_id": "edge-cd", "edge_type": "IMPLEMENTS"}],
        }
    ]
    result = _select(*fixture, budget=13)
    assert result["status"] == "READY"
    assert result["search_trace"]["stop_reason"] == "REPLACEMENT_FEASIBLE"
    assert {node["source_entity_id"] for node in result["selected_evidence"]} == {
        "v-B",
        "v-C",
        "v-D",
    }
    assert result["generator_context"]["evidence_path"][0]["evidence_ids"] == ["E2", "E3"]
    assert result["selected_paths"][0]["path"] == packet["paths"][0]


def test_replacement_preserves_history_segments_and_reports_pool_gap():
    fixture = _search_fixture(
        [
            ("A", "DIRECT_RULE", 8, 0.99),
            ("B", "DIRECT_RULE", 4, 0.8),
            ("C", "DIRECT_RULE", 4, 0.7),
        ],
        roles=("DIRECT_RULE",),
    )
    issue = fixture[0]["issues"][0]
    issue.update(
        legal_as_of=None,
        time_basis="LEGAL_INTERVAL",
        legal_interval={"start": "2024-01-01", "end": "2024-01-10"},
    )
    fixture[0]["legal_as_of"] = None
    for node, start, end in zip(
        fixture[1][0]["evidence_nodes"],
        ["2024-01-01", "2024-01-01", "2024-01-06"],
        ["2024-01-06", "2024-01-06", "2024-01-11"],
    ):
        node["applicable_segments"] = [
            {
                "issue_id": "issue-1",
                "start_inclusive": start,
                "end_exclusive": end,
            }
        ]
    result = _select(*fixture, budget=10)
    assert result["status"] == "READY"
    assert {node["source_entity_id"] for node in result["selected_evidence"]} == {"v-B", "v-C"}
    assert [row["applicable_segments"][0] for row in result["generator_context"]["evidence"]] == [
        node["applicable_segments"][0] for node in fixture[1][0]["evidence_nodes"][1:]
    ]
    fixture[1][0]["evidence_nodes"][2]["applicable_segments"][0]["start_inclusive"] = "2024-01-07"
    gap = _select(*fixture, budget=1)
    assert gap["reason_code"] == "HISTORY_COVERAGE_GAP"
    assert gap["search_trace"]["pool_missing_issue_roles"] == [("issue-1", "DIRECT_RULE")]


def test_same_source_in_two_issues_is_rendered_and_counted_twice():
    import copy

    fixture = _search_fixture([("A", "DIRECT_RULE", 2, 1)], roles=("DIRECT_RULE",))
    plan, packets, _, _ = fixture
    second_issue = {**plan["issues"][0], "issue_id": "issue-2"}
    plan["issues"].append(second_issue)
    second_node = copy.deepcopy(packets[0]["evidence_nodes"][0])
    second_node["issue_ids"] = ["issue-2"]
    packets.append(
        {"issue_id": "issue-2", "status": "READY", "evidence_nodes": [second_node], "paths": []}
    )
    result = _select(*fixture, budget=6)
    assert result["status"] == "READY"
    assert result["token_count"] == 6
    assert [row["issue_ids"] for row in result["generator_context"]["evidence"]] == [
        ["issue-1"],
        ["issue-2"],
    ]
    too_small = _select(*fixture, budget=3)
    assert too_small["reason_code"] == "MANDATORY_PROOF_OVER_BUDGET"


def test_overlapping_path_atoms_are_counted_using_the_combined_projection():
    fixture = _search_fixture(
        [
            ("A", "DIRECT_RULE", 2, 1),
            ("B", "CONDITION_EXCEPTION", 2, 0.9),
            ("C", "PROCEDURE_BENEFIT", 2, 0.8),
        ],
        roles=("DIRECT_RULE", "CONDITION_EXCEPTION", "PROCEDURE_BENEFIT"),
    )
    packet = fixture[1][0]
    for node in packet["evidence_nodes"][1:]:
        node["origin"] = "EXPANSION"
    packet["paths"] = [
        {
            "path_id": f"path-A{endpoint}",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": f"v-{name}"}
                for name in ("A", endpoint)
            ],
            "steps": [{"edge_id": f"edge-A{endpoint}", "edge_type": "IMPLEMENTS"}],
        }
        for endpoint in ("B", "C")
    ]
    result = _select(*fixture, budget=9)
    assert result["status"] == "READY"
    assert result["token_count"] == 9  # Two 6-token paths overlap on the same issue/source.
    assert len(result["selected_paths"]) == 2
    assert len(result["generator_context"]["evidence"]) == 3


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_search_states", 0),
        ("max_token_evaluations", True),
        ("max_search_states", 4097),
        ("selector_policy_version", "unknown"),
    ],
)
def test_selector_rejects_unbound_or_invalid_search_config(field, value):
    from labor_law_rag.retrieval.c1_evidence import DEFAULT_SELECTOR_CONFIG

    fixture = _search_fixture([("A", "DIRECT_RULE", 2, 1)], roles=("DIRECT_RULE",))
    with pytest.raises(C1EvidenceError):
        _select(*fixture, selector_config={**DEFAULT_SELECTOR_CONFIG, field: value})
