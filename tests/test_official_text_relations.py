from labor_law_rag.official.legal_relations.text_relations import Index, norm_number, text_relations

DOCS = [
    {
        "id": "1",
        "number": "01/2003/NĐ-CP",
        "doc_type": "Nghị định",
        "issue_date": "2003-01-09",
        "title": "t",
    },
    {
        "id": "2",
        "number": "93/1998/NĐ-CP",
        "doc_type": "Nghị định",
        "issue_date": "1998-11-12",
        "title": "t",
    },
    {
        "id": "3",
        "number": "12/CP",
        "doc_type": "Nghị định",
        "issue_date": "1995-01-26",
        "title": "t",
    },
    {
        "id": "4",
        "number": "35/2001/QH10",
        "doc_type": "Luật",
        "issue_date": "2001-12-25",
        "title": "Luật Tổ chức Chính phủ",
    },
]
HTML = (
    "<div><p>NGHỊ ĐỊNH Về việc sửa đổi Điều lệ ban hành kèm theo Nghị định số 12/CP</p>"
    "<p>Căn cứ Luật Tổ chức Chính phủ ngày 25 tháng 12 năm 2001;</p>"
    "<p>Điều 1. Sửa đổi một số điều.</p>"
    "<p>Bãi bỏ Nghị định số 93/1998/NĐ-CP ngày 12 tháng 11 năm 1998.</p></div>"
)


def test_number_normalization_unifies_case_and_eth():
    assert norm_number("01/2001/TTLT/BLÐTBXH-BTC") == norm_number("01/2001/ttlt/blđtbxh-btc")


def test_extracts_typed_edges_from_title_basis_and_body():
    edges = text_relations(DOCS[0], HTML, Index(DOCS))
    got = {(e["target_id"], e["type"], e["part"]) for e in edges}
    assert ("3", "AMENDS", "title") in got  # số hiệu trong tiêu đề sửa đổi
    assert ("4", "LEGAL_BASIS", "basis") in got  # chỉ có tên luật và ngày, không số hiệu
    assert ("2", "REPEALS", "body") in got
    assert all(e["target_id"] != "1" for e in edges)  # không tự trỏ về mình
