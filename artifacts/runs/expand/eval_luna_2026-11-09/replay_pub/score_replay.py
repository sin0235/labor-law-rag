"""Chấm đa panel theo một chuẩn thống nhất (bản 2, sửa theo rà soát nhãn và cách chấm ngày 09/11/2026).

Chuẩn chấm:
- Mốc chấm t_q của mỗi câu là `query_plan.legal_as_of` mà lượt C1-họ thực sự dùng (không phải giả định). Mọi hệ thống
  của cùng câu, kể cả B0, được chấm cùng t_q để ghép cặp. Chưa có lượt replay thì dùng ngày đăng và ghi `provisional`.
- Một Điều "hợp lệ tại t_q" khi có version mà `temporal_validity` trả TRUE (đúng điều kiện cổng của C1, dùng cho cả
  chọn panel lẫn chấm). Điều không TRUE được phân loại theo interval thô: ENDED, NOT_YET hoặc UNVERIFIED
  (chưa đủ căn cứ, gồm valid_to rỗng). `temporal_invalid10` = ENDED + NOT_YET; UNVERIFIED báo riêng.
- Bốn cột chính: recall@10, MRR@10, complete_evidence@50, temporal_invalid10. recall/MRR giữ cách chấm đóng băng
  (đơn vị không có Điều chiếm một vị trí); complete@50 và temporal_invalid10 tính trên danh sách Điều đã bỏ None.
- temporal_invalid10 KHÔNG cùng định nghĩa với `wrong_version_at_10` đóng băng (chỉ ENDED, tại snapshot); không so số
  giữa hai chỉ số này. Trên panel A (t_q = snapshot), cột `ended10` tương đương `wrong_version_at_10` nhưng dùng
  temporal_validity cho phần hợp lệ.
- Khoảng tin cậy: bootstrap 10.000 lần, hạt giống 7, báo ba mức: theo câu (lạc quan), theo `split_family_id` và theo
  Điều gold nhỏ nhất của câu. `split_family_id` quá thô (một family chứa 166/178 câu), nên mức theo Điều gold mới là
  độ nhạy hữu ích; không mức nào thay được phân tích cỡ mẫu hiệu dụng.
Panel A: 30 CURRENT_VERIFIED. Panel B: 116 câu REPLAY_AT_PUBLICATION, kèm độ nhạy trên tập con mọi Điều gold hợp lệ
theo temporal_validity tại mốc chấm; panel B_clean bỏ các câu có mốc sự kiện sau ngày đăng. Cấp Điều, chưa phân biệt version; không gọi model.
"""

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "src"))
from scripts.audit_eval_labels import (
    METADATA,
    SNAPSHOT,
    rows,
    sha,
    status_on,
    versions_by_article,
)
from scripts.score_version_panels import verified_articles

EVAL = ROOT / "artifacts/runs/expand/eval_luna_2026-11-07"
FROZEN = EVAL / "results_b0_c1_q2_luna.jsonl"
V3 = EVAL / "v3/best812_full/output/out/results.jsonl"
V4 = EVAL / "v4/best754_full/output/out/results.jsonl"
UNITS = ROOT / (
    "tmp/release_work/release10/corpus/data/processed/expand/2026-09-04/fair_eval_v48_data_repair/"
    "logical_units/logical_retrieval_units.jsonl"
)
UNITS_SHA256 = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
EVALDIR = ROOT / "data/processed/expand/evaluation"
AUDIT = EVALDIR / "eval_freeze_2026-11-09_v3/label_audit.jsonl"
RECORDS = EVALDIR / "official_qa_source_2026-11-01_v1/records.jsonl"
SELECTION = EVAL / "v3/best812_full/output/out/selection158.json"
STAGES = ("pre_rerank", "post_rerank")
METRICS = ("recall10", "mrr10", "complete50", "temporal_invalid10", "ended10", "not_yet10", "unverified10")


def ranked(keys):
    """Giống `_ranked_articles` của scoring.py: Điều lặp bị bỏ, đơn vị không có Điều (None) giữ một vị trí."""
    seen, out = set(), []
    for key in keys or []:
        if key is None:
            out.append(None)
        elif key not in seen:
            seen.add(key)
            out.append(key)
    return out


def classify(key, day, valid, versions):
    if key in valid:
        return "VALID"
    state = status_on(versions.get(key), day)
    return state if state in ("ENDED", "NOT_YET") else "UNVERIFIED"


