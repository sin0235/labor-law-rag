"""Xác minh và công bố corpus tại chỗ, không nhân bản dữ liệu."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from datetime import date
from pathlib import Path

STAGES = (
    "catalog",
    "identity",
    "structure",
    "reconstruction",
    "promotion",
    "domain_scope",
    "domain_boundary",
    "relation_intervals",
    "logical_units",
    "b0_articles",
)


def _fingerprint(path: Path) -> dict:
    """Đọc từng khối để không nạp corpus vào RAM."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"not a regular file: {path}")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while block := handle.read(1024 * 1024):
            digest.update(block)
            size += len(block)
    return {"sha256": digest.hexdigest(), "size_bytes": size}


def _inventory(root: Path, *, include: tuple[str, ...] | None = None) -> dict:
    files = {}
    paths = (
        root.rglob("*")
        if include is None
        else (path for name in include for path in (root / name).rglob("*"))
    )
    for path in sorted(paths):
        if path.is_symlink():
            raise ValueError(f"symlink forbidden: {path}")
        if path.is_file() and path != root / "manifest.json":
            files[path.relative_to(root).as_posix()] = _fingerprint(path)
    return files


def _verify_bundle(directory: str | Path, schema: str) -> dict:
    """Kiểm tra toàn bộ file, checksum và tập đường dẫn của bundle đã xuất."""
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("symlink bundle forbidden")
    _fingerprint(directory / "manifest.json")
    manifest = json.loads((directory / "manifest.json").read_text())
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != schema
        or manifest.get("namespace") != "expand"
        or manifest.get("status") != "EXPORTED_VERIFIED"
    ):
        raise ValueError("invalid corpus manifest")
    entries = manifest.get("files")
    if (
        not isinstance(entries, dict)
        or not entries
        or any(
            not isinstance(row, dict)
            or not isinstance(row.get("sha256"), str)
            or not isinstance(row.get("size_bytes"), int)
            for row in entries.values()
        )
    ):
        raise ValueError("invalid corpus file manifest")
    actual = _inventory(
        directory,
        include=("offline", "indexes", "graph") if schema == "expand-completed.v2" else STAGES,
    )
    expected = {
        name: {key: row[key] for key in ("sha256", "size_bytes")}
        for name, row in manifest["files"].items()
    }
    if actual != expected:
        raise ValueError("corpus inventory/checksum mismatch")
    if schema == "expand-corpus.v2":
        source_manifest = manifest.get("source_manifest")
        if (
            not isinstance(source_manifest, dict)
            or not isinstance(source_manifest.get("path"), str)
            or not isinstance(source_manifest.get("sha256"), str)
            or type(source_manifest.get("size_bytes")) is not int
        ):
            raise ValueError("invalid source manifest binding")
        if _fingerprint(Path(source_manifest["path"])) != {
            key: source_manifest[key] for key in ("sha256", "size_bytes")
        }:
            raise ValueError("source manifest checksum mismatch")
    return manifest


def verify_corpus(directory: str | Path) -> dict:
    """Kiểm tra bản xuất corpus cuối."""
    return _verify_bundle(directory, "expand-corpus.v2")


