"""Nhập bundle dense Kaggle vào một C1 index mới với lineage local."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import stat
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from labor_law_rag.indexing.metadata import _atomic_write, _json, _sha256
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    _input_state,
    _validate_output_path,
    complete_provision_indexes,
    prepare_provision_indexes,
)

_MODEL_NAME = "BAAI/bge-m3"
_MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_MAX_ARCHIVE_BYTES = 2 * 1024**3
_CHANNELS = {
    "metadata": ("metadata", "index_manifest.json", "METADATA_EXACT"),
    "sparse": ("sparse", "sparse_manifest.json", "SPARSE_BM25"),
    "dense": ("dense", "dense_manifest.json", "DENSE_BGE_M3"),
}


class ImportBundleError(ValueError):
    """Lỗi schema, checksum hoặc ZIP của bundle Kaggle."""


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ImportBundleError(f"không đọc được {label}") from error
    if not isinstance(value, dict):
        raise ImportBundleError(f"{label} phải là object JSON")
    return value


def _valid_hash(value: object, pattern: re.Pattern[str], label: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ImportBundleError(f"{label} không phải checksum hợp lệ")
    return value


def _verify_input_archive(path: Path, records: dict, label: str) -> None:
    if path.is_symlink() or not path.is_file():
        raise ImportBundleError(f"thiếu {label} trong thư mục input")
    try:
        with zipfile.ZipFile(path) as archive:
            names: set[str] = set()
            total_size = 0
            for info in archive.infolist():
                _safe_member_name(info.filename)
                mode = info.external_attr >> 16
                if (
                    info.is_dir()
                    or stat.S_IFMT(mode) not in {0, stat.S_IFREG}
                    or info.flag_bits & 0x1
                    or info.filename in names
                    or info.filename not in records
                ):
                    raise ImportBundleError(f"{label} có entry ngoài allowlist")
                names.add(info.filename)
                expected = records[info.filename]
                if info.file_size != expected.get("bytes"):
                    raise ImportBundleError(f"{label} sai kích thước: {info.filename}")
                total_size += info.file_size
                if total_size > _MAX_ARCHIVE_BYTES:
                    raise ImportBundleError(f"{label} vượt giới hạn kích thước")
                digest = hashlib.sha256()
                with archive.open(info) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                if digest.hexdigest() != expected.get("sha256"):
                    raise ImportBundleError(f"{label} sai checksum: {info.filename}")
            if names != set(records):
                raise ImportBundleError(f"{label} thiếu file trong allowlist")
    except (OSError, zipfile.BadZipFile) as error:
        raise ImportBundleError(f"không đọc được {label}") from error


def _load_input_state(
    input_manifest_path: Path,
    units_path: Path,
    catalog_path: Path,
) -> tuple[dict, dict, list[dict], dict, str, str]:
    if any(
        path.is_symlink() or not path.is_file()
        for path in (input_manifest_path, units_path, catalog_path)
    ):
        raise ImportBundleError(
            "input manifest, logical units hoặc catalog thiếu/an toàn không hợp lệ"
        )
    manifest = _read_json(input_manifest_path, "input manifest")
    if (
        manifest.get("schema_version") != 1
        or manifest.get("namespace") != "expand"
        or manifest.get("snapshot_cutoff") != "2026-09-04"
        or manifest.get("scope") != "CONTENT_INDEX"
        or manifest.get("normative_snapshot_status") != "NOT_CERTIFIED"
        or manifest.get("model") != {"name": _MODEL_NAME, "revision": _MODEL_REVISION}
        or manifest.get("model_revision") != _MODEL_REVISION
    ):
        raise ImportBundleError("input manifest sai snapshot, scope hoặc model pin")
    _valid_hash(manifest.get("base_git_sha"), _SHA40, "base_git_sha")
    code_snapshot_sha = _valid_hash(
        manifest.get("code_snapshot_sha256"), _SHA256, "code_snapshot_sha256"
    )
    code_snapshot = manifest.get("code_snapshot")
    if (
        not isinstance(code_snapshot, dict)
        or code_snapshot.get("file") != "code_snapshot.zip"
        or code_snapshot.get("sha256") != code_snapshot_sha
    ):
        raise ImportBundleError("code_snapshot khác code_snapshot_sha256")
    code_files = manifest.get("code_files")
    if not isinstance(code_files, dict) or not code_files:
        raise ImportBundleError("input manifest thiếu code_files")
    for name, record in code_files.items():
        parts = _safe_member_name(name)
        if not (
            name in {"README.md", "pyproject.toml"} or parts[0] == "src" and name.endswith(".py")
        ):
            raise ImportBundleError("code_files chứa path ngoài source allowlist")
        if (
            not isinstance(record, dict)
            or type(record.get("bytes")) is not int
            or record["bytes"] < 0
        ):
            raise ImportBundleError("code_files có record sai schema")
        _valid_hash(record.get("sha256"), _SHA256, "code_files.sha256")
    source_sha256 = manifest.get("source_sha256")
    if not isinstance(source_sha256, dict) or set(source_sha256) != {
        "logical_retrieval_units.jsonl",
        "run.json",
        "catalog.json",
    }:
        raise ImportBundleError("input manifest thiếu source_sha256 đầy đủ")

    run, units, state = _input_state(units_path, catalog_path)
    if state["snapshot_cutoff"] != "2026-09-04":
        raise ImportBundleError("logical units không thuộc snapshot 2026-09-04")
    run_path = state["run_path"]
    local_hashes = {
        "logical_retrieval_units.jsonl": state["units_sha256"],
        "run.json": _sha256(run_path),
        "catalog.json": state["catalog_sha256"],
    }
    if any(
        source_sha256[name] != local_hashes[name] or not _SHA256.fullmatch(str(source_sha256[name]))
        for name in local_hashes
    ):
        raise ImportBundleError("source_sha256 trong input manifest khác nguồn local")
    repo_root = units_path.resolve().parents[6]
    source_paths = {
        "logical_retrieval_units.jsonl": units_path,
        "run.json": run_path,
        "catalog.json": catalog_path,
    }
    expected_source_files = {
        path.resolve().relative_to(repo_root).as_posix(): {
            "sha256": local_hashes[name],
            "bytes": path.stat().st_size,
        }
        for name, path in source_paths.items()
    }
    if manifest.get("source_files") != expected_source_files:
        raise ImportBundleError("source_files trong input manifest khác nguồn local")
    counts = manifest.get("counts")
    if not isinstance(counts, dict) or (
        counts.get("units") != state["counts"]["units"]
        or counts.get("unit_types") != state["counts"]["unit_types"]
    ):
        raise ImportBundleError("counts trong input manifest khác logical units")
    run_uuid = run.get("logical_units_run_id")
    if not isinstance(run_uuid, str) or manifest.get("source_run_uuid") != run_uuid:
        raise ImportBundleError("source_run_uuid trong input manifest khác run.json")
    _valid_hash(manifest.get("source_local_git_sha"), _SHA40, "source_local_git_sha")
    source_bundle = manifest.get("source_bundle")
    if not isinstance(source_bundle, dict):
        raise ImportBundleError("source_bundle sai schema")
    source_bundle_sha = _valid_hash(
        manifest.get("source_bundle_sha256"), _SHA256, "source_bundle_sha256"
    )
    if (
        source_bundle.get("file") != "source_bundle.zip"
        or source_bundle.get("sha256") != source_bundle_sha
    ):
        raise ImportBundleError("source_bundle.sha256 khác source_bundle_sha256")
    source_uuids: set[str] = set()
    for unit in units:
        provenance = unit.get("provenance") or {}
        values = provenance.get("artifact_ids") or [provenance.get("artifact_id")]
        for value in values:
            if isinstance(value, str):
                try:
                    source_uuids.add(str(uuid.UUID(value)))
                except ValueError:
                    continue
    if manifest.get("source_uuids") != sorted(source_uuids):
        raise ImportBundleError("source_uuids trong input manifest khác logical units")
    _verify_input_archive(
        input_manifest_path.parent / "source_bundle.zip", expected_source_files, "source bundle"
    )
    _verify_input_archive(
        input_manifest_path.parent / "code_snapshot.zip", code_files, "code snapshot"
    )
    if _hash_file(input_manifest_path.parent / "source_bundle.zip") != source_bundle_sha:
        raise ImportBundleError("source bundle checksum khác input manifest")
    if _hash_file(input_manifest_path.parent / "code_snapshot.zip") != code_snapshot_sha:
        raise ImportBundleError("code snapshot checksum khác input manifest")
    return manifest, run, units, state, code_snapshot_sha, source_bundle_sha


def _validate_receipt(
    receipt_path: Path,
    archive_path: Path,
    input_manifest_path: Path,
    manifest: dict,
    units: list[dict],
    state: dict,
    code_snapshot_sha: str,
    source_bundle_sha: str | None,
) -> tuple[dict, str, str]:
    if any(path.is_symlink() or not path.is_file() for path in (receipt_path, archive_path)):
        raise ImportBundleError("receipt hoặc ZIP không tồn tại/an toàn không hợp lệ")
    receipt = _read_json(receipt_path, "Kaggle run receipt")
    archive_sha = _hash_file(archive_path)
    input_manifest_sha = _hash_file(input_manifest_path)
    expected = {
        "status": "SUCCEEDED",
        "scope": "CONTENT_INDEX",
        "normative_snapshot_status": "NOT_CERTIFIED",
        "archive_sha256": archive_sha,
        "input_manifest_sha256": input_manifest_sha,
        "code_snapshot_sha256": code_snapshot_sha,
        "base_git_sha": manifest["base_git_sha"],
        "source_local_git_sha": manifest["source_local_git_sha"],
        "source_units_sha256": state["units_sha256"],
        "source_run_uuid": manifest["source_run_uuid"],
        "model_revision": _MODEL_REVISION,
        "unit_count": len(units),
    }
    expected["source_bundle_sha256"] = source_bundle_sha
    if any(receipt.get(name) != value for name, value in expected.items()):
        raise ImportBundleError("run receipt không khớp input, source hoặc ZIP")
    vector_count = receipt.get("vector_count")
    if type(vector_count) is not int or vector_count < len(units):
        raise ImportBundleError("vector_count trong receipt không hợp lệ")
    return receipt, archive_sha, input_manifest_sha


def _safe_member_name(name: str) -> tuple[str, ...]:
    path = PurePosixPath(name)
    if (
        not name
        or len(name) > 240
        or "\\" in name
        or "\x00" in name
        or path.is_absolute()
        or path.as_posix() != name
        or any(part in {"", ".", ".."} or len(part) > 100 for part in path.parts)
        or any(part in {".git", ".venv", "__pycache__", "secrets"} for part in path.parts)
    ):
        raise ImportBundleError("ZIP có tên file không an toàn")
    return path.parts


def _zip_index(archive: zipfile.ZipFile) -> tuple[dict[str, zipfile.ZipInfo], int]:
    infos: dict[str, zipfile.ZipInfo] = {}
    total_size = 0
    for info in archive.infolist():
        parts = _safe_member_name(info.filename)
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if (
            info.is_dir()
            or file_type not in {0, stat.S_IFREG}
            or info.flag_bits & 0x1
            or info.filename in infos
            or parts[0] not in {"provision_manifest.json", "metadata", "sparse", "dense"}
        ):
            raise ImportBundleError("ZIP có entry trùng, đặc biệt hoặc ngoài channel cho phép")
        infos[info.filename] = info
        total_size += info.file_size
        if total_size > _MAX_ARCHIVE_BYTES:
            raise ImportBundleError("ZIP vượt giới hạn kích thước giải nén")
    return infos, total_size


def _read_zip_json(archive: zipfile.ZipFile, infos: dict[str, zipfile.ZipInfo], name: str) -> dict:
    try:
        raw = archive.read(infos[name])
        value = json.loads(raw.decode("utf-8"))
    except (KeyError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ImportBundleError(f"ZIP thiếu hoặc sai JSON: {name}") from error
    if not isinstance(value, dict):
        raise ImportBundleError(f"manifest trong ZIP phải là object: {name}")
    return value


def _channel_outputs(name: str, manifest: dict) -> dict[str, str]:
    outputs = manifest.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise ImportBundleError(f"channel {name} thiếu output checksums")
    allowed_fixed = {
        "metadata": {"metadata.jsonl", "exact_reference_lookup.json"},
        "sparse": {"row_id_to_unit_id.json", "tokenizer.json"},
        "dense": {"embeddings.npy", "row_id_to_unit_id.json"},
    }[name]
    normalized: dict[str, str] = {}
    for filename, checksum in outputs.items():
        parts = _safe_member_name(f"{name}/{filename}")
        if parts[0] != name:
            raise ImportBundleError(f"channel {name} có output ngoài thư mục của nó")
        relative = PurePosixPath(*parts[1:]).as_posix()
        if (
            not relative
            or relative.startswith("/")
            or any(part.startswith(".") for part in parts[1:])
            or (name == "sparse" and relative.startswith("bm25/"))
            and Path(relative).suffix.lower() not in {".npy", ".npz", ".json"}
            or relative not in allowed_fixed
            and not (name == "sparse" and relative.startswith("bm25/"))
        ):
            raise ImportBundleError(f"channel {name} có output path ngoài allowlist")
        normalized[relative] = _valid_hash(checksum, _SHA256, f"{name} output checksum")
    if name == "metadata" and set(normalized) != allowed_fixed:
        raise ImportBundleError("metadata output files không đủ allowlist")
    if name == "dense" and set(normalized) != allowed_fixed:
        raise ImportBundleError("dense output files không đủ allowlist")
    if name == "sparse" and not allowed_fixed.issubset(normalized):
        raise ImportBundleError("sparse output files thiếu row mapping hoặc tokenizer")
    return normalized


def _origin_manifests(
    archive: zipfile.ZipFile,
    infos: dict[str, zipfile.ZipInfo],
    bundle: dict,
    state: dict,
    run: dict,
) -> tuple[dict[str, dict], set[str]]:
    if (
        bundle.get("schema_version") != 1
        or bundle.get("status") != "SUCCEEDED"
        or bundle.get("scope") != "CONTENT_INDEX"
        or bundle.get("namespace") != "expand"
        or bundle.get("snapshot_cutoff") != "2026-09-04"
        or bundle.get("normative_snapshot_status") != "NOT_CERTIFIED"
        or bundle.get("model") != {"name": _MODEL_NAME, "revision": _MODEL_REVISION}
    ):
        raise ImportBundleError("origin provision manifest sai status, scope hoặc model pin")
    source = bundle.get("source") or {}
    for name, _path, sha in (
        ("logical_retrieval_units.jsonl", state["units_path"], state["units_sha256"]),
        ("run.json", state["run_path"], state["run_sha256"]),
        ("catalog.json", state["catalog_path"], state["catalog_sha256"]),
    ):
        record = source.get(name)
        if not isinstance(record, dict) or record.get("sha256") != sha:
            raise ImportBundleError(f"origin khác checksum nguồn local: {name}")
        if name == "run.json" and (
            record.get("run_id") != run.get("logical_units_run_id")
            or record.get("status") != run.get("status")
            or record.get("closure_status") != run.get("closure_status")
        ):
            raise ImportBundleError("origin khác logical units run local")
    counts = bundle.get("counts") or {}
    if any(counts.get(name) != value for name, value in state["counts"].items()):
        raise ImportBundleError("origin provision counts khác toàn bộ local units")

    channels = bundle.get("channels")
    if not isinstance(channels, dict) or set(channels) != set(_CHANNELS):
        raise ImportBundleError("origin phải có đủ metadata, sparse và dense channels")
    manifests: dict[str, dict] = {}
    expected_files = {"provision_manifest.json"}
    manifest_paths = {
        "metadata": "metadata/index_manifest.json",
        "sparse": "sparse/sparse_manifest.json",
        "dense": "dense/dense_manifest.json",
    }
    for name, (directory, manifest_name, index_type) in _CHANNELS.items():
        channel = channels[name]
        manifest_path = manifest_paths[name]
        manifest = _read_zip_json(archive, infos, manifest_path)
        manifest_bytes = archive.read(infos[manifest_path])
        manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
        if (
            not isinstance(channel, dict)
            or channel.get("path") != directory
            or channel.get("manifest") != manifest_name
            or channel.get("manifest_sha256") != manifest_sha
            or channel.get("output_sha256") != manifest.get("output_sha256")
            or channel.get("counts") != manifest.get("counts")
            or manifest.get("schema_version") != 1
            or manifest.get("status") != "SUCCEEDED"
            or manifest.get("namespace") != "expand"
            or manifest.get("snapshot_cutoff") != "2026-09-04"
            or manifest.get("index_type") != index_type
            or manifest.get("catalog_sha256") != state["catalog_sha256"]
        ):
            raise ImportBundleError(f"origin channel {name} manifest sai lineage")
        inputs = manifest.get("inputs") or {}
        units_input = inputs.get("logical_retrieval_units.jsonl") or {}
        if units_input.get("sha256") != state["units_sha256"]:
            raise ImportBundleError(f"origin channel {name} khác logical units checksum")
        if name == "metadata":
            catalog_input = inputs.get("catalog.json") or {}
            run_input = inputs.get("run.json") or {}
            if (
                catalog_input.get("sha256") != state["catalog_sha256"]
                or run_input.get("sha256") != state["run_sha256"]
                or manifest.get("source_run_id") != run.get("logical_units_run_id")
            ):
                raise ImportBundleError("origin metadata manifest khác catalog hoặc run")
        else:
            metadata_input = inputs.get("metadata_index_manifest.json") or {}
            origin_metadata_sha = channels["metadata"].get("manifest_sha256")
            if metadata_input.get("sha256") != origin_metadata_sha:
                raise ImportBundleError(f"origin channel {name} khác metadata manifest checksum")
        if name == "dense" and (manifest.get("model") or {}) != {
            "name": _MODEL_NAME,
            "revision": _MODEL_REVISION,
        }:
            raise ImportBundleError("origin dense manifest khác model revision")
        outputs = _channel_outputs(name, manifest)
        for relative, expected_sha in outputs.items():
            full_name = f"{directory}/{relative}"
            if full_name not in infos:
                raise ImportBundleError(f"ZIP thiếu channel output: {full_name}")
            digest = hashlib.sha256()
            with archive.open(infos[full_name]) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != expected_sha:
                raise ImportBundleError(f"channel output checksum sai: {full_name}")
            expected_files.add(full_name)
        expected_files.add(manifest_path)
        manifests[name] = manifest
    if set(infos) != expected_files:
        raise ImportBundleError("ZIP có file ngoài các manifest và channel outputs được khai báo")
    dense_counts = manifests["dense"].get("counts") or {}
    if (
        dense_counts.get("documents") != state["counts"]["units"]
        or counts.get("dense_vectors") != dense_counts.get("vectors")
        or counts.get("windowed_units") != dense_counts.get("windowed_documents")
    ):
        raise ImportBundleError("origin dense counts không khớp bundle")
    return manifests, expected_files


def _extract_verified(
    archive: zipfile.ZipFile,
    infos: dict[str, zipfile.ZipInfo],
    expected_files: set[str],
    target: Path,
) -> None:
    if target.exists() or target.is_symlink():
        raise ImportBundleError("thư mục giải nén phải mới")
    target.mkdir(parents=True)
    for name in sorted(expected_files):
        parts = _safe_member_name(name)
        destination = target.joinpath(*parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(infos[name]) as source, destination.open("xb") as output:
            shutil.copyfileobj(source, output, length=1024 * 1024)


def _validate_dense_payload(
    dense_dir: Path,
    manifest: dict,
    units: list[dict],
) -> tuple[str, str, int]:
    mapping_path = dense_dir / "row_id_to_unit_id.json"
    embeddings_path = dense_dir / "embeddings.npy"
    mapping = _read_json(mapping_path, "dense row mapping")
    unit_ids = [unit["unit_id"] for unit in units]
    vector_row_ids = mapping.get("vector_row_ids")
    if (
        mapping.get("schema_version") != 1
        or mapping.get("row_ids") != list(range(len(units)))
        or mapping.get("unit_ids") != unit_ids
        or not isinstance(vector_row_ids, list)
        or not vector_row_ids
        or any(
            type(row_id) is not int or row_id < 0 or row_id >= len(units)
            for row_id in vector_row_ids
        )
        or set(vector_row_ids) != set(range(len(units)))
    ):
        raise ImportBundleError("dense row/vector mapping không khớp đầy đủ logical units")
    try:
        vectors = np.load(embeddings_path, mmap_mode="r", allow_pickle=False)
    except (OSError, ValueError) as error:
        raise ImportBundleError("không nạp được dense embeddings") from error
    encoding = manifest.get("encoding") or {}
    counts = manifest.get("counts") or {}
    if (
        vectors.ndim != 2
        or vectors.dtype != np.float32
        or vectors.shape != (len(vector_row_ids), 1024)
        or (manifest.get("model") or {}) != {"name": _MODEL_NAME, "revision": _MODEL_REVISION}
        or encoding.get("dimension") != 1024
        or encoding.get("embedding_dtype") != "float32"
        or encoding.get("normalize_embeddings") is not True
        or counts.get("documents") != len(units)
        or counts.get("vectors") != len(vector_row_ids)
        or not np.isfinite(vectors).all()
    ):
        raise ImportBundleError("dense embeddings sai shape, dtype hoặc chứa giá trị không hữu hạn")
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms == 0) or not np.allclose(norms, 1.0, rtol=1e-4, atol=1e-4):
        raise ImportBundleError("dense embeddings không được chuẩn hóa L2")
    return _hash_file(embeddings_path), _hash_file(mapping_path), len(vector_row_ids)


def import_provision_bundle(
    archive_path: str | Path,
    receipt_path: str | Path,
    input_manifest_path: str | Path,
    units_path: str | Path,
    catalog_path: str | Path,
    output_dir: str | Path,
) -> dict:
    """Nhập embeddings đã xác minh vào bundle provision local mới."""
    archive_path = Path(archive_path)
    receipt_path = Path(receipt_path)
    input_manifest_path = Path(input_manifest_path)
    units_path = Path(units_path)
    catalog_path = Path(catalog_path)
    output_dir = Path(output_dir)

    manifest, run, units, state, code_snapshot_sha, source_bundle_sha = _load_input_state(
        input_manifest_path, units_path, catalog_path
    )
    state.update(
        run_sha256=_sha256(state["run_path"]),
        units_path=units_path,
        catalog_path=catalog_path,
    )
    receipt, archive_sha, input_manifest_sha = _validate_receipt(
        receipt_path,
        archive_path,
        input_manifest_path,
        manifest,
        units,
        state,
        code_snapshot_sha,
        source_bundle_sha,
    )
    output_dir = _validate_output_path(
        output_dir,
        (units_path, catalog_path, state["run_path"]),
        require_absent=True,
    )
    transfer_path = output_dir.parent / f"{output_dir.name}-transfer_receipt.json"
    if transfer_path.exists() or transfer_path.is_symlink():
        raise ImportBundleError("transfer receipt đã tồn tại; không ghi đè")

    repo_root = output_dir.parents[5]
    origin_dir = repo_root / "tmp" / "c1_index_2026-10-01" / f"import_origin_{uuid.uuid4()}"
    with tempfile.TemporaryDirectory(prefix="c1-provision-import-") as temp_name:
        extracted = Path(temp_name) / "origin"
        try:
            with zipfile.ZipFile(archive_path) as archive:
                infos, _ = _zip_index(archive)
                if "provision_manifest.json" not in infos:
                    raise ImportBundleError("ZIP thiếu provision_manifest.json ở root")
                origin_bundle = _read_zip_json(archive, infos, "provision_manifest.json")
                manifests, expected_files = _origin_manifests(
                    archive, infos, origin_bundle, state, run
                )
                _extract_verified(archive, infos, expected_files, extracted)
        except (OSError, zipfile.BadZipFile) as error:
            raise ImportBundleError("không đọc được bundle ZIP") from error

        origin_hashes = _validate_dense_payload(extracted / "dense", manifests["dense"], units)
        if receipt.get("vector_count") != origin_hashes[2]:
            raise ImportBundleError("vector_count trong receipt khác dense row mapping")
        receipt_artifact_hashes = {
            "provision_manifest_sha256": _hash_file(extracted / "provision_manifest.json"),
            "dense_manifest_sha256": _hash_file(extracted / "dense/dense_manifest.json"),
            "dense_vector_sha256": origin_hashes[0],
            "dense_mapping_sha256": origin_hashes[1],
        }
        if any(
            name in receipt and receipt[name] != checksum
            for name, checksum in receipt_artifact_hashes.items()
        ):
            raise ImportBundleError("run receipt khác checksum artifact trong ZIP")
        _save_origin(
            origin_dir,
            extracted,
            receipt_path,
            input_manifest_path,
        )

        prepare_provision_indexes(
            units_path,
            catalog_path,
            output_dir,
            model_revision=_MODEL_REVISION,
        )
        dense_target = output_dir / "dense"
        dense_target.mkdir()
        for filename in ("embeddings.npy", "row_id_to_unit_id.json"):
            shutil.copyfile(extracted / "dense" / filename, dense_target / filename)
        if (
            _hash_file(dense_target / "embeddings.npy") != origin_hashes[0]
            or _hash_file(dense_target / "row_id_to_unit_id.json") != origin_hashes[1]
        ):
            raise ImportBundleError("dense payload checksum đổi khi copy")

        local_dense = json.loads(json.dumps(manifests["dense"]))
        local_dense["inputs"]["logical_retrieval_units.jsonl"]["path"] = (
            units_path.resolve().as_posix()
        )
        metadata_input = local_dense["inputs"]["metadata_index_manifest.json"]
        metadata_input["path"] = (
            (output_dir / "metadata" / "index_manifest.json").resolve().as_posix()
        )
        metadata_input["sha256"] = _sha256(output_dir / "metadata" / "index_manifest.json")
        _atomic_write(dense_target / "dense_manifest.json", _json(local_dense))
        completed = complete_provision_indexes(
            units_path,
            catalog_path,
            output_dir,
            model_revision=_MODEL_REVISION,
        )
        local_dense_sha = _sha256(dense_target / "dense_manifest.json")
        transfer = {
            "schema_version": 1,
            "status": completed["status"],
            "scope": "CONTENT_INDEX",
            "normative_snapshot_status": "NOT_CERTIFIED",
            "origin": {
                "archive_sha256": archive_sha,
                "receipt_sha256": _hash_file(receipt_path),
                "input_manifest_sha256": input_manifest_sha,
                "source_bundle_sha256": source_bundle_sha,
                "code_snapshot_sha256": code_snapshot_sha,
                "base_git_sha": manifest["base_git_sha"],
                "source_run_uuid": manifest["source_run_uuid"],
                "model_revision": _MODEL_REVISION,
                "manifests": {
                    "provision_sha256": _hash_file(extracted / "provision_manifest.json"),
                    "metadata_sha256": _hash_file(extracted / "metadata/index_manifest.json"),
                    "sparse_sha256": _hash_file(extracted / "sparse/sparse_manifest.json"),
                    "dense_sha256": _hash_file(extracted / "dense/dense_manifest.json"),
                },
                "dense_sha256": {
                    "embeddings.npy": origin_hashes[0],
                    "row_id_to_unit_id.json": origin_hashes[1],
                },
            },
            "local": {
                "provision_manifest_sha256": _sha256(output_dir / "provision_manifest.json"),
                "dense_manifest_sha256": local_dense_sha,
                "source_sha256": {
                    "logical_retrieval_units.jsonl": state["units_sha256"],
                    "run.json": state["run_sha256"],
                    "catalog.json": state["catalog_sha256"],
                },
            },
        }
        _atomic_write(transfer_path, _json(transfer))
    return {"bundle": completed, "transfer_receipt": transfer_path, "origin_dir": origin_dir}


def _save_origin(
    origin_dir: Path,
    extracted: Path,
    receipt_path: Path,
    input_manifest_path: Path,
) -> None:
    origin_dir.parent.mkdir(parents=True, exist_ok=True)
    origin_dir.mkdir()
    for relative in (
        "provision_manifest.json",
        "metadata/index_manifest.json",
        "sparse/sparse_manifest.json",
        "dense/dense_manifest.json",
    ):
        destination = origin_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(extracted / relative, destination)
    shutil.copyfile(receipt_path, origin_dir / "kaggle_run_receipt.json")
    shutil.copyfile(input_manifest_path, origin_dir / "input_manifest.json")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_path")
    parser.add_argument("receipt_path")
    parser.add_argument("input_manifest_path")
    parser.add_argument("units_path")
    parser.add_argument("catalog_path")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = import_provision_bundle(
            args.archive_path,
            args.receipt_path,
            args.input_manifest_path,
            args.units_path,
            args.catalog_path,
            args.output_dir,
        )
    except (ImportBundleError, ProvisionIndexError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "status": result["bundle"]["status"],
                "output_dir": Path(args.output_dir).resolve().as_posix(),
                "transfer_receipt": Path(result["transfer_receipt"]).as_posix(),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
