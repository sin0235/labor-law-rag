"""Kiểm tra xuất nguyên trạng, lineage, bất biến và phát hiện sửa bundle."""

import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.corpus.export import STAGES, export_corpus, verify_corpus

SNAPSHOT = "2026-09-04"


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source(root):
    source = root / "data/processed/expand" / SNAPSHOT / "offline"
    catalog = source / "catalog" / "expanded.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({"snapshot_cutoff": SNAPSHOT}))
    units = b'{"state":"UNKNOWN","text":"source"}\n'
    units_hash = hashlib.sha256(units).hexdigest()
    for stage in STAGES:
        if stage == "catalog":
            continue
        directory = source / stage
        directory.mkdir(parents=True)
        name = (
            "logical_retrieval_units.jsonl"
            if stage in ("logical_units", "b0_articles")
            else "data.jsonl"
        )
        data = directory / name
        data.write_bytes(units)
        run = {
            "status": "SUCCEEDED",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": _hash(catalog),
            "output_sha256": {name: _hash(data)},
            "normative_snapshot_status": "NOT_CERTIFIED",
        }
        if stage in ("logical_units", "b0_articles"):
            run["logical_units_run_id"] = "same-run"
        if stage == "b0_articles":
            run["inputs"] = {"logical_retrieval_units.jsonl": units_hash}
        (directory / "run.json").write_text(json.dumps(run))
    manifest = root / "data/manifests/expand/augmented" / f"official_sources_{SNAPSHOT}.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"source":"official"}')
    for stage in ("logical_units", "b0_articles"):
        run_path = source / stage / "run.json"
        run = json.loads(run_path.read_text())
        run.setdefault("inputs", {})["source_manifest.json"] = _hash(manifest)
        run_path.write_text(json.dumps(run))
    return source


def test_export_preserves_bytes_and_rejects_changes(tmp_path):
    source = _source(tmp_path)
    manifest = export_corpus(tmp_path)
    output = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    assert verify_corpus(output) == manifest == export_corpus(tmp_path)
    assert manifest["benchmark_gold_authorized"] is False
    assert "normative_snapshot_status" not in manifest["producer_states"]["logical_units"]
    for name, row in manifest["files"].items():
        assert output / name == Path(row["source_path"])
    units = output / "logical_units/logical_retrieval_units.jsonl"
    original = units.read_bytes()
    units.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="inventory/checksum"):
        verify_corpus(output)
    units.write_bytes(original)
    (output / "identity/extra.json").write_text("{}")
    with pytest.raises(ValueError, match="inventory/checksum"):
        verify_corpus(output)
    (output / "identity/extra.json").unlink()
    path = source / "identity" / "data.jsonl"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="producer checksum"):
        export_corpus(tmp_path)
    with pytest.raises(ValueError, match="inventory/checksum"):
        verify_corpus(output)


def test_export_rejects_inconsistent_lineage_and_symlinks(tmp_path):
    source = _source(tmp_path)
    run_path = source / "b0_articles" / "run.json"
    run = json.loads(run_path.read_text())
    run["inputs"]["logical_retrieval_units.jsonl"] = "0" * 64
    run_path.write_text(json.dumps(run))
    with pytest.raises(ValueError, match="B0/C1 logical source"):
        export_corpus(tmp_path)
    assert not (tmp_path / "data/processed/expand" / SNAPSHOT / "offline/manifest.json").exists()
    run["inputs"]["logical_retrieval_units.jsonl"] = hashlib.sha256(
        (source / "logical_units" / "logical_retrieval_units.jsonl").read_bytes()
    ).hexdigest()
    run_path.write_text(json.dumps(run))
    (source / "identity" / "link").symlink_to(run_path)
    with pytest.raises(ValueError, match="regular file"):
        export_corpus(tmp_path)


def test_republish_updates_manifest_without_copying_producer(tmp_path):
    source = _source(tmp_path)
    original = export_corpus(tmp_path)
    data = source / "identity/data.jsonl"
    data.write_bytes(b'{"state":"CONFLICT"}\n')
    run_path = source / "identity/run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"]["data.jsonl"] = _hash(data)
    run_path.write_text(json.dumps(run))
    current = export_corpus(tmp_path)
    assert current != original
    assert verify_corpus(source) == current
    assert current["files"]["identity/data.jsonl"]["source_path"] == str(data)
    assert not (tmp_path / "artifacts/indexes/expand").exists()


def test_publish_failure_preserves_previous_manifest(tmp_path, monkeypatch):
    source = _source(tmp_path)
    original = export_corpus(tmp_path)

    def fail_replace(*args):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="disk full"):
        export_corpus(tmp_path)
    assert verify_corpus(source) == original
    assert sorted(p.name for p in source.iterdir()) == sorted([*STAGES, "manifest.json"])


def test_export_accepts_current_corpus_paths_and_verifies_source_manifest(tmp_path):
    source = _source(tmp_path)
    target = tmp_path / "data/processed/expand" / SNAPSHOT / "step7/offline"
    target.parent.mkdir(parents=True)
    source.rename(target)
    old_manifest = (
        tmp_path / "data/manifests/expand/augmented" / f"official_sources_{SNAPSHOT}.json"
    )
    current_manifest = tmp_path / "data/manifests/expand/current/official_sources.json"
    current_manifest.parent.mkdir(parents=True)
    old_manifest.rename(current_manifest)
    manifest = export_corpus(tmp_path, output_dir=target, source_manifest_path=current_manifest)
    assert verify_corpus(target) == manifest
    assert manifest["source_manifest"]["path"] == str(current_manifest)
    assert not source.exists()
    current_manifest.write_text('{"source":"modified"}')
    with pytest.raises(ValueError, match="source manifest"):
        verify_corpus(target)


