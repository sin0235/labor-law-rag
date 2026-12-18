"""Dựng, đẩy, theo dõi và tải output cho 30 kernel CPU Kaggle (6 acc x 5 kernel) chạy lưới RRF siêu lớn:
N=600 (180.901 điểm đơn hình) x 60 giá trị k (1..1000) x 4 bộ mã hóa = 43.416.240 cấu hình!
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import os
import subprocess
from pathlib import Path

RUN_DIR = Path("/home/sin235/Projects/TLCN/artifacts/runs/expand/rrf_large_grid_2026-12-01")
TEMPLATE = RUN_DIR / "worker_template.py"
KERNELS_DIR = RUN_DIR / "kernels_mega"
OUT_DIR = RUN_DIR / "outputs_mega"
PLAN_PATH = RUN_DIR / "plan_mega.json"
DATASET_SLUG = "phctontrn/tlcn-rrf-grid-devb-r9"

N_SIMPLEX = 600
N_SIMPLEX_POINTS = (N_SIMPLEX + 2) * (N_SIMPLEX + 1) // 2  # 180.901

ACCOUNTS = {
    1: ("luphuc", Path.home() / ".kaggle/access_token1"),
    2: ("phctontrn", Path.home() / ".kaggle/access_token2"),
    3: ("llllluuuuu", Path.home() / ".kaggle/access_token3"),
    4: ("mefixbugswith", Path.home() / ".kaggle/access_token4"),
    5: ("minh0810", Path.home() / ".kaggle/access_token5"),
    6: ("n2min43", Path.home() / ".kaggle/access_token6"),
}

# 60 giá trị k phủ kín [1..1000], chia 30 cặp (1 cặp / kernel, 5 kernel / tài khoản)
ALL_KS = [
    1,
    2,
    3,
    4,
    5,
    6,
    8,
    10,
    12,
    14,
    16,
    18,
    20,
    22,
    25,
    28,
    30,
    33,
    36,
    40,
    44,
    48,
    50,
    55,
    60,
    65,
    70,
    75,
    80,
    85,
    90,
    95,
    100,
    110,
    120,
    130,
    140,
    150,
    165,
    180,
    200,
    220,
    240,
    260,
    280,
    300,
    330,
    360,
    400,
    450,
    500,
    550,
    600,
    650,
    700,
    750,
    800,
    850,
    900,
    1000,
]
assert len(ALL_KS) == 60 and len(set(ALL_KS)) == 60

TAGS = ["base", "aiteamvn", "mmbert", "p1"]


def run_kaggle(acc_id: int, args: list[str]) -> subprocess.CompletedProcess[str]:
    _, tok_path = ACCOUNTS[acc_id]
    env = os.environ.copy()
    env["KAGGLE_API_TOKEN"] = tok_path.read_text(encoding="utf-8").strip()
    return subprocess.run(["kaggle", *args], env=env, text=True, capture_output=True, check=False)


def build_kernels() -> list[dict]:
    raw = gzip.decompress((RUN_DIR / "dataset/dev_b_pack.json.gz").read_bytes())
    pack_sha = hashlib.sha256(raw).hexdigest()
    tmpl = TEMPLATE.read_text(encoding="utf-8")

    # Chia 60 giá trị k thành 30 cặp (mỗi shard nhận 2 giá trị k cách nhau 30 vị trí để tải đều)
    pairs = [(ALL_KS[i], ALL_KS[i + 30]) for i in range(30)]
    acc_order = [1, 2, 3, 4, 5, 6]

    plan = []
    for idx, (k1, k2) in enumerate(pairs):
        shard_id = idx + 1
        acc_id = acc_order[idx % 6]
        username, _ = ACCOUNTS[acc_id]
        slug = f"tlcn-rrf-mega-s{shard_id:02d}"
        full_id = f"{username}/{slug}"
        kdir = KERNELS_DIR / f"acc{acc_id}_{slug}"
        kdir.mkdir(parents=True, exist_ok=True)

        tasks = [(tag, k1) for tag in TAGS] + [(tag, k2) for tag in TAGS]
        code = (
            tmpl.replace("__SHARD_ID__", str(shard_id))
            .replace("__TASKS__", repr(tasks))
            .replace("__EXPECTED_PACK_SHA256__", repr(pack_sha))
        )
        code_file = f"{slug}.py"
        (kdir / code_file).write_text(code, encoding="utf-8")

        meta = {
            "id": full_id,
            "title": slug.replace("-", " "),
            "code_file": code_file,
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": False,
            "enable_tpu": False,
            "enable_internet": False,
            "keywords": [],
            "dataset_sources": [DATASET_SLUG],
            "kernel_sources": [],
            "competition_sources": [],
            "model_sources": [],
        }
        (kdir / "kernel-metadata.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        plan.append(
            {
                "shard_id": shard_id,
                "acc_id": acc_id,
                "username": username,
                "ks": [k1, k2],
                "kernel_id": full_id,
                "kernel_dir": str(kdir),
                "tasks": tasks,
            }
        )

    PLAN_PATH.write_text(
        json.dumps(
            {
                "dataset_slug": DATASET_SLUG,
                "pack_sha256": pack_sha,
                "n_simplex": N_SIMPLEX,
                "n_simplex_points": N_SIMPLEX_POINTS,
                "n_k_values": len(ALL_KS),
                "k_values": ALL_KS,
                "total_configs_per_system": len(ALL_KS) * N_SIMPLEX_POINTS,
                "total_configs_all_4_systems": 4 * len(ALL_KS) * N_SIMPLEX_POINTS,
                "shards": plan,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(
        f"Đã dựng {len(plan)} kernel CPU siêu lưới (N={N_SIMPLEX}, {N_SIMPLEX_POINTS} w x {len(ALL_KS)} k x 4 hệ "
        f"= {4 * len(ALL_KS) * N_SIMPLEX_POINTS:,} cấu hình) -> {PLAN_PATH}"
    )
    return plan


def check_access(acc_ids: list[int]) -> dict[int, bool]:
    ok = {}
    for a in acc_ids:
        res = run_kaggle(a, ["datasets", "files", DATASET_SLUG])
        can = res.returncode == 0 and "dev_b_pack.json" in res.stdout
        ok[a] = can
        print(f"  acc{a} ({ACCOUNTS[a][0]:14s}): {'OK' if can else 'FAIL'}", flush=True)
    return ok


def _push_one_acc(acc_id: int, items: list[dict]) -> list[str]:
    logs = []
    for item in items:
        res = run_kaggle(acc_id, ["kernels", "push", "-p", item["kernel_dir"]])
        msg = (res.stdout + res.stderr).strip().replace("\n", " | ")
        logs.append(
            f"  [PUSH] shard={item['shard_id']:02d} ks={item['ks']} {item['kernel_id']}: rc={res.returncode} {msg}"
        )
    return logs


def push_accounts(acc_ids: list[int]) -> None:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))["shards"]
    access = check_access(acc_ids)
    by_acc: dict[int, list[dict]] = {a: [] for a in acc_ids if access[a]}
    for item in plan:
        if item["acc_id"] in by_acc:
            by_acc[item["acc_id"]].append(item)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(by_acc) or 1) as pool:
        futs = [pool.submit(_push_one_acc, a, items) for a, items in by_acc.items()]
        for fut in concurrent.futures.as_completed(futs):
            for line in fut.result():
                print(line, flush=True)


def _status_one_acc(acc_id: int, items: list[dict]) -> list[tuple[int, str, str]]:
    out = []
    for item in items:
        res = run_kaggle(acc_id, ["kernels", "status", item["kernel_id"]])
        line = (
            (res.stdout + res.stderr).strip().splitlines()[-1]
            if (res.stdout + res.stderr).strip()
            else "EMPTY"
        )
        st = "UNKNOWN"
        for cand in ("COMPLETE", "RUNNING", "QUEUED", "ERROR", "CANCEL", "403", "404"):
            if cand in line.upper():
                st = cand
                break
        out.append(
            (
                item["shard_id"],
                st,
                f"  shard={item['shard_id']:02d} ks={item['ks']} {item['kernel_id']:36s} -> {line}",
            )
        )
    return out


def show_status(acc_ids: list[int] | None = None) -> None:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))["shards"]
    by_acc: dict[int, list[dict]] = {}
    for item in plan:
        if acc_ids and item["acc_id"] not in acc_ids:
            continue
        by_acc.setdefault(item["acc_id"], []).append(item)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(by_acc) or 1) as pool:
        futs = [pool.submit(_status_one_acc, a, items) for a, items in by_acc.items()]
        for fut in concurrent.futures.as_completed(futs):
            rows.extend(fut.result())
    rows.sort(key=lambda x: x[0])
    counts: dict[str, int] = {}
    for _, st, msg in rows:
        counts[st] = counts.get(st, 0) + 1
        print(msg)
    print("Tổng hợp trạng thái:", counts, flush=True)


def _pull_one_acc(acc_id: int, items: list[dict]) -> list[str]:
    logs = []
    for item in items:
        target = OUT_DIR / f"s{item['shard_id']:02d}"
        rcpt = target / f"receipt_shard_{item['shard_id']:02d}.json"
        if rcpt.is_file() and len(list(target.glob("grid_*.npz"))) == 8:
            logs.append(f"  [CACHED] shard={item['shard_id']:02d} ks={item['ks']}")
            continue
        target.mkdir(parents=True, exist_ok=True)
        res = run_kaggle(
            acc_id,
            [
                "kernels",
                "output",
                item["kernel_id"],
                "-p",
                str(target),
                "--file-pattern",
                r"(grid_.*\.npz|receipt_shard_.*\.json)$",
            ],
        )
        sub = target / "out"
        if sub.is_dir():
            for f in sub.iterdir():
                f.replace(target / f.name)
            try:
                sub.rmdir()
            except OSError:
                pass
        n_npz = len(list(target.glob("grid_*.npz")))
        logs.append(
            f"  [PULL] shard={item['shard_id']:02d} ks={item['ks']} rc={res.returncode} npz={n_npz}/8"
        )
    return logs


def pull_outputs(acc_ids: list[int] | None = None) -> None:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))["shards"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    by_acc: dict[int, list[dict]] = {}
    for item in plan:
        if acc_ids and item["acc_id"] not in acc_ids:
            continue
        by_acc.setdefault(item["acc_id"], []).append(item)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(by_acc) or 1) as pool:
        futs = [pool.submit(_pull_one_acc, a, items) for a, items in by_acc.items()]
        for fut in concurrent.futures.as_completed(futs):
            for line in fut.result():
                print(line, flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--check-access", action="store_true")
    ap.add_argument("--push-acc", type=str, default="")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--pull", action="store_true")
    ap.add_argument("--acc", type=str, default="")
    args = ap.parse_args()

    acc_filter = [int(x) for x in args.acc.split(",") if x.strip()] if args.acc else None
    if args.build:
        build_kernels()
    if args.check_access:
        check_access(acc_filter or [1, 2, 3, 4, 5, 6])
    if args.push_acc:
        push_accounts([int(x) for x in args.push_acc.split(",") if x.strip()])
    if args.status:
        show_status(acc_filter)
    if args.pull:
        pull_outputs(acc_filter)


if __name__ == "__main__":
    main()
