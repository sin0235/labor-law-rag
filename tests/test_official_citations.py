from labor_law_rag.official.legal_relations.citations import CitationIndex


def _doc(i, number, kind, title, issue, valid_from, valid_to=None):
    return {
        "id": i,
        "number": number,
        "doc_type": kind,
        "title": title,
        "issue_date": issue,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "end_known": True,
    }


DOCS = [
    _doc(
        "1",
        "58/2010/QH12",
        "Luật",
        "Luật Viên chức số 58/2010/QH12",
        "2010-11-15",
        "2012-04-01",
        "2026-07-01",
    ),
    _doc(
        "2", "129/2025/QH15", "Luật", "Luật Viên chức số 129/2025/QH15", "2025-12-10", "2026-07-01"
    ),
    _doc("3", "68/NQ-CP", "Nghị quyết", "Nghị quyết 68/NQ-CP", "2010-12-27", "2010-12-27"),
]
LABELS = {"1": {"32"}, "2": {"32"}, "3": {"1"}}


def test_explicit_number_after_law_name_beats_date_choice():
    index = CitationIndex(DOCS, LABELS)
    cites, _ = index.extract("Theo Điều 32 Luật Viên chức số 58/2010/QH12 quy định", "2026-08-01")
    assert [c["doc_id"] for c in cites] == ["1"]
    cites, _ = index.extract("Theo Điều 32 Luật Viên chức quy định", "2026-08-01")
    assert [c["doc_id"] for c in cites] == [
        "2"
    ]  # không có số hiệu: chọn bản hiệu lực tại ngày đăng


def test_old_style_number_needs_matching_issue_year_and_unresolved_is_not_reassigned():
    index = CitationIndex(DOCS, LABELS)
    cites, unresolved = index.extract(
        "Điều 1 Nghị quyết số 68/NQ-CP ngày 1/7/2021 của Chính phủ", "2021-07-02"
    )
    assert cites == [] and unresolved[0]["reason"] == "DOC_NOT_IN_CORPUS"


def test_truncated_number_and_mistyped_date_still_resolve():
    docs = [
        _doc(
            "10",
            "141/2026/NĐ-CP",
            "Nghị định",
            "Nghị định 141/2026/NĐ-CP",
            "2026-01-05",
            "2026-02-01",
        ),
        _doc(
            "11",
            "154/2025/NĐ-CP",
            "Nghị định",
            "Nghị định 154/2025/NĐ-CP",
            "2025-06-15",
            "2025-06-15",
        ),
        _doc(
            "12",
            "01/2025/TT-BNV",
            "Thông tư",
            "Thông tư 01/2025/TT-BNV",
            "2025-01-01",
            "2025-01-01",
        ),
        _doc(
            "13",
            "01/2025/TT-BYT",
            "Thông tư",
            "Thông tư 01/2025/TT-BYT",
            "2025-01-01",
            "2025-01-01",
        ),
    ]
    index = CitationIndex(docs, {"10": {"5"}, "11": {"2"}, "12": {"1"}, "13": {"1"}})
    cites, _ = index.extract("Theo Điều 5 Nghị định số 141/2026/NĐ quy định", "2026-06-01")
    assert [c["doc_id"] for c in cites] == ["10"]  # số hiệu viết cụt, chỉ một văn bản đầy đủ
    cites, _ = index.extract(
        "Điều 2 Nghị định số 154/2025/NĐ-CP ngày 15/6/2024 quy định", "2026-06-01"
    )
    assert [c["doc_id"] for c in cites] == ["11"]  # năm ngày gõ nhầm, số hiệu đã có năm
    cites, unresolved = index.extract("Điều 1 Thông tư số 01/2025/TT quy định", "2026-06-01")
    assert cites == [] and unresolved  # cụt mà khớp hai văn bản thì không đoán
