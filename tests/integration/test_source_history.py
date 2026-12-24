"""Fixture phần mềm kiểm grounding lịch sử, không bổ sung câu hỏi benchmark."""

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.evaluation import source_history
from labor_law_rag.evaluation.cohort_sources import canonical, digest


def _fixture(root):
    sources = {}
    texts = {
        "old": [
            "Loại hợp đồng cũ gồm A và B.",
            "Bộ luật này có hiệu lực từ ngày 01 tháng 01 năm 2010.",
        ],
        "new": [
            "Loại hợp đồng mới gồm A và C.",
            "Bộ luật này có hiệu lực từ ngày 01 tháng 01 năm 2020.",
            "Bộ luật OLD hết hiệu lực kể từ ngày Bộ luật này có hiệu lực.",
        ],
    }
    clauses = {}
    for source_id, paragraphs in texts.items():
        path = root / "expand" / (source_id + ".json")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(
            canonical(
                {
                    "success": True,
                    "data": {
                        "docNum": source_id.upper(),
                        "documentContent": {
                            "content": "".join("<p>" + text + "</p>" for text in paragraphs)
                        },
                    },
                }
            )
        )
        sha = digest(path.read_bytes())
        sources[source_id] = {
            "path": str(path.relative_to(root)),
            "sha256": sha,
            "revision": sha,
            "source_url": "https://vbpl.example.test/" + source_id,
            "locator": "$.data.documentContent.content",
            "checked_at": "2026-10-17T00:00:00+00:00",
        }
        for i, text in enumerate(paragraphs):
            clauses[source_id + str(i)] = {"source_id": source_id, "text": text}
    question = "Hình thức giao kết thế nào? Quy định thay đổi như thế nào qua các năm?"
    path = root / "expand/question.json"
    path.write_bytes(
        canonical(
            {
                "namespace": "expand",
                "source_url": "https://qa.example.test/q",
                "question_origin": "PUBLISHED_QA_TEXT_VERBATIM",
                "question": question,
            }
        )
    )
    sha = digest(path.read_bytes())
    descriptor = {
        "path": str(path.relative_to(root)),
        "sha256": sha,
        "revision": sha,
        "source_url": "https://qa.example.test/q",
        "locator": "$.question",
        "checked_at": "2026-10-17T00:00:00+00:00",
    }
    issue = {
        "issue_id": "history",
        "question_text": "Quy định thay đổi như thế nào qua các năm?",
        "intent": "CHANGE_HISTORY",
        "rationale": "Fixture kiểm hai giai đoạn có nguồn.",
        "scope_coverage_basis": [],
        "stages": [
            {
                "stage_id": "v_old",
                "identity_source_id": "old",
                "rule_clause_ids": ["old0"],
                "start_date": "2010-01-01",
                "start_basis": ["old1"],
                "end_date": "2020-01-01",
                "end_status": "SOURCE_SUPPORTED",
                "end_basis": ["new1", "new2"],
            },
            {
                "stage_id": "v_new",
                "identity_source_id": "new",
                "rule_clause_ids": ["new0"],
                "start_date": "2020-01-01",
                "start_basis": ["new1"],
                "end_date": None,
                "end_status": "UNKNOWN",
                "end_basis": [],
            },
        ],
        "actions": [
            {
                "action_id": "repeal",
                "before_stage_id": "v_old",
                "after_stage_id": "v_new",
                "operation": "REPEALS",
                "basis": ["new2"],
                "effective_date": "2020-01-01",
                "effective_basis": ["new1"],
                "target_document": "old",
                "target_scope": "DOCUMENT",
                "target_locator": "Bộ luật OLD",
            }
        ],
    }
    return {
        "schema_version": 1,
        "namespace": "expand",
        "sources": sources,
        "clauses": clauses,
        "cases": [
            {
                "query_id": "fixture",
                "question_source": descriptor,
                "issue_coverage": "PARTIAL",
                "issues": [issue],
            }
        ],
    }


def test_history_grounding_keeps_unknown_end_and_separates_identity_version(tmp_path):
    clauses, labels, queries = source_history._derive(_fixture(tmp_path), tmp_path)
    assert queries[0]["question"].startswith("Hình thức giao kết")
    assert set(queries[0]) == {"query_id", "question", "task_mode"}
    issue = labels[0]["issues"][0]
    assert issue["stages"][-1]["end_status"] == "UNKNOWN"
    assert issue["stages"][-1]["end_date"] is None
    assert issue["actions"][0]["operation"] == "REPEALS"
    assert clauses["old0"]["source_span"]["text"] == "Loại hợp đồng cũ gồm A và B."
    assert labels[0]["issue_coverage"] == "PARTIAL"


