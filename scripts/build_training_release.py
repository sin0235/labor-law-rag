"""Dựng gói phát hành chốt (corpus C1 v49 + train pairs) cho Kaggle và Hugging Face.

Gói chỉ chứa dữ liệu train/corpus: không có query, gold hay danh sách Điều của bộ đánh giá
(protected_articles.json bị loại có chủ đích). Mọi file được đối chiếu checksum trước khi chép và
FREEZE.json ghi lại sha256 của toàn gói.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / "data/processed/expand/training"
RUNS = ROOT / "artifacts/runs/expand/synthetic_qa_2026-11-01"
ACTIVE = "train_pairs_2026-11-01_v2"
SLUG = "vn-labor-law-rag-c1-v49"
TITLE = "VN Labor Law RAG: C1 v49 corpus and train pairs"
SUBTITLE = (
    "Vietnamese labor-law corpus snapshot with temporal validity and hard-negative train pairs"
)
# (nguồn trong repo, đường dẫn trong gói)
FILES = [
    (TRAIN / ACTIVE / name, f"training/{ACTIVE}/{name}")
    for name in ("train_pairs.jsonl", "train_pairs_dpr.jsonl", "receipt.json")
] + [
    (TRAIN / "train_candidates_2026-11-01_v2/candidates.jsonl", "training/inputs/candidates.jsonl"),
    (
        TRAIN / "synthetic_queries_2026-11-01_v2/synthetic_queries.jsonl",
        "training/inputs/synthetic_queries.jsonl",
    ),
    (
        TRAIN / "official_qa_train_inputs_2026-11-01_v2/official_pairs.jsonl",
        "training/inputs/official_pairs.jsonl",
    ),
    (
        TRAIN / "official_qa_train_inputs_2026-11-01_v2/manifest.json",
        "training/lineage/official_qa_train_inputs.manifest.json",
    ),
    (RUNS / "seeds/manifest.json", "training/lineage/synthetic_seeds.manifest.json"),
    (
        RUNS / "full_output/out/receipt.json",
        "training/lineage/synthetic_generation_full.receipt.json",
    ),
    (
        RUNS / "ntemp_output/out/receipt.json",
        "training/lineage/synthetic_generation_ntemp.receipt.json",
    ),
    (
        TRAIN / "synthetic_queries_2026-11-01_v1/manifest.json",
        "training/lineage/synthetic_filter_v1.manifest.json",
    ),
    (
        TRAIN / "synthetic_queries_ntemp_2026-11-01_v1/manifest.json",
        "training/lineage/synthetic_filter_ntemp.manifest.json",
    ),
    (
        TRAIN / "synthetic_queries_2026-11-01_v2/manifest.json",
        "training/lineage/synthetic_queries_v2.manifest.json",
    ),
    (
        TRAIN / "train_candidates_2026-11-01_v2/manifest.json",
        "training/lineage/train_candidates_v2.manifest.json",
    ),
]


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus-dir", type=Path, required=True, help="thư mục shared_corpus_v49")
    parser.add_argument("--manifest", type=Path, required=True, help="SHARED_MANIFEST.json")
    parser.add_argument("--hf-user", help="tên người dùng HF; bỏ trống nếu chưa chọn")
    parser.add_argument("--kaggle-user", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    for rel, meta in manifest["files"].items():
        if sha(args.corpus_dir / rel) != meta["sha256"]:
            raise ValueError(f"Corpus lệch checksum: {rel}")
    receipt = json.loads((TRAIN / ACTIVE / "receipt.json").read_text(encoding="utf-8"))
    for name, digest in receipt["outputs_sha256"].items():
        if sha(TRAIN / ACTIVE / name) != digest:
            raise ValueError(f"train_pairs lệch receipt: {name}")

    out = args.output_dir
    out.mkdir(parents=True, exist_ok=False)
    copies = [(args.corpus_dir / rel, f"corpus/{rel}") for rel in sorted(manifest["files"])]
    copies.append((args.manifest, "corpus/SHARED_MANIFEST.json"))
    copies += FILES
    for src, dest in copies:
        (out / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out / dest)
    (out / "training/CURRENT.json").write_text(
        json.dumps(
            {
                "active": ACTIVE,
                "files": ["train_pairs.jsonl", "train_pairs_dpr.jsonl", "receipt.json"],
                "note": "Bản mới ghi thư mục mới, không ghi đè bản cũ; đổi active khi có bản mới.",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    card = (ROOT / "docs/DATA_CARD.md").read_text(encoding="utf-8")
    (out / "README.md").write_text(card, encoding="utf-8")
    body = card.split("---\n", 2)[2]
    (out / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": TITLE,
                "subtitle": SUBTITLE,
                "id": f"{args.kaggle_user}/{SLUG}",
                "description": body,
                "licenses": [{"name": "other"}],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    files = {
        str(p.relative_to(out)): {"sha256": sha(p), "bytes": p.stat().st_size}
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.name != "dataset-metadata.json"
    }
    (out / "FREEZE.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "frozen_on": "2026-11-01",
                "name": SLUG,
                "repo_commit": commit,
                "snapshot_cutoff": "2026-09-04",
                "c1_v49": {
                    "units_sha256": "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed",
                    "metadata_sha256": "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b",
                },
                "active_training": ACTIVE,
                "counts": receipt["counts"],
                "excluded": [
                    "query, gold, đáp án và manifest của bộ đánh giá",
                    "protected_articles.json (lộ Điều gold)",
                    "dense index, B0 index, dữ liệu raw",
                ],
                "visibility_at_freeze": "private",
                "targets": {
                    "kaggle": f"{args.kaggle_user}/{SLUG}",
                    "huggingface": f"{args.hf_user}/{SLUG}" if args.hf_user else None,
                },
                "responsible_person": "Trần Phúc Toàn",
                "files": files,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"files": len(files), "output": str(out)}))


if __name__ == "__main__":
    main()
