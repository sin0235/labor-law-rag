"""Dựng bundle index nội dung cho logical units cấp provision của namespace expand."""

from __future__ import annotations

import argparse
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from labor_law_rag.indexing.dense import (
    _MODEL_NAME,
    DenseIndexError,
    _validate_model_name,
    build_dense_index,
    dense_index_type,
)
from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _atomic_write,
    _json,
    _load_units,
    _load_verified_run,
    _read_json,
    _sha256,
    _validate_namespace,
    build_metadata_index,
)
from labor_law_rag.indexing.sparse import build_sparse_index

_MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_REVISION = re.compile(r"^[0-9a-f]{40}$")
# Số chiều đã biết của encoder; encoder khác phải khớp dimension ghi trong dense manifest.
_EXPECTED_DIMENSIONS = {_MODEL_NAME: 1024}
_UNIT_TYPES = {
    "PROVISION_VERSION": "PROVISION_VERSION",
    "LEGISLATIVE_ACTION": "LEGISLATIVE_ACTION",
    "RELATION_SUMMARY": "RELATION",
}
_B0_FIELDS = {"article_version_id", "window_index", "word_start", "word_end"}
_CHANNELS = {
    "metadata": ("metadata", "index_manifest.json", "METADATA_EXACT"),
    "sparse": ("sparse", "sparse_manifest.json", "SPARSE_BM25"),
    # Loại dense thật được khóa theo model_name trong _validate_dense_artifact.
    "dense": ("dense", "dense_manifest.json", {"DENSE_BGE_M3", "DENSE_SENTENCE_TRANSFORMER"}),
}


class ProvisionIndexError(ValueError):
    """Lỗi schema, lineage hoặc artifact của bundle provision-level."""


def _checked_model_name(model_name: object) -> str:
    try:
        return _validate_model_name(model_name)
    except DenseIndexError as error:
        raise ProvisionIndexError(str(error)) from error


def _input_state(units_path: Path, catalog_path: Path) -> tuple[dict, list[dict], dict]:
    _validate_namespace(
        ((units_path, "logical units"), (catalog_path, "catalog")),
        "expand",
    )
    try:
        run, snapshot_cutoff, units_sha256 = _load_verified_run(units_path)
        units, _ = _load_units(units_path, snapshot_cutoff)
    except MetadataIndexError as error:
        raise ProvisionIndexError(str(error)) from error

    catalog_sha256 = _sha256(catalog_path) if catalog_path.is_file() else None
    if not isinstance(catalog_sha256, str) or run.get("catalog_sha256") != catalog_sha256:
        raise ProvisionIndexError("catalog hiện tại không khớp catalog_sha256 của run")
    try:
        catalog = _read_json(catalog_path, "catalog")
    except MetadataIndexError as error:
        raise ProvisionIndexError(str(error)) from error
    if catalog.get("snapshot_cutoff") != snapshot_cutoff:
        raise ProvisionIndexError("catalog khác snapshot_cutoff của run")

    counts = Counter()
    verification_status = Counter()
    eligibility = Counter()
    source_content_verification = Counter()
    for line_number, unit in enumerate(units, start=1):
        unit_type = unit["unit_type"]
        if unit_type not in _UNIT_TYPES:
            raise ProvisionIndexError(
                f"logical unit {line_number} có unit_type ngoài provision bundle: {unit_type}"
            )
        if unit.get("source_entity_type") != _UNIT_TYPES[unit_type]:
            raise ProvisionIndexError(
                f"logical unit {line_number} có source_entity_type không khớp unit_type"
            )
        b0_fields = _B0_FIELDS.intersection(unit)
        b0_fields.update(field for field in unit if field.startswith("window_"))
        if (
            b0_fields
            or unit["unit_id"].startswith("b0-window:")
            or unit["verification_status"] == "B0_SOURCE_BOUND_CONTENT"
        ):
            raise ProvisionIndexError(
                f"logical unit {line_number} là B0 window, không phải logical provision unit"
            )
        counts[unit_type] += 1
        verification_status[unit["verification_status"]] += 1
        eligibility[str(unit["normative_retrieval_eligible"]).lower()] += 1
        if unit_type == "PROVISION_VERSION":
            proof = unit.get("source_content_verification")
            if proof is None:
                proof_status = "SOURCE_CONTENT_PROOF_ABSENT"
            elif isinstance(proof, dict) and proof.get("status") == "SOURCE_CONTENT_VERIFIED":
                proof_status = "SOURCE_CONTENT_VERIFIED"
            else:
                proof_status = "SOURCE_CONTENT_PROOF_INVALID"
            source_content_verification[proof_status] += 1

    if "PROVISION_VERSION" not in counts or sum(counts.values()) != len(units):
        raise ProvisionIndexError("logical units phải có PROVISION_VERSION cấp provision")
    state = {
        "snapshot_cutoff": snapshot_cutoff,
        "units_sha256": units_sha256,
        "catalog_sha256": catalog_sha256,
        "catalog_path": catalog_path,
        "run_path": units_path.parent / "run.json",
        "run_sha256": _sha256(units_path.parent / "run.json"),
        "run_id": run.get("logical_units_run_id"),
        "run_status": run.get("status"),
        "closure_status": run.get("closure_status"),
        "counts": {
            "units": len(units),
            "unit_types": dict(sorted(counts.items())),
            "verification_status": dict(sorted(verification_status.items())),
            "normative_retrieval_eligible": dict(sorted(eligibility.items())),
            "source_content_verification": dict(sorted(source_content_verification.items())),
        },
    }
    return run, units, state


