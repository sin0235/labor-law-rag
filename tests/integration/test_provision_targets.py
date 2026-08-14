from labor_law_rag.cross_document.provision_targets import _node_key, _reference_paths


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