def score(keys, gold, day, valid, versions):
    slots = ranked(keys)
    articles = [k for k in slots if k is not None]
    top = articles[:10]
    states = [classify(k, day, valid, versions) for k in top]

    def share(wanted):
        return sum(s in wanted for s in states) / len(top) if top else 0.0

    return {
        "recall10": len({k for k in slots[:10] if k is not None} & gold) / len(gold),
        "mrr10": next((1 / (i + 1) for i, k in enumerate(slots[:10]) if k in gold), 0.0),
        "complete50": float(gold <= set(articles[:50])),
        "temporal_invalid10": share({"ENDED", "NOT_YET"}),
        "ended10": share({"ENDED"}),
        "not_yet10": share({"NOT_YET"}),
        "unverified10": share({"UNVERIFIED"}),
    }


def bootstrap(a, b, metric, family, n=10000, seed=7):
    """Bootstrap theo cụm split_family_id; mỗi lần lấy lại các family có hoàn lại."""
    ids = sorted(set(a) & set(b))
    clusters = defaultdict(list)
    for q in ids:
        clusters[family[q]].append(a[q][metric] - b[q][metric])
    groups = list(clusters.values())
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        picked = [rng.choice(groups) for _ in groups]
        count = sum(len(g) for g in picked)
        means.append(sum(sum(g) for g in picked) / count)
    means.sort()
    diffs = [x for g in groups for x in g]
    return {
        "mean": round(sum(diffs) / len(diffs), 4),
        "ci95_cluster": [round(means[int(0.025 * n)], 4), round(means[int(0.975 * n)], 4)],
        "wins": sum(d > 0 for d in diffs),
        "losses": sum(d < 0 for d in diffs),
        "n": len(ids),
        "clusters": len(groups),
    }


def collect(sources):
    done, failed = {}, {}
    for path, rename, keep in sources:
        if not path.exists():
            continue
        for row in map(json.loads, path.open()):
            name = rename(row)
            if name is None or (keep and name not in keep):
                continue
            target = done if row["run_status"] == "COMPLETED" else failed
            target.setdefault(name, {})[row["query_id"]] = row
    return done, failed


def plan_date(row):
    plan = ((row or {}).get("result") or {}).get("query_plan") or {}
    return plan.get("legal_as_of") or (plan.get("query_time_context") or {}).get("lookup_date")


