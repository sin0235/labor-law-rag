import inspect
import json
from pathlib import Path

import pytest

from labor_law_rag.temporal.review_resolution import (
    ResolutionBundle,
    ReviewResolutionError,
    apply_owned_resolutions,
)
from labor_law_rag.temporal.transitions import (
    _assembled_direct_content,
    _is_no_content_change,
    _predecessor_effectivity_status,
    _replacement_content,
    _supports_multi_clause_replacement,
    _unique_child_replacement,
    build_transition_candidates,
)


def test_transition_stage_accepts_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(build_transition_candidates).parameters


def test_same_date_end_selection_never_picks_new_version_or_incomplete_repeal():
    from labor_law_rag.temporal.transitions import _same_date_old_version_ending

    ending = {
        "provision_id": "p",
        "effective_date": "2009-07-10",
        "action_type": "REPEAL",
        "content_status": "REPEAL_END_ONLY",
        "target_resolution_status": "EXACT_UNIQUE",
        "reference_scope_complete": True,
        "successor_version_id": None,
    }
    other = ending | {"action_type": "AMEND", "content_status": "NO_FULL_REPLACEMENT_QUOTE"}
    assert _same_date_old_version_ending([other, ending]) is ending
    assert _same_date_old_version_ending([ending, ending.copy()]) is None
    assert (
        _same_date_old_version_ending([other, ending | {"reference_scope_complete": False}]) is None
    )
    assert _same_date_old_version_ending([other, ending | {"effective_date": "2010-01-01"}]) is None


@pytest.mark.parametrize(
    "mutation", [None, "same_date", "unknown_date", "partial_scope", "another_action"]
)
def test_added_provision_can_chain_only_one_later_verified_document_ending(mutation):
    from labor_law_rag.temporal.transitions import (
        _addition_document_ending,
        _addition_lifecycle_blockers,
    )

    addition = {
        "target_document_id": "d",
        "structure_key": ["ARTICLE:7", "CLAUSE:2", "POINT:c"],
        "source_action_candidate_id": "add",
        "effective_date": "2015-11-25",
    }
    ending = {
        "target_document_id": "d",
        "source_action_candidate_id": "end",
        "action_type": "REPEAL",
        "document_scope_operation": "REPEAL",
        "target_scope_kind": "DOCUMENT",
        "resolution_status": "EXACT_DOCUMENT_SCOPE",
        "reference_scope_complete": True,
        "scope_node_candidate_ids": ["n"],
        "parsed_references": [],
    }
    dates = {("end", "d"): "2020-04-15"}
    if mutation == "same_date":
        dates[("end", "d")] = addition["effective_date"]
    if mutation == "unknown_date":
        dates = {}
    if mutation == "partial_scope":
        ending["reference_scope_complete"] = False
    targets = [ending]
    if mutation == "another_action":
        targets.append(ending | {"source_action_candidate_id": "other"})
    blockers = _addition_lifecycle_blockers(addition, targets, dates)
    assert (_addition_document_ending(addition, blockers, targets) is not None) == (
        mutation is None
    )


@pytest.mark.parametrize(
    ("case_type", "owner", "case_id", "row", "fields"),
    [
        (
            "TRANSITION_CHAIN",
            "transitions",
            "TRANSITION_CHAIN:transition-1",
            {"transition_candidate_id": "transition-1", "chain_status": "BLOCKED"},
            ("transition_candidate_id",),
        ),
        (
            "TRANSITION_PROMOTION",
            "promotion",
            "TRANSITION_PROMOTION:transition-1",
            {
                "transition_candidate_id": "transition-1",
                "legal_transition_decision": "NEEDS_REVIEW",
            },
            ("transition_candidate_id",),
        ),
        (
            "DOMAIN_TRANSITION",
            "domain_scope",
            "DOMAIN_TRANSITION:action-1:target-1:0",
            {"action_id": "action-1", "domain_decision": "UNRESOLVED_NO_SOURCE_PATH"},
            ("action_id",),
        ),
        (
            "DOMAIN_SCOPE",
            "domain_scope",
            "DOMAIN_SCOPE:provision-1",
            {"provision_id": "provision-1", "domain_decision": "UNKNOWN"},
            ("provision_id",),
        ),
    ],
)
def test_stage_resolution_is_terminal_and_fail_closed(case_type, owner, case_id, row, fields):
    decision = (
        "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED"
        if case_type == "DOMAIN_TRANSITION"
        else ("OUT_OF_SCOPE" if case_type == "DOMAIN_SCOPE" else "REVIEWED_OUT")
    )
    resolution = ResolutionBundle(
        Path("review_resolution.jsonl"),
        "a" * 64,
        (
            {
                "review_case_id": case_id,
                "case_type": case_type,
                "case_checksum": "b" * 64,
                "final_decision": decision,
                "decision_basis": "Không đủ bằng chứng cấu trúc.",
                "decided_at": "2026-09-25T10:00:00+00:00",
                "reviewers": ["Trần Phúc Toàn"],
                "requires_upstream_validation": True,
            },
        ),
    )
    apply_owned_resolutions([row], resolution, owner, case_fields={case_type: fields})
    assert row["final_decision"] == decision
    assert row["normative_graph_eligible"] is False


