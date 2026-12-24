"""Hồi quy nội dung sửa đổi và chuỗi Action từ nguồn hiện có."""

import json

import pytest

from labor_law_rag.temporal.transitions import (
    _action_local_content,
    _replacement_content,
    _supports_multi_clause_replacement,
)


@pytest.mark.parametrize("label", [1, 2, 5, 6])
def test_mixed_quotes_keep_repeal_and_renumbering_scoped_to_their_target(label):
    source = (
        'Sửa đổi các khoản 1, 2, 5 và 6 Điều 19: "1. Nội dung một." '
        '"2. Nội dung hai." "5. Nội dung năm." '
        '"6. Bãi bỏ khoản 6 và sửa khoản 7 thành khoản 6 mới Điều 19."'
    )
    keys = {f"p{i}": {("ARTICLE:19", f"CLAUSE:{i}")} for i in (1, 2, 5, 6)}
    assert not _supports_multi_clause_replacement(source, keys)
    assert _supports_multi_clause_replacement(source, keys, provision_id=f"p{label}") == (
        label != 6
    )
    content = _replacement_content(source, ["ARTICLE:19", f"CLAUSE:{label}"])
    assert (content["status"] == "FULL_REPLACEMENT_EXTRACTED") == (label != 6)
    if label != 6:
        assert source[content["source_span_start"] : content["source_span_end"]].startswith(
            f"{label}. Nội dung"
        )
    assert not _supports_multi_clause_replacement(
        source.replace('"6. Bãi bỏ khoản 6', '"8. Bãi bỏ khoản 6'), keys, provision_id="p1"
    )
    assert not _supports_multi_clause_replacement(
        source + ' "1. Nội dung trùng nhãn."', keys, provision_id="p1"
    )


@pytest.mark.parametrize("section", ["VI", "IV"])
def test_legacy_section_clause_requires_the_resolved_section_label(section):
    source = (
        f'Sửa đổi khoản 1 mục VI như sau: "{section}. Chế độ nâng bậc lương '
        '1. Nội dung mới. a) Điều kiện (bậc 1) thứ nhất; b) Điều kiện (bậc 1) thứ hai."'
    )
    content = _replacement_content(source, ["SECTION:vi", "CLAUSE:1"])
    if section == "VI":
        assert content["status"] == "FULL_REPLACEMENT_EXTRACTED"
        assert content["text_normalized"] == (
            "Nội dung mới. a) Điều kiện (bậc 1) thứ nhất; b) Điều kiện (bậc 1) thứ hai."
        )
        assert source[content["source_span_start"] : content["source_span_end"]].startswith("1.")
    else:
        assert content["status"] == "REPLACEMENT_LABEL_MISMATCH"
    assert _replacement_content(source, ["ARTICLE:6", "CLAUSE:1"])["status"] == (
        "REPLACEMENT_LABEL_MISMATCH"
    )


def test_legacy_section_without_distinct_clause_content_remains_blocked():
    source = 'Sửa đổi khoản 1, khoản 2 mục II như sau: "II. Nội dung chung không tách Khoản."'
    keys = {f"p{i}": {("SECTION:ii", f"CLAUSE:{i}")} for i in (1, 2)}
    assert not _supports_multi_clause_replacement(source, keys)
    assert _replacement_content(source, ["SECTION:ii", "CLAUSE:1"])["status"] == (
        "REPLACEMENT_LABEL_MISMATCH"
    )


