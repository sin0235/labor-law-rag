import inspect
import json

import pytest

from labor_law_rag.cross_document import provision_targets
from labor_law_rag.cross_document.provision_targets import _node_key, _reference_paths


def test_provision_target_stage_accepts_review_resolution_path():
    assert (
        "review_resolution_path"
        in inspect.signature(provision_targets.resolve_provision_targets).parameters
    )


def test_spaced_article_suffix_does_not_target_existing_article():
    refs, complete = _reference_paths(["Điều 134 a"])
    assert complete
    assert [r["structure_key"] for r in refs] == [["ARTICLE:134a"]]
    refs, _ = _reference_paths(["Điều 134 như sau"])
    assert refs[0]["structure_key"] == ["ARTICLE:134"]


def test_section_and_part_are_indexable_anchors():
    assert _node_key({"node_type": "SECTION", "structure_path": ["PART:B", "SECTION:II"]}) == (
        "PART:b",
        "SECTION:ii",
    )
    assert _node_key({"node_type": "PART", "structure_path": ["PART:B"]}) == ("PART:b",)


def test_article_before_anchor_preserves_explicit_chapter():
    raw = "Điều 101a vào Chương IX, trước Điều 102"
    refs, complete = provision_targets._action_reference_paths(
        {"action_type": "ADD", "target_references_raw": [raw]}
    )
    assert complete
    assert refs == [{"reference_raw": raw, "structure_key": ["ARTICLE:101a"]}]
    assert provision_targets._addition_anchor(refs[0]) == ("ARTICLE:102",)
    assert provision_targets._ARTICLE_INSERTION.fullmatch(raw)["chapter"] == "IX"


def test_article_list_uses_explicit_after_anchor_only():
    raw = "Điều 24a, Điều 24b, Điều 24c vào sau Điều 24"
    refs, complete = provision_targets._action_reference_paths(
        {"action_type": "ADD", "target_references_raw": [raw]}
    )
    assert complete
    assert [r["structure_key"] for r in refs] == [["ARTICLE:24a"], ["ARTICLE:24b"], ["ARTICLE:24c"]]
    assert all(provision_targets._addition_anchor(r) == ("ARTICLE:24",) for r in refs)
    assert (
        provision_targets._addition_anchor(
            {"structure_key": ["ARTICLE:24a"], "reference_raw": "Điều 24a"}
        )
        is None
    )


def test_history_theo_preserves_later_real_targets():
    raw = "khoản 3 Điều 75 của Luật số 23/2004/QH11 đã được sửa đổi, bổ sung một số điều theo Luật số 48/2014/QH13"
    refs, complete = _reference_paths([raw])
    assert complete
    assert [r["structure_key"] for r in refs] == [["ARTICLE:75", "CLAUSE:3"]]
    refs, complete = _reference_paths([raw + ", Điều 64 của Luật số 08/2012/QH13"])
    assert ["ARTICLE:64"] in [r["structure_key"] for r in refs]
    assert not complete


def test_article_qualifier_requires_matching_ancestry():
    refs, complete = _reference_paths(["Điều 8 Chương III"])
    assert complete
    assert refs[0]["required_ancestor_keys"] == ["CHAPTER:iii"]
    assert provision_targets._matches_ancestors(
        refs[0], {"structure_path": ["CHAPTER:III", "ARTICLE:8"]}
    )
    assert not provision_targets._matches_ancestors(
        refs[0], {"structure_path": ["CHAPTER:II", "ARTICLE:8"]}
    )


def test_body_match_is_preferred_when_appendix_repeats_structure_number():
    nodes = [
        {"structure_path": ["CHAPTER:II", "ARTICLE:4", "CLAUSE:2"]},
        {"structure_path": ["APPENDIX:III", "ARTICLE:4", "CLAUSE:2"]},
    ]
    assert provision_targets._prefer_body_matches(nodes) == [nodes[0]]


def test_node_key_indexes_chapter_for_article_addition_anchor():
    assert provision_targets._node_key(
        {"node_type": "CHAPTER", "structure_path": ["CHAPTER:III"]}
    ) == ("CHAPTER:iii",)


def test_add_point_keeps_new_point_and_parent_clause_distinct():
    refs, complete = provision_targets._action_reference_paths(
        {
            "action_type": "ADD",
            "target_references_raw": ["điểm c vào khoản 3 Điều 15"],
        }
    )
    assert complete
    assert [r["structure_key"] for r in refs] == [["ARTICLE:15", "CLAUSE:3", "POINT:c"]]
    assert provision_targets._addition_anchor(refs[0]) == ("ARTICLE:15", "CLAUSE:3")


