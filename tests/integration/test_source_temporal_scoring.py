from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from labor_law_rag.evaluation import source_families, source_gold, source_temporal_scoring
from labor_law_rag.evaluation.cohort_sources import canonical, digest, strict_json
from labor_law_rag.evaluation.source_temporal_scoring import (
    score_temporal_decisions,
    score_temporal_run,
)
from labor_law_rag.indexing.metadata import build_metadata_index
from labor_law_rag.temporal.eligibility import query_plan_sha256


def _check(candidate, expected, scope, *, day=None, interval=None):
    return {
        "candidate_clause_id": candidate,
        "expected": expected,
        "decision_scope": scope,
        **({"legal_date": day} if day else {"legal_interval": interval}),
    }


def test_unlabeled_temporal_queries_are_reported_without_inflating_decision_denominator():
    labels, predictions, traces, alignment = _fixture()
    unlabeled = deepcopy(labels[0])
    unlabeled["query_id"] = "without-temporal-gold"
    for issue in unlabeled["issues"]:
        issue["temporal_applicability_gold"] = []
    labels.append(unlabeled)
    report = score_temporal_decisions(labels, predictions, traces, alignment)
    assert report["query_count"] == 2
    assert report["temporal_query_count"] == 1
    assert report["systems"]["C1"]["temporal_query_count"] == 1


def _fixture():
    labels = [
        {
            "query_id": "q1",
            "family_id": "family-1",
            "evaluation_role": "TEST",
            "issues": [
                {
                    "issue_id": "gold-case",
                    "question_span": {"start": 0, "end": 10, "text": "Vụ việc A."},
                    "fact_requirements": [{"field": "missing_fact", "state": "UNKNOWN"}],
                    "temporal_applicability_gold": [
                        _check("clause-case", "UNKNOWN", "CASE_APPLICABILITY", day="2020-01-01"),
                        _check("clause-case", "TRUE", "TEMPORAL_VALIDITY", day="2020-01-01"),
                    ],
                },
                {
                    "issue_id": "gold-month",
                    "question_span": {"start": 20, "end": 30, "text": "Vụ việc B."},
                    "temporal_applicability_gold": [
                        _check(
                            "clause-month",
                            "TRUE",
                            "TEMPORAL_VALIDITY",
                            interval={"start": "2020-01-01", "end": "2020-02-01"},
                        ),
                    ],
                },
                {
                    "issue_id": "gold-false",
                    "question_span": {"start": 40, "end": 50, "text": "Vụ việc C."},
                    "temporal_applicability_gold": [
                        _check("clause-false", "FALSE", "CASE_APPLICABILITY", day="2020-03-01"),
                    ],
                },
                {
                    "issue_id": "gold-no-anchor",
                    "question_span": {"start": 60, "end": 70, "text": "Vụ việc D."},
                    "temporal_applicability_gold": [],
                },
            ],
        }
    ]
    plan = {
        "intent": "APPLICABILITY_WITH_FACTS",
        "issues": [
            {
                "issue_id": "native-A",
                "source_span": {"start": 0, "end": 10, "text": "Vụ việc A."},
                "legal_as_of": "2020-01-01",
                "legal_interval": None,
            },
            {
                "issue_id": "native-B",
                "source_span": {"start": 20, "end": 30, "text": "Vụ việc B."},
                "legal_as_of": None,
                "legal_interval": {
                    "start": "2020-01-01",
                    "end": "2020-01-31",
                    "source": "question",
                },
            },
            {
                "issue_id": "native-C",
                "source_span": {"start": 40, "end": 50, "text": "Vụ việc C."},
                "legal_as_of": "2020-03-01",
                "legal_interval": None,
            },
            {
                "issue_id": "native-D",
                "source_span": {"start": 60, "end": 70, "text": "Vụ việc D."},
                "legal_as_of": "2020-04-01",
                "legal_interval": None,
            },
        ],
    }
    decisions = [
        {
            "issue_id": "native-A",
            "source_entity_id": "version-case",
            "status": "UNKNOWN",
            "temporal_validity": {"status": "TRUE", "reason_code": "VERIFIED_INTERVAL"},
        },
        {
            "issue_id": "native-B",
            "source_entity_id": "version-month",
            "status": "TRUE",
            "temporal_validity": {"status": "TRUE", "reason_code": "VERIFIED_INTERVAL"},
        },
        {
            "issue_id": "native-C",
            "source_entity_id": "version-false",
            "status": "FALSE",
            "temporal_validity": {"status": "FALSE", "reason_code": "OUTSIDE_INTERVAL"},
        },
    ]
    bindings = {
        clause: {"status": "SINGLE", "candidate_version_ids": [version]}
        for clause, version in {
            "clause-case": "version-case",
            "clause-month": "version-month",
            "clause-false": "version-false",
        }.items()
    }
    alignment = {
        "namespace": "expand",
        "artifact_kind": "SOURCE_TEMPORAL_VERSION_ALIGNMENT",
        "clause_bindings": {"B0": deepcopy(bindings), "C1": bindings},
    }
    events = [
        {"stage": "QUERY_PLAN", "query_plan": plan},
        {
            "stage": "ELIGIBILITY",
            "eligibility": {
                "query_plan_sha256": query_plan_sha256(plan),
                "decisions": decisions,
            },
        },
    ]
    predictions: list[dict[str, Any]] = [
        {"system": "C1", "query_id": "q1", "run_status": "COMPLETED"}
    ]
    return labels, predictions, {("C1", "q1"): events}, alignment


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return raw


