"""Công bố output offline, graph và ba kênh B0/C1 ngay tại processed."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .export import (
    STAGES,
    _fingerprint,
    _inventory,
    _publish_manifest,
    _verify_bundle,
    export_corpus,
    verify_corpus,
)

LEGACY_CORPUS_REVIEW = frozenset(
    {"base_rule_review", "double_review", "manual_review", "reconciliation"}
)


def _excluded_artifact(stage: str, status: str) -> dict:
    """Packet/gate review cũ là lịch sử audit, không phải yêu cầu export corpus."""
    legacy = stage in LEGACY_CORPUS_REVIEW
    return {
        "reason_code": (
            "LEGACY_CORPUS_REVIEW_NOT_REQUIRED" if legacy else "PRODUCER_NOT_SUCCEEDED"
        ),
        **({} if legacy else {"source_status": status}),
        "export_blocker": False,
        **({"manual_review_required": False} if legacy else {}),
    }


def verify_completed(root: str | Path, snapshot: str = "2026-09-04") -> dict:
    """Kiểm tra corpus và index canonical được bind bằng checksum manifest."""
    if date.fromisoformat(snapshot).isoformat() != snapshot:
        raise ValueError("invalid snapshot")
    root = Path(root).resolve()
    directory = root / "data/processed/expand" / snapshot
    manifest = _verify_bundle(directory, "expand-completed.v2")
    corpus = root / "data/processed/expand" / snapshot / "offline"
    verify_corpus(corpus)
    if _fingerprint(corpus / "manifest.json") != manifest["corpus_manifest"]:
        raise ValueError("release corpus manifest binding mismatch")
    _verify_index_bindings(directory)
    return manifest


def _verify_index_bindings(directory: Path) -> None:
    """Đối chiếu path/hash của index canonical, không tải vector hoặc model."""

    for path in sorted((directory / "indexes").rglob("*manifest.json")):
        manifest = json.loads(path.read_text())
        for record in (manifest.get("inputs") or manifest.get("source") or {}).values():
            if (
                isinstance(record, dict)
                and "path" in record
                and "sha256" in record
                and _fingerprint(Path(record["path"]))["sha256"] != record["sha256"]
            ):
                raise ValueError(f"exported index input binding mismatch: {path}")
        for record in manifest.get("channels", {}).values():
            if (
                _fingerprint(path.parent / record["path"] / record["manifest"])["sha256"]
                != (record["manifest_sha256"])
            ):
                raise ValueError(f"exported channel manifest binding mismatch: {path}")


def _check_outputs(directory: Path, manifest: dict, snapshot: str) -> None:
    """Kiểm tra producer và từng output, không nâng trạng thái review/pháp lý."""
    if manifest.get("status") != "SUCCEEDED" or manifest.get("snapshot_cutoff") != snapshot:
        raise ValueError(f"producer not completed: {directory}")
    hashes = manifest.get("output_sha256")
    if not isinstance(hashes, dict) or not hashes:
        raise ValueError(f"missing producer checksums: {directory}")
    for name, digest in hashes.items():
        path = directory / name
        if path.is_absolute() and not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("unsafe output path")
        if _fingerprint(path)["sha256"] != digest:
            raise ValueError(f"producer checksum mismatch: {path}")


def export_completed(root: str | Path, snapshot: str = "2026-09-04") -> dict:
    """Xác minh output canonical và công bố manifest; không tạo bản sao release."""
    root = Path(root).resolve()
    corpus_manifest = export_corpus(root, snapshot)
    corpus = root / "data/processed/expand" / snapshot / "offline"
    output = root / "data/processed/expand" / snapshot
    output.parent.mkdir(parents=True, exist_ok=True)
    if any(p.is_symlink() for p in (output, *output.parents)):
        raise ValueError("symlink output forbidden")
    states = {}
    excluded = {}

    for directory in sorted(corpus.iterdir()):
        if not directory.is_dir() or directory.name in STAGES:
            continue
        stage = directory
        if directory.name in LEGACY_CORPUS_REVIEW:
            packet = stage / (
                "final_gate.json" if directory.name == "reconciliation" else "run.json"
            )
            status = (
                json.loads(packet.read_text()).get("status", "UNKNOWN")
                if packet.is_file()
                else "HISTORICAL_AUDIT_ARTIFACT"
            )
            excluded[directory.name] = _excluded_artifact(directory.name, status)
            continue
        run_path = stage / (
            "action_coverage_run.json" if directory.name == "action_coverage" else "run.json"
        )
        if not run_path.is_file():
            excluded[directory.name] = _excluded_artifact(
                directory.name, "NO_COMPLETED_PRODUCER_RUN"
            )
            continue
        run = json.loads(run_path.read_text())
        if run.get("status") != "SUCCEEDED":
            excluded[directory.name] = _excluded_artifact(
                directory.name, run.get("status", "UNKNOWN")
            )
            continue
        _check_outputs(stage, run, snapshot)
        states[f"offline/{directory.name}"] = run.get("status")

    indexes = root / "data/processed/expand" / snapshot / "indexes"
    for system, stage in (("b0", "b0_articles"), ("c1", "logical_units")):
        for channel, name in (
            ("metadata", "index_manifest.json"),
            ("sparse", "sparse_manifest.json"),
            ("dense", "dense_manifest.json"),
        ):
            directory = indexes / system / channel
            manifest = json.loads((directory / name).read_text())
            _check_outputs(directory, manifest, snapshot)
            if manifest.get("namespace") != "expand" or (
                manifest.get("inputs", {}).get("logical_retrieval_units.jsonl", {}).get("sha256")
                != corpus_manifest["files"][f"{stage}/logical_retrieval_units.jsonl"]["sha256"]
            ):
                raise ValueError(f"index corpus binding mismatch: {system}/{channel}")
            states[f"indexes/{system}/{channel}"] = manifest["status"]
    graph_dir = output / "graph"
    graph = json.loads((graph_dir / "manifest.json").read_text())
    _check_outputs(graph_dir, graph, snapshot)
    if (
        graph.get("logical_units_sha256")
        != corpus_manifest["files"]["logical_units/logical_retrieval_units.jsonl"]["sha256"]
    ):
        raise ValueError("graph corpus binding mismatch")
    states["graph"] = {
        key: graph[key] for key in ("status", "graph_role", "counts") if key in graph
    }
    _verify_index_bindings(output)
    manifest = {
        "schema_version": "expand-completed.v2",
        "namespace": "expand",
        "snapshot_cutoff": snapshot,
        "status": "EXPORTED_VERIFIED",
        "publication_semantics": "TECHNICAL_OUTPUT_PUBLICATION_NOT_LEGAL_CERTIFICATION",
        "benchmark_gold_authorized": False,
        "corpus_path": str(corpus),
        "corpus_manifest": _fingerprint(corpus / "manifest.json"),
        "files": _inventory(output, include=("offline", "indexes", "graph")),
        "producer_states": states,
        "excluded_artifacts": excluded,
        "corpus_manual_review_required": False,
        "index_paths": {s: str(indexes / s) for s in ("b0", "c1")},
        "graph_path": str(graph_dir),
        "external_dependencies": {"raw_artifacts": str(root / "data/raw")},
    }
    if _fingerprint(corpus / "manifest.json") != manifest["corpus_manifest"]:
        raise ValueError("corpus changed during publication")
    _publish_manifest(output / "manifest.json", manifest)
    return verify_completed(root, snapshot)
