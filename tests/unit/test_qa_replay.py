"""QA receipts replay real policy and citations with no models or retrieval."""

from __future__ import annotations

import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.context import GeneratorContextError
from labor_law_rag.generation.qa import GenerationError, PromptBudgetError, QAPipeline
from labor_law_rag.generation.replay import ReplayError, json_bytes, load_record, replay
from labor_law_rag.generation.verifier import NLIUnavailable, VerificationError
from tests.unit.test_c1_support_v2 import WindowNLI, date_fixture, fixture, joint_fixture
from tests.unit.test_evidence_qa_regressions import ControlledNLI


class Generator:
    def __init__(self, output, *, failure=None, tokens=10):
        self.output, self.failure, self.tokens = output, failure, tokens
        self.model_info = {"name": "synthetic-step4", "revision": "fixture-only"}
        self.calls = 0

    def count_evidence_tokens(self, context):
        if self.failure == "tokenizer":
            raise GenerationError("synthetic tokenizer unavailable")
        return self.tokens

    def generate(self, context):
        self.calls += 1
        assert not {"gold", "expected", "index_input_hashes", "eligibility_receipt"} & set(context)
        if self.failure == "generator":
            raise GenerationError("synthetic generator unavailable")
        if self.failure == "prompt":
            raise PromptBudgetError("synthetic prompt overflow")
        return self.output if isinstance(self.output, str) else json.dumps(self.output)


def retrieval(context, packet):
    return {
        "system": "C1",
        "status": "RETRIEVAL_COMPLETE",
        "query_plan": packet["query_plan"],
        "generator_context": context,
        "evidence_packet": packet,
        "index_input_hashes": {"fixture_index": "a" * 64},
        "models": {"context_tokenizer": {"name": "synthetic", "revision": "fixture-only"}},
    }


def execute(tmp_path, *, history=False, label="entailment", change=None, failure=None, tokens=10):
    context, packet, output = fixture(history)
    value = retrieval(context, packet)
    if change:
        changed = change(value, output)
        if changed is not None:
            output = changed
    generator = Generator(output, failure=failure, tokens=tokens)

    class Retriever:
        def retrieve(self, *args, **kwargs):
            pytest.fail("frozen QA must not retrieve again")

    nli = ControlledNLI(label)
    pipeline = QAPipeline(Retriever(), system="C1", generator=generator, semantic_verifier=nli)
    root = tmp_path / "receipt"
    before = copy.deepcopy(value)
    result = pipeline.run_from_retrieval(value, artifact_dir=root)
    assert value == before
    replayed = replay(root, expected_manifest_sha256=result["trace"]["artifact_manifest"]["sha256"])
    assert replayed["status"] == "REPLAY_MATCH"
    assert replayed["response"] == result["response"]
    assert replayed["trace"] == {
        k: v for k, v in result["trace"].items() if k != "artifact_manifest"
    }
    return root, result, generator, nli


@pytest.mark.parametrize("history", [False, True])
@pytest.mark.parametrize("label", ["entailment", "neutral", "contradiction"])
def test_point_and_history_replay_support_and_abstention(tmp_path, history, label):
    root, result, generator, nli = execute(tmp_path, history=history, label=label)
    assert result["response"]["status"] == (
        "ANSWERED" if label == "entailment" else "INSUFFICIENT_EVIDENCE"
    )
    assert generator.calls == 1 and len(nli.calls) == 2
    manifest, data = load_record(root)
    assert data["claims"] == result["trace"]["claims"]
    assert data["support_groups"] == result["trace"]["support_groups"]
    assert data["runtime"]["threshold_policy"]["calibrated"] is False
    assert data["raw_output"] is not None
    assert len(data["nli_calls"]) == 2
    assert manifest["stages"]["RESPONSE"]["status"] == (
        "SUCCEEDED" if label == "entailment" else "NOT_RUN"
    )