def _cli_fixture(root):
    labels, predictions, traces, alignment = _fixture()
    clauses = {
        key: {"text": f"source text {key}", "article_key": "1/2020/QH14::article:1"}
        for key in alignment["clause_bindings"]["C1"]
    }
    for system_bindings in alignment["clause_bindings"].values():
        for key, binding in system_bindings.items():
            binding["projected_text"] = clauses[key]["text"]
    for prediction in predictions:
        prediction["contexts"] = []
    clauses_raw = canonical(clauses)
    queries = [
        {"query_id": "q1", "question": "Vụ việc A.", "task_mode": "NORMATIVE_QA"},
        {
            "query_id": "q2",
            "question": "Vụ việc A. Bổ sung tình tiết.",
            "task_mode": "NORMATIVE_QA",
        },
        {
            "query_id": "q3",
            "question": "Vụ việc A. Tình huống cha.",
            "task_mode": "NORMATIVE_QA",
        },
    ]
    traces[("C1", "q1")][0]["query_plan"]["question"] = queries[0]["question"]
    traces[("C1", "q1")][1]["eligibility"]["query_plan_sha256"] = query_plan_sha256(
        traces[("C1", "q1")][0]["query_plan"]
    )
    traces["C1", "q2"] = deepcopy(traces[("C1", "q1")])
    traces[("C1", "q2")][0]["query_plan"]["question"] = queries[1]["question"]
    traces[("C1", "q2")][1]["eligibility"]["query_plan_sha256"] = query_plan_sha256(
        traces[("C1", "q2")][0]["query_plan"]
    )
    traces["C1", "q3"] = deepcopy(traces[("C1", "q1")])
    traces[("C1", "q3")][0]["query_plan"]["question"] = queries[2]["question"]
    traces[("C1", "q3")][1]["eligibility"]["query_plan_sha256"] = query_plan_sha256(
        traces[("C1", "q3")][0]["query_plan"]
    )
    for query_id in ("q2", "q3"):
        second_label = deepcopy(labels[0])
        second_label.update(query_id=query_id, family_id=f"legacy-{query_id}")
        labels.append(second_label)
        predictions.append({**predictions[0], "query_id": query_id})
    query_raw = b"".join(canonical(query) for query in queries)
    source_manifest = {
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "setting": "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
        "files_sha256": {"queries.jsonl": digest(query_raw)},
        "counts": {"queries": 3},
    }
    source_raw = canonical(source_manifest)
    dataset = root / "data/source_cohort"
    _write(dataset / "manifest.json", source_raw)
    _write(dataset / "queries.jsonl", query_raw)

    labels_raw = b"".join(canonical(label) for label in labels)
    gold_manifest = {
        "namespace": "expand",
        "artifact_kind": "SOURCE_GROUNDED_GOLD_SUPPLEMENT",
        "schema_version": 2,
        "source_manifest_sha256": digest(source_raw),
        "files_sha256": {
            "assertions.json": "1" * 64,
            "clauses.json": digest(clauses_raw),
            "labels.jsonl": digest(labels_raw),
            "train_exclusions.jsonl": "3" * 64,
        },
    }
    gold_raw = canonical(gold_manifest)
    gold = root / "data/source_gold"
    _write(gold / "manifest.json", gold_raw)
    _write(gold / "labels.jsonl", labels_raw)
    _write(gold / "clauses.json", clauses_raw)

    family = root / "data/processed/expand/family-audit"
    family_roles = [
        {
            "query_id": query_id,
            "family_id": (
                "folded-challenge-family" if query_id in {"q1", "q2"} else "parent-family"
            ),
            "evaluation_role": (
                "DEVELOPMENT_EXPOSED" if query_id in {"q1", "q2"} else "NO_MATCH_DECLARED_INVENTORY"
            ),
        }
        for query_id in ("q1", "q2", "q3")
    ]
    family_payloads = {
        "groups.jsonl": b"".join(
            canonical(
                {
                    "family_id": family_id,
                    "record_ids": record_ids,
                    "exposed": exposed,
                    "exposure_matches": [],
                }
            )
            for family_id, record_ids, exposed in [
                ("folded-challenge-family", ["q1", "q2"], True),
                ("parent-family", ["q3"], False),
            ]
        ),
        "query_roles.jsonl": b"".join(canonical(row) for row in family_roles),
        "train_exclusions.jsonl": b"",
        "gold_ledger.jsonl": b"",
        "additional_edges.jsonl": b"",
    }
    for name, raw in family_payloads.items():
        _write(family / name, raw)
    family_manifest = {
        "namespace": "expand",
        "artifact_kind": "SOURCE_GOLD_FAMILY_AUDIT",
        "status": "FAMILY_CLOSURE_AUDITED",
        "source_manifest_sha256": digest(source_raw),
        "gold_manifest_sha256": digest(gold_raw),
        "files_sha256": {name: digest(raw) for name, raw in family_payloads.items()},
    }
    family_raw = canonical(family_manifest)
    _write(family / "manifest.json", family_raw)

    cutoff = "2025-01-01"
    corpus_dir = root / "data/processed/expand/corpus"
    catalog_path = corpus_dir / "catalog/expanded.json"
    catalog_raw = canonical({"snapshot_cutoff": cutoff})
    _write(catalog_path, catalog_raw)
    corpus_payloads = {"catalog/expanded.json": catalog_raw}
    index_inputs, all_corpus_inputs = {}, {}
    for system, prefix in {"B0": "b0_articles", "C1": "logical_units"}.items():
        unit_text = f"fixture {system}"
        unit = {
            "unit_id": f"unit-{system}",
            "snapshot_cutoff": cutoff,
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": f"source-{system}",
            "unit_type": "PROVISION_VERSION",
            "context_header": "[DOCUMENT] 1/2020/QH14\n[STRUCTURE] ARTICLE:1",
            "text_raw": unit_text,
            "retrieval_text": unit_text,
            "content_hash": digest(unit_text.encode()),
            "verification_status": "SOURCE_VERIFIED",
            "provenance": {"fixture": system},
            "temporal": {"status": "UNKNOWN"},
            "normative_retrieval_eligible": False,
        }
        units_raw = canonical(unit)
        units_relative = f"{prefix}/logical_retrieval_units.jsonl"
        run_relative = f"{prefix}/run.json"
        run_raw = canonical(
            {
                "schema_version": 2,
                "status": "SUCCEEDED",
                "snapshot_cutoff": cutoff,
                "logical_units_run_id": f"run-{system}",
                "catalog_sha256": digest(catalog_raw),
                "output_sha256": {"logical_retrieval_units.jsonl": digest(units_raw)},
            }
        )
        _write(corpus_dir / units_relative, units_raw)
        _write(corpus_dir / run_relative, run_raw)
        corpus_payloads[units_relative] = units_raw
        corpus_payloads[run_relative] = run_raw

        metadata_dir = root / f"artifacts/indexes/expand/{system}/metadata"
        build_metadata_index(corpus_dir / units_relative, catalog_path, metadata_dir, "expand")
        metadata_raw = (metadata_dir / "metadata.jsonl").read_bytes()
        index_raw = (metadata_dir / "index_manifest.json").read_bytes()
        names = {
            "catalog.json": "catalog/expanded.json",
            "logical_retrieval_units.jsonl": units_relative,
            "run.json": run_relative,
        }
        temporal_inputs = {}
        for name, relative in names.items():
            source_path = corpus_dir / relative
            sha = digest(source_path.read_bytes())
            temporal_inputs[name] = {"path": relative, "sha256": sha}
            all_corpus_inputs[relative] = sha
        index_inputs[system] = {
            "metadata_dir": metadata_dir.relative_to(root).as_posix(),
            "index_manifest_sha256": digest(index_raw),
            "metadata_sha256": digest(metadata_raw),
            "logical_retrieval_units_sha256": digest(units_raw),
            "corpus_inputs": temporal_inputs,
        }
    corpus_manifest = {
        "namespace": "expand",
        "snapshot_cutoff": cutoff,
        "files": {name: {"sha256": digest(raw)} for name, raw in corpus_payloads.items()},
    }
    corpus_raw = canonical(corpus_manifest)
    corpus_manifest_path = corpus_dir / "manifest.json"
    _write(corpus_manifest_path, corpus_raw)
    alignment.update(
        {
            "source_cohort_manifest_sha256": digest(source_raw),
            "gold_manifest_sha256": digest(gold_raw),
            "gold_files_sha256": gold_manifest["files_sha256"],
            "corpus_manifest_path": corpus_manifest_path.relative_to(root).as_posix(),
            "corpus_manifest_sha256": digest(corpus_raw),
            "corpus_input_sha256": all_corpus_inputs,
            "index_inputs": index_inputs,
        }
    )
    alignment_raw = canonical(alignment)
    alignment_path = root / "artifacts/alignment/temporal.json"
    _write(alignment_path, alignment_raw)

    run = root / "artifacts/runs/temporal"
    prediction_raw = b"".join(canonical(row) for row in predictions)
    trace_raw = b"".join(
        canonical({"system": "C1", "query_id": query_id, "events": traces[("C1", query_id)]})
        for query_id in ("q1", "q2", "q3")
    )
    _write(run / "predictions.jsonl", prediction_raw)
    _write(run / "consumer_trace.jsonl", trace_raw)
    family_hash = digest(family_raw)
    native_receipt = {
        "namespace": "expand",
        "status": "CONSUMER_RUN_FINISHED",
        "source_manifest_sha256": digest(source_raw),
        "queries_sha256": digest(query_raw),
        "query_count": 3,
        "prediction_count": 3,
        "code_sha256": digest(
            Path(source_temporal_scoring.__file__).with_name("source_runtime.py").read_bytes()
        ),
        "evaluation_label_commitment": {
            "gold_manifest_sha256": digest(gold_raw),
            "family_audit_manifest_sha256": family_hash,
            "scoring_code_sha256": {
                name: digest(Path(source_temporal_scoring.__file__).with_name(name).read_bytes())
                for name in ("source_scoring.py", "scoring.py", "source_evidence.py")
            },
        },
        "output_sha256": {
            "predictions.jsonl": digest(prediction_raw),
            "consumer_trace.jsonl": digest(trace_raw),
        },
    }
    native_raw = _write(run / "execution_receipt.json", canonical(native_receipt))
    runtime_path = Path(source_temporal_scoring.__file__).resolve().parents[1]
    precommit = {
        "namespace": "expand",
        "status": "TEMPORAL_LABELS_AND_ALIGNMENT_PRECOMMITTED",
        "source_manifest_sha256": digest(source_raw),
        "gold_manifest_sha256": digest(gold_raw),
        "family_manifest_sha256": family_hash,
        "alignment_sha256": digest(alignment_raw),
        "scoring_query_ids": ["q1", "q2"],
        "scoring_code_sha256": digest(Path(source_temporal_scoring.__file__).read_bytes()),
        "runtime_code_sha256": digest((runtime_path / "temporal/eligibility.py").read_bytes()),
    }
    precommit_raw = _write(run / "temporal_precommit.json", canonical(precommit))
    temporal_receipt = {
        "namespace": "expand",
        "status": "TEMPORAL_PRECOMMITTED_CONSUMER_RUN_FINISHED",
        "precommit_sha256": digest(precommit_raw),
        "consumer_execution_receipt_sha256": digest(native_raw),
        "consumer_status": "CONSUMER_RUN_FINISHED",
    }
    _write(run / "temporal_execution_receipt.json", canonical(temporal_receipt))
    return dataset, gold, alignment_path, run, family, root


