#!/usr/bin/env bash
# Dựng gói upload cho VM Colab từ release9 (mã runtime đóng băng) và corpus B0 căn chỉnh theo C1.
# Dùng: build_package.sh <thư mục đích>; in sha của package_manifest.json (đặt vào PACKAGE_MANIFEST_SHA256).
set -euo pipefail
ROOT=/home/sin235/Projects/TLCN
R=$ROOT/tmp/release_work/release9
HERE=$ROOT/artifacts/runs/expand/eval_b0_aligned_2026-11-13
D=$(realpath -m "$1"); P=$D/pkg/project
rm -rf "$D/pkg"
A=data/processed/expand/2026-09-04/b0_c1_aligned_2026-11-14
mkdir -p "$P/runtime/code" "$P/$A/b0_articles" "$P/$A/catalog" "$P/artifacts/runs/expand/b0_c1_aligned_2026-11-14" "$P/eval" "$P/frozen_b0_dense"
cp -r "$R/runtime/code/src" "$P/runtime/code/"
find "$P" -name __pycache__ -prune -exec rm -rf {} +
cp "$ROOT/$A/b0_articles/"* "$P/$A/b0_articles/"
cp "$R/runtime/b0_src/data/processed/expand/2026-09-04/fair_eval_v31_stage3/offline/catalog/expanded.json" "$P/$A/catalog/"
cp "$HERE/queries_143.jsonl" "$P/eval/"
cp "$R"/runtime/b0_index/dense/{embeddings.npy,row_id_to_unit_id.jsonl,dense_manifest.json} "$P/frozen_b0_dense/"
cp "$HERE/run_b0_aligned.py" "$P/"
python3 - "$P" "$R" <<'PY'
import hashlib, json, sys
from pathlib import Path
P, R = Path(sys.argv[1]), Path(sys.argv[2])
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
U = P / "data/processed/expand/2026-09-04/b0_c1_aligned_2026-11-14/b0_articles"
freeze = json.loads((R / "FREEZE.json").read_text())
manifest = {
    "code_lineage_basis": "FREEZE_REPO_COMMIT_PLUS_RUNTIME_CODE_SRC",
    "coverage_filename": "coverage_report.json",
    "expected_git_sha": freeze["repo_commit"],
    "input_sha256": {n: sha(U / n) for n in ("coverage_report.json", "logical_retrieval_units.jsonl", "run.json")},
    "namespace": "expand",
    "run_filename": "run.json",
    "runtime_freeze_sha256": sha(R / "FREEZE.json"),
    "snapshot_cutoff": "2026-09-04",
    "status": "SUCCEEDED",
    "units_filename": "logical_retrieval_units.jsonl",
}
(P / "artifacts/runs/expand/b0_c1_aligned_2026-11-14/input_b0_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
files = {str(p.relative_to(P)): sha(p) for p in sorted(P.rglob("*")) if p.is_file() and p.name != "package_manifest.json"}
(P / "package_manifest.json").write_text(json.dumps({"schema_version": 1, "files": files}, indent=1, sort_keys=True))
print("files", len(files))
print("PACKAGE_MANIFEST_SHA256=" + sha(P / "package_manifest.json"))
PY
(cd "$D/pkg" && tar -czf "$D/b0_aligned_pkg.tar.gz" project)
