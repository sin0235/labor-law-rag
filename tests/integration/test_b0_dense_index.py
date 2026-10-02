import hashlib
import json

import numpy as np
import pytest

from labor_law_rag.indexing import b0_dense
from labor_law_rag.indexing.b0_dense import (
    DenseIndexError,
    _build_dense_index,
    search_dense,
    verify_dense_index,
    verify_main,
)

_GIT_SHA = "a" * 40


class FakeOutOfMemoryError(RuntimeError):
    pass


class FakeCuda:
    OutOfMemoryError = FakeOutOfMemoryError

    @staticmethod
    def empty_cache():
        pass


class FakeTorch:
    cuda = FakeCuda


class FakeTokenizer:
    @staticmethod
    def encode(text, **_kwargs):
        return text.split()


class FakeEncoder:
    def __init__(self, oom_above=4):
        self.oom_above = oom_above
        self.calls = []

    def encode(self, texts, *, batch_size, **_kwargs):
        self.calls.append((len(texts), batch_size))
        if batch_size > self.oom_above:
            raise FakeOutOfMemoryError("CUDA out of memory")
        vectors = np.zeros((len(texts), 1024), dtype=np.float32)
        vectors[:, 0] = 3
        vectors[:, 1] = 4
        return {"dense_vecs": vectors}


def _write_inputs(tmp_path, *, blocking_count=0):
    units_path = tmp_path / "logical_retrieval_units.jsonl"
    rows = [
        {"unit_id": "window-a-1", "source_entity_id": "article-a", "retrieval_text": "one"},
        {"unit_id": "window-a-2", "source_entity_id": "article-a", "retrieval_text": "two"},
        {"unit_id": "window-b-1", "source_entity_id": "article-b", "retrieval_text": "three"},
    ]
    units_path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    units_sha256 = hashlib.sha256(units_path.read_bytes()).hexdigest()
    coverage_path = tmp_path / "coverage_report.json"
    coverage_path.write_text(
        json.dumps(
            {
                "status": "SUCCEEDED" if blocking_count == 0 else "BLOCKED",
                "counts": {"blocker_count": blocking_count},
            }
        ),
        encoding="utf-8",
    )
    run_path = tmp_path / "run.json"
    run_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "status": "SUCCEEDED",
                "snapshot_cutoff": "2026-09-04",
                "output_sha256": {
                    units_path.name: units_sha256,
                    coverage_path.name: hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
                },
            }
        ),
        encoding="utf-8",
    )
    bundle_path = tmp_path / "input_manifest.json"
    bundle_path.write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "namespace": "expand",
                "snapshot_cutoff": "2026-09-04",
                "expected_git_sha": _GIT_SHA,
                "units_filename": units_path.name,
                "run_filename": run_path.name,
                "coverage_filename": coverage_path.name,
                "input_sha256": {
                    units_path.name: hashlib.sha256(units_path.read_bytes()).hexdigest(),
                    run_path.name: hashlib.sha256(run_path.read_bytes()).hexdigest(),
                    coverage_path.name: hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
                },
            }
        ),
        encoding="utf-8",
    )
    return units_path, run_path, coverage_path, bundle_path


