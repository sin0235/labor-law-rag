"""Relevance của seed phải đứng trước ID khi hai nhóm cùng hoàn thành yêu cầu."""

from labor_law_rag.retrieval import c1_pipeline
from labor_law_rag.retrieval.c1_pipeline import C1Pipeline


def test_admission_uses_seed_relevance_before_path_id_at_the_candidate_budget(monkeypatch):
    monkeypatch.setattr(c1_pipeline, "_PRE_RERANK_BUDGET", 100)
    issue = "issue-1"
    plan = {
        "issues": [
            {"issue_id": issue, "required_evidence_roles": ["DIRECT_RULE", "CONDITION_EXCEPTION"]}
        ]
    }
    pool = {
        f"seed-{i}": {
            "source_entity_id": f"seed-{i}",
            "fusion_rank": i + 1,
            "fusion_score": 3 / (61 + i),
            "issue_roles": {issue: ["DIRECT_RULE"]},
            "graph_rank": {},
        }
        for i in range(100)
    }
    for target in ("weak-link", "strong-link"):
        pool[target] = {
            "source_entity_id": target,
            "fusion_rank": None,
            "fusion_score": 0.0,
            "issue_roles": {issue: ["CONDITION_EXCEPTION"]},
            "graph_rank": {issue: 1},
        }
    packets = [
        {
            "issue_id": issue,
            "paths": [
                {
                    "path_id": path_id,
                    "node_refs": [
                        {"entity_type": "PROVISION_VERSION", "entity_id": sid} for sid in members
                    ],
                }
                for path_id, members in (
                    ("a-weak", ["seed-99", "weak-link"]),
                    ("z-strong", ["seed-0", "strong-link"]),
                )
            ],
        }
    ]
    pipeline = C1Pipeline.__new__(C1Pipeline)
    selected = pipeline._admit_full_candidates(plan, packets, pool)
    ids = [row["source_entity_id"] for row in selected]
    assert len(ids) == len(set(ids)) == 100
    assert ids[:2] == ["seed-0", "strong-link"]
    assert "weak-link" not in ids
    packets[0]["paths"][0]["path_id"], packets[0]["paths"][1]["path_id"] = "z-weak", "a-strong"
    assert [
        r["source_entity_id"] for r in pipeline._admit_full_candidates(plan, packets, pool)
    ] == ids


def test_admission_preserves_a_direct_whole_target_before_filling_relevance_slots(monkeypatch):
    monkeypatch.setattr(c1_pipeline, "_PRE_RERANK_BUDGET", 100)
    issue = "I1"
    plan = {
        "issues": [
            {
                "issue_id": issue,
                "required_evidence_roles": ["SOURCE_CONTENT"],
                "explicit_provision_refs": [{"document_number": "01/TEST", "path": ["ARTICLE:9"]}],
            }
        ]
    }
    pool = {
        f"seed-{i}": {
            "source_entity_id": f"seed-{i}",
            "unit_id": f"seed-{i}",
            "fusion_rank": i + 1,
            "fusion_score": 1 / (61 + i),
            "issue_roles": {issue: ["SOURCE_CONTENT"]},
            "graph_rank": {},
        }
        for i in range(100)
    }
    pool["target"] = {
        "source_entity_id": "target",
        "unit_id": "target",
        "fusion_rank": None,
        "fusion_score": 0.0,
        "issue_roles": {issue: ["SOURCE_CONTENT"]},
        "graph_rank": {issue: 101},
    }
    nodes = [
        {
            "evidence_id": sid,
            "unit_id": sid,
            "source_entity_id": sid,
            "unit_type": "PROVISION_VERSION",
        }
        for sid in pool
    ]
    packets = [{"issue_id": issue, "evidence_nodes": nodes, "paths": []}]
    pipeline = C1Pipeline.__new__(C1Pipeline)
    pipeline.metadata_by_unit_id = {
        sid: {
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "01/TEST"},
            "structure": {"path": ["ARTICLE:9" if sid == "target" else "ARTICLE:1"]},
        }
        for sid in pool
    }
    selected = pipeline._admit_full_candidates(plan, packets, pool)
    assert len(selected) == 100
    assert selected[0]["source_entity_id"] == "target"
    assert "seed-99" not in {row["source_entity_id"] for row in selected}


def test_admission_budget_is_200_and_skips_contextual_or_non_pool_targets():
    assert c1_pipeline._PRE_RERANK_BUDGET == 200
    issue = "I1"
    plan = {
        "issues": [
            {
                "issue_id": issue,
                "source_span": {"start": 40, "end": 80, "text": "Ý chính trong span"},
                "required_evidence_roles": ["SOURCE_CONTENT"],
                "explicit_provision_refs": [
                    {
                        "document_number": "01/TEST",
                        "path": ["ARTICLE:9"],
                        "source_span": {"start": 5, "end": 18, "text": "Điều 9 01/TEST"},
                    },
                    {
                        "document_number": "01/TEST",
                        "path": ["ARTICLE:10"],
                        "source_span": {"start": 45, "end": 60, "text": "Điều 10 01/TEST"},
                    },
                ],
            }
        ]
    }
    pool = {
        f"seed-{i:03}": {
            "source_entity_id": f"seed-{i:03}",
            "unit_id": f"seed-{i:03}",
            "fusion_rank": i + 1,
            "fusion_score": 1 / (61 + i),
            "issue_roles": {issue: ["SOURCE_CONTENT"]},
            "graph_rank": {},
        }
        for i in range(210)
    }
    nodes = [
        *[
            {
                "evidence_id": sid,
                "unit_id": sid,
                "source_entity_id": sid,
                "unit_type": "PROVISION_VERSION",
            }
            for sid in pool
        ],
        {
            "evidence_id": "non-pool-target",
            "unit_id": "non-pool-target",
            "source_entity_id": "non-pool-target",
            "unit_type": "PROVISION_VERSION",
        },
        {
            "evidence_id": "contextual-only",
            "unit_id": "contextual-only",
            "source_entity_id": "seed-205",
            "unit_type": "PROVISION_VERSION",
        },
    ]
    packets = [{"issue_id": issue, "evidence_nodes": nodes, "paths": []}]
    pipeline = C1Pipeline.__new__(C1Pipeline)
    pipeline.metadata_by_unit_id = {
        **{
            sid: {
                "unit_type": "PROVISION_VERSION",
                "document": {"number": "01/TEST"},
                "structure": {"path": ["ARTICLE:1"]},
            }
            for sid in pool
        },
        "non-pool-target": {
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "01/TEST"},
            "structure": {"path": ["ARTICLE:10"]},
        },
        "contextual-only": {
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "01/TEST"},
            "structure": {"path": ["ARTICLE:9"]},
        },
    }

    selected = pipeline._admit_full_candidates(plan, packets, pool)
    selected_ids = {row["source_entity_id"] for row in selected}
    assert len(selected) == 200
    assert "seed-205" not in selected_ids
    assert "non-pool-target" not in selected_ids
