"""Chấm test gộp từ xếp hạng đã tính sẵn (23/11/2026): Recall@k cấp Điều, mask, credited, tầng, khoảng tin cậy, so sánh ghép cặp.

Đọc `bm25_rankings.jsonl.gz` (`prepare_combined.py`) và `dense_rankings_<tag>.jsonl.gz` (`rank_dense.py`), áp mask và gold của
từng tập (`datasets/<tập>.jsonl`), tính đúng như `eval_retrieval.py` (cùng hàm `official.combined`). Hệ: `bm25`, mỗi `<tag>` dense và
`<tag>+bm25` (RRF). Chạy CPU, vài giây, nên có thể chấm lại bất kỳ lúc nào hoặc thêm cặp so sánh mới.

  PYTHONPATH=src python scripts/official_v2/score_rankings.py --root data/processed/official_v2/2026-11-18_r9 \
      --bm25 inputs/bm25_rankings.jsonl.gz --dense p1_r8=out/dense_rankings_p1_r8.jsonl.gz base=out/dense_rankings_base.jsonl.gz \
      --untrained base --pair p1_r8:base --out results/

Hai chốt chặn (23/11/2026). (1) Model dense mặc định coi là đã fine-tune trên Q&A: chấm `eval_full` (có câu train, trường
`in_train`) cần khai `--untrained <tag>` cho từng model không huấn luyện; model khác chỉ chấm `dev_b`/`test_b`. (2) Cạnh mỗi tệp
xếp hạng phải có meta (`bm25_meta.json`, `meta_<tag>.json`): cùng dấu vân tay tập unit và cùng `filter_validity`, nếu không dừng.
"""

import argparse
import collections
import gzip
import json
from pathlib import Path

from labor_law_rag.official.combined import (
    KS,
    drop_masked,
    fine_tuned_on_full,
    hybrid,
    paired_diff,
    score_ranking,
    summarize,
)


def read_rankings(path: Path) -> dict[str, list[str]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return {r["query_id"]: r["articles"] for r in map(json.loads, handle)}


def check_meta(bm25_path: Path | None, dense_paths: dict[str, Path]) -> None:
    """BM25 và mọi dense phải xếp hạng trên cùng tập unit và cùng chế độ lọc hiệu lực; thiếu meta thì dừng."""
    metas = {}
    if bm25_path is not None:
        metas["bm25"] = bm25_path.with_name("bm25_meta.json")
    for tag, path in dense_paths.items():
        metas[tag] = path.with_name(f"meta_{tag}.json")
    loaded = {}
    for tag, path in metas.items():
        if not path.is_file():
            raise SystemExit(f"thiếu meta {path} cho {tag}")
        loaded[tag] = json.loads(path.read_text(encoding="utf-8"))
    for key in ("unit_set_sha256", "filter_validity"):
        values = {tag: m.get(key) for tag, m in loaded.items()}
        if None in values.values() or len(set(map(str, values.values()))) > 1:
            raise SystemExit(f"meta không khớp hoặc thiếu {key}: {values}")


def read_neighbors(root: Path) -> dict[str, set[str]]:
    neighbors: dict[str, set[str]] = collections.defaultdict(set)
    path = root / "article_equiv.jsonl"
    if path.exists():
        for line in path.open(encoding="utf-8"):
            pair = json.loads(line)
            neighbors[pair["a"]].add(pair["b"])
            neighbors[pair["b"]].add(pair["a"])
    return neighbors


def score_set(rows, bm25, dense, neighbors):
    """Giá trị theo câu cho mọi hệ; trả (agg theo khóa, agg theo tầng, danh sách từng câu)."""
    agg = collections.defaultdict(list)
    strata = collections.defaultdict(lambda: collections.defaultdict(list))
    per_query = []
    for r in rows:
        gold, mask = set(r["gold"]), r.get("mask", ())
        runs = {}
        if bm25 is not None:
            runs["bm25"] = drop_masked(bm25[r["query_id"]], mask)
        for tag, ranking in dense.items():
            runs[tag] = drop_masked(ranking[r["query_id"]], mask)
            if bm25 is not None:
                runs[f"{tag}+bm25"] = hybrid(runs["bm25"], runs[tag])
        values = {}
        for label, ranked in runs.items():
            for key, v in score_ranking(ranked, gold, neighbors).items():
                values[f"{label} {key}"] = v
        for key, v in values.items():
            agg[key].append(v)
            if r.get("stratum"):
                strata[r["stratum"]][key].append(v)
        per_query.append({"query_id": r["query_id"], "stratum": r.get("stratum"), "values": values})
    return agg, strata, per_query


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--bm25", type=Path)
    parser.add_argument("--dense", nargs="*", default=[], help="tag=đường_dẫn dense_rankings")
    parser.add_argument("--sets", nargs="+", default=["dev_b", "test_b", "eval_full"])
    parser.add_argument(
        "--untrained",
        nargs="*",
        default=[],
        help="tag không huấn luyện trên Q&A (được chấm eval_full); tag khác bị chặn ở eval_full",
    )
    parser.add_argument("--pair", nargs="*", default=[], help="A:B so sánh ghép cặp (tên hệ)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    dense_paths = {}
    for entry in args.dense:
        tag, _, path = entry.partition("=")
        dense_paths[tag] = Path(path)
    unknown = set(args.untrained) - set(dense_paths)
    if unknown:
        raise SystemExit(f"--untrained có tag không có trong --dense: {sorted(unknown)}")
    blocked = fine_tuned_on_full(args.sets, dense_paths, args.untrained)
    if blocked:
        raise SystemExit(
            f"eval_full có câu train (in_train): {blocked} chưa khai --untrained; chấm các model này chỉ trên dev_b/test_b"
        )
    check_meta(args.bm25, dense_paths)
    args.out.mkdir(parents=True, exist_ok=True)
    bm25 = read_rankings(args.bm25) if args.bm25 else None
    dense = {tag: read_rankings(path) for tag, path in dense_paths.items()}
    neighbors = read_neighbors(args.root)
    results = {}
    for name in args.sets:
        rows = [
            json.loads(l) for l in (args.root / "datasets" / f"{name}.jsonl").open(encoding="utf-8")
        ]
        agg, strata, per_query = score_set(rows, bm25, dense, neighbors)
        out = {"n": len(rows), "overall": summarize(agg), "strata": {}, "pairs": {}}
        for stratum, items in sorted(strata.items()):
            out["strata"][stratum] = {"n": len(next(iter(items.values()))), **summarize(items)}
        for pair in args.pair:
            a, _, b = pair.partition(":")
            out["pairs"][pair] = {
                key: paired_diff(agg[f"{a} {key}"], agg[f"{b} {key}"])
                for key in (f"R@{k}{s}" for k in KS for s in ("", " credited"))
            }
        results[name] = out
        with (args.out / f"per_query_{name}.jsonl").open("w", encoding="utf-8") as sink:
            for row in per_query:
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"== {name} n={len(rows)}")
        for key, s in out["overall"].items():
            print(f"   {key}: {s['mean']:.3f} [{s['lo']:.3f}; {s['hi']:.3f}]")
        for pair, items in out["pairs"].items():
            for key, s in items.items():
                print(f"   ({pair}) {key}: {s['diff']:+.3f} [{s['lo']:+.3f}; {s['hi']:+.3f}]")
    (args.out / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), "utf-8"
    )


if __name__ == "__main__":
    main()
