"""Tạo tập huấn luyện v5 tinh lọc (~4k external + 3k synthetic + full official QA).

Lọc các câu `EXTERNAL_QA` từ `train_pairs_qsplit_mixall_v5.jsonl` (đã qua vá nhãn v5,
`fn_remaining=0`, đã loại trùng lặp và panel 143) theo tiêu chí: câu hỏi hoàn chỉnh
(kết thúc `?`, >= 14 từ, không chứa nhiễu tải mẫu/SEO), gắn <= 2 Điều, unit positive tốt nhất
của mỗi Điều >= 20 từ, độ phủ nguồn cao (BKAI >= 0.90, TVPL >= 0.85 & >= 10 shingle,
ViLegalExperts >= 0.70), khử trùng mẫu câu theo khung số, giới hạn tối đa mỗi Điều (`cap=31`);
kết hợp lấy mẫu `3.000` câu `train/SYNTHETIC` theo vòng tròn phân tầng theo Điều (`seed=11`)
và giữ nguyên toàn bộ `train/OFFICIAL_QA` (`257`), `dev/OFFICIAL_QA` (`77`), `dev/SYNTHETIC` (`770`).
Không sửa `positives` hay `negatives` của bất kỳ dòng nào được giữ lại.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from labor_law_rag.evaluation import train_mining as tm

MIXALL_V5_REL = (
    "data/processed/expand/training/train_pairs_2026-11-14_qsplit_v5_extfix/"
    "train_pairs_qsplit_mixall_v5.jsonl"
)
MIXALL_V5_SHA = "9103d6f91d0d657d527a547e8477276d9a3fcceea9ab688ce51f4adbcba3b9ee"
OUT_DIR_REL = "data/processed/expand/training/train_pairs_2026-11-15_qsplit_v5_curated"
OUT_PAIRS_NAME = "train_pairs_qsplit_mix4k3k_v5.jsonl"
OUT_RECEIPT_NAME = "build_curated_v5_subset.receipt.json"

MIN_QUERY_WORDS = 14
MIN_UNIT_WORDS = 20
MAX_POSITIVE_ARTICLES = 2
MIN_BKAI_COV = 0.90
MIN_TVPL_SHARED = 10
MIN_TVPL_COV = 0.85
MIN_VLE_COV = 0.70
DEFAULT_CAP_PER_ARTICLE = 31
DEFAULT_SYN_TARGET = 3000
DEFAULT_SEED = 11

# Bộ lọc tiêu đề dạng tải biểu mẫu / SEO / ngoài phạm vi quy phạm pháp luật.
SEO_FORM_NOISE_RE = re.compile(
    r"(?i)(?:^mẫu\s+(?!giáo\b)|tải\s+(?:file|mẫu|bản|về\s+ở\s+đâu)|"
    r"file\s+(?:word|excel|pdf)|\.docx?\b|\.xlsx?\b|\.pdf\b|"
    r"\bmẫu\s+(?!giáo\b).{0,50}(?:mới\s+nhất|là\s+mẫu\s+nào|ở\s+đâu|số\s+mấy)\b|"
    r"\b(?:cách|hướng\s+dẫn)\s+(?:soạn\s+thảo|viết|lập)\s+mẫu\b|"
    r"\bhạn\s+nộp\s+.{0,30}\bmẫu\b|"
    r"\bán\s+lệ\b|\blời\s+chúc\b|\blời\s+khuyên\b|\btử\s+vi\b|\bchứng\s+khoán\b|"
    r"\blàm\s+thế\s+nào\s+để\s+viết\s+một\b|\bviết\s+mẫu\s+hợp\s+đồng\b)"
)

SOURCE_PRIORITY = {"drill": 5, "zalo": 5, "bkai": 4, "tvpl": 3, "vle": 2, "vilqa": 1}


def _load_fix_v5():
    """Nạp module fix_external_labels_v5 anh em để tái sử dụng helper kiểm panel và shingle."""
    path = Path(__file__).with_name("fix_external_labels_v5.py")
    spec = importlib.util.spec_from_file_location("fix_external_labels_v5", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Không nạp được {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iter_jsonl(path: Path):
    """Đọc từng dòng JSONL UTF-8."""
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _article_key_fallback(meta_row: dict) -> str:
    """Lấy khóa Điều thống nhất theo `train_mining.article_key`, fallback theo `unit_id`."""
    return tm.article_key(meta_row) or meta_row["unit_id"]


def score_external_row(
    row: dict,
    *,
    meta_article: dict[str, str],
    unit_words: dict[str, int],
    unit_sh: dict[str, set[tuple[str, ...]]],
    ext_meta: dict[str, dict],
    tvpl_answers: dict[str, str],
    shingle_fn,
) -> tuple[bool, float | str, list[str]]:
    """Đánh giá một dòng `EXTERNAL_QA`; trả về `(True, conf, articles)` hoặc `(False, reason, [])`."""
    query = (row.get("query") or "").strip()
    qid = row["query_id"]
    src = qid.split(":", 1)[0]
    if not query.endswith("?"):
        return False, "not_question_mark", []
    words = tm.norm(query).split()
    if len(words) < MIN_QUERY_WORDS:
        return False, f"short_query_lt{MIN_QUERY_WORDS}", []
    if SEO_FORM_NOISE_RE.search(query):
        return False, "noise_seo_form", []

    by_art: dict[str, list[str]] = defaultdict(list)
    for uid in row.get("positives") or []:
        if uid not in meta_article or uid not in unit_words:
            return False, "unknown_positive_unit", []
        by_art[meta_article[uid]].append(uid)
    if not (1 <= len(by_art) <= MAX_POSITIVE_ARTICLES):
        return False, "n_articles_out_of_range", []
    if any(max(unit_words[u] for u in uids) < MIN_UNIT_WORDS for uids in by_art.values()):
        return False, f"short_unit_lt{MIN_UNIT_WORDS}w", []

    em = ext_meta.get(qid)
    if em is None:
        return False, "missing_external_meta", []

    if src == "bkai":
        conf = float(em.get("min_passage_coverage", 0.0))
        if conf < MIN_BKAI_COV:
            return False, "low_conf_bkai", []
    elif src == "tvpl":
        ans_sh = shingle_fn(tvpl_answers.get(qid, ""))
        art_scores: list[tuple[int, float]] = []
        for uids in by_art.values():
            best = max(
                (
                    (len(unit_sh[u] & ans_sh), len(unit_sh[u] & ans_sh) / len(unit_sh[u]))
                    for u in uids
                    if unit_sh[u]
                ),
                default=(0, 0.0),
            )
            art_scores.append(best)
        min_sh = min(s for s, _ in art_scores)
        min_cov = min(c for _, c in art_scores)
        if min_sh < MIN_TVPL_SHARED or min_cov < MIN_TVPL_COV:
            return False, "low_conf_tvpl", []
        conf = min(1.0, min_cov)
    elif src == "vle":
        ev = (em.get("source_evidence") or [{}])[0]
        conf = float(ev.get("source_coverage", 0.0))
        if conf < MIN_VLE_COV:
            return False, "low_conf_vle", []
    elif src in ("drill", "zalo"):
        conf = 1.0
    elif src == "vilqa":
        conf = 0.75
    else:
        return False, f"unknown_source_{src}", []

    return True, round(conf, 4), sorted(by_art)


def select_curated_external(
    ext_rows: list[dict],
    *,
    meta_article: dict[str, str],
    unit_words: dict[str, int],
    unit_sh: dict[str, set[tuple[str, ...]]],
    ext_meta: dict[str, dict],
    tvpl_answers: dict[str, str],
    shingle_fn,
    cap_per_article: int,
) -> tuple[list[dict], Counter, dict[str, int]]:
    """Lọc, khử trùng theo mẫu khung số và áp dụng giới hạn `cap_per_article` trên `EXTERNAL_QA`."""
    dropped: Counter = Counter()
    cands: list[tuple[str, float, int, int, str, list[str], dict]] = []
    for row in ext_rows:
        ok, res, arts = score_external_row(
            row,
            meta_article=meta_article,
            unit_words=unit_words,
            unit_sh=unit_sh,
            ext_meta=ext_meta,
            tvpl_answers=tvpl_answers,
            shingle_fn=shingle_fn,
        )
        if not ok:
            dropped[str(res)] += 1
            continue
        conf = float(res)
        qid = row["query_id"]
        src = qid.split(":", 1)[0]
        words_cnt = len(tm.norm(row["query"]).split())
        tmpl = re.sub(r"\d+", "#", tm.norm_alnum(row["query"]))
        cands.append((tmpl, conf, SOURCE_PRIORITY[src], words_cnt, qid, arts, row))

    cands.sort(key=lambda item: (-item[1], -item[2], -item[3], item[4]))
    seen_tmpl: set[str] = set()
    deduped = []
    for item in cands:
        if item[0] in seen_tmpl:
            dropped["template_dedup"] += 1
            continue
        seen_tmpl.add(item[0])
        deduped.append(item)

    art_counts: Counter = Counter()
    kept_qids: set[str] = set()
    for item in deduped:
        arts = item[5]
        if all(art_counts[a] < cap_per_article for a in arts):
            for a in arts:
                art_counts[a] += 1
            kept_qids.add(item[4])
        else:
            dropped["article_cap"] += 1

    # Giữ thứ tự gốc từ mixall_v5 để dễ đối soát.
    selected = [row for row in ext_rows if row["query_id"] in kept_qids]
    src_counts = Counter(row["query_id"].split(":", 1)[0] for row in selected)
    return (
        selected,
        dropped,
        {
            "kept": len(selected),
            "distinct_articles": len(art_counts),
            "max_per_article": max(art_counts.values(), default=0),
            "by_source": dict(sorted(src_counts.items())),
        },
    )


def sample_stratified_synthetic(
    syn_rows: list[dict],
    *,
    meta_article: dict[str, str],
    target: int,
    seed: int,
) -> tuple[list[dict], int]:
    """Lấy mẫu `target` câu `train/SYNTHETIC` theo vòng tròn phân tầng để tối đa hóa độ phủ Điều."""
    if len(syn_rows) < target:
        raise ValueError(f"Nguồn SYNTHETIC chỉ có {len(syn_rows)} dòng, nhỏ hơn target={target}")
    by_art: dict[str, list[dict]] = defaultdict(list)
    for row in syn_rows:
        arts = sorted({meta_article[u] for u in (row.get("positives") or []) if u in meta_article})
        primary = arts[0] if arts else str(row.get("family_id") or row["query_id"])
        by_art[primary].append(row)

    rng = random.Random(seed)
    keys = sorted(by_art)
    rng.shuffle(keys)
    for key in keys:
        rng.shuffle(by_art[key])

    chosen_qids: set[str] = set()
    idx = 0
    while len(chosen_qids) < target:
        added_round = False
        for key in keys:
            bucket = by_art[key]
            if idx < len(bucket):
                chosen_qids.add(bucket[idx]["query_id"])
                added_round = True
                if len(chosen_qids) == target:
                    break
        if not added_round:
            break
        idx += 1

    if len(chosen_qids) != target:
        raise RuntimeError(f"Chỉ lấy được {len(chosen_qids)}/{target} câu synthetic")

    selected = [row for row in syn_rows if row["query_id"] in chosen_qids]
    covered_arts = {
        art
        for row in selected
        for art in ({meta_article[u] for u in (row.get("positives") or []) if u in meta_article})
    }
    return selected, len(covered_arts)


def verify_output_invariants(
    out_rows: list[dict],
    *,
    source_by_qid: dict[str, dict],
    panel_items: list,
    panel_overlap_fn,
    expected_counts: dict[tuple[str, str], int],
) -> None:
    """Kiểm tra bất biến đầu ra: không trùng lặp, không đụng panel 143, không biến đổi nhãn."""
    counts: Counter = Counter()
    seen_qids: set[str] = set()
    seen_alnum: dict[str, str] = {}
    for row in out_rows:
        qid = row["query_id"]
        if qid in seen_qids:
            raise ValueError(f"Trùng query_id: {qid}")
        seen_qids.add(qid)

        if source_by_qid.get(qid) != row:
            raise ValueError(f"Dòng {qid} bị thay đổi nội dung so với nguồn mixall_v5")

        alnum = tm.norm_alnum(row["query"])
        if alnum in seen_alnum:
            raise ValueError(f"Trùng câu chuẩn hóa chữ-số giữa {seen_alnum[alnum]} và {qid}")
        seen_alnum[alnum] = qid

        pos = {
            item["unit_id"] if isinstance(item, dict) else item
            for item in (row.get("positives") or [])
        }
        neg = {
            item["unit_id"] if isinstance(item, dict) else item
            for item in (row.get("negatives") or [])
        }
        if not pos:
            raise ValueError(f"Dòng {qid} rỗng positives")
        if pos & neg:
            raise ValueError(f"Dòng {qid} giao positives và negatives: {pos & neg}")

        if panel_items and (reason := panel_overlap_fn(row["query"], panel_items)):
            raise ValueError(f"Dòng {qid} trùng panel 143: {reason}")

        counts[(row.get("split", ""), row.get("origin", ""))] += 1

    for key, exp in expected_counts.items():
        actual = counts.get(key, 0)
        if actual != exp:
            raise ValueError(f"Sai số lượng {key}: {actual} != {exp}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Phân tích tham số dòng lệnh."""
    fix_v5 = _load_fix_v5()
    parser = argparse.ArgumentParser(description="Tạo tập huấn luyện curated v5 mix4k3k")
    parser.add_argument("--mixall", type=Path, default=REPO_ROOT / MIXALL_V5_REL)
    parser.add_argument("--units", type=Path, default=REPO_ROOT / fix_v5.UNITS_V49_REL)
    parser.add_argument("--metadata", type=Path, default=REPO_ROOT / fix_v5.META_V49_REL)
    parser.add_argument("--external-pairs", type=Path, default=REPO_ROOT / fix_v5.EXT_V3)
    parser.add_argument("--tvpl", type=Path, default=REPO_ROOT / fix_v5.TVPL)
    parser.add_argument("--panel", type=Path, default=REPO_ROOT / fix_v5.PANEL_143)
    parser.add_argument("--records", type=Path, default=REPO_ROOT / fix_v5.RECORDS_143)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / OUT_DIR_REL)
    parser.add_argument("--cap-per-article", type=int, default=DEFAULT_CAP_PER_ARTICLE)
    parser.add_argument("--syn-target", type=int, default=DEFAULT_SYN_TARGET)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--skip-pinned-sha", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Điểm vào chính tạo `train_pairs_qsplit_mix4k3k_v5.jsonl` và receipt."""
    args = parse_args(argv)
    fix_v5 = _load_fix_v5()

    if not args.skip_pinned_sha:
        checks = [
            (args.mixall, MIXALL_V5_SHA, "mixall_v5"),
            (args.units, fix_v5.UNITS_SHA, "units_v49"),
            (args.metadata, fix_v5.META_SHA, "metadata_v49"),
        ]
        for path, expected_sha, label in checks:
            actual_sha = fix_v5.sha(path)
            if actual_sha != expected_sha:
                raise ValueError(
                    f"Checksum {label} ({path}) không khớp: {actual_sha} != {expected_sha}"
                )

    unit_words: dict[str, int] = {}
    unit_sh: dict[str, set[tuple[str, ...]]] = {}
    for row in _iter_jsonl(args.units):
        uid = row["unit_id"]
        txt = row.get("text_raw") or ""
        unit_words[uid] = len(tm.norm(txt).split())
        unit_sh[uid] = fix_v5.shingles6(txt)

    meta_article = {
        row["unit_id"]: _article_key_fallback(row) for row in _iter_jsonl(args.metadata)
    }
    ext_meta = {row["query_id"]: row for row in _iter_jsonl(args.external_pairs)}
    tvpl_answers = {
        f"tvpl:{row['id']}": (row.get("answer") or "") for row in _iter_jsonl(args.tvpl)
    }

    mixall_rows = list(_iter_jsonl(args.mixall))
    source_by_qid = {row["query_id"]: row for row in mixall_rows}

    ext_pool = [
        r for r in mixall_rows if r.get("split") == "train" and r.get("origin") == "EXTERNAL_QA"
    ]
    syn_pool = [
        r for r in mixall_rows if r.get("split") == "train" and r.get("origin") == "SYNTHETIC"
    ]
    off_train = [
        r for r in mixall_rows if r.get("split") == "train" and r.get("origin") == "OFFICIAL_QA"
    ]
    dev_off = [
        r for r in mixall_rows if r.get("split") == "dev" and r.get("origin") == "OFFICIAL_QA"
    ]
    dev_syn = [r for r in mixall_rows if r.get("split") == "dev" and r.get("origin") == "SYNTHETIC"]

    kept_ext, ext_dropped, ext_stats = select_curated_external(
        ext_pool,
        meta_article=meta_article,
        unit_words=unit_words,
        unit_sh=unit_sh,
        ext_meta=ext_meta,
        tvpl_answers=tvpl_answers,
        shingle_fn=fix_v5.shingles6,
        cap_per_article=args.cap_per_article,
    )
    kept_syn, syn_art_cov = sample_stratified_synthetic(
        syn_pool,
        meta_article=meta_article,
        target=args.syn_target,
        seed=args.seed,
    )

    kept_qids = {r["query_id"] for r in (off_train + kept_syn + kept_ext + dev_off + dev_syn)}
    out_rows = [row for row in mixall_rows if row["query_id"] in kept_qids]

    panel_items = (
        fix_v5.load_panel_143(args.panel, args.records)
        if args.panel.exists() and args.records.exists()
        else []
    )
    expected_counts = {
        ("train", "OFFICIAL_QA"): len(off_train),
        ("train", "SYNTHETIC"): args.syn_target,
        ("train", "EXTERNAL_QA"): len(kept_ext),
        ("dev", "OFFICIAL_QA"): len(dev_off),
        ("dev", "SYNTHETIC"): len(dev_syn),
    }
    verify_output_invariants(
        out_rows,
        source_by_qid=source_by_qid,
        panel_items=panel_items,
        panel_overlap_fn=fix_v5.panel_overlap_reason,
        expected_counts=expected_counts,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_pairs_path = args.out_dir / OUT_PAIRS_NAME
    payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out_rows)
    out_pairs_path.write_text(payload, encoding="utf-8")
    out_sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    syn_all_arts = len(
        {meta_article[u] for r in syn_pool for u in (r.get("positives") or []) if u in meta_article}
    )
    receipt = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "CURATED_V5_TRAINING_PAIRS",
        "responsible_person": "Trần Phúc Toàn",
        "created_at": datetime.now(UTC).isoformat(),
        "inputs": {
            "mixall_v5": {"path": str(args.mixall), "sha256": fix_v5.sha(args.mixall)},
            "units_v49": {"path": str(args.units), "sha256": fix_v5.sha(args.units)},
            "metadata_v49": {"path": str(args.metadata), "sha256": fix_v5.sha(args.metadata)},
            "external_pairs": {
                "path": str(args.external_pairs),
                "sha256": fix_v5.sha(args.external_pairs),
            },
            "tvpl_train": {"path": str(args.tvpl), "sha256": fix_v5.sha(args.tvpl)},
        },
        "parameters": {
            "min_query_words": MIN_QUERY_WORDS,
            "min_unit_words": MIN_UNIT_WORDS,
            "max_positive_articles": MAX_POSITIVE_ARTICLES,
            "min_bkai_coverage": MIN_BKAI_COV,
            "min_tvpl_shared": MIN_TVPL_SHARED,
            "min_tvpl_coverage": MIN_TVPL_COV,
            "min_vle_coverage": MIN_VLE_COV,
            "cap_per_article": args.cap_per_article,
            "syn_target": args.syn_target,
            "seed": args.seed,
            "fn_backfill_inherited_from": "mixall_v5 (fn_remaining=0, zero mutation on kept rows)",
        },
        "external_filter_dropped": dict(sorted(ext_dropped.items())),
        "external_selected_stats": ext_stats,
        "synthetic_selected_stats": {
            "pool_total": len(syn_pool),
            "pool_distinct_articles": syn_all_arts,
            "kept": len(kept_syn),
            "covered_distinct_articles": syn_art_cov,
        },
        "output_counts": {
            "total": len(out_rows),
            "train_official_qa": len(off_train),
            "train_synthetic": len(kept_syn),
            "train_external_qa": len(kept_ext),
            "dev_official_qa": len(dev_off),
            "dev_synthetic": len(dev_syn),
        },
        "files_sha256": {OUT_PAIRS_NAME: out_sha},
    }
    receipt_path = args.out_dir / OUT_RECEIPT_NAME
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(f"Đã ghi {out_pairs_path} ({len(out_rows)} dòng, sha256={out_sha})")
    print(f"Đã ghi {receipt_path}")
    print("External stats:", json.dumps(ext_stats, ensure_ascii=False))
    print("External dropped:", json.dumps(dict(sorted(ext_dropped.items())), ensure_ascii=False))
    print(f"Synthetic article coverage: {syn_art_cov}/{syn_all_arts} ({len(kept_syn)} câu)")
    print(
        "Split/Origin counts:",
        json.dumps(receipt["output_counts"], ensure_ascii=False),
    )


if __name__ == "__main__":
    main()
