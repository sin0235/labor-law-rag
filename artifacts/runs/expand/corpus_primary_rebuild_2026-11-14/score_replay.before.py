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
Panel thống nhất (quyết định 09/11/2026): 30 câu CURRENT_VERIFIED cộng các câu REPLAY_AT_PUBLICATION, mọi hệ thống
chạy và chấm tại ngày đăng Q&A (câu có Điều gold không qua cổng temporal_validity tại mốc chấm bị loại và liệt kê trong `unified_excluded_gate`). B0 không lọc thời gian nên dùng lượt
đóng băng. Hệ thống khác cần lượt replay `@pub`; thiếu thì vắng trong bảng (xem `unified_replay_missing`). Panel
UNIFIED_clean bỏ câu có mốc sự kiện sau ngày đăng. `A_snapshot_reference_frozen` là bảng đã báo cáo (mốc snapshot, lượt
đóng băng), giữ để đối chiếu, không so số trực tiếp với bảng thống nhất. Cấp Điều, chưa phân biệt version; không gọi model.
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
from scripts.score_version_panels import _article_key, verified_articles

EVAL = ROOT / "artifacts/runs/expand/eval_luna_2026-11-07"
FROZEN = EVAL / "results_b0_c1_q2_luna.jsonl"
V3 = EVAL / "v3/best812_full/output/out/results.jsonl"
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
DENSE = "dense_only"  # danh sách dense thuần (trước lọc thời gian và fusion), lấy từ `dense_top` của lượt replay
UNIT_ARTICLE = {}  # unit_id -> khóa Điều; điền trong main()
METRICS = (
    "recall10",
    "recall100",
    "mrr10",
    "complete50",
    "temporal_invalid10",
    "ended10",
    "not_yet10",
    "unverified10",
)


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
        "recall100": len(set(articles[:100]) & gold) / len(gold),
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


def gold_components(ids, gold):
    """Cụm bootstrap: các câu chung ít nhất một Điều gold (trực tiếp hoặc bắc cầu) thuộc cùng một cụm.

    Thay cách gom theo `min(gold[q])` (Điều đứng đầu bảng chữ cái, tùy tiện với câu nhiều Điều gold).
    """
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for q in ids:
        for key in gold[q]:
            parent[find(("q", q))] = find(("a", key))
    return {q: find(("q", q)) for q in ids}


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


def listing(row, stage):
    """Danh sách khóa Điều của một lượt; dense_only đọc `dense_top`, đơn vị không có Điều thành None."""
    if stage == DENSE:
        return [UNIT_ARTICLE.get(d["unit_id"]) for d in row.get("dense_top") or []]
    return row["retrieval"][stage]