def _validate_output_path(
    output_dir: Path,
    inputs: tuple[Path, ...],
    *,
    require_absent: bool,
) -> Path:
    if output_dir.is_symlink():
        raise ProvisionIndexError("output_dir không được là symbolic link")
    resolved = output_dir.resolve()
    parts = resolved.parts
    canonical = ("data", "processed", "expand", "2026-09-04", "indexes", "c1")
    artifact_parent = any(
        parent.parts[-3:] == ("artifacts", "indexes", "expand") for parent in resolved.parents
    )
    artifact_layout = artifact_parent and (resolved.name == "c1" or resolved.parent.name == "c1")
    if (
        not artifact_layout
        and parts[-len(canonical) :] != canonical
        and parts[-len(canonical) - 1 : -1] != canonical
    ):
        raise ProvisionIndexError(
            "bundle C1 phải thuộc artifacts/indexes/expand với c1 hoặc c1/<run-id>, "
            "hoặc layout data/processed cũ"
        )
    for path in inputs:
        source = path.resolve()
        if resolved == source or resolved in source.parents or source in resolved.parents:
            raise ProvisionIndexError("output_dir không được trùng hoặc bao chứa input")
    if require_absent and resolved.exists():
        raise ProvisionIndexError(f"output_dir đã tồn tại; hãy chọn run directory mới: {resolved}")
    if not require_absent and (not resolved.is_dir() or resolved.is_symlink()):
        raise ProvisionIndexError(f"không tìm thấy bundle directory hợp lệ: {resolved}")
    return resolved


def _channel_record(directory: Path, manifest_name: str, manifest: dict) -> dict:
    manifest_path = directory / manifest_name
    return {
        "path": directory.name,
        "manifest": manifest_name,
        "manifest_sha256": _sha256(manifest_path),
        "output_sha256": manifest.get("output_sha256"),
        "counts": manifest.get("counts"),
    }


