"""Đối chiếu câu chữ và sơ đồ giữ identity, endpoint và trạng thái nguồn."""

import pytest
from fastapi.testclient import TestClient

from tests.integration.test_corpus_browser import make_pointer, replace_records


def sample(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    replace_records(
        pointer,
        "domain_boundary/domain_temporal_provision_versions.jsonl",
        [
            {
                "version_id": "v2",
                "provision_id": "p1",
                "artifact_id": "a1",
                "text_normalized": "Quy định mới về hợp đồng lao động",
                "verification_status": "CANDIDATE",
            }
        ],
    )
    return CorpusBrowser.from_pointer(pointer)


def test_compare_preserves_text_without_legal_promotion(tmp_path):
    value = sample(tmp_path)
    result = value.compare("p1", "v1", "v2")
    assert result["scope"] == "TEXTUAL_COMPARISON"
    assert result["legal_change_verification"] == "NOT_EVALUATED"
    assert result["changed"] is True
    assert (
        "".join(item["left_text"] for item in result["segments"]) == result["left_version"]["text"]
    )
    assert (
        "".join(item["right_text"] for item in result["segments"])
        == result["right_version"]["text"]
    )
    assert any("mới" in row["right_text"] and row["kind"] != "equal" for row in result["segments"])
    assert result["left_version"]["verification_status"] == "CANDIDATE"
    assert value.compare("p1", "v1", "v1")["changed"] is False
    with pytest.raises(KeyError):
        value.compare("p1", "v1", "missing")


def test_graph_keeps_document_relations_at_document_level(tmp_path):
    value = sample(tmp_path)
    result = value.graph("d1", provision_id="p1", page_size=1)
    assert result["focus_id"] == "p1"
    assert result["total_relations"] == 2
    relations = [edge for edge in result["edges"] if edge["kind"] == "relation"]
    assert len(relations) == 1
    assert relations[0]["source"] == "d1" and relations[0]["target"] == "d1"
    assert relations[0]["verification_status"] == "CANDIDATE"
    assert "start_bound_state" in relations[0] and "end_bound_state" in relations[0]
    assert not any(
        edge["kind"] == "relation" and edge["source"] == "p1" for edge in result["edges"]
    )
    nodes = {row["id"]: row for row in result["nodes"]}
    assert nodes["p1"]["entity_type"] == "PROVISION_IDENTITY"
    assert nodes["d1"]["entity_type"] == "DOCUMENT"
    assert all(edge["source"] in nodes and edge["target"] in nodes for edge in result["edges"])
    next_page = value.graph("d1", provision_id="p1", page_size=1, page=2)
    assert any(edge["source"] == "d2" for edge in next_page["edges"])
    with pytest.raises(ValueError):
        value.graph("d2", provision_id="p1")


def test_repeated_unchanged_words_are_not_marked_as_replacements(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    left = "từ " * 300
    right = "từ " * 150 + "mới " + "từ " * 150
    replace_records(
        pointer,
        "reconstruction/provision_versions.jsonl",
        [
            {
                "version_id": "v1",
                "provision_id": "p1",
                "artifact_id": "a1",
                "text_normalized": left,
            },
            {
                "version_id": "v2",
                "provision_id": "p1",
                "artifact_id": "a1",
                "text_normalized": right,
            },
        ],
    )
    result = CorpusBrowser.from_pointer(pointer).compare("p1", "v1", "v2")
    changes = [row for row in result["segments"] if row["kind"] != "equal"]
    assert changes == [{"kind": "insert", "left_text": "", "right_text": "mới "}]


def test_pathological_comparison_is_rejected_without_approximation(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    replace_records(
        pointer,
        "reconstruction/provision_versions.jsonl",
        [
            {
                "version_id": "v1",
                "provision_id": "p1",
                "artifact_id": "a1",
                "text_normalized": "p " + "a " * 2000 + "x",
            },
            {
                "version_id": "v2",
                "provision_id": "p1",
                "artifact_id": "a1",
                "text_normalized": "q " + "a " * 2000 + "y",
            },
        ],
    )
    with pytest.raises(ValueError, match="lặp"):
        CorpusBrowser.from_pointer(pointer).compare("p1", "v1", "v2")


def test_document_page_routes_and_compare_errors(tmp_path):
    from labor_law_rag.api.server import create_app

    value = sample(tmp_path)
    frontend = tmp_path / "frontend"
    (frontend / "static").mkdir(parents=True)
    (frontend / "index.html").write_text("Accueil")
    (frontend / "document.html").write_text("Trang văn bản")
    with TestClient(create_app(value, frontend, catalog=value)) as client:
        assert client.get("/documents/d1").text == "Trang văn bản"
        assert client.get("/documents/missing").status_code == 404
        assert client.get("/api/documents/d1/graph?page_size=101").status_code == 422
        assert client.get("/api/documents/d1/graph?provision_id=p1").json()["focus_id"] == "p1"
        assert client.get("/api/documents/d2/graph?provision_id=p1").status_code == 422
        response = client.get("/api/provisions/p1/compare?left_version=v1&right_version=v2")
        assert response.status_code == 200 and response.json()["changed"]
        assert (
            client.get(
                "/api/provisions/p1/compare?left_version=v1&right_version=missing"
            ).status_code
            == 404
        )


def test_comparison_rejects_other_identity_and_oversized_text(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    replace_records(
        pointer,
        "reconstruction/provision_identities.jsonl",
        [
            {"provision_id": "p1", "document_id": "d1"},
            {"provision_id": "p2", "document_id": "d2"},
        ],
    )
    replace_records(
        pointer,
        "domain_boundary/domain_temporal_provision_versions.jsonl",
        [
            {"version_id": "v2", "provision_id": "p2", "text_normalized": "Khác identity"},
            {"version_id": "v3", "provision_id": "p1", "text_normalized": "a " * 40001},
        ],
    )
    value = CorpusBrowser.from_pointer(pointer)
    with pytest.raises(ValueError, match="identity"):
        value.compare("p1", "v1", "v2")
    with pytest.raises(ValueError, match="80.000"):
        value.compare("p1", "v1", "v3")