def test_add_clause_between_two_anchors_targets_new_clause_only():
    raw = "khoản 8a vào sau khoản 8 và trước khoản 9 Điều 154 của Bộ luật Lao động số 45/2019/QH14"
    refs, complete = provision_targets._action_reference_paths(
        {"action_type": "ADD", "target_references_raw": [raw]}
    )

    assert complete
    assert refs == [{"reference_raw": raw, "structure_key": ["ARTICLE:154", "CLAUSE:8a"]}]
    assert provision_targets._addition_anchor(refs[0]) == ("ARTICLE:154",)


def test_add_clause_after_anchor_inherits_nearest_unique_article():
    refs, complete = provision_targets._action_reference_paths(
        {
            "action_type": "ADD",
            "target_references_raw": ["khoản 1a, 1b và 1c vào sau khoản 1"],
            "asserting_heading_text": (
                "a) Sửa đổi, bổ sung tên điều, khoản 1; bổ sung các khoản 1a, "
                "1b và 1c vào sau khoản 1 như sau:"
            ),
            "ancestor_context": [
                {"node_type": "ARTICLE", "heading_text": "Điều 219. Sửa đổi luật liên quan"},
                {
                    "node_type": "CLAUSE",
                    "heading_text": (
                        "2. Sửa đổi, bổ sung Điều 32 của Bộ luật Tố tụng dân sự "
                        "số 92/2015/QH13 như sau:"
                    ),
                },
            ],
        }
    )
    assert complete
    assert refs == [
        {"reference_raw": "khoản 1a, 1b và 1c vào sau khoản 1", "structure_key": key}
        for key in (
            ["ARTICLE:32", "CLAUSE:1a"],
            ["ARTICLE:32", "CLAUSE:1b"],
            ["ARTICLE:32", "CLAUSE:1c"],
        )
    ]


@pytest.mark.parametrize(
    ("action_type", "raw", "heading", "expected"),
    [
        (
            "ADD",
            "Điểm đ Khoản 4",
            "9. Sửa đổi, bổ sung Điểm đ Khoản 4 Điều 9",
            [["ARTICLE:9", "CLAUSE:4", "POINT:đ"]],
        ),
        (
            "AMEND",
            "điểm b, d, đ, e, h khoản 1",
            "9. Sửa đổi, bổ sung điểm b, d, đ, e, h khoản 1; khoản 2; khoản 5 Điều 21",
            [
                ["ARTICLE:21", "CLAUSE:1", "POINT:b"],
                ["ARTICLE:21", "CLAUSE:1", "POINT:d"],
                ["ARTICLE:21", "CLAUSE:1", "POINT:đ"],
                ["ARTICLE:21", "CLAUSE:1", "POINT:e"],
                ["ARTICLE:21", "CLAUSE:1", "POINT:h"],
            ],
        ),
        (
            "AMEND",
            "khoản 6 và bổ sung khoản 6a sau khoản 6 Điều 36",
            "15. Sửa đổi, bổ sung khoản 6 và bổ sung khoản 6a sau khoản 6 Điều 36",
            [["ARTICLE:36", "CLAUSE:6"]],
        ),
    ],
)
def test_action_reference_paths_infer_only_unique_heading_article(
    action_type, raw, heading, expected
):
    item = {
        "action_type": action_type,
        "target_references_raw": [raw],
        "asserting_heading_text": heading,
        "asserting_node_type": "CLAUSE",
    }
    refs, complete = provision_targets._action_reference_paths(item)
    assert complete is False or refs
    assert sorted(provision_targets._explicit_action_scope_keys(item, refs)) == sorted(expected)


def test_addition_anchor_is_separate_from_new_provision():
    ref = {"structure_key": ["ARTICLE:13", "CLAUSE:4"], "reference_raw": "khoản 4 Điều 13"}
    assert provision_targets._addition_anchor(ref) == ("ARTICLE:13",)
    assert provision_targets._addition_anchor(
        {
            "structure_key": ["ARTICLE:8"],
            "reference_raw": "Điều 8 Chương III",
            "required_ancestor_keys": ["CHAPTER:III"],
        }
    ) == ("CHAPTER:III",)
    assert ref["structure_key"] == ["ARTICLE:13", "CLAUSE:4"]
    assert provision_targets._addition_anchor(
        {
            "structure_key": ["ARTICLE:14a"],
            "reference_raw": "Điều 14a sau Điều 14",
        }
    ) == ("ARTICLE:14",)
    assert (
        provision_targets._addition_anchor(
            {
                "structure_key": ["ARTICLE:14a"],
                "reference_raw": "Điều 14a",
            }
        )
        is None
    )