@pytest.mark.parametrize("boundary", ["START", "END"])
def test_temporal_assertion_and_source_receipt_replay(tmp_path, boundary):
    context, packet, output = date_fixture(boundary)
    pipeline = QAPipeline(
        None,
        system="C1",
        generator=Generator(output),
        semantic_verifier=ControlledNLI("entailment"),
    )
    result = pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=tmp_path / "date")
    assert result["response"]["status"] == "ANSWERED"
    assert replay(tmp_path / "date")["response"] == result["response"]
    _, data = load_record(tmp_path / "date")
    assert data["packet"]["temporal_source_receipts"] == packet["temporal_source_receipts"]
    assert data["claims"][0]["temporal_assertion"]["date"] == "2023-07-01"


def test_missing_requirement_stays_in_completeness_failure(tmp_path):
    def omit(value, output):
        output["claims"].pop()
        output["support_groups"].pop()

    _, result, _, _ = execute(tmp_path, change=omit)
    assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["trace"]["stages"]["SEMANTIC_SUPPORT"]["status"] == "SUCCEEDED"
    assert result["trace"]["stages"]["ANSWER_COMPLETENESS"]["status"] == "FAILED"


@pytest.mark.parametrize("raw", ["{bad json", '{"claims":[],"claims":[]}', "[]", "null"])
def test_malformed_output_is_preserved_and_rejected_again(tmp_path, raw):
    root, result, _, nli = execute(tmp_path, change=lambda value, output: raw)
    assert result["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    _, data = load_record(root)
    assert data["raw_output"] == raw
    assert data["claims"] is None and data["parsed_output"] is None
    assert not nli.calls
    assert result["trace"]["stages"]["SEMANTIC_SUPPORT"]["status"] == "NOT_RUN"


@pytest.mark.parametrize(
    "failure, reason",
    [
        ("tokenizer", "TOKENIZER_UNAVAILABLE"),
        ("generator", "GENERATOR_UNAVAILABLE"),
        ("prompt", "PROMPT_BUDGET_EXCEEDED"),
    ],
)
def test_backend_errors_replay_without_retrying_model(tmp_path, failure, reason):
    _, result, _, nli = execute(tmp_path, failure=failure)
    assert result["response"]["reason_code"] == reason
    assert not nli.calls


@pytest.mark.parametrize(
    "method, error_type, reason",
    [
        ("count_evidence_tokens", error_type, "TOKENIZER_UNAVAILABLE")
        for error_type in (
            AttributeError,
            GenerationError,
            PromptBudgetError,
            GeneratorContextError,
            TypeError,
            ValueError,
            VerificationError,
        )
    ]
    + [
        ("generate", GenerationError, "GENERATOR_UNAVAILABLE"),
        ("generate", PromptBudgetError, "PROMPT_BUDGET_EXCEEDED"),
        ("score", NLIUnavailable, "SEMANTIC_VERIFICATION_UNAVAILABLE"),
        ("score", VerificationError, "INVALID_EVIDENCE_PACKET"),
    ],
)
def test_handled_backend_exceptions_replay(tmp_path, monkeypatch, method, error_type, reason):
    context, packet, output = fixture()
    generator = Generator(output)
    nli = ControlledNLI("entailment")

    def fail(*args, **kwargs):
        raise error_type("synthetic handled backend failure")

    monkeypatch.setattr(nli if method == "score" else generator, method, fail)
    pipeline = QAPipeline(None, system="C1", generator=generator, semantic_verifier=nli)
    root = tmp_path / "handled-error"
    result = pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=root)
    assert result["response"]["reason_code"] == reason
    replayed = replay(root)
    assert replayed["status"] == "REPLAY_MATCH"
    assert replayed["response"] == result["response"]
    assert replayed["trace"] == {
        k: v for k, v in result["trace"].items() if k != "artifact_manifest"
    }


