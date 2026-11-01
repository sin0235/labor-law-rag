"""Reranker dùng nội dung nguồn đầy đủ, giữ binding và không lặp metadata index."""

from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content


@pytest.mark.parametrize("header", ["[DOCUMENT] D\n", ""])
def test_reranker_uses_exact_index_text_without_graph_context(header):
    unit = {
        "unit_id": "uc",
        "source_entity_id": "child",
        "text_raw": "Đủ 6 tháng.",
        "retrieval_text": f"{header}[TEXT] Đủ 6 tháng.",
        "provenance": {"artifact_id": "a"},
    }
    windows, contexts, sources = c1_content.content_reranker_windows(
        SimpleNamespace(nodes={}),
        {"child": unit},
        ["child"],
    )
    assert windows == [
        {"unit_id": "uc", "source_entity_id": "child", "text": unit["retrieval_text"]}
    ]
    assert contexts == {"uc": ["uc"]}
    assert sources["uc"][0]["source_entity_id"] == "child"


@pytest.mark.parametrize("retrieval_text", ["[DOCUMENT] D\n[TEXT] Nội dung khác.", "thiếu marker"])
def test_reranker_rejects_body_different_from_verified_source(retrieval_text):
    unit = {
        "unit_id": "uc",
        "source_entity_id": "child",
        "text_raw": "Đủ 6 tháng.",
        "retrieval_text": retrieval_text,
        "provenance": {"artifact_id": "a"},
    }
    with pytest.raises(ValueError, match="body/header nguồn nhất quán"):
        c1_content.content_reranker_windows(SimpleNamespace(nodes={}), {"child": unit}, ["child"])


def test_reranker_preserves_source_context_when_graph_parent_is_missing():
    sources = [{"kind": "DIRECT_CONTENT", "text": "Điều kiện hưởng trợ cấp"}]
    unit = {
        "unit_id": "uc",
        "source_entity_id": "child",
        "text_raw": "Đủ 6 tháng.",
        "retrieval_text": "[DOCUMENT] D\n[STRUCTURAL_CONTEXT]\nĐiều kiện hưởng trợ cấp\n[TEXT] Đủ 6 tháng.",
        "structural_context_sources": sources,
        "provenance": {"artifact_id": "a"},
    }
    windows, contexts, proof = c1_content.content_reranker_windows(
        SimpleNamespace(nodes={}), {"child": unit}, ["child"]
    )
    assert windows[0]["text"] == unit["retrieval_text"]
    assert proof["uc"][0]["source_entity_id"] == "child"
    metadata = {"uc": {**unit, "structure": {"path": ["ARTICLE:3", "CLAUSE:1"]}}}
    frames = c1_content.canonical_content_windows(windows[0], contexts["uc"], metadata)
    assert "Điều kiện hưởng trợ cấp" in frames[0]["text"]
    assert "Đủ 6 tháng." in frames[0]["text"]
    unit.pop("structural_context_sources")
    with pytest.raises(ValueError, match="context index thiếu"):
        c1_content.content_reranker_windows(SimpleNamespace(nodes={}), {"child": unit}, ["child"])


def test_reranker_keeps_source_bound_context_once_without_parent_passage(monkeypatch):
    outer, lead_in = "Điều kiện hưởng trợ cấp", "Người đủ điều kiện hưởng trợ cấp:"
    parent = {
        "unit_id": "up",
        "source_entity_id": "parent",
        "text_raw": lead_in,
        "retrieval_text": f"[DOCUMENT] D\n[STRUCTURAL_CONTEXT]\n{outer}\n[TEXT] {lead_in}",
        "structural_context_sources": [{"kind": "HEADING", "text": outer}],
        "provenance": {"artifact_id": "a"},
    }
    child = {
        "unit_id": "uc",
        "source_entity_id": "child",
        "text_raw": "Đủ 6 tháng.",
        "retrieval_text": f"[DOCUMENT] D\n[STRUCTURAL_CONTEXT]\n{outer}\n{lead_in}\n[TEXT] Đủ 6 tháng.",
        "structural_context_sources": [
            {"kind": "HEADING", "text": outer},
            {"kind": "DIRECT_CONTENT", "text": lead_in},
        ],
        "provenance": {"artifact_id": "a"},
    }
    monkeypatch.setattr(c1_content, "content_unit_chain", lambda *args: [parent, child])
    windows, contexts, _ = c1_content.content_reranker_windows(
        SimpleNamespace(nodes={}),
        {"parent": parent, "child": child},
        ["child"],
    )
    assert contexts == {"uc": ["uc"]}
    assert windows[0]["text"] == child["retrieval_text"]
    assert windows[0]["text"].count(outer) == windows[0]["text"].count(lead_in) == 1


