"""Tải mọi văn bản Trung ương từ gateway vbpl theo sitemap công bố của vbpl.vn, không seed, không lọc từ khóa.

Danh sách id lấy từ các sitemap thuộc mục "Trung ương" của `https://vbpl.vn/sitemap.xml` (id là phần sau `--` của
URL, giữ nguyên chuỗi vì gateway phân biệt `2038` với `vbpqta_2038`). Mỗi id được hỏi đúng một lần (chạy lại thì bỏ
qua id đã FOUND hoặc NOT_FOUND). Ledger `ledger.jsonl` ghi mọi id với metadata do cơ quan khai báo (ngành, lĩnh vực,
cơ quan ban hành, hiệu lực); phản hồi JSON gốc lưu gzip ở `archive/<id>.json.gz`. Giữ văn bản nào theo `majors` là
bước lọc cục bộ sau, không nằm ở đây.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

HOST = "vbpl-bientap-gateway.moj.gov.vn"
URL = f"https://{HOST}/api/qtdc/public/doc/{{}}"
SITEMAP_INDEX = "https://vbpl.vn/sitemap.xml"
CENTRAL_MARK = "Trung ương"
USER_AGENT = "TLCN legal corpus research"
RETRY_STATUS = {429, 500, 502, 503, 504}
DONE = {"FOUND", "NOT_FOUND"}


def fetch(doc_id: str, retries: int = 4) -> tuple[int | None, bytes]:
    """Trả (HTTP status, body); lỗi mạng sau hết lần thử trả (None, b'')."""
    request = Request(
        URL.format(quote(doc_id, safe="")),
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
    )
    for attempt in range(retries + 1):
        try:
            with urlopen(request, timeout=30) as response:
                return response.status, response.read()
        except HTTPError as error:
            body = error.read()
            if error.code in RETRY_STATUS and attempt < retries:
                time.sleep(min(60, 5 * 2**attempt))
                continue
            return error.code, body
        except (URLError, TimeoutError, OSError):
            if attempt < retries:
                time.sleep(min(60, 5 * 2**attempt))
                continue
            return None, b""
    return None, b""


def ledger_row(doc_id: str, status: int | None, raw: bytes, checked_at: str) -> dict:
    row = {"id": doc_id, "http": status, "checked_at": checked_at}
    if status == 200:
        try:
            payload = json.loads(raw)
        except ValueError:
            return row | {"status": "FAILED", "error": "phản hồi không phải JSON"}
        data = payload.get("data") if isinstance(payload, dict) else None
        if payload.get("success") is True and isinstance(data, dict):
            return row | {
                "status": "FOUND",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "docNum": data.get("docNum"),
                "title": data.get("title"),
                "issueDate": data.get("issueDate"),
                "effFrom": data.get("effFrom"),
                "effTo": data.get("effTo"),
                "effStatus": (data.get("effStatus") or {}).get("code"),
                "agency": data.get("agencyName"),
                "majors": [m.get("name") for m in data.get("documentMajors") or []],
                "fields": [f.get("name") for f in data.get("documentFields") or []],
                "isLw": data.get("isLw"),
            }
    if status == 400 and b"not.found" in raw:
        return row | {"status": "NOT_FOUND"}
    return row | {"status": "FAILED", "error": raw[:200].decode("utf-8", "replace")}


def fetch_text(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    with urlopen(request, timeout=60) as response:
        return response.read()


def central_sitemaps(index_xml: str) -> list[str]:
    """Sitemap nằm sau chú thích "Trung ương" và trước chú thích kế tiếp trong index."""
    result, inside = [], False
    for comment, loc in re.findall(r"<!--\s*(.*?)\s*-->|<loc>([^<]+)</loc>", index_xml):
        if comment:
            inside = comment == CENTRAL_MARK
        elif inside:
            result.append(loc)
    return result


def sitemap_ids(xml: str) -> list[str]:
    return re.findall(r"<loc>https://vbpl\.vn/van-ban/chi-tiet/[^<]*?--([^<]+)</loc>", xml)


def collect_ids(out: Path, delay: float, getter=fetch_text) -> list[str]:
    """Tải sitemap Trung ương (lưu raw gzip) và trả id không trùng theo thứ tự xuất hiện."""
    index = getter(SITEMAP_INDEX)
    (out / "sitemap").mkdir(parents=True, exist_ok=True)
    (out / "sitemap" / "index.xml.gz").write_bytes(gzip.compress(index))
    ids: dict[str, None] = {}
    for url in central_sitemaps(index.decode("utf-8")):
        raw = getter(url)
        (out / "sitemap" / (url.rsplit("/", 1)[-1] + ".gz")).write_bytes(gzip.compress(raw))
        ids.update(dict.fromkeys(sitemap_ids(raw.decode("utf-8"))))
        time.sleep(delay)
    return list(ids)


def load_done(ledger: Path) -> set[str]:
    if not ledger.exists():
        return set()
    done = set()
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if line:
            row = json.loads(line)
            if row["status"] in DONE:
                done.add(row["id"])
    return done


def crawl(
    out: Path, ids: list[str], workers: int, delay: float, batch: int = 400, fetcher=fetch
) -> dict:
    """Hỏi từng id chưa xong; dừng sớm nếu cả lô gần như toàn lỗi (nghi bị chặn)."""
    archive = out / "archive"
    archive.mkdir(parents=True, exist_ok=True)
    ledger = out / "ledger.jsonl"
    done = load_done(ledger)
    todo = [i for i in ids if i not in done]
    counts = {"FOUND": 0, "NOT_FOUND": 0, "FAILED": 0}
    stopped = None

    def work(doc_id: str):
        checked_at = datetime.now(UTC).isoformat()
        status, raw = fetcher(doc_id)
        time.sleep(delay)
        return doc_id, status, raw, checked_at

    with ThreadPoolExecutor(max_workers=workers) as pool, ledger.open("a", encoding="utf-8") as log:
        for first in range(0, len(todo), batch):
            failed = 0
            ids = todo[first : first + batch]
            for doc_id, status, raw, checked_at in pool.map(work, ids):
                row = ledger_row(doc_id, status, raw, checked_at)
                if row["status"] == "FOUND":
                    (archive / f"{doc_id}.json.gz").write_bytes(gzip.compress(raw))
                counts[row["status"]] += 1
                failed += row["status"] == "FAILED"
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            print(f"[vbpl] tới id {ids[-1]} | {counts}", flush=True)
            if len(ids) >= 20 and failed / len(ids) > 0.9:
                stopped = (
                    f"lô kết thúc ở id {ids[-1]} lỗi {failed}/{len(ids)}, dừng để tránh dồn tải"
                )
                break
    return {"requested": len(todo), "counts": counts, "stopped": stopped}


def shard_of(doc_id: str, shards: int) -> int:
    """Chia id theo băm để các shard rời nhau dù danh sách sitemap thay đổi giữa các lượt."""
    return int.from_bytes(hashlib.md5(doc_id.encode()).digest()[:8], "big") % shards


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--delay", type=float, default=0.5, help="giây nghỉ sau mỗi request")
    parser.add_argument("--shard", default="0/1", help="i/N: chỉ tải id có băm chia N dư i")
    parser.add_argument("--limit", type=int, help="chỉ tải N id đầu (chạy thử)")
    parser.add_argument("--ids-only", action="store_true", help="chỉ tải sitemap và ghi ids.json")
    parser.add_argument("--ids-file", type=Path, help="đọc id từ JSON thay vì tải sitemap")
    parser.add_argument(
        "--suffix",
        default="",
        help="đoạn đường dẫn sau id, ví dụ /diagram hoặc /history (dữ liệu quan hệ và lịch sử hiệu lực); mặc định tải bản ghi văn bản",
    )
    args = parser.parse_args()
    global URL
    URL = f"https://{HOST}/api/qtdc/public/doc/{{}}{args.suffix}"
    index, shards = (int(x) for x in args.shard.split("/"))
    if not 0 <= index < shards:
        parser.error("--shard phải dạng i/N với 0 <= i < N")
    args.out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC).isoformat()
    if args.ids_file:
        ids = json.loads(args.ids_file.read_text(encoding="utf-8"))
    else:
        ids = collect_ids(args.out, args.delay)
        (args.out / "ids.json").write_text(json.dumps(ids), encoding="utf-8")
        if args.ids_only:
            print(f"[vbpl] {len(ids)} id Trung ương ghi vào {args.out / 'ids.json'}", flush=True)
            return
    ids = [i for i in ids if shard_of(i, shards) == index]
    if args.limit:
        ids = ids[: args.limit]
    result = crawl(args.out, ids, args.workers, args.delay)
    receipt = {
        "source": URL,
        "sitemap_index": None if args.ids_file else SITEMAP_INDEX,
        "ids_file_sha256": hashlib.sha256(args.ids_file.read_bytes()).hexdigest()
        if args.ids_file
        else None,
        "started": started,
        "ended": datetime.now(UTC).isoformat(),
        "shard": args.shard,
        "shard_ids": len(ids),
        "workers": args.workers,
        "delay": args.delay,
        "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    } | result
    (args.out / "receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
