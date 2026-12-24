"""Chuyển selected evidence của corpus v2 sang GeneratorContext (`official/generator_context.py`)."""

import json

import pytest

from labor_law_rag.generation.answer_layer import answer_output_schema
from labor_law_rag.generation.context import validate_generator_context
from labor_law_rag.official.evidence_selection.generator_context import (
    build_generator_context,
    source_url,
)

DOC = {"id": "139264", "number": "45/2019/QH14", "title": "Bộ luật Lao động số 45/2019/QH14"}


def _unit(label="35", part=0, n_parts=1, kind="article"):
    return {
        "unit_id": f"139264:{kind}:{label}#{part}",
        "provision_id": f"139264:{kind}:{label}",
        "doc_id": "139264",
        "kind": kind,
        "part": part,
        "n_parts": n_parts,
        "retrieval_text": "[DOCUMENT] 45/2019/QH14\nĐiều 35. Quyền đơn phương chấm dứt.",
    }


def test_source_url():
    assert source_url(DOC) == (
        "https://vbpl.vn/van-ban/chi-tiet/bo-luat-lao-dong-so-45-2019-qh14--139264"
    )


def test_context_is_valid_and_keeps_selection_order():
    units = [_unit("35"), _unit("36~2")]
    context = build_generator_context("Câu hỏi?", "2024-05-01", units, {"139264": DOC})
    assert validate_generator_context(context)["legal_as_of"] == "2024-05-01"
    assert [r["evidence_id"] for r in context["evidence"]] == ["E1", "E2"]
    assert context["evidence"][1]["citation"] == {
        "document_number": "45/2019/QH14",
        "title": "Bộ luật Lao động số 45/2019/QH14",
        "locator": "Điều 36",
        "version_id": "139264:article:36~2",
        "url": source_url(DOC),
    }
    assert context["evidence"][0]["text"] == units[0]["retrieval_text"]


def test_partial_article_is_marked_in_locator_and_non_article_label():
    context = build_generator_context(
        "Q?", None, [_unit(part=1, n_parts=3), _unit("doc", kind="whole")], {"139264": DOC}
    )
    locators = [r["citation"]["locator"] for r in context["evidence"]]
    assert locators == ["Điều 35 (phần 2/3)", "Toàn văn"]
    assert "legal_as_of" not in context


def test_missing_document_raises():
    with pytest.raises(ValueError, match="139264"):
        build_generator_context("Q?", None, [_unit()], {})


def test_case_facts_from_question_enables_application_claims():
    context = build_generator_context(
        "Tôi làm 5 năm, được gì?", None, [_unit()], {"139264": DOC}, question_as_fact=True
    )
    assert context["case_facts"] == [{"fact_id": "F1", "text": "Tôi làm 5 năm, được gì?"}]
    assert "APPLICATION" in json.dumps(answer_output_schema(context))
