"""Đóng gói gọn nhẹ 400 câu dev_b (exact_refs, bm25, 4 dense rankings, gold, gold_equiv) cho 30 kernel CPU Kaggle."""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

REPO = Path("/home/sin235/Projects/TLCN")
sys.path[:0] = [str(REPO / "src"), str(REPO / "scripts/official_v2")]

import score_rankings as sr

from labor_law_rag.official.combined import drop_masked
from labor_law_rag.official.exact_reference import ExactReference

ROOT = REPO / "data/processed/official_v2/2026-11-18_r9"
BASE = REPO / "artifacts/runs/expand"
RUN_DIR = BASE / "rrf_large_grid_2026-12-01"
DS_DIR = RUN_DIR / "dataset"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main() -> None:
    DS_DIR.mkdir(parents=True, exist_ok=True)
    dev_path = ROOT / "datasets/dev_b.jsonl"
    equiv_path = ROOT / "article_equiv.jsonl"
    bm25_path = BASE / "eval_combined_2026-11-23/inputs_r9_v2/bm25_rankings.jsonl.gz"
    dense_paths = {
        "base": BASE / "eval_combined_2026-11-23/output_v2/out/rank/dense_rankings_base.jsonl.gz",
        "aiteamvn": BASE / "eval_q2_2026-11-24/output/out/rank/dense_rankings_aiteamvn.jsonl.gz",
        "mmbert": BASE
        / "eval_q2_2026-11-24/output_mmbert/out/rank/dense_rankings_mmbert_r9_step450.jsonl.gz",
        "p1": BASE / "eval_q2_2026-11-24/output/out/rank/dense_rankings_p1_r9_step360.jsonl.gz",
    }

    dev_rows = load_jsonl(dev_path)
    assert len(dev_rows) == 400
    bm25 = sr.read_rankings(bm25_path)
    dense = {tag: sr.read_rankings(p) for tag, p in dense_paths.items()}
    exact = ExactReference(ROOT)
    neighbors = sr.read_neighbors(ROOT)

    # Mã hóa toàn bộ article_id xuất hiện trong 400 câu thành số nguyên 0..V-1 để gói siêu gọn
    vocab: dict[str, int] = {}

    def enc_list(items: list[str]) -> list[int]:
        out = []
        for a in items:
            idx = vocab.get(a)
            if idx is None:
                idx = len(vocab)
                vocab[a] = idx
            out.append(idx)
        return out

    packed_queries = []
    for r in dev_rows:
        q = r["query_id"]
        mask = r.get("mask", ())
        ex = exact.refs(r["query"], r["query_time"], temporal=True, mask=mask)
        b = drop_masked(bm25[q], mask)
        gold_strict = sorted(set(r["gold"]))
        gold_equiv = [sorted({g} | neighbors.get(g, set())) for g in gold_strict]

        packed_queries.append(
            {
                "q": q,
                "ex": enc_list(ex),
                "bm25": enc_list(b),
                "dense": {tag: enc_list(drop_masked(dense[tag][q], mask)) for tag in dense_paths},
                "gold_strict": enc_list(gold_strict),
                "gold_equiv": [enc_list(grp) for grp in gold_equiv],
            }
        )

    pack = {
        "n_queries": len(packed_queries),
        "vocab_size": len(vocab),
        "tags": list(dense_paths.keys()),
        "queries": packed_queries,
    }
    pack_path = DS_DIR / "dev_b_pack.json.gz"
    with gzip.open(pack_path, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump(pack, f, separators=(",", ":"))

    manifest = {
        "created_date": "2026-12-01",
        "purpose": "Lưới RRF cực lớn (N=240, 29.161 điểm đơn hình x 15 giá trị k = 437.415 cấu hình/hệ) trên dev_b 400 câu",
        "n_queries": len(packed_queries),
        "vocab_size": len(vocab),
        "pack_file": "dev_b_pack.json.gz",
        "pack_sha256": sha256_file(pack_path),
        "pack_bytes": pack_path.stat().st_size,
        "input_sha256": {
            "dev_b.jsonl": sha256_file(dev_path),
            "article_equiv.jsonl": sha256_file(equiv_path),
            "bm25_rankings.jsonl.gz": sha256_file(bm25_path),
            **{f"dense_{tag}": sha256_file(p) for tag, p in dense_paths.items()},
        },
    }
    (DS_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (DS_DIR / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": "tlcn rrf grid devb r9",
                "id": "phctontrn/tlcn-rrf-grid-devb-r9",
                "licenses": [{"name": "other"}],
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(
        f"Đã đóng gói: {pack_path} ({pack_path.stat().st_size / 1e6:.2f} MB), sha256={manifest['pack_sha256'][:16]}"
    )


if __name__ == "__main__":
    main()