@pytest.mark.parametrize("malformed", [None, {}, [], "invalid NLI result"])
@pytest.mark.parametrize("save_artifact", [False, True])
def test_malformed_nli_result_keeps_validation_and_replays(
    tmp_path, monkeypatch, malformed, save_artifact
):
    context, packet, output = fixture()
    nli = ControlledNLI("entailment")
    monkeypatch.setattr(nli, "score", lambda *args, **kwargs: malformed)
    pipeline = QAPipeline(None, system="C1", generator=Generator(output), semantic_verifier=nli)
    root = tmp_path / "malformed-nli" if save_artifact else None
    result = pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=root)
    assert result["response"]["reason_code"] == "SEMANTIC_VERIFICATION_UNAVAILABLE"
    assert result["trace"]["diagnostic"] == "invalid NLI aggregate scores/label"
    assert result["trace"]["stages"]["SEMANTIC_SUPPORT"]["status"] == "FAILED"
    if save_artifact:
        _, data = load_record(root)
        assert len(data["nli_calls"]) == 1
        assert data["nli_calls"][0]["error"] is None
        replayed = replay(root)
        assert replayed["status"] == "REPLAY_MATCH"
        assert replayed["response"] == result["response"]
        assert replayed["trace"] == {
            k: v for k, v in result["trace"].items() if k != "artifact_manifest"
        }


@pytest.mark.parametrize("tokens", [4097, -1, True, 1.5])
def test_token_budget_and_invalid_counter_replay(tmp_path, tokens):
    _, result, generator, _ = execute(tmp_path, tokens=tokens)
    assert result["response"]["reason_code"] == (
        "EVIDENCE_CONTEXT_BUDGET_EXCEEDED" if tokens == 4097 else "TOKENIZER_UNAVAILABLE"
    )
    assert generator.calls == 0


@pytest.mark.parametrize("mode", ["error", "nan", "coverage"])
def test_nli_failure_preserves_calls_and_invalid_scores(tmp_path, mode):
    context, packet, output = fixture()

    class NLI(ControlledNLI):
        def score(self, *args, **kwargs):
            if mode == "error":
                raise NLIUnavailable("synthetic NLI unavailable")
            value = super().score(*args, **kwargs)
            if mode == "nan":
                value.scores["entailment"] = float("nan")
            else:
                value.coverage["all_tokens_covered"] = False
            return value

    pipeline = QAPipeline(
        None, system="C1", generator=Generator(output), semantic_verifier=NLI("entailment")
    )
    root = tmp_path / "nli-failed"
    result = pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=root)
    assert result["response"]["reason_code"] == "SEMANTIC_VERIFICATION_UNAVAILABLE"
    assert replay(root)["response"] == result["response"]
    _, data = load_record(root)
    assert len(data["nli_calls"]) == 1


@pytest.mark.parametrize(
    "status", ["INSUFFICIENT_EVIDENCE", "NEED_TIME_CLARIFICATION", "NEED_CASE_FACT_CLARIFICATION"]
)
def test_retrieval_terminal_records_not_run_stages(tmp_path, status):
    def terminal(value, output):
        value.update(status=status, reason_code="CORPUS_COVERAGE_GAP")

    root, result, generator, nli = execute(tmp_path, change=terminal)
    _, data = load_record(root)
    assert data["context"] is None and data["raw_output"] is None
    assert not nli.calls and generator.calls == 0
    assert result["trace"]["stages"]["GENERATION"]["status"] == "NOT_RUN"


def test_bad_context_records_rejected_packet_without_model_call(tmp_path):
    def tamper(value, output):
        value["generator_context"]["evidence"][0]["text"] = "tampered source"

    root, result, generator, _ = execute(tmp_path, change=tamper)
    assert result["response"]["reason_code"] == "INVALID_EVIDENCE_PACKET"
    assert generator.calls == 0
    _, data = load_record(root)
    assert data["context"]["evidence"][0]["text"] == "tampered source"


@pytest.mark.parametrize("name", ["raw_output", "claims", "nli_calls", "packet", "result"])
def test_modified_artifact_bytes_are_rejected(tmp_path, name):
    root, _, _, _ = execute(tmp_path)
    manifest, _ = load_record(root)
    path = root / manifest["artifacts"][name]["path"]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ReplayError, match="checksum mismatch"):
        replay(root)


