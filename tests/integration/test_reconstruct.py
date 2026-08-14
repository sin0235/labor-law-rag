import json
from collections import Counter
from io import StringIO

from labor_law_rag.temporal.reconstruct import (
    _labelled_content,
    _summarize_effectivity,
    _write_structure_snapshot,
)

_OUTPUT_NAMES = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "effectivity_intervals.jsonl",
)
_COMPOSED = "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"


def _node(
    node_candidate_id,
    node_type,
    *,
    parent=None,
    label=None,
    heading=None,
    direct_content="",
    order=1,
    element_index=0,
):
    return {
        "node_candidate_id": node_candidate_id,
        "document_id": "vbpl:139089",
        "document_candidate_id": "doc-candidate",
        "parent_node_candidate_id": parent,
        "node_type": node_type,
        "label_raw": label,
        "heading_text": heading or f"{node_type} {label or ''}".strip(),
        "node_order": order,
        "structure_path": [f"{node_type}:{label or order}"],
        "artifact_id": "artifact-1",
        "source_content_sha256": "a" * 64,
        "source_locator": f"content.html_elements[{element_index}]",
        "direct_content": direct_content,
        "direct_content_sha256": None,
        "direct_content_element_indexes": [element_index] if direct_content else [],
    }


def _walk(tmp_path, nodes):
    structure_path = tmp_path / "structure_candidates.jsonl"
    structure_path.write_text(
        "".join(json.dumps(node, ensure_ascii=False) + "\n" for node in nodes),
        encoding="utf-8",
    )
    files = {name: StringIO() for name in _OUTPUT_NAMES}
    counts = Counter()
    _write_structure_snapshot(files, counts, {}, structure_path)
    written = {
        name: [json.loads(line) for line in handle.getvalue().splitlines() if line]
        for name, handle in files.items()
    }
    return written, counts


def test_effectivity_summary_never_promotes_partial_or_conflicting_dates():
    verified = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "REJECTED"],
            "verified_dates": {"2026-05-16"},
        }
    )
    partial = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "NEEDS_SOURCE"],
            "verified_dates": {"2026-05-16"},
        }
    )
    conflict = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "VERIFIED"],
            "verified_dates": {"2026-05-16", "2026-06-01"},
        }
    )

    assert verified["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE"
    assert partial["reconciliation_status"] == "PARTIAL_VERIFIED_SOURCE_DATE"
    assert conflict["reconciliation_status"] == "CONFLICT_MULTIPLE_VERIFIED_DATES"


def test_labelled_content_restores_the_marker_stripped_by_the_parser():
    clause = _node("n1", "CLAUSE", label="2", direct_content="Người lao động có quyền")
    point = _node("n2", "POINT", label="a", direct_content="Làm việc theo hợp đồng")
    article = _node("n3", "ARTICLE", label="5", direct_content="Nội dung trực tiếp")

    assert _labelled_content(clause) == "2. Người lao động có quyền"
    assert _labelled_content(point) == "a) Làm việc theo hợp đồng"
    assert _labelled_content(article) == "Nội dung trực tiếp"


def test_article_holding_only_clauses_still_gets_a_base_version(tmp_path):
    written, counts = _walk(
        tmp_path,
        [
            _node(
                "article",
                "ARTICLE",
                label="5",
                heading="Điều 5. Hợp đồng",
                order=1,
                element_index=10,
            ),
            _node(
                "clause-1",
                "CLAUSE",
                parent="article",
                label="1",
                direct_content="Khoản một.",
                order=2,
                element_index=11,
            ),
            _node(
                "clause-2",
                "CLAUSE",
                parent="article",
                label="2",
                direct_content="Khoản hai.",
                order=3,
                element_index=12,
            ),
        ],
    )

    versions = written["provision_versions.jsonl"]
    composed = [version for version in versions if version["version_kind"] == _COMPOSED]

    assert len(versions) == 3
    assert len(composed) == 1
    assert composed[0]["text_normalized"] == "Điều 5. Hợp đồng 1. Khoản một. 2. Khoản hai."
    assert composed[0]["composed_descendant_count"] == 2
    assert composed[0]["source_element_indexes"] == [11, 12]
    assert composed[0]["normative_gold_eligible"] is False
    assert counts["provision_versions_composed"] == 1
    assert counts["provision_identities_without_direct_content"] == 1
    assert len(written["effectivity_intervals.jsonl"]) == 3


def test_composition_reaches_points_nested_under_clauses(tmp_path):
    written, _ = _walk(
        tmp_path,
        [
            _node("article", "ARTICLE", label="6", heading="Điều 6.", order=1, element_index=20),
            _node("clause", "CLAUSE", parent="article", label="1", order=2, element_index=21),
            _node(
                "point",
                "POINT",
                parent="clause",
                label="a",
                direct_content="Điểm a.",
                order=3,
                element_index=22,
            ),
        ],
    )

    composed = {
        version["provision_id"]: version["text_normalized"]
        for version in written["provision_versions.jsonl"]
        if version["version_kind"] == _COMPOSED
    }

    assert len(composed) == 2
    assert set(composed.values()) == {"a) Điểm a.", "Điều 6. a) Điểm a."}


def test_a_node_with_its_own_content_never_gets_a_second_version(tmp_path):
    written, counts = _walk(
        tmp_path,
        [
            _node(
                "clause",
                "CLAUSE",
                label="1",
                direct_content="Người lao động có các quyền sau đây:",
                order=1,
                element_index=1,
            ),
            _node(
                "point",
                "POINT",
                parent="clause",
                label="a",
                direct_content="Làm việc.",
                order=2,
                element_index=2,
            ),
        ],
    )

    versions = written["provision_versions.jsonl"]
    provision_ids = [version["provision_id"] for version in versions]

    assert len(provision_ids) == len(set(provision_ids))
    assert [version["version_kind"] for version in versions] == [
        "SOURCE_SNAPSHOT_CANDIDATE",
        "SOURCE_SNAPSHOT_CANDIDATE",
    ]
    assert counts["provision_versions_composed"] == 0


def test_chapters_are_not_composed_so_article_text_is_never_duplicated_upward(tmp_path):
    written, counts = _walk(
        tmp_path,
        [
            _node("chapter", "CHAPTER", label="I", order=1, element_index=30),
            _node(
                "article",
                "ARTICLE",
                parent="chapter",
                label="1",
                direct_content="Nội dung điều.",
                order=2,
                element_index=31,
            ),
        ],
    )

    assert [version["version_kind"] for version in written["provision_versions.jsonl"]] == [
        "SOURCE_SNAPSHOT_CANDIDATE"
    ]
    assert counts["provision_versions_composed"] == 0
    assert counts["provision_identities"] == 2


def test_a_new_document_closes_the_previous_open_path(tmp_path):
    first = _node("article-a", "ARTICLE", label="1", heading="Điều 1.", order=1, element_index=40)
    clause = _node(
        "clause-a",
        "CLAUSE",
        parent="article-a",
        label="1",
        direct_content="Khoản của văn bản trước.",
        order=2,
        element_index=41,
    )
    second = _node("article-b", "ARTICLE", label="1", order=1, element_index=0)
    second["document_id"] = "vbpl:200000"
    second["direct_content"] = "Điều độc lập."
    second["direct_content_element_indexes"] = [0]

    written, counts = _walk(tmp_path, [first, clause, second])

    kinds = Counter(version["version_kind"] for version in written["provision_versions.jsonl"])

    assert kinds[_COMPOSED] == 1
    assert kinds["SOURCE_SNAPSHOT_CANDIDATE"] == 2
    assert counts["provision_identities"] == 3