@pytest.mark.parametrize("field_target", [False, True])
@pytest.mark.parametrize("appendix_contains_form", [False, True])
def test_form_context_does_not_include_other_forms_appendix_body(
    monkeypatch,
    field_target,
    appendix_contains_form,
):
    from labor_law_rag.generation.source_content import select_content_context

    unrelated = "THÔNG TIN VỀ VIỆC THÔNG BÁO TÌM KIẾM VIỆC LÀM HẰNG THÁNG"
    field = "Lý do đề nghị bảo lưu thời gian đóng bảo hiểm thất nghiệp."
    form = "ĐỀ NGHỊ KHÔNG HƯỞNG TRỢ CẤP THẤT NGHIỆP: " + field
    paths = {
        "appendix": ["APPENDIX:A"],
        "form": ["APPENDIX:A", "FORM:08"],
        "field": ["APPENDIX:A", "FORM:08", "FORM_FIELD:1"],
    }
    bodies = {
        "appendix": unrelated + (" " + form if appendix_contains_form else ""),
        "form": form,
        "field": field,
    }
    units = {
        sid: {
            "unit_id": sid,
            "source_entity_id": sid,
            "text_raw": body,
            "retrieval_text": "[DOCUMENT] D\n[STRUCTURE] "
            + " > ".join(paths[sid])
            + "\n[TEXT] "
            + body,
            "provenance": {"artifact_id": "a"},
        }
        for sid, body in bodies.items()
    }
    form_heading = "ĐỀ NGHỊ KHÔNG HƯỞNG TRỢ CẤP THẤT NGHIỆP:"
    units["field"]["structural_context_sources"] = [{"kind": "HEADING", "text": form_heading}]
    units["field"]["retrieval_text"] = (
        "[DOCUMENT] D\n[STRUCTURE] "
        + " > ".join(paths["field"])
        + "\n[STRUCTURAL_CONTEXT]\n"
        + form_heading
        + "\n[TEXT] "
        + field
    )
    nodes, edges, outgoing = {}, {}, {}
    for sid in units:
        nodes["PROVISION_VERSION", sid] = {"provision_id": "i:" + sid}
        nodes["PROVISION_IDENTITY", "i:" + sid] = {"structural_type": paths[sid][-1].split(":")[0]}
        edges["v:" + sid] = {"edge_type": "HAS_VERSION", "target_entity_id": sid}
        outgoing["PROVISION_IDENTITY", "i:" + sid] = ["v:" + sid]
    for child, parent in (("field", "form"), ("form", "appendix")):
        edges["p:" + child] = {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "i:" + parent}
        outgoing["PROVISION_IDENTITY", "i:" + child].append("p:" + child)
    graph = SimpleNamespace(nodes=nodes, edges=edges, outgoing=outgoing)
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda *args: True)
    monkeypatch.setattr(c1_content, "_content_units", lambda _: units)
    target = "field" if field_target else "form"
    windows, contexts, _ = c1_content.content_reranker_windows(graph, units, [target])
    metadata = {sid: {**unit, "structure": {"path": paths[sid]}} for sid, unit in units.items()}
    frames = c1_content.canonical_content_windows(windows[0], contexts[target], metadata)
    assert contexts[target] == [target]
    assert all(
        unrelated not in row["text"] and field in row["text"] and form_heading in row["text"]
        for row in frames
    )
    from tests.test_source_content_generation import _native_selection_fixture

    engine, result = _native_selection_fixture(units, [target], question="Hỏi", graph=graph)
    monkeypatch.undo()
    generator = SimpleNamespace(
        count_evidence_tokens=lambda context: sum(
            len(row["text"].split()) for row in context["evidence"]
        )
    )
    selected = select_content_context(engine, "C1", "Hỏi", result, generator)
    assert [row["unit_id"] for row in selected["citation_sources"].values()] == [target]
    assert next(iter(selected["citation_sources"].values()))["source_text"] == bodies[target]
    assert all(unrelated not in row["text"] for row in selected["context"]["evidence"])