def test_positive_stage_resolution_rejects_missing_structured_candidate():
    resolution = ResolutionBundle(
        Path("review_resolution.jsonl"),
        "a" * 64,
        (
            {
                "review_case_id": "TRANSITION_CHAIN:transition-1",
                "case_type": "TRANSITION_CHAIN",
                "case_checksum": "b" * 64,
                "final_decision": "VERIFIED",
                "decision_basis": "Reviewer đồng ý.",
                "decided_at": "2026-09-25T10:00:00+00:00",
                "reviewers": ["Trần Phúc Toàn"],
                "requires_upstream_validation": True,
            },
        ),
    )
    with pytest.raises(ReviewResolutionError, match="STRUCTURED_PAYLOAD_REQUIRED"):
        apply_owned_resolutions(
            [{"transition_candidate_id": "transition-1", "chain_status": "BLOCKED"}],
            resolution,
            "transitions",
            case_fields={"TRANSITION_CHAIN": ("transition_candidate_id",)},
            positive_predicates={
                "TRANSITION_CHAIN": lambda item: str(item.get("chain_status", "")).startswith(
                    "CHAIN_"
                )
            },
        )


@pytest.mark.parametrize("action_type", ["AMEND", "REPEAL"])
@pytest.mark.parametrize("start_state", ["KNOWN", "UNKNOWN"])
def test_multi_provision_chain_keeps_temporal_and_normative_guards(
    tmp_path, monkeypatch, action_type, start_state
):
    from labor_law_rag.temporal import transitions
    from labor_law_rag.temporal.reconstruct import _provision_id

    # Cô lập bước tạo candidate; gate và adjudication được kiểm tra ở suite riêng.
    monkeypatch.setattr(
        transitions,
        "reconciliation_gate",
        lambda *args: {
            "snapshot_cutoff": "2026-09-04",
            "catalog_sha256": "test",
            "output_sha256": {},
        },
    )
    monkeypatch.setattr(
        transitions,
        "_load_adjudicated_candidates",
        lambda path: (
            [],
            [({"subject_id": "action", "asserting_node_candidate_id": "source"}, {})],
        ),
    )
    node_ids = ["target-1", "target-2"]
    provision_ids = [_provision_id(node_id) for node_id in node_ids]
    source = {
        "node_candidate_id": "source",
        "parent_node_candidate_id": None,
        "direct_content": "Sửa đổi khoản 1 và khoản 2 Điều 8 như sau: “1. Nội dung một.",
        "artifact_id": "artifact",
        "source_locator": "source",
        "source_content_sha256": "hash",
    }
    payloads = {
        "structure_candidates.jsonl": [
            source,
            {
                "node_candidate_id": "child",
                "parent_node_candidate_id": "source",
                "node_order": 1,
                "direct_content": "2. Nội dung hai.”",
                "artifact_id": "artifact",
                "source_locator": "child",
                "source_content_sha256": "child-hash",
            },
        ],
        "action_provision_targets.jsonl": [
            {
                "source_action_candidate_id": "action",
                "target_document_id": "target",
                "source_adjudication_id": "review",
                "action_type": action_type,
                "resolution_status": "EXACT_UNIQUE",
                "candidate_provision_ids": provision_ids,
                "parsed_references": [
                    {
                        "structure_key": ["ARTICLE:8", f"CLAUSE:{i}"],
                        "source_node_candidate_ids": [node_id],
                    }
                    for i, node_id in enumerate(node_ids, 1)
                ],
                "artifact_id": "artifact",
                "artifact_locator": "source",
            }
        ],
        "legislative_actions.jsonl": [
            {
                "source_action_candidate_id": "action",
                "target_entity_id": "target",
                "action_id": "action-id",
                "effective_date": "2025-01-01",
            }
        ],
        "provision_versions.jsonl": [
            {"provision_id": p, "version_id": f"v{i}"} for i, p in enumerate(provision_ids)
        ],
        "effectivity_intervals.jsonl": [
            {"version_id": f"v{i}", "start_bound_state": start_state, "valid_from": "2020-01-01"}
            for i in range(2)
        ],
    }
    for filename, rows in payloads.items():
        (tmp_path / filename).write_text("".join(json.dumps(r) + "\n" for r in rows))
    output = tmp_path / "output"
    transitions.build_transition_candidates(
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        output,
    )
    events = [
        json.loads(line)
        for line in (output / "provision_transition_candidates.jsonl").read_text().splitlines()
    ]
    expected = "CHAIN_READY_REPLACEMENT" if action_type == "AMEND" else "CHAIN_READY_REPEAL"
    if start_state == "UNKNOWN":
        expected = "BLOCKED_BASE_INTERVAL_NOT_KNOWN"
    assert len(events) == 2
    assert {r["chain_status"] for r in events} == {expected}
    assert all(
        "normative_gold_eligible" not in r and not r["normative_transition_eligible"]
        for r in events
    )
    successors = [
        json.loads(line)
        for line in (output / "successor_version_candidates.jsonl").read_text().splitlines()
    ]
    assert {r["text_normalized"] for r in successors} == (
        {"Nội dung một.", "Nội dung hai."} if action_type == "AMEND" else set()
    )
    nodes = {n["node_candidate_id"]: n for n in payloads["structure_candidates.jsonl"]}
    for successor in successors:
        for evidence in successor["evidence"]:
            node = nodes[evidence["source_node_candidate_id"]]
            assert (
                0
                <= evidence["replacement_span_start"]
                < evidence["replacement_span_end"]
                <= len(node["direct_content"])
            )
            assert evidence["artifact_locator"] == node["source_locator"]
            assert evidence["source_content_sha256"] == node["source_content_sha256"]
    if action_type == "AMEND":
        assert any(
            e["source_node_candidate_id"] == "child" for r in successors for e in r["evidence"]
        )


