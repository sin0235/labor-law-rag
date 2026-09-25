"""Chuẩn bị Dataset riêng tư và kernel metadata cho lần chạy dense B0 trên Kaggle."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

_SNAPSHOT_CUTOFF = "2026-09-04"
_DATASET_TITLE = "TLCN B0 Dense Input"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _valid_kaggle_id(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-]+", value))


def _prepare_dataset(args: argparse.Namespace) -> None:
    source = Path(args.input_dir)
    output = Path(args.output_dir)
    source_parts = source.resolve().parts
    in_active_expand = any(
        source_parts[index : index + 3] == ("data", "interim", "expand")
        for index in range(len(source_parts) - 2)
    )
    try:
        run_parts = source.resolve().relative_to(Path.cwd().resolve() / "tmp").parts
    except ValueError:
        run_parts = ()
    in_promotion_run = (
        len(run_parts) >= 3
        and run_parts[0].startswith("expand-interim-promotion-")
        and run_parts[1] == "expand"
    )
    if source_parts.count("expand") != 1 or not (in_active_expand or in_promotion_run):
        raise SystemExit(
            "input B0 phải nằm trong namespace data/interim/expand hoặc "
            "tmp/expand-interim-promotion-*/expand"
        )
    units_path = source / args.units_name
    run_path = source / "run.json"
    coverage_path = source / args.coverage_name
    if not _valid_kaggle_id(args.dataset_id):
        raise SystemExit("dataset-id phải có dạng owner/slug")
    if (
        Path(args.units_name).name != args.units_name
        or Path(args.coverage_name).name != args.coverage_name
    ):
        raise SystemExit("tên file input phải là basename")
    if not re.fullmatch(r"[0-9a-f]{40}", args.git_sha):
        raise SystemExit("git-sha phải là commit SHA-1 đầy đủ")
    if output.exists():
        raise SystemExit(f"thư mục output đã tồn tại: {output}")
    for path in (units_path, run_path, coverage_path):
        if not path.is_file():
            raise SystemExit(f"không tìm thấy input: {path}")

    run = json.loads(run_path.read_text(encoding="utf-8"))
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    outputs = run.get("output_sha256")
    counts = coverage.get("counts")
    if (
        run.get("schema_version") != 2
        or run.get("status") != "SUCCEEDED"
        or run.get("snapshot_cutoff") != _SNAPSHOT_CUTOFF
        or not isinstance(outputs, dict)
        or outputs.get(units_path.name) != _sha256(units_path)
        or outputs.get(coverage_path.name) != _sha256(coverage_path)
        or coverage.get("status") != "SUCCEEDED"
        or not isinstance(counts, dict)
        or type(counts.get("blocker_count")) is not int
        or counts["blocker_count"] != 0
    ):
        raise SystemExit("B0 input chưa qua status/checksum/coverage gate")

    output.mkdir(parents=True)
    try:
        for source_path in (units_path, run_path, coverage_path):
            shutil.copyfile(source_path, output / source_path.name)
        _write_json(
            output / "input_manifest.json",
            {
                "schema_version": 1,
                "status": "SUCCEEDED",
                "dataset_id": args.dataset_id,
                "namespace": "expand",
                "snapshot_cutoff": _SNAPSHOT_CUTOFF,
                "expected_git_sha": args.git_sha,
                "units_filename": units_path.name,
                "run_filename": run_path.name,
                "coverage_filename": coverage_path.name,
                "input_sha256": {
                    units_path.name: _sha256(output / units_path.name),
                    run_path.name: _sha256(output / run_path.name),
                    coverage_path.name: _sha256(output / coverage_path.name),
                },
            },
        )
        _write_json(
            output / "dataset-metadata.json",
            {
                "title": _DATASET_TITLE,
                "subtitle": "Input riêng tư cho BGE-M3 dense index",
                "id": args.dataset_id,
                "licenses": [{"name": "other"}],
                "description": (
                    "Artifact nội bộ của nghiên cứu TLCN, snapshot expand/2026-09-04. "
                    "Dataset riêng tư; không tái phân phối."
                ),
            },
        )
    except Exception:
        shutil.rmtree(output, ignore_errors=True)
        raise


def _prepare_kernel(args: argparse.Namespace) -> None:
    if not _valid_kaggle_id(args.dataset_id) or not _valid_kaggle_id(args.kernel_id):
        raise SystemExit("dataset-id và kernel-id phải có dạng owner/slug")
    output = Path(args.output_dir)
    if output.exists():
        raise SystemExit(f"thư mục output đã tồn tại: {output}")
    notebook_path = Path(__file__).resolve().parents[2] / "notebooks/kaggle/dense_index.ipynb"
    if not notebook_path.is_file():
        raise SystemExit(f"không tìm thấy notebook trong repo: {notebook_path}")
    output.mkdir(parents=True)
    shutil.copyfile(notebook_path, output / "dense_index.ipynb")
    _write_json(
        output / "kernel-metadata.json",
        {
            "id": args.kernel_id,
            "title": "TLCN B0 Dense Index",
            "code_file": "dense_index.ipynb",
            "language": "python",
            "kernel_type": "notebook",
            "is_private": "true",
            "enable_gpu": "true",
            "enable_internet": "true",
            "machine_shape": "NvidiaTeslaT4",
            "dataset_sources": [args.dataset_id],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        },
    )


def _record_run(args: argparse.Namespace) -> None:
    index_dir = Path(args.index_dir)
    manifest_path = index_dir / "dense_manifest.json"
    metrics_path = index_dir / "kaggle_run_metrics.json"
    archive_path = Path(args.archive_path)
    if not _valid_kaggle_id(args.dataset_id) or not _valid_kaggle_id(args.kernel_id):
        raise SystemExit("dataset-id và kernel-id phải có dạng owner/slug")
    if not re.fullmatch(r"[0-9a-f]{40}", args.expected_git_sha):
        raise SystemExit("expected-git-sha phải là commit SHA-1 đầy đủ")
    if not re.fullmatch(r"\d+", args.dataset_version) or not re.fullmatch(
        r"\d+", args.kernel_version
    ):
        raise SystemExit("dataset-version và kernel-version phải là số")
    for path in (manifest_path, metrics_path, archive_path):
        if not path.is_file():
            raise SystemExit(f"không tìm thấy artifact run: {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    if (
        manifest.get("status") != "SUCCEEDED"
        or manifest.get("runtime", {}).get("git_sha") != args.expected_git_sha
        or metrics.get("expected_git_sha") != args.expected_git_sha
        or metrics.get("dataset_id") != args.dataset_id
        or type(metrics.get("index_seconds")) not in (int, float)
        or metrics["index_seconds"] < 0
    ):
        raise SystemExit("dense manifest hoặc run metrics sai lineage")
    output = Path(args.output)
    if output.exists():
        raise SystemExit(f"receipt đã tồn tại: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    _write_json(
        temporary,
        {
            "schema_version": 1,
            "status": "VERIFIED",
            "recorded_at": datetime.now(UTC).isoformat(),
            "dataset_id": args.dataset_id,
            "dataset_version": int(args.dataset_version),
            "kernel_id": args.kernel_id,
            "kernel_version": int(args.kernel_version),
            "snapshot_cutoff": manifest.get("snapshot_cutoff"),
            "git_sha": args.expected_git_sha,
            "windows": manifest.get("counts", {}).get("windows"),
            "article_versions": manifest.get("counts", {}).get("article_versions"),
            "index_seconds": metrics["index_seconds"],
            "artifact_zip_sha256": _sha256(archive_path),
            "dense_manifest_sha256": _sha256(manifest_path),
            "dense_index_bytes": sum(
                (index_dir / name).stat().st_size for name in manifest["output_sha256"]
            ),
        },
    )
    temporary.replace(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    dataset = commands.add_parser("dataset", help="đóng gói input và metadata Dataset")
    dataset.add_argument("input_dir")
    dataset.add_argument("output_dir")
    dataset.add_argument("--dataset-id", required=True)
    dataset.add_argument("--git-sha", required=True)
    dataset.add_argument("--units-name", required=True)
    dataset.add_argument("--coverage-name", required=True)
    dataset.set_defaults(run=_prepare_dataset)
    kernel = commands.add_parser("kernel", help="tạo thư mục notebook và kernel metadata")
    kernel.add_argument("output_dir")
    kernel.add_argument("--dataset-id", required=True)
    kernel.add_argument("--kernel-id", required=True)
    kernel.set_defaults(run=_prepare_kernel)
    record = commands.add_parser("record", help="ghi receipt cho Kaggle artifact đã tải về")
    record.add_argument("index_dir")
    record.add_argument("archive_path")
    record.add_argument("output")
    record.add_argument("--dataset-id", required=True)
    record.add_argument("--dataset-version", required=True)
    record.add_argument("--kernel-id", required=True)
    record.add_argument("--kernel-version", required=True)
    record.add_argument("--expected-git-sha", required=True)
    record.set_defaults(run=_record_run)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
