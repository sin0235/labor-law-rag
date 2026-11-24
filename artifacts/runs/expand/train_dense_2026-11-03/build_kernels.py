"""Sinh kernel Kaggle (kernel.py + kernel-metadata.json) từ `runner.py`.

Payload = `git archive <ref>` của `configs/training` và các module `labor_law_rag` mà trainer thật sự
import (chỉ code đã commit), nhúng base64 kèm sha256 và commit vào kernel. Kaggle từ chối mã nguồn
kernel từ 1 MB trở lên, nên không đóng gói cả package. Không push: đẩy lên Kaggle là bước riêng, chỉ làm khi được yêu cầu.

Ví dụ:
  python build_kernels.py check
  python build_kernels.py memprobe
  python build_kernels.py vramdiag
  python build_kernels.py train --config c1_mmbert_dpr.yaml --seed 11 --lr 1e-4 --temperature 0.05
  python build_kernels.py train ... --resume-kernel sangphanwpgg/<slug phiên trước>  # ra <slug>-r2, -r3, ...
  python build_kernels.py train ... --owner phctontrn  # kernel của tài khoản khác; resume dùng cùng --owner

Với train, script phân giải YAML lấy từ chính payload bằng `resolve_run`, nên YAML còn "???" hoặc
lr/temperature/seed ngoài lưới bị từ chối ngay lúc build thay vì trên Kaggle.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
OWNER = "sangphanwpgg"
DATASET = "phctontrn/vn-labor-law-rag-c1-v49"
CHECK_CELLS = ["c1_mmbert_dpr.yaml", "p1_bge_m3_dpr.yaml"]
CHECK_LENGTHS = [512, 1024, 2048, 4096, 8192]
# API SaveKernel trả 400 "The kernel source must be less than 1 megabytes in size." (03/11/2026).
SOURCE_LIMIT = 1_000_000
# Module được import trong thân hàm (temporal/eligibility.py), không lộ ra khi chỉ import module.
LAZY_IMPORTS = ("src/labor_law_rag/temporal/support_evidence.py",)
_LIST_MODULES = (
    "import sys; from pathlib import Path; sys.path.insert(0, 'src');"
    "import labor_law_rag.training.dense, labor_law_rag.indexing.dense,"
    " labor_law_rag.training.neg_candidates, labor_law_rag.training.mine_rerank;"
    "print(chr(10).join(sorted(Path(m.__file__).resolve().relative_to(Path.cwd()).as_posix()"
    " for n, m in list(sys.modules.items())"
    " if n.startswith('labor_law_rag') and getattr(m, '__file__', None))))"
)


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True).stdout


def _imported_files(commit: str) -> list[str]:
    """File `labor_law_rag` mà trainer và indexing.dense import, đo trên chính code của commit."""
    data = git("archive", "--format=tar.gz", commit, "src/labor_law_rag")
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            archive.extractall(tmp, filter="data")
        listed = subprocess.run(
            [sys.executable, "-I", "-c", _LIST_MODULES],
            cwd=tmp,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
    return sorted(set(listed) | set(LAZY_IMPORTS))


def payload(ref: str) -> tuple[bytes, str]:
    commit = git("rev-parse", ref).decode().strip()
    files = _imported_files(commit)
    data = git("archive", "--format=tar.gz", commit, "configs/training", *files)
    return data, commit


def slug_part(value: float) -> str:
    return f"{value:g}".replace(".", "p")


def _validated_slug(slug: str) -> str:
    """Kiểm tra slug Kaggle chỉ gồm `[a-z0-9-]` và tối đa 50 ký tự."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise SystemExit(f"slug không hợp lệ (chỉ dùng a-z, 0-9, '-'): {slug}")
    if len(slug) > 50:
        raise SystemExit(
            f"slug dài {len(slug)} ký tự (> 50 ký tự, Kaggle sẽ từ chối): {slug}; "
            "hãy truyền --slug <tên-ngắn>"
        )
    return slug


def resume_slug(base: str, resume_kernel: str) -> str:
    """Slug của phiên resume: `<base>-r2` sau phiên đầu, `<base>-r3` sau `<base>-r2`, ...

    Phiên resume phải là kernel khác phiên trước: cùng slug thì kernel tự gắn chính nó làm
    `kernel_sources`. Kernel nguồn phải cùng lượt (cùng `base`), không thì dừng.
    """
    owner, _, previous = resume_kernel.partition("/")
    if not owner or not previous or "/" in previous:
        raise SystemExit(f"--resume-kernel phải có dạng owner/slug: {resume_kernel}")
    match = re.fullmatch(r"(.+)-r(\d+)", previous)
    previous_base, session = (match[1], int(match[2])) if match else (previous, 1)
    if previous_base != base:
        raise SystemExit(f"kernel {resume_kernel} không phải phiên trước của lượt {base}")
    return _validated_slug(f"{base}-r{session + 1}")


