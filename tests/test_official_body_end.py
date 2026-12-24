import json

from labor_law_rag.official.corpus.body_end import (
    retrim_doc_rows,
    trim_doc_rows,
    trim_provisions,
    trim_row,
)
from labor_law_rag.official.corpus.structure import article_text


def _row(doc, label, intro=(), clauses=(), kind="article", heading="Tiêu đề"):
    art = {"label": label, "heading": heading, "intro": list(intro), "clauses": list(clauses)}
    return {
        "kind": kind,
        "provision_id": f"{doc}:{kind}:{label}",
        "article_key": f"SO::{kind}:{label}",
        "doc_id": doc,
        "doc_number": "SO",
        "label": label,
        "heading": heading,
        "chapter": None,
        "section": None,
        "text": article_text(art),
        "clauses": list(clauses),
    }


def test_recipients_cut_anywhere_but_not_noi_nhan_ho_so():
    keep = _row("d", "2", intro=["Nơi nhận hồ sơ: Sở Nội vụ.", "Nội dung tiếp."])
    assert trim_row(keep, last_in_run=False) == (keep, 0)
    row = _row(
        "d",
        "3",
        clauses=[
            {
                "label": "1",
                "text": "Có hiệu lực từ ngày ký./.\nNơi nhận:\n- Như Điều 3;",
                "points": [],
            },
            {"label": "2", "text": "Rác sau chữ ký.", "points": []},
        ],
    )
    new, removed = trim_row(row, last_in_run=False)
    assert new["text"] == "Điều 3. Tiêu đề\n1. Có hiệu lực từ ngày ký./."
    assert [c["label"] for c in new["clauses"]] == ["1"] and removed > 0
    assert row["text"].startswith(new["text"])


def test_annex_title_cut_only_in_last_article_of_run():
    mid = _row("d", "1", intro=["Ban hành kèm theo Thông tư này:", "PHỤ LỤC I", "Danh mục."])
    assert trim_row(mid, last_in_run=False)[1] == 0
    new, _ = trim_row(mid, last_in_run=True)
    assert new["text"] == "Điều 1. Tiêu đề\nBan hành kèm theo Thông tư này:"
    sentence = _row(
        "d", "1", intro=["Phụ lục I ban hành kèm theo Thông tư này quy định danh mục nghề."]
    )
    assert trim_row(sentence, last_in_run=True)[1] == 0  # câu trong thân văn bản nhắc phụ lục


def test_whole_document_header_is_not_cut():
    text = "\n".join(
        [
            "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
            "Nội dung hướng dẫn dài. " * 20,
            "KT. BỘ TRƯỞNG",
            "Ký",
        ]
    )
    row = {**_row("d", "doc", kind="whole"), "text": "Văn bản\n" + text, "clauses": []}
    new, removed = trim_row(row, last_in_run=True)
    assert "CỘNG HÒA" in new["text"] and "KT. BỘ TRƯỞNG" not in new["text"] and removed > 0


def test_doc_rows_keep_attached_regulation_and_emit_appendix(tmp_path):
    rows = [
        _row("d", "1", intro=["Ban hành kèm theo Quyết định này Quy chế."]),
        _row("d", "2", intro=["Quyết định có hiệu lực./.", "BỘ TRƯỞNG", "QUY CHẾ"]),
        _row("d", "1~2", intro=["Quy chế điều chỉnh việc A."]),
    ]
    out, stats = trim_doc_rows(rows)
    assert [r["provision_id"] for r in out] == [
        "d:article:1",
        "d:article:2",
        "d:appendix:article-2",
        "d:article:1~2",
    ]
    assert out[1]["text"] == "Điều 2. Tiêu đề\nQuyết định có hiệu lực./."
    assert out[2]["text"] == "BỘ TRƯỞNG\nQUY CHẾ" and out[2]["trimmed_from"] == "d:article:2"
    assert out[3] == rows[2] and stats["provisions_trimmed"] == 1
    src = tmp_path / "p.jsonl"
    src.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    summary = trim_provisions(src, tmp_path / "out.jsonl")
    assert summary["provisions"] == 3 and summary["provisions_trimmed"] == 1


def test_loose_rules_cut_signature_blocks_and_blank_recipients_but_keep_prose():
    sig = _row(
        "d",
        "9",
        intro=[
            "Quyết định này có hiệu lực từ ngày ký.",
            "CHỦ TỊCH QUỐC HỘI (Đã ký) Nguyễn Thị Kim Ngân",
        ],
    )
    new, removed = trim_row(sig, last_in_run=True)
    assert new["text"].endswith("từ ngày ký.") and removed > 0
    kt = _row("d", "9", intro=["Thi hành Quyết định này.", "TM. Chính phủ", "Thủ tướng"])
    assert trim_row(kt, last_in_run=True)[0]["text"].endswith("Thi hành Quyết định này.")
    assert trim_row(kt, last_in_run=False)[1] == 0  # chữ ký chỉ cắt ở Điều cuối dãy
    blank = _row("d", "9", intro=["Nội dung.", "Nơi nhận: ……….", "Người ký"])
    assert trim_row(blank, last_in_run=False)[0]["text"].endswith("Nội dung.")
    prose = _row("d", "9", intro=["Nơi nhận: Sở Nội vụ tiếp nhận hồ sơ.", "Tiếp theo."])
    assert trim_row(prose, last_in_run=False)[1] == 0
    title = _row(
        "d",
        "9",
        intro=["Nội dung.", "BỘ TRƯỞNG BỘ NỘI VỤ Đỗ Quang Trung", "Mẫu số 1 ( Báo cáo quý )"],
    )
    assert trim_row(title, last_in_run=True)[0]["text"].endswith("Nội dung.")


def test_retrim_ignores_appendix_rows_when_checking_run_and_merges_extra_text():
    first = _row("d", "1", intro=["Nội dung Điều 1.", "PHỤ LỤC I", "Danh mục nhắc giữa thân."])
    last = _row("d", "2", intro=["Điều cuối.", "BỘ TRƯỞNG (Đã ký) Nguyễn Văn A"])
    appendix_of_first = {
        "kind": "appendix",
        "provision_id": "d:appendix:article-1",
        "trimmed_from": first["provision_id"],
        "text": "Rác cũ.",
    }
    rows = [first, appendix_of_first, last]
    out, stats = retrim_doc_rows(rows)
    by_id = {r["provision_id"]: r for r in out}
    assert (
        by_id["d:article:1"]["text"] == first["text"]
    )  # Điều 1 không phải cuối dãy: PHỤ LỤC giữa thân không bị cắt
    assert by_id["d:appendix:article-1"]["text"] == "Rác cũ."
    assert by_id["d:article:2"]["text"].endswith("Điều cuối.")
    assert "BỘ TRƯỞNG" in by_id["d:appendix:article-2"]["text"] and stats["retrimmed"] == 1
    assert [r["provision_id"] for r in out] == [
        "d:article:1",
        "d:appendix:article-1",
        "d:article:2",
        "d:appendix:article-2",
    ]