def test_colon_replacement_preserves_exact_content_and_rejects_incomplete_quote():
    source = "Sửa đổi khoản 2 Điều 16: “2. Nội dung mới.”"
    result = _replacement_content(source, ["ARTICLE:16", "CLAUSE:2"])
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == "Nội dung mới."
    assert _replacement_content(source[:-1], ["ARTICLE:16", "CLAUSE:2"])["status"] == (
        "NO_FULL_REPLACEMENT_QUOTE"
    )
    assert (
        _replacement_content(source + "; Ghi chú: “2. Nội dung khác.”", ["ARTICLE:16", "CLAUSE:2"])[
            "status"
        ]
        == "NO_FULL_REPLACEMENT_QUOTE"
    )
    unlabelled = "Sửa đổi, bổ sung khoản 2 Điều 4 như sau: “Nội dung khoản 2 mới.”"
    result = _replacement_content(unlabelled, ["ARTICLE:4", "CLAUSE:2"])
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == "Nội dung khoản 2 mới."


@pytest.mark.parametrize(
    "key,label",
    [
        (["SECTION:iii", "CLAUSE:8"], "8."),
        (["PART:a", "SECTION:iii", "CLAUSE:8"], "8."),
        (["PART:a", "SECTION:iii", "CLAUSE:8", "POINT:a"], "a)"),
    ],
)
def test_legacy_replacement_uses_leaf_kind_and_preserves_source_span(key, label):
    source = f"Sửa đổi như sau: “{label} Nội dung mới.”"
    result = _replacement_content(source, key)
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == "Nội dung mới."
    assert source[result["source_span_start"] : result["source_span_end"]] == (
        f"{label} Nội dung mới."
    )
    wrong = "b)" if label == "a)" else "9."
    assert _replacement_content(source.replace(label, wrong), key)["status"] == (
        "REPLACEMENT_LABEL_MISMATCH"
    )
    assert (
        _replacement_content("Sửa đổi như sau: “Điều 8. Tên điều 8. Nội dung mới.”", key)["status"]
        == "REPLACEMENT_LABEL_MISMATCH"
    )


def test_child_replacement_requires_same_target_date_and_unique_verified_mapping():
    node = {
        "node_candidate_id": "parent",
        "artifact_id": "raw",
        "direct_content": "Sửa đổi như sau:",
    }
    child = {
        "node_candidate_id": "child",
        "artifact_id": "raw",
        "direct_content": "Sửa đổi khoản 2: “2. Nội dung mới.”",
    }
    row = {
        "resolution_status": "EXACT_UNIQUE",
        "action_type": "AMEND",
        "target_document_id": "doc",
        "candidate_provision_ids": ["p"],
    }
    args = (node, [child], "p", ["ARTICLE:5", "CLAUSE:2"], row, "2020-01-01")
    choices = {"child": [(row, "2020-01-01")]}
    replacement = _unique_child_replacement(*args, choices)
    assert replacement is not None
    assert replacement[1]["text_normalized"] == "Nội dung mới."
    for changed, date in [
        (row | {"target_document_id": "other"}, "2020-01-01"),
        (row | {"resolution_status": "PARTIAL_EXACT_MATCH"}, "2020-01-01"),
        (row, "2020-02-01"),
    ]:
        assert _unique_child_replacement(*args, {"child": [(changed, date)]}) is None
    assert _unique_child_replacement(*args, {"child": choices["child"] * 2}) is None


