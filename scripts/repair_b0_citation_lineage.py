"""Sửa lineage citation B0 trong bundle staging mà không dựng lại index."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from labor_law_rag.chunking.b0_units import (
    B0ArticleError,
    _article_citation_provenance,
    _unique_rows,
)

_SNAPSHOT = "2026-09-04"
_REPAIR_NAME = "b0_citation_repair_2026-10-03"


class CitationLineageRepairError(ValueError):
    """Lỗi input hoặc lineage khi tạo bundle sửa citation B0."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CitationLineageRepairError(f"không đọc được {label}: {path}") from error
    if not isinstance(value, dict):
        raise CitationLineageRepairError(f"{label} phải là object JSON: {path}")
    return value


def _json_line(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _iter_jsonl(path: Path, label: str):
    try:
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as error:
                    raise CitationLineageRepairError(
                        f"{label} dòng {line_number} không phải JSON"
                    ) from error
                if not isinstance(row, dict):
                    raise CitationLineageRepairError(
                        f"{label} dòng {line_number} không phải object"
                    )
                yield row
    except OSError as error:
        raise CitationLineageRepairError(f"không đọc được {label}: {path}") from error


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json_line(value), encoding="utf-8", newline="\n")


def _file_hashes(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): _sha256(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def _copy_files(source: Path, destination: Path, *, skip: frozenset[str] = frozenset()) -> None:
    if not source.is_dir():
        raise CitationLineageRepairError(f"không tìm thấy index directory: {source}")
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.name in skip:
            continue
        relative = path.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        if _sha256(path) != _sha256(target):
            raise CitationLineageRepairError(f"copy thay đổi bytes artifact: {relative}")


def _verify_outputs(directory: Path, manifest: dict, label: str) -> None:
    outputs = manifest.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise CitationLineageRepairError(f"{label} thiếu output_sha256")
    for relative, expected in outputs.items():
        path = directory / relative
        if not path.is_file() or _sha256(path) != expected:
            raise CitationLineageRepairError(f"checksum {label} không khớp: {relative}")


def _input(manifest: dict, name: str, path: Path, expected_sha256: str) -> None:
    value = (manifest.get("inputs") or {}).get(name)
    if (
        not isinstance(value, dict)
        or Path(str(value.get("path"))).resolve() != path.resolve()
        or value.get("sha256") != expected_sha256
    ):
        raise CitationLineageRepairError(f"manifest input không khớp: {name}")


def _verify_source_artifact(root: Path, binding: dict) -> dict:
    storage_path = binding.get("storage_path")
    expected = binding.get("sha256")
    if not isinstance(storage_path, str) or not isinstance(expected, str):
        raise CitationLineageRepairError("artifact nguồn thiếu storage_path hoặc SHA-256")
    path = (root / storage_path).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise CitationLineageRepairError(f"không tìm thấy raw artifact trong repo: {storage_path}")
    actual = _sha256(path)
    if actual != expected:
        raise CitationLineageRepairError(f"raw artifact sai SHA-256: {storage_path}")
    return {
        "artifact_id": binding["artifact_id"],
        "sha256": actual,
        "storage_path": storage_path,
    }


def _projection_update(digest, unit: dict) -> None:
    projection = {
        "unit_id": unit.get("unit_id"),
        "source_entity_id": unit.get("source_entity_id"),
        "version_id": unit.get("version_id"),
        "retrieval_text": unit.get("retrieval_text"),
        "content_hash": unit.get("content_hash"),
    }
    digest.update(_json_line(projection).encode("utf-8"))


def _rewrite_units(
    source_units: Path,
    article_versions: Path,
    target_units: Path,
    artifacts: dict[str, dict],
    catalog_artifacts: dict[str, dict],
    catalog_sources: dict,
    source_manifest_sha256: str,
    catalog_sha256: str,
    root: Path,
) -> tuple[dict, dict[str, dict]]:
    unit_iter = iter(_iter_jsonl(source_units, "logical_retrieval_units.jsonl"))
    current_unit = next(unit_iter, None)
    source_checksums: dict[str, dict] = {}
    before_projection = hashlib.sha256()
    after_projection = hashlib.sha256()
    unit_count = 0
    populated_count = 0
    target_units.parent.mkdir(parents=True, exist_ok=True)

    with target_units.open("w", encoding="utf-8", newline="\n") as output:
        for article in _iter_jsonl(article_versions, "b0_article_versions.jsonl"):
            article_id = article.get("article_version_id")
            if not isinstance(article_id, str) or not article_id:
                raise CitationLineageRepairError("article version thiếu article_version_id")
            try:
                provenance = _article_citation_provenance(
                    article,
                    artifacts,
                    catalog_artifacts,
                    catalog_sources,
                    source_manifest_sha256,
                    catalog_sha256,
                )
            except B0ArticleError as error:
                raise CitationLineageRepairError(str(error)) from error
            for binding in provenance["artifact_bindings"]:
                artifact_id = binding["artifact_id"]
                if artifact_id not in source_checksums:
                    source_checksums[artifact_id] = _verify_source_artifact(root, binding)

            article_units = 0
            while (
                isinstance(current_unit, dict)
                and current_unit.get("source_entity_id") == article_id
            ):
                if (
                    current_unit.get("version_id") != article_id
                    or current_unit.get("unit_id") in (None, "")
                    or not isinstance(current_unit.get("retrieval_text"), str)
                    or not isinstance(current_unit.get("content_hash"), str)
                    or hashlib.sha256(current_unit["retrieval_text"].encode("utf-8")).hexdigest()
                    != current_unit["content_hash"]
                ):
                    raise CitationLineageRepairError(
                        f"B0 unit sai binding hoặc content hash: {article_id}"
                    )
                if current_unit.get("provenance") != {}:
                    raise CitationLineageRepairError(
                        f"B0 unit đã có provenance, từ chối ghi đè: {current_unit['unit_id']}"
                    )
                before_projection_unit = dict(current_unit)
                before_projection_unit.pop("provenance")
                _projection_update(before_projection, current_unit)
                repaired = {**current_unit, "provenance": provenance}
                _projection_update(after_projection, repaired)
                if {
                    key: value for key, value in repaired.items() if key != "provenance"
                } != before_projection_unit:
                    raise CitationLineageRepairError("repair làm thay đổi field ngoài provenance")
                output.write(_json_line(repaired))
                unit_count += 1
                article_units += 1
                populated_count += bool(repaired["provenance"].get("official_source_url"))
                current_unit = next(unit_iter, None)
            if article_units == 0:
                raise CitationLineageRepairError(f"article version không có B0 unit: {article_id}")

    if current_unit is not None:
        raise CitationLineageRepairError(
            f"B0 unit không ánh xạ được article version: {current_unit.get('source_entity_id')}"
        )
    if unit_count == 0 or populated_count != unit_count:
        raise CitationLineageRepairError("không phải mọi B0 unit đều có citation URL đã xác minh")
    return (
        {
            "unit_count": unit_count,
            "populated_count": populated_count,
            "retrieval_projection_sha256_before": before_projection.hexdigest(),
            "retrieval_projection_sha256_after": after_projection.hexdigest(),
        },
        source_checksums,
    )


def repair_b0_citation_lineage(
    repository_root: str | Path, output_dir: str | Path | None = None
) -> dict:
    """Tạo bundle staging B0 có lineage citation đầy đủ, giữ nguyên mọi index bytes."""
    root = Path(repository_root).resolve()
    output = (
        Path(output_dir).resolve()
        if output_dir is not None
        else root / "data/processed/expand/2026-09-04/runs" / _REPAIR_NAME
    )
    expected_parent = (root / "data/processed/expand/2026-09-04/runs").resolve()
    if not output.is_relative_to(expected_parent) or "baseline" in output.parts:
        raise CitationLineageRepairError(
            "output phải nằm dưới data/processed/expand/2026-09-04/runs"
        )
    if output.exists():
        raise CitationLineageRepairError(f"từ chối ghi đè staging đã tồn tại: {output}")

    units_dir = root / "data/processed/expand" / _SNAPSHOT / "offline/b0_articles"
    units_path = units_dir / "logical_retrieval_units.jsonl"
    articles_path = units_dir / "b0_article_versions.jsonl"
    run_path = units_dir / "run.json"
    coverage_path = units_dir / "coverage_report.json"
    source_coverage_path = units_dir / "source_coverage.jsonl"
    catalog_path = root / "data/processed/expand" / _SNAPSHOT / "offline/catalog" / "expanded.json"
    source_manifest_path = (
        root / "data/manifests/expand/augmented" / f"official_sources_{_SNAPSHOT}.json"
    )
    indexes = root / "data/processed/expand" / _SNAPSHOT / "indexes" / "b0"
    dense_input_path = (
        root
        / "data/processed/expand/2026-09-04/runs/canonical_layout_2026-10-02"
        / "b0_dense_input_manifest.json"
    )

    original_run = _read_json(run_path, "B0 run.json")
    catalog_sha256 = _sha256(catalog_path)
    source_manifest_sha256 = _sha256(source_manifest_path)
    if (
        original_run.get("schema_version") != 2
        or original_run.get("status") != "SUCCEEDED"
        or original_run.get("snapshot_cutoff") != _SNAPSHOT
        or original_run.get("catalog_sha256") != catalog_sha256
        or (original_run.get("inputs") or {}).get("catalog.json") != catalog_sha256
        or (original_run.get("inputs") or {}).get("source_manifest.json") != source_manifest_sha256
    ):
        raise CitationLineageRepairError("B0 run, catalog hoặc source manifest không khớp checksum")
    original_run_sha256 = _sha256(run_path)
    source_units_sha256 = _sha256(units_path)
    coverage_sha256 = _sha256(coverage_path)
    source_coverage_sha256 = _sha256(source_coverage_path)
    for name, path, expected in (
        ("b0_article_versions.jsonl", articles_path, None),
        ("logical_retrieval_units.jsonl", units_path, source_units_sha256),
        ("coverage_report.json", coverage_path, coverage_sha256),
        ("source_coverage.jsonl", source_coverage_path, source_coverage_sha256),
    ):
        declared = (original_run.get("output_sha256") or {}).get(name)
        if not isinstance(declared, str) or (expected is not None and declared != expected):
            raise CitationLineageRepairError(f"B0 run thiếu hoặc sai checksum {name}")
        if _sha256(path) != declared:
            raise CitationLineageRepairError(f"output B0 sai checksum: {name}")

    catalog = _read_json(catalog_path, "expand catalog")
    source_manifest = _read_json(source_manifest_path, "official source manifest")
    if (
        catalog.get("snapshot_cutoff") != _SNAPSHOT
        or catalog.get("catalog_stage") != "EXPANDED"
        or source_manifest.get("snapshot_cutoff") != _SNAPSHOT
        or not isinstance(source_manifest.get("artifacts"), list)
    ):
        raise CitationLineageRepairError("catalog hoặc source manifest sai snapshot/stage")
    try:
        artifacts = _unique_rows(source_manifest["artifacts"], "artifact_id", "artifact")
        catalog_artifacts = _unique_rows(catalog["artifacts"], "artifact_key", "catalog artifact")
    except (KeyError, B0ArticleError) as error:
        raise CitationLineageRepairError(str(error)) from error
    catalog_sources = catalog.get("sources")
    if not isinstance(catalog_sources, dict):
        raise CitationLineageRepairError("catalog thiếu source registry")

    metadata_source = indexes / "metadata"
    sparse_source = indexes / "sparse"
    dense_source = indexes / "dense"
    metadata_manifest = _read_json(metadata_source / "index_manifest.json", "metadata manifest")
    sparse_manifest = _read_json(sparse_source / "sparse_manifest.json", "sparse manifest")
    dense_manifest = _read_json(dense_source / "dense_manifest.json", "dense manifest")
    dense_input_manifest = _read_json(dense_input_path, "B0 dense input manifest")
    for directory, manifest, label in (
        (metadata_source, metadata_manifest, "metadata index"),
        (sparse_source, sparse_manifest, "sparse index"),
        (dense_source, dense_manifest, "dense index"),
    ):
        if (
            manifest.get("status") != "SUCCEEDED"
            or manifest.get("namespace") != "expand"
            or manifest.get("snapshot_cutoff") != _SNAPSHOT
        ):
            raise CitationLineageRepairError(f"{label} chưa sẵn sàng")
        _verify_outputs(directory, manifest, label)
    dense_input_sha256 = _sha256(dense_input_path)
    _input(metadata_manifest, "logical_retrieval_units.jsonl", units_path, source_units_sha256)
    _input(metadata_manifest, "run.json", run_path, original_run_sha256)
    _input(sparse_manifest, "logical_retrieval_units.jsonl", units_path, source_units_sha256)
    _input(
        sparse_manifest,
        "metadata_index_manifest.json",
        metadata_source / "index_manifest.json",
        _sha256(metadata_source / "index_manifest.json"),
    )
    for name, path, checksum in (
        ("logical_retrieval_units.jsonl", units_path, source_units_sha256),
        ("run.json", run_path, original_run_sha256),
        ("coverage_report.json", coverage_path, coverage_sha256),
        ("b0_dense_input_manifest.json", dense_input_path, dense_input_sha256),
    ):
        _input(dense_manifest, name, path, checksum)
    bundle_inputs = dense_input_manifest.get("input_sha256")
    if not isinstance(bundle_inputs, dict) or any(
        bundle_inputs.get(name) != checksum
        for name, checksum in (
            ("logical_retrieval_units.jsonl", source_units_sha256),
            ("run.json", original_run_sha256),
            ("coverage_report.json", coverage_sha256),
        )
    ):
        raise CitationLineageRepairError("B0 dense input bundle không khớp input active")

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    try:
        staged_units_dir = temporary / "units" / _SNAPSHOT
        staged_indexes = temporary / "indexes/expand" / _SNAPSHOT / "b0"
        staged_metadata = staged_indexes / "metadata"
        staged_sparse = staged_indexes / "sparse"
        staged_dense = staged_indexes / "dense"
        staged_lineage = temporary / "lineage"
        staged_units_dir.mkdir(parents=True)
        staged_lineage.mkdir(parents=True)

        final_units_dir = output / "units" / _SNAPSHOT
        final_indexes = output / "indexes/expand" / _SNAPSHOT / "b0"
        final_metadata = final_indexes / "metadata"
        final_lineage = output / "lineage"

        for source in (articles_path, coverage_path, source_coverage_path):
            shutil.copyfile(source, staged_units_dir / source.name)
        shutil.copyfile(run_path, staged_lineage / "source_run.json")
        shutil.copyfile(dense_input_path, staged_lineage / "source_b0_dense_input_manifest.json")
        _copy_files(metadata_source, staged_metadata, skip=frozenset({"index_manifest.json"}))
        _copy_files(sparse_source, staged_sparse, skip=frozenset({"sparse_manifest.json"}))
        _copy_files(dense_source, staged_dense, skip=frozenset({"dense_manifest.json"}))

        unit_result, verified_source_artifacts = _rewrite_units(
            units_path,
            articles_path,
            staged_units_dir / units_path.name,
            artifacts,
            catalog_artifacts,
            catalog_sources,
            source_manifest_sha256,
            catalog_sha256,
            root,
        )
        repaired_units_sha256 = _sha256(staged_units_dir / units_path.name)
        if (
            unit_result["retrieval_projection_sha256_before"]
            != unit_result["retrieval_projection_sha256_after"]
        ):
            raise CitationLineageRepairError("retrieval_text hoặc unit mapping đã thay đổi")

        repaired_run = dict(original_run)
        repaired_run["output_sha256"] = dict(original_run["output_sha256"])
        repaired_run["output_sha256"][units_path.name] = repaired_units_sha256
        repaired_run["citation_lineage_repair"] = {
            "kind": "PROVENANCE_ONLY_REBIND",
            "source_run_sha256": original_run_sha256,
            "source_units_sha256": source_units_sha256,
            "source_manifest_sha256": source_manifest_sha256,
            "catalog_sha256": catalog_sha256,
        }
        staged_run_path = staged_units_dir / "run.json"
        _write_json(staged_run_path, repaired_run)
        staged_run_sha256 = _sha256(staged_run_path)

        staged_bundle = dict(dense_input_manifest)
        staged_bundle["input_sha256"] = dict(bundle_inputs)
        staged_bundle["input_sha256"][units_path.name] = repaired_units_sha256
        staged_bundle["input_sha256"][run_path.name] = staged_run_sha256
        staged_bundle_path = staged_lineage / "b0_dense_input_manifest.json"
        _write_json(staged_bundle_path, staged_bundle)
        staged_bundle_sha256 = _sha256(staged_bundle_path)

        staged_metadata_manifest = dict(metadata_manifest)
        staged_metadata_manifest["inputs"] = dict(metadata_manifest["inputs"])
        staged_metadata_manifest["inputs"][units_path.name] = {
            "path": (final_units_dir / units_path.name).resolve().as_posix(),
            "sha256": repaired_units_sha256,
        }
        staged_metadata_manifest["inputs"]["run.json"] = {
            "path": (final_units_dir / "run.json").resolve().as_posix(),
            "sha256": staged_run_sha256,
        }
        staged_metadata_manifest["lineage_rebinding"] = {
            "kind": "PROVENANCE_ONLY_REBIND",
            "source_manifest_sha256": _sha256(metadata_source / "index_manifest.json"),
            "retrieval_projection_sha256": unit_result["retrieval_projection_sha256_after"],
        }
        staged_metadata_manifest_path = staged_metadata / "index_manifest.json"
        _write_json(staged_metadata_manifest_path, staged_metadata_manifest)
        staged_metadata_manifest_sha256 = _sha256(staged_metadata_manifest_path)

        staged_sparse_manifest = dict(sparse_manifest)
        staged_sparse_manifest["inputs"] = dict(sparse_manifest["inputs"])
        staged_sparse_manifest["inputs"][units_path.name] = {
            "path": (final_units_dir / units_path.name).resolve().as_posix(),
            "sha256": repaired_units_sha256,
        }
        staged_sparse_manifest["inputs"]["metadata_index_manifest.json"] = {
            "path": (final_metadata / "index_manifest.json").resolve().as_posix(),
            "sha256": staged_metadata_manifest_sha256,
        }
        staged_sparse_manifest["lineage_rebinding"] = {
            "kind": "PROVENANCE_ONLY_REBIND",
            "source_manifest_sha256": _sha256(sparse_source / "sparse_manifest.json"),
            "retrieval_projection_sha256": unit_result["retrieval_projection_sha256_after"],
        }
        staged_sparse_manifest_path = staged_sparse / "sparse_manifest.json"
        _write_json(staged_sparse_manifest_path, staged_sparse_manifest)
        staged_sparse_manifest_sha256 = _sha256(staged_sparse_manifest_path)

        staged_dense_manifest = dict(dense_manifest)
        staged_dense_manifest["inputs"] = dict(dense_manifest["inputs"])
        for name, path, checksum in (
            (units_path.name, final_units_dir / units_path.name, repaired_units_sha256),
            (run_path.name, final_units_dir / run_path.name, staged_run_sha256),
            (coverage_path.name, final_units_dir / coverage_path.name, coverage_sha256),
            (
                "b0_dense_input_manifest.json",
                final_lineage / "b0_dense_input_manifest.json",
                staged_bundle_sha256,
            ),
        ):
            staged_dense_manifest["inputs"][name] = {
                "path": path.resolve().as_posix(),
                "sha256": checksum,
            }
        staged_dense_manifest["lineage_rebinding"] = {
            "kind": "PROVENANCE_ONLY_REBIND",
            "source_manifest_sha256": _sha256(dense_source / "dense_manifest.json"),
            "retrieval_projection_sha256": unit_result["retrieval_projection_sha256_after"],
        }
        staged_dense_manifest_path = staged_dense / "dense_manifest.json"
        _write_json(staged_dense_manifest_path, staged_dense_manifest)
        staged_dense_manifest_sha256 = _sha256(staged_dense_manifest_path)

        output_hashes = _file_hashes(temporary)
        receipt = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "kind": "B0_CITATION_LINEAGE_REPAIR",
            "namespace": "expand",
            "snapshot_cutoff": _SNAPSHOT,
            "source_run": {
                "path": run_path.relative_to(root).as_posix(),
                "sha256": original_run_sha256,
            },
            "source_units": {
                "path": units_path.relative_to(root).as_posix(),
                "sha256": source_units_sha256,
            },
            "source_manifest": {
                "path": source_manifest_path.relative_to(root).as_posix(),
                "sha256": source_manifest_sha256,
            },
            "catalog": {
                "path": catalog_path.relative_to(root).as_posix(),
                "sha256": catalog_sha256,
            },
            "verified_source_artifacts": [
                verified_source_artifacts[key] for key in sorted(verified_source_artifacts)
            ],
            "checks": {
                **unit_result,
                "all_provenance_was_empty_before_repair": True,
                "all_units_have_official_source_url": unit_result["populated_count"]
                == unit_result["unit_count"],
                "index_rows_and_native_files_copied_byte_for_byte": True,
                "dense_vectors_rebuilt": False,
                "bm25_index_rebuilt": False,
            },
            "staged_index_manifests": {
                "metadata/index_manifest.json": staged_metadata_manifest_sha256,
                "sparse/sparse_manifest.json": staged_sparse_manifest_sha256,
                "dense/dense_manifest.json": staged_dense_manifest_sha256,
            },
            "output_sha256": output_hashes,
        }
        receipt_path = temporary / "repair_receipt.json"
        _write_json(receipt_path, receipt)
        receipt_sha256 = _sha256(receipt_path)
        (temporary / "repair_receipt.sha256").write_text(
            f"{receipt_sha256}  repair_receipt.json\n", encoding="ascii", newline="\n"
        )
        temporary.rename(output)
        return {
            "status": "SUCCEEDED",
            "output_dir": output.as_posix(),
            "unit_count": unit_result["unit_count"],
            "verified_source_artifact_count": len(verified_source_artifacts),
            "repair_receipt": (output / "repair_receipt.json").as_posix(),
            "repair_receipt_sha256": receipt_sha256,
        }
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        print(
            json.dumps(
                repair_b0_citation_lineage(args.root, args.output),
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    except (CitationLineageRepairError, B0ArticleError, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