def _c1(args):
    return score_temporal_decisions(*args)["systems"]["C1"]


def test_scores_candidate_scope_and_anchor_without_composite_fallback():
    result = score_temporal_decisions(*_fixture())
    c1 = result["systems"]["C1"]
    assert result["gold_decision_count"] == 4
    assert c1["gold_decision_success"] == {"value": 1.0, "denominator": 4}
    assert c1["conditional_bound_accuracy"] == {"value": 1.0, "denominator": 4}
    assert c1["per_scope"]["CASE_APPLICABILITY"]["confusion"]["UNKNOWN"]["UNKNOWN"] == 1
    assert c1["per_scope"]["TEMPORAL_VALIDITY"]["confusion"]["TRUE"]["TRUE"] == 2
    case_rows = [row for row in c1["per_decision"] if row["issue_id"] == "gold-case"]
    assert [(row["decision_scope"], row["predicted_status"]) for row in case_rows] == [
        ("CASE_APPLICABILITY", "UNKNOWN"),
        ("TEMPORAL_VALIDITY", "TRUE"),
    ]
    assert result["systems"]["B0"] == {"status": "NOT_EVALUATED_BY_B0"}
    assert c1["per_decision"][0]["native_issue_id"] == "native-A"
    assert c1["query_count"] == 1 and c1["family_count"] == 1


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_anchor",
        "ambiguous_native_binding",
        "stale_hash",
        "duplicate_plan",
        "duplicate_receipt",
        "duplicate_rows",
        "missing_output",
        "run_failure",
        "missing_plan",
        "missing_receipt",
        "no_observation",
        "unresolved",
        "ambiguous",
    ],
)
def test_failures_and_unmapped_versions_keep_gold_denominator(mutation):
    args = _fixture()
    _labels, predictions, traces, alignment = args
    events = traces[("C1", "q1")]
    plan = events[0]["query_plan"]
    receipt = events[1]["eligibility"]
    if mutation == "wrong_anchor":
        plan["issues"][0]["legal_as_of"] = "2020-01-02"
        receipt["query_plan_sha256"] = query_plan_sha256(plan)
    elif mutation == "ambiguous_native_binding":
        duplicate = deepcopy(plan["issues"][0])
        duplicate["issue_id"] = "another-native-id"
        plan["issues"].append(duplicate)
        receipt["query_plan_sha256"] = query_plan_sha256(plan)
    elif mutation == "stale_hash":
        receipt["query_plan_sha256"] = "0" * 64
    elif mutation == "duplicate_plan":
        events.append(deepcopy(events[0]))
    elif mutation == "duplicate_receipt":
        events.append(deepcopy(events[1]))
    elif mutation == "duplicate_rows":
        receipt["decisions"].append(deepcopy(receipt["decisions"][0]))
    elif mutation == "missing_output":
        predictions.clear()
    elif mutation == "run_failure":
        predictions[0]["run_status"] = "RUN_FAILURE"
    elif mutation == "missing_plan":
        events.pop(0)
    elif mutation == "missing_receipt":
        events.pop(1)
    elif mutation == "no_observation":
        receipt["decisions"].pop(0)
    elif mutation in {"unresolved", "ambiguous"}:
        status = "UNRESOLVED" if mutation == "unresolved" else "AMBIGUOUS"
        alignment["clause_bindings"]["C1"]["clause-case"] = {
            "status": status,
            "candidate_version_ids": [] if status == "UNRESOLVED" else ["parent", "child"],
        }

    result = _c1(args)
    assert result["gold_decision_success"]["denominator"] == 4
    if mutation == "unresolved":
        assert result["gold_decision_success"]["value"] == 0.5
        assert result["conditional_bound_accuracy"]["denominator"] == 2
        assert result["alignment_status_counts"]["UNRESOLVED"] == 2
    elif mutation == "ambiguous":
        assert result["gold_decision_success"]["value"] == 0.5
        assert result["conditional_bound_accuracy"]["denominator"] == 2
        assert result["alignment_status_counts"]["AMBIGUOUS"] == 2
    elif mutation == "wrong_anchor":
        assert result["gold_decision_success"]["value"] == 0.5
        assert "WRONG_TIME_OR_PRECISION" in result["reason_counts"]
    elif mutation == "ambiguous_native_binding":
        assert result["gold_decision_success"]["value"] == 0.5
        assert result["reason_counts"]["AMBIGUOUS_NATIVE_ISSUE_BINDING"] == 2
    elif mutation == "no_observation":
        assert result["gold_decision_success"]["value"] == 0.5
        assert "NO_DECISION_OBSERVATION" in result["reason_counts"]
    else:
        assert result["gold_decision_success"]["value"] == 0


