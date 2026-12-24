from labor_law_rag.official.retrieval.graph import DocGraph


def test_expand_is_bidirectional_weighted_and_skips_seeds():
    edges = [
        {"source_id": "a", "target_id": "b", "type": "AMENDS"},
        {"source_id": "c", "target_id": "a", "type": "LEGAL_BASIS"},
        {"source_id": "a", "target_id": "d", "type": "UNKNOWN_TYPE"},
    ]
    graph = DocGraph(edges)
    out = graph.expand({"a": 1.0})
    assert out == {"b": 0.5, "c": 0.25}  # AMENDS 1.0 x 0.5; LEGAL_BASIS 0.5 x 0.5; loại lạ bị bỏ
    assert graph.expand({"a": 1.0, "b": 0.5}).keys() == {"c"}
    assert graph.expand({"a": 1.0}, limit=1) == {"b": 0.5}


def test_scope_restricts_nodes():
    edges = [{"source_id": "a", "target_id": "b", "type": "AMENDS"}]
    assert DocGraph(edges, scope={"a"}).expand({"a": 1.0}) == {}