@pytest.mark.parametrize(
    "mutation",
    [
        "invented_quote",
        "invented_date",
        "unknown_as_open",
        "missing_action",
        "wrong_target",
        "wrong_transition",
        "wrong_operation",
        "wrong_question_origin",
        "duplicate_stage",
    ],
)
def test_history_rejects_ungrounded_or_unsupported_annotations(tmp_path, mutation):
    pack = _fixture(tmp_path)
    issue = pack["cases"][0]["issues"][0]
    if mutation == "invented_quote":
        pack["clauses"]["old0"]["text"] = "Nguồn không có câu này."
    elif mutation == "invented_date":
        issue["stages"][0]["start_date"] = "2009-12-31"
    elif mutation == "unknown_as_open":
        issue["stages"][-1]["end_status"] = "OPEN_ENDED"
    elif mutation == "missing_action":
        issue["actions"] = []
    elif mutation == "wrong_target":
        issue["actions"][0]["target_document"] = "new"
    elif mutation == "wrong_transition":
        issue["actions"][0]["after_stage_id"] = "v_old"
    elif mutation == "wrong_operation":
        issue["actions"][0]["operation"] = "AMENDS"
    elif mutation == "duplicate_stage":
        issue["stages"][-1]["stage_id"] = "v_old"
    else:
        path = tmp_path / "expand/question.json"
        raw = json.loads(path.read_bytes())
        raw["question_origin"] = "SYNTHETIC"
        path.write_bytes(canonical(raw))
        pack["cases"][0]["question_source"].update(
            sha256=digest(path.read_bytes()), revision=digest(path.read_bytes())
        )
    with pytest.raises((ValueError, KeyError)):
        source_history._derive(pack, tmp_path)