def test_clause_labels_without_space_and_example_references_preserve_full_body():
    source = "Sửa đổi khoản 5 như sau: “5.Nội dung theo ví dụ 5. Tháng sau tiếp tục áp dụng.”"
    result = _replacement_content(source, ["ARTICLE:1", "CLAUSE:5"])
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == "Nội dung theo ví dụ 5. Tháng sau tiếp tục áp dụng."
    assert source[result["source_span_start"] : result["source_span_end"]].startswith("5.Nội dung")
    duplicate = "Sửa đổi khoản 5: “5. Một. 5. Hai.”"
    assert _replacement_content(duplicate, ["ARTICLE:1", "CLAUSE:5"])["status"] == (
        "REPLACEMENT_LABEL_MISMATCH"
    )
    assert (
        _replacement_content("Sửa đổi khoản 5: “5. 1.980.000 đồng.”", ["ARTICLE:1", "CLAUSE:5"])[
            "text_normalized"
        ]
        == "1.980.000 đồng."
    )


def test_multiple_clause_quote_extracts_only_each_target_clause():
    source = "Sửa đổi khoản 1 và khoản 2 Điều 8 như sau: “1. Nội dung một. 2. Nội dung hai.”"
    keys = {"p1": {("ARTICLE:8", "CLAUSE:1")}, "p2": {("ARTICLE:8", "CLAUSE:2")}}
    assert _supports_multi_clause_replacement(source, keys)
    for label, expected in [("1", "Nội dung một."), ("2", "Nội dung hai.")]:
        result = _replacement_content(source, ["ARTICLE:8", f"CLAUSE:{label}"])
        assert result["text_normalized"] == expected
    assert not _supports_multi_clause_replacement(
        source, {**keys, "p3": {("ARTICLE:8", "CLAUSE:3")}}
    )
    assert not _supports_multi_clause_replacement(
        source.replace("2. Nội dung hai.", "1. Nội dung trùng nhãn."), keys
    )


def test_multiple_quotes_allow_multiple_clauses_but_require_every_quote_to_be_bound():
    source = "Sửa đổi khoản 1, 2 và 5 Điều 77: “1. Một. 2. Hai.” “5. a) A; b) B.”"
    keys = {f"p{i}": {("ARTICLE:77", f"CLAUSE:{i}")} for i in (1, 2, 5)}
    assert _supports_multi_clause_replacement(source, keys)
    result = _replacement_content(source, ["ARTICLE:77", "CLAUSE:5"])
    assert result["text_normalized"] == "a) A; b) B."
    assert source[result["source_span_start"] : result["source_span_end"]] == "5. a) A; b) B."
    assert not _supports_multi_clause_replacement(source + " “6. Ngoài phạm vi.”", keys)
    assert not _supports_multi_clause_replacement(source + " “5. Trùng nhãn.”", keys)


def test_assembly_rejects_child_content_that_lost_its_structural_label():
    source = {"node_candidate_id": "source", "direct_content": "Sửa đổi như sau: “1. Gồm:"}
    child = {
        "node_type": "POINT",
        "label_raw": "a",
        "direct_content": "Nội dung.”",
        "node_order": 1,
    }
    assert _assembled_direct_content(source, {"source": [child]}) == (source["direct_content"], 0)


def test_clause_quote_with_different_article_heading_is_rejected():
    source = "Sửa đổi khoản 1, khoản 2 Điều 8 như sau: “Điều 9. Tên điều 1. Một. 2. Hai.”"
    keys = {"p1": {("ARTICLE:8", "CLAUSE:1")}, "p2": {("ARTICLE:8", "CLAUSE:2")}}
    assert not _supports_multi_clause_replacement(source, keys)
    assert not _supports_multi_clause_replacement(
        "Sửa đổi khoản 1, khoản 2 Điều 8: “Danh mục gồm 1. Mục một. 2. Mục hai.”", keys
    )