def panel_table(name, ids, ctx, systems, pairs):
    gold, day_of, done, failed, valid_at, versions, family = ctx
    per, table = {}, {}
    for system in systems:
        for stage in STAGES:
            scored = {
                q: score(done[system][q]["retrieval"][stage], gold[q], day_of[q], valid_at(day_of[q]), versions)
                for q in ids
                if q in done.get(system, {})
            }
            if not scored:
                continue
            per[(system, stage)] = scored
            table[f"{system}/{stage}"] = {
                "n": len(scored),
                "run_failures": sum(q in failed.get(system, {}) for q in ids),
                **{m: round(sum(v[m] for v in scored.values()) / len(scored), 4) for m in METRICS},
            }
    paired = {}
    for a, b in pairs:
        for stage in STAGES:
            if (a, stage) in per and (b, stage) in per:
                for metric in ("recall10", "mrr10", "complete50", "temporal_invalid10"):
                    paired[f"{a} - {b}/{stage}/{metric}"] = {
                        name: bootstrap(per[(a, stage)], per[(b, stage)], metric, mapping)
                        for name, mapping in (
                            ("query", {q: q for q in ids}),
                            ("split_family", family),
                            ("gold_article", {q: min(gold[q]) for q in ids}),
                        )
                    }
    return {
        "panel": name,
        "queries": len(ids),
        "clusters": len({family[q] for q in ids}),
        "systems": table,
        "paired": paired,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sha(UNITS) != UNITS_SHA256:
        raise ValueError("File units khác index C1 đã khóa")
    versions = versions_by_article(rows(METADATA))
    valid_at = verified_articles(rows(METADATA), rows(UNITS), SNAPSHOT)
    audit = {r["query_id"]: r for r in map(json.loads, AUDIT.open())}
    records = {r["query_id"]: r for r in map(json.loads, RECORDS.open())}
    family = {q: records[q]["split_family_id"] for q in audit}
    selection = {r["query_id"]: r for r in json.loads(SELECTION.read_text())["queries"]}
    frozen_names = {"B0", "C1", "C1-BM25", "C1-AITeamVN", "P1-luna-v3-step580", "P1-luna-v4-step580"}
    done, failed = collect(
        [
            (FROZEN, lambda r: r["system"], frozen_names),
            (V3, lambda r: "P1-luna-v3-step812", None),
            (V4, lambda r: "P1-luna-v4-step754", None),
            (args.replay, lambda r: r["system"] + "@pub", None),
        ]
    )
    gold = {q: {g["article_key"] for g in a["gold"]} for q, a in audit.items()}
    a_ids = sorted(q for q, r in selection.items() if r["current_detail"] == "CURRENT_VERIFIED")
    b_ids = sorted(q for q, a in audit.items() if a["frame_v3"] == "REPLAY_AT_PUBLICATION")
    a_day = {q: plan_date(done["C1"].get(q)) or SNAPSHOT for q in a_ids}
    pub = {q: audit[q]["publication_date"] for q in b_ids}
    b_day, provisional, mismatch = {}, 0, []
    for q in b_ids:
        used = plan_date(done.get("C1@pub", {}).get(q))
        if used is None:
            b_day[q], provisional = pub[q], provisional + 1
        else:
            b_day[q] = used
            if used != pub[q]:
                mismatch.append({"query_id": q, "passed": pub[q], "plan": used})
    strict = [q for q in b_ids if all(k in valid_at(b_day[q]) for k in gold[q])]  # kiểm nhất quán với audit
    clean = [q for q in b_ids if not audit[q]["event_after_publication"]]
    a_systems = [
        "B0", "C1", "C1-BM25", "C1-AITeamVN", "P1-luna-v3-step580", "P1-luna-v4-step580",
        "P1-luna-v3-step812", "P1-luna-v4-step754",
    ]
    a_pairs = [
        ("C1", "B0"), ("P1-luna-v3-step812", "C1"), ("P1-luna-v4-step754", "C1"),
        ("C1-AITeamVN", "C1"), ("C1", "C1-BM25"), ("P1-luna-v3-step580", "C1"),
    ]
    b_systems = ["B0", "C1", "C1@pub", "P1@pub"]
    b_pairs = [("C1", "B0"), ("C1@pub", "B0"), ("C1@pub", "C1"), ("P1@pub", "C1@pub"), ("P1@pub", "B0")]
    ctx_a = (gold, a_day, done, failed, valid_at, versions, family)
    ctx_b = (gold, b_day, done, failed, valid_at, versions, family)
    report = {
        "status": "PRELIMINARY_UNFROZEN_SCORER",
        "panels": [
            panel_table("A_CURRENT_VERIFIED", a_ids, ctx_a, a_systems, a_pairs),
            panel_table("B_REPLAY_AT_PUBLICATION", b_ids, ctx_b, b_systems, b_pairs),
            panel_table("B_clean_no_event_after_publication", clean, ctx_b, b_systems, b_pairs),
        ],
        "checks": {
            "panel_b_queries": len(b_ids),
            "panel_b_strict_queries": len(strict),
            "panel_b_not_strict": sorted(set(b_ids) - set(strict)),
            "panel_b_provisional_day": provisional,
            "panel_b_plan_date_differs_from_passed": mismatch,
            "panel_a_evaluation_role": dict(Counter(records[q]["evaluation_role"] for q in a_ids)),
            "panel_a_documents": len({k.split("::")[0] for q in a_ids for k in gold[q]}),
            "panel_a_articles": len({k for q in a_ids for k in gold[q]}),
            "panel_a_split_families": len({family[q] for q in a_ids}),
            "events_after_publication": [
                q for q in b_ids
                if audit[q]["event_dates_in_question"] and max(audit[q]["event_dates_in_question"]) > pub[q]
            ],
            "units_sha256": UNITS_SHA256,
        },
        "limits": [
            "Cấp Điều, chưa chấm version; scorer chưa đóng băng, chưa được Trần Phúc Toàn duyệt",
            "Ngày đăng là proxy; có câu có mốc sự kiện trong câu hỏi, trong đó có câu mốc sau ngày đăng",
            "Panel A: phần lớn câu là DEVELOPMENT_EXPOSED, ít văn bản, chọn bằng cổng C1 nên thiên về C1",
            "split_family_id quá thô (115/116 câu panel B và 19/30 câu panel A cùng một family); CI theo family gần như suy biến",
            "temporal_invalid10 không cùng định nghĩa với wrong_version_at_10 đóng băng",
            "Checkpoint P1 bước 580 (đã báo cáo) và bước 812/754 (chọn theo dev) cùng được liệt kê",
        ],
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report["checks"], ensure_ascii=False, indent=1))
    for panel in report["panels"]:
        print(panel["panel"], panel["queries"], "câu", panel["clusters"], "cụm")
        for key, value in panel["systems"].items():
            print(" ", key, value)


if __name__ == "__main__":
    main()
