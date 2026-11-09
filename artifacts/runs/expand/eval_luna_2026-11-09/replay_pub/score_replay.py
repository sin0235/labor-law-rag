"""Bảng đa panel với bốn cột cố định: recall@10, MRR@10, complete_evidence@50, Điều sai hiệu lực@10.

Panel A: 30 CURRENT_VERIFIED, mọi hệ thống chạy tại snapshot 2026-09-04, chấm tại snapshot.
Panel B: 116 câu REPLAY_AT_PUBLICATION, chấm tại ngày đăng Q&A (proxy có nhãn, không phải legal_as_of của vụ việc).
B0 không lọc thời gian nên dùng lượt đóng băng. C1@snapshot là lượt đóng băng hỏi tại 2026-09-04; C1@pub và P1@pub
là lượt replay hỏi tại ngày đăng. Điều sai hiệu lực tách ENDED, NOT_YET và UNKNOWN (chưa rõ đầu/cuối hoặc không có
version); wrong_version = ENDED + NOT_YET. Cấp Điều, chưa phân biệt version; không gọi model.
"""

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
from scripts.audit_eval_labels import (
    METADATA,
    SNAPSHOT,
    rows,
    status_on,
    versions_by_article,
)

EVAL = ROOT / "artifacts/runs/expand/eval_luna_2026-11-07"
FROZEN = EVAL / "results_b0_c1_q2_luna.jsonl"
V3 = EVAL / "v3/best812_full/output/out/results.jsonl"
V4 = EVAL / "v4/best754_full/output/out/results.jsonl"
AUDIT = ROOT / "data/processed/expand/evaluation/eval_freeze_2026-11-09_v3/label_audit.jsonl"
SELECTION = EVAL / "v3/best812_full/output/out/selection158.json"
STAGES = ("pre_rerank", "post_rerank")
METRICS = ("recall10", "mrr10", "complete50", "wrong_version10", "ended10", "not_yet10", "unknown10")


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


def score(keys, gold, day, versions):
    slots = ranked(keys)
    articles = [k for k in slots if k is not None]
    top = articles[:10]
    states = [status_on(versions.get(k), day) for k in top]
    share = lambda wanted: sum(s in wanted for s in states) / len(top) if top else 0.0
    # recall và MRR tính trên 10 vị trí đầu (kể cả None) như scorer đóng băng; complete50 và tỷ lệ sai hiệu lực
    # tính trên danh sách Điều đã bỏ None, cũng đúng như `score_query` của scripts/score_version_panels.py.
    return {
        "recall10": len({k for k in slots[:10] if k is not None} & gold) / len(gold),
        "mrr10": next((1 / (i + 1) for i, k in enumerate(slots[:10]) if k in gold), 0.0),
        "complete50": float(gold <= set(articles[:50])),
        "wrong_version10": share({"ENDED", "NOT_YET"}),
        "ended10": share({"ENDED"}),
        "not_yet10": share({"NOT_YET"}),
        "unknown10": share({"UNKNOWN_START", "NO_VERSION"}),
    }


def bootstrap(a, b, metric, n=10000, seed=7):
    ids = sorted(set(a) & set(b))
    diffs = [a[i][metric] - b[i][metric] for i in ids]
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(n))
    return {"mean": round(sum(diffs) / len(diffs), 4), "ci95": [round(means[int(0.025 * n)], 4),
            round(means[int(0.975 * n)], 4)], "wins": sum(d > 0 for d in diffs),
            "losses": sum(d < 0 for d in diffs), "n": len(ids)}


def collect(sources):
    """(hệ thống) -> query_id -> dòng kết quả hoàn tất; RUN_FAILURE ghi riêng, không bỏ câu."""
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


def panel_table(name, ids, gold, day_of, systems, done, failed, versions, pairs):
    per, table = {}, {}
    for system in systems:
        for stage in STAGES:
            scored = {q: score(done[system][q]["retrieval"][stage], gold[q], day_of[q], versions)
                      for q in ids if q in done.get(system, {})}
            if not scored:
                continue
            per[(system, stage)] = scored
            table[f"{system}/{stage}"] = {
                "n": len(scored), "run_failures": sum(q in failed.get(system, {}) for q in ids),
                **{m: round(sum(v[m] for v in scored.values()) / len(scored), 4) for m in METRICS}}
    paired = {}
    for a, b in pairs:
        for stage in STAGES:
            if (a, stage) in per and (b, stage) in per:
                for metric in ("recall10", "mrr10", "complete50", "wrong_version10"):
                    paired[f"{a} - {b}/{stage}/{metric}"] = bootstrap(per[(a, stage)], per[(b, stage)], metric)
    return {"panel": name, "queries": len(ids), "systems": table, "paired": paired}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    versions = versions_by_article(rows(METADATA))
    audit = {r["query_id"]: r for r in map(json.loads, AUDIT.open())}
    selection = {r["query_id"]: r for r in json.loads(SELECTION.read_text())["queries"]}
    snapshot_name = lambda row: row["system"]
    done, failed = collect([
        (FROZEN, snapshot_name, {"B0", "C1", "C1-BM25", "C1-AITeamVN", "P1-luna-v3-step580", "P1-luna-v4-step580"}),
        (V3, lambda r: "P1-luna-v3-step812", None),
        (V4, lambda r: "P1-luna-v4-step754", None),
        (args.replay, lambda r: r["system"] + "@pub", None),
    ])
    gold = {q: {g["article_key"] for g in a["gold"]} for q, a in audit.items()}
    a_ids = sorted(q for q, r in selection.items() if r["current_detail"] == "CURRENT_VERIFIED")
    b_ids = sorted(q for q, a in audit.items() if a["frame_v3"] == "REPLAY_AT_PUBLICATION")
    a_systems = ["B0", "C1", "C1-BM25", "C1-AITeamVN", "P1-luna-v3-step812", "P1-luna-v4-step754"]
    a_pairs = [("C1", "B0"), ("P1-luna-v3-step812", "C1"), ("P1-luna-v4-step754", "C1"), ("C1-AITeamVN", "C1"),
               ("C1", "C1-BM25")]
    b_systems = ["B0", "C1", "C1@pub", "P1@pub"]
    b_done = {**done, "P1@pub": done.get("P1@pub", {}), "C1@pub": done.get("C1@pub", {})}
    b_pairs = [("C1", "B0"), ("C1@pub", "B0"), ("C1@pub", "C1"), ("P1@pub", "C1@pub"), ("P1@pub", "B0")]
    report = {
        "status": "PRELIMINARY_UNFROZEN_SCORER",
        "snapshot": SNAPSHOT,
        "panels": [
            panel_table("A_CURRENT_VERIFIED_snapshot", a_ids, gold, {q: SNAPSHOT for q in a_ids}, a_systems,
                        done, failed, versions, a_pairs),
            panel_table("B_REPLAY_AT_PUBLICATION", b_ids, gold, {q: audit[q]["publication_date"] for q in b_ids},
                        b_systems, b_done, failed, versions, b_pairs),
        ],
        "limits": [
            "Ngày đăng là proxy cho thời điểm vụ việc; gold là Điều đáp án nguồn trích (AUTO_SOURCE_DERIVED)",
            "Cấp Điều, chưa chấm version; scorer này chưa đóng băng và chưa được Trần Phúc Toàn duyệt",
            "Trong panel B, nhãn 'C1'/'B0' là lượt đóng băng hỏi tại snapshot, chấm tại ngày đăng",
        ],
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for panel in report["panels"]:
        print(panel["panel"], panel["queries"])
        for key, value in panel["systems"].items():
            print(" ", key, value)


if __name__ == "__main__":
    main()
