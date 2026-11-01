"""Phép chiếu kết quả thô của kernel eval sang checkpoint cấp Điều."""

from scripts.project_eval_results import project


def _metadata():
    return [
        {
            "unit_id": "u1",
            "unit_type": "PROVISION_VERSION",
            "source_entity_id": "s1",
            "document": {"number": "45/2013/NĐ-CP"},
            "structure": {"path": ["CHAPTER:I", "ARTICLE:10"]},
        }
    ]


def test_completed_row_is_projected_to_article_keys_and_failure_stays_empty():
    candidate = {"unit_id": "u1", "source_entity_id": "s1"}
    rows = [
        {
            "panel": "p",
            "system": "C1",
            "query_id": "q",
            "run_status": "COMPLETED",
            "retrieval": {
                "fused_candidates": [candidate],
                "reranked_candidates": [candidate],
                "query_plan": {"legal_as_of": "2026-09-04"},
            },
        },
        {
            "panel": "p",
            "system": "B0",
            "query_id": "q",
            "run_status": "RUN_FAILURE",
            "retrieval": {},
        },
    ]
    done, failed = project(rows, {"B0": _metadata(), "C1": _metadata()})
    assert done["retrieval"] == {
        "pre_rerank": ["45/2013/NĐ-CP::article:10"],
        "post_rerank": ["45/2013/NĐ-CP::article:10"],
    }
    assert done["result"]["query_plan"]["legal_as_of"] == "2026-09-04"
    assert failed["retrieval"] == {"pre_rerank": [], "post_rerank": []}
