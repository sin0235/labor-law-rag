"""Tải mọi câu hỏi đáp của các lĩnh vực chọn trên Chính sách Online, không lọc từ khóa.

Liệt kê từng trang `/<slug>/t1/<id>/trang-N.htm` tới khi hết câu hỏi, rồi tải mọi trang chi tiết (mỗi URL một lần,
chạy lại thì bỏ qua URL đã tải). Raw gzip nằm ở `listing/` và `qa/`; `ledger.jsonl` ghi URL, thời điểm tải, sha256,
tiêu đề, ngày đăng và lĩnh vực. Phạm vi theo ngày đăng và việc bóc câu hỏi, câu trả lời là bước cục bộ sau.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError

from labor_law_rag.evaluation.source_acquisition import _download, listing_candidates

BASE = "https://chinhsachonline.chinhphu.vn"
FIELDS = {"1": "bao-hiem-tro-cap-xa-hoi", "11": "lao-dong-tien-luong"}
END_PAGE = "Listing không có question-title"


def listing_url(slug: str, field_id: str, page: int) -> str:
    return f"{BASE}/{slug}/t1/{field_id}/trang-{page}.htm"


def _save(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(raw))


def _name(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:20]


def _ledger_urls(ledger: Path) -> set[str]:
    if not ledger.exists():
        return set()
    return {
        row["source_url"]
        for row in map(json.loads, filter(None, ledger.read_text(encoding="utf-8").splitlines()))
        if row["status"] == "DOWNLOADED"
    }


def _fetch_with_retry(
    fetcher: Callable[[str], bytes], url: str, delay: float, attempts: int = 5
) -> bytes:
    """Thử lại có lùi với lỗi tạm thời (timeout, 5xx); 404 và lỗi khác trả ra ngay."""
    if attempts < 1:
        raise ValueError("attempts phải lớn hơn hoặc bằng 1")
    for attempt in range(attempts):
        try:
            return fetcher(url)
        except HTTPError as error:
            if error.code < 500 or attempt == attempts - 1:
                raise
        except (URLError, TimeoutError):
            if attempt == attempts - 1:
                raise
        time.sleep(max(delay, 1.0) * 2**attempt)
    raise RuntimeError(f"Không thể tải {url} sau {attempts} lần thử")


def list_field(out: Path, field_id: str, slug: str, max_pages: int, delay: float, fetcher):
    """Duyệt trang listing tới khi trang không còn câu hỏi; trả ứng viên và dòng ledger."""
    candidates, rows = [], []
    for page in range(1, max_pages + 1):
        url = listing_url(slug, field_id, page)
        checked_at = datetime.now(UTC).isoformat()
        try:
            raw = _fetch_with_retry(fetcher, url, delay)
        except HTTPError as error:
            if error.code == 404:
                break
            raise
        time.sleep(delay)
        try:
            found = listing_candidates(raw, url)
        except ValueError as error:
            if str(error).startswith(END_PAGE):
                break
            raise
        _save(out / "listing" / f"{field_id}_{page}.html.gz", raw)
        rows.append(
            {
                "role": "LISTING",
                "source_url": url,
                "field_id": field_id,
                "checked_at": checked_at,
                "status": "DOWNLOADED",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "questions": len(found),
            }
        )
        candidates += [item | {"field_id": field_id, "listing_source": url} for item in found]
    return candidates, rows


def crawl(out: Path, fields: dict, max_pages: int, workers: int, delay: float, fetcher=_download):
    out.mkdir(parents=True, exist_ok=True)
    ledger = out / "ledger.jsonl"
    done = _ledger_urls(ledger)
    candidates, fields_seen = {}, {}
    with ledger.open("a", encoding="utf-8") as log:
        for field_id, slug in fields.items():
            found, rows = list_field(out, field_id, slug, max_pages, delay, fetcher)
            for row in rows:
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
            for item in found:
                candidates.setdefault(item["source_url"], item)
                fields_seen.setdefault(item["source_url"], set()).add(field_id)
            log.flush()
            print(f"[qa] lĩnh vực {field_id}: {len(rows)} trang, {len(found)} câu", flush=True)

        def work(url: str):
            checked_at = datetime.now(UTC).isoformat()
            try:
                raw = fetcher(url)
            except (OSError, ValueError) as error:
                return url, None, checked_at, f"{type(error).__name__}: {error}"
            time.sleep(delay)
            return url, raw, checked_at, None

        todo = sorted(url for url in candidates if url not in done)
        counts = {"DOWNLOADED": 0, "FAILED": 0}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for url, raw, checked_at, error in pool.map(work, todo):
                item = candidates[url]
                row = {
                    "role": "QA",
                    "source_url": url,
                    "field_ids": sorted(fields_seen[url]),
                    "listing_source": item["listing_source"],
                    "title": item["title"],
                    "publication_text": item["publication_text"],
                    "checked_at": checked_at,
                }
                if raw is None:
                    row |= {"status": "FAILED", "error": error}
                else:
                    _save(out / "qa" / f"{_name(url)}.html.gz", raw)
                    row |= {
                        "status": "DOWNLOADED",
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "bytes": len(raw),
                    }
                counts[row["status"]] += 1
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
                if sum(counts.values()) % 200 == 0:
                    log.flush()
                    print(f"[qa] {sum(counts.values())}/{len(todo)} {counts}", flush=True)
    return {"discovered": len(candidates), "requested": len(todo), "counts": counts}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-pages", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--delay", type=float, default=0.5)
    args = parser.parse_args()
    started = datetime.now(UTC).isoformat()
    result = crawl(args.out, FIELDS, args.max_pages, args.workers, args.delay)
    receipt = {
        "source": BASE,
        "fields": FIELDS,
        "started": started,
        "ended": datetime.now(UTC).isoformat(),
        "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    } | result
    (args.out / "receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
