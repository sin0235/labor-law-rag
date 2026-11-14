"""Phân tích bổ sung cho thang ablation Q1 từ output đã có (không chạy model, không gọi mạng).

1. Thứ tự đảo: áp temporal gate SAU truy xuất lên danh sách của B0_ALIGNED và C1-SEED-NOGATE (bỏ Điều không qua cổng
   `temporal_validity` tại mốc chấm rồi chấm lại). Cho biết tác dụng của gate khi đặt trên đơn vị B0, không chỉ trên đơn vị C1.
   Đây là lọc hậu kiểm trên top-100 đã truy xuất, không giống gate trước truy xuất của C1 (gate trước giải phóng chỗ trong pool).
2. Chẩn đoán recall@100: số Điều khác nhau và số vị trí không có Điều trong danh sách trước rerank của từng hệ.
Mọi số dùng cùng gold (gốc + overlay TEXTUAL và DATE), cùng mốc chấm và cùng hàm chấm của score_replay.py.
Chạy: python3 -I analyze_ladder.py --out <json>
"""

import argparse
import importlib.util
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RUNS = ROOT / "artifacts/runs/expand"
SCORER = RUNS / "eval_luna_2026-11-09/replay_pub/score_replay.py"
RESULTS = {
    "C1@pub": [
        RUNS / "eval_luna_2026-11-09/replay_a29/output_new/out/results.jsonl",
        RUNS / "eval_luna_2026-11-09/replay_pub/output_new/out/results.jsonl",
    ],
    "B0_ALIGNED@pub": [RUNS / "eval_b0_aligned_2026-11-13/output/out/results.jsonl"],
    "C1-SEED-NOGATE@pub": [RUNS / "eval_seed_ablation_2026-11-14/output2/out/results.jsonl"],
    "C1-SEED-GATE@pub": [RUNS / "eval_seed_ablation_2026-11-14/output2/out/results.jsonl"],
}
OVERLAY = (
    ROOT / "data/processed/expand/evaluation/label_rebinding_2026-11-11_v1/rebound_labels.jsonl"
)
TIERS = ("TEXTUAL", "DATE")
ALIGNED_SYSTEM = {
    "C1@pub": "C1",
    "B0_ALIGNED@pub": "B0_ALIGNED",
    "C1-SEED-NOGATE@pub": "C1-SEED-NOGATE",
    "C1-SEED-GATE@pub": "C1-SEED-GATE",
}


