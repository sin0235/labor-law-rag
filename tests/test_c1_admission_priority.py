"""Relevance của seed phải đứng trước ID khi hai nhóm cùng hoàn thành yêu cầu."""

from labor_law_rag.retrieval.c1_pipeline import C1Pipeline


def test_admission_uses_seed_relevance_before_path_id_at_the_candidate_budget():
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


def test_admission_preserves_a_direct_whole_target_before_filling_relevance_slots():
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
