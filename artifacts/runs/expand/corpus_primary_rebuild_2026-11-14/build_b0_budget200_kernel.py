"""Đóng gói đối chứng B0-200, khóa nguồn B0-100 và chỉ overlay hai module sở hữu budget."""

import ast
import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RUN = Path(__file__).resolve().parent
SMOKE = (
    "official-qa:48bb546c50d0cef3e4ef",
    "official-qa:4660ebf67f76101f7492",
    "official-qa:a3e02a0bc3f597407d6b",
)
OVERLAY = (
    "src/labor_law_rag/retrieval/b0_pipeline.py",
    "src/labor_law_rag/retrieval/reranker.py",
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    manifest_path = RUN / "package_v3/PRIMARY_MANIFEST.json"
    manifest = json.loads(manifest_path.read_text())
    manifest_sha = sha(manifest_path)
    preflight = RUN / "preflight_output_v2/out/preflight_receipt.json"
    check = json.loads(preflight.read_text())
    assert check["status"] == "PASSED" and check["package_manifest_sha256"] == manifest_sha
    native = RUN / "q1_v1_output/out/results.jsonl"
    receipt = json.loads(native.with_name("completion_receipt.json").read_text())
    assert receipt["status"] == "FINISHED" and receipt["failed"] == 0
    assert receipt["package_manifest_sha256"] == manifest_sha
    assert sha(native) == receipt["files"]["results.jsonl"]
    records = [json.loads(line) for line in native.open()]
    b0 = {r["query_id"]: r for r in records if r["system"] == "B0"}
    plan = json.loads((RUN / "panel_config.json").read_text())
    assert len(b0) == len(plan["queries"]) == 143
    assert set(b0) == {q["query_id"] for q in plan["queries"]}
    assert all(b0[q["query_id"]]["legal_as_of"] == q["legal_as_of"] for q in plan["queries"])
    reference = RUN / "b0_budget200_reference.json"
    reference.write_text(
        json.dumps(
            {
                "source_results_sha256": sha(native),
                "smoke": {
                    qid: {
                        "retrieval": b0[qid]["retrieval"],
                        "fused_source_ids": [r["source_entity_id"] for r in b0[qid]["fused_top"]],
                    }
                    for qid in SMOKE
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    extras = {
        **{name: ROOT / name for name in OVERLAY},
        str((RUN / "b0_budget200_runner.py").relative_to(ROOT)): RUN / "b0_budget200_runner.py",
        str(reference.relative_to(ROOT)): reference,
    }
    # Helper hợp nhất phải trùng gói native; thay đổi chỉ tại lớp sở hữu budget.
    ranking = "src/labor_law_rag/retrieval/_ranking.py"
    assert sha(ROOT / ranking) == manifest["extracted_sha256"][ranking]
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, path in extras.items():
            archive.add(path, arcname=name, recursive=False)
            if path.suffix == ".py":
                compile(path.read_text(), name, "exec")
    content = buffer.getvalue()
    code = (RUN / "bootstrap.py").read_text()

    def replace(old, new):
        nonlocal code
        assert code.count(old) == 1, old
        code = code.replace(old, new)

    replace("__MANIFEST_SHA256__", manifest_sha)
    replace("__MODE__", "eval")
    replace('"__SYSTEMS_JSON__"', repr(json.dumps(["B0"])))
    replace("__PREFLIGHT_SHA256__", sha(preflight))
    replace('EXTRA_PAYLOAD = ""', f"EXTRA_PAYLOAD = {base64.b64encode(content).decode()!r}")
    replace('EXTRA_SHA256 = ""', f"EXTRA_SHA256 = {hashlib.sha256(content).hexdigest()!r}")
    replace(
        "or target.exists():",
        f"or member.name not in {set(extras)!r} or (target.exists() and member.name not in {set(OVERLAY)!r}):",
    )
    replace(
        'script = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/runtime.py"',
        'script = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/b0_budget200_runner.py"',
    )
    replace(
        '        if script.with_name("evaluate_models.py").is_file():\n'
        '            args = [sys.executable, str(script.with_name("evaluate_models.py"))]\n',
        "",
    )
    compile(code, "kernel.py", "exec")
    assert len(code.encode()) < 1_000_000
    # Kiểm giao diện thực sự có trong payload, không dựa vào working tree sau push.
    with tarfile.open(fileobj=io.BytesIO(content)) as archive:
        tree = ast.parse(archive.extractfile(OVERLAY[0]).read())
        owner = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "B0Pipeline")
        ctor = next(
            n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"
        )
        assert "candidate_budget" in [a.arg for a in ctor.args.kwonlyargs]
        tree = ast.parse(archive.extractfile(OVERLAY[1]).read())
        owner = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "B0Reranker")
        rerank = next(
            n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == "rerank"
        )
        assert "source_budget" in [a.arg for a in rerank.args.kwonlyargs]
    out = RUN / "b0_budget200_kernel_v1"
    out.mkdir(exist_ok=False)
    (out / "kernel.py").write_text(code)
    metadata = json.loads((RUN / "preflight_kernel/kernel-metadata.json").read_text())
    metadata.update(
        id="phctontrn/tlcn-rebuild-b0-b200",
        title="TLCN rebuild B0 budget 200",
        kernel_sources=["phctontrn/tlcn-rebuild-primary-preflight"],
    )
    (out / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2))
    (out / "source_receipt.json").write_text(
        json.dumps(
            {
                "status": "LOCAL_PACKAGE_CHECKED_REMOTE_SMOKE_REQUIRED",
                "package_manifest_sha256": manifest_sha,
                "preflight_sha256": sha(preflight),
                "source_native_results_sha256": sha(native),
                "kernel_sha256": sha(out / "kernel.py"),
                "extra_sha256": hashlib.sha256(content).hexdigest(),
                "extra_files": {name: sha(path) for name, path in extras.items()},
                "candidate_budget": 200,
                "channel_limit": 100,
                "queries": 143,
                "responsible_person": "Trần Phúc Toàn",
            },
            indent=2,
        )
    )
    print(out)


if __name__ == "__main__":
    main()