def test_unknown_prediction_is_counted_against_true_and_false_gold():
    args = _fixture()
    decisions = args[2][("C1", "q1")][1]["eligibility"]["decisions"]
    decisions[0]["temporal_validity"]["status"] = "UNKNOWN"
    decisions[1]["temporal_validity"]["status"] = "UNKNOWN"
    decisions[2]["status"] = "UNKNOWN"
    result = _c1(args)
    assert result["per_scope"]["TEMPORAL_VALIDITY"]["unknown_over_true_count"] == 2
    assert result["per_scope"]["CASE_APPLICABILITY"]["unknown_over_false_count"] == 1


def test_duplicate_gold_and_system_predictions_are_rejected():
    args = _fixture()
    duplicate = deepcopy(args[0][0]["issues"][0]["temporal_applicability_gold"][0])
    args[0][0]["issues"][0]["temporal_applicability_gold"].append(duplicate)
    with pytest.raises(ValueError, match="Gold candidate/scope/anchor trùng"):
        score_temporal_decisions(*args)

    args = _fixture()
    duplicate_issue = deepcopy(args[0][0]["issues"][0])
    duplicate_issue["issue_id"] = "different-gold-issue-id"
    args[0][0]["issues"].append(duplicate_issue)
    with pytest.raises(ValueError, match="Gold candidate/scope/anchor trùng"):
        score_temporal_decisions(*args)

    args = _fixture()
    args[1].append(deepcopy(args[1][0]))
    with pytest.raises(ValueError, match="Prediction trùng"):
        score_temporal_decisions(*args)


