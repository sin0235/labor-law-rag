"""Phân tích gold mất ở tầng nào (dense thô, RRF, graph/pool, rerank) trên panel thống nhất 143 câu.

Chỉ đọc kết quả replay đã có (`dense_top`, `retrieval.pre_rerank` = danh sách sau RRF, `retrieval.post_rerank` = danh sách
sau rerank trên pool gồm cả ứng viên graph); không gọi model. Mọi thứ ở cấp Điều (khóa `article_key`), chưa phân biệt version.

Lưu ý định nghĩa:
- `dense_top` là điểm dense thô trên toàn corpus, KHÔNG qua cổng temporal; kênh dense trong C1 chỉ chạy trên hàng đủ điều
  kiện. Vì vậy hạng dense thô chỉ để biết dense có "nhìn thấy" Điều gold, không phải hạng thật trong RRF.
- `pre_rerank` là danh sách RRF (tối đa 100 ứng viên); Điều chỉ có trong `post_rerank` mà không có trong `pre_rerank` là do
  graph thêm vào pool.
- Với mỗi cặp (câu, Điều gold) không vào top 10 cuối, nhóm loại trừ nhau: không vào pool; RRF xếp <=10 nhưng rerank hạ;
  RRF xếp 11..100 và rerank không nâng đủ; chỉ do graph thêm và rerank xếp >10.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_replay as sr  # noqa: E402

TOP = 10
SYSTEMS = {
    "C1": (
        ("replay_pub/output_new/out/results.jsonl", "replay_a29/output_new/out/results.jsonl"),
        "C1",
    ),
    "P1": (
        ("replay_pub/output_new/out/results.jsonl", "replay_a29/output_new/out/results.jsonl"),
        "P1",
    ),
    "C1-AITeamVN": (("q2_pub/aiteamvn/output/out/results.jsonl",), "C1-AITeamVN"),
}
BASE = Path(sr.ROOT) / "artifacts/runs/expand/eval_luna_2026-11-09"
GROUPS = (
    "TRUNG_FINAL",
    "KHONG_VAO_POOL_DENSE_THAY",
    "KHONG_VAO_POOL_DENSE_KHONG_THAY",
    "RRF_TOP10_RERANK_HA",
    "RRF_11_100_RERANK_KHONG_NANG_DU",
    "CHI_GRAPH_THEM_RERANK_XEP_THAP",
)


def first_rank(articles):
    """Hạng (từ 1) đầu tiên của mỗi Điều trong danh sách đã bỏ lặp và bỏ None."""
    out = {}
    for i, key in enumerate(sr.ranked(articles), 1):
        if key is not None and key not in out:
            out[key] = i
    return out


def load(paths, system):
    rows = {}
    for path in paths:
        for line in (BASE / path).open(encoding="utf-8"):
            row = json.loads(line)
            if row["system"] == system:
                if row["query_id"] in rows:
                    raise ValueError(f"Trùng lượt: {system}/{row['query_id']}")
                rows[row["query_id"]] = row
    return rows


def classify(rank_dense, rank_rrf, rank_final):
    if rank_final is not None and rank_final <= TOP:
        return "TRUNG_FINAL"
    if rank_final is None and rank_rrf is None:
        return "KHONG_VAO_POOL_DENSE_THAY" if rank_dense else "KHONG_VAO_POOL_DENSE_KHONG_THAY"
    if rank_rrf is None:
        return "CHI_GRAPH_THEM_RERANK_XEP_THAP"
    if rank_rrf <= TOP:
        return "RRF_TOP10_RERANK_HA"
    return "RRF_11_100_RERANK_KHONG_NANG_DU"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    meta = sr.rows(sr.METADATA)
    sr.UNIT_ARTICLE.update({r["unit_id"]: sr._article_key(r) for r in meta})
    audit = {r["query_id"]: r for r in map(json.loads, sr.AUDIT.open(encoding="utf-8"))}
    gold = {q: {g["article_key"] for g in a["gold"]} for q, a in audit.items()}
    data = {name: load(*spec) for name, spec in SYSTEMS.items()}
    ids = sorted(set.intersection(*(set(d) for d in data.values())))
    report = {"status": "PRELIMINARY_UNFROZEN_SCORER", "queries": len(ids), "systems": {}}
    per_query = {}
    for name, rows in data.items():
        pairs, qgroups = Counter(), Counter()
        dense_seen = dense_top10 = rrf_hit10 = final_hit10 = total = 0
        rescue = demote = 0
        lost_queries = []
        for q in ids:
            row = rows[q]
            if row["run_status"] != "COMPLETED":
                raise ValueError(f"RUN_FAILURE không được bỏ: {name}/{q}")
            dense = first_rank(sr.listing(row, sr.DENSE))
            rrf = first_rank(row["retrieval"]["pre_rerank"])
            final = first_rank(row["retrieval"]["post_rerank"])
            seen_dense_not_final = []
            for g in sorted(gold[q]):
                group = classify(dense.get(g), rrf.get(g), final.get(g))
                pairs[group] += 1
                total += 1
                dense_seen += g in dense
                dense_top10 += dense.get(g, 999) <= TOP
                rrf_hit10 += rrf.get(g, 999) <= TOP
                final_hit10 += final.get(g, 999) <= TOP
                if g in rrf and rrf[g] > TOP and final.get(g, 999) <= TOP:
                    rescue += 1
                if g in rrf and rrf[g] <= TOP and final.get(g, 999) > TOP:
                    demote += 1
                if g in dense and final.get(g, 999) > TOP:
                    seen_dense_not_final.append(g)
                per_query.setdefault(q, {})[f"{name}|{g}"] = {
                    "dense_raw": dense.get(g),
                    "rrf": rrf.get(g),
                    "final": final.get(g),
                    "nhom": group,
                }
            hit = {g for g in gold[q] if final.get(g, 999) <= TOP}
            if not hit and any(g in dense for g in gold[q]):
                qgroups["QUERY_DENSE_THAY_NHUNG_KHONG_GOLD_NAO_TRONG_TOP10"] += 1
                lost_queries.append(q)
        report["systems"][name] = {
            "cap_Dieu_gold": total,
            "nhom_cap_Dieu_gold": {g: pairs[g] for g in GROUPS},
            "dense_thay_top100": dense_seen,
            "dense_top10": dense_top10,
            "rrf_top10": rrf_hit10,
            "final_top10": final_hit10,
            "rerank_nang_vao_top10": rescue,
            "rerank_ha_khoi_top10": demote,
            "query_dense_thay_nhung_khong_gold_nao_trong_top10": qgroups[
                "QUERY_DENSE_THAY_NHUNG_KHONG_GOLD_NAO_TRONG_TOP10"
            ],
            "query_ids_dense_thay_nhung_mat": lost_queries,
        }
    report["per_pair"] = per_query
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Panel: {len(ids)} câu; đơn vị là cặp (câu, Điều gold)")
    for name, s in report["systems"].items():
        print(
            f"\n{name}: {s['cap_Dieu_gold']} cặp; dense thấy top100={s['dense_thay_top100']}, dense top10={s['dense_top10']}, "
            f"RRF top10={s['rrf_top10']}, final top10={s['final_top10']}; rerank nâng={s['rerank_nang_vao_top10']}, "
            f"rerank hạ={s['rerank_ha_khoi_top10']}"
        )
        for g in GROUPS:
            print(f"  {g:36s} {s['nhom_cap_Dieu_gold'][g]}")
        print(
            f"  câu dense thấy gold nhưng không gold nào trong top10 cuối: "
            f"{s['query_dense_thay_nhung_khong_gold_nao_trong_top10']}"
        )


if __name__ == "__main__":
    main()