def replace_artifact(root, name, value):
    manifest = json.loads((root / "manifest.json").read_bytes())
    payload = json_bytes(value)
    checksum = hashlib.sha256(payload).hexdigest()
    path = f"objects/{checksum}.json"
    (root / path).write_bytes(payload)
    manifest["artifacts"][name] = {"path": path, "sha256": checksum}
    payload = json_bytes(manifest)
    (root / "manifest.json").write_bytes(payload)
    (root / "manifest.sha256").write_text(hashlib.sha256(payload).hexdigest())


@pytest.mark.parametrize("name", ["claims", "nli_calls", "scores", "result"])
def test_recomputed_content_is_checked_even_with_rehashed_inventory(tmp_path, name):
    root, result, _, _ = execute(tmp_path)
    _, data = load_record(root)
    changed = copy.deepcopy(data["nli_calls" if name == "scores" else name])
    if name == "claims":
        changed[0]["text"] = "different claim"
    elif name == "nli_calls":
        changed[0]["inputs"]["premise"] = "different source"
    elif name == "scores":
        name = "nli_calls"
        changed[0]["output"]["windows"][0]["scores"] = {
            "entailment": 0.01,
            "neutral": 0.98,
            "contradiction": 0.01,
        }
    else:
        changed["response"]["citations"][0]["url"] = "https://example.org/wrong"
    replace_artifact(root, name, changed)
    with pytest.raises(ReplayError):
        replay(root)
    with pytest.raises(ReplayError, match="manifest checksum"):
        replay(root, expected_manifest_sha256=result["trace"]["artifact_manifest"]["sha256"])


def test_missing_and_extra_calls_fail_replay(tmp_path):
    root, _, _, _ = execute(tmp_path)
    _, data = load_record(root)
    replace_artifact(root, "nli_calls", data["nli_calls"] + [data["nli_calls"][-1]])
    with pytest.raises(ReplayError, match="unused"):
        replay(root)
    replace_artifact(root, "nli_calls", [])
    with pytest.raises(ReplayError):
        replay(root)


def test_receipt_cannot_be_overwritten_or_trigger_generation_again(tmp_path):
    root, _, _, _ = execute(tmp_path)
    context, packet, output = fixture()
    generator = Generator(output)
    pipeline = QAPipeline(None, system="C1", generator=generator)
    with pytest.raises(FileExistsError):
        pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=root)
    assert generator.calls == 0


def test_retrieval_exception_is_recorded_and_propagated(tmp_path):
    class Retriever:
        def retrieve(self, *args, **kwargs):
            raise RuntimeError("index missing")

    pipeline = QAPipeline(Retriever(), system="C1", generator=Generator("unused"))
    root = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="index missing"):
        pipeline.run("question", artifact_dir=root)
    manifest, data = load_record(root)
    assert data["exception"] == {"type": "RuntimeError", "message": "index missing"}
    assert manifest["stages"]["RETRIEVAL"]["status"] == "FAILED"
    assert manifest["stages"]["GENERATION"]["status"] == "NOT_RUN"
    with pytest.raises(ReplayError, match="no QA decision"):
        replay(root)


@pytest.mark.parametrize("mode", ["full", "split", "contradiction-last", "nan", "mapping"])
def test_joint_windows_and_source_ranges_replay(tmp_path, mode):
    context, packet, output = joint_fixture()
    pipeline = QAPipeline(
        None, system="C1", generator=Generator(output), semantic_verifier=WindowNLI(mode)
    )
    root = tmp_path / "joint"
    result = pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=root)
    assert replay(root)["response"] == result["response"]
    _, data = load_record(root)
    assert data["nli_calls"][0]["inputs"]["premise"] == "\n\n".join(
        e["text"] for e in context["evidence"]
    )
    if mode in {"full", "split", "contradiction-last"}:
        group = data["result"]["trace"]["verification"]["support_groups"][0]
        assert [r["evidence_id"] for r in group["source_ranges"]] == ["E1", "E2"]