def init_model(path: Path | None) -> dict | None:
    """Receipt HF của checkpoint khởi tạo (publish_model.py); chỉ giữ tên, revision và sha file."""
    if path is None:
        return None
    receipt = json.loads(path.read_text(encoding="utf-8"))
    if receipt.get("status") != "VERIFIED":
        raise SystemExit("receipt checkpoint khởi tạo chưa VERIFIED")
    return {
        "name": receipt["model"]["name"],
        "revision": receipt["model"]["revision"],
        "files": {k: {"sha256": v["sha256"]} for k, v in receipt["files"].items()},
    }


def train_run(args) -> dict:
    """Tham số của kernel train. `expect_resume` buộc runner dừng nếu thiếu output phiên trước."""
    return {
        "init_model": init_model(getattr(args, "init_publication", None)),
        "init_best": (
            {"kernel": args.init_best_kernel} if getattr(args, "init_best_kernel", None) else None
        ),
        "mode": "train",
        "config": args.config,
        "seed": args.seed,
        "lr": args.lr,
        "temperature": args.temperature,
        "max_steps": args.max_steps,
        "expect_resume": args.resume_kernel is not None,
        "time_budget_hours": args.time_budget_hours,
    }


def check_train_choice(data: bytes, args) -> None:
    """Phân giải YAML trong payload như trainer sẽ làm trên Kaggle."""
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            archive.extractall(tmp, filter="data")
        sys.path.insert(0, str(Path(tmp) / "src"))
        from labor_law_rag.training.config import load_config, resolve_run

        path = Path(tmp) / "configs/training/dense" / args.config
        resolve_run(path, seed=args.seed, lr=args.lr, temperature=args.temperature)
        has_extra = load_config(path)[0].data.extra_dev is not None
        if has_extra != (args.extra_dataset is not None):
            raise SystemExit("YAML dùng dev phụ khi và chỉ khi có --extra-dataset owner/slug")
        sys.path.pop(0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=("check", "memprobe", "vramdiag", "train", "mine"))
    parser.add_argument("--freeze-sha256", help="mine: sha256 FREEZE.json của gói (bắt buộc)")
    parser.add_argument("--dense-k", type=int, default=40, help="mine: số unit dense mỗi câu")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--config")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--lr", type=float)
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument(
        "--time-budget-hours", type=float, help="ngân sách phiên, đặt theo hạn mức GPU còn lại"
    )
    parser.add_argument(
        "--resume-kernel", help="owner/slug của kernel phiên trước (gắn output làm input)"
    )
    parser.add_argument(
        "--extra-dataset", help="owner/slug gói dev phụ; bắt buộc nếu YAML có data.extra_dev"
    )
    parser.add_argument(
        "--dataset",
        default=DATASET,
        help="owner/slug gói dữ liệu chính (FREEZE.json, train/pairs.jsonl, corpus/); mặc định gói v49",
    )
    parser.add_argument(
        "--owner", default=OWNER, help="tài khoản Kaggle chủ kernel (mặc định sangphanwpgg)"
    )
    parser.add_argument(
        "--init-kernel",
        help="owner/slug kernel train có best/ dùng làm model khởi tạo (giai đoạn 2)",
    )
    parser.add_argument(
        "--init-publication", type=Path, help="model_publication.json của best/ đó (HF private)"
    )
    parser.add_argument(
        "--init-best-kernel",
        help="owner/slug kernel train có best/ làm trọng số khởi tạo trực tiếp (không qua HF): "
        "optimizer, lịch lr và bộ đếm dev chạy lại từ bước 0",
    )
    parser.add_argument(
        "--slug",
        help="slug Kaggle tùy chọn (<= 50 ký tự; bắt buộc khi tên config dài làm slug mặc định > 50)",
    )
    parser.add_argument("--out", type=Path, default=REPO / ".scratch" / "kaggle_kernels")
    args = parser.parse_args()

    data, commit = payload(args.ref)
    if args.mode == "check":
        base = yaml.safe_load(
            (REPO / "configs/training/dense/base.yaml").read_text(encoding="utf-8")
        )
        run = {
            "mode": "check",
            "cells": CHECK_CELLS,
            "lengths": CHECK_LENGTHS,
            "max_batch": 64,
            "encode_length": 8192,
            "units": base["data"]["units"],
            "eval_batch_tokens": base["eval"]["batch_tokens"],
        }
        slug = "tlcn-dense-backbone-check"
    elif args.mode == "memprobe":
        run = {
            "mode": "memprobe",
            "cells": ["c1_mmbert_dpr.yaml", "p1_bge_m3_dpr.yaml"],
            "time_cells": {
                "c1_mmbert_dpr.yaml": "c1_mmbert_proposed.yaml",
                "p1_bge_m3_dpr.yaml": "p1_bge_m3_proposed.yaml",
            },
            # Không thể nhỏ hơn max_seq_length 8192 (một window dài nhất phải vừa một mini-batch).
            "budgets": [8192, 16384, 32768],
        }
        slug = "tlcn-dense-memprobe"
    elif args.mode == "vramdiag":
        run = {
            "mode": "vramdiag",
            "cell": "c1_mmbert_dpr.yaml",
            # Thứ tự: điều kiện của memprobe, điều kiện của lượt train, rồi hai tổ hợp tắt compile.
            "variants": [
                {"compile": True, "eval_first": False},
                {"compile": True, "eval_first": True},
                {"compile": False, "eval_first": True},
                {"compile": False, "eval_first": False},
            ],
        }
        slug = "tlcn-mmbert-vramdiag"
    elif args.mode == "mine":
        if not args.freeze_sha256:
            parser.error("mine cần --freeze-sha256")
        run = {
            "mode": "mine",
            "freeze_sha256": args.freeze_sha256,
            "dense_k": args.dense_k,
            "budget": 16384,
        }
        slug = _validated_slug(args.slug or "tlcn-neg-candidates")
    else:
        missing = [k for k in ("config", "seed", "lr", "temperature") if getattr(args, k) is None]
        if missing:
            parser.error(f"train cần: {', '.join(missing)}")
        if (args.init_kernel is None) != (args.init_publication is None):
            parser.error("--init-kernel và --init-publication phải đi cùng nhau")
        if args.init_kernel and args.resume_kernel:
            parser.error("chưa hỗ trợ resume ô khởi tạo từ kernel khác")
        if args.init_best_kernel and (args.init_kernel or args.resume_kernel):
            parser.error("--init-best-kernel chỉ dùng cho phiên đầu, không đi cùng --init-kernel hay --resume-kernel")
        check_train_choice(data, args)
        run = train_run(args)
        cell = Path(args.config).stem.replace("_", "-")
        # Smoke: một kernel mỗi ô; lượt thật: một kernel mỗi điểm lưới (tên ngắn, tối đa 50 ký tự).
        if args.slug:
            slug = _validated_slug(args.slug)
        elif args.max_steps is not None:
            slug = _validated_slug(f"tlcn-smoke-{cell}")
        else:
            slug = _validated_slug(
                f"tlcn-{cell}-s{args.seed}-lr{slug_part(args.lr)}-t{slug_part(args.temperature)}"
            )
        if args.resume_kernel:
            slug = resume_slug(slug, args.resume_kernel)

    template = (HERE / "runner.py").read_text(encoding="utf-8")
    kernel = (
        template.replace("__RUN__", json.dumps(run, ensure_ascii=False))
        .replace("__PAYLOAD_SHA__", hashlib.sha256(data).hexdigest())
        .replace("__PAYLOAD__", base64.b64encode(data).decode())
        .replace("__COMMIT__", commit)
    )
    if len(kernel.encode("utf-8")) >= SOURCE_LIMIT:
        raise SystemExit(f"kernel {len(kernel.encode())} byte, Kaggle chỉ nhận dưới {SOURCE_LIMIT}")
    out = args.out / slug
    out.mkdir(parents=True, exist_ok=True)
    (out / "kernel.py").write_text(kernel, encoding="utf-8", newline="\n")
    metadata = {
        "id": f"{args.owner}/{slug}",
        "title": slug.replace("-", " "),
        "code_file": "kernel.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": list(dict.fromkeys([args.dataset, args.extra_dataset or args.dataset])),
        "kernel_sources": [
            k
            for k in (
                getattr(args, "resume_kernel", None),
                getattr(args, "init_kernel", None),
                getattr(args, "init_best_kernel", None),
            )
            if k
        ],
        "competition_sources": [],
        "model_sources": [],
    }
    (out / "kernel-metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "out": str(out),
                "commit": commit,
                "payload_bytes": len(data),
                "kernel_bytes": len(kernel.encode("utf-8")),
                "run": run,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
