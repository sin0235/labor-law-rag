from labor_law_rag.temporal.transitions import (
    _assembled_direct_content,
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


def test_same_day_amendment_marks_predecessor_never_effective():
    assert (
        _predecessor_effectivity_status("2026-01-01", "2026-01-01", is_base_version=True)
        == "NEVER_EFFECTIVE"
    )
    assert (
        _predecessor_effectivity_status("2026-01-01", "2026-02-01", is_base_version=True)
        == "ACTIVE_BEFORE_ACTION"
    )
