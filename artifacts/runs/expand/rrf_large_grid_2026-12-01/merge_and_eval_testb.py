"""Hợp nhất đủ 30 shard siêu lưới (N=600, 180.901 w x 60 k x 4 hệ = 43.416.240 cấu hình) từ Kaggle CPU,
kiểm lineage, tính 5-fold CV trên dev_b (400 câu) và chấm chính xác trên test_b (1.155 câu).
"""

from __future__ import annotations

import collections
import json
import sys
import time
from math import gcd
from pathlib import Path

import numpy as np

REPO = Path("/home/sin235/Projects/TLCN")
sys.path[:0] = [str(REPO / "src"), str(REPO / "scripts/official_v2")]

import gold_ext_llm as ge
import score_rankings as sr

from labor_law_rag.official.combined import (
    drop_masked,
    graph_extend,
    paired_diff,
    score_ranking,
)
from labor_law_rag.official.evaluate import rrf
from labor_law_rag.official.exact_reference import ExactReference

ROOT = REPO / "data/processed/official_v2/2026-11-18_r9"
BASE = REPO / "artifacts/runs/expand"
RUN_DIR = BASE / "rrf_large_grid_2026-12-01"
PLAN_PATH = RUN_DIR / "plan_mega.json"
OUT_DIR = RUN_DIR / "outputs_mega"
FINAL_JSON = RUN_DIR / "final_results_mega.json"

N_SIMPLEX = 600
TAGS = ("base", "aiteamvn", "mmbert", "p1")


def load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def build_simplex_grid(n: int) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    ints: list[tuple[int, int, int]] = []
    for ie in range(n + 1):
        for id_ in range(n + 1 - ie):
            ib = n - ie - id_
            ints.append((ie, id_, ib))
    W = np.array(ints, dtype=np.float64).T / float(n)
    return W, ints


def simplify_ratio(w: tuple[int, int, int]) -> str:
    g = gcd(gcd(w[0], w[1]), w[2])
    return "0:0:0" if g == 0 else f"{w[0] // g}:{w[1] // g}:{w[2] // g}"


def mrr_at_k(ranked: list[str], gold: set[str], k: int = 10) -> float:
    for i, a in enumerate(ranked[:k], 1):
        if a in gold:
            return 1.0 / i
    return 0.0


def recall_at_k(ranked: list[str], gold: set[str], k: int) -> float:
    return len(gold & set(ranked[:k])) / len(gold)


def fuse_with_weights(
    ex: list[str], d: list[str], b: list[str], weights: tuple[int, int, int], k: int = 60
) -> list[str]:
    runs, ws = [], []
    for lst, w in ((ex, weights[0]), (d, weights[1]), (b, weights[2])):
        if w > 0:
            runs.append(lst)
            ws.append(float(w))
    return rrf(runs, k=k, weights=tuple(ws)) if runs else []