@pytest.mark.parametrize(
    ("raw", "keys"),
    [
        (
            "khoản 2, mục II và khoản 3 mục III",
            [["SECTION:ii", "CLAUSE:2"], ["SECTION:iii", "CLAUSE:3"]],
        ),
        ("khoản 6 Mục IV chế độ hưu trí phần B", [["PART:b", "SECTION:iv", "CLAUSE:6"]]),
        ("điểm d khoản 4 Mục II Phần A", [["PART:a", "SECTION:ii", "CLAUSE:4", "POINT:d"]]),
        ("khoản 7 Phần C", [["PART:c", "CLAUSE:7"]]),
    ],
)
def test_legacy_clause_reference_paths(raw, keys):
    refs, complete = _reference_paths([raw])
    assert complete
    assert [r["structure_key"] for r in refs] == keys


def test_legacy_node_key_preserves_section_and_part():
    assert _node_key(
        {"node_type": "CLAUSE", "structure_path": ["PART:A", "SECTION:II", "CLAUSE:3"]}
    ) == ("PART:a", "SECTION:ii", "CLAUSE:3")


def test_insertion_word_is_not_point_list_conjunction():
    refs, complete = _reference_paths(["điểm e vào khoản 6 Mục IV Phần A"])
    assert not complete
    assert not any("POINT:o" in r["structure_key"] for r in refs)


@pytest.mark.parametrize(
    ("raw", "heading", "expected"),
    [
        ("Khoản 2 và bổ sung Khoản 5 Điều 5", "", [["ARTICLE:5", "CLAUSE:2"]]),
        (
            "khoản 4 Điều 12 và bổ sung khoản 7, khoản 8, khoản 9 vào Điều 12",
            "",
            [["ARTICLE:12", "CLAUSE:4"]],
        ),
        (
            "khoản 1",
            "1. Sửa đổi, bổ sung khoản 1; bổ sung khoản 7 và khoản 8 Điều 2 như sau:",
            [["ARTICLE:2", "CLAUSE:1"]],
        ),
    ],
)
def test_mixed_amendment_maps_only_amended_clauses(raw, heading, expected):
    refs, complete = provision_targets._action_reference_paths(
        {
            "action_type": "AMEND",
            "target_references_raw": [raw],
            "asserting_node_type": "CLAUSE",
            "asserting_heading_text": heading,
        }
    )
    assert complete
    assert [ref["structure_key"] for ref in refs] == expected
    assert all(ref["reference_raw"] == raw for ref in refs)


def test_mixed_amendment_does_not_inherit_article_from_unrelated_addition():
    refs, complete = provision_targets._action_reference_paths(
        {
            "action_type": "AMEND",
            "target_references_raw": ["khoản 1"],
            "asserting_node_type": "CLAUSE",
            "asserting_heading_text": "1. Sửa đổi khoản 2; bổ sung khoản 7 Điều 3 như sau:",
        }
    )
    assert not complete
    assert not refs


@pytest.mark.parametrize(
    ("raw", "keys"),
    [
        (
            "khoản 7a, khoản 7b sau khoản 7 Điều 22",
            [
                ["ARTICLE:22", "CLAUSE:7a"],
                ["ARTICLE:22", "CLAUSE:7b"],
            ],
        ),
        ("khoản 2a vào sau khoản 2 Điều 38", [["ARTICLE:38", "CLAUSE:2a"]]),
        (
            "khoản 3 và khoản 4 vào Điều 13",
            [
                ["ARTICLE:13", "CLAUSE:3"],
                ["ARTICLE:13", "CLAUSE:4"],
            ],
        ),
    ],
)
def test_add_clause_paths_identify_new_clauses_not_insertion_anchor(raw, keys):
    refs, complete = provision_targets._action_reference_paths(
        {
            "action_type": "ADD",
            "target_references_raw": [raw],
        }
    )
    assert complete
    assert [ref["structure_key"] for ref in refs] == keys
    assert all(ref["reference_raw"] == raw for ref in refs)