def test_single_alignment_requires_exactly_one_version():
    args = _fixture()
    args[3]["clause_bindings"]["C1"]["clause-case"]["candidate_version_ids"] = []
    with pytest.raises(ValueError, match="SINGLE phải bind đúng một version"):
        score_temporal_decisions(*args)


def test_temporal_run_cli_verifies_precommit_receipts_and_lineage(tmp_path, monkeypatch):
    dataset, gold, alignment, run, family, root = _cli_fixture(tmp_path)
    monkeypatch.setattr(
        source_families,
        "verify_family_audit",
        lambda *_args: {"valid": True, "queries": 3, "records": 3},
    )
    monkeypatch.setattr(
        source_gold,
        "verify_source_gold",
        lambda *_args: {"valid": True, "semantic_certification": False},
    )
    report = score_temporal_run(
        dataset,
        gold,
        alignment,
        run,
        root / "artifacts/reports/temporal.json",
        family_audit_dir=family,
        project_root=root,
    )
    assert report["scoring_query_ids"] == ["q1", "q2"]
    assert report["query_count"] == 2
    assert report["gold_decision_count"] == 8
    assert report["systems"]["C1"]["gold_decision_success"]["denominator"] == 8
    assert report["systems"]["C1"]["family_count"] == 1
    assert {row["query_id"] for row in report["systems"]["C1"]["per_decision"]} == {"q1", "q2"}
    assert report["inputs_sha256"]["temporal_precommit"]
    assert report["inputs_sha256"]["corpus_manifest"]
    assert report["inputs_sha256"]["gold_clauses"] == digest((gold / "clauses.json").read_bytes())
    contexts = report["candidate_context_exposure"]
    assert contexts["gold_decision_count"] == 4
    assert contexts["case_applicability_assertions_not_scored"] == 4
    assert contexts["systems"]["B0"]["true_candidate_context_coverage"] == {
        "value": 0.0,
        "denominator": 4,
    }
    assert contexts["systems"]["C1"]["false_candidate_context_exposure"] == {
        "value": None,
        "denominator": 0,
    }


