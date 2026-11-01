"""Kiểm mẫu số coverage độc lập output; câu thiếu nhãn không thành ca âm."""

import copy

import pytest

from labor_law_rag.evaluation.cohort_sources import strict_json
from labor_law_rag.evaluation.source_gold import build_source_gold
from labor_law_rag.evaluation.source_scoring import gold_label_coverage
from tests.integration.test_source_gold import _fixture


def test_gold_coverage_keeps_unlabeled_queries_and_uncertain_fact_states(tmp_path):
    dataset, pack_path, _pack = _fixture(tmp_path)
    output = tmp_path / "gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    labels = [strict_json(line) for line in (output / "labels.jsonl").read_bytes().splitlines()]
    clauses = strict_json((output / "clauses.json").read_bytes())
    queries = [{"query_id": "q"}, {"query_id": "not_labeled"}]
    coverage = gold_label_coverage(queries, labels, clauses)
    assert coverage["source_queries"] == 2 and coverage["gold_queries"] == 1
    assert coverage["label_gap_query_ids"] == ["not_labeled"]
    assert coverage["facets"]["MISSING_FACT_NEGATIVE"]["queries"] == 1
    assert coverage["facets"]["DAY_PRECISION"]["families"] == 1
    uncertain = copy.deepcopy(labels)
    uncertain[0]["issues"][0]["fact_requirements"][0]["state"] = "UNKNOWN"
    changed = gold_label_coverage(queries, uncertain, clauses)
    assert changed["facets"]["MISSING_FACT_NEGATIVE"]["queries"] == 0
    assert changed["facets"]["FACT_REQUIREMENT_UNCLASSIFIED"]["queries"] == 1
    assert changed["comprehensive_evaluation_ready"] is False
    two_sources = copy.deepcopy(clauses)
    first, second = list(two_sources)[:2]
    two_sources[second]["source"]["sha256"] = "d" * 64
    alternatives = copy.deepcopy(labels)
    alternatives[0]["issues"][0]["alternative_evidence_sets"] = [
        [
            {"clause_id": first, "role": "DIRECT_RULE"},
            {"clause_id": second, "role": "CONDITION_EXCEPTION"},
        ]
    ]
    same_document = gold_label_coverage(queries, alternatives, two_sources)
    assert same_document["facets"]["CROSS_DOCUMENT_OBLIGATION"]["queries"] == 0
    two_sources[second]["document_number"] = "45/2019/QH14"
    different = gold_label_coverage(queries, alternatives, two_sources)
    assert different["facets"]["CROSS_DOCUMENT_OBLIGATION"]["queries"] == 1
    with pytest.raises(ValueError, match="ID"):
        gold_label_coverage(queries, labels * 2, clauses)