def test_add_clause_paths_do_not_accept_mixed_actions_or_exceptions():
    for raw in (
        "khoản 6 và bổ sung khoản 6a sau khoản 6 Điều 36",
        "khoản 3 và khoản 4 vào Điều 13 trừ điểm a",
    ):
        assert not provision_targets._action_reference_paths(
            {
                "action_type": "ADD",
                "target_references_raw": [raw],
            }
        )[1]


def test_descriptive_chi_tiet_is_not_a_structural_reference():
    refs, complete = _reference_paths(
        ["Điều 1 Nghị định số 212/2025/NĐ-CP quy định chi tiết hoạt động đầu tư"]
    )
    assert complete
    assert [ref["structure_key"] for ref in refs] == [["ARTICLE:1"]]
    assert not _reference_paths(["tiết a khoản 2 Điều 3"])[1]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("khoản 2, Điều 3", [["ARTICLE:3", "CLAUSE:2"]]),
        (
            "Điểm c Khoản 1 và Khoản 3 Điều 8",
            [["ARTICLE:8", "CLAUSE:1", "POINT:c"], ["ARTICLE:8", "CLAUSE:3"]],
        ),
        (
            "Điểm a và Điểm b Khoản 5, Điểm a Khoản 6 Điều 9",
            [
                ["ARTICLE:9", "CLAUSE:5", "POINT:a"],
                ["ARTICLE:9", "CLAUSE:5", "POINT:b"],
                ["ARTICLE:9", "CLAUSE:6", "POINT:a"],
            ],
        ),
        (
            "Điểm a Khoản 1, Điểm a Khoản 3, Khoản 4 Điều 9",
            [
                ["ARTICLE:9", "CLAUSE:1", "POINT:a"],
                ["ARTICLE:9", "CLAUSE:3", "POINT:a"],
                ["ARTICLE:9", "CLAUSE:4"],
            ],
        ),
    ],
)
def test_reference_paths_resolve_shared_article_and_punctuation(raw, expected):
    references, complete = _reference_paths([raw])
    assert complete
    assert [item["structure_key"] for item in references] == expected


def test_shared_article_does_not_hide_insertion_or_unparsed_branch():
    for raw in (
        "khoản 7a, khoản 7b sau khoản 7 Điều 22",
        "tiết a khoản 2 và khoản 3 Điều 4",
        "điểm a khoản 1 và khoản 2 Điều 3 trừ điểm b",
    ):
        assert not _reference_paths([raw])[1]


def test_action_reference_inherits_only_unambiguous_parent_target_article():
    item = {
        "action_type": "AMEND",
        "target_references_raw": ["Điểm c Khoản 1"],
        "ancestor_context": [
            {
                "node_type": "CLAUSE",
                "heading_text": "8. Sửa đổi, bổ sung Điểm c Khoản 1 và Khoản 3 Điều 8 như sau:",
            }
        ],
    }
    refs, complete = provision_targets._action_reference_paths(item)
    assert complete
    assert refs == [
        {
            "reference_raw": "Điểm c Khoản 1",
            "structure_key": [
                "ARTICLE:8",
                "CLAUSE:1",
                "POINT:c",
            ],
        }
    ]
    for heading in (
        "8. Sửa đổi Điều 8 và Điều 9 như sau:",
        "8. Quy định tại Điều 8",
        "8. Sửa đổi Điều 8 đến Điều 10 như sau:",
    ):
        item["ancestor_context"][0]["heading_text"] = heading
        assert not provision_targets._action_reference_paths(item)[1]
    item["ancestor_context"] = [{"node_type": "ARTICLE", "heading_text": "Điều 8. Sửa đổi"}]
    assert not provision_targets._action_reference_paths(item)[1]


def test_exact_reference_paths_are_hierarchical_and_reject_unsafe_ranges():
    references, complete = _reference_paths(
        ["Sửa đổi điểm a, điểm b khoản 2 Điều 4 và Điều 7 như sau: Điều 99"]
    )

    assert complete is True
    assert [item["structure_key"] for item in references] == [
        ["ARTICLE:4", "CLAUSE:2", "POINT:a"],
        ["ARTICLE:4", "CLAUSE:2", "POINT:b"],
        ["ARTICLE:7"],
    ]
    assert _node_key(
        {
            "node_type": "POINT",
            "structure_path": ["CHAPTER:I", "ARTICLE:4", "CLAUSE:2", "POINT:A"],
        }
    ) == ("ARTICLE:4", "CLAUSE:2", "POINT:a")
    assert _reference_paths(["Bãi bỏ Điều 1 đến Điều 5"])[1] is False
    assert [item["structure_key"] for item in _reference_paths(["Bãi bỏ Điều 5 và 6"])[0]] == [
        ["ARTICLE:5"],
        ["ARTICLE:6"],
    ]
    assert _reference_paths(["Bãi bỏ Điều 1 đến 5"])[1] is False
    assert _reference_paths(["Sửa đổi tiết 1 điểm a khoản 2 Điều 4"])[1] is False