def _indexes(root):
    from labor_law_rag.corpus.export import export_corpus

    corpus = export_corpus(root)
    base = root / "data/processed/expand" / SNAPSHOT / "indexes"
    for system, stage in (("b0", "b0_articles"), ("c1", "logical_units")):
        channels = {}
        for channel, filename in (
            ("metadata", "index_manifest.json"),
            ("sparse", "sparse_manifest.json"),
            ("dense", "dense_manifest.json"),
        ):
            directory = base / system / channel
            directory.mkdir(parents=True)
            data = directory / "data.bin"
            data.write_bytes(b"index")
            manifest = {
                "status": "SUCCEEDED",
                "snapshot_cutoff": SNAPSHOT,
                "namespace": "expand",
                "output_sha256": {"data.bin": _hash(data)},
                "inputs": {
                    "logical_retrieval_units.jsonl": {
                        "path": corpus["files"][f"{stage}/logical_retrieval_units.jsonl"][
                            "source_path"
                        ],
                        "sha256": corpus["files"][f"{stage}/logical_retrieval_units.jsonl"][
                            "sha256"
                        ],
                    }
                },
            }
            if channel != "metadata":
                metadata = base / system / "metadata/index_manifest.json"
                manifest["inputs"]["metadata_index_manifest.json"] = {
                    "path": str(metadata),
                    "sha256": _hash(metadata),
                }
            path = directory / filename
            path.write_text(json.dumps(manifest))
            channels[channel] = {
                "path": channel,
                "manifest": filename,
                "manifest_sha256": _hash(path),
            }
        if system == "c1":
            (base / system / "provision_manifest.json").write_text(
                json.dumps({"status": "SUCCEEDED", "channels": channels})
            )
    graph = base.parent / "graph"
    graph.mkdir()
    nodes = graph / "graph_nodes.jsonl"
    nodes.write_bytes(b'{"status":"UNKNOWN"}\n')
    (graph / "manifest.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": SNAPSHOT,
                "logical_units_sha256": corpus["files"][
                    "logical_units/logical_retrieval_units.jsonl"
                ]["sha256"],
                "output_sha256": {nodes.name: _hash(nodes)},
                "normative_graph_status": "NOT_CERTIFIED",
            }
        )
    )
    return base


def test_completed_release_exports_graph_indexes_and_rebinds(tmp_path):
    from labor_law_rag.corpus.completed import export_completed, verify_completed

    source = _source(tmp_path)
    base = _indexes(tmp_path)
    original_metadata = (base / "c1/metadata/index_manifest.json").read_bytes()
    pending = source / "pending"
    pending.mkdir(parents=True)
    (pending / "run.json").write_text('{"status":"READY_FOR_REVIEW"}')
    done = source / "finished"
    done.mkdir(parents=True)
    data = done / "data.jsonl"
    data.write_text('{"status":"CANDIDATE"}\n')
    (done / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": SNAPSHOT,
                "output_sha256": {data.name: _hash(data)},
            }
        )
    )
    for name in ("base_rule_review", "double_review", "manual_review", "reconciliation"):
        directory = source / name
        directory.mkdir(parents=True)
        (directory / "run.json").write_text('{"status":"READY_FOR_MANUAL_REVIEW"}')
    result = export_completed(tmp_path)
    for name in ("base_rule_review", "double_review", "manual_review", "reconciliation"):
        record = result["excluded_artifacts"][name]
        assert record["reason_code"] == "LEGACY_CORPUS_REVIEW_NOT_REQUIRED"
        assert record["export_blocker"] is False
        assert record["manual_review_required"] is False
    assert result == verify_completed(tmp_path) == export_completed(tmp_path)
    out = tmp_path / "data/processed/expand" / SNAPSHOT
    assert (out / "graph/graph_nodes.jsonl").read_bytes() == (
        base.parent / "graph/graph_nodes.jsonl"
    ).read_bytes()
    assert "normative_graph_status" not in result["producer_states"]["graph"]
    assert result["excluded_artifacts"]["pending"]["source_status"] == "READY_FOR_REVIEW"
    assert result["corpus_manual_review_required"] is False
    assert "not_completed" not in result
    assert (out / "offline/finished/data.jsonl").read_bytes() == data.read_bytes()
    assert (base / "c1/metadata/index_manifest.json").read_bytes() == original_metadata
    assert Path(result["index_paths"]["c1"]) == base / "c1"
    metadata = out / "indexes/c1/metadata/index_manifest.json"
    sparse = json.loads((out / "indexes/c1/sparse/sparse_manifest.json").read_text())
    binding = sparse["inputs"]["metadata_index_manifest.json"]
    assert binding == {"path": str(metadata), "sha256": _hash(metadata)}
    units = json.loads(metadata.read_text())["inputs"]["logical_retrieval_units.jsonl"]
    assert units["path"] == str(
        tmp_path
        / "data/processed/expand"
        / SNAPSHOT
        / "offline"
        / "logical_units/logical_retrieval_units.jsonl"
    )
    bundle = json.loads((out / "indexes/c1/provision_manifest.json").read_text())
    assert bundle["channels"]["metadata"]["manifest_sha256"] == _hash(metadata)
    nodes = out / "graph/graph_nodes.jsonl"
    nodes.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="inventory/checksum"):
        verify_completed(tmp_path)


def test_completed_release_rejects_corrupt_graph(tmp_path):
    from labor_law_rag.corpus.completed import export_completed

    _source(tmp_path)
    base = _indexes(tmp_path)
    (base.parent / "graph/graph_nodes.jsonl").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="producer checksum"):
        export_completed(tmp_path)
    assert not (tmp_path / "data/processed/expand" / SNAPSHOT / "manifest.json").exists()