def test_full_replacement_requires_the_exact_leaf_label():
    point = _replacement_content(
        'Sửa đổi điểm a khoản 2 Điều 3 như sau: "a) Nội dung mới;"',
        ["ARTICLE:3", "CLAUSE:2", "POINT:a"],
    )

    assert point["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert point["text_normalized"] == "Nội dung mới"
    assert (
        _replacement_content(
            'Sửa đổi điểm a khoản 2 Điều 3 bằng "Nội dung mới"',
            ["ARTICLE:3", "CLAUSE:2", "POINT:a"],
        )["status"]
        == "REPLACEMENT_LABEL_MISMATCH"
    )
    assert (
        _replacement_content('Sửa đổi Điều 3 như sau: "Điều 3. Nội dung mới"', ["ARTICLE:3"])[
            "status"
        ]
        == "ARTICLE_REQUIRES_STRUCTURAL_REPARSE"
    )


def test_full_article_quote_extracts_each_exact_clause_replacement():
    source = (
        'Sửa đổi khoản 1, khoản 2, khoản 3 Điều 10 như sau: "Điều 10. Tên điều '
        '1. Nội dung khoản một. 2. Nội dung khoản hai. 3. Nội dung khoản ba."'
    )

    assert (
        _replacement_content(source, ["ARTICLE:10", "CLAUSE:1"])["text_normalized"]
        == "Nội dung khoản một."
    )
    assert (
        _replacement_content(source, ["ARTICLE:10", "CLAUSE:2"])["text_normalized"]
        == "Nội dung khoản hai."
    )
    assert (
        _replacement_content(source, ["ARTICLE:10", "CLAUSE:3"])["text_normalized"]
        == "Nội dung khoản ba."
    )
    assert _supports_multi_clause_replacement(
        source,
        {
            "provision-1": {("ARTICLE:10", "CLAUSE:1")},
            "provision-2": {("ARTICLE:10", "CLAUSE:2")},
            "provision-3": {("ARTICLE:10", "CLAUSE:3")},
        },
    )
    assert not _supports_multi_clause_replacement(
        source,
        {
            "provision-1": {("ARTICLE:10", "CLAUSE:1")},
            "provision-2": {("ARTICLE:11", "CLAUSE:2")},
        },
    )


def test_reenacting_identical_content_is_not_a_version_transition():
    assert _is_no_content_change(
        "version-current",
        {
            "content_status": "FULL_REPLACEMENT_EXTRACTED",
            "successor_version_id": "version-current",
        },
    )
    assert not _is_no_content_change(
        "version-current",
        {
            "content_status": "FULL_REPLACEMENT_EXTRACTED",
            "successor_version_id": "version-new",
        },
    )


def test_historical_replacement_labels_preserve_exact_article_and_clause():
    text = 'Điều 47 được sửa đổi như sau: "Điều47 1 - Người lao động được hỗ trợ."'
    assert _replacement_content(text, ["ARTICLE:47"], allow_article=True)["status"] == (
        "FULL_REPLACEMENT_EXTRACTED"
    )
    clause = _replacement_content(text, ["ARTICLE:47", "CLAUSE:1"])
    assert clause["text_normalized"] == "Người lao động được hỗ trợ."
    assert _replacement_content(text, ["ARTICLE:48"], allow_article=True)["status"] == (
        "REPLACEMENT_LABEL_MISMATCH"
    )


@pytest.mark.parametrize("closing", ["''", '"'])
def test_two_apostrophes_are_source_quotes_with_unchanged_offsets(closing):
    text = "Khoản 2 Điều 27 được sửa đổi như sau: ''2. Người lao động được hỗ trợ." + closing
    result = _replacement_content(text, ["ARTICLE:27", "CLAUSE:2"])
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == "Người lao động được hỗ trợ."
    assert text[result["source_span_start"] : result["source_span_end"]] == (
        "2. Người lao động được hỗ trợ."
    )
    assert (
        _replacement_content(text + " Nội dung khác", ["ARTICLE:27", "CLAUSE:2"])["status"]
        == "NO_FULL_REPLACEMENT_QUOTE"
    )


def test_action_local_quote_preserves_offsets_and_does_not_swallow_next_action():
    from labor_law_rag.temporal.transitions import _action_local_content

    first = "Sửa đổi Điều 4 như sau: “Điều 4. Nội dung mới.”"
    second = "Bổ sung Điều 4a như sau: “Điều 4a. Nội dung bổ sung.”"
    text = first + " " + second
    for start, key, expected in [
        (0, "4", "Điều 4. Nội dung mới."),
        (len(first) + 1, "4a", "Điều 4a. Nội dung bổ sung."),
    ]:
        local = _action_local_content(
            text, {"source_context_start": start, "source_span_start": start}
        )
        result = _replacement_content(local, ["ARTICLE:" + key], allow_article=True)
        assert result["text_normalized"] == expected
        assert text[result["source_span_start"] : result["source_span_end"]] == expected
        assert len(local) == len(text)
    malformed = "Sửa đổi Điều 4 như sau: “Điều 4. Chưa đóng. " + second
    assert (
        _action_local_content(malformed, {"source_context_start": 0, "source_span_start": 0})
        == malformed
    )
    partial = first + " Trừ khoản 2 của Điều này."
    assert (
        _action_local_content(partial, {"source_context_start": 0, "source_span_start": 0})
        == partial
    )


def test_separate_historical_quotes_and_semicolon_introducer():
    text = "Sửa đổi khoản 1 và 2 Điều 19 như sau; ''1. Nội dung một.'' ''2. Nội dung hai.''"
    keys = {k: {("ARTICLE:19", "CLAUSE:" + k)} for k in ["1", "2"]}
    assert _supports_multi_clause_replacement(text, keys)
    for k in keys:
        result = _replacement_content(text, ["ARTICLE:19", "CLAUSE:" + k])
        assert (
            result["text_normalized"]
            in text[result["source_span_start"] : result["source_span_end"]]
        )
    instructions = text.replace(
        "2. Nội dung hai.", "2. Bãi bỏ khoản 2 và sửa khoản 3 thành khoản 2."
    )
    assert not _supports_multi_clause_replacement(instructions, keys)
    assert (
        _replacement_content(
            'Sửa đổi điểm d khoản 5 Điều 13 như sau; "d) Nội dung mới.".',
            ["ARTICLE:13", "CLAUSE:5", "POINT:d"],
        )["status"]
        == "FULL_REPLACEMENT_EXTRACTED"
    )


def test_multiple_points_bind_disjoint_spans_under_one_clause():
    text = "Sửa đổi điểm a và b khoản 1 Điều 9 như sau: “a) Nội dung a; b) Nội dung b.”"
    keys = {p: {("ARTICLE:9", "CLAUSE:1", "POINT:" + p)} for p in ["a", "b"]}
    assert _supports_multi_clause_replacement(text, keys)
    result = _replacement_content(text, ["ARTICLE:9", "CLAUSE:1", "POINT:b"])
    assert result["text_normalized"] == "Nội dung b."
    assert text[result["source_span_start"] : result["source_span_end"]] == "b) Nội dung b."
    keys["b"] = {("ARTICLE:9", "CLAUSE:2", "POINT:b")}
    assert not _supports_multi_clause_replacement(text, keys)


def test_unlabelled_article_with_verified_reference_preserves_source_offsets():
    reference = "Điều 1 Nghị định số 212/2025/NĐ-CP ngày 25 tháng 7 năm 2025"
    source = f"Sửa đổi {reference} như sau: “Nghị định này quy định phạm vi.”"
    result = _replacement_content(
        source, ["ARTICLE:1"], allow_article=True, article_reference=reference
    )
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert (
        source[result["source_span_start"] : result["source_span_end"]] == result["text_normalized"]
    )
    for changed in [
        source.replace("Sửa đổi Điều", "Sửa đổi tiêu đề Điều"),
        source.replace("như sau", "đoạn cuối như sau"),
    ]:
        assert (
            _replacement_content(
                changed, ["ARTICLE:1"], allow_article=True, article_reference=reference
            )["status"]
            != "FULL_REPLACEMENT_EXTRACTED"
        )
    assert (
        _replacement_content(
            source, ["ARTICLE:2"], allow_article=True, article_reference=reference
        )["status"]
        == "REPLACEMENT_LABEL_MISMATCH"
    )


def test_unlabelled_article_body_requires_explicit_whole_article_header():
    text = 'Sửa đổi, bổ sung Điều 18 như sau: "1. Nội dung mới. 2. Nghĩa vụ mới."'
    result = _replacement_content(text, ["ARTICLE:18"], allow_article=True)
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == "1. Nội dung mới. 2. Nghĩa vụ mới."
    for header in ["Sửa đổi khổ cuối Điều 18", "Sửa đổi tiêu đề Điều 18", "Sửa đổi Điều 19"]:
        assert (
            _replacement_content(
                header + ' như sau: "Nội dung mới."', ["ARTICLE:18"], allow_article=True
            )["status"]
            == "REPLACEMENT_LABEL_MISMATCH"
        )
    assert (
        _replacement_content(
            'Sửa đổi Điều 18 như sau: "Điều 19. Nội dung khác."',
            ["ARTICLE:18"],
            allow_article=True,
        )["status"]
        == "REPLACEMENT_LABEL_MISMATCH"
    )


def test_replacement_introducer_without_colon_preserves_quote_requirement():
    text = 'Sửa đổi khoản 3 Điều 49 như sau "3. Người lao động được hỗ trợ.";'
    assert _replacement_content(text, ["ARTICLE:49", "CLAUSE:3"])["status"] == (
        "FULL_REPLACEMENT_EXTRACTED"
    )
    assert (
        _replacement_content(text.replace('"', ""), ["ARTICLE:49", "CLAUSE:3"])["status"]
        == "NO_FULL_REPLACEMENT_QUOTE"
    )


def test_separate_replacement_quotes_bind_unique_labels_and_original_offsets():
    text = "Sửa đổi điểm a khoản 2 và khoản 4 Điều 25 như sau: “a) Nội dung điểm.” “4. Nội dung khoản.”"
    keys = {
        "point": {("ARTICLE:25", "CLAUSE:2", "POINT:a")},
        "clause": {("ARTICLE:25", "CLAUSE:4")},
    }
    assert _supports_multi_clause_replacement(text, keys)
    for paths in keys.values():
        result = _replacement_content(text, list(next(iter(paths))))
        assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
        assert (
            result["text_normalized"]
            in text[result["source_span_start"] : result["source_span_end"]]
        )
    ambiguous = text + " “a) Nội dung khác.”"
    assert not _supports_multi_clause_replacement(ambiguous, keys)
    assert _replacement_content(ambiguous, ["ARTICLE:25", "CLAUSE:2", "POINT:a"])["status"] == (
        "NO_FULL_REPLACEMENT_QUOTE"
    )


def test_assembled_direct_content_recovers_quote_split_across_child_nodes():
    # Mẫu thật từ vbpl:139089: parser tách danh sách a), b) nằm TRONG trích dẫn
    # thay thế thành node con riêng, khiến direct_content của node cha bị cắt
    # cụt ngay giữa dấu ngoặc kép mở.
    node = {
        "node_candidate_id": "provision-candidate:parent",
        "direct_content": (
            "Khoản 2 Điều 2 được sửa đổi, bổ sung như sau: “2. Tổ chức, cá nhân "
            "khác liên quan đến phòng, chống rửa tiền, bao gồm:"
        ),
    }
    children_by_parent = {
        "provision-candidate:parent": [
            {"node_order": 3, "direct_content": "a) Tổ chức tài chính;"},
            {
                "node_order": 4,
                "direct_content": (
                    'b) Tổ chức, cá nhân kinh doanh ngành nghề phi tài chính có liên quan."'
                ),
            },
        ]
    }

    assembled_text, used = _assembled_direct_content(node, children_by_parent)

    assert used == 2
    assert assembled_text.endswith('có liên quan."')

    result = _replacement_content(assembled_text, ["ARTICLE:2", "CLAUSE:2"])
    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert "bao gồm" in result["text_normalized"]
    assert "Tổ chức tài chính" in result["text_normalized"]


def test_assembled_direct_content_gives_up_when_quote_never_closes():
    node = {
        "node_candidate_id": "provision-candidate:parent",
        "direct_content": 'Sửa đổi khoản 1 Điều 5 như sau: "1. Nội dung mở đầu',
    }
    children_by_parent = {
        "provision-candidate:parent": [
            {"node_order": 1, "direct_content": "vẫn chưa đóng ngoặc kép ở đây"},
        ]
    }

    assembled_text, used = _assembled_direct_content(node, children_by_parent)

    assert used == 1
    assert _replacement_content(assembled_text, ["ARTICLE:5", "CLAUSE:1"])["status"] == (
        "NO_FULL_REPLACEMENT_QUOTE"
    )


def test_assembled_direct_content_skips_untouched_when_already_complete():
    node = {
        "node_candidate_id": "provision-candidate:parent",
        "direct_content": 'Sửa đổi khoản 1 Điều 5 như sau: "1. Nội dung đầy đủ."',
    }
    children_by_parent = {
        "provision-candidate:parent": [
            {"node_order": 1, "direct_content": "nội dung không liên quan phía sau"},
        ]
    }

    assembled_text, used = _assembled_direct_content(node, children_by_parent)

    assert used == 0
    assert assembled_text == node["direct_content"]


def test_assembled_direct_content_accepts_labeled_child_with_full_replacement():
    node = {
        "node_candidate_id": "provision-candidate:parent",
        "direct_content": "Sửa đổi Điều 32 như sau:",
    }
    children_by_parent = {
        "provision-candidate:parent": [
            {
                "node_type": "POINT",
                "label_raw": "a",
                "node_order": 1,
                "direct_content": "Sửa đổi, bổ sung tên điều như sau: “Điều 32. Nội dung mới.”",
            }
        ]
    }

    assembled_text, used = _assembled_direct_content(node, children_by_parent)

    assert used == 1
    assert _replacement_content(assembled_text, ["ARTICLE:32"], allow_article=True)["status"] == (
        "FULL_REPLACEMENT_EXTRACTED"
    )


def test_same_day_amendment_marks_predecessor_never_effective():
    assert (
        _predecessor_effectivity_status("2026-01-01", "2026-01-01", is_base_version=True)
        == "NEVER_EFFECTIVE"
    )
    assert (
        _predecessor_effectivity_status("2026-01-01", "2026-02-01", is_base_version=True)
        == "ACTIVE_BEFORE_ACTION"
    )


def test_addition_lifecycle_checks_unknown_scope_and_parent_changes():
    from labor_law_rag.temporal.transitions import _addition_lifecycle_blockers

    addition = {
        "target_document_id": "d",
        "source_action_candidate_id": "add",
        "structure_key": ["ARTICLE:1", "CLAUSE:2"],
        "effective_date": "2020-01-01",
    }
    row = {
        "target_document_id": "d",
        "source_action_candidate_id": "other",
        "resolution_status": "EXACT_UNIQUE",
        "parsed_references": [{"structure_key": ["ARTICLE:2"]}],
    }
    assert not _addition_lifecycle_blockers(addition, [row], {})
    row["parsed_references"] = [{"structure_key": ["ARTICLE:1"]}]
    assert (
        _addition_lifecycle_blockers(addition, [row], {})[0]["reason"]
        == "OVERLAPPING_ACTION_REQUIRES_CHAIN"
    )
    assert not _addition_lifecycle_blockers(addition, [row], {("other", "d"): "2019-01-01"})
    row["resolution_status"] = "NO_EXACT_PROVISION_REFERENCE"
    assert (
        _addition_lifecycle_blockers(addition, [row], {})[0]["reason"]
        == "OTHER_ACTION_SCOPE_UNRESOLVED"
    )


def test_missing_structure_with_complete_disjoint_scope_does_not_block_addition():
    from labor_law_rag.temporal.transitions import _addition_lifecycle_blockers

    addition = {
        "target_document_id": "d",
        "source_action_candidate_id": "add",
        "structure_key": ["ARTICLE:34", "CLAUSE:3a"],
        "effective_date": "2020-01-01",
    }
    row = {
        "target_document_id": "d",
        "source_action_candidate_id": "other",
        "resolution_status": "NO_STRUCTURE_MATCH",
        "parsed_references": [],
        "complete_scope_keys": [["ARTICLE:10"]],
    }
    assert not _addition_lifecycle_blockers(addition, [row], {})
    row["complete_scope_keys"] = [["ARTICLE:34"]]
    assert (
        _addition_lifecycle_blockers(addition, [row], {})[0]["reason"]
        == "OVERLAPPING_ACTION_REQUIRES_CHAIN"
    )
    row["resolution_status"] = "UNSUPPORTED_TARGET_RESOLUTION"
    row["complete_scope_keys"] = [["ARTICLE:10"]]
    assert not _addition_lifecycle_blockers(addition, [row], {})


def test_explicit_but_incomplete_scope_cannot_clear_addition_blocker():
    from labor_law_rag.temporal.transitions import _addition_lifecycle_blockers

    addition = {
        "structure_key": ["ARTICLE:34a"],
        "target_document_id": "target",
        "source_action_candidate_id": "addition",
        "effective_date": "2020-01-01",
    }
    row = {
        "target_document_id": "target",
        "source_action_candidate_id": "other",
        "resolution_status": "UNSUPPORTED_TARGET_RESOLUTION",
        "explicit_scope_keys": [["ARTICLE:14"]],
        "parsed_references": [],
    }
    blockers = _addition_lifecycle_blockers(addition, [row], {})
    assert blockers[0]["reason"] == "OTHER_ACTION_SCOPE_UNRESOLVED"


def test_duplicate_replacement_requires_same_source_and_content():
    from labor_law_rag.temporal.transitions import _same_source_replacement_duplicates

    a = {
        "source_action_candidate_id": "a",
        "content_status": "FULL_REPLACEMENT_EXTRACTED",
        "successor_version_id": "v",
        "action_type": "AMEND",
        "transition_candidate_id": "t1",
    }
    b = a | {"source_action_candidate_id": "b", "transition_candidate_id": "t2"}
    sources = {
        "a": ({"asserting_document": {"document_id": "source"}}, {}),
        "b": ({"asserting_document": {"document_id": "source"}}, {}),
    }
    assert _same_source_replacement_duplicates([a, b], sources)
    assert not _same_source_replacement_duplicates(
        [a, b | {"successor_version_id": "other"}], sources
    )
    sources["b"] = ({"asserting_document": {"document_id": "other"}}, {})
    assert not _same_source_replacement_duplicates([a, b], sources)


def test_text_replacement_reconstructs_only_one_exact_occurrence_and_preserves_source_span():
    from labor_law_rag.temporal.transitions import (
        _apply_text_replacement,
        _text_replacement_instruction,
    )

    source = "Sửa đổi, bổ sung khoản 3 Điều 14 như sau: Thay thế cụm từ ''Thanh tra viên lao động về an toàn lao động, vệ sinh lao động'' bằng cụm từ ''Thanh tra viên lao động''."
    instruction = _text_replacement_instruction(source)
    assert instruction is not None
    assert source[instruction["source_span_start"] : instruction["source_span_end"]].startswith(
        "Thay thế cụm từ"
    )
    old = "Khiếu nại quyết định của Thanh tra viên lao động về an toàn lao động, vệ sinh lao động nhưng vẫn phải chấp hành."
    assert (
        _apply_text_replacement(old, instruction)
        == "Khiếu nại quyết định của Thanh tra viên lao động nhưng vẫn phải chấp hành."
    )
    assert _apply_text_replacement(old + old, instruction) is None
    assert _apply_text_replacement("Không có cụm từ cũ.", instruction) is None
    assert _text_replacement_instruction(source + " Bãi bỏ khoản 4.") is None
    assert _text_replacement_instruction(source.replace("bằng cụm từ", "và cụm từ")) is None
    first = _text_replacement_instruction('Thay thế cụm từ "A" bằng cụm từ "B".')
    second = _text_replacement_instruction('Thay thế cụm từ "B" bằng cụm từ "C".')
    assert first is not None and second is not None
    applied_first = _apply_text_replacement("Nội dung A.", first)
    assert applied_first is not None
    assert _apply_text_replacement(applied_first, second) == "Nội dung C."
