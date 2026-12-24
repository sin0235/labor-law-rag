"""Trạng thái dự án TLCN gồm ba phần (23/11/2026, Toàn duyệt tách ba phần thay cho một tệp Markdown tự do):

- `docs/ai/state.json`: sự thật tra cứu được, theo bộ sưu tập (kernel, dataset, gói train, corpus, việc đang chạy, ...),
  mỗi mục có `status`, `text`, `refs`, `updated_at`, `verified_at`. Sửa một trường thay vì viết lại văn xuôi.
- `docs/ai/log.jsonl`: nhật ký chỉ thêm dòng (không sửa dòng cũ): thời điểm, nguồn, loại, nội dung, đường dẫn bằng chứng,
  `supersedes` khi thay một dòng cũ.
- `docs/ai/CURRENT_STATE.md`: bản đọc sinh tự động từ hai phần trên, không sửa tay.

Lệnh (chạy từ gốc repo; mọi lệnh ghi đều khóa tệp và tự sinh lại bản Markdown, trừ khi có `--no-render`):

  python3 scripts/workspace/project_state.py set kernels.p1-r8.status COMPLETE --verified
  python3 scripts/workspace/project_state.py set kernels.p1-r8 '{"status": "COMPLETE", "text": "..."}'   # gộp các trường
  python3 scripts/workspace/project_state.py set jobs.syn-2c '{...}' --replace                            # thay cả mục
  python3 scripts/workspace/project_state.py rm jobs.syn-2c
  python3 scripts/workspace/project_state.py log --kind result --text "..." --ref path/a --ref path/b [--supersedes ID]
  python3 scripts/workspace/project_state.py tail [--n 15] [--kind decision]
  python3 scripts/workspace/project_state.py show [kernels.p1-r8]
  python3 scripts/workspace/project_state.py check [--strict]   # kiểm cấu trúc; cảnh báo mục RUNNING/QUEUED chưa kiểm lại
  python3 scripts/workspace/project_state.py render

Nguồn ghi (`by`) lấy từ `--by` hoặc biến môi trường `STATE_BY` (mặc định `main`). Thư mục lưu đổi bằng `TLCN_STATE_DIR`.
Mã mục không được chứa dấu chấm (dấu chấm là dấu phân cách đường dẫn).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import secrets
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

SCHEMA = 1
TZ = dt.timezone(dt.timedelta(hours=7))  # giờ máy của Toàn (UTC+7); không phụ thuộc tzdata
# (tên bộ sưu tập, tiêu đề mục trong bản đọc), theo đúng thứ tự hiển thị
COLLECTIONS: tuple[tuple[str, str], ...] = (
    ("decisions", "Quyết định và thiết kế đang dùng"),
    ("corpora", "Corpus"),
    ("packages", "Gói train"),
    ("datasets", "Dataset Kaggle"),
    ("kernels", "Kernel Kaggle"),
    ("code", "Mã và cấu hình"),
    ("jobs", "Việc đang chạy hoặc dừng dở"),
    ("todo", "Việc còn lại"),
)
NAMES = tuple(name for name, _ in COLLECTIONS)
LOG_KINDS = ("decision", "result", "action", "note", "blocker", "correction")
LIVE_STATUSES = {"RUNNING", "QUEUED", "KernelWorkerStatus.RUNNING", "KernelWorkerStatus.QUEUED"}
STALE_HOURS = 6
VIEW_NOTE = (
    "TỆP SINH TỰ ĐỘNG từ `docs/ai/state.json` và `docs/ai/log.jsonl` bằng `scripts/workspace/project_state.py`; đừng sửa tay "
    "(sửa tay sẽ được lưu sang `docs/ai/archive/` rồi bị ghi đè). Cập nhật bằng `set`, `log`, `rm` của script đó."
)
VIEW_ARCHIVE_NOTE = (
    "Nhật ký cũ trước 23/11/2026 nằm trong [gói lưu Drive]"
    "(https://drive.google.com/file/d/1JzMBhV8_ud7Cpv2t4jl1xEouHnGXxsqY/view). File này chưa được Toàn duyệt; kiểm lại bằng "
    "`kaggle kernels status`, manifest, receipt trước khi dựa vào."
)
SKIP_IN_FIELDS = {"status", "text", "refs", "updated_at", "verified_at"}


def default_dir() -> Path:
    env = os.environ.get("TLCN_STATE_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "docs" / "ai"


def now() -> str:
    return dt.datetime.now(TZ).replace(microsecond=0).isoformat()


def empty_state() -> dict:
    return {"schema": SCHEMA, "meta": {}, **{name: {} for name in NAMES}}


@contextlib.contextmanager
def locked(base: Path) -> Iterator[None]:
    base.mkdir(parents=True, exist_ok=True)
    with (base / ".state.lock").open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def load_state(base: Path) -> dict:
    path = base / "state.json"
    if not path.exists():
        return empty_state()
    state = json.loads(path.read_text(encoding="utf-8"))
    for name in NAMES:
        state.setdefault(name, {})
    state.setdefault("meta", {})
    return state


def save_state(base: Path, state: dict) -> None:
    path = base / "state.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def split_path(dotted: str) -> list[str]:
    parts = dotted.split(".")
    if len(parts) not in (2, 3) or not all(parts):
        raise SystemExit(f"đường dẫn phải là <bộ>.<mã> hoặc <bộ>.<mã>.<trường>: {dotted!r}")
    if parts[0] not in NAMES:
        raise SystemExit(f"bộ sưu tập không có: {parts[0]!r} (có: {', '.join(NAMES)})")
    return parts


def parse_value(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def set_value(
    state: dict, dotted: str, value, replace: bool = False, verified: bool = False
) -> None:
    """Đặt một trường, gộp các trường vào mục (`replace=False`) hoặc thay cả mục."""
    parts = split_path(dotted)
    items = state[parts[0]]
    stamp = now()
    if len(parts) == 3:
        item = items.setdefault(parts[1], {})
        item[parts[2]] = value
    else:
        if not isinstance(value, dict):
            raise SystemExit("đặt cả mục thì giá trị phải là đối tượng JSON")
        item = value if replace or parts[1] not in items else {**items[parts[1]], **value}
        items[parts[1]] = item
    item["updated_at"] = stamp
    if verified:
        item["verified_at"] = stamp


def remove(state: dict, dotted: str) -> None:
    parts = dotted.split(".")
    if len(parts) != 2 or parts[0] not in NAMES or parts[1] not in state[parts[0]]:
        raise SystemExit(f"không có mục: {dotted!r}")
    del state[parts[0]][parts[1]]


def check_state(state: dict, at: dt.datetime | None = None) -> tuple[list[str], list[str]]:
    """(lỗi, cảnh báo): lỗi là sai cấu trúc; cảnh báo là mục đang chạy chưa được kiểm lại gần đây."""
    errors, warnings = [], []
    at = at or dt.datetime.now(TZ)
    if state.get("schema") != SCHEMA:
        errors.append(f"schema phải là {SCHEMA}")
    for key in state:
        if key not in ("schema", "meta", *NAMES):
            errors.append(f"bộ sưu tập lạ: {key}")
    for name in NAMES:
        items = state.get(name, {})
        if not isinstance(items, dict):
            errors.append(f"{name} phải là đối tượng")
            continue
        for item_id, item in items.items():
            where = f"{name}.{item_id}"
            if "." in item_id:
                errors.append(f"{where}: mã không được chứa dấu chấm")
            if not isinstance(item, dict):
                errors.append(f"{where}: mục phải là đối tượng")
                continue
            if "refs" in item and not (
                isinstance(item["refs"], list) and all(isinstance(r, str) for r in item["refs"])
            ):
                errors.append(f"{where}: refs phải là danh sách chuỗi")
            for key in ("updated_at", "verified_at"):
                if key in item:
                    try:
                        dt.datetime.fromisoformat(item[key])
                    except (TypeError, ValueError):
                        errors.append(f"{where}: {key} không phải thời điểm ISO")
            if item.get("status") in LIVE_STATUSES:
                stamp = item.get("verified_at") or item.get("updated_at")
                if not isinstance(stamp, str):
                    warnings.append(f"{where}: {item['status']} nhưng chưa có thời điểm kiểm")
                    continue
                try:
                    age = at - dt.datetime.fromisoformat(stamp)
                except (TypeError, ValueError):
                    warnings.append(f"{where}: {item['status']} nhưng chưa có thời điểm kiểm")
                    continue
                if age > dt.timedelta(hours=STALE_HOURS):
                    hours = round(age.total_seconds() / 3600, 1)
                    warnings.append(f"{where}: {item['status']} kiểm lần cuối {hours} giờ trước")
    return errors, warnings


# ---------------------------------------------------------------------------------------------
# Nhật ký


def append_log(
    base: Path,
    kind: str,
    text: str,
    refs: list[str] | None = None,
    by: str | None = None,
    supersedes: list[str] | None = None,
    ts: str | None = None,
) -> dict:
    """Thêm một dòng nhật ký; `ts` (ISO, có múi giờ) chỉ dùng khi nhập mục lịch sử, mặc định là bây giờ."""
    if kind not in LOG_KINDS:
        raise SystemExit(f"loại nhật ký không có: {kind!r} (có: {', '.join(LOG_KINDS)})")
    if not text.strip():
        raise SystemExit("nội dung nhật ký rỗng")
    stamp = dt.datetime.fromisoformat(ts) if ts else dt.datetime.now(TZ).replace(microsecond=0)
    entry: dict[str, Any] = {
        "id": f"{stamp:%Y%m%dT%H%M%S}-{secrets.token_hex(4)}",
        "ts": stamp.isoformat(),
        "by": by or os.environ.get("STATE_BY", "main"),
        "kind": kind,
        "text": text.strip(),
    }
    if refs:
        entry["refs"] = list(refs)
    if supersedes:
        entry["supersedes"] = list(supersedes)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    fd = os.open(base / "log.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    return entry


def read_log(base: Path) -> list[dict]:
    path = base / "log.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


# ---------------------------------------------------------------------------------------------
# Bản đọc


def render_item(item_id: str, item: dict) -> list[str]:
    status = f" [{item['status']}]" if item.get("status") else ""
    text = f" — {item['text']}" if item.get("text") else ""
    lines = [f"- **{item_id}**{status}{text}"]
    fields = {k: v for k, v in item.items() if k not in SKIP_IN_FIELDS}
    if fields:
        shown = "; ".join(
            f"{k}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
            for k, v in fields.items()
        )
        lines.append(f"  - {shown}")
    if item.get("refs"):
        lines.append("  - bằng chứng: " + ", ".join(f"`{r}`" for r in item["refs"]))
    stamps = [
        f"{label}: {item[key]}"
        for key, label in (("updated_at", "cập nhật"), ("verified_at", "kiểm"))
        if key in item
    ]
    if stamps:
        lines.append("  - " + "; ".join(stamps))
    return lines


def render(state: dict, log: list[dict], recent: int = 15) -> str:
    superseded = {s for e in log for s in e.get("supersedes", [])}
    out = [
        "# Trạng thái hiện tại của TLCN (namespace expand)",
        "",
        VIEW_NOTE,
        VIEW_ARCHIVE_NOTE,
        "",
    ]
    for name, title in COLLECTIONS:
        items = state.get(name, {})
        if not items:
            continue
        out += [f"## {title}", ""]
        for item_id, item in items.items():
            out += render_item(item_id, item)
        out.append("")
    shown = [e for e in log if e["id"] not in superseded][-recent:][::-1]
    out += [
        f"## Nhật ký gần đây ({len(shown)} mục mới nhất chưa bị thay; toàn bộ ở `docs/ai/log.jsonl`)",
        "",
    ]
    for e in shown:
        refs = f" Bằng chứng: {', '.join(f'`{r}`' for r in e['refs'])}." if e.get("refs") else ""
        sup = f" Thay: {', '.join(e['supersedes'])}." if e.get("supersedes") else ""
        out.append(f"- {e['ts']} ({e['by']}, {e['kind']}, `{e['id']}`): {e['text']}{refs}{sup}")
    out.append("")
    return "\n".join(out)


def write_view(base: Path, state: dict) -> Path:
    """Sinh `CURRENT_STATE.md`; nếu bản cũ bị sửa tay sau lần sinh trước thì lưu sang archive rồi mới ghi đè."""
    view = base / "CURRENT_STATE.md"
    if view.exists() and state["meta"].get("rendered_sha256"):
        current = hashlib.sha256(view.read_bytes()).hexdigest()
        if current != state["meta"]["rendered_sha256"]:
            archive = base / "archive"
            archive.mkdir(exist_ok=True)
            backup = archive / f"CURRENT_STATE_sua_tay_{dt.datetime.now(TZ):%Y%m%dT%H%M%S}.md"
            backup.write_bytes(view.read_bytes())
            print(
                f"cảnh báo: CURRENT_STATE.md bị sửa tay, đã lưu bản đó ở {backup}", file=sys.stderr
            )
    text = render(state, read_log(base))
    view.write_text(text, encoding="utf-8")
    state["meta"]["rendered_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return view


# ---------------------------------------------------------------------------------------------
# Dòng lệnh


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dir", type=Path, default=None, help="thư mục lưu (mặc định docs/ai hoặc TLCN_STATE_DIR)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("set")
    p.add_argument("path")
    p.add_argument("value")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--verified", action="store_true")
    p = sub.add_parser("rm")
    p.add_argument("path")
    p = sub.add_parser("log")
    p.add_argument("--kind", required=True, choices=LOG_KINDS)
    p.add_argument("--text", required=True)
    p.add_argument("--ref", action="append", default=[])
    p.add_argument("--by")
    p.add_argument("--supersedes", action="append", default=[])
    p = sub.add_parser("tail")
    p.add_argument("--n", type=int, default=15)
    p.add_argument("--kind", choices=LOG_KINDS)
    p = sub.add_parser("show")
    p.add_argument("path", nargs="?")
    p = sub.add_parser("check")
    p.add_argument("--strict", action="store_true", help="cảnh báo cũng làm lệnh thất bại")
    sub.add_parser("render")
    for name in ("set", "rm", "log"):
        sub.choices[name].add_argument("--no-render", action="store_true")
    args = parser.parse_args(argv)
    base = args.dir or default_dir()

    if args.command in ("tail", "show", "check"):
        state, log = load_state(base), read_log(base)
        if args.command == "tail":
            rows = [e for e in log if not args.kind or e["kind"] == args.kind][-args.n :]
            for e in rows:
                print(json.dumps(e, ensure_ascii=False))
            return 0
        if args.command == "show":
            node = state
            for key in args.path.split(".") if args.path else []:
                node = node[key]
            print(json.dumps(node, ensure_ascii=False, indent=1))
            return 0
        errors, warnings = check_state(state)
        for line in errors:
            print(f"LỖI {line}")
        for line in warnings:
            print(f"CẢNH BÁO {line}")
        print(f"{len(errors)} lỗi, {len(warnings)} cảnh báo")
        return 1 if errors or (args.strict and warnings) else 0

    with locked(base):
        state = load_state(base)
        if args.command == "set":
            set_value(state, args.path, parse_value(args.value), args.replace, args.verified)
        elif args.command == "rm":
            remove(state, args.path)
        elif args.command == "log":
            entry = append_log(base, args.kind, args.text, args.ref, args.by, args.supersedes)
            print(entry["id"])
        render_wanted = args.command == "render" or not getattr(args, "no_render", False)
        if render_wanted:
            write_view(base, state)
        save_state(base, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
