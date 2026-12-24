"""Nguồn bổ sung cùng văn bản (`official/context_expand.py`)."""

import time

import pytest

from labor_law_rag.official.evidence_selection.context_expand import (
    ArticleIndex,
    expansion_candidates,
    is_definition_article,
    is_transition_article,
    same_doc_references,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("theo Điều 5 Nghị định này.", ["5"]),
        ("tại khoản 2 Điều 5 của Luật này", ["5"]),
        ("các điều 5, 6 và 7 của Nghị định này", ["5", "6", "7"]),
        ("quy định tại Điều 5, Điều 6 Thông tư này", ["5", "6"]),
        ("từ Điều 5 đến Điều 7 Nghị định này", ["5", "6", "7"]),
        ("từ Điều 5 đến Điều 90 Bộ luật này", ["5", "90"]),
        ("khoản 1 Điều 5a Thông tư liên tịch này", ["5a"]),
        ("điểm a khoản 1 Điều 8 và khoản 2 Điều 9 của Quyết định này", ["8", "9"]),
        ("ĐIỀU 12 NGHỊ QUYẾT NÀY", ["12"]),
        ("Điều 9 Pháp lệnh này; Điều 9 Pháp lệnh này", ["9"]),
        ("quy định tại Điều này", []),
        ("theo Điều 5 của Bộ luật Lao động", []),
        ("theo Điều 5 Nghị định số 145/2020/NĐ-CP", []),
        ("Điều 3. Nội dung\nKhông viện dẫn.", []),
        ("Điều 4 của Luật Việc làm và Điều 9 Nghị định này", ["9"]),
        ("Điều 2 Nghị định này", []),
        # trong đoạn trích sửa đổi, "Luật này" chỉ văn bản bị sửa
        ("như sau:\n1. Sửa đổi khoản 2 Điều 5:\n“2. Theo Điều 12 Nghị định này.”", []),
        ("Sửa đổi Điều 5 thành: “Theo Điều 8 của Luật này.”", []),
        ('Bộ luật Lao động quy định: "Theo Điều 5 của Bộ luật này".', []),
        ("được hiểu như sau: “công dân”.\n2. Theo Điều 8 Nghị định này.", ["8"]),
        ("gồm “a “b” c Điều 4 Luật này” và Điều 6 Luật này", ["6"]),
        ("Các trường hợp quy định tại Điều 5\nNghị định này quy định chi tiết", []),
        ('Sửa đổi Điều 270 như sau:\n"5. Theo khoản 1 Điều 266 của Luật này."', []),
        ("theo Điều 7 Nghị định này; sửa đổi như sau: “c) tại Điều 17 Nghị định này”", ["7"]),
    ],
)
def test_same_doc_references(text, expected):
    assert same_doc_references(text, "2") == expected


def test_heading_detectors():
    assert is_definition_article("Giải thích từ ngữ")
    assert not is_definition_article("Phạm vi điều chỉnh")
    assert is_transition_article("Điều khoản CHUYỂN TIẾP")
    assert not is_transition_article(None)
    assert not is_definition_article(None)


DOCS = {"d": ["1", "2", "3", "9"], "e": ["1"]}
HEADINGS = {"d:2": "Giải thích từ ngữ", "d:9": "Quy định chuyển tiếp", "e:1": "Giải thích từ ngữ"}
TEXTS = {
    "d:1": "xem Điều 3 Nghị định này và Điều 9 Nghị định này",
    "d:3": "xem Điều 1 Nghị định này",
}


def test_expansion_order_and_dedup():
    out = expansion_candidates(["d:1", "d:3"], TEXTS, HEADINGS, DOCS)
    assert out == [("d:9", "reference", "d:1"), ("d:2", "definition", "d:1")]
    only = expansion_candidates(["d:1"], TEXTS, HEADINGS, DOCS, sources=("transition",))
    assert only == [("d:9", "transition", "d:1")]


def test_expansion_ignores_missing_article():
    out = expansion_candidates(
        ["d:1"], {"d:1": "Điều 99 Nghị định này"}, HEADINGS, DOCS, sources=("reference",)
    )
    assert out == []


def test_expansion_unknown_source_raises():
    with pytest.raises(ValueError, match="nguồn"):
        expansion_candidates(["d:1"], TEXTS, HEADINGS, DOCS, sources=("khac",))


def test_long_unterminated_chain_is_fast():
    # chuỗi dài không kết thúc bằng "này" từng gây quay lui theo cấp số nhân
    text = "theo Điều " + ", ".join(str(n) for n in range(1, 400)) + " của Luật Việc làm"
    start = time.perf_counter()
    assert same_doc_references(text, "0") == []
    assert time.perf_counter() - start < 1.0


def _unit(article, part, text, valid_to=None):
    doc, label = article.split(":")
    return {
        "unit_id": f"{doc}:article:{label}#{part}",
        "provision_id": f"{doc}:article:{label}",
        "doc_id": doc,
        "part": part,
        "heading": "",
        "text_raw": text,
        "retrieval_text": text,
        "valid_from": "2000-01-01",
        "valid_to": valid_to,
    }


def _index():
    return ArticleIndex.from_units(
        [
            _unit("d:1", 1, "và Điều 3 Nghị định này"),
            _unit("d:1", 0, "xem Điều 2 Nghị định này"),
            _unit("d:2", 0, "hai cũ", valid_to="2001-01-01"),
            _unit("d:2", 1, "hai mới"),
            _unit("d:3", 0, "ba", valid_to="2001-01-01"),
            _unit("e:1", 0, "ngoài phạm vi"),
        ],
        docs={"d"},
    )


def test_index_joins_parts_in_order_and_filters_docs():
    index = _index()
    assert index.text_of["d:1"] == "xem Điều 2 Nghị định này\nvà Điều 3 Nghị định này"
    assert index.articles_of_doc == {"d": ["1", "2", "3"]}
    assert "e:1" not in index.text_of


def test_index_live_unit_is_first_live_part():
    index = _index()
    assert index.live_unit("d:2", "2020-01-01") == "d:article:2#1"
    assert index.live_unit("d:2", None) == "d:article:2#0"
    assert index.live_unit("d:3", "2020-01-01") is None
    assert index.live_unit("d:99", None) is None


def test_index_live_references_drop_expired_and_masked():
    index = _index()
    assert index.live_references("d:1", "2020-01-01") == [("d:2", "d:article:2#1")]
    assert index.live_references("d:1", "2000-06-01", mask=["d:2"]) == [("d:3", "d:article:3#0")]
