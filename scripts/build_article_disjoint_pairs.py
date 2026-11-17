"""Dựng gói huấn luyện tách theo Điều trên corpus v51: loại khỏi train mọi Điều gold của panel đánh giá.

Đầu vào: file pairs đã dựng trên corpus v51 (`pairs_real_v5.jsonl`), config panel (gold gốc `label_audit` cộng
overlay TEXTUAL/DATE) và các file corpus v51 mà trainer đọc (units, metadata, graph_edges). Đầu ra gồm file pairs
mới (câu train có positive chạm Điều gold bị bỏ, negative chạm Điều gold bị bỏ, dev giữ nguyên), danh sách Điều loại,
receipt, và một gói dữ liệu đúng bố cục mà `runner.py` tìm (FREEZE.json, train/pairs.jsonl, corpus/) để đẩy lên
Kaggle. Không ghi đè đầu vào; file lớn của corpus được hardlink (hoặc chép nếu khác ổ).

Ví dụ:
    python scripts/build_article_disjoint_pairs.py \
        --pairs data/processed/expand/training/rebuild_2026-11-14_v1/v5_extfix/pairs_real_v5.jsonl \
        --config configs/evaluation/panel_unified_143_rebuild_2026-11-14.json \
        --units data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51/logical_units/logical_retrieval_units.jsonl \
        --graph-edges artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer/graph_edges.jsonl \
        --dev-source-qa tmp/ds_qsplit_v3/dev_source_qa.jsonl \
        --dev-pipeline artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/prepare_output_v4/out/dev_pipeline.json \
        --out data/processed/expand/training/train_pairs_2026-11-17_article_disjoint_v51 \
        --package artifacts/runs/expand/train_article_disjoint_v51_2026-11-17/package
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIERS = ("TEXTUAL", "DATE")
DATASET_ID = "phctontrn/tlcn-train-v51-article-disjoint-20261117"


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def pinned(config: dict, name: str) -> Path:
    spec = config["inputs"][name]
    path = ROOT / spec["path"]
    if sha(path) != spec["sha256"]:
        raise SystemExit(f"lệch sha256 so với config panel: {name}")
    return path


def article_key(meta: dict) -> str | None:
    """Cùng luật `score_panel._article_key`: số hiệu văn bản và Điều đầu tiên trên đường cấu trúc."""
    number = (meta.get("document") or {}).get("number")
    path = (meta.get("structure") or {}).get("path", [])
    articles = [p for p in path if p.startswith("ARTICLE:")]
    return f"{number}::article:{articles[0].split(':', 1)[1]}" if number and articles else None


def panel_gold_articles(config: dict) -> tuple[set[str], dict]:
    """Điều gold của panel: gold gốc cộng mọi nhãn overlay TEXTUAL/DATE có trong corpus, không qua cổng hiệu lực
    (loại rộng hơn scorer để không còn Điều nào của panel lọt vào train)."""
    ids = [q["query_id"] for q in config["queries"]]
    audit = {r["query_id"]: r for r in read_jsonl(pinned(config, "label_audit"))}
    original = {g["article_key"] for q in ids for g in audit[q]["gold"]}
    overlay = {r["query_id"]: r["added"] for r in read_jsonl(pinned(config, "gold_overlay"))}
    added = {
        item["article_key"]
        for q in ids
        for item in overlay.get(q, [])
        if item["tier"] in TIERS and item["in_corpus"]
    }
    return original | added, {"original": len(original), "overlay_added": len(added - original)}


def link(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def write_package(args, pairs_out: Path, list_out: Path, metadata: Path) -> dict:
    """Gói Kaggle: bố cục `FREEZE.json` + `train/pairs.jsonl` + `corpus/` để `runner.find_data_root` nhận ra."""
    package = args.package
    package.mkdir(parents=True, exist_ok=False)
    files = {
        "train/pairs.jsonl": pairs_out,
        "corpus/logical_retrieval_units.jsonl": args.units,
        "corpus/metadata.jsonl": metadata,
        "corpus/graph_edges.jsonl": args.graph_edges,
        "dev_source_qa.jsonl": args.dev_source_qa,
        "dev_pipeline.json": args.dev_pipeline,
        "exclude_articles_panel143.json": list_out,
    }
    for rel, src in files.items():
        link(src, package / rel)
    freeze = {
        "schema_version": 1,
        "name": "tlcn-train-v51-article-disjoint",
        "note": "Gói huấn luyện corpus v51, tách theo Điều với panel 143 câu; bố cục giống gói v49 để runner dùng lại.",
        "files": {rel: {"sha256": sha(package / rel)} for rel in files},
        "responsible_person": "Trần Phúc Toàn",
    }
    (package / "FREEZE.json").write_text(
        json.dumps(freeze, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (package / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "id": DATASET_ID,
                "title": "tlcn train v51 article disjoint 20261117",
                "licenses": [{"name": "other"}],
                "isPrivate": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return {"freeze_sha256": sha(package / "FREEZE.json"), "files": freeze["files"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("pairs", "config", "units", "graph-edges", "dev-source-qa", "dev-pipeline"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    excluded, gold_counts = panel_gold_articles(config)
    metadata = pinned(config, "metadata")  # lớp metadata của corpus v51 mà trainer sẽ đọc
    meta_rows = read_jsonl(metadata)
    article_of = {m["unit_id"]: article_key(m) for m in meta_rows}
    missing = sorted(excluded - set(article_of.values()))

    rows = read_jsonl(args.pairs)
    kept, counts = [], Counter()
    lost_all_negatives = 0
    for row in rows:
        if row["split"] == "dev":
            kept.append(row)
            counts[f"dev/{row['origin']}"] += 1
            continue
        if {article_of.get(u) for u in row["positives"]} & excluded:
            counts[f"dropped_query/{row['origin']}"] += 1
            continue
        negatives = [n for n in row["negatives"] if article_of.get(n["unit_id"]) not in excluded]
        counts["dropped_negative_entries"] += len(row["negatives"]) - len(negatives)
        lost_all_negatives += not negatives
        kept.append({**row, "negatives": negatives})
        counts[f"train/{row['origin']}"] += 1

    args.out.mkdir(parents=True, exist_ok=False)
    pairs_out = args.out / f"{args.pairs.stem}_adisj.jsonl"
    with pairs_out.open("w", encoding="utf-8") as stream:
        for row in kept:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    list_out = args.out / "exclude_articles_panel143.json"
    list_out.write_text(
        json.dumps(
            {
                "note": "Điều gold của panel 143 câu (gold gốc + overlay TEXTUAL/DATE). Không được là positive "
                "hay negative của câu train.",
                "panel_config": str(args.config),
                "panel_config_sha256": sha(args.config),
                "article_keys": sorted(excluded),
                "not_in_runtime_corpus": missing,
                "responsible_person": "Trần Phúc Toàn",
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    train_articles = {
        a for r in kept if r["split"] == "train" for u in r["positives"] if (a := article_of.get(u))
    }
    package = write_package(args, pairs_out, list_out, metadata)
    receipt = {
        "source_pairs": str(args.pairs),
        "source_pairs_sha256": sha(args.pairs),
        "output": pairs_out.name,
        "output_sha256": sha(pairs_out),
        "exclude_articles_sha256": sha(list_out),
        "metadata_sha256": sha(metadata),
        "gold_articles": {"total": len(excluded), **gold_counts, "not_in_corpus": missing},
        "counts": dict(sorted(counts.items())),
        "train_queries_without_negatives": lost_all_negatives,
        "train_articles_remaining": len(train_articles),
        "train_articles_overlapping_excluded": len(train_articles & excluded),
        "package": {"path": str(args.package), "dataset": DATASET_ID, **package},
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.out / "build_article_disjoint_pairs.receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in receipt.items() if k != "package"}, ensure_ascii=False, indent=1
        )
    )
    print("package freeze_sha256", package["freeze_sha256"])


if __name__ == "__main__":
    main()
