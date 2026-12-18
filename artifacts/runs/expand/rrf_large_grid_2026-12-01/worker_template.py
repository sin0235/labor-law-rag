"""Worker chạy lưới RRF cực lớn trên Kaggle CPU (mỗi shard xử lý một danh sách cặp (tag, k) trên 29.161 điểm đơn hình N=240)."""

from __future__ import annotations

import concurrent.futures
import gzip
import hashlib
import json
import os
import time
from math import gcd
from pathlib import Path

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import numpy as np

# === CẤU HÌNH SHARD (sẽ được điền bởi builder) ===
SHARD_ID = __SHARD_ID__
TASKS = __TASKS__  # list[tuple[str, int]], vd: [("p1", 60), ("mmbert", 60)]
N_SIMPLEX = 600
N_FOLDS = 5
EXPECTED_PACK_SHA256 = __EXPECTED_PACK_SHA256__
W_BATCH = 4096


def find_pack_file() -> Path:
    candidates = [
        Path("/kaggle/input/tlcn-rrf-grid-devb-r9"),
        Path("/kaggle/input/datasets/phctontrn/tlcn-rrf-grid-devb-r9"),
        Path("artifacts/runs/expand/rrf_large_grid_2026-12-01/dataset"),
    ]
    for p in candidates:
        for name in ("dev_b_pack.json", "dev_b_pack.json.gz"):
            if (p / name).is_file():
                return p / name
    ki = Path("/kaggle/input")
    if ki.is_dir():
        for name in ("dev_b_pack.json", "dev_b_pack.json.gz"):
            for f in ki.rglob(name):
                return f
    raise FileNotFoundError("Không tìm thấy dev_b_pack.json(.gz) trong /kaggle/input")


def load_pack_and_sha(path: Path) -> tuple[dict, str]:
    raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def build_simplex_grid(n: int) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    ints: list[tuple[int, int, int]] = []
    for ie in range(n + 1):
        for id_ in range(n + 1 - ie):
            ib = n - ie - id_
            ints.append((ie, id_, ib))
    W = np.array(ints, dtype=np.float64).T / float(n)  # (3, G)
    return W, ints


def pareto_keep_mask(X: np.ndarray, top_k: int) -> np.ndarray:
    """Lọc Pareto chính xác 100%: bỏ các hàng chắc chắn không thể vào top_k ở bất kỳ trọng số w >= 0 nào.

    Hàng j chắc chắn đứng trước hàng i (với mọi w >= 0 mà score(i, w) > 0) nếu:
    x_c[j] >= x_c[i] ở cả 3 kênh c, VÀ:
      - j < i (nhờ tie-break ổn định), HOẶC
      - với mọi kênh c mà x_c[i] > 0 thì x_c[j] > x_c[i].
    Nếu có >= top_k hàng j như vậy, hàng i không bao giờ nằm trong top_k.
    """
    M = X.shape[0]
    if M <= top_k:
        return np.ones(M, dtype=np.bool_)
    xe = X[:, 0]
    xd = X[:, 1]
    xb = X[:, 2]
    ge = (xe[:, None] >= xe[None, :]) & (xd[:, None] >= xd[None, :]) & (xb[:, None] >= xb[None, :])
    idx = np.arange(M)
    earlier = idx[:, None] < idx[None, :]
    strict_on_pos = (
        ((xe[:, None] > xe[None, :]) | (xe[None, :] == 0.0))
        & ((xd[:, None] > xd[None, :]) | (xd[None, :] == 0.0))
        & ((xb[:, None] > xb[None, :]) | (xb[None, :] == 0.0))
    )
    dom = ge & (earlier | strict_on_pos)
    np.fill_diagonal(dom, False)
    dom_count = dom.sum(axis=0)
    return dom_count < top_k


