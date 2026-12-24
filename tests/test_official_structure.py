from labor_law_rag.official.corpus.structure import parse_articles, parse_provisions

HTML = (
    "<div><p>Chương I</p><p>NHỮNG QUY ĐỊNH CHUNG</p>"
    "<p>Điều 1. Phạm vi điều chỉnh</p><p>Nghị định này quy định.</p>"
    "<p>Điều 2</p><p>Đối tượng áp dụng</p>"
    "<p>1. Người lao động:</p><p>a) làm việc theo hợp đồng;</p><p>b) cán bộ.</p>"
    "<p>2. Người sử dụng lao động.</p>"
    "<p>Điều 3. Sửa đổi</p><p>1. Sửa đổi Điều 5 như sau:</p><p>''Điều 5. Nội dung cũ</p>"
    "<p>1. Khoản trích dẫn.</p></div>"
)


def test_parses_chapter_articles_clauses_points_and_keeps_quoted_article_inside():
    arts = parse_articles(HTML)
    assert [a["label"] for a in arts] == ["1", "2", "3"]
    assert arts[0]["heading"] == "Phạm vi điều chỉnh" and arts[0]["chapter"]["title"].startswith(
        "NHỮNG"
    )
    assert arts[1]["heading"] == "Đối tượng áp dụng"  # tiêu đề ở đoạn kế
    assert [c["label"] for c in arts[1]["clauses"]] == ["1", "2"]
    assert [p["label"] for p in arts[1]["clauses"][0]["points"]] == ["a", "b"]
    assert "Điều 5. Nội dung cũ" in arts[2]["text"]  # trích dẫn không thành Điều mới


def test_fallback_to_roman_sections_then_whole_document():
    sections = parse_provisions(
        "<div><p>THÔNG TƯ</p><p>I. QUY ĐỊNH CHUNG</p><p>1. Đối tượng áp dụng.</p>"
        "<p>II. TỔ CHỨC THỰC HIỆN</p><p>1. Hiệu lực thi hành.</p></div>"
    )
    assert [(p["kind"], p["label"]) for p in sections] == [("section", "I"), ("section", "II")]
    whole = parse_provisions("<div><p>" + "Nội dung hướng dẫn không chia mục. " * 10 + "</p></div>")
    assert [(p["kind"], p["label"]) for p in whole] == [("whole", "doc")]
