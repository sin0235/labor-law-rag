import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    _input_state,
    complete_provision_indexes,
    prepare_provision_indexes,
)
from labor_law_rag.retrieval import dense as dense_retrieval
from scripts.import_provision_kaggle import (
    ImportBundleError,
    import_provision_bundle,
)
from tests.integration.test_metadata_index import _write_json, _write_units
from tests.integration.test_provision_index import (
    _MODEL_REVISION,
    _FakeSentenceTransformer,
    _provision_fixture,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_value(path: Path, value: dict) -> str:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return _sha(path)


def _rewrite_zip(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(name, data)


def _zip_files(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _transfer_fixture(tmp_path, monkeypatch):
    units_path, catalog_path, _ = _provision_fixture(tmp_path)
    rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    source_uuid = "11111111-1111-4111-8111-111111111111"
    for row in rows:
        row["provenance"]["artifact_id"] = source_uuid
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run_id = "8974484b-ada5-427d-8a17-6b258aa2b9f0"
    run["logical_units_run_id"] = run_id
    run["output_sha256"][units_path.name] = units_sha
    _write_json(run_path, run)

    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    origin_dir = tmp_path / "artifacts/indexes/expand/2026-09-04/c1/gpu-2026-10-01"
    prepare_provision_indexes(units_path, catalog_path, origin_dir)
    completed = complete_provision_indexes(units_path, catalog_path, origin_dir)
    assert completed["status"] == "SUCCEEDED"

    provision_path = origin_dir / "provision_manifest.json"
    provision = json.loads(provision_path.read_text(encoding="utf-8"))
    provision["source"]["logical_retrieval_units.jsonl"]["path"] = (
        "/kaggle/input/source/logical_retrieval_units.jsonl"
    )
    provision["source"]["run.json"]["path"] = "/kaggle/input/source/run.json"
    provision["source"]["catalog.json"]["path"] = "/kaggle/input/source/catalog.json"

    manifest_paths = {
        "metadata": origin_dir / "metadata/index_manifest.json",
        "sparse": origin_dir / "sparse/sparse_manifest.json",
        "dense": origin_dir / "dense/dense_manifest.json",
    }
    for name, path in manifest_paths.items():
        value = json.loads(path.read_text(encoding="utf-8"))
        value["inputs"]["logical_retrieval_units.jsonl"]["path"] = (
            "/kaggle/input/source/logical_retrieval_units.jsonl"
        )
        if name == "metadata":
            value["inputs"]["catalog.json"]["path"] = "/kaggle/input/source/catalog.json"
            value["inputs"]["run.json"]["path"] = "/kaggle/input/source/run.json"
        else:
            value["inputs"]["metadata_index_manifest.json"]["path"] = (
                "/kaggle/working/repo/artifacts/indexes/metadata/index_manifest.json"
            )
            value["inputs"]["metadata_index_manifest.json"]["sha256"] = hashlib.sha256(
                manifest_paths["metadata"].read_bytes()
            ).hexdigest()
        _write_value(path, value)
        channel = provision["channels"][name]
        channel["manifest_sha256"] = _sha(path)

    _write_value(provision_path, provision)
    archive_path = tmp_path / "provision_c1_bundle.zip"
    _rewrite_zip(
        archive_path,
        {
            path.relative_to(origin_dir).as_posix(): path.read_bytes()
            for path in sorted(origin_dir.rglob("*"))
            if path.is_file()
        },
    )

    _run, units, state = _input_state(units_path, catalog_path)
    repo_root = units_path.resolve().parents[6]
    source_paths = {
        "logical_retrieval_units.jsonl": units_path,
        "run.json": run_path,
        "catalog.json": catalog_path,
    }
    source_files = {
        path.resolve().relative_to(repo_root).as_posix(): {
            "sha256": _sha(path),
            "bytes": path.stat().st_size,
        }
        for path in source_paths.values()
    }
    source_bundle_path = tmp_path / "source_bundle.zip"
    _rewrite_zip(
        source_bundle_path,
        {name: path.read_bytes() for name, path in zip(source_files, source_paths.values())},
    )
    code_path = "src/example.py"
    code_bytes = b"VALUE = 1\n"
    code_files = {
        code_path: {"sha256": hashlib.sha256(code_bytes).hexdigest(), "bytes": len(code_bytes)}
    }
    code_snapshot_path = tmp_path / "code_snapshot.zip"
    _rewrite_zip(code_snapshot_path, {code_path: code_bytes})
    code_sha = _sha(code_snapshot_path)
    source_bundle_sha = _sha(source_bundle_path)
    input_manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "scope": "CONTENT_INDEX",
        "normative_snapshot_status": "NOT_CERTIFIED",
        "model": {"name": "BAAI/bge-m3", "revision": _MODEL_REVISION},
        "base_git_sha": "a" * 40,
        "source_local_git_sha": "e" * 40,
        "model_revision": _MODEL_REVISION,
        "source_bundle": {"file": "source_bundle.zip", "sha256": source_bundle_sha},
        "source_bundle_sha256": source_bundle_sha,
        "code_snapshot": {"file": "code_snapshot.zip", "sha256": code_sha},
        "code_snapshot_sha256": code_sha,
        "source_files": source_files,
        "code_files": code_files,
        "source_sha256": {
            "logical_retrieval_units.jsonl": state["units_sha256"],
            "run.json": state["run_sha256"],
            "catalog.json": state["catalog_sha256"],
        },
        "source_run_uuid": run_id,
        "source_uuids": [source_uuid],
        "counts": {
            "units": len(units),
            "unit_types": state["counts"]["unit_types"],
        },
    }
    input_manifest_path = tmp_path / "input_manifest.json"
    _write_value(input_manifest_path, input_manifest)
    origin_mapping = origin_dir / "dense/row_id_to_unit_id.json"
    origin_dense_manifest = origin_dir / "dense/dense_manifest.json"
    receipt = {
        "status": "SUCCEEDED",
        "scope": "CONTENT_INDEX",
        "normative_snapshot_status": "NOT_CERTIFIED",
        "archive_sha256": _sha(archive_path),
        "input_manifest_sha256": _sha(input_manifest_path),
        "code_snapshot_sha256": code_sha,
        "source_bundle_sha256": source_bundle_sha,
        "base_git_sha": input_manifest["base_git_sha"],
        "source_local_git_sha": input_manifest["source_local_git_sha"],
        "source_units_sha256": state["units_sha256"],
        "source_run_uuid": run_id,
        "model_revision": _MODEL_REVISION,
        "unit_count": len(units),
        "vector_count": len(json.loads(origin_mapping.read_text())["vector_row_ids"]),
        "provision_manifest_sha256": _sha(provision_path),
        "dense_manifest_sha256": _sha(origin_dense_manifest),
        "dense_vector_sha256": _sha(origin_dir / "dense/embeddings.npy"),
        "dense_mapping_sha256": _sha(origin_mapping),
    }
    receipt_path = tmp_path / "kaggle_run_receipt.json"
    _write_value(receipt_path, receipt)
    output_dir = tmp_path / "artifacts/indexes/expand/2026-09-04/c1/imported-2026-10-01"
    return {
        "units_path": units_path,
        "catalog_path": catalog_path,
        "origin_dir": origin_dir,
        "archive_path": archive_path,
        "receipt_path": receipt_path,
        "input_manifest_path": input_manifest_path,
        "output_dir": output_dir,
        "input_manifest": input_manifest,
        "receipt": receipt,
        "provision_path": provision_path,
    }


def _import(fixture):
    return import_provision_bundle(
        fixture["archive_path"],
        fixture["receipt_path"],
        fixture["input_manifest_path"],
        fixture["units_path"],
        fixture["catalog_path"],
        fixture["output_dir"],
    )


def test_import_rebinds_remote_paths_and_preserves_dense_payload_bytes(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    original_vectors = (fixture["origin_dir"] / "dense/embeddings.npy").read_bytes()
    original_mapping = (fixture["origin_dir"] / "dense/row_id_to_unit_id.json").read_bytes()
    origin_dense = json.loads(
        (fixture["origin_dir"] / "dense/dense_manifest.json").read_text(encoding="utf-8")
    )

    result = _import(fixture)

    output_dir = fixture["output_dir"]
    assert result["bundle"]["status"] == "SUCCEEDED"
    assert result["bundle"]["scope"] == "CONTENT_INDEX"
    assert result["bundle"]["normative_snapshot_status"] == "NOT_CERTIFIED"
    assert (output_dir / "dense/embeddings.npy").read_bytes() == original_vectors
    assert (output_dir / "dense/row_id_to_unit_id.json").read_bytes() == original_mapping
    assert (output_dir / "metadata/metadata.jsonl").read_bytes() == (
        fixture["origin_dir"] / "metadata/metadata.jsonl"
    ).read_bytes()
    local_dense = json.loads((output_dir / "dense/dense_manifest.json").read_text(encoding="utf-8"))
    assert local_dense["encoding"] == origin_dense["encoding"]
    assert local_dense["counts"] == origin_dense["counts"]
    assert local_dense["output_sha256"] == origin_dense["output_sha256"]
    assert local_dense["inputs"]["logical_retrieval_units.jsonl"] == {
        "path": fixture["units_path"].resolve().as_posix(),
        "sha256": fixture["input_manifest"]["source_sha256"]["logical_retrieval_units.jsonl"],
    }
    assert local_dense["inputs"]["metadata_index_manifest.json"]["sha256"] == _sha(
        output_dir / "metadata/index_manifest.json"
    )
    local_metadata = json.loads(
        (output_dir / "metadata/index_manifest.json").read_text(encoding="utf-8")
    )
    assert local_metadata["inputs"]["logical_retrieval_units.jsonl"]["path"] == (
        fixture["units_path"].resolve().as_posix()
    )
    local_sparse = json.loads(
        (output_dir / "sparse/sparse_manifest.json").read_text(encoding="utf-8")
    )
    assert (
        local_sparse["inputs"]["logical_retrieval_units.jsonl"]["sha256"]
        == (fixture["input_manifest"]["source_sha256"]["logical_retrieval_units.jsonl"])
    )
    assert Path(result["transfer_receipt"]).parent == output_dir.parent
    assert result["origin_dir"].is_dir()
    assert (result["origin_dir"] / "dense/dense_manifest.json").read_bytes() == (
        fixture["origin_dir"] / "dense/dense_manifest.json"
    ).read_bytes()
    assert "reviewer" not in json.loads(
        Path(result["transfer_receipt"]).read_text(encoding="utf-8")
    )


def test_rejects_tampered_archive_and_keeps_target_absent(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    with fixture["archive_path"].open("ab") as archive:
        archive.write(b"tampered")

    with pytest.raises(ImportBundleError, match="receipt"):
        _import(fixture)
    assert not fixture["output_dir"].exists()


def test_rejects_changed_source_before_creating_target(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    with fixture["units_path"].open("a", encoding="utf-8") as units:
        units.write("\n")

    with pytest.raises(ProvisionIndexError):
        _import(fixture)
    assert not fixture["output_dir"].exists()


def test_rejects_bundle_with_different_model_before_creating_target(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    files = _zip_files(fixture["archive_path"])
    dense_name = "dense/dense_manifest.json"
    dense_manifest = json.loads(files[dense_name])
    dense_manifest["model"]["revision"] = "0" * 40
    files[dense_name] = (json.dumps(dense_manifest) + "\n").encode()
    provision = json.loads(files["provision_manifest.json"])
    provision["model"]["revision"] = "0" * 40
    provision["channels"]["dense"]["manifest_sha256"] = hashlib.sha256(
        files[dense_name]
    ).hexdigest()
    files["provision_manifest.json"] = (json.dumps(provision) + "\n").encode()
    _rewrite_zip(fixture["archive_path"], files)
    fixture["receipt"].update(
        {
            "archive_sha256": _sha(fixture["archive_path"]),
            "provision_manifest_sha256": hashlib.sha256(
                files["provision_manifest.json"]
            ).hexdigest(),
            "dense_manifest_sha256": hashlib.sha256(files[dense_name]).hexdigest(),
        }
    )
    _write_value(fixture["receipt_path"], fixture["receipt"])

    with pytest.raises(ImportBundleError, match="model pin"):
        _import(fixture)
    assert not fixture["output_dir"].exists()


def test_rejects_unsafe_zip_entry_before_creating_target(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    files = _zip_files(fixture["archive_path"])
    files["../credential.txt"] = b"never extracted"
    _rewrite_zip(fixture["archive_path"], files)
    fixture["receipt"]["archive_sha256"] = _sha(fixture["archive_path"])
    _write_value(fixture["receipt_path"], fixture["receipt"])

    with pytest.raises(ImportBundleError, match="ZIP"):
        _import(fixture)
    assert not fixture["output_dir"].exists()


def test_rejects_resigned_dense_mapping_that_changes_row_space(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    files = _zip_files(fixture["archive_path"])
    mapping_name = "dense/row_id_to_unit_id.json"
    mapping = json.loads(files[mapping_name])
    mapping["unit_ids"][0] = "tampered-unit"
    files[mapping_name] = (json.dumps(mapping, sort_keys=True) + "\n").encode()
    dense_manifest_name = "dense/dense_manifest.json"
    dense_manifest = json.loads(files[dense_manifest_name])
    dense_manifest["output_sha256"]["row_id_to_unit_id.json"] = hashlib.sha256(
        files[mapping_name]
    ).hexdigest()
    files[dense_manifest_name] = (json.dumps(dense_manifest) + "\n").encode()
    provision = json.loads(files["provision_manifest.json"])
    provision["channels"]["dense"]["manifest_sha256"] = hashlib.sha256(
        files[dense_manifest_name]
    ).hexdigest()
    provision["channels"]["dense"]["output_sha256"] = dense_manifest["output_sha256"]
    files["provision_manifest.json"] = (json.dumps(provision) + "\n").encode()
    _rewrite_zip(fixture["archive_path"], files)
    fixture["receipt"].update(
        {
            "archive_sha256": _sha(fixture["archive_path"]),
            "provision_manifest_sha256": hashlib.sha256(
                files["provision_manifest.json"]
            ).hexdigest(),
            "dense_manifest_sha256": hashlib.sha256(files[dense_manifest_name]).hexdigest(),
            "dense_mapping_sha256": hashlib.sha256(files[mapping_name]).hexdigest(),
        }
    )
    _write_value(fixture["receipt_path"], fixture["receipt"])

    with pytest.raises(ImportBundleError, match="mapping"):
        _import(fixture)
    assert not fixture["output_dir"].exists()


def test_reused_output_is_preserved(tmp_path, monkeypatch):
    fixture = _transfer_fixture(tmp_path, monkeypatch)
    _import(fixture)
    bundle_before = (fixture["output_dir"] / "provision_manifest.json").read_bytes()

    with pytest.raises(ProvisionIndexError, match="đã tồn tại"):
        _import(fixture)
    assert (fixture["output_dir"] / "provision_manifest.json").read_bytes() == bundle_before