def eval_query_exact(
    ex: list[int],
    d: list[int],
    b: list[int],
    gold_equiv: list[list[int]],
    gold_strict: list[int],
    W: np.ndarray,
    k_rrf: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Tính chính xác R@10_credited, MRR@10_strict, R@100_credited cho 1 câu trên toàn bộ W (3, G)."""
    G = W.shape[1]
    r10_q = np.zeros(G, dtype=np.float32)
    mrr_q = np.zeros(G, dtype=np.float32)
    r100_q = np.zeros(G, dtype=np.float32)

    idx_of: dict[int, int] = {}
    for lst in (ex, d, b):
        for art in lst:
            if art not in idx_of:
                idx_of[art] = len(idx_of)
    M = len(idx_of)
    if M == 0:
        return r10_q, mrr_q, r100_q

    X = np.zeros((M, 3), dtype=np.float64)
    for rank, art in enumerate(ex):
        X[idx_of[art], 0] = 1.0 / (k_rrf + rank + 1)
    for rank, art in enumerate(d):
        X[idx_of[art], 1] = 1.0 / (k_rrf + rank + 1)
    for rank, art in enumerate(b):
        X[idx_of[art], 2] = 1.0 / (k_rrf + rank + 1)

    n_gold = len(gold_equiv)
    # Kiểm tra nhanh: có ứng viên gold nào tồn tại không?
    has_any = any(a in idx_of for grp in gold_equiv for a in grp) or any(
        a in idx_of for a in gold_strict
    )
    if not has_any:
        return r10_q, mrr_q, r100_q

    # Lọc Pareto chính xác cho top-10 và top-100
    keep10 = pareto_keep_mask(X, 10)
    keep100 = pareto_keep_mask(X, 100)

    # Tạo ma trận thu gọn cho top-10 (kèm giữ nguyên thứ tự hàng gốc để tie-break chuẩn!)
    pos10 = np.flatnonzero(keep10)
    map10 = {int(old): new for new, old in enumerate(pos10)}
    X10 = X[pos10]
    tie10 = (pos10.astype(np.float64) * -1e-13)[:, None]
    M10 = len(pos10)
    k10 = min(10, M10)

    grp10 = [
        np.array(
            [map10[idx_of[a]] for a in grp if a in idx_of and idx_of[a] in map10], dtype=np.int32
        )
        for grp in gold_equiv
    ]
    strict10 = [map10[idx_of[a]] for a in gold_strict if a in idx_of and idx_of[a] in map10]
    is_gold10 = np.zeros(M10, dtype=np.bool_)
    if strict10:
        is_gold10[strict10] = True

    # Tạo ma trận thu gọn cho top-100
    pos100 = np.flatnonzero(keep100)
    map100 = {int(old): new for new, old in enumerate(pos100)}
    X100 = X[pos100]
    tie100 = (pos100.astype(np.float64) * -1e-13)[:, None]
    M100 = len(pos100)
    k100 = min(100, M100)
    grp100 = [
        np.array(
            [map100[idx_of[a]] for a in grp if a in idx_of and idx_of[a] in map100], dtype=np.int32
        )
        for grp in gold_equiv
    ]

    # Xử lý theo batch trọng số W_BATCH để tối ưu L3 cache
    for g0 in range(0, G, W_BATCH):
        g1 = min(g0 + W_BATCH, G)
        Wb = W[:, g0:g1]
        bg = g1 - g0

        # --- TOP-10 (R@10 credited + MRR@10 strict) ---
        if any(len(arr) > 0 for arr in grp10) or strict10:
            S10 = X10 @ Wb
            z10 = S10 == 0.0
            S10 = S10 + tie10
            S10[z10] = -1.0

            neg10 = -S10
            if M10 > k10:
                pidx = np.argpartition(neg10, k10 - 1, axis=0)[:k10, :]
                tvals = np.take_along_axis(S10, pidx, axis=0)
                ord10 = np.argsort(-tvals, axis=0)
                top10_idx = np.take_along_axis(pidx, ord10, axis=0)
                top10_vals = np.take_along_axis(tvals, ord10, axis=0)
                thresh10 = top10_vals[k10 - 1, :]
            else:
                ord10 = np.argsort(-S10, axis=0)
                top10_idx = ord10[:k10, :]
                top10_vals = np.take_along_axis(S10, top10_idx, axis=0)
                thresh10 = np.full(bg, -0.5, dtype=np.float64)

            eff10 = np.maximum(thresh10, 0.0)
            hits10 = np.zeros(bg, dtype=np.float32)
            for idxs in grp10:
                if len(idxs) == 0:
                    continue
                gs = S10[idxs[0], :] if len(idxs) == 1 else S10[idxs, :].max(axis=0)
                hits10 += (gs >= eff10) & (gs > 0.0)
            r10_q[g0:g1] = hits10 / float(n_gold)

            if strict10:
                hmat = is_gold10[top10_idx] & (top10_vals > 0.0)
                any_h = hmat.any(axis=0)
                first_p = hmat.argmax(axis=0)
                mrr_q[g0:g1] = np.where(any_h, 1.0 / (first_p + 1.0), 0.0).astype(np.float32)

        # --- TOP-100 (R@100 credited trên fused) ---
        if any(len(arr) > 0 for arr in grp100):
            S100 = X100 @ Wb
            z100 = S100 == 0.0
            S100 = S100 + tie100
            S100[z100] = -1.0
            if M100 > k100:
                thresh100 = -np.partition(-S100, k100 - 1, axis=0)[k100 - 1, :]
            else:
                thresh100 = np.full(bg, -0.5, dtype=np.float64)
            eff100 = np.maximum(thresh100, 0.0)
            hits100 = np.zeros(bg, dtype=np.float32)
            for idxs in grp100:
                if len(idxs) == 0:
                    continue
                gs = S100[idxs[0], :] if len(idxs) == 1 else S100[idxs, :].max(axis=0)
                hits100 += (gs >= eff100) & (gs > 0.0)
            r100_q[g0:g1] = hits100 / float(n_gold)

    return r10_q, mrr_q, r100_q


# Biến toàn cục cho worker process (fork trên Linux giúp zero-copy W!)
_G_W: np.ndarray | None = None
_G_K: int = 60


def _worker_chunk(
    items: list[tuple[int, list[int], list[int], list[int], list[list[int]], list[int]]],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    assert _G_W is not None
    W = _G_W
    G = W.shape[1]
    fold_r10 = np.zeros((N_FOLDS, G), dtype=np.float64)
    fold_mrr = np.zeros((N_FOLDS, G), dtype=np.float64)
    fold_r100 = np.zeros((N_FOLDS, G), dtype=np.float64)
    for fi, ex, d, b, ge, gs in items:
        r10, mrr, r100 = eval_query_exact(ex, d, b, ge, gs, W, _G_K)
        fold_r10[fi] += r10
        fold_mrr[fi] += mrr
        fold_r100[fi] += r100
    return fold_r10, fold_mrr, fold_r100


def simplify_ratio(w: tuple[int, int, int]) -> str:
    g = gcd(gcd(w[0], w[1]), w[2])
    return "0:0:0" if g == 0 else f"{w[0] // g}:{w[1] // g}:{w[2] // g}"


def main() -> None:
    global _G_W, _G_K
    t0 = time.time()
    out_dir = (
        Path("/kaggle/working/out")
        if Path("/kaggle/working").is_dir()
        else Path("tmp_rrf_smoke_out")
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    pack_path = find_pack_file()
    pack, actual_sha = load_pack_and_sha(pack_path)
    if EXPECTED_PACK_SHA256 and actual_sha != EXPECTED_PACK_SHA256:
        raise RuntimeError(f"Sai sha256 đầu vào: {actual_sha} != {EXPECTED_PACK_SHA256}")

    print(
        f"[START] shard={SHARD_ID} tasks={TASKS} N={N_SIMPLEX} cpu={os.cpu_count()} pack={pack_path.name} sha={actual_sha[:12]}",
        flush=True,
    )
    queries = pack["queries"]
    n_q = len(queries)
    assert n_q == 400

    # Chia 5 fold cố định giống nhau trên mọi shard (seed 7)
    rng = np.random.default_rng(7)
    perm = rng.permutation(n_q)
    fold_of = np.empty(n_q, dtype=np.int32)
    fold_sizes = np.zeros(N_FOLDS, dtype=np.int32)
    for fi, idxs in enumerate(np.array_split(perm, N_FOLDS)):
        fold_of[idxs] = fi
        fold_sizes[fi] = len(idxs)

    W, w_ints = build_simplex_grid(N_SIMPLEX)
    G = W.shape[1]
    _G_W = W
    n_workers = max(1, min(os.cpu_count() or 2, 4))

    summary_tasks = []
    for task_idx, (tag, k_rrf) in enumerate(TASKS, 1):
        t_task = time.time()
        _G_K = k_rrf
        items = [
            (
                int(fold_of[i]),
                q["ex"],
                q["dense"][tag],
                q["bm25"],
                q["gold_equiv"],
                q["gold_strict"],
            )
            for i, q in enumerate(queries)
        ]
        # Chia 20 gói nhỏ để in heartbeat đều đặn
        n_chunks = 20
        chunks = [items[i::n_chunks] for i in range(n_chunks)]
        fold_r10_sum = np.zeros((N_FOLDS, G), dtype=np.float64)
        fold_mrr_sum = np.zeros((N_FOLDS, G), dtype=np.float64)
        fold_r100_sum = np.zeros((N_FOLDS, G), dtype=np.float64)

        done_chunks = 0
        with concurrent.futures.ProcessPoolExecutor(max_workers=n_workers) as pool:
            futs = [pool.submit(_worker_chunk, ch) for ch in chunks]
            for fut in concurrent.futures.as_completed(futs):
                fr10, fmrr, fr100 = fut.result()
                fold_r10_sum += fr10
                fold_mrr_sum += fmrr
                fold_r100_sum += fr100
                done_chunks += 1
                if done_chunks % 5 == 0 or done_chunks == n_chunks:
                    print(
                        f"  [HB] shard={SHARD_ID} ({task_idx}/{len(TASKS)}) tag={tag} k={k_rrf} "
                        f"chunks={done_chunks}/{n_chunks} elapsed={time.time() - t_task:.1f}s",
                        flush=True,
                    )

        # Lưu trung bình theo fold (float32, 5 x 29161) -> nén npz cực gọn
        fold_r10 = (fold_r10_sum / fold_sizes[:, None]).astype(np.float32)
        fold_mrr = (fold_mrr_sum / fold_sizes[:, None]).astype(np.float32)
        fold_r100 = (fold_r100_sum / fold_sizes[:, None]).astype(np.float32)

        mean_r10 = (fold_r10_sum.sum(axis=0) / n_q).astype(np.float64)
        mean_mrr = (fold_mrr_sum.sum(axis=0) / n_q).astype(np.float64)
        mean_r100 = (fold_r100_sum.sum(axis=0) / n_q).astype(np.float64)

        best_r10_i = int(np.argmax(mean_r10))
        best_r100_i = int(np.argmax(mean_r100))
        best_mrr_i = int(np.argmax(mean_mrr))

        npz_name = f"grid_{tag}_k{k_rrf}.npz"
        np.savez_compressed(
            out_dir / npz_name,
            fold_r10=fold_r10,
            fold_mrr=fold_mrr,
            fold_r100=fold_r100,
            fold_sizes=fold_sizes,
        )

        rec = {
            "tag": tag,
            "k": k_rrf,
            "npz": npz_name,
            "elapsed_sec": round(time.time() - t_task, 2),
            "best_r10": {
                "idx": best_r10_i,
                "w_n": list(w_ints[best_r10_i]),
                "ratio": simplify_ratio(w_ints[best_r10_i]),
                "R@10": round(float(mean_r10[best_r10_i]), 6),
                "MRR@10": round(float(mean_mrr[best_r10_i]), 6),
                "R@100_fused": round(float(mean_r100[best_r10_i]), 6),
            },
            "best_r100": {
                "idx": best_r100_i,
                "w_n": list(w_ints[best_r100_i]),
                "ratio": simplify_ratio(w_ints[best_r100_i]),
                "R@10": round(float(mean_r10[best_r100_i]), 6),
                "MRR@10": round(float(mean_mrr[best_r100_i]), 6),
                "R@100_fused": round(float(mean_r100[best_r100_i]), 6),
            },
            "best_mrr": {
                "idx": best_mrr_i,
                "w_n": list(w_ints[best_mrr_i]),
                "ratio": simplify_ratio(w_ints[best_mrr_i]),
                "R@10": round(float(mean_r10[best_mrr_i]), 6),
                "MRR@10": round(float(mean_mrr[best_mrr_i]), 6),
                "R@100_fused": round(float(mean_r100[best_mrr_i]), 6),
            },
        }
        summary_tasks.append(rec)
        print(
            f"[DONE_TASK] {tag} k={k_rrf} ({rec['elapsed_sec']}s) "
            f"best_R@10={rec['best_r10']['ratio']} ({rec['best_r10']['R@10']:.4f}) "
            f"best_R@100={rec['best_r100']['ratio']} ({rec['best_r100']['R@100_fused']:.4f})",
            flush=True,
        )

    receipt = {
        "shard_id": SHARD_ID,
        "n_simplex": N_SIMPLEX,
        "n_simplex_points": G,
        "n_folds": N_FOLDS,
        "pack_sha256": actual_sha,
        "total_elapsed_sec": round(time.time() - t0, 2),
        "tasks": summary_tasks,
    }
    (out_dir / f"receipt_shard_{SHARD_ID:02d}.json").write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[ALL_DONE] shard={SHARD_ID} total={receipt['total_elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
