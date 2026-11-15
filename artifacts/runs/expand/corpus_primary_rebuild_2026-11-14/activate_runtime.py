"""Chuyển pointer sau preflight; kiểm consumer hiện có trước khi công bố, giữ rollback."""

import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_release import CORPUS, ROOT, RUN, sha, write_json

sys.path.insert(0, str(ROOT))
from labor_law_rag.corpus.export import verify_corpus
from scripts import kaggle_qa_server as consumer


def main():
    preflight_path = RUN / "preflight_output_v2/out/preflight_receipt.json"
    preflight = json.loads(preflight_path.read_text())
    package = json.loads((RUN / "package_v3/PRIMARY_MANIFEST.json").read_text())
    if preflight["status"] != "PASSED" or preflight["package_manifest_sha256"] != sha(
        RUN / "package_v3/PRIMARY_MANIFEST.json"
    ):
        raise ValueError("Preflight không khớp gói đã khóa")
    for name, digest in preflight["files"].items():
        if sha(preflight_path.parent / name) != digest:
            raise ValueError(f"Output preflight khác checksum: {name}")
    verify_corpus(CORPUS)
    report = ROOT / "artifacts/reports/expand/corpus_primary_rebuild_2026-11-14"
    report.mkdir(parents=True, exist_ok=True)
    snapshot = RUN / "code_snapshot"
    code = subprocess.check_output(
        [
            "git",
            "archive",
            "--format=tar",
            package["code_commit"],
            "src/labor_law_rag",
            "frontend",
            "pyproject.toml",
            "scripts/kaggle_qa_server.py",
            "configs/retrieval/c1_full.json",
        ]
    )
    if not snapshot.exists():
        snapshot.mkdir()
        with tarfile.open(fileobj=io.BytesIO(code)) as archive:
            archive.extractall(snapshot, filter="data")
    code_files = {
        str(p.relative_to(snapshot)): {"sha256": sha(p), "bytes": p.stat().st_size}
        for p in sorted(snapshot.rglob("*"))
        if p.is_file()
    }
    for name, entry in code_files.items():
        if (
            name in package["extracted_sha256"]
            and entry["sha256"] != package["extracted_sha256"][name]
        ):
            raise ValueError(f"Snapshot khác code đã preflight: {name}")
    snapshot_manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "scope": "C1_RETRIEVAL_EVIDENCE_RUNTIME_CODE_SNAPSHOT",
        "code_commit": package["code_commit"],
        "files": code_files,
        "preflight_receipt_sha256": sha(preflight_path),
    }
    write_json(RUN / "code_snapshot_manifest.json", snapshot_manifest)
    c1 = "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1"
    graph = "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer"
    b0 = "artifacts/indexes/expand/rebuild_primary_2026-11-14/b0"
    common = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "corpus_dir": str(CORPUS.relative_to(ROOT)),
        "corpus_manifest_sha256": sha(CORPUS / "manifest.json"),
        "c1_index_dir": c1,
        "graph_dir": graph,
        "b0_index_dir": b0,
        "responsible_person": "Trần Phúc Toàn",
        "preflight_receipt_path": str(preflight_path.relative_to(ROOT)),
        "preflight_receipt_sha256": sha(preflight_path),
        "verification_scope": "RETRIEVAL_AND_EVIDENCE_ONLY",
        "generation_verified": False,
        "web_ui_verified": False,
        "qa_sufficiency": "NOT_CERTIFIED",
        "benchmark_executed": False,
    }
    imported = {
        **common,
        "status": "C1_IMPORTED_CONSUMER_VERIFIED",
        "runtime_activated": False,
        "artifact_files_sha256": {
            str(p.relative_to(ROOT)): sha(p)
            for directory in (ROOT / c1, ROOT / graph, ROOT / b0)
            for p in sorted(directory.rglob("*"))
            if p.is_file()
        },
    }
    verification = {
        **common,
        "status": "C1_RUNTIME_VERIFIED",
        "systems": ["c1"],
        "runtime_activated": True,
        "code_snapshot_manifest_sha256": sha(RUN / "code_snapshot_manifest.json"),
        "verifier_policy_sha256": None,
        "runtime_parameters": {
            "systems": ["c1"],
            "context_token_budget": 4096,
            "max_new_tokens": 896,
            "device": "cuda:1",
            "verifier_device": "cpu",
        },
        "parameter_scope": "Tham số chọn cho consumer; preflight kiểm retrieval/context budget, không kiểm generation hoặc web UI.",
        "preflight_queries": preflight["queries"],
        "graph": preflight["graph"],
    }
    write_json(report / "import_receipt.json", imported)
    write_json(report / "runtime_verification.json", verification)
    content = {
        **common,
        "scope": "OFFLINE_CONTENT_ARTIFACT_SELECTION",
        "status": "C1_IMPORTED_CONSUMER_VERIFIED",
        "runtime_activated": False,
        "receipt_path": str((report / "import_receipt.json").relative_to(ROOT)),
        "receipt_sha256": sha(report / "import_receipt.json"),
        "consumer_verification_receipt_path": str(
            (report / "runtime_verification.json").relative_to(ROOT)
        ),
        "consumer_verification_receipt_sha256": sha(report / "runtime_verification.json"),
    }
    runtime = {
        **common,
        "status": "C1_RUNTIME_VERIFIED",
        "scope": "C1_RUNTIME",
        "systems": ["c1"],
        "runtime_activated": True,
        "code_snapshot": str(snapshot.relative_to(ROOT)),
        "manifest_path": str((RUN / "code_snapshot_manifest.json").relative_to(ROOT)),
        "manifest_sha256": sha(RUN / "code_snapshot_manifest.json"),
        "verification_receipt_path": str((report / "runtime_verification.json").relative_to(ROOT)),
        "verification_receipt_sha256": sha(report / "runtime_verification.json"),
    }
    content_candidate = report / "candidate_content_pointer.json"
    runtime_candidate = report / "candidate_runtime_pointer.json"
    write_json(content_candidate, content)
    write_json(runtime_candidate, runtime)
    consumer.CONTENT_POINTER, consumer.RUNTIME_POINTER = content_candidate, runtime_candidate
    files, selected = consumer.collect_bundle()
    if not selected["runtime_activated"]:
        raise ValueError("Consumer không chọn runtime ứng viên")
    for name, candidate in [
        ("content_indexes_current.json", content_candidate),
        ("runtime_current.json", runtime_candidate),
    ]:
        active = ROOT / "data/manifests/expand" / name
        backup = RUN / "previous_pointers" / name
        if sha(active) not in {sha(backup), sha(candidate)}:
            raise ValueError(f"Pointer đã đổi bởi lượt khác, không ghi đè: {name}")
    for name, candidate in [
        ("content_indexes_current.json", content_candidate),
        ("runtime_current.json", runtime_candidate),
    ]:
        active = ROOT / "data/manifests/expand" / name
        temporary = active.with_name(active.name + ".primary.tmp")
        temporary.write_bytes(candidate.read_bytes())
        os.replace(temporary, active)
    consumer.CONTENT_POINTER = ROOT / "data/manifests/expand/content_indexes_current.json"
    consumer.RUNTIME_POINTER = ROOT / "data/manifests/expand/runtime_current.json"
    _, selected = consumer.collect_bundle()
    if not selected["runtime_activated"]:
        raise ValueError("Consumer không chọn runtime sau chuyển pointer")
    write_json(
        RUN / "activation_receipt.json",
        {
            "status": "C1_RUNTIME_ACTIVATED",
            "namespace": "expand",
            "consumer_file_count": len(files),
            "corpus_dir": common["corpus_dir"],
            "pointers_sha256": {
                name: sha(ROOT / "data/manifests/expand" / name)
                for name in ("content_indexes_current.json", "runtime_current.json")
            },
            "rollback_directory": str((RUN / "previous_pointers").relative_to(ROOT)),
            "verification_scope": common["verification_scope"],
            "generation_verified": False,
            "responsible_person": "Trần Phúc Toàn",
        },
    )
    print(
        json.dumps(
            {
                "status": "C1_RUNTIME_ACTIVATED",
                "files": len(files),
                "corpus_dir": common["corpus_dir"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
