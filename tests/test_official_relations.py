from labor_law_rag.official.legal_relations.relations import document_relations


def test_relations_keep_type_target_and_unknown_codes():
    record = {
        "docNum": "01/2003/NĐ-CP",
        "references": [
            {"referenceType": 12, "targetDocument": {"id": "93", "docNum": "93/1998/NĐ-CP"}},
            {"referenceType": 99, "targetDocument": {"id": "7"}, "referenceProvisions": [{"x": 1}]},
        ],
    }
    edges = document_relations("21782", record)
    assert [e["type"] for e in edges] == ["REPLACES", "TYPE_99"]
    assert edges[0]["target_number"] == "93/1998/NĐ-CP" and edges[0]["source_id"] == "21782"
    assert edges[1]["provisions"] == [{"x": 1}]


def test_missing_references_gives_no_edges():
    assert document_relations("1", {}) == []