def test_reference_paths_ignore_editorial_and_historical_amendment_citations():
    references, complete = _reference_paths(
        [
            (
                "điều và sửa đổi, bổ sung khoản 1, khoản 2, khoản 3 Điều 10 "
                "Nghị định số 72/2020/NĐ-CP, được sửa đổi tại khoản 3 Điều 1 "
                "Nghị định số 16/2025/NĐ-CP như sau: “Điều 10"
            )
        ]
    )

    assert complete is True

    assert [item["structure_key"] for item in references] == [
        ["ARTICLE:10", "CLAUSE:1"],
        ["ARTICLE:10", "CLAUSE:2"],
        ["ARTICLE:10", "CLAUSE:3"],
    ]

    references, complete = _reference_paths(
        [
            (
                "Điều 34 Nghị định số 27/2019/NĐ-CP (được sửa đổi, bổ sung bởi "
                "khoản 9 Điều 1 Nghị định số 136/2021/NĐ-CP)"
            )
        ]
    )
    assert complete is True
    assert [item["structure_key"] for item in references] == [["ARTICLE:34"]]


@pytest.mark.parametrize(
    ("action_type", "raw", "expected", "basis"),
    [
        ("AMEND", "Điều 1", "EXACT_UNIQUE", "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER"),
        (
            "ADD",
            "khoản 4 vào Điều 1",
            "EXACT_ANCHOR_MATCH",
            "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER",
        ),
        (
            "ADD",
            "khoản 4 vào Điều 2",
            "NO_STRUCTURE_MATCH",
            "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER",
        ),
        ("ADD", "Điều 1", "EXACT_UNIQUE", "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER"),
        ("AMEND", "Điều 1", "EXACT_UNIQUE", "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"),
    ],
)
def test_title_exact_target_can_resolve_provisions(
    tmp_path, monkeypatch, action_type, raw, expected, basis
):
    structure_dir = tmp_path / "structure"
    structure_dir.mkdir()
    (structure_dir / "structure_candidates.jsonl").write_text(
        json.dumps(
            {
                "document_id": "document:target",
                "node_candidate_id": "provision-candidate:target-article-1",
                "node_type": "ARTICLE",
                "structure_path": ["ARTICLE:1"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        provision_targets,
        "reconciliation_gate",
        lambda *args: {
            "status": "READY",
            "snapshot_cutoff": "2026-09-04",
            "catalog_sha256": "catalog-sha256",
            "output_sha256": {},
        },
    )
    monkeypatch.setattr(
        provision_targets,
        "_load_adjudicated_candidates",
        lambda _path: (
            {},
            [
                (
                    {
                        "subject_id": "action:title-target",
                        "action_type": action_type,
                        "asserting_document": {"document_id": "document:source"},
                        "candidate_target_documents": [{"document_id": "document:target"}],
                        "target_references_raw": [raw],
                    },
                    {
                        "adjudication_id": "adjudication:title-target",
                        "review_evidence": {
                            "target_resolution_basis": basis,
                            "artifact_id": "artifact:source",
                            "artifact_locator": "$.content[0]",
                            "source_span_start": 0,
                            "source_span_end": 7,
                        },
                    },
                )
            ],
            1,
        ),
    )

    result = provision_targets.resolve_provision_targets(
        "catalog.json",
        "identity",
        structure_dir,
        "relations",
        "legal",
        "actions",
        "adjudication",
        tmp_path / "output",
    )

    assert result["counts"][f"resolution_status:{expected}"] == 1
    row = json.loads(
        (tmp_path / "output" / "action_provision_targets.jsonl").read_text(encoding="utf-8")
    )
    assert row["resolution_status"] == expected
    if expected == "EXACT_ANCHOR_MATCH":
        assert not row["candidate_provision_ids"]
        assert row["parsed_references"][0]["structure_key"] == ["ARTICLE:1", "CLAUSE:4"]
        assert row["addition_anchors"][0]["anchor_structure_key"] == ["ARTICLE:1"]
        assert row["normative_transition_eligible"] is False