def test_history_freeze_replays_and_does_not_overwrite(tmp_path):
    pack = tmp_path / "pack.json"
    pack.write_bytes(canonical(_fixture(tmp_path)))
    gold = tmp_path / "gold"
    result = source_history.build_history_gold(pack, tmp_path, gold)
    assert result["counts"] == {"queries": 1, "issues": 1, "stages": 2, "actions": 1, "clauses": 5}
    assert source_history.verify_history_gold(gold, tmp_path)["valid"] is True
    with pytest.raises(FileExistsError):
        source_history.build_history_gold(pack, tmp_path, gold)
    labels = gold / "labels.jsonl"
    labels.write_bytes(labels.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Payload"):
        source_history.verify_history_gold(gold, tmp_path)


@pytest.mark.parametrize("aligned", [False, True])
def test_history_runner_commits_before_inference_and_never_reads_labels(
    tmp_path, monkeypatch, aligned
):
    pack = tmp_path / "pack.json"
    pack.write_bytes(canonical(_fixture(tmp_path)))
    gold = tmp_path / "gold"
    source_history.build_history_gold(pack, tmp_path, gold)
    (gold / "labels.jsonl").unlink()
    (gold / "clauses.json").unlink()
    binding = tmp_path / "binding.json"
    binding.write_bytes(b"{}")
    output = tmp_path / "run"
    alignment_path = None
    if aligned:
        inputs = {
            s: {"index_manifest_sha256": "a" * 64, "metadata_sha256": "b" * 64}
            for s in ("B0", "C1")
        }
        binding.write_bytes(canonical({"index_inputs": inputs}))
        manifest = json.loads((gold / "manifest.json").read_bytes())
        rows = {
            str(i): {"status": "UNRESOLVED", "candidate_version_ids": []}
            for i in range(manifest["counts"]["clauses"])
        }
        alignment_path = tmp_path / "alignment.json"
        alignment_path.write_bytes(
            canonical(
                {
                    "namespace": "expand",
                    "schema_version": 1,
                    "artifact_kind": "HISTORY_SOURCE_VERSION_ALIGNMENT",
                    "scope": "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY",
                    "gold_manifest_sha256": digest((gold / "manifest.json").read_bytes()),
                    "gold_files_sha256": manifest["files_sha256"],
                    "binding_sha256": digest(binding.read_bytes()),
                    "fixture_only": True,
                    "index_inputs": inputs,
                    "clause_bindings": {"B0": rows, "C1": rows},
                }
            )
        )

    def run(dataset, bound, pipelines, destination):
        assert dataset == gold / "cohort" and bound == binding and destination == output
        assert output.with_name("run.history_commitment.json").is_file()
        if aligned:
            assert alignment_path is not None
            commitment = json.loads(output.with_name("run.history_commitment.json").read_bytes())
            assert commitment["source_alignment_sha256"] == digest(alignment_path.read_bytes())
            assert (
                output.with_name("run.history_source_alignment.json").read_bytes()
                == alignment_path.read_bytes()
            )
            assert output.with_name("run.history_binding.json").read_bytes() == binding.read_bytes()
        return {"fixture_called": True}

    monkeypatch.setattr(source_history, "run_source_queries", run)
    assert source_history.run_history_queries(
        gold, binding, {}, output, source_alignment_path=alignment_path
    )["fixture_called"]


def test_history_rejects_duplicate_issues(tmp_path):
    pack = _fixture(tmp_path)
    pack["cases"][0]["issues"] *= 2
    with pytest.raises(ValueError, match="Issue"):
        source_history._derive(pack, tmp_path)


def _paired_history_run(tmp_path):
    from labor_law_rag.evaluation.source_binding import audit_source_binding
    from labor_law_rag.generation.context import prompt_messages
    from tests.integration.test_source_binding import _binding_fixture

    pack = _fixture(tmp_path)
    pack_path = tmp_path / "pack.json"
    pack_path.write_bytes(canonical(pack))
    gold = tmp_path / "gold"
    source_history.build_history_gold(pack_path, tmp_path, gold)
    retrieval = tmp_path / "retrieval"
    retrieval.mkdir()
    _dataset, corpus, views = _binding_fixture(retrieval)
    binding = tmp_path / "binding.json"
    audit_source_binding(gold / "cohort", corpus / "manifest.json", views, binding)
    calls = []

    def callback(system):
        def run(question):
            calls.append((system, question))
            evidence = [
                {
                    "evidence_id": key,
                    "text": row["text"],
                    "citation": {
                        "document_number": row["source_id"].upper(),
                        "title": "Nguồn fixture",
                        "locator": "Đoạn nguồn",
                        "version_id": row["source_id"],
                        "url": "https://vbpl.example.test/" + row["source_id"],
                    },
                }
                for key, row in pack["clauses"].items()
            ]
            context = {
                "schema_version": 1,
                "system": system,
                "question": question,
                "case_facts": [],
                "issues": [],
                "evidence_path": [],
                "evidence": evidence,
            }
            for event in [
                {"stage": "GENERATOR_CONTEXT", "context": context},
                {"stage": "GENERATION_START", "repair_feedback": None},
                {
                    "stage": "MODEL_INPUT",
                    "messages": prompt_messages(context),
                    "max_new_tokens": 2048,
                },
                {"stage": "GENERATION_FINISH", "finish_reason": "EOS"},
            ]:
                logging.getLogger("labor_law_rag.qa_debug").debug(json.dumps(event))
            return {"response": {"status": "PARTIAL", "answer": "Kết quả fixture."}}

        return run

    pipelines = {
        system: SimpleNamespace(
            system=system,
            generator=SimpleNamespace(model_info={"name": "fixture", "revision": "r1"}),
            retriever=SimpleNamespace(metadata_dir=views[system], snapshot_cutoff="2026-09-04"),
            run=callback(system),
        )
        for system in ("B0", "C1")
    }
    output = tmp_path / "run"
    source_history.run_history_queries(gold, binding, pipelines, output)
    return gold, output, calls


def test_history_producer_runner_trace_and_scorer_integrate_without_gold_input(tmp_path):
    gold, output, calls = _paired_history_run(tmp_path)
    assert calls[0][1] == calls[1][1] and calls[0][0] == "B0" and calls[1][0] == "C1"
    result = source_history.score_history_run(gold, output, tmp_path)
    for system in ("B0", "C1"):
        assert result["systems"][system]["history_joint_source_completion"]["value"] == 1
    assert result["joint_query_scope"] == "HISTORY_ISSUES_ONLY"
    assert "full_temporal_applicability" in result["not_measured"]


def _aligned_history_run(tmp_path):
    from labor_law_rag.evaluation.source_history_binding import build_history_alignment
    from labor_law_rag.generation.context import prompt_messages
    from tests.integration.test_source_history_binding import _build_fixture

    gold, binding, _units_path = _build_fixture(tmp_path)
    alignment_path = tmp_path / "alignment.json"
    alignment_path.write_bytes(canonical(build_history_alignment(gold, binding, tmp_path)))
    bound = json.loads(binding.read_bytes())
    calls, pipelines = [], {}

    def callback(system, units):
        def run(question):
            calls.append((system, question))
            evidence = []
            for unit in units:
                provenance = unit["provenance"]
                source = provenance["artifact_bindings"][0] if system == "B0" else provenance
                raw = json.loads((tmp_path / source["storage_path"]).read_bytes())
                evidence.append(
                    {
                        "evidence_id": unit["unit_id"],
                        "text": unit["text_raw"],
                        "citation": {
                            "document_number": raw["data"]["docNum"],
                            "title": "Corpus fixture",
                            "locator": "Đoạn corpus",
                            "version_id": unit["source_entity_id"],
                            "url": source.get("source_url") or source["official_source_url"],
                        },
                    }
                )
            context = {
                "schema_version": 1,
                "system": system,
                "question": question,
                "case_facts": [],
                "issues": [],
                "evidence_path": [],
                "evidence": evidence,
            }
            for event in (
                {"stage": "GENERATOR_CONTEXT", "context": context},
                {"stage": "GENERATION_START", "repair_feedback": None},
                {
                    "stage": "MODEL_INPUT",
                    "messages": prompt_messages(context),
                    "max_new_tokens": 2048,
                },
                {"stage": "GENERATION_FINISH", "finish_reason": "EOS"},
            ):
                logging.getLogger("labor_law_rag.qa_debug").debug(json.dumps(event))
            return {"response": {"status": "PARTIAL", "answer": "Kết quả fixture."}}

        return run

    for system, input_row in bound["index_inputs"].items():
        metadata = tmp_path / input_row["metadata_dir"]
        index = json.loads((metadata / "index_manifest.json").read_bytes())
        units_path = index["inputs"]["logical_retrieval_units.jsonl"]["path"]
        units = [json.loads(line) for line in Path(units_path).read_bytes().splitlines()]
        pipelines[system] = SimpleNamespace(
            system=system,
            generator=SimpleNamespace(model_info={"name": "CPU_FIXTURE", "revision": "r1"}),
            retriever=SimpleNamespace(metadata_dir=metadata, snapshot_cutoff="2026-09-04"),
            run=callback(system, units),
        )
    output = tmp_path / "aligned-run"
    source_history.run_history_queries(
        gold, binding, pipelines, output, source_alignment_path=alignment_path
    )
    return gold, output, calls


def test_aligned_history_precommit_runner_and_scorer_reconstruct_pinned_sources(tmp_path):
    gold, output, calls = _aligned_history_run(tmp_path)
    assert calls[0][1] == calls[1][1]
    result = source_history.score_history_run(gold, output, tmp_path)
    for row in result["source_version_evidence"]["systems"].values():
        assert row["history_joint_bound_source_completion"] == {"value": 1, "denominator": 1}


def test_aligned_history_rejects_forged_alignment_even_with_updated_receipt_hash(tmp_path):
    gold, output, _calls = _aligned_history_run(tmp_path)
    path = output.with_name(output.name + ".history_source_alignment.json")
    alignment = json.loads(path.read_bytes())
    alignment["clause_bindings"]["C1"]["old0"]["candidate_version_ids"] = ["wrong-version"]
    path.write_bytes(canonical(alignment))
    precommit = output.with_name(output.name + ".history_commitment.json")
    commitment = json.loads(precommit.read_bytes())
    commitment["source_alignment_sha256"] = digest(path.read_bytes())
    precommit.write_bytes(canonical(commitment))
    with pytest.raises(ValueError, match="tái tạo"):
        source_history.score_history_run(gold, output, tmp_path)


@pytest.mark.parametrize("mutation", ["late_gold", "foreign_context", "wrong_prompt"])
def test_history_scorer_rejects_late_gold_or_forged_trace(tmp_path, mutation):
    gold, output, _calls = _paired_history_run(tmp_path)
    if mutation == "late_gold":
        path = gold / "manifest.json"
        path.write_bytes(path.read_bytes() + b"\n")
    else:
        path = output / "consumer_trace.jsonl"
        traces = [json.loads(line) for line in path.read_bytes().splitlines()]
        if mutation == "foreign_context":
            traces[0]["events"][0]["context"]["question"] = "Input khác"
        else:
            traces[0]["events"][2]["messages"][1]["content"] = "Prompt khác"
        path.write_bytes(b"".join(canonical(row) for row in traces))
        receipt_path = output / "execution_receipt.json"
        receipt = json.loads(receipt_path.read_bytes())
        receipt["output_sha256"][path.name] = digest(path.read_bytes())
        receipt_path.write_bytes(canonical(receipt))
    with pytest.raises(ValueError):
        source_history.score_history_run(gold, output, tmp_path)