def _safe_output_file(directory: Path, relative_name: str) -> Path:
    relative = Path(relative_name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ProvisionIndexError("manifest channel có output path không hợp lệ")
    return directory / relative


def _verify_channel(
    output_dir: Path,
    name: str,
    record: dict,
    *,
    units_path: Path,
    units_sha256: str,
    catalog_path: Path,
    catalog_sha256: str,
    verify_output_hashes: bool = True,
) -> tuple[Path, dict]:
    if name not in _CHANNELS or not isinstance(record, dict):
        raise ProvisionIndexError(f"bundle thiếu channel hợp lệ: {name}")
    default_directory, default_manifest, expected_type = _CHANNELS[name]
    relative_dir = Path(str(record.get("path")))
    relative_manifest = str(record.get("manifest"))
    if (
        relative_dir.is_absolute()
        or ".." in relative_dir.parts
        or relative_dir.as_posix() != default_directory
        or relative_manifest != default_manifest
    ):
        raise ProvisionIndexError(f"bundle channel {name} có đường dẫn không hợp lệ")
    directory = output_dir / relative_dir
    manifest_path = directory / relative_manifest
    try:
        manifest = _read_json(manifest_path, f"{name} manifest")
    except MetadataIndexError as error:
        raise ProvisionIndexError(str(error)) from error
    if (
        record.get("manifest_sha256") != _sha256(manifest_path)
        or manifest.get("schema_version") != 1
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("namespace") != "expand"
        or manifest.get("index_type")
        not in (expected_type if isinstance(expected_type, set) else {expected_type})
        or manifest.get("snapshot_cutoff") != "2026-09-04"
        or manifest.get("catalog_sha256") != catalog_sha256
        or manifest.get("output_sha256") != record.get("output_sha256")
        or manifest.get("counts") != record.get("counts")
    ):
        raise ProvisionIndexError(f"channel {name} manifest chưa khớp bundle")
    inputs = manifest.get("inputs") or {}
    units_input = inputs.get("logical_retrieval_units.jsonl")
    if (
        not isinstance(units_input, dict)
        or Path(str(units_input.get("path"))).resolve() != units_path.resolve()
        or units_input.get("sha256") != units_sha256
    ):
        raise ProvisionIndexError(f"channel {name} khác logical units input")
    if name != "metadata":
        metadata_input = inputs.get("metadata_index_manifest.json")
        metadata_manifest_path = output_dir / "metadata" / "index_manifest.json"
        if (
            not isinstance(metadata_input, dict)
            or Path(str(metadata_input.get("path"))).resolve() != metadata_manifest_path.resolve()
            or metadata_input.get("sha256") != _sha256(metadata_manifest_path)
        ):
            raise ProvisionIndexError(f"channel {name} khác metadata manifest")
    else:
        catalog_input = inputs.get("catalog.json")
        if (
            not isinstance(catalog_input, dict)
            or Path(str(catalog_input.get("path"))).resolve() != catalog_path.resolve()
            or catalog_input.get("sha256") != catalog_sha256
        ):
            raise ProvisionIndexError("metadata channel khác catalog hiện tại")
    outputs = manifest.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise ProvisionIndexError(f"channel {name} thiếu output checksums")
    for relative_name, expected_sha256 in outputs.items():
        path = _safe_output_file(directory, relative_name)
        if (
            path.is_symlink()
            or not path.is_file()
            or (verify_output_hashes and _sha256(path) != expected_sha256)
        ):
            raise ProvisionIndexError(f"channel {name} thiếu hoặc sai checksum: {relative_name}")
    return directory, manifest


def _bundle_manifest(
    state: dict,
    units_path: Path,
    catalog_path: Path,
    model_revision: str,
    channels: dict,
    *,
    status: str,
    dense_summary: dict | None = None,
    model_name: str = _MODEL_NAME,
) -> dict:
    counts = dict(state["counts"])
    if dense_summary is not None:
        counts.update(dense_summary)
    run_path = state["run_path"]
    return {
        "schema_version": 1,
        "status": status,
        "scope": "CONTENT_INDEX",
        "namespace": "expand",
        "snapshot_cutoff": state["snapshot_cutoff"],
        "model": {"name": model_name, "revision": model_revision},
        "source": {
            "logical_retrieval_units.jsonl": {
                "path": units_path.resolve().as_posix(),
                "sha256": state["units_sha256"],
            },
            "run.json": {
                "path": run_path.resolve().as_posix(),
                "sha256": state["run_sha256"],
                "run_id": state["run_id"],
                "status": state["run_status"],
                "closure_status": state["closure_status"],
            },
            "catalog.json": {
                "path": catalog_path.resolve().as_posix(),
                "sha256": state["catalog_sha256"],
            },
        },
        "counts": counts,
        "channels": channels,
    }


def _load_prepared_bundle(
    units_path: Path,
    catalog_path: Path,
    output_dir: Path,
    model_revision: str,
    model_name: str = _MODEL_NAME,
) -> tuple[dict, list[dict], dict, dict]:
    output_dir = _validate_output_path(
        output_dir,
        (units_path, catalog_path, units_path.parent / "run.json"),
        require_absent=False,
    )
    try:
        bundle = _read_json(output_dir / "provision_manifest.json", "provision bundle manifest")
    except MetadataIndexError as error:
        raise ProvisionIndexError(str(error)) from error
    if (
        bundle.get("schema_version") != 1
        or bundle.get("status") not in {"PREPARED", "SUCCEEDED"}
        or bundle.get("scope") != "CONTENT_INDEX"
        or bundle.get("namespace") != "expand"
        or bundle.get("snapshot_cutoff") != "2026-09-04"
        or (bundle.get("model") or {}).get("name") != model_name
        or (bundle.get("model") or {}).get("revision") != model_revision
    ):
        raise ProvisionIndexError("provision bundle manifest sai trạng thái hoặc lineage")
    _, units, state = _input_state(units_path, catalog_path)
    source = bundle.get("source") or {}
    units_source = source.get("logical_retrieval_units.jsonl")
    catalog_source = source.get("catalog.json")
    if (
        not isinstance(units_source, dict)
        or set(units_source) != {"path", "sha256"}
        or not _same_resolved_path(units_source.get("path"), units_path)
        or units_source.get("sha256") != state["units_sha256"]
        or not isinstance(catalog_source, dict)
        or set(catalog_source) != {"path", "sha256"}
        or not _same_resolved_path(catalog_source.get("path"), catalog_path)
        or catalog_source.get("sha256") != state["catalog_sha256"]
    ):
        raise ProvisionIndexError("bundle khác logical units hoặc catalog hiện tại")
    run_record = source.get("run.json") or {}
    if (
        not isinstance(run_record, dict)
        or not _same_resolved_path(run_record.get("path"), state["run_path"])
        or run_record.get("sha256") != state["run_sha256"]
        or run_record.get("run_id") != state["run_id"]
        or run_record.get("status") != state["run_status"]
    ):
        raise ProvisionIndexError("bundle khác run.json hiện tại")
    counts = bundle.get("counts") or {}
    if any(
        counts.get(key) != value
        for key, value in state["counts"].items()
        if key != "source_content_verification" or key in counts
    ):
        raise ProvisionIndexError("bundle counts khác logical units hiện tại")
    channels = bundle.get("channels") or {}
    if not {"metadata", "sparse"}.issubset(channels):
        raise ProvisionIndexError("bundle PREPARED thiếu metadata hoặc sparse channel")
    expected_channels = {"metadata", "sparse"}
    if bundle.get("status") == "SUCCEEDED":
        expected_channels.add("dense")
    if set(channels) != expected_channels:
        raise ProvisionIndexError("bundle có channel không khớp trạng thái")
    for name in ("metadata", "sparse"):
        _verify_channel(
            output_dir,
            name,
            channels[name],
            units_path=units_path,
            units_sha256=state["units_sha256"],
            catalog_path=catalog_path,
            catalog_sha256=state["catalog_sha256"],
        )
    return bundle, units, state, channels


def _same_resolved_path(path_value: object, expected_path: Path) -> bool:
    return isinstance(path_value, str) and Path(path_value).resolve() == expected_path.resolve()


def prepare_provision_indexes(
    units_path: str | Path,
    catalog_path: str | Path,
    output_dir: str | Path,
    *,
    model_revision: str = _MODEL_REVISION,
    model_name: str = _MODEL_NAME,
) -> dict:
    """Tạo metadata/exact và BM25; dense chưa được tạo ở trạng thái PREPARED."""
    units_path = Path(units_path)
    catalog_path = Path(catalog_path)
    output_dir = _validate_output_path(
        Path(output_dir),
        (units_path, catalog_path, units_path.parent / "run.json"),
        require_absent=True,
    )
    if not isinstance(model_revision, str) or not _REVISION.fullmatch(model_revision):
        raise ProvisionIndexError("model_revision phải là commit SHA 40 ký tự hex")
    model_name = _checked_model_name(model_name)
    _, units, state = _input_state(units_path, catalog_path)

    metadata_dir = output_dir / "metadata"
    sparse_dir = output_dir / "sparse"
    metadata_manifest = build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    sparse_manifest = build_sparse_index(units_path, metadata_dir, sparse_dir, "expand")
    if metadata_manifest["counts"].get("metadata_rows") != len(units) or sparse_manifest[
        "counts"
    ].get("documents") != len(units):
        raise ProvisionIndexError("metadata/sparse row count không giữ nguyên toàn bộ units")

    channels = {
        "metadata": _channel_record(metadata_dir, "index_manifest.json", metadata_manifest),
        "sparse": _channel_record(sparse_dir, "sparse_manifest.json", sparse_manifest),
    }
    for name in ("metadata", "sparse"):
        _verify_channel(
            output_dir,
            name,
            channels[name],
            units_path=units_path,
            units_sha256=state["units_sha256"],
            catalog_path=Path(state["catalog_path"]),
            catalog_sha256=state["catalog_sha256"],
        )
    bundle = _bundle_manifest(
        state,
        units_path,
        catalog_path,
        model_revision,
        channels,
        status="PREPARED",
        model_name=model_name,
    )
    _atomic_write(output_dir / "provision_manifest.json", _json(bundle))
    return bundle


def _validate_dense_artifact(
    output_dir: Path,
    units_path: Path,
    units: list[dict],
    state: dict,
    channels: dict,
    model_revision: str,
    *,
    verify_output_hashes: bool,
    model_name: str = _MODEL_NAME,
) -> dict:
    dense_dir, manifest = _verify_channel(
        output_dir,
        "dense",
        channels["dense"],
        units_path=units_path,
        units_sha256=state["units_sha256"],
        catalog_path=Path(state["catalog_path"]),
        catalog_sha256=state["catalog_sha256"],
        verify_output_hashes=verify_output_hashes,
    )
    if manifest.get("model") != {"name": model_name, "revision": model_revision}:
        raise ProvisionIndexError("dense index dùng model hoặc revision khác bundle")
    if manifest.get("index_type") != dense_index_type(model_name):
        raise ProvisionIndexError("dense index_type khác model của bundle")
    mapping = _read_json(dense_dir / "row_id_to_unit_id.json", "dense row mapping")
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
        raise ProvisionIndexError("dense row/vector mapping không khớp toàn bộ logical units")
    try:
        import numpy as np

        vectors = np.load(dense_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    except (OSError, ValueError) as error:
        raise ProvisionIndexError("không nạp được dense embeddings") from error
    encoding = manifest.get("encoding") or {}
    if (
        vectors.ndim != 2
        or vectors.dtype != np.float32
        or vectors.shape[0] != len(vector_row_ids)
        or type(encoding.get("dimension")) is not int
        or vectors.shape[1] != encoding["dimension"]
        or encoding["dimension"] != _EXPECTED_DIMENSIONS.get(model_name, encoding["dimension"])
        or encoding.get("embedding_dtype") != "float32"
        or encoding.get("normalize_embeddings") is not True
        or manifest.get("counts", {}).get("vectors") != len(vector_row_ids)
        or manifest.get("counts", {}).get("documents") != len(units)
        or not np.isfinite(vectors).all()
    ):
        raise ProvisionIndexError("dense embeddings shape/dtype/count không khớp mapping")
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms == 0) or not np.allclose(norms, 1.0, rtol=1e-4, atol=1e-4):
        raise ProvisionIndexError("dense embeddings không được chuẩn hóa L2")
    return manifest


def complete_provision_indexes(
    units_path: str | Path,
    catalog_path: str | Path,
    output_dir: str | Path,
    *,
    model_revision: str = _MODEL_REVISION,
    model_name: str = _MODEL_NAME,
) -> dict:
    """Tạo dense và kiểm tra row/vector mapping trước khi hoàn tất bundle."""
    units_path = Path(units_path)
    catalog_path = Path(catalog_path)
    if not isinstance(model_revision, str) or not _REVISION.fullmatch(model_revision):
        raise ProvisionIndexError("model_revision phải là commit SHA 40 ký tự hex")
    model_name = _checked_model_name(model_name)
    output_dir = _validate_output_path(
        Path(output_dir),
        (units_path, catalog_path, units_path.parent / "run.json"),
        require_absent=False,
    )
    bundle, units, state, channels = _load_prepared_bundle(
        units_path, catalog_path, output_dir, model_revision, model_name
    )
    status = bundle["status"]
    expected_entries = {"metadata", "sparse", "provision_manifest.json"}
    actual_entries = {path.name for path in output_dir.iterdir()}
    if actual_entries not in (expected_entries, expected_entries | {"dense"}):
        raise ProvisionIndexError("bundle directory có dữ liệu ngoài các channel đã chuẩn bị")
    if any(path.is_symlink() for path in output_dir.iterdir()):
        raise ProvisionIndexError("bundle directory không được chứa symbolic link")

    if status == "SUCCEEDED":
        dense_manifest = _validate_dense_artifact(
            output_dir,
            units_path,
            units,
            state,
            channels,
            model_revision,
            verify_output_hashes=True,
            model_name=model_name,
        )
        if bundle["counts"].get("dense_vectors") != dense_manifest["counts"].get(
            "vectors"
        ) or bundle["counts"].get("windowed_units") != dense_manifest["counts"].get(
            "windowed_documents"
        ):
            raise ProvisionIndexError("bundle dense counts khác dense manifest")
        _validate_retrieval_channels(output_dir, units)
        return bundle

    dense_dir = output_dir / "dense"
    if "dense" in actual_entries:
        manifest_path = dense_dir / "dense_manifest.json"
        try:
            dense_manifest = _read_json(manifest_path, "dense index manifest")
        except MetadataIndexError as error:
            raise ProvisionIndexError(
                "đã có dense directory chưa hoàn chỉnh; dùng run directory mới"
            ) from error
        channels["dense"] = _channel_record(dense_dir, "dense_manifest.json", dense_manifest)
        _validate_dense_artifact(
            output_dir,
            units_path,
            units,
            state,
            channels,
            model_revision,
            verify_output_hashes=True,
            model_name=model_name,
        )
    else:
        dense_manifest = build_dense_index(
            units_path,
            output_dir / "metadata",
            dense_dir,
            "expand",
            model_revision=model_revision,
            model_name=model_name,
        )
        channels["dense"] = _channel_record(dense_dir, "dense_manifest.json", dense_manifest)
        _validate_dense_artifact(
            output_dir,
            units_path,
            units,
            state,
            channels,
            model_revision,
            verify_output_hashes=True,
            model_name=model_name,
        )

    _validate_retrieval_channels(output_dir, units)
    final_bundle = _bundle_manifest(
        state,
        units_path,
        catalog_path,
        model_revision,
        channels,
        status="SUCCEEDED",
        model_name=model_name,
        dense_summary={
            "dense_vectors": dense_manifest["counts"]["vectors"],
            "windowed_units": dense_manifest["counts"]["windowed_documents"],
        },
    )
    _atomic_write(output_dir / "provision_manifest.json", _json(final_bundle))
    return final_bundle


def refresh_sparse_channel(index_dir: str | Path, output_dir: str | Path) -> dict:
    """Dựng sparse mới, giữ nguyên corpus và dense của bundle đã kiểm chứng."""
    index_dir = Path(index_dir).resolve()
    previous_path = index_dir / "provision_manifest.json"
    previous = _read_json(previous_path, "provision bundle manifest")
    if previous.get("status") != "SUCCEEDED":
        raise ProvisionIndexError("Refresh sparse cần bundle SUCCEEDED")
    source = previous.get("source") or {}
    try:
        units_path = Path(source["logical_retrieval_units.jsonl"]["path"])
        catalog_path = Path(source["catalog.json"]["path"])
        revision = previous["model"]["revision"]
        model_name = _checked_model_name(previous["model"]["name"])
    except (KeyError, TypeError) as error:
        raise ProvisionIndexError("Bundle thiếu input để refresh sparse") from error
    output_dir = _validate_output_path(
        Path(output_dir), (index_dir, units_path, catalog_path), require_absent=True
    )
    checked, units, state, old_channels = _load_prepared_bundle(
        units_path, catalog_path, index_dir, revision, model_name
    )
    dense_source = _validate_dense_artifact(
        index_dir,
        units_path,
        units,
        state,
        old_channels,
        revision,
        verify_output_hashes=True,
        model_name=model_name,
    )
    if (
        checked["counts"].get("dense_vectors") != dense_source["counts"]["vectors"]
        or checked["counts"].get("windowed_units") != dense_source["counts"]["windowed_documents"]
    ):
        raise ProvisionIndexError("Bundle dense counts khác dense manifest")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sparse-refresh-", dir=output_dir.parent) as name:
        stage = Path(name)
        for channel in ("metadata", "dense"):
            shutil.copytree(index_dir / channel, stage / channel)
        sparse = build_sparse_index(units_path, index_dir / "metadata", stage / "sparse", "expand")
        metadata_path = output_dir.resolve() / "metadata" / "index_manifest.json"
        sparse["inputs"]["metadata_index_manifest.json"]["path"] = str(metadata_path)
        _atomic_write(stage / "sparse" / "sparse_manifest.json", _json(sparse))
        dense = _read_json(stage / "dense" / "dense_manifest.json", "dense manifest")
        dense["inputs"]["metadata_index_manifest.json"]["path"] = str(metadata_path)
        _atomic_write(stage / "dense" / "dense_manifest.json", _json(dense))
        channels = {
            channel: _channel_record(
                stage / channel,
                manifest_name,
                _read_json(stage / channel / manifest_name, f"{channel} manifest"),
            )
            for channel, manifest_name in (
                ("metadata", "index_manifest.json"),
                ("sparse", "sparse_manifest.json"),
                ("dense", "dense_manifest.json"),
            )
        }
        bundle = _bundle_manifest(
            state,
            units_path,
            catalog_path,
            revision,
            channels,
            status="SUCCEEDED",
            model_name=model_name,
            dense_summary={
                "dense_vectors": dense["counts"]["vectors"],
                "windowed_units": dense["counts"]["windowed_documents"],
            },
        )
        bundle["sparse_refresh"] = {
            "previous_bundle_sha256": _sha256(previous_path),
            "implementation_revision": sparse["tokenizer"]["implementation_revision"],
            "reused_dense_output_sha256": dense["output_sha256"],
        }
        _atomic_write(stage / "provision_manifest.json", _json(bundle))
        stage.rename(output_dir)
    _, units, state, channels = _load_prepared_bundle(
        units_path, catalog_path, output_dir, revision, model_name
    )
    _validate_dense_artifact(
        output_dir,
        units_path,
        units,
        state,
        channels,
        revision,
        verify_output_hashes=True,
        model_name=model_name,
    )
    return bundle


def _validate_retrieval_channels(output_dir: Path, units: list[dict]) -> None:
    """Nạp lại ba retriever và thử truy vấn nhỏ có mask row_id."""
    from labor_law_rag.retrieval.bm25 import BM25Retriever
    from labor_law_rag.retrieval.dense import DenseRetriever
    from labor_law_rag.retrieval.exact_reference import (
        _load_exact_reference_index,
        retrieve_exact_reference_seeds,
    )

    metadata_dir = output_dir / "metadata"
    metadata, _ = _load_exact_reference_index(metadata_dir, "expand")
    bm25 = BM25Retriever(output_dir / "sparse", metadata_dir)
    dense = DenseRetriever(output_dir / "dense", metadata_dir)
    row = next(
        (
            item
            for item in metadata
            if item["unit_type"] == "PROVISION_VERSION"
            and item["structure"]["path"]
            and re.search(r"(?u)\b\w+\b", units[item["row_id"]]["text_raw"])
        ),
        None,
    )
    if row is None:
        raise ProvisionIndexError("metadata không có provision structure để kiểm tra exact")
    row_id = row["row_id"]
    query_plan = {
        "explicit_document_refs": [],
        "explicit_provision_refs": [
            {
                "document_number": (row.get("document") or {}).get("number"),
                "path": row["structure"]["path"],
            }
        ],
    }
    exact_hits = retrieve_exact_reference_seeds(
        query_plan,
        metadata_dir,
        namespace="expand",
        eligible_row_ids={row_id},
        limit=1,
    )
    terms = re.findall(r"(?u)\b\w+\b", units[row_id]["text_raw"].casefold())
    bm25_hits = []
    query = ""
    for term in terms:
        candidate_hits = bm25.retrieve(term, eligible_row_ids={row_id}, limit=1)
        if candidate_hits:
            query = term
            bm25_hits = candidate_hits
            break
    dense_hits = dense.retrieve(query, eligible_row_ids={row_id}, limit=1)
    if not exact_hits or exact_hits[0]["row_id"] != row_id:
        raise ProvisionIndexError("exact-reference không resolve đúng provision row")
    if not bm25_hits or bm25_hits[0]["row_id"] != row_id:
        raise ProvisionIndexError("BM25 không truy xuất được row trong eligible mask")
    if not dense_hits or dense_hits[0]["row_id"] != row_id:
        raise ProvisionIndexError("dense không truy xuất được row trong eligible mask")


def build_provision_indexes(
    units_path: str | Path,
    catalog_path: str | Path,
    output_dir: str | Path,
    *,
    model_revision: str = _MODEL_REVISION,
    model_name: str = _MODEL_NAME,
) -> dict:
    """Dựng đầy đủ ba channel metadata/exact, BM25 và dense."""
    prepare_provision_indexes(
        units_path,
        catalog_path,
        output_dir,
        model_revision=model_revision,
        model_name=model_name,
    )
    return complete_provision_indexes(
        units_path,
        catalog_path,
        output_dir,
        model_revision=model_revision,
        model_name=model_name,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units_path")
    parser.add_argument("catalog_path")
    parser.add_argument("output_dir")
    parser.add_argument("--model-revision", default=_MODEL_REVISION)
    parser.add_argument("--model-name", default=_MODEL_NAME)
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument("--prepare-only", action="store_true")
    phase.add_argument("--finalize-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.prepare_only:
            prepare_provision_indexes(
                args.units_path,
                args.catalog_path,
                args.output_dir,
                model_revision=args.model_revision,
                model_name=args.model_name,
            )
        elif args.finalize_only:
            complete_provision_indexes(
                args.units_path,
                args.catalog_path,
                args.output_dir,
                model_revision=args.model_revision,
                model_name=args.model_name,
            )
        else:
            build_provision_indexes(
                args.units_path,
                args.catalog_path,
                args.output_dir,
                model_revision=args.model_revision,
                model_name=args.model_name,
            )
    except (MetadataIndexError, DenseIndexError, ProvisionIndexError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