@pytest.mark.parametrize("tamper", [None, "precommit", "extra_trace"])
def test_temporal_run_execution_subset_uses_locked_scope(tmp_path, monkeypatch, tamper):
    from labor_law_rag.evaluation import source_runtime

    dataset, gold, alignment, run, family, root = _cli_fixture(tmp_path)
    monkeypatch.setattr(source_families, "verify_family_audit", lambda *_: {"valid": True})
    monkeypatch.setattr(source_gold, "verify_source_gold", lambda *_: {"valid": True})
    receipt = strict_json((run / "execution_receipt.json").read_bytes())
    selected = ["q1", "q2"]
    for name in ("predictions.jsonl", "consumer_trace.jsonl"):
        rows = [strict_json(line) for line in (run / name).read_bytes().splitlines()]
        rows = [row for row in rows if row["query_id"] in selected]
        if name == "consumer_trace.jsonl" and tamper == "extra_trace":
            rows.append({"system": "C1", "query_id": "q3", "events": []})
        raw = b"".join(canonical(row) for row in rows)
        (run / name).write_bytes(raw)
        receipt["output_sha256"][name] = digest(raw)
    raw = canonical(
        source_runtime._selection_commitment(
            receipt["source_manifest_sha256"], receipt["queries_sha256"], selected
        )
    )
    (run / "execution_selection.json").write_bytes(raw)
    receipt.update(
        execution_query_ids=selected,
        executed_query_count=2,
        prediction_count=2,
        execution_selection_sha256=digest(raw),
        code_sha256=digest(Path(source_runtime.__file__).read_bytes()),
    )
    receipt_raw = canonical(receipt)
    (run / "execution_receipt.json").write_bytes(receipt_raw)
    precommit = strict_json((run / "temporal_precommit.json").read_bytes())
    precommit["execution_query_ids"] = ["q1"] if tamper == "precommit" else selected
    precommit_raw = canonical(precommit)
    (run / "temporal_precommit.json").write_bytes(precommit_raw)
    temporal = strict_json((run / "temporal_execution_receipt.json").read_bytes())
    temporal.update(
        precommit_sha256=digest(precommit_raw),
        consumer_execution_receipt_sha256=digest(receipt_raw),
    )
    (run / "temporal_execution_receipt.json").write_bytes(canonical(temporal))
    if tamper:
        with pytest.raises(ValueError, match="Precommit|Trace"):
            score_temporal_run(
                dataset,
                gold,
                alignment,
                run,
                root / "bad.json",
                family_audit_dir=family,
                project_root=root,
            )
        return
    report = score_temporal_run(
        dataset,
        gold,
        alignment,
        run,
        root / "subset.json",
        family_audit_dir=family,
        project_root=root,
    )
    assert report["execution_scope"]["cohort_query_count"] == 3
    assert report["execution_scope"]["executed_query_count"] == report["query_count"] == 2
    assert report["gold_decision_count"] == 8
    assert report["systems"]["C1"]["gold_decision_success"]["denominator"] == 8


