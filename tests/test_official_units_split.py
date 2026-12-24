"""Tách Điều dài thành unit (official/units.split_text), sửa 22/11/2026."""

from labor_law_rag.official.corpus import units


def _row(head, clauses, text=None):
    body = "\n".join(
        [
            f"{c['label']}. {c['text']}"
            + "".join(f"\n{p['label']}) {p['text']}" for p in c["points"])
            for c in clauses
        ]
    )
    return {"text": text or f"{head}\n{body}", "clauses": clauses}


def test_head_never_alone_even_when_first_clause_is_long():
    head = "Điều 58. Thông báo thay đổi cổ đông"
    long_clause = "Câu thứ nhất về hồ sơ. " * 80  # khoảng 1.840 ký tự
    row = _row(
        head,
        [
            {"label": "1", "text": long_clause, "points": []},
            {"label": "2", "text": "Ngắn.", "points": []},
        ],
    )
    parts = units.split_text(row)
    assert parts[0].startswith(head) and len(parts[0]) > len(head) + 10
    assert all(len(p) <= units.MAX_CHARS for p in parts)


def test_long_block_cut_at_sentence_or_point_boundary():
    clause = {
        "label": "1",
        "text": "Câu dài về điều kiện. " * 50,
        "points": [{"label": "a", "text": "điểm a " * 150}],
    }
    parts = units.split_text(_row("Điều 1. Tên", [clause]))
    for prev in parts[:-1]:
        assert prev.rstrip()[-1] in ".;:?!" or prev.endswith(("a", "a ")) or "\n" not in prev[-2:]
    # mọi phần sau phần đầu không bắt đầu giữa câu kiểu "về điều kiện"
    assert not any(p.startswith("về điều kiện") for p in parts[1:])
    joined = "".join(p.replace("\n", "").replace(" ", "") for p in parts)
    original = _row("Điều 1. Tên", [clause])["text"].replace("\n", "").replace(" ", "")
    assert joined == original  # không mất, không lặp ký tự


def test_short_article_single_part():
    row = _row("Điều 2. Ngắn", [{"label": "1", "text": "Nội dung.", "points": []}])
    assert units.split_text(row) == [row["text"]]


def test_intro_before_first_clause_is_kept_when_split():
    """23/11/2026: Điều dài có câu dẫn trước khoản 1 từng mất câu dẫn khi chia unit."""
    head = "Điều 3. Giải thích từ ngữ\nTrong Nghị định này, các từ ngữ dưới đây được hiểu như sau:"
    clauses = [
        {"label": str(i), "text": "Định nghĩa dài. " * 20, "points": []} for i in range(1, 6)
    ]
    row = _row(head, clauses)
    parts = units.split_text(row)
    assert len(parts) > 1 and parts[0].startswith(head)
    joined = "".join(p.replace("\n", "").replace(" ", "") for p in parts)
    assert joined == row["text"].replace("\n", "").replace(" ", "")


def test_header_drops_repeated_label_suffix():
    """Nhãn lặp `1~2` là khóa nội bộ, không được vào văn bản mã hóa (rà r8, 23/11/2026)."""
    from labor_law_rag.official.corpus.units import header

    doc = {"number": "SO", "title": "Tên"}
    row = {
        "kind": "article",
        "provision_id": "d:article:1~2",
        "heading": "Đối tượng",
        "chapter": None,
        "section": None,
    }
    assert "[ARTICLE] Điều 1. Đối tượng" in header(doc, row)
    assert "~" not in header(doc, row)
    assert "[ARTICLE] Điều 12a. X" in header(
        doc, {**row, "provision_id": "d:article:12a", "heading": "X"}
    )
