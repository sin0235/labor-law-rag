"""Fixture chứng minh thời điểm khóa nhãn; không chạy mô hình hoặc thêm gold."""

from pathlib import Path

import pytest

from labor_law_rag.evaluation import source_temporal_runtime as runtime
from labor_law_rag.evaluation.cohort_sources import canonical, digest


def _fixture(tmp_path):
    source = tmp_path / "expand/source"
    source.mkdir(parents=True)
    (source / "manifest.json").write_bytes(canonical({"namespace": "expand"}))
    source_hash = digest((source / "manifest.json").read_bytes())
    family = tmp_path / "expand/family"
    family.mkdir()
    (family / "manifest.json").write_bytes(
        canonical({"source_manifest_sha256": source_hash, "gold_manifest_sha256": "a" * 64})
    )
    indexes = {
        s: {"index_manifest_sha256": "b" * 64, "metadata_sha256": "c" * 64} for s in ("B0", "C1")
    }
    binding = tmp_path / "expand/binding.json"
    binding.write_bytes(
        canonical(
            {
                "source_manifest_sha256": source_hash,
                "corpus_manifest_sha256": "d" * 64,
                "index_inputs": indexes,
            }
        )
    )
    alignment = tmp_path / "expand/alignment.json"
    alignment.write_bytes(
        canonical(
            {
                "namespace": "expand",
                "artifact_kind": "SOURCE_TEMPORAL_VERSION_ALIGNMENT",
                "source_cohort_manifest_sha256": source_hash,
                "gold_manifest_sha256": "a" * 64,
                "corpus_manifest_sha256": "d" * 64,
                "index_inputs": indexes,
                "clause_bindings": {"B0": {}, "C1": {}},
            }
        )
    )
    return source, binding, alignment, family, tmp_path / "expand/run"


def test_temporal_commitment_exists_before_first_consumer_call(tmp_path, monkeypatch):
    source, binding, alignment, family, output = _fixture(tmp_path)

    def fake_consumer(dataset, binding_path, pipelines, out, **kwargs):
        assert Path(str(out) + ".temporal_precommit.json").is_file()
        assert not out.exists()
        assert (
            dataset == source and binding_path == binding and kwargs["family_audit_dir"] == family
        )
        out.mkdir()
        receipt = {"status": "CONSUMER_RUN_FINISHED"}
        (out / "execution_receipt.json").write_bytes(canonical(receipt))
        return receipt

    monkeypatch.setattr(runtime, "run_source_queries", fake_consumer)
    result = runtime.run_temporal_queries(
        source, binding, alignment, {}, output, family_audit_dir=family
    )
    assert result["status"] == "TEMPORAL_PRECOMMITTED_CONSUMER_RUN_FINISHED"
    assert result["precommit_sha256"] == digest((output / "temporal_precommit.json").read_bytes())
    assert not Path(str(output) + ".temporal_precommit.json").exists()
    with pytest.raises(FileExistsError):
        runtime.run_temporal_queries(
            source, binding, alignment, {}, output, family_audit_dir=family
        )


def test_changed_alignment_is_rejected_after_consumer_and_keeps_initial_evidence(
    tmp_path, monkeypatch
):
    source, binding, alignment, family, output = _fixture(tmp_path)

    def fake_consumer(*_args, **_kwargs):
        output.mkdir()
        alignment.write_bytes(b"changed")
        return {"status": "CONSUMER_RUN_FINISHED"}

    monkeypatch.setattr(runtime, "run_source_queries", fake_consumer)
    with pytest.raises(ValueError, match="đổi trong khi chạy"):
        runtime.run_temporal_queries(
            source, binding, alignment, {}, output, family_audit_dir=family
        )
    assert Path(str(output) + ".temporal_precommit.json").is_file()
    assert not (output / "temporal_execution_receipt.json").exists()


def test_scoring_subset_is_locked_before_inference_without_replacing_input(tmp_path, monkeypatch):
    source, binding, alignment, family, output = _fixture(tmp_path)
    from labor_law_rag.evaluation import source_runtime

    monkeypatch.setattr(
        source_runtime,
        "load_source_queries",
        lambda *_: ({}, [{"query_id": "q1"}, {"query_id": "q2"}]),
    )

    def consumer(dataset, _binding, _pipelines, out, **_kwargs):
        from labor_law_rag.evaluation.cohort_sources import strict_json

        assert dataset == source
        locked = strict_json(Path(str(out) + ".temporal_precommit.json").read_bytes())
        assert locked["scoring_query_ids"] == ["q2"]
        out.mkdir()
        receipt = {"status": "CONSUMER_RUN_FINISHED"}
        (out / "execution_receipt.json").write_bytes(canonical(receipt))
        return receipt

    monkeypatch.setattr(runtime, "run_source_queries", consumer)
    with pytest.raises(ValueError, match="subset input"):
        runtime.run_temporal_queries(
            source,
            binding,
            alignment,
            {},
            output,
            family_audit_dir=family,
            scoring_query_ids=["q1", "q1"],
        )
    runtime.run_temporal_queries(
        source, binding, alignment, {}, output, family_audit_dir=family, scoring_query_ids=["q2"]
    )


def test_execution_subset_is_locked_before_native_call_and_bounds_scoring(tmp_path, monkeypatch):
    source, binding, alignment, family, output = _fixture(tmp_path)
    from labor_law_rag.evaluation import source_runtime
    from labor_law_rag.evaluation.cohort_sources import strict_json

    monkeypatch.setattr(
        source_runtime,
        "load_source_queries",
        lambda *_: ({}, [{"query_id": "q1"}, {"query_id": "q2"}]),
    )

    def consumer(dataset, _binding, _pipelines, out, **kwargs):
        assert dataset == source and kwargs["execution_query_ids"] == ["q2"]
        locked = strict_json(Path(str(out) + ".temporal_precommit.json").read_bytes())
        assert locked["execution_query_ids"] == locked["scoring_query_ids"] == ["q2"]
        out.mkdir()
        receipt = {"status": "CONSUMER_RUN_FINISHED", "execution_query_ids": ["q2"]}
        (out / "execution_receipt.json").write_bytes(canonical(receipt))
        return receipt

    monkeypatch.setattr(runtime, "run_source_queries", consumer)
    with pytest.raises(ValueError, match="scoring.*execution"):
        runtime.run_temporal_queries(
            source,
            binding,
            alignment,
            {},
            output,
            family_audit_dir=family,
            execution_query_ids=["q2"],
            scoring_query_ids=["q1"],
        )
    assert not Path(str(output) + ".temporal_precommit.json").exists()
    runtime.run_temporal_queries(
        source, binding, alignment, {}, output, family_audit_dir=family, execution_query_ids=["q2"]
    )
