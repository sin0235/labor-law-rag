"""Chấm panel thống nhất (Q1/Q2) theo config đã ghim; thay cho việc gọi trực tiếp score_replay.py.

Hai lệnh:
- `freeze`: dựng panel đúng như `score_replay.py` (30 câu CURRENT_VERIFIED cộng câu REPLAY_AT_PUBLICATION, mốc chấm là
  `legal_as_of` mà lượt C1@pub dùng, bỏ câu có Điều gold không qua cổng `temporal_validity` tại mốc) rồi ghi config gồm
  danh sách câu, mốc từng câu và sha256 mọi input. Chạy một lần khi định nghĩa panel; config là nguồn chuẩn sau đó.
- `score`: kiểm sha mọi input, gộp lượt (trùng là lỗi), kiểm đủ câu, lineage và `legal_as_of`, chấm ba stage
  (`pre_rerank`, `post_rerank`, `dense_only`) với tám metric, CI bootstrap theo ba kiểu cụm cho mọi cặp so sánh, CI
  theo cụm Điều gold cho trung bình từng hệ thống. Report ghi sha code, config, input và lệnh đã chạy.

Ví dụ (từ thư mục repo có dữ liệu):
    uv run --no-sync python scripts/score_panel.py score \\
        --config configs/evaluation/panel_unified_143_2026-11-13.json \\
        --results <replay_a29>/results.jsonl <replay_pub>/results.jsonl <q2_bm25>/results.jsonl ... \\
        --require P1@pub C1-BM25@pub C1-AITeamVN@pub --out artifacts/reports/expand/<lượt>/panel_143.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "src"))

from labor_law_rag.evaluation.panel_scoring import (
    CLUSTERINGS,
    DENSE,
    METRICS,
    PAIRED_METRICS,
    STAGES,
    PanelScoringError,
    bootstrap,
    check_completeness,
    check_legal_as_of,
    check_lineage,
    gold_components,
    mean_ci,
    merge_results,
    read_jsonl,
    score_query,
)
from scripts.audit_eval_labels import status_on, versions_by_article
from scripts.score_version_panels import _article_key, verified_articles

SNAPSHOT = "2026-09-04"
MAIN_METRICS = ("recall10", "recall100", "mrr10", "complete50")


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pinned(config: dict, root: Path, name: str) -> Path:
    """Đường dẫn input đã ghim; sai sha là lỗi."""
    entry = config["inputs"][name]
    path = root / entry["path"]
    if not path.is_file():
        raise PanelScoringError(f"thiếu input {name}: {path}")
    if sha(path) != entry["sha256"]:
        raise PanelScoringError(f"input {name} khác sha đã ghim: {path}")
    return path


def plan_date(row: dict | None) -> str | None:
    plan = ((row or {}).get("result") or {}).get("query_plan") or {}
    return plan.get("legal_as_of") or (plan.get("query_time_context") or {}).get("lookup_date")


def gold_validity(paths: dict[str, Path], snapshot: str, runtime_valid_at):
    """Gold giữ nguồn xác lập đã khóa khi corpus runtime đổi; thiếu một nửa binding là lỗi."""
    names = {"gold_reference_metadata", "gold_reference_units"}
    present = names & paths.keys()
    if not present:
        return runtime_valid_at
    if present != names:
        raise PanelScoringError("gold reference cần cả metadata và units đã ghim")
    return verified_articles(
        read_jsonl(paths["gold_reference_metadata"]),
        read_jsonl(paths["gold_reference_units"]),
        snapshot,
    )


def _relative(path: Path, root: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(path)


def freeze(args: argparse.Namespace) -> None:
    root = args.data_root
    inputs = {
        "metadata": args.metadata,
        "units": args.units,
        "label_audit": args.label_audit,
        "records": args.records,
        "selection": args.selection,
        "b0_frozen": args.b0_frozen,
        "gold_overlay": args.gold_overlay,
    }
    config_inputs = {
        name: {"path": str(path), "sha256": sha(root / path)} for name, path in inputs.items()
    }
    metadata = read_jsonl(root / args.metadata)
    valid_at = verified_articles(metadata, read_jsonl(root / args.units), SNAPSHOT)
    audit = {r["query_id"]: r for r in read_jsonl(root / args.label_audit)}
    records = {r["query_id"]: r for r in read_jsonl(root / args.records)}
    selection = json.loads((root / args.selection).read_text(encoding="utf-8"))["queries"]
    c1 = merge_results(
        [
            (str(p), read_jsonl(p), lambda r: r["system"] if r["system"] == "C1" else None)
            for p in args.c1_replay
        ]
    )["done"].get("C1", {})
    a_ids = sorted(r["query_id"] for r in selection if r["current_detail"] == "CURRENT_VERIFIED")
    b_ids = sorted(q for q, a in audit.items() if a["frame_v3"] == "REPLAY_AT_PUBLICATION")
    if set(a_ids) & set(b_ids):
        raise PanelScoringError("panel A và B trùng câu")
    queries, excluded = [], []
    for q in sorted(a_ids + b_ids):
        pub = audit[q]["publication_date"]
        day = plan_date(c1.get(q)) or pub
        gold = {g["article_key"] for g in audit[q]["gold"]}
        events = audit[q]["event_dates_in_question"] or []
        entry = {
            "query_id": q,
            "legal_as_of": day,
            "publication_date": pub,
            "legal_as_of_from": "C1_REPLAY_PLAN" if q in c1 else "PUBLICATION_DATE",
            "split_family_id": records[q]["split_family_id"],
            "in_panel_a_current_verified": q in set(a_ids),
            "event_after_publication": bool(audit[q]["event_after_publication"]),
            "event_date_after_publication": bool(events and max(events) > pub),
        }
        if all(k in valid_at(day) for k in gold):
            queries.append(entry)
        else:
            excluded.append({**entry, "reason": "GOLD_NOT_VALID_AT_LEGAL_AS_OF"})
    config = {
        "schema_version": 1,
        "panel": args.panel_name,
        "snapshot_cutoff": SNAPSHOT,
        "definition": (
            "30 câu CURRENT_VERIFIED (selection) cộng câu REPLAY_AT_PUBLICATION (label_audit), mốc chấm là "
            "legal_as_of của lượt C1@pub (không có thì ngày đăng), bỏ câu có Điều gold không qua cổng "
            "temporal_validity tại mốc; dựng bằng `scripts/score_panel.py freeze` theo đúng score_replay.py"
        ),
        "inputs": config_inputs,
        "derived_from_c1_replay_sha256": {_relative(p, root): sha(p) for p in args.c1_replay},
        "gold_overlay_tiers": args.overlay_tiers,
        "b0_frozen_system": "B0",
        "required_systems": ["B0", "C1@pub"],
        "baseline_system": "C1@pub",
        "extra_pairs": [["P1@pub", "C1-AITeamVN@pub"]],
        "bootstrap": {"n": 10000, "seed": 7},
        "queries": queries,
        "excluded": excluded,
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.write_text(json.dumps(config, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"queries": len(queries), "excluded": len(excluded)}, ensure_ascii=False))


def cluster_diagnostics(ids, clusterings):
    """Số cụm và tỉ lệ câu của cụm lớn nhất; cụm lớn nhất quá nửa panel thì CI theo kiểu gom đó suy biến."""
    out = {}
    for kind, mapping in clusterings.items():
        sizes = Counter(mapping[q] for q in ids)
        largest = max(sizes.values()) / len(ids)
        out[kind] = {
            "clusters": len(sizes),
            "largest_share": round(largest, 3),
            "degenerate": largest > 0.5,
        }
    return out


def panel_table(name, ids, ctx, systems, pairs, boot, system_ci, legacy_gold_article=False):
    gold, day_of, merged, valid_at, versions, family, unit_article = ctx
    per, table = {}, {}
    clusterings = {
        "query": {q: q for q in ids},
        "split_family": family,
        "gold_component": gold_components(ids, gold),
        "gold_article": {q: min(gold[q]) for q in ids},
    }
    for system in systems:
        done = merged["done"].get(system, {})
        failed = merged["failed"].get(system, {})
        for stage in (*STAGES, DENSE):
            if stage == DENSE:
                have = [q for q in ids if q in done and done[q].get("dense_top")]
                if not have:
                    continue
                if len(have) != len([q for q in ids if q in done]):
                    raise PanelScoringError(f"{system}: chỉ một phần lượt có dense_top")

            def listing(row, stage=stage):
                if row is None:
                    return []
                if stage == DENSE:
                    return [unit_article.get(d["unit_id"]) for d in row.get("dense_top") or []]
                return row["retrieval"][stage]

            scored = {
                q: score_query(
                    listing(done.get(q)),
                    gold[q],
                    day_of[q],
                    valid_at(day_of[q]),
                    versions,
                    status_on,
                )
                for q in ids
            }
            per[(system, stage)] = scored
            completed = [q for q in ids if q in done]
            row = {
                "n": len(ids),
                "completed": len(completed),
                "run_failures": sum(q in failed for q in ids),
                **{m: round(sum(v[m] for v in scored.values()) / len(ids), 4) for m in METRICS},
            }
            if row["run_failures"]:
                row["completed_only"] = {
                    m: round(sum(scored[q][m] for q in completed) / max(len(completed), 1), 4)
                    for m in METRICS
                }
            if system_ci:
                # CI theo câu (lạc quan) và theo Điều gold nhỏ nhất (độ nhạy); gold_component với gold có overlay dồn
                # gần hết panel vào một cụm nên không dùng cho CI trung bình.
                row["ci95"] = {
                    kind: {
                        m: mean_ci({q: scored[q][m] for q in ids}, clusterings[kind], **boot)
                        for m in MAIN_METRICS
                    }
                    for kind in ("query", "gold_article")
                }
            table[f"{system}/{stage}"] = row
    paired = {}
    kinds = ("query", "split_family", "gold_article") if legacy_gold_article else CLUSTERINGS
    for a, b in pairs:
        for stage in (*STAGES, DENSE):
            if (a, stage) in per and (b, stage) in per:
                for metric in PAIRED_METRICS:
                    paired[f"{a} - {b}/{stage}/{metric}"] = {
                        kind: bootstrap(
                            per[(a, stage)], per[(b, stage)], metric, clusterings[kind], **boot
                        )
                        for kind in kinds
                    }
    return {
        "panel": name,
        "queries": len(ids),
        "clusters": len({family[q] for q in ids}),
        "gold_component_clusters": len(set(clusterings["gold_component"].values())),
        "cluster_diagnostics": cluster_diagnostics(ids, clusterings),
        "systems": table,
        "paired": paired,
    }


def score(args: argparse.Namespace) -> None:
    root = args.data_root
    config = json.loads(args.config.read_text(encoding="utf-8"))
    paths = {name: pinned(config, root, name) for name in config["inputs"]}
    metadata = read_jsonl(paths["metadata"])
    versions = versions_by_article(metadata)
    unit_article = {row["unit_id"]: _article_key(row) for row in metadata}
    runtime_article_keys = set(unit_article.values())
    valid_at = verified_articles(metadata, read_jsonl(paths["units"]), config["snapshot_cutoff"])
    gold_valid_at = gold_validity(paths, config["snapshot_cutoff"], valid_at)
    audit = {r["query_id"]: r for r in read_jsonl(paths["label_audit"])}
    queries = {q["query_id"]: q for q in config["queries"]}
    ids = sorted(queries)
    day_of = {q: queries[q]["legal_as_of"] for q in ids}
    family = {q: queries[q]["split_family_id"] for q in ids}
    gold = {q: {g["article_key"] for g in audit[q]["gold"]} for q in ids}
    broken = [q for q in ids if not gold[q] or not gold[q] <= gold_valid_at(day_of[q])]
    if broken:
        raise PanelScoringError(f"gold gốc không qua cổng tại mốc đã ghim: {broken[:5]}")

    b0_name = config["b0_frozen_system"]
    sources = [
        (
            "b0_frozen",
            read_jsonl(paths["b0_frozen"]),
            lambda r: b0_name if r["system"] == b0_name else None,
        )
    ]
    results_sha = {}
    for path in args.results:
        results_sha[_relative(path, root)] = sha(path)
        sources.append((str(path), read_jsonl(path), lambda r: r["system"] + "@pub"))
    merged = merge_results(sources)
    outside = {
        s: len(set(rows) - set(ids))
        for bucket in ("done", "failed")
        for s, rows in merged[bucket].items()
        if set(rows) - set(ids)
    }
    required = sorted(set(config["required_systems"]) | set(args.require))
    completeness = check_completeness(ids, merged, required, args.allow_incomplete)
    replay_systems = sorted({*merged["done"], *merged["failed"]} - {b0_name})
    check_legal_as_of(merged, day_of, replay_systems)
    lineage = check_lineage(
        {s: rows for s, rows in merged["done"].items() if not s.startswith("B0")},
        config["inputs"]["units"]["sha256"],
    )
    complete = [s for s, c in completeness.items() if c["missing"] == 0]

    overlay_info, gold_u = None, gold
    if config.get("gold_overlay_tiers"):
        tiers = config["gold_overlay_tiers"]
        exclude = set()
        if args.overlay_exclude:
            exclude = set(
                json.loads(args.overlay_exclude.read_text(encoding="utf-8"))["article_keys"]
            )
        extra = {r["query_id"]: r["added"] for r in read_jsonl(paths["gold_overlay"])}
        gold_u = dict(gold)
        kept, dropped, skipped = Counter(), Counter(), 0
        for q in ids:
            for item in extra.get(q, []):
                if item["article_key"] in exclude:
                    skipped += item["tier"] in tiers and item["in_corpus"]
                    continue
                if item["tier"] in tiers and item["in_corpus"]:
                    ok = item["article_key"] in gold_valid_at(day_of[q])
                    (kept if ok else dropped)[item["rule"]] += 1
                    if ok:
                        gold_u[q] = gold_u[q] | {item["article_key"]}
        overlay_info = {
            "tiers": tiers,
            "sha256": config["inputs"]["gold_overlay"]["sha256"],
            "exclude_sha256": sha(args.overlay_exclude) if args.overlay_exclude else None,
            "added_by_rule": dict(kept),
            "dropped_gate_by_rule": dict(dropped),
            "skipped_train_seen": int(skipped),
            "gold_pairs_before": sum(len(gold[q]) for q in ids),
            "gold_pairs_after": sum(len(gold_u[q]) for q in ids),
        }

    baseline = config["baseline_system"]
    systems = [b0_name] + sorted(s for s in complete if s != b0_name)
    if baseline not in systems:
        raise PanelScoringError(f"thiếu hệ thống tham chiếu {baseline}")
    pairs = [(baseline, b0_name)] + [(s, baseline) for s in systems[1:] if s != baseline]
    for left, right in [
        *config.get("extra_pairs", []),
        *(p.split(":", 1) for p in args.extra_pair),
    ]:
        if left in systems and right in systems and (left, right) not in pairs:
            pairs.append((left, right))
    boot = config["bootstrap"]
    legacy = args.legacy_gold_article_ci
    ctx = (gold_u, day_of, merged, valid_at, versions, family, unit_article)
    clean = [q for q in ids if not queries[q]["event_after_publication"]]
    panel_a = [q for q in ids if queries[q]["in_panel_a_current_verified"]]
    panels = [
        panel_table(config["panel"], ids, ctx, systems, pairs, boot, args.system_ci, legacy),
        panel_table(
            "UNIFIED_clean_no_event_after_publication",
            clean,
            ctx,
            systems,
            pairs,
            boot,
            False,
            legacy,
        ),
        panel_table(
            "UNIFIED_A_current_verified_at_publication",
            panel_a,
            ctx,
            systems,
            pairs,
            boot,
            False,
            legacy,
        ),
    ]
    train_seen = None
    if args.train_seen:
        seen = set(json.loads(args.train_seen.read_text(encoding="utf-8"))["article_keys"])
        for name, part in (
            ("UNIFIED_gold_unseen_in_train", {q: gold_u[q] - seen for q in ids}),
            ("UNIFIED_gold_seen_in_train", {q: gold_u[q] & seen for q in ids}),
        ):
            sub = [q for q in ids if part[q]]
            sub_ctx = (part, day_of, merged, valid_at, versions, family, unit_article)
            panels.append(panel_table(name, sub, sub_ctx, systems, pairs, boot, False, legacy))
        train_seen = {
            "sha256": sha(args.train_seen),
            "gold_pairs_seen": sum(len(gold_u[q] & seen) for q in ids),
            "gold_pairs_unseen": sum(len(gold_u[q] - seen) for q in ids),
        }
    code = {
        "score_panel.py": sha(Path(__file__)),
        "panel_scoring.py": sha(ROOT / "src/labor_law_rag/evaluation/panel_scoring.py"),
    }
    report = {
        "status": "COMPLETE"
        if len(complete) == len(completeness)
        else "INCOMPLETE_SYSTEMS_EXCLUDED",
        "scorer": "scripts/score_panel.py",
        "code_sha256": code,
        "argv": sys.argv[1:],
        "config": {"path": str(args.config), "sha256": sha(args.config)},
        "inputs_sha256": {
            **{k: v["sha256"] for k, v in config["inputs"].items()},
            "results": results_sha,
        },
        "panels": panels,
        "checks": {
            "queries": len(ids),
            "completeness": completeness,
            "rows_outside_panel": outside,
            "lineage": lineage,
            "gold_overlay": overlay_info,
            "gold_reference": {
                "separate_from_runtime": "gold_reference_units" in paths,
                "missing_from_runtime": [
                    {"query_id": q, "article_keys": sorted(gold_u[q] - runtime_article_keys)}
                    for q in ids
                    if gold_u[q] - runtime_article_keys
                ],
            },
            "train_seen": train_seen,
            "pairs": [f"{a} - {b}" for a, b in pairs],
        },
        "limits": [
            "Cấp Điều, chưa chấm version; scorer chưa được Trần Phúc Toàn duyệt đóng băng",
            "Ngày đăng là proxy của mốc áp dụng; có câu có mốc sự kiện sau ngày đăng (xem panel clean)",
            "recall100 là độ phủ pool 100 unit (khoảng 35-53 Điều), thêm sau khi xem kết quả",
            (
                "CI theo câu là mức lạc quan; split_family_id và gold_component suy biến trên panel này (xem "
                "cluster_diagnostics: một cụm chứa quá nửa số câu); gold_article (Điều gold nhỏ nhất) chỉ là độ nhạy"
            ),
            "temporal_invalid10 không cùng định nghĩa wrong_version_at_10 đóng băng",
            "RUN_FAILURE tính 0 ở mọi metric; completed_only chỉ để đối chiếu",
        ],
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["checks"]["completeness"], ensure_ascii=False))
    for panel in panels:
        print(panel["panel"], panel["queries"], "câu")
        for key, value in panel["systems"].items():
            print(" ", key, {m: value[m] for m in ("n", "run_failures", *MAIN_METRICS)})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--data-root", type=Path, default=ROOT, help="thư mục chứa data/, tmp/, artifacts/"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("freeze", help="dựng config panel từ nhãn và lượt C1@pub")
    f.add_argument("--panel-name", default="UNIFIED_AT_PUBLICATION")
    f.add_argument("--metadata", type=Path, required=True)
    f.add_argument("--units", type=Path, required=True)
    f.add_argument("--label-audit", type=Path, required=True)
    f.add_argument("--records", type=Path, required=True)
    f.add_argument("--selection", type=Path, required=True)
    f.add_argument("--b0-frozen", type=Path, required=True)
    f.add_argument("--gold-overlay", type=Path, required=True)
    f.add_argument("--overlay-tiers", nargs="+", default=["TEXTUAL", "DATE"])
    f.add_argument("--c1-replay", type=Path, nargs="+", required=True)
    f.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("score", help="chấm theo config đã ghim")
    s.add_argument("--config", type=Path, required=True)
    s.add_argument(
        "--results", type=Path, nargs="+", required=True, help="results.jsonl của các lượt @pub"
    )
    s.add_argument("--require", nargs="*", default=[], help="hệ thống bắt buộc đủ câu ngoài config")
    s.add_argument("--extra-pair", nargs="*", default=[], help="cặp A:B (A trừ B) thêm vào so sánh")
    s.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="hệ thống không bắt buộc thiếu câu thì bỏ khỏi bảng",
    )
    s.add_argument(
        "--overlay-exclude", type=Path, help="json {article_keys}: Điều không nhận làm gold bổ sung"
    )
    s.add_argument(
        "--train-seen",
        type=Path,
        help="json {article_keys}: thêm panel tách gold đã/chưa thấy khi train",
    )
    s.add_argument(
        "--system-ci",
        action="store_true",
        help="thêm CI cụm Điều gold cho trung bình từng hệ thống",
    )
    s.add_argument(
        "--legacy-gold-article-ci",
        action="store_true",
        help="chỉ xuất ba kiểu gom như report trước 11/11 tối (query, split_family, gold_article) để tái lập",
    )
    s.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    {"freeze": freeze, "score": score}[args.command](args)


if __name__ == "__main__":
    main()
