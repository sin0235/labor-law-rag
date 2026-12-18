"""Chấm nhanh kết quả k=60 trên đơn hình N=240 (29.161 điểm) từ Kaggle (phctontrn/tlcn-rrf-grid-k060) trên dev_b và test_b."""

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
NPZ_DIR = RUN_DIR / "check_n240/out"
OUT_JSON = RUN_DIR / "k60_n240_results.json"

N_SIMPLEX = 240
TAGS = ("base", "aiteamvn", "mmbert", "p1")


def load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def build_simplex_grid(n: int) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    ints = [(ie, id_, n - ie - id_) for ie in range(n + 1) for id_ in range(n + 1 - ie)]
    return np.array(ints, dtype=np.float64).T / float(n), ints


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
    ex: list[str], d: list[str], b: list[str], weights: tuple[int, int, int]
) -> list[str]:
    runs, ws = [], []
    for lst, w in ((ex, weights[0]), (d, weights[1]), (b, weights[2])):
        if w > 0:
            runs.append(lst)
            ws.append(float(w))
    return rrf(runs, k=60, weights=tuple(ws)) if runs else []


def main() -> None:
    t0 = time.time()
    W, w_ints = build_simplex_grid(N_SIMPLEX)
    G = len(w_ints)
    idx_321 = w_ints.index((120, 80, 40))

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
    small8_g = [
        int(np.argmin(np.sum((W - (np.array(t) / sum(t))[:, None]) ** 2, axis=0)))
        for t in small8_targets
    ]
    old_small_best = {
        "base": (3, 2, 0),
        "aiteamvn": (3, 4, 1),
        "mmbert": (3, 2, 1),
        "p1": (3, 8, 1),
    }

    dev_summary = {}
    chosen: dict[str, dict[str, tuple[int, int, int]]] = {}

    for tag in TAGS:
        z = np.load(NPZ_DIR / f"grid_{tag}_k60.npz")
        fr10 = z["fold_r10"].astype(np.float64)
        fmrr = z["fold_mrr"].astype(np.float64)
        fr100 = z["fold_r100"].astype(np.float64)
        fw = z["fold_sizes"].astype(np.float64)
        fw /= fw.sum()

        mr10 = fw @ fr10
        mmrr = fw @ fmrr
        mr100 = fw @ fr100

        def pick(mp: np.ndarray, ms: np.ndarray, mt: np.ndarray) -> int:
            mx = float(mp.max())
            cands = np.where(mp >= mx - 1e-7)[0]
            return int(
                max(
                    cands,
                    key=lambda i: (
                        round(float(mp[i]), 7),
                        round(float(ms[i]), 7),
                        round(float(mt[i]), 7),
                    ),
                )
            )

        g_r10 = pick(mr10, mr100, mmrr)
        g_r100 = pick(mr100, mr10, mmrr)
        g_mrr = pick(mmrr, mr10, mr100)

        # Plateau trong khoảng 0,5% so đỉnh R@10 và R@100
        pmask10 = mr10 >= (mr10.max() - 0.005)
        cent10 = W[:, pmask10].mean(axis=1)
        g_plat10 = int(np.argmin(np.sum((W - cent10[:, None]) ** 2, axis=0)))

        pmask100 = mr100 >= (mr100.max() - 0.005)
        cent100 = W[:, pmask100].mean(axis=1)
        g_plat100 = int(np.argmin(np.sum((W - cent100[:, None]) ** 2, axis=0)))

        # 5-fold CV out-of-fold trên dev_b: so lưới nhỏ 8 điểm vs đơn hình 29.161 điểm vs plateau 0.5%
        cv_s8, cv_full, cv_plat = [], [], []
        fold_picks = []
        for fi in range(5):
            tr = [j for j in range(5) if j != fi]
            tr_s8 = fr10[tr][:, small8_g].mean(axis=0)
            cv_s8.append(float(fr10[fi, small8_g[int(np.argmax(tr_s8))]]))

            tr_full = fr10[tr].mean(axis=0)
            bf = int(np.argmax(tr_full))
            fold_picks.append(simplify_ratio(w_ints[bf]))
            cv_full.append(float(fr10[fi, bf]))

            pm = tr_full >= (tr_full.max() - 0.005)
            c = W[:, pm].mean(axis=1)
            bp = int(np.argmin(np.sum((W - c[:, None]) ** 2, axis=0)))
            cv_plat.append(float(fr10[fi, bp]))

        chosen[tag] = {
            "fixed_321": (120, 80, 40),
            "old_small8": old_small_best[tag],
            "simplex_r10": w_ints[g_r10],
            "simplex_plat10": w_ints[g_plat10],
            "simplex_r100": w_ints[g_r100],
            "simplex_plat100": w_ints[g_plat100],
            "simplex_mrr": w_ints[g_mrr],
        }
        dev_summary[tag] = {
            "fixed_321": {
                "R@10": float(mr10[idx_321]),
                "MRR@10": float(mmrr[idx_321]),
                "R@100_fused": float(mr100[idx_321]),
            },
            "simplex_r10": {
                "w": list(w_ints[g_r10]),
                "ratio": simplify_ratio(w_ints[g_r10]),
                "w_norm": [round(x / N_SIMPLEX, 4) for x in w_ints[g_r10]],
                "R@10": float(mr10[g_r10]),
                "MRR@10": float(mmrr[g_r10]),
                "R@100_fused": float(mr100[g_r10]),
            },
            "simplex_plat10": {
                "n_pts": int(pmask10.sum()),
                "pct": round(float(pmask10.mean() * 100), 2),
                "centroid": [round(float(x), 4) for x in cent10],
                "ratio": simplify_ratio(w_ints[g_plat10]),
                "R@10": float(mr10[g_plat10]),
                "MRR@10": float(mmrr[g_plat10]),
                "R@100_fused": float(mr100[g_plat10]),
            },
            "simplex_r100": {
                "w": list(w_ints[g_r100]),
                "ratio": simplify_ratio(w_ints[g_r100]),
                "w_norm": [round(x / N_SIMPLEX, 4) for x in w_ints[g_r100]],
                "R@10": float(mr10[g_r100]),
                "MRR@10": float(mmrr[g_r100]),
                "R@100_fused": float(mr100[g_r100]),
            },
            "simplex_plat100": {
                "n_pts": int(pmask100.sum()),
                "pct": round(float(pmask100.mean() * 100), 2),
                "centroid": [round(float(x), 4) for x in cent100],
                "ratio": simplify_ratio(w_ints[g_plat100]),
                "R@10": float(mr10[g_plat100]),
                "MRR@10": float(mmrr[g_plat100]),
                "R@100_fused": float(mr100[g_plat100]),
            },
            "simplex_mrr": {
                "w": list(w_ints[g_mrr]),
                "ratio": simplify_ratio(w_ints[g_mrr]),
                "w_norm": [round(x / N_SIMPLEX, 4) for x in w_ints[g_mrr]],
                "R@10": float(mr10[g_mrr]),
                "MRR@10": float(mmrr[g_mrr]),
                "R@100_fused": float(mr100[g_mrr]),
            },
            "cv5_oof_r10": {
                "fixed_321": float(mr10[idx_321]),
                "small8": float(np.mean(cv_s8)),
                "simplex_argmax": float(np.mean(cv_full)),
                "simplex_plateau": float(np.mean(cv_plat)),
                "fold_picks": fold_picks,
            },
        }
        print(
            f"[DEV {tag:8s}] 321={mr10[idx_321]:.4f} | argmax={simplify_ratio(w_ints[g_r10])} ({mr10[g_r10]:.4f}) | "
            f"plat10={simplify_ratio(w_ints[g_plat10])} ({mr10[g_plat10]:.4f}, {pmask10.mean() * 100:.1f}% đơn hình) | "
            f"CV5(s8={np.mean(cv_s8):.4f}, argmax={np.mean(cv_full):.4f}, plat={np.mean(cv_plat):.4f})",
            flush=True,
        )

    # Đánh giá chính xác trên test_b (1.155 câu)
    test_rows = load_jsonl(ROOT / "datasets/test_b.jsonl")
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

    per_q = {tag: {spec: collections.defaultdict(list) for spec in chosen[tag]} for tag in TAGS}
    unj = {tag: collections.Counter() for tag in TAGS}

    for r in test_rows:
        q = r["query_id"]
        mask = r.get("mask", ())
        gold = set(r["gold"])
        ext = ext_gold_map[q]
        b = drop_masked(bm25[q], mask)
        ex = exact.refs(r["query"], r["query_time"], temporal=True, mask=mask)
        for tag in TAGS:
            d = drop_masked(dense[tag][q], mask)
            cache = {}
            for spec, wt in chosen[tag].items():
                ck = simplify_ratio(wt)
                if ck not in cache:
                    fused = fuse_with_weights(ex, d, b, wt)
                    near = graph_ctx.candidates(r, fused, 10, mask)
                    ranked = graph_extend(fused, near, 10)
                    sc = score_ranking(ranked, gold, neighbors, ks=(10, 100))
                    miss = sum((q, a) not in verdict and a not in gold for a in ranked[:10])
                    cache[ck] = {
                        "R@10": sc["R@10 credited"],
                        "R@100": sc["R@100 credited"],
                        "MRR@10": mrr_at_k(ranked, gold, 10),
                        "R@10 ext": recall_at_k(ranked, ext, 10),
                        "miss": miss,
                    }
                res = cache[ck]
                for mk in ("R@10", "R@100", "MRR@10", "R@10 ext"):
                    per_q[tag][spec][mk].append(res[mk])
                unj[tag][spec] += res["miss"]

    test_summary = {}
    pairs_within = {}
    print("\n=== TEST_B (1.155 câu, k=60, có graph_extend D=10 E=10) ===")
    for tag in TAGS:
        test_summary[tag] = {}
        pairs_within[tag] = {}
        print(f"\n--- {tag} ---")
        for spec, wt in chosen[tag].items():
            m = per_q[tag][spec]
            s_w = sum(wt)
            summ = {
                "ratio": simplify_ratio(wt),
                "w_norm": [round(x / s_w, 3) for x in wt],
                "R@10": sum(m["R@10"]) / len(m["R@10"]),
                "MRR@10": sum(m["MRR@10"]) / len(m["MRR@10"]),
                "R@100": sum(m["R@100"]) / len(m["R@100"]),
                "R@10 ext": sum(m["R@10 ext"]) / len(m["R@10 ext"]),
                "unj_pct": unj[tag][spec] / (len(test_rows) * 10),
            }
            test_summary[tag][spec] = summ
            if spec != "fixed_321":
                pd = paired_diff(m["R@10"], per_q[tag]["fixed_321"]["R@10"])
                pairs_within[tag][f"{spec}_minus_321"] = {
                    mk: paired_diff(m[mk], per_q[tag]["fixed_321"][mk])
                    for mk in ("R@10", "MRR@10", "R@100", "R@10 ext")
                }
                if spec != "old_small8":
                    pairs_within[tag][f"{spec}_minus_small8"] = {
                        mk: paired_diff(m[mk], per_q[tag]["old_small8"][mk])
                        for mk in ("R@10", "MRR@10", "R@100", "R@10 ext")
                    }
                ci_str = f"ΔR@10={pd['diff']:+.4f} [{pd['lo']:+.4f}; {pd['hi']:+.4f}]"
            else:
                ci_str = "(gốc)"
            print(
                f"  {spec:15s} {summ['ratio']:11s} {summ['w_norm']!s:22s} | "
                f"R@10={summ['R@10']:.4f} ({ci_str}) | MRR={summ['MRR@10']:.4f} | "
                f"R@100={summ['R@100']:.4f} | MR={summ['R@10 ext']:.4f} (unj {summ['unj_pct'] * 100:.1f}%)"
            )

    between = {}
    for spec in ("simplex_r10", "simplex_plat10", "simplex_r100"):
        between[spec] = {
            f"{a}_minus_{b}": {
                mk: paired_diff(per_q[a][spec][mk], per_q[b][spec][mk])
                for mk in ("R@10", "MRR@10", "R@100")
            }
            for a, b in (("p1", "mmbert"), ("p1", "aiteamvn"), ("p1", "base"))
        }

    OUT_JSON.write_text(
        json.dumps(
            {
                "k": 60,
                "n_simplex": N_SIMPLEX,
                "n_points": G,
                "dev_summary": dev_summary,
                "test_summary": test_summary,
                "pairs_within": pairs_within,
                "between_systems": between,
                "elapsed_sec": round(time.time() - t0, 2),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nLưu kết quả -> {OUT_JSON} ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
