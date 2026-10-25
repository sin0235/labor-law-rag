"""Ngữ cảnh reranker giữ nguyên unit đích và chỉ lấy heading có source binding."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content


def inputs():
    binding = {"node_candidate_id": "s-parent", "document_id": "doc", "artifact_id": "a",
               "artifact_sha256": "a" * 64, "source_content_sha256": "b" * 64,
               "source_element_indexes": [1], "source_locator": "source[1]"}
    row = {**binding, "heading_text": "Điều kiện hưởng trợ cấp"}
    unit = {"unit_id": "uc", "source_entity_id": "child", "text_raw": "Đủ 6 tháng.",
            "retrieval_text": "[DOCUMENT] D\n[TEXT] Đủ 6 tháng.",
            "provenance": {"artifact_id": "a", "artifact_sha256": "a" * 64,
                           "source_content_hash": "b" * 64}}
    graph = SimpleNamespace(nodes={
        ("PROVISION_VERSION", "child"): {"provision_id": "ic"},
        ("PROVISION_IDENTITY", "ip"): {"source_node_candidate_id": "s-parent",
                                       "source_structure_binding": binding},
    }, edges={"p": {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "ip", "proved": True}},
        outgoing={("PROVISION_IDENTITY", "ic"): ["p"]},
        _source_context_structure_rows={"s-parent": [row]})
    return graph, {"child": unit}


def test_heading_context_does_not_need_ancestor_version_or_replace_target(monkeypatch):
    graph, units = inputs()
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda edge, _: edge["proved"])
    windows, context_units, sources = c1_content.content_reranker_windows(graph, units, ["child"])
    assert windows == [{"unit_id": "uc", "source_entity_id": "child",
                        "text": "[DOCUMENT] D\n[STRUCTURAL_CONTEXT]\nĐiều kiện hưởng trợ cấp\n[TEXT] Đủ 6 tháng."}]
    assert context_units == {"uc": ["uc"]}
    assert sources["uc"][0]["node_candidate_id"] == "s-parent"
    assert sources["uc"][0]["text"] == "Điều kiện hưởng trợ cấp"


@pytest.mark.parametrize("failure", ["edge", "artifact", "content_sha", "locator", "ambiguous"])
def test_heading_requires_exact_same_source_binding(monkeypatch, failure):
    graph, units = inputs()
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda edge, _: edge["proved"])
    row = graph._source_context_structure_rows["s-parent"][0]
    if failure == "edge":
        graph.edges["p"]["proved"] = False
    elif failure == "artifact":
        row["artifact_id"] = "other"
    elif failure == "content_sha":
        row["source_content_sha256"] = "c" * 64
    elif failure == "locator":
        row["source_locator"] = "wrong"
    else:
        graph._source_context_structure_rows["s-parent"].append(deepcopy(row))
    windows, _context_units, sources = c1_content.content_reranker_windows(graph, units, ["child"])
    assert windows[0]["text"] == units["child"]["retrieval_text"]
    assert sources == {"uc": []}


def test_context_rejects_retrieval_body_different_from_source(monkeypatch):
    graph, units = inputs()
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda edge, _: edge["proved"])
    units["child"]["retrieval_text"] = "[DOCUMENT] D\n[TEXT] Nội dung khác."
    with pytest.raises(ValueError, match="body/header nguồn nhất quán"):
        c1_content.content_reranker_windows(graph, units, ["child"])


def test_context_keeps_root_to_leaf_order_and_stops_at_cycle(monkeypatch):
    graph, units = inputs()
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda edge, _: edge["proved"])
    parent = deepcopy(graph.nodes["PROVISION_IDENTITY", "ip"])
    parent["source_node_candidate_id"] = "s-root"
    parent["source_structure_binding"]["node_candidate_id"] = "s-root"
    graph.nodes["PROVISION_IDENTITY", "root"] = parent
    graph._source_context_structure_rows["s-root"] = [
        {**parent["source_structure_binding"], "heading_text": "Chương trợ cấp"}
    ]
    graph.edges["root"] = {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "root", "proved": True}
    graph.edges["cycle"] = {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "ic", "proved": True}
    graph.outgoing["PROVISION_IDENTITY", "ip"] = ["root"]
    graph.outgoing["PROVISION_IDENTITY", "root"] = ["cycle"]
    windows, _, sources = c1_content.content_reranker_windows(graph, units, ["child"])
    assert [row["node_candidate_id"] for row in sources["uc"]] == ["s-root", "s-parent"]
    assert "Chương trợ cấp\nĐiều kiện hưởng trợ cấp\n[TEXT] Đủ 6 tháng." in windows[0]["text"]


def test_heading_already_in_target_is_not_repeated(monkeypatch):
    graph, units = inputs()
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda edge, _: edge["proved"])
    graph._source_context_structure_rows["s-parent"][0]["heading_text"] = "Đủ 6 tháng."
    windows, _, sources = c1_content.content_reranker_windows(graph, units, ["child"])
    assert windows[0]["text"] == units["child"]["retrieval_text"]
    assert sources == {"uc": []}