def test_replay_refuses_changed_code_and_escaping_artifact_path(tmp_path, monkeypatch):
    root, _, _, _ = execute(tmp_path)
    import labor_law_rag.generation.replay as module

    with monkeypatch.context() as patch:
        patch.setattr(module, "source_hashes", dict)
        with pytest.raises(ReplayError, match="source hashes"):
            replay(root)
    manifest = json.loads((root / "manifest.json").read_bytes())
    manifest["artifacts"]["claims"]["path"] = "../../outside.json"
    payload = json_bytes(manifest)
    (root / "manifest.json").write_bytes(payload)
    (root / "manifest.sha256").write_text(hashlib.sha256(payload).hexdigest())
    with pytest.raises(ReplayError, match="artifact path"):
        replay(root)


def test_replay_cli_uses_no_inference_or_retrieval(tmp_path, monkeypatch, capsys):
    root, result, _, _ = execute(tmp_path)
    from labor_law_rag.generation.qa import Qwen3AWQGenerator
    from labor_law_rag.generation.replay import main
    from labor_law_rag.generation.verifier import TransformersNLI

    def forbidden(*args, **kwargs):
        pytest.fail("offline replay must not invoke models or retrieval")

    monkeypatch.setattr(Qwen3AWQGenerator, "generate", forbidden)
    monkeypatch.setattr(Qwen3AWQGenerator, "count_evidence_tokens", forbidden)
    monkeypatch.setattr(TransformersNLI, "score", forbidden)
    monkeypatch.setattr(QAPipeline, "_retrieve", forbidden)
    main([str(root)])
    value = json.loads(capsys.readouterr().out)
    assert value["status"] == "REPLAY_MATCH"
    assert value["response"] == result["response"]


def test_b0_replays_from_selected_registry_and_keeps_flat_prompt(tmp_path):
    text = "A synthetic legal rule applies."
    unit = {
        "unit_id": "u1",
        "source_entity_id": "v1",
        "version_id": "v1",
        "text_raw": text,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "provenance": {
            "official_source_url": "https://example.org/fixture",
            "artifact_id": "a1",
            "artifact_sha256": "a" * 64,
            "source_locator": "article:1",
        },
    }
    metadata = {
        "unit_id": "u1",
        "source_entity_id": "v1",
        "document": {"number": "fixture", "title": "Synthetic source"},
        "structure": {"path": ["ARTICLE:1"]},
    }
    value = {
        "system": "B0",
        "status": "RETRIEVAL_COMPLETE",
        "query_plan": {"question": "Synthetic?", "case_facts": []},
        "context": {
            "status": "READY",
            "selected_windows": [{"evidence_id": "E1", "unit_id": "u1"}],
            "generator_context": {"evidence": [{"evidence_id": "E1", "text": text}]},
        },
    }
    output = {
        "claims": [
            {
                "claim_id": "c1",
                "claim_type": "RULE",
                "text": text,
                "evidence_ids": ["E1"],
                "case_fact_ids": [],
                "issue_ids": [],
                "depends_on": [],
            }
        ]
    }
    registry = SimpleNamespace(metadata_rows=[metadata], units_by_id={"u1": unit, "unused": unit})
    pipeline = QAPipeline(
        registry,
        system="B0",
        generator=Generator(output),
        semantic_verifier=ControlledNLI("entailment"),
    )
    result = pipeline.run_from_retrieval(value, artifact_dir=tmp_path / "b0")
    assert result["response"]["status"] == "ANSWERED"
    assert replay(tmp_path / "b0")["response"] == result["response"]
    _, data = load_record(tmp_path / "b0")
    assert set(data["b0_registry"]["units_by_id"]) == {"u1"}
    assert data["context"]["schema_version"] == 1
    assert "support_obligations" not in data["context"]
    assert result["trace"]["verification_scope"]["semantic_support"] == "DIAGNOSTIC_ONLY"
