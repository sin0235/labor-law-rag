from labor_law_rag.temporal.transitions import (
    _is_no_content_change,
    _predecessor_effectivity_status,
    _replacement_content,
    _supports_multi_clause_replacement,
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


def test_same_day_amendment_marks_predecessor_never_effective():
    assert (
        _predecessor_effectivity_status("2026-01-01", "2026-01-01", is_base_version=True)
        == "NEVER_EFFECTIVE"
    )
    assert (
        _predecessor_effectivity_status("2026-01-01", "2026-02-01", is_base_version=True)
        == "ACTIVE_BEFORE_ACTION"
    )
