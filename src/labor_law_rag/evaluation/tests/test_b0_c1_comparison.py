"""Kiểm thử contract so sánh bằng fixture tổng hợp, không phải benchmark gold."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.evaluation.b0_c1_comparison import (
    ComparisonError,
    _document_aliases_sha256,
    _load_frozen_applicability_policy,
    _plan_hash,
    _validate_c1_response_binding,
    _validate_query_rows,
    _verify_c1_graph,
    freeze_comparison_inputs,
    join_frozen_coverage,
    run_paired_retrieval,
    validate_full_c1_result,
)
from labor_law_rag.retrieval.query_compiler import compile_query, document_aliases_sha256
from labor_law_rag.temporal.eligibility import query_plan_sha256

_DENSE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
_TOKENIZER_REVISION = "4da05a8edb55c6046cce958586c33b61da07bb79"


def _write_json(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    path.write_text(payload, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    )
    path.write_text(payload, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha(char: str) -> str:
    return char * 64


def _fixture(tmp_path: Path) -> dict:
    root = tmp_path / "fixture"
    b0_units = root / "b0" / "logical_retrieval_units.jsonl"
    c1_units = root / "c1" / "logical_retrieval_units.jsonl"
    coverage_path = root / "b0" / "source_coverage.jsonl"
    _write_jsonl(
        b0_units,
        [{"unit_type": "PROVISION_VERSION", "source_entity_id": "article-1"}],
    )
    _write_jsonl(
        c1_units,
        [
            {"unit_type": "PROVISION_VERSION", "source_entity_id": "provision-mapped"},
            {"unit_type": "PROVISION_VERSION", "source_entity_id": "provision-outside"},
        ],
    )
    _write_jsonl(
        coverage_path,
        [
            {
                "source_version_id": "provision-mapped",
                "source_membership": "C1_P1_LOGICAL_UNITS",
                "status": "MAPPED",
                "article_version_ids": ["article-1"],
            },
            {
                "source_version_id": "provision-outside",
                "source_membership": "C1_P1_LOGICAL_UNITS",
                "status": "OUTSIDE_ARTICLE_SCOPE",
                "article_version_ids": [],
            },
        ],
    )
    aliases = {"01/2020/LL": ["Luật mẫu"]}
    compiler_path = Path(__file__).parents[2] / "retrieval" / "query_compiler.py"
    graph_config_path = Path(__file__).parents[4] / "configs" / "retrieval" / "c1_full.json"
    alias_hash = document_aliases_sha256(aliases)
    c1_units_hash = hashlib.sha256(c1_units.read_bytes()).hexdigest()
    graph_project = root / "graph_project"
    graph_project.mkdir(parents=True)
    (graph_project / "pyproject.toml").write_text("[project]\nname='fixture'\n", encoding="utf-8")
    graph_input = graph_project / "source.json"
    _write_json(graph_input, {"fixture": True})
    graph_dir = graph_project / "artifacts" / "c1-content-graph"
    output_hashes = {}
    for filename in (
        "graph_nodes.jsonl",
        "graph_edges.jsonl",
        "adjacency_by_source.jsonl",
        "adjacency_by_target.jsonl",
        "rejected_and_unresolved_ledger.jsonl",
    ):
        output_hashes[filename] = _write_jsonl(graph_dir / filename, [])
    graph_manifest = {
        "status": "SUCCEEDED",
        "snapshot_cutoff": "2026-09-04",
        "graph_role": "CONTENT_QUERY_SCOPED",
        "normative_graph_status": "NOT_CERTIFIED",
        "logical_units_sha256": c1_units_hash,
        "source_roots": [graph_project.resolve().as_posix()],
        "input_hashes": {
            graph_input.resolve().as_posix(): hashlib.sha256(graph_input.read_bytes()).hexdigest()
        },
        "output_sha256": output_hashes,
    }
    _write_json(graph_dir / "manifest.json", graph_manifest)
    _write_json(graph_dir / "run.json", graph_manifest)
    graph_binding = _verify_c1_graph(
        graph_dir,
        project_root=graph_project,
        config_path=graph_config_path,
        logical_units_sha256=c1_units_hash,
    )
    binding = {
        "schema_version": "b0-c1-binding.v1",
        "status": "INDEX_BINDINGS_VERIFIED_AWAITING_FROZEN_BENCHMARK",
        "snapshot_cutoff": "2026-09-04",
        "common_source_binding": {
            "status": "VERIFIED_SAME_C1_LOGICAL_SOURCE",
            "logical_units_sha256": c1_units_hash,
        },
        "coverage_reconciliation": {"exact_c1_provision_set_match": True},
        "shared_document_aliases": {
            "source": "FIXTURE_ONLY",
            "map": aliases,
            "sha256": alias_hash,
            "source_manifest_hashes": {},
        },
        "query_compiler": {
            "source_api": "labor_law_rag.retrieval.query_compiler.compile_query.v1",
            "source_path": compiler_path.resolve().as_posix(),
            "source_sha256": hashlib.sha256(compiler_path.read_bytes()).hexdigest(),
            "document_aliases_sha256": alias_hash,
        },
        "c1_graph_binding": graph_binding,
        "models_and_budgets": {
            "dense": {"name": "BAAI/bge-m3", "revision": _DENSE_REVISION},
            "reranker": {
                "name": "BAAI/bge-reranker-v2-m3",
                "revision": _RERANKER_REVISION,
            },
            "context_tokenizer": {
                "name": "Qwen/Qwen3-8B-AWQ",
                "revision": _TOKENIZER_REVISION,
            },
            "context_token_budget": None,
            "context_token_budget_status": "MUST_BE_BOUND_BY_FROZEN_PROTOCOL_BEFORE_RUN",
            "per_channel_candidate_cap": 100,
            "fused_candidate_cap": 100,
            "reranker_max_length": 1024,
            "reranker_batch_size": 4,
        },
        "b0": {
            "logical_units": {
                "path": b0_units.resolve().as_posix(),
                "sha256": hashlib.sha256(b0_units.read_bytes()).hexdigest(),
            },
            "run": {"sha256": _sha("5")},
            "source_coverage": {
                "path": coverage_path.resolve().as_posix(),
                "sha256": hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
                "coverage_report_sha256": _sha("6"),
            },
            "channels": {
                name: {"sha256": _sha(str(index))}
                for index, name in enumerate(("metadata", "sparse", "dense"), 7)
            },
        },
        "c1": {
            "logical_units": {
                "path": c1_units.resolve().as_posix(),
                "sha256": hashlib.sha256(c1_units.read_bytes()).hexdigest(),
            },
            "manifest": {"sha256": _sha("a")},
            "channels": {
                name: {"manifest_sha256": _sha(str(index))}
                for index, name in enumerate(("metadata", "sparse", "dense"), 1)
            },
        },
    }
    binding_path = root / "binding.json"
    _write_json(binding_path, binding)

    query_rows = []
    for query_id, question in (("q1", "Câu hỏi một"), ("q2", "Câu hỏi hai")):
        plan = compile_query(question, legal_as_of="2026-09-04", document_aliases=aliases)
        query_rows.append(
            {
                "query_id": query_id,
                "question": question,
                "legal_as_of": "2026-09-04",
                "query_plan_sha256": query_plan_sha256(plan),
                "query_plan_source": binding["query_compiler"]["source_api"],
            }
        )
    query_path = root / "queries.jsonl"
    gold_path = root / "gold.jsonl"
    evidence_path = root / "evidence.jsonl"
    query_hash = _write_jsonl(query_path, query_rows)
    gold_rows = []
    evidence_rows = []
    for query in query_rows:
        gold_rows.append(
            {
                "query_id": query["query_id"],
                "relevant_articles": ["article-1"],
                "article_grades": {"article-1": 2},
                "ndcg_relevance_mode": "graded",
                "complete_article_sets": [["article-1"]],
            }
        )
        evidence_rows.append(
            {
                "query_id": query["query_id"],
                "evidence_entities": [
                    {"entity_type": "PROVISION_VERSION", "entity_id": "provision-mapped"}
                ],
                "paths": [
                    {
                        "path_id": f"path-{query['query_id']}",
                        "node_refs": [
                            {
                                "entity_type": "PROVISION_VERSION",
                                "entity_id": "provision-mapped",
                            }
                        ],
                    }
                ],
            }
        )
    gold_hash = _write_jsonl(gold_path, gold_rows)
    evidence_hash = _write_jsonl(evidence_path, evidence_rows)
    review_path = root / "review.json"
    _write_json(
        review_path,
        {
            "status": "HUMAN_REVIEWED",
            "reviewer": "Fixture Reviewer",
            "reviewed_at": "2026-10-02T00:00:00Z",
            "protocol_version": "synthetic-test-only",
            "queries_sha256": query_hash,
            "gold_sha256": gold_hash,
            "evidence_sha256": evidence_hash,
        },
    )
    frozen_path = root / "frozen.json"
    frozen = freeze_comparison_inputs(
        binding_receipt_path=binding_path,
        query_path=query_path,
        gold_path=gold_path,
        evidence_path=evidence_path,
        review_receipt_path=review_path,
        output_path=frozen_path,
        context_token_budget=4096,
    )
    assert frozen["applicability_policy_binding"] == {
        "source": "AUTO_ORDINARY",
        "rules": None,
    }
    join_path = root / "coverage_join.json"
    join_frozen_coverage(
        frozen_manifest_path=frozen_path,
        b0_coverage_path=coverage_path,
        b0_units_path=b0_units,
        c1_units_path=c1_units,
        output_path=join_path,
    )
    return {
        "root": root,
        "binding": binding,
        "binding_path": binding_path,
        "frozen_path": frozen_path,
        "join_path": join_path,
        "query_rows": query_rows,
        "aliases": aliases,
        "b0_units": b0_units,
        "c1_units": c1_units,
        "coverage_path": coverage_path,
    }


def _full_c1(
    plan: dict,
    candidate_id: str,
    aliases_hash: str,
    c1_units: Path,
    graph_manifest_sha256: str,
    graph_config_sha256: str,
) -> dict:
    return {
        "system": "C1",
        "scope": "FULL_C1_RETRIEVAL",
        "status": "ANSWERED",
        "end_stage": "EVIDENCE_SET",
        "snapshot_cutoff": "2026-09-04",
        "stages": [
            "QUERY_COMPILER",
            "ELIGIBILITY",
            "CHANNELS",
            "FUSION",
            "GRAPH_EXPANSION",
            "RERANKER",
            "EVIDENCE_SELECTION",
            "CONTEXT_PROJECTION",
        ],
        "query_plan": plan,
        "query_compiler": {"document_aliases_sha256": aliases_hash},
        "graph_expansion": {"status": "OK"},
        "evidence_packet": {"status": "OK", "issue_packets": []},
        "reranked_candidates": [{"source_entity_id": candidate_id, "reranker_score": 0.9}],
        "context": {"token_count": 20, "token_budget": 4096},
        "context_token_budget": 4096,
        "applicability": {
            "source": "AUTO_ORDINARY",
            "rules_sha256": None,
            "evaluations": [],
        },
        "models": {
            "dense": {"name": "BAAI/bge-m3", "revision": _DENSE_REVISION},
            "reranker": {
                "name": "BAAI/bge-reranker-v2-m3",
                "revision": _RERANKER_REVISION,
                "max_length": 1024,
                "batch_size": 4,
            },
            "context_tokenizer": {
                "name": "Qwen/Qwen3-8B-AWQ",
                "revision": _TOKENIZER_REVISION,
            },
        },
        "index_input_hashes": {
            "provision_manifest_sha256": _sha("a"),
            "logical_retrieval_units_sha256": hashlib.sha256(c1_units.read_bytes()).hexdigest(),
            "channel_manifests": {
                name: {"manifest_sha256": _sha(str(index))}
                for index, name in enumerate(("metadata", "sparse", "dense"), 1)
            },
        },
        "graph_binding": {
            "graph_role": "CONTENT_QUERY_SCOPED",
            "normative_graph_status": "NOT_CERTIFIED",
            "logical_units_sha256": hashlib.sha256(c1_units.read_bytes()).hexdigest(),
            "manifest_sha256": graph_manifest_sha256,
            "config_sha256": graph_config_sha256,
        },
    }


def test_alias_hash_uses_shared_query_compiler_canonicalization():
    aliases = {"B": ["Tên B", "Tên B"], "A": ["Tên A"]}
    reordered = {"A": ["Tên A"], "B": ["Tên B"]}
    assert _document_aliases_sha256(aliases) == document_aliases_sha256(reordered)


def test_query_input_rejects_gold_and_query_plan_hash_is_canonical():
    with pytest.raises(ComparisonError, match="QUERY_GOLD_LEAKAGE_OR_SCHEMA_ERROR"):
        _validate_query_rows(
            [
                {
                    "query_id": "q1",
                    "question": "Câu hỏi",
                    "query_plan_sha256": _sha("b"),
                    "query_plan_source": "compiler.v1",
                    "gold": {"relevant_articles": ["a"]},
                }
            ]
        )
    plan = {"question": "Câu hỏi", "issues": []}
    assert _plan_hash({"query_plan": plan}, "q1") == query_plan_sha256(plan)


def test_freeze_recompiles_query_plan_with_shared_aliases(tmp_path: Path):
    fixture = _fixture(tmp_path)
    query_path = fixture["root"] / "queries.jsonl"
    rows = [json.loads(line) for line in query_path.read_text(encoding="utf-8").splitlines()]
    rows[0]["query_plan_sha256"] = _sha("f")
    _write_jsonl(query_path, rows)
    with pytest.raises(ComparisonError, match="FROZEN_QUERY_PLAN_HASH_MISMATCH"):
        freeze_comparison_inputs(
            binding_receipt_path=fixture["binding_path"],
            query_path=query_path,
            gold_path=fixture["root"] / "gold.jsonl",
            evidence_path=fixture["root"] / "evidence.jsonl",
            review_receipt_path=fixture["root"] / "review.json",
            output_path=fixture["root"] / "invalid_freeze.json",
            context_token_budget=4096,
        )


def test_freeze_binds_rules_raw_hash_and_producer_digest(tmp_path: Path):
    fixture = _fixture(tmp_path)
    rules = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "logical_units_sha256": fixture["binding"]["c1"]["logical_units"]["sha256"],
        "policies": [],
    }
    rules_path = fixture["root"] / "applicability_rules.json"
    rules_sha = _write_json(rules_path, rules)
    frozen_path = fixture["root"] / "frozen_with_rules.json"
    frozen = freeze_comparison_inputs(
        binding_receipt_path=fixture["binding_path"],
        query_path=fixture["root"] / "queries.jsonl",
        gold_path=fixture["root"] / "gold.jsonl",
        evidence_path=fixture["root"] / "evidence.jsonl",
        review_receipt_path=fixture["root"] / "review.json",
        output_path=frozen_path,
        context_token_budget=4096,
        applicability_rules_path=rules_path,
    )
    applicability_policy = frozen["applicability_policy_binding"]
    assert applicability_policy["source"] == "RULES"
    assert applicability_policy["rules"]["file_sha256"] == rules_sha
    assert applicability_policy["rules"]["rules_sha256"] == query_plan_sha256(rules)
    loaded_policy, loaded_rules = _load_frozen_applicability_policy(frozen, fixture["binding"])
    assert loaded_policy == applicability_policy
    assert loaded_rules == rules

    rules["policies"].append({"invalid": True})
    _write_json(rules_path, rules)
    with pytest.raises(ComparisonError, match="APPLICABILITY_RULES_FILE_HASH_MISMATCH"):
        _load_frozen_applicability_policy(frozen, fixture["binding"])


def test_c1_response_must_report_the_frozen_applicability_policy(tmp_path: Path):
    fixture = _fixture(tmp_path)
    query = fixture["query_rows"][0]
    plan = compile_query(
        query["question"],
        legal_as_of=query["legal_as_of"],
        document_aliases=fixture["aliases"],
    )
    response = _full_c1(
        plan,
        "provision-mapped",
        fixture["binding"]["shared_document_aliases"]["sha256"],
        fixture["c1_units"],
        fixture["binding"]["c1_graph_binding"]["manifest"]["sha256"],
        fixture["binding"]["c1_graph_binding"]["config"]["sha256"],
    )
    policy = {"source": "AUTO_ORDINARY", "rules": None}
    _validate_c1_response_binding(
        response,
        fixture["binding"],
        4096,
        fixture["binding"]["shared_document_aliases"]["sha256"],
        policy,
        "q1",
    )
    response["applicability"]["source"] = "RULES"
    with pytest.raises(ComparisonError, match="C1_APPLICABILITY_POLICY_BINDING_MISMATCH"):
        _validate_c1_response_binding(
            response,
            fixture["binding"],
            4096,
            fixture["binding"]["shared_document_aliases"]["sha256"],
            policy,
            "q1",
        )
    rules_hash = _sha("c")
    rules_policy = {
        "source": "RULES",
        "rules": {"rules_sha256": rules_hash},
    }
    response["applicability"] = {"source": "RULES", "rules_sha256": rules_hash}
    _validate_c1_response_binding(
        response,
        fixture["binding"],
        4096,
        fixture["binding"]["shared_document_aliases"]["sha256"],
        rules_policy,
        "q1",
    )
    response["applicability"]["rules_sha256"] = _sha("d")
    with pytest.raises(ComparisonError, match="C1_APPLICABILITY_POLICY_BINDING_MISMATCH"):
        _validate_c1_response_binding(
            response,
            fixture["binding"],
            4096,
            fixture["binding"]["shared_document_aliases"]["sha256"],
            rules_policy,
            "q1",
        )


def test_full_c1_validator_rejects_seed_and_accepts_legitimate_early_exit():
    with pytest.raises(ComparisonError, match="C1_FULL_PIPELINE_REQUIRED"):
        validate_full_c1_result(
            {"system": "C1", "scope": "SEED_RETRIEVAL", "stages": []}, query_id="q1"
        )
    result = {
        "system": "C1",
        "scope": "FULL_C1_RETRIEVAL",
        "status": "NEED_TIME_CLARIFICATION",
        "end_stage": "QUERY_COMPILER",
        "stages": ["QUERY_COMPILER"],
        "reranked_candidates": [],
    }
    assert validate_full_c1_result(result, query_id="q1") == "EARLY_EXIT"


def test_full_c1_selector_insufficient_evidence_is_not_treated_as_early_exit(
    tmp_path: Path,
):
    fixture = _fixture(tmp_path)
    query = fixture["query_rows"][0]
    plan = compile_query(
        query["question"],
        legal_as_of=query["legal_as_of"],
        document_aliases=fixture["aliases"],
    )
    result = _full_c1(
        plan,
        "provision-mapped",
        fixture["binding"]["shared_document_aliases"]["sha256"],
        fixture["c1_units"],
        fixture["binding"]["c1_graph_binding"]["manifest"]["sha256"],
        fixture["binding"]["c1_graph_binding"]["config"]["sha256"],
    )
    result["status"] = "INSUFFICIENT_EVIDENCE"
    assert validate_full_c1_result(result, query_id="q1") == "FULL_RESULT"


def test_coverage_join_preserves_all_gold_evidence_refs_and_rejects_other_units(
    tmp_path: Path,
):
    fixture = _fixture(tmp_path)
    report = json.loads(fixture["join_path"].read_text(encoding="utf-8"))
    assert report["query_denominator_preserved"] is True
    assert report["query_count"] == 2
    first = report["queries"][0]
    origins = {row["origin"] for row in first["gold_references"]}
    assert "article_grades" in origins
    assert "complete_article_sets[0]" in origins
    assert "evidence_paths[0].node_refs" in origins
    assert first["evidence_paths"] == [
        {
            "path_id": "path-q1",
            "node_refs": [{"entity_type": "PROVISION_VERSION", "entity_id": "provision-mapped"}],
        }
    ]
    with pytest.raises(ComparisonError, match="COVERAGE_INPUT_BINDING_MISMATCH"):
        join_frozen_coverage(
            frozen_manifest_path=fixture["frozen_path"],
            b0_coverage_path=fixture["coverage_path"],
            b0_units_path=fixture["c1_units"],
            c1_units_path=fixture["c1_units"],
            output_path=fixture["root"] / "wrong_join.json",
        )


def test_paired_run_uses_shared_aliases_and_keeps_unmapped_case_in_denominator(
    tmp_path: Path,
):
    fixture = _fixture(tmp_path)
    results_path = fixture["root"] / "retrieval.jsonl"
    metrics_path = fixture["root"] / "metrics.json"
    rules = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "logical_units_sha256": fixture["binding"]["c1"]["logical_units"]["sha256"],
        "policies": [],
    }
    rules_path = fixture["root"] / "applicability_rules.json"
    rules_sha = _write_json(rules_path, rules)
    frozen_path = fixture["root"] / "frozen_with_rules.json"
    freeze_comparison_inputs(
        binding_receipt_path=fixture["binding_path"],
        query_path=fixture["root"] / "queries.jsonl",
        gold_path=fixture["root"] / "gold.jsonl",
        evidence_path=fixture["root"] / "evidence.jsonl",
        review_receipt_path=fixture["root"] / "review.json",
        output_path=frozen_path,
        context_token_budget=4096,
        applicability_rules_path=rules_path,
    )
    join_path = fixture["root"] / "coverage_join_with_rules.json"
    join_frozen_coverage(
        frozen_manifest_path=frozen_path,
        b0_coverage_path=fixture["coverage_path"],
        b0_units_path=fixture["b0_units"],
        c1_units_path=fixture["c1_units"],
        output_path=join_path,
    )
    expected_ids = {row["question"]: row["query_id"] for row in fixture["query_rows"]}
    plans = {
        row["question"]: compile_query(
            row["question"], legal_as_of=row["legal_as_of"], document_aliases=fixture["aliases"]
        )
        for row in fixture["query_rows"]
    }
    seen = []
    binding = fixture["binding"]
    aliases_hash = binding["shared_document_aliases"]["sha256"]
    b0_hashes = {
        "logical_retrieval_units_sha256": binding["b0"]["logical_units"]["sha256"],
        "run_json_sha256": binding["b0"]["run"]["sha256"],
        "coverage_report_sha256": binding["b0"]["source_coverage"]["coverage_report_sha256"],
        "metadata_index_manifest_sha256": binding["b0"]["channels"]["metadata"]["sha256"],
        "sparse_manifest_sha256": binding["b0"]["channels"]["sparse"]["sha256"],
        "dense_manifest_sha256": binding["b0"]["channels"]["dense"]["sha256"],
    }

    def b0_retrieve(**kwargs):
        assert not results_path.exists()
        assert kwargs["document_aliases"] == fixture["aliases"]
        assert "applicability_rules" not in kwargs
        assert "gold" not in kwargs and "query_id" not in kwargs
        seen.append(("B0", kwargs))
        plan = plans[kwargs["question"]]
        return {
            "system": "B0",
            "snapshot_cutoff": "2026-09-04",
            "query_plan": plan,
            "query_compiler": {"document_aliases_sha256": aliases_hash},
            "reranked_candidates": [{"source_entity_id": "article-1", "reranker_score": 0.9}],
            "context": {"token_count": 20, "token_budget": 4096},
            "models": {
                "dense": {"name": "BAAI/bge-m3", "revision": _DENSE_REVISION},
                "reranker": {
                    "name": "BAAI/bge-reranker-v2-m3",
                    "revision": _RERANKER_REVISION,
                    "max_length": 1024,
                    "batch_size": 4,
                },
                "context_tokenizer": {
                    "name": "Qwen/Qwen3-8B-AWQ",
                    "revision": _TOKENIZER_REVISION,
                },
                "context_token_budget": 4096,
            },
            "index_input_hashes": b0_hashes,
        }

    def c1_retrieve(**kwargs):
        assert not results_path.exists()
        assert kwargs["document_aliases"] == fixture["aliases"]
        assert kwargs["applicability_rules"] == rules
        assert "gold" not in kwargs and "query_id" not in kwargs
        seen.append(("C1", kwargs))
        plan = plans[kwargs["question"]]
        candidate_id = (
            "provision-mapped" if expected_ids[kwargs["question"]] == "q1" else "provision-outside"
        )
        graph_binding = fixture["binding"]["c1_graph_binding"]
        result = _full_c1(
            plan,
            candidate_id,
            aliases_hash,
            fixture["c1_units"],
            graph_binding["manifest"]["sha256"],
            graph_binding["config"]["sha256"],
        )
        result["applicability"] = {"source": "RULES", "rules_sha256": query_plan_sha256(rules)}
        return result

    report = run_paired_retrieval(
        frozen_manifest_path=frozen_path,
        coverage_join_path=join_path,
        b0_retrieve=b0_retrieve,
        c1_full_retrieve=c1_retrieve,
        output_results_path=results_path,
        output_metrics_path=metrics_path,
    )
    assert len(seen) == 4
    assert results_path.is_file()
    assert report["query_count"] == 2
    assert report["query_denominator_preserved"] is True
    assert report["applicability_policy_binding"]["rules"]["file_sha256"] == rules_sha
    assert all(system == "C1" or "applicability_rules" not in query for system, query in seen)
    assert report["status"] == "INCOMPLETE_FROZEN_QUERY_DENOMINATOR"
    assert report["aggregates"]["B0"]["article_recall@10"]["denominator"] == 2
    assert report["aggregates"]["C1"]["article_recall@10"]["status"] == "NOT_COMPUTED"
    assert report["per_query"][1]["c1_unmapped_candidate_count"] == 1
