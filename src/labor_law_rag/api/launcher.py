"""Script chính thức khởi chạy toàn bộ BE + FE (localhost) và đẩy kernel GPU Worker lên Kaggle."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_KERNEL_CANDIDATES = (
    ROOT / "artifacts/runs/expand/web_qa_current/package/kernel",
    ROOT / "artifacts/runs/expand/web_qa_gpu_worker/kernel",
)
DEFAULT_KAGGLE_TOKEN_FILE = Path.home() / ".kaggle/access_token2"


def load_dotenv_file(env_path: Path) -> None:
    """Nạp biến môi trường từ `.env` nếu chưa được đặt sẵn trong tiến trình."""
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw = stripped.split("=", 1)
        key = key.strip()
        val = raw.strip().strip('"').strip("'")
        if key and val and not os.environ.get(key):
            os.environ[key] = val


def resolve_kernel_dir(explicit_dir: Path | None = None) -> Path | None:
    """Tìm thư mục chứa `kernel-metadata.json` để đẩy lên Kaggle."""
    if explicit_dir is not None:
        resolved = explicit_dir.resolve()
        if not (resolved / "kernel-metadata.json").is_file():
            raise FileNotFoundError(f"Không tìm thấy kernel-metadata.json tại {resolved}")
        return resolved
    for candidate in DEFAULT_KERNEL_CANDIDATES:
        if (candidate / "kernel-metadata.json").is_file():
            return candidate
    return None


def read_kaggle_token(token_file: Path) -> str | None:
    """Đọc Kaggle API token từ file cục bộ (không ghi ra log)."""
    if not token_file.is_file():
        return None
    token = token_file.read_text(encoding="utf-8").strip()
    return token or None


def push_kaggle_kernel_if_needed(
    kernel_dir: Path,
    *,
    kernel_id: str | None = None,
    token_file: Path = DEFAULT_KAGGLE_TOKEN_FILE,
    force_push: bool = False,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    """Kiểm tra trạng thái kernel trên Kaggle và đẩy phiên bản mới nếu chưa chạy."""
    meta_path = kernel_dir / "kernel-metadata.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Thiếu kernel-metadata.json tại {kernel_dir}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    resolved_id = (kernel_id or meta.get("id") or "").strip()
    if not resolved_id:
        raise ValueError("kernel-metadata.json thiếu trường `id`")

    kaggle_bin = shutil.which("kaggle")
    if not kaggle_bin:
        raise RuntimeError("Không tìm thấy lệnh `kaggle` trong PATH.")

    token = read_kaggle_token(token_file) or os.environ.get("KAGGLE_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError(f"Không tìm thấy Kaggle token tại {token_file} hoặc KAGGLE_API_TOKEN.")

    cmd_env = {**os.environ, "KAGGLE_API_TOKEN": token}

    status_res = runner(
        [kaggle_bin, "kernels", "status", resolved_id],
        env=cmd_env,
        capture_output=True,
        text=True,
        check=False,
    )
    status_text = f"{status_res.stdout}\n{status_res.stderr}".strip()
    upper = status_text.upper()
    is_active = "RUNNING" in upper or "QUEUED" in upper
    if is_active and not force_push:
        return {
            "action": "skipped_active",
            "kernel_id": resolved_id,
            "status_output": status_text,
        }

    push_res = runner(
        [kaggle_bin, "kernels", "push", "-p", str(kernel_dir)],
        env=cmd_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if push_res.returncode != 0:
        err_msg = (push_res.stderr or push_res.stdout or "kaggle kernels push thất bại").strip()
        raise RuntimeError(f"Đẩy kernel Kaggle thất bại ({resolved_id}): {err_msg}")
    return {
        "action": "pushed",
        "kernel_id": resolved_id,
        "push_output": (push_res.stdout or "").strip(),
    }


def _load_local_demo_module() -> Any:
    demo_path = ROOT / "scripts/serving/run_local_demo.py"
    spec = importlib.util.spec_from_file_location("labor_law_local_demo", demo_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Không nạp được module từ {demo_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Khởi chạy trọn bộ BE + FE (localhost) và đẩy kernel Kaggle GPU Worker."
    )
    parser.add_argument(
        "--host", default="localhost", help="Host lắng nghe local (mặc định: localhost)"
    )
    parser.add_argument("--port", type=int, default=8000, help="Cổng HTTP local (mặc định: 8000)")
    parser.add_argument(
        "--db",
        type=Path,
        default=ROOT / "artifacts/runtime/lexi_demo.sqlite3",
        help="Đường dẫn SQLite DB lưu user, phiên và lịch sử chat",
    )
    parser.add_argument(
        "--gpu-url", default="", help="URL Kaggle GPU Worker (hoặc GPU_WORKER_URL trong .env)"
    )
    parser.add_argument(
        "--preview-mock", action="store_true", help="Chạy chế độ preview local không cần GPU"
    )
    parser.add_argument("--tunnel", action="store_true", help="Mở Cloudflare Named Tunnel từ .env")
    parser.add_argument(
        "--open-browser", action="store_true", help="Tự mở trình duyệt tới localhost"
    )

    kaggle_group = parser.add_argument_group("Kaggle GPU Worker")
    kaggle_group.add_argument(
        "--skip-kaggle", action="store_true", help="Bỏ qua bước đẩy kernel Kaggle"
    )
    kaggle_group.add_argument(
        "--kaggle-only", action="store_true", help="Chỉ kiểm tra và đẩy kernel Kaggle rồi thoát"
    )
    kaggle_group.add_argument(
        "--kernel-dir", type=Path, help="Thư mục kernel chứa kernel-metadata.json"
    )
    kaggle_group.add_argument("--kernel-id", default="", help="Slug kernel Kaggle cần kiểm tra/đẩy")
    kaggle_group.add_argument(
        "--kaggle-token-file",
        type=Path,
        default=DEFAULT_KAGGLE_TOKEN_FILE,
        help="File chứa KAGGLE_API_TOKEN (mặc định: ~/.kaggle/access_token2)",
    )
    kaggle_group.add_argument(
        "--force-push", action="store_true", help="Vẫn đẩy lại dù kernel đang RUNNING/QUEUED"
    )

    args = parser.parse_args(argv)
    load_dotenv_file(ROOT / ".env")

    if not args.tunnel and not os.environ.get("PUBLIC_BASE_URL"):
        os.environ["PUBLIC_BASE_URL"] = f"http://{args.host}:{args.port}"

    if not args.skip_kaggle:
        kdir = resolve_kernel_dir(args.kernel_dir)
        if kdir is None:
            print(
                "KAGGLE_SKIP reason=chua_co_kernel_metadata_trong_artifacts",
                flush=True,
            )
            if args.kaggle_only:
                return 1
        else:
            result = push_kaggle_kernel_if_needed(
                kdir,
                kernel_id=args.kernel_id or None,
                token_file=args.kaggle_token_file,
                force_push=args.force_push,
            )
            print(
                f"KAGGLE_KERNEL action={result['action']} id={result['kernel_id']}",
                flush=True,
            )
        if args.kaggle_only:
            return 0

    demo = _load_local_demo_module()
    demo_args = [
        "--host",
        args.host,
        "--port",
        str(args.port),
        "--db",
        str(args.db),
    ]
    if args.gpu_url:
        demo_args.extend(["--gpu-url", args.gpu_url])
    if args.preview_mock:
        demo_args.append("--preview-mock")
    if args.tunnel:
        demo_args.append("--tunnel")

    if args.open_browser:
        webbrowser.open(f"http://{args.host}:{args.port}/#chat")

    saved_argv = sys.argv
    try:
        sys.argv = ["labor-law-launch", *demo_args]
        demo.main()
    finally:
        sys.argv = saved_argv
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