def main() -> None:
    t0 = time.time()
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    expected_sha = plan["pack_sha256"]
    shards = plan["shards"]
    k_values = sorted(plan["k_values"])
    assert len(shards) == 30 and len(k_values) == 60

    # Ánh xạ từng giá trị k về thư mục shard tương ứng và kiểm đủ 30/30 shard + khớp lineage
    k_to_dir: dict[int, Path] = {}
    missing = []
    for s in shards:
        sdir = OUT_DIR / f"s{s['shard_id']:02d}"
        rcpt_p = sdir / f"receipt_shard_{s['shard_id']:02d}.json"
        if not rcpt_p.is_file():
            missing.append((s["shard_id"], s["ks"], "thiếu receipt"))
            continue
        rcpt = json.loads(rcpt_p.read_text(encoding="utf-8"))
        if rcpt.get("pack_sha256") != expected_sha:
            raise RuntimeError(f"Shard {s['shard_id']} lệch pack_sha256!")
        for kv in s["ks"]:
            k_to_dir[kv] = sdir
            for tag in TAGS:
                if not (sdir / f"grid_{tag}_k{kv}.npz").is_file():
                    missing.append((s["shard_id"], kv, f"thiếu grid_{tag}_k{kv}.npz"))
    if missing:
        raise SystemExit(f"Chưa đủ 30/30 shard! Thiếu {len(missing)} mục: {missing[:10]}")
    print(
        f"Đã xác minh đủ 30/30 shard, 60 giá trị k (pack_sha256={expected_sha[:12]}).", flush=True
    )

    W, w_ints = build_simplex_grid(N_SIMPLEX)
    G = len(w_ints)
    assert G == 180901
    idx_321 = w_ints.index((300, 200, 100))
    idx_k60 = k_values.index(60)

    # 8 điểm lưới nhỏ cũ trên N=600
    small8_targets = [
        (3, 1, 1),
        (3, 1, 0),
        (3, 2, 1),
        (3, 2, 0),
        (3, 4, 1),
        (3, 4, 0),
        (3, 8, 1),
        (3, 8, 0),
    ]
    small8_g = []
    for te, td, tb in small8_targets:
        s = te + td + tb
        tgt = np.array([te / s, td / s, tb / s])
        small8_g.append(int(np.argmin(np.sum((W - tgt[:, None]) ** 2, axis=0))))

    old_small_best = {
        "base": (60, (3, 2, 0)),
        "aiteamvn": (60, (3, 4, 1)),
        "mmbert": (60, (3, 2, 1)),
        "p1": (60, (3, 8, 1)),
    }

    dev_summary: dict[str, dict] = {}
    chosen_specs: dict[str, dict[str, tuple[int, tuple[int, int, int]]]] = {}

    for tag in TAGS:
        t_tag = time.time()
        fr10 = np.zeros((len(k_values), 5, G), dtype=np.float32)
        fmrr = np.zeros((len(k_values), 5, G), dtype=np.float32)
        fr100 = np.zeros((len(k_values), 5, G), dtype=np.float32)
        fold_sizes = None
        for ki, kv in enumerate(k_values):
            z = np.load(k_to_dir[kv] / f"grid_{tag}_k{kv}.npz")
            fr10[ki] = z["fold_r10"]
            fmrr[ki] = z["fold_mrr"]
            fr100[ki] = z["fold_r100"]
            fold_sizes = z["fold_sizes"].astype(np.float64)
        assert fold_sizes is not None
        fw = fold_sizes / fold_sizes.sum()

        mean_r10 = np.tensordot(fr10, fw, axes=([1], [0]))  # (60, 180901)
        mean_mrr = np.tensordot(fmrr, fw, axes=([1], [0]))
        mean_r100 = np.tensordot(fr100, fw, axes=([1], [0]))

        def pick_best(
            m_p: np.ndarray, m_s: np.ndarray, m_t: np.ndarray, k_idxs: list[int]
        ) -> tuple[int, int]:
            # Tìm giá trị cực đại toàn cục rồi phá hòa theo (m_s, m_t)
            sub_max = max(float(m_p[ki].max()) for ki in k_idxs)
            best_key = (-1.0, -1.0, -1.0)
            best_pair = (k_idxs[0], 0)
            for ki in k_idxs:
                cands = np.where(m_p[ki] >= sub_max - 1e-7)[0]
                for gi in cands:
                    key = (
                        round(float(m_p[ki, gi]), 7),
                        round(float(m_s[ki, gi]), 7),
                        round(float(m_t[ki, gi]), 7),
                    )
                    if key > best_key:
                        best_key = key
                        best_pair = (ki, int(gi))
            return best_pair

        _, g_k60_r10 = pick_best(mean_r10, mean_r100, mean_mrr, [idx_k60])
        _, g_k60_r100 = pick_best(mean_r100, mean_r10, mean_mrr, [idx_k60])
        _, g_k60_mrr = pick_best(mean_mrr, mean_r10, mean_r100, [idx_k60])

        # Plateau 0.5% trên đơn hình k=60 (180.901 điểm)
        r10_k60 = mean_r10[idx_k60]
        pmask60 = r10_k60 >= (r10_k60.max() - 0.005)
        centroid60 = W[:, pmask60].mean(axis=1)
        g_k60_plateau = int(np.argmin(np.sum((W - centroid60[:, None]) ** 2, axis=0)))

        # Toàn bộ siêu lưới 4D (60 x 180.901 = 10.854.060 cấu hình)
        k_4d_r10, g_4d_r10 = pick_best(mean_r10, mean_r100, mean_mrr, list(range(len(k_values))))
        k_4d_r100, g_4d_r100 = pick_best(mean_r100, mean_r10, mean_mrr, list(range(len(k_values))))
        k_4d_mrr, g_4d_mrr = pick_best(mean_mrr, mean_r10, mean_r100, list(range(len(k_values))))

        # Plateau 0.5% trên siêu lưới 4D (chọn trung vị log-k và centroid trọng số)
        pmask4d = mean_r10 >= (mean_r10.max() - 0.005)
        p_ks, p_gs = np.where(pmask4d)
        med_k_idx = int(np.round(np.median(p_ks)))
        cent4d = (
            W[:, pmask4d[med_k_idx]].mean(axis=1)
            if pmask4d[med_k_idx].any()
            else W[:, p_gs].mean(axis=1)
        )
        g_4d_plateau = int(np.argmin(np.sum((W - cent4d[:, None]) ** 2, axis=0)))

        # 5-fold CV out-of-fold trên dev_b: 8 điểm vs 180.901 (k=60) vs 10.854.060 (4D)
        cv_s8_r10, cv_k60_r10, cv_4d_r10 = [], [], []
        cv_s8_r100, cv_k60_r100, cv_4d_r100 = [], [], []
        fold_picks_k60, fold_picks_4d = [], []
        for fi in range(5):
            tr_folds = [j for j in range(5) if j != fi]
            tr_s8 = fr10[idx_k60, tr_folds][:, small8_g].mean(axis=0)
            cv_s8_r10.append(float(fr10[idx_k60, fi, small8_g[int(np.argmax(tr_s8))]]))

            tr_k60 = fr10[idx_k60, tr_folds].mean(axis=0)
            bk60 = int(np.argmax(tr_k60))
            fold_picks_k60.append(simplify_ratio(w_ints[bk60]))
            cv_k60_r10.append(float(fr10[idx_k60, fi, bk60]))

            tr_4d = fr10[:, tr_folds, :].mean(axis=1)
            bk, bg = divmod(int(np.argmax(tr_4d)), G)
            fold_picks_4d.append(f"k={k_values[bk]} {simplify_ratio(w_ints[bg])}")
            cv_4d_r10.append(float(fr10[bk, fi, bg]))

            tr_s8_100 = fr100[idx_k60, tr_folds][:, small8_g].mean(axis=0)
            cv_s8_r100.append(float(fr100[idx_k60, fi, small8_g[int(np.argmax(tr_s8_100))]]))
            tr_k60_100 = fr100[idx_k60, tr_folds].mean(axis=0)
            cv_k60_r100.append(float(fr100[idx_k60, fi, int(np.argmax(tr_k60_100))]))
            tr_4d_100 = fr100[:, tr_folds, :].mean(axis=1)
            bk100, bg100 = divmod(int(np.argmax(tr_4d_100)), G)
            cv_4d_r100.append(float(fr100[bk100, fi, bg100]))

        by_k = {}
        for ki, kv in enumerate(k_values):
            gr10 = int(np.argmax(mean_r10[ki]))
            gr100 = int(np.argmax(mean_r100[ki]))
            by_k[str(kv)] = {
                "best_r10": round(float(mean_r10[ki, gr10]), 5),
                "best_r10_ratio": simplify_ratio(w_ints[gr10]),
                "best_r10_w": list(w_ints[gr10]),
                "best_r100_fused": round(float(mean_r100[ki, gr100]), 5),
                "best_r100_ratio": simplify_ratio(w_ints[gr100]),
                "r10_at_321": round(float(mean_r10[ki, idx_321]), 5),
            }

        # Lưu bề mặt độ phân giải N=30 (496 điểm) ở k=60 để vẽ ternary heatmap
        surface_k60_n30 = []
        for gi, (ie, id_, ib) in enumerate(w_ints):
            if ie % 20 == 0 and id_ % 20 == 0 and ib % 20 == 0:
                surface_k60_n30.append(
                    {
                        "w": [ie // 20, id_ // 20, ib // 20],
                        "R@10": round(float(mean_r10[idx_k60, gi]), 5),
                        "R@100": round(float(mean_r100[idx_k60, gi]), 5),
                        "MRR@10": round(float(mean_mrr[idx_k60, gi]), 5),
                    }
                )

        chosen_specs[tag] = {
            "fixed_321": (60, (300, 200, 100)),
            "old_small8": old_small_best[tag],
            "k60_r10": (60, w_ints[g_k60_r10]),
            "k60_plateau": (60, w_ints[g_k60_plateau]),
            "k60_r100": (60, w_ints[g_k60_r100]),
            "k60_mrr": (60, w_ints[g_k60_mrr]),
            "grid4d_r10": (k_values[k_4d_r10], w_ints[g_4d_r10]),
            "grid4d_plateau": (k_values[med_k_idx], w_ints[g_4d_plateau]),
            "grid4d_r100": (k_values[k_4d_r100], w_ints[g_4d_r100]),
            "grid4d_mrr": (k_values[k_4d_mrr], w_ints[g_4d_mrr]),
        }

        dev_summary[tag] = {
            "fixed_321_dev": {
                "R@10": float(mean_r10[idx_k60, idx_321]),
                "R@100_fused": float(mean_r100[idx_k60, idx_321]),
                "MRR@10": float(mean_mrr[idx_k60, idx_321]),
            },
            "k60_r10_dev": {
                "k": 60,
                "w_600": list(w_ints[g_k60_r10]),
                "ratio": simplify_ratio(w_ints[g_k60_r10]),
                "R@10": float(mean_r10[idx_k60, g_k60_r10]),
                "R@100_fused": float(mean_r100[idx_k60, g_k60_r10]),
                "MRR@10": float(mean_mrr[idx_k60, g_k60_r10]),
            },
            "k60_plateau_0p5pct": {
                "n_points": int(pmask60.sum()),
                "pct_simplex": float(pmask60.mean()),
                "centroid": [round(float(x), 4) for x in centroid60],
                "nearest_ratio": simplify_ratio(w_ints[g_k60_plateau]),
                "R@10": float(mean_r10[idx_k60, g_k60_plateau]),
                "R@100_fused": float(mean_r100[idx_k60, g_k60_plateau]),
                "MRR@10": float(mean_mrr[idx_k60, g_k60_plateau]),
            },
            "k60_r100_dev": {
                "k": 60,
                "w_600": list(w_ints[g_k60_r100]),
                "ratio": simplify_ratio(w_ints[g_k60_r100]),
                "R@10": float(mean_r10[idx_k60, g_k60_r100]),
                "R@100_fused": float(mean_r100[idx_k60, g_k60_r100]),
                "MRR@10": float(mean_mrr[idx_k60, g_k60_r100]),
            },
            "grid4d_r10_dev": {
                "k": k_values[k_4d_r10],
                "w_600": list(w_ints[g_4d_r10]),
                "ratio": simplify_ratio(w_ints[g_4d_r10]),
                "R@10": float(mean_r10[k_4d_r10, g_4d_r10]),
                "R@100_fused": float(mean_r100[k_4d_r10, g_4d_r10]),
                "MRR@10": float(mean_mrr[k_4d_r10, g_4d_r10]),
            },
            "grid4d_plateau_0p5pct": {
                "n_points": int(pmask4d.sum()),
                "pct_4d": float(pmask4d.mean()),
                "k_min": int(k_values[p_ks.min()]),
                "k_med": int(k_values[med_k_idx]),
                "k_max": int(k_values[p_ks.max()]),
                "nearest_ratio": simplify_ratio(w_ints[g_4d_plateau]),
                "R@10": float(mean_r10[med_k_idx, g_4d_plateau]),
            },
            "grid4d_r100_dev": {
                "k": k_values[k_4d_r100],
                "w_600": list(w_ints[g_4d_r100]),
                "ratio": simplify_ratio(w_ints[g_4d_r100]),
                "R@10": float(mean_r10[k_4d_r100, g_4d_r100]),
                "R@100_fused": float(mean_r100[k_4d_r100, g_4d_r100]),
                "MRR@10": float(mean_mrr[k_4d_r100, g_4d_r100]),
            },
            "dev_5fold_cv_oof": {
                "R@10_fixed321": float(mean_r10[idx_k60, idx_321]),
                "R@10_small8": float(np.mean(cv_s8_r10)),
                "R@10_k60_180901": float(np.mean(cv_k60_r10)),
                "R@10_4d_10854060": float(np.mean(cv_4d_r10)),
                "R@100_small8": float(np.mean(cv_s8_r100)),
                "R@100_k60_180901": float(np.mean(cv_k60_r100)),
                "R@100_4d_10854060": float(np.mean(cv_4d_r100)),
                "fold_picks_k60": fold_picks_k60,
                "fold_picks_4d": fold_picks_4d,
            },
            "by_k": by_k,
            "surface_k60_n30": surface_k60_n30,
        }
        print(
            f"[DEV {tag:8s}] ({time.time() - t_tag:.1f}s) 321={mean_r10[idx_k60, idx_321]:.4f} | "
            f"k60_R10={simplify_ratio(w_ints[g_k60_r10])} ({mean_r10[idx_k60, g_k60_r10]:.4f}) | "
            f"4D_R10=k{k_values[k_4d_r10]} {simplify_ratio(w_ints[g_4d_r10])} ({mean_r10[k_4d_r10, g_4d_r10]:.4f}) | "
            f"CV5_R10(s8={np.mean(cv_s8_r10):.4f}, k60={np.mean(cv_k60_r10):.4f}, 4D={np.mean(cv_4d_r10):.4f})",
            flush=True,
        )

    # 3. Đánh giá CHÍNH XÁC trên test_b (1.155 câu)
    print("\n=== Đánh giá chính xác trên test_b (1.155 câu) ===", flush=True)
    test_rows = load_jsonl(ROOT / "datasets/test_b.jsonl")
    assert len(test_rows) == 1155

    g_dir = BASE / "gold_ext_2026-11-25"
    f_dir = BASE / "gold_ext_2026-11-26_fill"
    verdict = ge.verdicts_of(g_dir / "results_ag_gemini-4-hydrogen-high.jsonl")
    verdict.update(ge.verdicts_of(f_dir / "results_ag_gemini-4-hydrogen-high.jsonl"))
    cands = {r["query_id"]: r for r in load_jsonl(g_dir / "candidates.jsonl")}
    for r in load_jsonl(f_dir / "candidates.jsonl"):
        cands[r["query_id"]]["candidates"] = list(
            set(cands[r["query_id"]]["candidates"]) | set(r["candidates"])
        )
    ext_gold_map = {
        r["query_id"]: set(r["gold"])
        | (
            {
                a
                for a in cands[r["query_id"]]["candidates"]
                if verdict.get((r["query_id"], a)) == "can_cu"
            }
            - set(r["gold"])
        )
        for r in test_rows
    }

    e_dir = BASE / "eval_combined_2026-11-23"
    q2_dir = BASE / "eval_q2_2026-11-24"
    bm25 = sr.read_rankings(e_dir / "inputs_r9_v2/bm25_rankings.jsonl.gz")
    dense = {
        "base": sr.read_rankings(e_dir / "output_v2/out/rank/dense_rankings_base.jsonl.gz"),
        "aiteamvn": sr.read_rankings(q2_dir / "output/out/rank/dense_rankings_aiteamvn.jsonl.gz"),
        "mmbert": sr.read_rankings(
            q2_dir / "output_mmbert/out/rank/dense_rankings_mmbert_r9_step450.jsonl.gz"
        ),
        "p1": sr.read_rankings(q2_dir / "output/out/rank/dense_rankings_p1_r9_step360.jsonl.gz"),
    }
    exact = ExactReference(ROOT)
    neighbors = sr.read_neighbors(ROOT)
    graph_ctx = sr.GraphContext(ROOT)

    test_per_q = {
        tag: {spec: collections.defaultdict(list) for spec in chosen_specs[tag]} for tag in TAGS
    }
    test_unj = {tag: collections.Counter() for tag in TAGS}

    for r in test_rows:
        q = r["query_id"]
        mask = r.get("mask", ())
        gold = set(r["gold"])
        ext = ext_gold_map[q]
        b = drop_masked(bm25[q], mask)
        ex = exact.refs(r["query"], r["query_time"], temporal=True, mask=mask)
        for tag in TAGS:
            d = drop_masked(dense[tag][q], mask)
            cache: dict[tuple[int, str], dict] = {}
            for spec, (k_rrf, w_t) in chosen_specs[tag].items():
                ck = (k_rrf, simplify_ratio(w_t))
                if ck not in cache:
                    fused = fuse_with_weights(ex, d, b, w_t, k=k_rrf)
                    near = graph_ctx.candidates(r, fused, 10, mask)
                    ranked = graph_extend(fused, near, 10)
                    sc = score_ranking(ranked, gold, neighbors, ks=(5, 10, 20, 50, 100))
                    miss = sum((q, a) not in verdict and a not in gold for a in ranked[:10])
                    cache[ck] = {
                        "R@5": sc["R@5 credited"],
                        "R@10": sc["R@10 credited"],
                        "R@20": sc["R@20 credited"],
                        "R@50": sc["R@50 credited"],
                        "R@100": sc["R@100 credited"],
                        "MRR@10": mrr_at_k(ranked, gold, 10),
                        "R@10 ext": recall_at_k(ranked, ext, 10),
                        "miss": miss,
                    }
                res = cache[ck]
                m = test_per_q[tag][spec]
                for mk in ("R@5", "R@10", "R@20", "R@50", "R@100", "MRR@10", "R@10 ext"):
                    m[mk].append(res[mk])
                test_unj[tag][spec] += res["miss"]

    test_summary: dict[str, dict] = {}
    test_pairs_within: dict[str, dict] = {}
    for tag in TAGS:
        test_summary[tag] = {}
        print(f"\n--- TEST_B (1.155 câu): {tag} ---", flush=True)
        for spec, (k_rrf, w_t) in chosen_specs[tag].items():
            m = test_per_q[tag][spec]
            summ = {mk: sum(vs) / len(vs) for mk, vs in m.items()}
            summ["k"] = k_rrf
            summ["w"] = list(w_t)
            summ["ratio"] = simplify_ratio(w_t)
            summ["unjudged_pct"] = test_unj[tag][spec] / (len(test_rows) * 10)
            test_summary[tag][spec] = summ
            print(
                f"  {spec:15s} (k={k_rrf:4d}, {simplify_ratio(w_t):13s}): "
                f"R@10={summ['R@10']:.4f}  MRR@10={summ['MRR@10']:.4f}  "
                f"R@100={summ['R@100']:.4f}  R@10_ext={summ['R@10 ext']:.4f} (unj={summ['unjudged_pct'] * 100:.1f}%)",
                flush=True,
            )
        test_pairs_within[tag] = {}
        for spec in (
            "old_small8",
            "k60_r10",
            "k60_plateau",
            "k60_r100",
            "grid4d_r10",
            "grid4d_plateau",
            "grid4d_r100",
        ):
            test_pairs_within[tag][f"{spec}_minus_fixed321"] = {
                mk: paired_diff(test_per_q[tag][spec][mk], test_per_q[tag]["fixed_321"][mk])
                for mk in ("R@10", "MRR@10", "R@100", "R@10 ext")
            }
            if spec != "old_small8":
                test_pairs_within[tag][f"{spec}_minus_oldsmall8"] = {
                    mk: paired_diff(test_per_q[tag][spec][mk], test_per_q[tag]["old_small8"][mk])
                    for mk in ("R@10", "MRR@10", "R@100", "R@10 ext")
                }

    between_systems = {}
    for spec in ("k60_r10", "k60_plateau", "grid4d_r10", "grid4d_plateau", "grid4d_r100"):
        between_systems[spec] = {}
        for a, b in (
            ("p1", "mmbert"),
            ("p1", "aiteamvn"),
            ("p1", "base"),
            ("mmbert", "aiteamvn"),
            ("aiteamvn", "base"),
        ):
            between_systems[spec][f"{a}_minus_{b}"] = {
                mk: paired_diff(test_per_q[a][spec][mk], test_per_q[b][spec][mk])
                for mk in ("R@10", "MRR@10", "R@100", "R@10 ext")
            }

    out = {
        "n_dev_b": 400,
        "n_test_b": len(test_rows),
        "n_simplex": N_SIMPLEX,
        "n_simplex_points": G,
        "k_values": k_values,
        "total_configs_per_system": len(k_values) * G,
        "total_configs_all_4_systems": 4 * len(k_values) * G,
        "pack_sha256": expected_sha,
        "elapsed_sec": round(time.time() - t0, 2),
        "dev_summary": dev_summary,
        "test_summary": test_summary,
        "test_pairs_within_system": test_pairs_within,
        "test_pairs_between_systems": between_systems,
    }
    FINAL_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nĐã xuất kết quả hợp nhất -> {FINAL_JSON} ({time.time() - t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
