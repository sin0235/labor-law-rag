"""Dựng gói phát hành chốt duy nhất (corpus C1 v49 + train + eval) cho Kaggle và Hugging Face.

Cấu trúc: corpus/, train/, eval/, README.md (thẻ dữ liệu), FREEZE.json (sha256 từng file, revision code).
Gói chứa gold của bộ đánh giá nên chỉ để private; bản công khai phải bỏ eval/. Mọi file được đối chiếu
checksum trước khi chép; câu eval không được trùng query_id hay văn bản với câu train/dev.
"""

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / "data/processed/expand/training"
EVAL = ROOT / "data/processed/expand/evaluation"
RUNS = ROOT / "artifacts/runs/expand/synthetic_qa_2026-11-01"
FREEZE_DIR = EVAL / "eval_freeze_2026-11-02_v2"
PAIRS = TRAIN / "train_pairs_2026-11-01_v2"
SLUG = "vn-labor-law-rag-c1-v49"
TITLE = "VN Labor Law RAG: C1 v49 corpus, train and eval"
SUBTITLE = "Vietnamese labor-law corpus, temporal validity, hard negatives and eval set"
# set trong eval_set.jsonl -> (thư mục trong gói, file nhãn nguồn); queries.jsonl nằm cạnh file nhãn
EVAL_SETS = {
    "PRIMARY_OFFICIAL_QA": (
        "primary_official_qa",
        EVAL / "official_qa_source_2026-11-01_v1/labels.jsonl",
    ),
    "LEGACY_FAIR_V32": (
        "legacy_fair_v32",
        EVAL / "fair_filtered_source_2026-10-25_v32/source_labels.jsonl",
    ),
    "LEGACY_HOLDOUT_V1": ("legacy_holdout_v1", EVAL / "holdout_2026-10-28_v1/source_labels.jsonl"),
}
# (nguồn trong repo, đường dẫn trong gói); tên cũ ghi vào FREEZE.renamed_from
FILES = [
    (PAIRS / "train_pairs.jsonl", "train/pairs.jsonl"),
    (PAIRS / "train_pairs_dpr.jsonl", "train/pairs_dpr.jsonl"),
    (PAIRS / "receipt.json", "train/receipt.json"),
    (TRAIN / "train_candidates_2026-11-01_v2/candidates.jsonl", "train/inputs/candidates.jsonl"),
    (
        TRAIN / "synthetic_queries_2026-11-01_v2/synthetic_queries.jsonl",
        "train/inputs/queries_synthetic.jsonl",
    ),
    (
        TRAIN / "official_qa_train_inputs_2026-11-01_v2/official_pairs.jsonl",
        "train/inputs/queries_official.jsonl",
    ),
    (
        TRAIN / "official_qa_train_inputs_2026-11-01_v2/manifest.json",
        "train/lineage/official_qa_train_inputs.manifest.json",
    ),
    (RUNS / "seeds/manifest.json", "train/lineage/synthetic_seeds.manifest.json"),
    (
        RUNS / "full_output/out/receipt.json",
        "train/lineage/synthetic_generation_full.receipt.json",
    ),
    (
        RUNS / "ntemp_output/out/receipt.json",
        "train/lineage/synthetic_generation_ntemp.receipt.json",
    ),
    (
        TRAIN / "synthetic_queries_2026-11-01_v1/manifest.json",
        "train/lineage/synthetic_filter_full.manifest.json",
    ),
    (
        TRAIN / "synthetic_queries_ntemp_2026-11-01_v1/manifest.json",
        "train/lineage/synthetic_filter_ntemp.manifest.json",
    ),
    (
        TRAIN / "synthetic_queries_2026-11-01_v2/manifest.json",
        "train/lineage/synthetic_queries.manifest.json",
    ),
    (
        TRAIN / "train_candidates_2026-11-01_v2/manifest.json",
        "train/lineage/train_candidates.manifest.json",
    ),
    (RUNS / "seeds/seeds.jsonl", "train/seeds/seeds.jsonl"),
    (RUNS / "seeds/sample_ids.json", "train/seeds/sample_ids.json"),
    (RUNS / "seeds_ntemp/seeds_ntemp.jsonl", "train/seeds/seeds_ntemp.jsonl"),
    (RUNS / "fnfilter/fnfilter.py", "train/lineage/fnfilter.py"),
    (FREEZE_DIR / "eval_set.jsonl", "eval/panels.jsonl"),
    (FREEZE_DIR / "manifest.json", "eval/manifest.json"),
    (FREEZE_DIR / "mde_proxy.json", "eval/mde_proxy.json"),
]


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def write_jsonl(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in items),
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus-dir", type=Path, required=True, help="thư mục shared_corpus_v49")
    parser.add_argument("--manifest", type=Path, required=True, help="SHARED_MANIFEST.json")
    parser.add_argument("--hf-user", help="tên người dùng HF; bỏ trống nếu chưa chọn")
    parser.add_argument("--kaggle-user", required=True)
    parser.add_argument(
        "--runtime-dir",
        type=Path,
        help="thư mục chứa b0_index/ và c1_index/ đã kiểm checksum; chép vào runtime/",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    for rel, meta in manifest["files"].items():
        if sha(args.corpus_dir / rel) != meta["sha256"]:
            raise ValueError(f"Corpus lệch checksum: {rel}")
    receipt = json.loads((PAIRS / "receipt.json").read_text(encoding="utf-8"))
    for name, digest in receipt["outputs_sha256"].items():
        if sha(PAIRS / name) != digest:
            raise ValueError(f"train_pairs lệch receipt: {name}")
    freeze = json.loads((FREEZE_DIR / "manifest.json").read_text(encoding="utf-8"))
    if sha(FREEZE_DIR / "eval_set.jsonl") != freeze["files_sha256"]["eval_set.jsonl"]:
        raise ValueError("eval_set.jsonl lệch manifest đóng băng")

    panels = rows(FREEZE_DIR / "eval_set.jsonl")
    eval_ids = {x["query_id"] for x in panels}
    eval_items = {}
    for name, (folder, labels_path) in EVAL_SETS.items():
        ids = {x["query_id"] for x in panels if x["set"] == name}
        questions = [q for q in rows(labels_path.parent / "queries.jsonl") if q["query_id"] in ids]
        labels = [x for x in rows(labels_path) if x["query_id"] in ids]
        if len(questions) != len(ids) or len(labels) != len(ids):
            raise ValueError(f"Thiếu câu hoặc nhãn eval của {name}")
        eval_items[folder] = (questions, labels)

    pairs = rows(PAIRS / "train_pairs.jsonl")
    train_ids = {x["query_id"] for x in pairs}
    train_text = {norm(x["query"]) for x in pairs}
    if eval_ids & train_ids:
        raise ValueError("query_id eval nằm trong train/dev")
    clash = [
        q["query_id"]
        for qs, _ in eval_items.values()
        for q in qs
        if norm(q["question"]) in train_text
    ]
    if clash:
        raise ValueError(f"Câu eval trùng văn bản câu train/dev: {clash[:5]}")

    out = args.output_dir
    out.mkdir(parents=True, exist_ok=False)
    copies = [(args.corpus_dir / rel, f"corpus/{rel}") for rel in sorted(manifest["files"])]
    copies.append((args.manifest, "corpus/MANIFEST.json"))
    copies += FILES
    for src, dest in copies:
        (out / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out / dest)
    if args.runtime_dir:
        for src in sorted(p for p in args.runtime_dir.rglob("*") if p.is_file()):
            dest = out / "runtime" / src.relative_to(args.runtime_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
    archive = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD", "src", "pyproject.toml"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(out / "runtime/code", filter="data")
    for folder, (questions, labels) in eval_items.items():
        write_jsonl(out / f"eval/{folder}/queries.jsonl", questions)
        write_jsonl(out / f"eval/{folder}/labels.jsonl", labels)

    card = (ROOT / "docs/DATA_CARD.md").read_text(encoding="utf-8")
    (out / "README.md").write_text(card, encoding="utf-8")
    (out / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": TITLE,
                "subtitle": SUBTITLE,
                "id": f"{args.kaggle_user}/{SLUG}",
                "description": card.split("---\n", 2)[2],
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
                "schema_version": 2,
                "frozen_on": "2026-11-01",
                "name": SLUG,
                "repo_commit": commit,
                "snapshot_cutoff": "2026-09-04",
                "c1_v49": {
                    "units_sha256": "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed",
                    "metadata_sha256": "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b",
                },
                "train_counts": receipt["counts"],
                "eval_counts": freeze["counts"],
                "renamed_from": {
                    dest: str(src.relative_to(ROOT))
                    for src, dest in FILES
                    if src.is_relative_to(ROOT)
                }
                | {"corpus/MANIFEST.json": "SHARED_MANIFEST.json (gói Kaggle cũ)"},
                "excluded": [
                    "protected_articles.json (Điều gold đã nằm trong eval/)",
                    "đáp án tham chiếu của Q&A chính thức",
                    "dữ liệu raw, ALQAC, index dense của C1-PhoBERT và P1 (do Sáng sinh sau khi train)",
                ],
                "contains_eval_gold": True,
                "visibility_at_freeze": "private",
                "public_release_rule": "bỏ eval/ trước khi công khai",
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
