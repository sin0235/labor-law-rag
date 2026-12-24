"""Thu QA Chính phủ theo listing đã khóa; lưu cả lỗi và ca chưa chọn."""

from __future__ import annotations

import argparse
import gzip
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from .cohort import _scope
from .cohort_sources import canonical, digest, strict_json
from .source_qa import extract_official_qa


def _download(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "chinhsachonline.chinhphu.vn"
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Acquisition chỉ nhận listing/QA HTTPS của Chính sách Online")
    request = Request(
        url, headers={"User-Agent": "TLCN source QA research", "Accept-Encoding": "identity"}
    )
    with urlopen(request, timeout=30) as response:
        if urlsplit(response.geturl()).hostname != parsed.hostname:
            raise ValueError("Redirect ra ngoài host nguồn")
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError("Response vượt giới hạn trang QA")
        return raw


def listing_candidates(raw: bytes, url: str) -> list[dict]:
    """Đọc preview đầy đủ trong DOM; preview chỉ dùng discovery trước intake."""
    decoded = gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw
    soup = BeautifulSoup(decoded, "html.parser")
    result = []
    for index, anchor in enumerate(soup.select("a.question-title")):
        parent = anchor.find_parent("div", class_="content")
        sapo = parent.select_one(".question-sapo") if parent is not None else None
        if parent is None or sapo is None:
            raise ValueError("Listing đổi layout question-title/question-sapo")
        href = anchor.get("href", "")
        if not isinstance(href, str):
            raise TypeError("Listing có link không hợp lệ")
        target = urljoin(url, href)
        if urlsplit(target).hostname != "chinhsachonline.chinhphu.vn":
            raise ValueError("Listing có link ngoài host")
        time_node = parent.select_one(".time")
        result.append(
            {
                "source_url": target,
                "title": anchor.get_text(" ", strip=True),
                "preview": sapo.get_text(" ", strip=True),
                "publication_text": time_node.get_text(" ", strip=True)
                if time_node is not None
                else None,
                "listing_locator": f"a.question-title[{index}]",
            }
        )
    if not result:
        raise ValueError("Listing không có question-title; không coi là trang rỗng hợp lệ")
    return result


def acquire_sources(
    listing_urls: list[str],
    base_catalog: Path,
    scope_config: Path,
    project_root: Path,
    output_dir: Path,
) -> dict:
    """Tải tối đa ba trang đồng thời; catalog chỉ nhận QA tách được ranh giới."""
    if not listing_urls or len(set(listing_urls)) != len(listing_urls):
        raise ValueError("Danh sách listing rỗng hoặc trùng URL")
    root, output = Path(project_root).resolve(), Path(output_dir).resolve()
    output.relative_to(root)
    catalog = strict_json(Path(base_catalog).read_bytes())
    config = strict_json(Path(scope_config).read_bytes())
    if catalog.get("namespace") != "expand" or config.get("namespace") != "expand":
        raise ValueError("Nguồn/config phải thuộc expand")
    output.mkdir(parents=True, exist_ok=False)
    records = {r["source_url"]: r for r in catalog["records"]}
    ledger, candidates = [], {}

    def fetch(url):
        row = {"source_url": url, "checked_at": datetime.now(UTC).isoformat()}
        try:
            raw = _download(url)
            path = output / (digest(url.encode())[:20] + ".body")
            path.write_bytes(raw)
            row.update(
                status="DOWNLOADED",
                path=str(path.relative_to(root)),
                sha256=digest(raw),
                bytes=len(raw),
            )
            return row, raw
        except (OSError, ValueError, HTTPException) as error:
            row.update(status="FAILED", error=f"{type(error).__name__}: {error}")
            return row, None

    with ThreadPoolExecutor(max_workers=3) as pool:
        for row, raw in pool.map(fetch, listing_urls):
            row["role"] = "PUBLISHER_LISTING"
            ledger.append(row)
            if raw is None:
                continue
            try:
                found = listing_candidates(raw, row["source_url"])
            except ValueError as error:
                row.update(status="LAYOUT_REJECTED", error=str(error))
                continue
            for candidate in found:
                preview = {
                    "question": candidate["title"] + "\n" + candidate["preview"],
                    "instrument_ids": [],
                }
                decision = _scope(preview, config)
                discover = decision in {"IN_SCOPE_BY_RULE", "CANDIDATE"} or bool(
                    re.search(r"\bhđlđ\b|\btctn\b|\bbhxh\b", preview["question"], re.IGNORECASE)
                )
                candidate.update(
                    listing_source=row["source_url"],
                    discovery_scope=decision,
                    discovery_rule_ids=preview["rule_ids"],
                    fetch_candidate=discover,
                )
                candidates.setdefault(candidate["source_url"], candidate)
        urls = sorted(
            url
            for url, candidate in candidates.items()
            if candidate["fetch_candidate"] and url not in records
        )
        for row, raw in pool.map(fetch, urls):
            row["role"] = "PUBLISHER_QA"
            ledger.append(row)
            if raw is None:
                continue
            try:
                extracted = extract_official_qa(raw, row["source_url"])
                if extracted["reference_answer"].strip() == "Trả lời":
                    raise ValueError("Nguồn chưa có nội dung trả lời")
            except (ValueError, UnicodeError, OSError) as error:
                row.update(status="INTAKE_REJECTED", error=str(error))
                continue
            preview = candidates[row["source_url"]]
            records[row["source_url"]] = {
                "source_id": "official-qa:" + digest(row["source_url"].encode())[:20],
                "source_url": row["source_url"],
                "checked_at": row["checked_at"],
                "title": preview["title"],
                "publication_text": preview["publication_text"],
                "raw_artifact": {
                    "path": row["path"],
                    "sha256": row["sha256"],
                    "locator": row["source_url"],
                },
                "decoded_html_sha256": extracted["decoded_html_sha256"],
                "observed_research_features": [],
                "discovery": preview,
                "label_origin": "AUTO_SOURCE_DERIVED",
                "benchmark_eligible": False,
            }
    result = {
        "schema_version": 1,
        "namespace": "expand",
        "records": list(records.values()),
        "selection_design": "DETERMINISTIC_PUBLISHER_LISTINGS_NOT_PROBABILITY_SAMPLE",
        "responsible_person": "Trần Phúc Toàn",
    }
    receipt = {
        "schema_version": 1,
        "namespace": "expand",
        "status": "ACQUISITION_FINISHED",
        "base_catalog_sha256": digest(Path(base_catalog).read_bytes()),
        "scope_config_sha256": digest(Path(scope_config).read_bytes()),
        "code_sha256": digest(Path(__file__).read_bytes()),
        "listing_urls": listing_urls,
        "counts": {
            "base_cases": len(catalog["records"]),
            "catalog_cases": len(records),
            "discovered_urls": len(candidates),
            "fetched_qa": len(urls),
            "failed_or_rejected": sum(r["status"] != "DOWNLOADED" for r in ledger),
        },
        "manual_review_required": False,
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    for name, value in (
        ("catalog.json", result),
        ("receipt.json", receipt),
        ("discovery_ledger.json", list(candidates.values())),
        ("access_ledger.json", ledger),
    ):
        (output / name).write_bytes(canonical(value))
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listing-file", type=Path, required=True)
    parser.add_argument("--base-catalog", type=Path, required=True)
    parser.add_argument("--scope-config", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    receipt = acquire_sources(
        strict_json(args.listing_file.read_bytes()),
        args.base_catalog,
        args.scope_config,
        args.project_root,
        args.output_dir,
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