def load_scorer():
    spec = importlib.util.spec_from_file_location("score_replay", SCORER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["score_replay"] = module
    spec.loader.exec_module(module)
    return module


def read_results():
    done = {}
    for name, paths in RESULTS.items():
        for path in paths:
            for line in path.open(encoding="utf-8"):
                row = json.loads(line)
                if row["system"] == ALIGNED_SYSTEM[name] and row["run_status"] == "COMPLETED":
                    done.setdefault(name, {})[row["query_id"]] = row
    return done


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sr = load_scorer()
    versions = sr.versions_by_article(sr.rows(sr.METADATA))
    valid_at = sr.verified_articles(sr.rows(sr.METADATA), sr.rows(sr.UNITS), sr.SNAPSHOT)
    audit = {r["query_id"]: r for r in map(json.loads, sr.AUDIT.open())}
    selection = {r["query_id"]: r for r in json.loads(sr.SELECTION.read_text())["queries"]}
    done = read_results()
    a_ids = sorted(q for q, r in selection.items() if r["current_detail"] == "CURRENT_VERIFIED")
    b_ids = sorted(q for q, a in audit.items() if a["frame_v3"] == "REPLAY_AT_PUBLICATION")
    all_ids = sorted(a_ids + b_ids)
    day = {q: sr.plan_date(done["C1@pub"].get(q)) or audit[q]["publication_date"] for q in all_ids}
    gold = {q: {g["article_key"] for g in audit[q]["gold"]} for q in all_ids}
    ids = [q for q in all_ids if all(k in valid_at(day[q]) for k in gold[q])]
    extra = {r["query_id"]: r["added"] for r in map(json.loads, OVERLAY.open())}
    for q in ids:
        for item in extra.get(q, []):
            if (
                item["tier"] in TIERS
                and item["in_corpus"]
                and item["article_key"] in valid_at(day[q])
            ):
                gold[q] = gold[q] | {item["article_key"]}
    if len(ids) != 143 or sum(len(gold[q]) for q in ids) != 325:
        raise ValueError(
            f"panel hoặc gold không như đã khóa: {len(ids)} câu, {sum(len(gold[q]) for q in ids)} cặp"
        )
    missing = {s: [q for q in ids if q not in rows] for s, rows in done.items()}
    if any(missing.values()):
        raise ValueError(f"thiếu lượt: { {s: len(m) for s, m in missing.items() if m} }")

    def listing(system, stage, gated):
        out = {}
        for q in ids:
            keys = done[system][q]["retrieval"][stage]
            if gated:
                valid = valid_at(day[q])
                keys = [k for k in keys if k in valid]
            out[q] = sr.score(keys, gold[q], day[q], valid_at(day[q]), versions)
        return out

    metrics = ("recall10", "recall100", "mrr10", "complete50")
    systems, per = {}, {}
    plan = [(s, False) for s in done] + [("B0_ALIGNED@pub", True), ("C1-SEED-NOGATE@pub", True)]
    for system, gated in plan:
        label = system + ("+gate_posthoc" if gated else "")
        for stage in sr.STAGES:
            scored = listing(system, stage, gated)
            per[(label, stage)] = scored
            systems[f"{label}/{stage}"] = {
                m: round(statistics.fmean(v[m] for v in scored.values()), 4)
                for m in (*metrics, "temporal_invalid10")
            }
    mapping = {q: q for q in ids}
    pairs = [
        ("B0_ALIGNED@pub+gate_posthoc", "B0_ALIGNED@pub"),
        ("C1@pub", "B0_ALIGNED@pub+gate_posthoc"),
        ("C1@pub", "C1-SEED-NOGATE@pub+gate_posthoc"),
        ("C1-SEED-NOGATE@pub+gate_posthoc", "C1-SEED-NOGATE@pub"),
        ("C1-SEED-NOGATE@pub+gate_posthoc", "B0_ALIGNED@pub+gate_posthoc"),
    ]
    paired = {}
    for a, b in pairs:
        for stage in sr.STAGES:
            for metric in metrics:
                paired[f"{a} - {b}/{stage}/{metric}"] = sr.bootstrap(
                    per[(a, stage)], per[(b, stage)], metric, mapping
                )
    diagnostics = {}
    for system in ("B0_ALIGNED@pub", "C1-SEED-NOGATE@pub", "C1-SEED-GATE@pub", "C1@pub"):
        raw, distinct, empty = [], [], []
        for q in ids:
            keys = done[system][q]["retrieval"]["pre_rerank"]
            raw.append(len(keys))
            distinct.append(len({k for k in keys if k is not None}))
            empty.append(sum(k is None for k in keys))
        diagnostics[system] = {
            "mean_candidates": round(statistics.fmean(raw), 2),
            "mean_distinct_articles": round(statistics.fmean(distinct), 2),
            "mean_slots_without_article": round(statistics.fmean(empty), 2),
        }
    report = {
        "status": "PRELIMINARY_UNFROZEN_SCORER",
        "queries": len(ids),
        "gold_pairs": sum(len(gold[q]) for q in ids),
        "systems": systems,
        "paired_query_ci": paired,
        "pre_rerank_diagnostics": diagnostics,
        "note": "gate_posthoc là lọc hậu kiểm top-100 đã truy xuất, không phải gate trước truy xuất của C1",
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(
        json.dumps({"systems": systems, "diagnostics": diagnostics}, ensure_ascii=False, indent=1)
    )
    for key, value in paired.items():
        if key.endswith(("/pre_rerank/recall10", "/post_rerank/recall10")):
            print(key, value["mean"], value["ci95_cluster"], value["wins"], value["losses"])


if __name__ == "__main__":
    main()