@pytest.mark.parametrize("leading", ["", '" '])
def test_passive_numbered_action_isolated_without_changing_source_offsets(leading):
    text = (
        'Sửa đổi khoản 1: "1. Nội dung trước." '
        + leading
        + '11 -Điều 47 được sửa đổi, bổ sung như sau: "Điều47 1 - Nội dung mới. 2 - Khoản sau." '
        + '12 -Khoản 2 Điều 48 được sửa đổi như sau: "2 - Nội dung lệnh khác."'
    )
    start = text.index(leading + "11 -Điều")
    local = _action_local_content(
        text, {"source_context_start": start, "source_span_start": text.index("sửa đổi, bổ sung")}
    )
    content = _replacement_content(local, ["ARTICLE:47"], allow_article=True)
    assert content["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert content["text_normalized"] == "Điều47 1 - Nội dung mới. 2 - Khoản sau."
    assert len(local) == len(text)
    assert (
        text[content["source_span_start"] : content["source_span_end"]]
        == content["text_normalized"]
    )
    assert "Nội dung lệnh khác" not in local


def test_passive_whole_article_without_repeated_article_label():
    source = 'Điều 5 được sửa đổi, bổ sung như sau: "1. Nội dung mới. 2. Khoản khác."'
    content = _replacement_content(source, ["ARTICLE:5"], allow_article=True)
    assert content["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert content["text_normalized"] == "1. Nội dung mới. 2. Khoản khác."
    assert (
        _replacement_content(source, ["ARTICLE:6"], allow_article=True)["status"]
        == "REPLACEMENT_LABEL_MISMATCH"
    )


def test_passive_action_with_missing_or_nested_quote_keeps_blocker():
    for source in [
        'Điều 5 được sửa đổi như sau: "Điều 5. Thiếu dấu đóng',
        'Điều 5 được sửa đổi như sau: "Điều 5. Dùng "nội dung" trong câu."',
    ]:
        local = _action_local_content(
            source, {"source_context_start": 0, "source_span_start": source.index("sửa đổi")}
        )
        assert (
            _replacement_content(local, ["ARTICLE:5"], allow_article=True)["status"]
            == "NO_FULL_REPLACEMENT_QUOTE"
        )


@pytest.mark.parametrize("first_type", ["AMEND", "REPEAL"])
@pytest.mark.parametrize("later_type", ["AMEND", "REPEAL", "REPLACE"])
def test_later_action_keeps_prior_blocker_or_already_closed_document_scope(
    tmp_path, monkeypatch, first_type, later_type
):
    from labor_law_rag.temporal import transitions
    from labor_law_rag.temporal.reconstruct import _provision_id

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
        lambda *args: (
            [],
            [
                ({"subject_id": aid, "asserting_node_candidate_id": aid}, {})
                for aid in ["first", "later"]
            ],
        ),
    )
    pid = _provision_id("target")
    targets = []
    for aid, action_type in [("first", first_type), ("later", later_type)]:
        targets.append(
            {
                "source_action_candidate_id": aid,
                "source_adjudication_id": aid + "-review",
                "target_document_id": "core",
                "action_type": action_type,
                "resolution_status": "EXACT_UNIQUE",
                "candidate_provision_ids": [pid],
                "parsed_references": [
                    {"structure_key": ["ARTICLE:1"], "source_node_candidate_ids": ["target"]}
                ],
                "artifact_id": "artifact",
                "artifact_locator": aid,
            }
        )
    if later_type in {"REPEAL", "REPLACE"}:
        targets[1].update(
            target_scope_kind="DOCUMENT",
            document_scope_operation=later_type,
            resolution_status="EXACT_DOCUMENT_SCOPE",
            reference_scope_complete=True,
            scope_node_candidate_ids=["target"],
        )
    payloads = {
        "structure_candidates.jsonl": [
            {
                "node_candidate_id": aid,
                "parent_node_candidate_id": None,
                "direct_content": "Sửa đổi Điều 1: “Điều 1. Thiếu dấu đóng",
            }
            for aid in ["first", "later"]
        ]
        + [
            {
                "node_candidate_id": "target",
                "parent_node_candidate_id": None,
                "structure_path": ["ARTICLE:1"],
            }
        ],
        "action_provision_targets.jsonl": targets,
        "legislative_actions.jsonl": [
            {
                "source_action_candidate_id": aid,
                "target_entity_id": "core",
                "action_id": aid,
                "effective_date": date,
            }
            for aid, date in [("first", "2021-01-01"), ("later", "2022-01-01")]
        ],
        "provision_versions.jsonl": [{"provision_id": pid, "version_id": "base"}],
        "effectivity_intervals.jsonl": [
            {"version_id": "base", "start_bound_state": "KNOWN", "valid_from": "2020-01-01"}
        ],
    }
    for name, records in payloads.items():
        (tmp_path / name).write_text("".join(json.dumps(row) + "\n" for row in records))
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
    events = {
        row["source_action_candidate_id"]: row
        for row in [
            json.loads(line)
            for line in (output / "provision_transition_candidates.jsonl").read_text().splitlines()
        ]
    }
    if first_type == "REPEAL" and later_type in {"REPEAL", "REPLACE"}:
        assert events["later"]["chain_status"] == "CHAIN_NO_CONTENT_CHANGE"
        assert (
            events["later"]["closed_by_transition_candidate_id"]
            == (events["first"]["transition_candidate_id"])
        )
        adjustments = [
            json.loads(line)
            for line in (output / "interval_adjustment_candidates.jsonl").read_text().splitlines()
        ]
        assert all(
            row["transition_candidate_id"] != events["later"]["transition_candidate_id"]
            for row in adjustments
        )
    else:
        assert events["later"]["chain_status"] == "BLOCKED_BY_PRIOR_EVENT"
        assert events["later"]["blocking_transition_candidate_ids"] == [
            events["first"]["transition_candidate_id"]
        ]
    assert events["later"]["provision_id"] == pid
    assert events["later"]["successor_version_id"] is None
    assert not events["later"]["normative_transition_eligible"]