def test_build_dense_index_retries_smaller_batch_and_records_provenance(tmp_path):
    units_path, run_path, coverage_path, bundle_path = _write_inputs(tmp_path)
    encoder = FakeEncoder(oom_above=2)
    output_dir = tmp_path / "dense-index"

    manifest = _build_dense_index(
        units_path,
        run_path,
        coverage_path,
        bundle_path,
        output_dir,
        namespace="expand",
        encoder=encoder,
        tokenizer=FakeTokenizer(),
        torch_module=FakeTorch,
        git_sha=_GIT_SHA,
    )

    vectors = np.load(output_dir / "embeddings.npy")
    assert vectors.shape == (3, 1024)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    assert encoder.calls == [(3, 32), (3, 16), (3, 8), (3, 4), (2, 2), (1, 2)]
    assert manifest["runtime"]["batch_sizes_used"] == [2]
    assert manifest["status"] == "SUCCEEDED"
    assert manifest["counts"]["windows"] == 3
    assert (
        manifest["output_sha256"]["embeddings.npy"]
        == hashlib.sha256((output_dir / "embeddings.npy").read_bytes()).hexdigest()
    )

    mapping = [
        json.loads(line)
        for line in (output_dir / "row_id_to_unit_id.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [row["unit_id"] for row in mapping] == ["window-a-1", "window-a-2", "window-b-1"]


def test_dense_search_aggregates_windows_by_max_score_before_top_k():
    vectors = np.zeros((3, 1024), dtype=np.float32)
    vectors[:, 0] = [0.2, 0.9, 0.8]
    rows = [
        {"row_id": 0, "unit_id": "a1", "source_entity_id": "article-a"},
        {"row_id": 1, "unit_id": "a2", "source_entity_id": "article-a"},
        {"row_id": 2, "unit_id": "b1", "source_entity_id": "article-b"},
    ]

    results = search_dense(vectors, rows, np.eye(1, 1024, dtype=np.float32)[0], top_k=1)

    assert len(results) == 1
    assert results[0]["source_entity_id"] == "article-a"
    assert results[0]["unit_id"] == "a2"
    assert results[0]["row_id"] == 1
    assert results[0]["score"] == pytest.approx(0.9)


def test_dense_builder_rejects_blocked_b0_coverage_before_encoding(tmp_path):
    units_path, run_path, coverage_path, bundle_path = _write_inputs(tmp_path, blocking_count=1)
    encoder = FakeEncoder()

    with pytest.raises(DenseIndexError, match="blocker"):
        _build_dense_index(
            units_path,
            run_path,
            coverage_path,
            bundle_path,
            tmp_path / "dense-index",
            namespace="expand",
            encoder=encoder,
            tokenizer=FakeTokenizer(),
            torch_module=FakeTorch,
            git_sha=_GIT_SHA,
        )

    assert encoder.calls == []


def test_dense_builder_rejects_tampered_input_checksum(tmp_path):
    units_path, run_path, coverage_path, bundle_path = _write_inputs(tmp_path)
    units_path.write_text(units_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    encoder = FakeEncoder()

    with pytest.raises(DenseIndexError, match="checksum cửa sổ"):
        _build_dense_index(
            units_path,
            run_path,
            coverage_path,
            bundle_path,
            tmp_path / "dense-index",
            namespace="expand",
            encoder=encoder,
            tokenizer=FakeTokenizer(),
            torch_module=FakeTorch,
            git_sha=_GIT_SHA,
        )

    assert encoder.calls == []


def test_dense_builder_rejects_overlength_window_without_truncating(tmp_path):
    units_path, run_path, coverage_path, bundle_path = _write_inputs(tmp_path)
    rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    rows[0]["retrieval_text"] = " ".join(["t"] * 8193)
    units_path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][units_path.name] = hashlib.sha256(units_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    bundle["input_sha256"][units_path.name] = hashlib.sha256(units_path.read_bytes()).hexdigest()
    bundle["input_sha256"][run_path.name] = hashlib.sha256(run_path.read_bytes()).hexdigest()
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    encoder = FakeEncoder()
    output_dir = tmp_path / "dense-index"

    with pytest.raises(DenseIndexError, match="vượt giới hạn"):
        _build_dense_index(
            units_path,
            run_path,
            coverage_path,
            bundle_path,
            output_dir,
            namespace="expand",
            encoder=encoder,
            tokenizer=FakeTokenizer(),
            torch_module=FakeTorch,
            git_sha=_GIT_SHA,
        )

    assert encoder.calls == []
    assert not output_dir.exists()


def test_verify_dense_index_checks_commit_and_output_checksums(tmp_path):
    units_path, run_path, coverage_path, bundle_path = _write_inputs(tmp_path)
    index_dir = tmp_path / "dense-index"
    expected_commit = "a" * 40
    _build_dense_index(
        units_path,
        run_path,
        coverage_path,
        bundle_path,
        index_dir,
        namespace="expand",
        encoder=FakeEncoder(),
        tokenizer=FakeTokenizer(),
        torch_module=FakeTorch,
        git_sha=expected_commit,
    )

    verified = verify_dense_index(index_dir, expected_git_sha=expected_commit)
    assert verified["status"] == "VERIFIED"
    assert verified["windows"] == 3
    assert verified["article_versions"] == 2
    assert verified["git_sha"] == expected_commit

    with pytest.raises(DenseIndexError, match="Git commit"):
        verify_dense_index(index_dir, expected_git_sha="b" * 40)

    with (index_dir / "embeddings.npy").open("ab") as handle:
        handle.write(b"corrupt")
    with pytest.raises(DenseIndexError, match="checksum"):
        verify_dense_index(index_dir, expected_git_sha=expected_commit)


def test_verify_cli_runs_smoke_query_and_returns_article_mapping(tmp_path, monkeypatch, capsys):
    units_path, run_path, coverage_path, bundle_path = _write_inputs(tmp_path)
    index_dir = tmp_path / "dense-index"
    _build_dense_index(
        units_path,
        run_path,
        coverage_path,
        bundle_path,
        index_dir,
        namespace="expand",
        encoder=FakeEncoder(),
        tokenizer=FakeTokenizer(),
        torch_module=FakeTorch,
        git_sha=_GIT_SHA,
    )
    monkeypatch.setattr(
        b0_dense, "_load_model", lambda: (FakeEncoder(), FakeTokenizer(), FakeTorch)
    )
    capsys.readouterr()

    verify_main(
        [
            str(index_dir),
            "--expected-git-sha",
            _GIT_SHA,
            "--namespace",
            "expand",
            "--smoke-query",
            "test query",
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert result["smoke_query"]["results"][0]["source_entity_id"] == "article-a"