def panel_table(name, ids, ctx, systems, pairs):
    gold, day_of, done, failed, valid_at, versions, family = ctx
    per, table = {}, {}
    for system in systems:
        for stage in (*STAGES, DENSE):
            scored = {
                q: score(
                    listing(done[system][q], stage),
                    gold[q],
                    day_of[q],
                    valid_at(day_of[q]),
                    versions,
                )
                for q in ids
                if q in done.get(system, {})
                and (stage != DENSE or done[system][q].get("dense_top"))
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
        for stage in (*STAGES, DENSE):
            if (a, stage) in per and (b, stage) in per:
                for metric in (
                    "recall10",
                    "recall100",
                    "mrr10",
                    "complete50",
                    "temporal_invalid10",
                ):
                    paired[f"{a} - {b}/{stage}/{metric}"] = {
                        name: bootstrap(per[(a, stage)], per[(b, stage)], metric, mapping)
                        for name, mapping in (
                            ("query", {q: q for q in ids}),
                            ("split_family", family),
                            ("gold_component", gold_components(ids, gold)),
                        )
                    }
    return {
        "panel": name,
        "queries": len(ids),
        "clusters": len({family[q] for q in ids}),
        "gold_component_clusters": len(set(gold_components(ids, gold).values())),
        "systems": table,
        "paired": paired,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--replay",
        type=Path,
        nargs="+",
        required=True,
        help="một hoặc nhiều results.jsonl replay (hợp nhất theo system, query_id)",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--gold-overlay",
        type=Path,
        help="rebound_labels.jsonl của scripts/rebind_source_labels.py; chỉ thêm gold cho các panel thống nhất",
    )
    parser.add_argument("--overlay-tiers", nargs="+", default=["TEXTUAL"])
    parser.add_argument(
        "--extra-pair",
        nargs="+",
        default=[],
        help="cặp so sánh thêm cho panel thống nhất, dạng A:B (tính A trừ B), ví dụ C1-SEED-GATE@pub:B0_ALIGNED@pub",
    )
    parser.add_argument(
        "--overlay-exclude",
        type=Path,
        help="json {article_keys: [...]}: Điều đã là positive train của checkpoint được chấm; không nhận làm gold bổ sung",
    )
    parser.add_argument(
        "--train-seen",
        type=Path,
        help="json {article_keys: [...]}: Điều là positive train của checkpoint được chấm; thêm hai panel tách gold "
        "đã thấy và chưa thấy khi train (dùng khi train/eval tách theo câu hỏi, corpus dùng chung)",
    )
    args = parser.parse_args()
    if sha(UNITS) != UNITS_SHA256:
        raise ValueError("File units khác index C1 đã khóa")
    versions = versions_by_article(rows(METADATA))
    UNIT_ARTICLE.update({row["unit_id"]: _article_key(row) for row in rows(METADATA)})
    valid_at = verified_articles(rows(METADATA), rows(UNITS), SNAPSHOT)
    audit = {r["query_id"]: r for r in map(json.loads, AUDIT.open())}
    records = {r["query_id"]: r for r in map(json.loads, RECORDS.open())}
    family = {q: records[q]["split_family_id"] for q in audit}
    selection = {r["query_id"]: r for r in json.loads(SELECTION.read_text())["queries"]}
    frozen_names = {
        "B0",
        "C1",
        "C1-BM25",
        "C1-AITeamVN",
    }
    done, failed = collect(
        [
            (FROZEN, lambda r: r["system"], frozen_names),
            (V3, lambda r: "P1-luna-v3-step812", None),
            *[(path, lambda r: r["system"] + "@pub", None) for path in args.replay],
        ]
    )
    gold = {q: {g["article_key"] for g in a["gold"]} for q, a in audit.items()}
    a_ids = sorted(q for q, r in selection.items() if r["current_detail"] == "CURRENT_VERIFIED")
    b_ids = sorted(q for q, a in audit.items() if a["frame_v3"] == "REPLAY_AT_PUBLICATION")
    if set(a_ids) & set(b_ids):
        raise ValueError("Panel A và B không được trùng câu")
    a_day = {q: plan_date(done["C1"].get(q)) or SNAPSHOT for q in a_ids}
    # Panel thống nhất: mọi câu (A cộng B) chấm tại ngày đăng.
    u_all = sorted(a_ids + b_ids)
    pub = {q: audit[q]["publication_date"] for q in u_all}
    u_day, provisional, mismatch = {}, 0, []
    for q in u_all:
        used = plan_date(done.get("C1@pub", {}).get(q))
        if used is None:
            u_day[q], provisional = pub[q], provisional + 1
        else:
            u_day[q] = used
            if used != pub[q]:
                mismatch.append({"query_id": q, "passed": pub[q], "plan": used})
    # Loại câu có Điều gold không qua cổng temporal_validity tại mốc chấm (quyết định 09/11/2026: không chấm được công
    # bằng, ví dụ ngày đăng sau snapshot khiến C1 không có dữ liệu xác nhận hiệu lực). Câu bị loại được liệt kê.
    u_ids = [q for q in u_all if all(k in valid_at(u_day[q]) for k in gold[q])]
    excluded = sorted(set(u_all) - set(u_ids))
    clean = [q for q in u_ids if not audit[q]["event_after_publication"]]
    a_systems = [
        "B0",
        "C1",
        "C1-BM25",
        "C1-AITeamVN",
        "P1-luna-v3-step812",
    ]
    a_pairs = [
        ("C1", "B0"),
        ("P1-luna-v3-step812", "C1"),
        ("C1-AITeamVN", "C1"),
        ("C1", "C1-BM25"),
    ]
    # B0 không lọc thời gian nên dùng lượt đóng băng; mọi hệ thống khác phải có lượt replay `@pub` (chưa có thì vắng).
    u_systems = ["B0"] + sorted(name for name in done if name.endswith("@pub"))
    u_pairs = [("C1@pub", "B0")] + [(s, "C1@pub") for s in u_systems[1:] if s != "C1@pub"]
    u_pairs.append(
        ("P1@pub", "C1-AITeamVN@pub")
    )  # mô hình train của đề tài so với đối chứng train sẵn trên dữ liệu lớn
    for spec in args.extra_pair:
        left, right = spec.split(":", 1)
        if left not in u_systems or right not in u_systems or (left, right) in u_pairs:
            raise ValueError(f"Cặp thêm không hợp lệ hoặc trùng: {spec}")
        u_pairs.append((left, right))
    # Gold bổ sung: danh sách câu của panel giữ nguyên (chọn theo gold gốc); chỉ nhận khóa qua cổng tại mốc chấm.
    gold_u, overlay = gold, None
    if args.gold_overlay:
        extra = {r["query_id"]: r["added"] for r in map(json.loads, args.gold_overlay.open())}
        gold_u, overlay = (
            dict(gold),
            {"sha256": sha(args.gold_overlay), "tiers": args.overlay_tiers},
        )
        kept, dropped = Counter(), Counter()
        seen_in_train, skipped_train = set(), 0
        if args.overlay_exclude:
            seen_in_train = set(json.loads(args.overlay_exclude.read_text())["article_keys"])
            overlay["exclude_sha256"] = sha(args.overlay_exclude)
        for q in u_ids:
            for item in extra.get(q, []):
                if item["article_key"] in seen_in_train:
                    skipped_train += item["tier"] in args.overlay_tiers and item["in_corpus"]
                    continue
                if item["tier"] in args.overlay_tiers and item["in_corpus"]:
                    ok = item["article_key"] in valid_at(u_day[q])
                    (kept if ok else dropped)[item["rule"]] += 1
                    if ok:
                        gold_u[q] = gold_u[q] | {item["article_key"]}
        overlay.update(
            added_by_rule=dict(kept),
            dropped_gate_by_rule=dict(dropped),
            skipped_train_seen=int(skipped_train),
            gold_pairs_before=sum(len(gold[q]) for q in u_ids),
            gold_pairs_after=sum(len(gold_u[q]) for q in u_ids),
        )
    ctx_a = (gold, a_day, done, failed, valid_at, versions, family)
    ctx_u = (gold_u, u_day, done, failed, valid_at, versions, family)
    seen_panels, seen_check = [], None
    if args.train_seen:
        seen_keys = set(json.loads(args.train_seen.read_text())["article_keys"])
        for name, part in (
            ("UNIFIED_gold_unseen_in_train", {q: gold_u[q] - seen_keys for q in u_ids}),
            ("UNIFIED_gold_seen_in_train", {q: gold_u[q] & seen_keys for q in u_ids}),
        ):
            ids = [q for q in u_ids if part[q]]
            ctx = (part, u_day, done, failed, valid_at, versions, family)
            seen_panels.append(panel_table(name, ids, ctx, u_systems, u_pairs))
        seen_check = {
            "sha256": sha(args.train_seen),
            "gold_pairs_seen": sum(len(gold_u[q] & seen_keys) for q in u_ids),
            "gold_pairs_unseen": sum(len(gold_u[q] - seen_keys) for q in u_ids),
        }
    report = {
        "status": "PRELIMINARY_UNFROZEN_SCORER",
        "panels": [
            panel_table("UNIFIED_AT_PUBLICATION", u_ids, ctx_u, u_systems, u_pairs),
            panel_table(
                "UNIFIED_clean_no_event_after_publication", clean, ctx_u, u_systems, u_pairs
            ),
            panel_table(
                "UNIFIED_A_current_verified_at_publication",
                [q for q in u_ids if q in set(a_ids)],
                ctx_u,
                u_systems,
                u_pairs,
            ),
            panel_table("A_snapshot_reference_frozen", a_ids, ctx_a, a_systems, a_pairs),
            *seen_panels,
        ],
        "checks": {
            "unified_queries": len(u_ids),
            "unified_a_queries": len(a_ids),
            "unified_b_queries": len(b_ids),
            "unified_replay_missing": {
                s: len([q for q in u_ids if q not in done.get(s, {})]) for s in u_systems[1:]
            },
            "unified_excluded_gate": [
                {"query_id": q, "publication_date": pub[q]} for q in excluded
            ],
            "unified_provisional_day": provisional,
            "unified_plan_date_differs_from_passed": mismatch,
            "panel_a_evaluation_role": dict(Counter(records[q]["evaluation_role"] for q in a_ids)),
            "panel_a_documents": len({k.split("::")[0] for q in a_ids for k in gold[q]}),
            "panel_a_articles": len({k for q in a_ids for k in gold[q]}),
            "panel_a_split_families": len({family[q] for q in a_ids}),
            "events_after_publication": [
                q
                for q in u_ids
                if audit[q]["event_dates_in_question"]
                and max(audit[q]["event_dates_in_question"]) > pub[q]
            ],
            "units_sha256": UNITS_SHA256,
            "gold_overlay": overlay,
            "train_seen": seen_check,
        },
        "limits": [
            "Cấp Điều, chưa chấm version; scorer chưa đóng băng, chưa được Trần Phúc Toàn duyệt",
            "Ngày đăng là proxy; có câu có mốc sự kiện trong câu hỏi, trong đó có câu mốc sau ngày đăng",
            "Panel A: phần lớn câu là DEVELOPMENT_EXPOSED, ít văn bản, chọn bằng cổng C1 nên thiên về C1",
            "split_family_id quá thô (115/116 câu panel B và 19/30 câu panel A cùng một family); CI theo family gần như suy biến; dùng CI theo gold_component (câu chung Điều gold cùng cụm) làm CI gom cụm",
            "recall100 là độ phủ của pool 100 đơn vị (khoảng 35-53 Điều), không phải recall trong 100 Điều",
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
