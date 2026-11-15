"""Đóng gói corpus chính và toàn bộ input lineage của graph/index, không thu hẹp hash."""

import argparse
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_release import CORPUS, ROOT, RUN, sha, write_json

INDEX = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1"
GRAPH = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer"
SEEDS = ROOT / "data/processed/expand/training/rebuild_2026-11-14_v1"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=RUN / "package")
    out = parser.parse_args().out
    out.mkdir(exist_ok=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    bundle = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "units_filename": "logical_retrieval_units.jsonl",
        "run_filename": "run.json",
        "coverage_filename": "coverage_report.json",
        "expected_git_sha": commit,
        "input_sha256": {
            p.name: sha(p)
            for p in (
                CORPUS / "b0_articles/logical_retrieval_units.jsonl",
                CORPUS / "b0_articles/run.json",
                CORPUS / "b0_articles/coverage_report.json",
            )
        },
    }
    write_json(RUN / "input_b0_manifest.json", bundle)
    from labor_law_rag.indexing.b0_dense import _load_units

    _load_units(
        CORPUS / "b0_articles/logical_retrieval_units.jsonl",
        CORPUS / "b0_articles/run.json",
        CORPUS / "b0_articles/coverage_report.json",
        RUN / "input_b0_manifest.json",
        "expand",
    )
    panel_path = ROOT / "configs/evaluation/panel_unified_143_2026-11-13.json"
    plan = json.loads(panel_path.read_text())
    original_queries = plan["queries"]
    for name, path in {
        "metadata": INDEX / "metadata/metadata.jsonl",
        "units": CORPUS / "logical_units/logical_retrieval_units.jsonl",
    }.items():
        plan["inputs"][name] = {"path": str(path.relative_to(ROOT)), "sha256": sha(path)}
    plan["corpus_migration"] = {
        "source_config": str(panel_path.relative_to(ROOT)),
        "source_sha256": sha(panel_path),
        "query_ids_and_dates_preserved": True,
        "selected_layer": "v51layer",
    }
    assert plan["queries"] == original_queries and len(plan["queries"]) == 143
    write_json(RUN / "panel_config.json", plan)
    selected = {}

    def add(path, expected=None):
        path = Path(path)
        if not path.is_absolute():
            path = ROOT / path
        rel = path.relative_to(ROOT).as_posix()
        if path.is_symlink() or not path.is_file() or "baseline" in Path(rel).parts:
            raise ValueError(f"Input không hợp lệ: {rel}")
        digest = sha(path)
        if expected and digest != expected:
            raise ValueError(f"Input lineage lệch sha: {rel}")
        selected[rel] = digest

    for directory in (CORPUS, INDEX, GRAPH, SEEDS):
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                add(path)
    graph_manifest = json.loads((GRAPH / "manifest.json").read_text())
    for path, digest in graph_manifest["input_hashes"].items():
        add(path, digest)
    logical_run = json.loads((CORPUS / "logical_units/run.json").read_text())
    add(
        logical_run["snapshot_content_scope"]["article_units_path"],
        logical_run["inputs"]["snapshot_article_units.jsonl"],
    )
    for entry in plan["inputs"].values():
        add(entry["path"], entry["sha256"])
    for name in (
        "runtime.py",
        "prepare_release.py",
        "prepare_seeds.py",
        "release_receipt.json",
        "input_b0_manifest.json",
        "panel_config.json",
    ):
        add(RUN / name)
    add(ROOT / "configs/retrieval/c1_full.json")
    archive_path = out / "primary_release.tar.gz.bin"
    code = subprocess.check_output(
        [
            "git",
            "archive",
            "--format=tar",
            commit,
            "src",
            "scripts",
            "pyproject.toml",
            "configs/training",
            "configs/retrieval/c1_full.json",
        ]
    )
    with tarfile.open(archive_path, "w:gz", compresslevel=1) as archive:
        archived = set()
        with tarfile.open(fileobj=io.BytesIO(code)) as source:
            for member in source:
                if not member.isfile() or member.name in selected:
                    continue
                stream = source.extractfile(member)
                content = stream.read()
                import hashlib

                selected[member.name] = hashlib.sha256(content).hexdigest()
                archive.addfile(member, io.BytesIO(content))
                archived.add(member.name)
        for rel in sorted(selected):
            path = ROOT / rel
            if path.is_file() and rel not in archived:
                archive.add(path, arcname=rel, recursive=False)
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "code_commit": commit,
        "corpus_manifest_sha256": sha(CORPUS / "manifest.json"),
        "graph_input_hash_count": len(graph_manifest["input_hashes"]),
        "files": {
            archive_path.name: {"sha256": sha(archive_path), "bytes": archive_path.stat().st_size}
        },
        "extracted_sha256": selected,
        "responsible_person": "Trần Phúc Toàn",
    }
    write_json(out / "PRIMARY_MANIFEST.json", manifest)
    print(
        json.dumps(
            {
                "manifest_sha256": sha(out / "PRIMARY_MANIFEST.json"),
                "files": len(selected),
                "bytes": archive_path.stat().st_size,
            }
        )
    )


if __name__ == "__main__":
    main()