def test_temporal_run_cli_fails_closed_without_precommit(tmp_path, monkeypatch):
    dataset, gold, alignment, run, family, root = _cli_fixture(tmp_path)
    (run / "temporal_precommit.json").unlink()
    monkeypatch.setattr(
        source_families,
        "verify_family_audit",
        lambda *_args: {"valid": True, "queries": 3, "records": 3},
    )
    monkeypatch.setattr(
        source_gold,
        "verify_source_gold",
        lambda *_args: {"valid": True, "semantic_certification": False},
    )
    with pytest.raises(ValueError, match="temporal_precommit.json"):
        score_temporal_run(
            dataset,
            gold,
            alignment,
            run,
            root / "artifacts/reports/temporal.json",
            family_audit_dir=family,
            project_root=root,
        )


@pytest.mark.parametrize(
    "tamper", ["clauses", "shared_scoring_code", "reader_code", "fake_context"]
)
def test_context_scoring_rejects_stale_clauses_or_shared_code(tmp_path, monkeypatch, tamper):
    dataset, gold, alignment, run, family, root = _cli_fixture(tmp_path)
    monkeypatch.setattr(source_families, "verify_family_audit", lambda *_: {"valid": True})
    monkeypatch.setattr(source_gold, "verify_source_gold", lambda *_: {"valid": True})
    if tamper == "clauses":
        (gold / "clauses.json").write_bytes(b"{}")
        message = "Gold clauses sai checksum"
    else:
        receipt = strict_json((run / "execution_receipt.json").read_bytes())
        if tamper == "shared_scoring_code":
            receipt["evaluation_label_commitment"]["scoring_code_sha256"]["source_scoring.py"] = (
                "0" * 64
            )
        elif tamper == "reader_code":
            receipt["code_sha256"] = "0" * 64
        else:
            predictions = list(
                map(strict_json, (run / "predictions.jsonl").read_bytes().splitlines())
            )
            predictions[0]["contexts"] = [{"text": "fake", "context_sha256": "fake"}]
            prediction_raw = b"".join(canonical(p) for p in predictions)
            (run / "predictions.jsonl").write_bytes(prediction_raw)
            receipt["output_sha256"]["predictions.jsonl"] = digest(prediction_raw)
        raw = canonical(receipt)
        (run / "execution_receipt.json").write_bytes(raw)
        temporal = strict_json((run / "temporal_execution_receipt.json").read_bytes())
        temporal["consumer_execution_receipt_sha256"] = digest(raw)
        (run / "temporal_execution_receipt.json").write_bytes(canonical(temporal))
        message = "Context prediction" if tamper == "fake_context" else "Precommit/receipt"
    with pytest.raises(ValueError, match=message):
        score_temporal_run(
            dataset,
            gold,
            alignment,
            run,
            root / "bad.json",
            family_audit_dir=family,
            project_root=root,
        )
