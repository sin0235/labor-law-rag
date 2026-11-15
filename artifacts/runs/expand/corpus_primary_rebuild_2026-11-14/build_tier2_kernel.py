"""Đóng gói kernel Tier 2 GPU cho Kaggle (`luphuc`) từ output Tier 1 đã khóa."""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path

ROOT = Path("/home/sin235/Projects/TLCN")
TASK = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14"
INDEX_META = (
    ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1/metadata/metadata.jsonl"
)

MANIFEST_SHA256 = "6db5bd8e8ca7f629ef1fbb630ed944a5731d6a00af355bcf076c34485f21508a"
AITEAMVN_INDEX_TAR_SHA256 = "2423ff3be73039c305c48aef86d247b61bdd8d2f8492eae0c2355e4638af3ef6"

OVERLAY_REPO_FILES = (
    "src/labor_law_rag/retrieval/graph.py",
    "src/labor_law_rag/retrieval/evidence.py",
    "src/labor_law_rag/retrieval/c1_evidence.py",
    "src/labor_law_rag/retrieval/c1_pipeline.py",
    "src/labor_law_rag/retrieval/reranker.py",
    "configs/retrieval/c1_full.json",
    "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/tier2_rerank_runner.py",
)


def sha256_file(path: Path) -> str:
    """Tính SHA256 tệp."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build_compact_tasks(work_dir: Path) -> bytes:
    """Nén `rerank_tasks.jsonl` sang bảng `row_id` gọn và kiểm chứng roundtrip 100%."""
    uid_to_row: dict[str, int] = {}
    row_to_uid: dict[int, str] = {}
    with INDEX_META.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            uid_to_row[row["unit_id"]] = int(row["row_id"])
            row_to_uid[int(row["row_id"])] = row["unit_id"]

    tasks_path = work_dir / "rerank_tasks.jsonl"
    original_lines = [
        line for line in tasks_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    compact_items = []
    rebuilt_lines = []
    for line in original_lines:
        item = json.loads(line)
        rids = [uid_to_row[uid] for uid in item["unit_ids"]]
        compact_items.append(
            {"query_id": item["query_id"], "question": item["question"], "row_ids": rids}
        )
        rebuilt_record = {
            "query_id": item["query_id"],
            "question": item["question"],
            "unit_ids": sorted(row_to_uid[rid] for rid in rids),
        }
        rebuilt_lines.append(json.dumps(rebuilt_record, ensure_ascii=False) + "\n")

    expected_sha = sha256_file(tasks_path)
    rebuilt_sha = hashlib.sha256("".join(rebuilt_lines).encode("utf-8")).hexdigest()
    if rebuilt_sha != expected_sha:
        raise ValueError(f"Roundtrip SHA256 rerank_tasks thất bại: {rebuilt_sha} != {expected_sha}")

    compact_bytes = gzip.compress(
        json.dumps(
            {"expected_rerank_tasks_sha256": expected_sha, "tasks": compact_items},
            ensure_ascii=False,
        ).encode("utf-8"),
        compresslevel=9,
    )
    return compact_bytes


KERNEL_TEMPLATE = '''"""Giải nén gói v51 + overlay code/task replay, sau đó chạy GPU B0Reranker (Tier 2)."""

import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

MANIFEST_SHA256 = __MANIFEST_SHA256__
AITEAMVN_INDEX_TAR_SHA256 = __AITEAMVN_INDEX_TAR_SHA256__
EXTRA_PAYLOAD = __EXTRA_PAYLOAD__
EXTRA_SHA256 = __EXTRA_SHA256__
ALLOWED_OVERLAY = set(__ALLOWED_OVERLAY__)
ROOT = Path("/home/sin235/Projects/TLCN")
OUT = Path("/kaggle/working/out")


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    hits = list(Path("/kaggle/input").rglob("PRIMARY_MANIFEST.json"))
    matches = [p for p in hits if sha(p) == MANIFEST_SHA256]
    if len(matches) != 1:
        raise ValueError(f"Cần đúng một manifest đã khóa, thấy {len(matches)}")
    package = matches[0].parent
    manifest = json.loads(matches[0].read_text())
    if ROOT.exists() and any(ROOT.iterdir()):
        raise ValueError("Thư mục project không trống")
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, entry in manifest["files"].items():
        if sha(package / name) != entry["sha256"]:
            raise ValueError(f"Gói sai checksum: {name}")
        with tarfile.open(package / name) as archive:
            for member in archive.getmembers():
                if not member.isfile() and not member.isdir():
                    raise ValueError("Không cho phép link trong archive")
                target = (ROOT / member.name).resolve()
                if not target.is_relative_to(ROOT):
                    raise ValueError(f"Đường dẫn ngoài project: {member.name}")
            archive.extractall(ROOT, filter="data")
    for name, digest in manifest["extracted_sha256"].items():
        if sha(ROOT / name) != digest:
            raise ValueError(f"File sau giải nén sai checksum: {name}")

    # Nạp index C1-AITeamVN từ output kernel đã hoàn tất để kiểm chéo 3/3 SMOKE.
    tar_hits = [
        p
        for p in Path("/kaggle/input").rglob("C1-AITeamVN_index.tar.gz")
        if sha(p) == AITEAMVN_INDEX_TAR_SHA256
    ]
    if len(tar_hits) != 1:
        raise ValueError(f"Cần đúng một C1-AITeamVN_index.tar.gz khớp SHA256, thấy {len(tar_hits)}")
    with tarfile.open(tar_hits[0]) as archive:
        for member in archive.getmembers():
            target = (ROOT / member.name).resolve()
            if not target.is_relative_to(ROOT):
                raise ValueError(f"Archive AITeamVN vượt khỏi project: {member.name}")
        archive.extractall(ROOT, filter="data")

    content = base64.b64decode(EXTRA_PAYLOAD)
    if hashlib.sha256(content).hexdigest() != EXTRA_SHA256:
        raise ValueError("Payload bổ sung sai checksum")
    with tarfile.open(fileobj=io.BytesIO(content)) as archive:
        for member in archive.getmembers():
            if not member.isfile() or member.name not in ALLOWED_OVERLAY:
                raise ValueError(f"File overlay ngoài danh sách cho phép: {member.name}")
            target = (ROOT / member.name).resolve()
            if not target.is_relative_to(ROOT):
                raise ValueError(f"Overlay vượt project: {member.name}")
        archive.extractall(ROOT, filter="data")

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "numpy==2.0.2",
            "bm25s==0.3.11",
            "sentence-transformers==5.7.0",
            "transformers==4.51.3",
            "huggingface-hub==0.30.2",
        ],
        check=True,
    )
    env = {
        **os.environ,
        "PRIMARY_MANIFEST_SHA256": MANIFEST_SHA256,
        "PRIMARY_EXTRA_SHA256": EXTRA_SHA256,
        "USE_TF": "0",
        "USE_FLAX": "0",
        "TOKENIZERS_PARALLELISM": "false",
        "XLA_PYTHON_CLIENT_PREALLOCATE": "false",
    }
    runner = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/tier2_rerank_runner.py"
    subprocess.run([sys.executable, str(runner)], check=True, env=env)


if __name__ == "__main__":
    main()
'''


def main() -> None:
    parser = argparse.ArgumentParser(description="Đóng gói thư mục push kernel Kaggle Tier 2.")
    parser.add_argument("--work-dir", default=str(TASK / "replay_2026-11-15"))
    parser.add_argument("--out-dir", default=str(TASK / "tier2_kernel_v1"))
    parser.add_argument("--kernel-id", default="luphuc/tlcn-rebuild-post-rrf-rerank")
    parser.add_argument("--title", default="tlcn rebuild post rrf rerank")
    args = parser.parse_args()

    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    compact_bytes = build_compact_tasks(work_dir)
    smoke_path = work_dir / "smoke_parity_expected.json"
    compact_rel = "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/replay_2026-11-15/rerank_tasks_compact.json.gz"
    smoke_rel = "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/replay_2026-11-15/smoke_parity_expected.json"

    allowed = [*OVERLAY_REPO_FILES, compact_rel, smoke_rel]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for rel in OVERLAY_REPO_FILES:
            archive.add(ROOT / rel, arcname=rel)
        archive.add(smoke_path, arcname=smoke_rel)
        info = tarfile.TarInfo(compact_rel)
        info.size = len(compact_bytes)
        archive.addfile(info, io.BytesIO(compact_bytes))

    tar_bytes = buf.getvalue()
    extra_sha = hashlib.sha256(tar_bytes).hexdigest()
    extra_b64 = base64.b64encode(tar_bytes).decode("ascii")

    kernel_code = (
        KERNEL_TEMPLATE.replace("__MANIFEST_SHA256__", repr(MANIFEST_SHA256))
        .replace("__AITEAMVN_INDEX_TAR_SHA256__", repr(AITEAMVN_INDEX_TAR_SHA256))
        .replace("__EXTRA_PAYLOAD__", repr(extra_b64))
        .replace("__EXTRA_SHA256__", repr(extra_sha))
        .replace("__ALLOWED_OVERLAY__", repr(allowed))
    )
    (out_dir / "kernel.py").write_text(kernel_code, encoding="utf-8")

    meta = {
        "id": args.kernel_id,
        "title": args.title,
        "code_file": "kernel.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": ["phctontrn/tlcn-rebuild-20261114-pkg"],
        "kernel_sources": ["luphuc/tlcn-rebuild-q2-aiteamvn"],
        "competition_sources": [],
        "model_sources": [],
    }
    (out_dir / "kernel-metadata.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": "PACKAGED",
                "out_dir": str(out_dir),
                "kernel_py_bytes": len(kernel_code.encode("utf-8")),
                "extra_tar_gz_bytes": len(tar_bytes),
                "compact_tasks_bytes": len(compact_bytes),
                "extra_sha256": extra_sha,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