def export_corpus(
    project_root: str | Path,
    snapshot: str = "2026-09-04",
    *,
    output_dir: str | Path | None = None,
    source_manifest_path: str | Path | None = None,
) -> dict:
    """Xuất nguyên trạng các output cuối; không suy diễn hoặc nâng nhãn pháp lý."""
    if date.fromisoformat(snapshot).isoformat() != snapshot:
        raise ValueError("invalid snapshot")
    root = Path(project_root).resolve()
    output = (
        Path(output_dir).absolute()
        if output_dir is not None
        else root / "data/processed/expand" / snapshot / "offline"
    )
    if not output.resolve().is_relative_to(root / "data/processed/expand"):
        raise ValueError("corpus output phải thuộc data/processed/expand")
    source = output
    for path in (source, output.parent):
        if any(parent.is_symlink() for parent in (path, *path.parents) if parent != root):
            raise ValueError(f"symlink ancestor forbidden: {path}")
    files = {}
    runs = {}
    for stage in STAGES:
        directory = source / stage
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError(f"missing canonical stage: {directory}")
        for path in sorted(directory.iterdir()):
            name = f"{stage}/{path.name}"
            files[name] = {**_fingerprint(path), "source_path": str(path)}
        if stage == "catalog":
            continue
        run = json.loads((directory / "run.json").read_text())
        if run.get("status") != "SUCCEEDED" or run.get("snapshot_cutoff") != snapshot:
            raise ValueError(f"invalid producer run: {stage}")
        hashes = run.get("output_sha256")
        if not isinstance(hashes, dict) or not hashes:
            raise ValueError(f"missing producer checksums: {stage}")
        for name, digest in hashes.items():
            if files.get(f"{stage}/{name}", {}).get("sha256") != digest:
                raise ValueError(f"producer checksum mismatch: {stage}/{name}")
        runs[stage] = run
    catalog = files["catalog/expanded.json"]["sha256"]
    catalog_data = json.loads((source / "catalog" / "expanded.json").read_text())
    if catalog_data.get("snapshot_cutoff") != snapshot:
        raise ValueError("catalog snapshot mismatch")
    for stage, run in runs.items():
        if run.get("catalog_sha256") != catalog:
            raise ValueError(f"catalog binding mismatch: {stage}")
    units = files["logical_units/logical_retrieval_units.jsonl"]["sha256"]
    if runs["b0_articles"].get("inputs", {}).get("logical_retrieval_units.jsonl") != units:
        raise ValueError("B0/C1 logical source mismatch")
    if runs["b0_articles"].get("logical_units_run_id") != runs["logical_units"].get(
        "logical_units_run_id"
    ):
        raise ValueError("B0/C1 producer run mismatch")
    bindings = {
        "catalog.json": "catalog/expanded.json",
        "structure_candidates.jsonl": "structure/structure_candidates.jsonl",
        "identity_documents.jsonl": "identity/documents.jsonl",
        "reconstruction_provision_identities.jsonl": "reconstruction/provision_identities.jsonl",
        "reconstruction_provision_versions.jsonl": "reconstruction/provision_versions.jsonl",
        "reconstruction_effectivity_intervals.jsonl": "reconstruction/effectivity_intervals.jsonl",
        "domain_scope_provision_decisions.jsonl": "domain_scope/provision_domain_decisions.jsonl",
        "domain_scope_actions.jsonl": "domain_scope/domain_normative_legislative_actions.jsonl",
        "b0_scope_actions.jsonl": "domain_scope/b0_legislative_actions.jsonl",
        "b0_scope_versions.jsonl": "domain_scope/b0_provision_versions.jsonl",
        "boundary_provision_domain_decisions.jsonl": (
            "domain_boundary/boundary_provision_domain_decisions.jsonl"
        ),
        "domain_boundary_actions.jsonl": (
            "domain_boundary/boundary_normative_legislative_actions.jsonl"
        ),
        "domain_temporal_versions.jsonl": "domain_boundary/domain_temporal_provision_versions.jsonl",
        "domain_temporal_intervals.jsonl": (
            "domain_boundary/domain_temporal_effectivity_intervals.jsonl"
        ),
        "normative_domain_relations.jsonl": "relation_intervals/normative_domain_relations.jsonl",
    }
    for stage in ("logical_units", "b0_articles"):
        for name, target in bindings.items():
            digest = runs[stage].get("inputs", {}).get(name)
            if digest is not None and files.get(target, {}).get("sha256") != digest:
                raise ValueError(f"input binding mismatch: {stage}/{name}")
    manifest = {
        "schema_version": "expand-corpus.v2",
        "namespace": "expand",
        "snapshot_cutoff": snapshot,
        "status": "EXPORTED_VERIFIED",
        "publication_semantics": "BYTE_PRESERVING_EXPORT_NOT_LEGAL_CERTIFICATION",
        "benchmark_gold_authorized": False,
        "project_root": str(root),
        "files": files,
        "producer_states": {
            stage: {
                key: run[key]
                for key in (
                    "status",
                    "closure_status",
                )
                if key in run
            }
            for stage, run in runs.items()
        },
        "counts": {stage: run.get("counts", {}) for stage, run in runs.items()},
        "external_dependencies": {
            "raw_artifacts": str(root / "data/raw"),
            "indexes_and_graph": str(root / "data/processed/expand" / snapshot / "indexes"),
            "source_manifest": str(
                Path(source_manifest_path).absolute()
                if source_manifest_path is not None
                else root / "data/manifests/expand/augmented" / f"official_sources_{snapshot}.json"
            ),
        },
    }
    dependency = Path(manifest["external_dependencies"]["source_manifest"])
    manifest["source_manifest"] = {"path": str(dependency), **_fingerprint(dependency)}
    if any(
        run.get("inputs", {}).get("source_manifest.json") != manifest["source_manifest"]["sha256"]
        for run in (runs["logical_units"], runs["b0_articles"])
    ):
        raise ValueError("source manifest binding mismatch")
    # Manifest ghi vị trí canonical; bytes output producer không bị sao chép.
    for row in files.values():
        if _fingerprint(Path(row["source_path"])) != {
            key: row[key] for key in ("sha256", "size_bytes")
        }:
            raise ValueError("producer changed during publication")
    _publish_manifest(output / "manifest.json", manifest)
    return verify_corpus(output)


def _publish_manifest(path: Path, manifest: dict) -> None:
    """Ghi manifest nguyên tử và dọn file tạm cả khi ghi thất bại."""
    lock = path.parent / f".{path.name}.lock"
    lock.mkdir()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        lock.rmdir()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_root", type=Path)
    parser.add_argument("--snapshot", default="2026-09-04")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--all-completed", action="store_true")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--source-manifest", type=Path)
    args = parser.parse_args(argv)
    try:
        if date.fromisoformat(args.snapshot).isoformat() != args.snapshot:
            raise ValueError("invalid snapshot")
        if args.all_completed:
            if args.output_dir is not None or args.source_manifest is not None:
                raise ValueError("--all-completed dùng đường dẫn corpus mặc định")
            from .completed import export_completed, verify_completed

            result = (
                verify_completed(args.project_root, args.snapshot)
                if args.verify_only
                else export_completed(args.project_root, args.snapshot)
            )
            print(json.dumps({"status": result["status"], "files": len(result["files"])}))
            return
        result = (
            verify_corpus(
                args.output_dir
                or args.project_root / "data/processed/expand" / args.snapshot / "offline"
            )
            if args.verify_only
            else export_corpus(
                args.project_root,
                args.snapshot,
                output_dir=args.output_dir,
                source_manifest_path=args.source_manifest,
            )
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps({"status": result["status"], "files": len(result["files"])}))


if __name__ == "__main__":
    main()
