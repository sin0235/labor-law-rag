"""Text chấm điểm phải khớp index, không lặp lại formatter heading v39 đã bị loại."""

from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content


@pytest.mark.parametrize("header", ["[DOCUMENT] D\n", ""])
def test_reranker_uses_exact_index_text_without_graph_context(header):
    unit = {"unit_id": "uc", "source_entity_id": "child", "text_raw": "Đủ 6 tháng.",
            "retrieval_text": f"{header}[TEXT] Đủ 6 tháng."}
    windows, contexts, sources = c1_content.content_reranker_windows(
        SimpleNamespace(), {"child": unit}, ["child"],
    )
    assert windows == [{"unit_id": "uc", "source_entity_id": "child",
                        "text": unit["retrieval_text"]}]
    assert contexts == {"uc": ["uc"]}
    assert sources == {"uc": []}


@pytest.mark.parametrize("retrieval_text", ["[DOCUMENT] D\n[TEXT] Nội dung khác.", "thiếu marker"])
def test_reranker_rejects_body_different_from_verified_source(retrieval_text):
    unit = {"unit_id": "uc", "source_entity_id": "child", "text_raw": "Đủ 6 tháng.",
            "retrieval_text": retrieval_text}
    with pytest.raises(ValueError, match="body/header nguồn nhất quán"):
        c1_content.content_reranker_windows(SimpleNamespace(), {"child": unit}, ["child"])
