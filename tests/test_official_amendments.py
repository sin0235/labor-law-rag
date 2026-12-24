from labor_law_rag.official.legal_relations.amendments import amendment_edges
from labor_law_rag.official.legal_relations.citations import CitationIndex


def _doc(i, number, kind, title, issue):
    return {
        "id": i,
        "number": number,
        "doc_type": kind,
        "title": title,
        "issue_date": issue,
        "valid_from": issue,
        "valid_to": None,
        "end_known": True,
    }


DOCS = [
    _doc("A", "115/2020/NĐ-CP", "Nghị định", "Nghị định 115/2020/NĐ-CP", "2020-09-25"),
    _doc("B", "85/2023/NĐ-CP", "Nghị định", "Nghị định 85/2023/NĐ-CP", "2023-11-23"),
]
LABELS = {"A": {"5", "21", "22"}, "B": {"1"}}
LEAD = "Điều 1. Sửa đổi, bổ sung một số điều của Nghị định số 115/2020/NĐ-CP\n"


def _edges(text, own="B"):
    return amendment_edges(CitationIndex(DOCS, LABELS), text, "2023-11-23", own)


def test_numbered_items_give_article_level_edges_and_actions():
    text = (
        LEAD
        + "1. Sửa đổi, bổ sung khoản 2 Điều 5 như sau:\n“2. Nội dung mới.”\n"
        + "2. Bãi bỏ Điều 22.\n"
        + "3. Bổ sung Điều 21a vào sau Điều 21 như sau:\n“Điều 21a. Mới”\n"
    )
    got = {(e["action"], e["target_label"]) for e in _edges(text)}
    assert got == {("AMEND", "5"), ("REPEAL", "22"), ("INSERT", "21a")}


def test_quoted_numbered_lines_and_self_targets_and_transitional_articles_are_ignored():
    quoted = (
        LEAD
        + "1. Sửa đổi Điều 5 như sau:\n“Điều 5. Mới\n2. Sửa đổi Điều 21 như sau:\n3. Bãi bỏ Điều 22”\n"
    )
    assert {e["target_label"] for e in _edges(quoted)} == {"5"}
    assert _edges(LEAD + "1. Sửa đổi Điều 5 như sau:", own="A") == []
    assert (
        _edges(
            "Điều 5. Điều khoản chuyển tiếp\nCác hồ sơ theo Nghị định số 115/2020/NĐ-CP vẫn áp dụng"
        )
        == []
    )


def test_single_sentence_article_uses_the_article_after_its_own_heading():
    text = "Điều 7. Sửa đổi Điều 21 Nghị định số 115/2020/NĐ-CP ngày 25 tháng 9 năm 2020 của Chính phủ như sau:"
    assert [(e["action"], e["target_label"]) for e in _edges(text)] == [("AMEND", "21")]
