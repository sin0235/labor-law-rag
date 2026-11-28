"""Tra cứu kho văn bản official_v2 (chốt 18/11, phạm vi Lao động S3) bằng SQLite FTS5.

Chỉ mục được xây 1 lần xuống file SQLite để máy cục bộ mở tức thì (~10ms, gần như 0 MB RAM),
hỗ trợ đầy đủ API như `CorpusBrowser` và tự ánh xạ trích dẫn từ Kaggle GPU Worker theo
`(document_number, Điều)` sang đúng văn bản/Điều luật trong `r9`.
"""

from __future__ import annotations

import difflib
import gzip
import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
import urllib.error
import urllib.request
from html import escape
from pathlib import Path
from urllib.parse import quote

EFF_STATUS_LABELS: dict[str, str] = {
    "CHL": "Còn hiệu lực",
    "HHL1P": "Hết hiệu lực một phần",
    "HHL": "Hết hiệu lực",
    "TNHL": "Tạm ngưng hiệu lực",
    "CCHL": "Chưa có hiệu lực",
    "KCPH": "Không còn phù hợp",
}

_ARTICLE_NUM_RE = re.compile(r"điều\s+(\d+[a-z]?)", re.IGNORECASE)
_FTS_TOKEN_RE = re.compile(r"[^\w]+", re.UNICODE)
_DOC_REF_RE = re.compile(
    r"(?<![/\w])("
    r"\d{1,4}/\d{4}/[A-ZĐƯƠĂÂÊÔa-zđươăâêô0-9\-]{2,24}"
    r"|\d{1,4}/(?:[A-ZĐ]{2,6}(?:-[A-ZĐ0-9]{2,10})+)"
    r"|Hiến\s+pháp\s+năm\s+\d{4}"
    r")(?![/\w])"
)
_SCHEMA_VERSION = "r9_s3_fts5_v4"

# Chuẩn hóa đầy đủ mọi mã quan hệ VBPL (theo `official/relations.py` và `relations_official.jsonl`)
_NORMALIZE_REL_TYPE: dict[str, str] = {
    "CODE_1": "REPEALS",
    "CODE_2": "RELATED",
    "CODE_3": "LEGAL_BASIS",
    "CODE_4": "REFERENCES",
    "CODE_5": "SUSPENDS",
    "CODE_6": "CORRECTS",
    "CODE_7": "CONSOLIDATES",
    "CODE_8": "GUIDES_APPLICATION",
    "CODE_9": "DETAILS_OR_GUIDES",
    "CODE_10": "AMENDS",
    "CODE_11": "SUSPENDS",
    "CODE_12": "REPLACES",
    "CODE_13": "RELATED",
    "CODE_14": "EXPLAINS",
    "AMEND": "AMENDS",
    "REPEAL": "REPEALS",
    "REPLACE": "REPLACES",
    "GUIDE": "DETAILS_OR_GUIDES",
    "GUIDES": "DETAILS_OR_GUIDES",
}


def _normalize_rel_type(raw: str | None) -> str:
    code = str(raw or "REFERENCES").strip().upper()
    return _NORMALIZE_REL_TYPE.get(code, code)


def _fold(value: str | None) -> str:
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKD", value.replace("Đ", "D").replace("đ", "d"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


def _fts_query(raw: str) -> str:
    tokens = [tok for tok in _FTS_TOKEN_RE.split((raw or "").strip()) if len(tok) >= 2]
    if not tokens:
        return ""
    # Giới hạn tối đa 10 từ khóa để FTS5 luôn nhanh <10ms
    unique: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        low = tok.casefold()
        if low not in seen:
            seen.add(low)
            unique.append(tok)
        if len(unique) >= 10:
            break
    return " AND ".join(f'"{tok}"*' for tok in unique)


def _fts_or_query(raw: str) -> str:
    stopwords = {
        "của",
        "các",
        "những",
        "theo",
        "trong",
        "được",
        "không",
        "phải",
        "như",
        "nào",
        "bao",
        "nhiêu",
        "khi",
        "cho",
        "với",
        "tại",
        "đối",
        "người",
        "quy",
        "định",
        "luật",
        "hỏi",
        "tôi",
        "bạn",
        "mình",
        "làm",
        "việc",
        "nếu",
        "thì",
        "sao",
        "đúng",
        "hay",
        "một",
        "có",
    }
    tokens = [
        tok
        for tok in _FTS_TOKEN_RE.split((raw or "").strip())
        if len(tok) >= 2 and tok.casefold() not in stopwords
    ]
    if not tokens:
        tokens = [tok for tok in _FTS_TOKEN_RE.split((raw or "").strip()) if len(tok) >= 2]
    unique: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        low = tok.casefold()
        if low not in seen:
            seen.add(low)
            unique.append(tok)
        if len(unique) >= 8:
            break
    return " OR ".join(f'"{tok}"' for tok in unique)


_VBPL_GATEWAY_URL = "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/{}"
_VBPL_USER_AGENT = "TLCN legal corpus research"
_ARTICLE_HEAD_RE = re.compile(r"^\s*điều\s+(\d+[a-z]?)(?:\s*[\.:–\-]|$)", re.IGNORECASE)


def _slugify(title: str, limit: int = 120) -> str:
    folded = _fold(title)
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(slug) > limit:
        slug = slug[:limit].rsplit("-", 1)[0] or slug[:limit]
    return slug or "van-ban"


def _source_url_for_doc(doc_id: str, title: str = "") -> str | None:
    if doc_id:
        if title:
            return f"https://vbpl.vn/van-ban/chi-tiet/{_slugify(title)}--{quote(doc_id, safe='')}"
        if doc_id.isdigit():
            return f"https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID={doc_id}"
    return None


def _annotate_vbpl_html_anchors(sanitized_html: str) -> str:
    """Gắn thuộc tính `data-article-label` vào các đoạn bắt đầu bằng `Điều X.` để mục lục và highlight cuộn chính xác."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(sanitized_html, "html.parser")
    # Đánh dấu bảng đầu tiên là bảng Quốc hiệu (không vẽ khung viền thô dù HTML gốc có border="1")
    first_table = soup.find("table")
    if first_table is not None:
        header_text = _fold(first_table.get_text(" ", strip=True))
        if "cong hoa xa hoi chu nghia viet nam" in header_text or "doc lap" in header_text:
            existing = [c for c in (first_table.get("class") or []) if c != "vbpl-data-table"]
            for cls in ("vbpl-layout-table", "vbpl-header-table"):
                if cls not in existing:
                    existing.append(cls)
            first_table["class"] = existing
            if first_table.parent and "vbpl-table-scroll" in (
                first_table.parent.get("class") or []
            ):
                first_table.parent.unwrap()

    seen_articles: set[str] = set()
    for block in soup.find_all(["p", "div", "h1", "h2", "h3", "h4"]):
        # Chỉ gắn vào block lá chứa chữ (tránh gắn vào wrapper bọc cả trang)
        if block.name == "div" and block.find(["p", "div", "table"]):
            continue
        txt = block.get_text(" ", strip=True)
        if not txt:
            continue
        m = _ARTICLE_HEAD_RE.match(txt)
        if m:
            art_key = m.group(1).casefold()
            if art_key not in seen_articles:
                seen_articles.add(art_key)
                block["data-article-label"] = art_key
                block["id"] = f"article-{art_key}"
                existing = list(block.get("class") or [])
                if "vbpl-article-head" not in existing:
                    block["class"] = [*existing, "vbpl-article-head"]
    return str(soup)


def _render_structured_paper_html(doc: dict, prov_rows: list[sqlite3.Row]) -> str:
    """Dựng tờ văn bản giấy hành chính chuẩn Việt Nam từ toàn bộ Điều luật khi chưa tải được HTML gốc."""
    issuer = escape(str(doc.get("issuer") or "").upper())
    number = escape(str(doc.get("document_number") or ""))
    kind = escape(str(doc.get("kind") or "").upper())
    title = escape(str(doc.get("title") or ""))
    issue_date = str(doc.get("issue_date") or "")
    date_line = ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", issue_date):
        y, m, d = issue_date.split("-")
        date_line = f"ngày {int(d)} tháng {int(m)} năm {y}"

    parts: list[str] = [
        '<table class="vbpl-header-table"><tbody><tr>',
        f'<td class="source-align-center"><strong>{issuer or "&nbsp;"}</strong><br>'
        + (f"<span>Số: {number}</span>" if number else "")
        + "</td>",
        '<td class="source-align-center"><strong>CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</strong><br>'
        "<strong>Độc lập - Tự do - Hạnh phúc</strong>"
        + (f"<br><em>{escape(date_line)}</em>" if date_line else "")
        + "</td>",
        "</tr></tbody></table>",
    ]
    if kind:
        parts.append(f'<p class="source-align-center vbpl-doc-kind"><strong>{kind}</strong></p>')
    parts.append(f'<p class="source-align-center vbpl-doc-title"><strong>{title}</strong></p>')

    last_chapter = ""
    last_section = ""
    for row in prov_rows:
        try:
            path_items = json.loads(row["path_json"])
        except ValueError:
            path_items = []
        for item in path_items:
            if isinstance(item, str) and item.startswith("Chương ") and item != last_chapter:
                last_chapter = item
                last_section = ""
                parts.append(
                    f'<p class="source-align-center vbpl-chapter-head"><strong>{escape(item)}</strong></p>'
                )
            elif isinstance(item, str) and item.startswith("Mục ") and item != last_section:
                last_section = item
                parts.append(
                    f'<p class="source-align-center vbpl-section-head"><strong>{escape(item)}</strong></p>'
                )
        art_key = str(row["label_norm"] or "").strip()
        prov_id = str(row["provision_id"] or "")
        raw_text = str(row["text"] or "").strip()
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        if not lines:
            continue
        first_line = lines[0]
        # Tô đậm phần "Điều X. Tên điều" ở dòng đầu
        m = re.match(r"^(Điều\s+\d+[a-z]?\.(?:\s+[^.\n]+)?)", first_line, re.IGNORECASE)
        if m:
            head_part = escape(m.group(1))
            rest_part = escape(first_line[m.end() :])
            first_html = f"<strong>{head_part}</strong>{rest_part}"
        else:
            first_html = f"<strong>{escape(first_line)}</strong>"
        parts.append(
            f'<p class="vbpl-article-head" id="article-{escape(art_key)}" '
            f'data-article-label="{escape(art_key)}" data-provision-id="{escape(prov_id)}">'
            f"{first_html}</p>"
        )
        for line in lines[1:]:
            parts.append(
                f'<p class="source-align-justify" data-article-body="{escape(art_key)}">{escape(line)}</p>'
            )
    return "\n".join(parts)


def _corpus_fingerprint(corpus_dir: Path, scope: str) -> str:
    parts = [_SCHEMA_VERSION, scope, str(corpus_dir.resolve())]
    for name in ("scope_s3.json", "documents.jsonl", "provisions.jsonl", "relations.jsonl"):
        path = corpus_dir / name
        if path.exists():
            st = path.stat()
            parts.append(f"{name}:{st.st_size}:{int(st.st_mtime)}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _build_sqlite_catalog(
    corpus_dir: Path,
    db_path: Path,
    *,
    scope: str = "s3",
    snapshot_cutoff: str = "2026-11-18",
) -> None:
    """Nạp dữ liệu `official_v2` (phạm vi S3) vào SQLite FTS5 an toàn qua file tạm."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".building.sqlite3")
    if tmp_path.exists():
        tmp_path.unlink()

    scope_data = json.loads((corpus_dir / "scope_s3.json").read_text(encoding="utf-8"))
    allowed_ids: set[str] | None = set(scope_data["docs"]) if scope == "s3" else None
    tiers: dict[str, str] = scope_data.get("tiers") or {}

    conn = sqlite3.connect(str(tmp_path), timeout=30.0)
    try:
        conn.executescript(
            """
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;
            PRAGMA temp_store = MEMORY;
            PRAGMA cache_size = -64000;

            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE documents (
                document_id TEXT PRIMARY KEY,
                document_number TEXT NOT NULL,
                number_norm TEXT NOT NULL,
                title TEXT NOT NULL,
                kind TEXT,
                issuer TEXT,
                issue_date TEXT,
                effective_from TEXT,
                effective_to TEXT,
                eff_status TEXT,
                source_status TEXT,
                tier TEXT,
                has_content INTEGER NOT NULL DEFAULT 0,
                provision_count INTEGER NOT NULL DEFAULT 0,
                source_url TEXT
            );

            CREATE TABLE provisions (
                provision_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                display_order INTEGER NOT NULL,
                label_raw TEXT NOT NULL,
                label_norm TEXT NOT NULL,
                heading_text TEXT NOT NULL,
                path_json TEXT NOT NULL,
                text TEXT NOT NULL,
                expiry_state TEXT
            );

            CREATE TABLE relations (
                relation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_doc_id TEXT NOT NULL,
                target_doc_id TEXT NOT NULL,
                relation_type TEXT NOT NULL,
                part TEXT
            );

            CREATE TABLE article_links (
                source_prov_id TEXT NOT NULL,
                target_prov_id TEXT NOT NULL,
                link_type TEXT NOT NULL,
                PRIMARY KEY (source_prov_id, target_prov_id)
            );

            CREATE TABLE external_doc_labels (
                document_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                title TEXT NOT NULL,
                source_url TEXT
            );

            CREATE TABLE doc_number_index (
                number_norm TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                in_catalog INTEGER NOT NULL DEFAULT 0,
                title TEXT NOT NULL,
                source_url TEXT
            );

            CREATE VIRTUAL TABLE documents_fts USING fts5(
                document_id UNINDEXED,
                document_number,
                title,
                issuer,
                kind,
                tokenize='unicode61 remove_diacritics 2'
            );

            CREATE VIRTUAL TABLE provisions_fts USING fts5(
                provision_id UNINDEXED,
                document_id UNINDEXED,
                heading_text,
                text,
                tokenize='unicode61 remove_diacritics 2'
            );
            """
        )

        # 1. Nạp cờ hết hiệu lực theo từng Điều (nếu có)
        expiry_map: dict[tuple[str, str], str] = {}
        expiry_path = corpus_dir / "provision_expiry_flags.jsonl"
        if expiry_path.is_file():
            with expiry_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    doc_id = str(row.get("doc_id") or "")
                    if allowed_ids is not None and doc_id not in allowed_ids:
                        continue
                    art = str(row.get("article_label") or "").strip().casefold()
                    state = str(row.get("state_code") or "").strip()
                    if doc_id and art and state:
                        expiry_map[(doc_id, art)] = state

        # 2. Nạp documents thuộc phạm vi đã chọn (đồng thời giữ nhãn cho văn bản liên kết ngoài S3
        # và lập chỉ mục số hiệu toàn bộ 57.634 văn bản để tự động bôi xanh link trong nội dung)
        kept_doc_ids: set[str] = set()
        ext_doc_info: dict[str, tuple[str, str, str | None]] = {}
        # number_norm -> (priority_tuple, doc_id, in_catalog, title, source_url)
        num_index_best: dict[str, tuple[tuple[int, int, str], str, int, str, str | None]] = {}

        def _register_number_index(
            key_raw: str,
            did: str,
            in_cat: int,
            eff_code: str,
            issue_dt: str,
            doc_title: str,
            src_url: str | None,
        ) -> None:
            norm = _fold(key_raw)
            if not norm or len(norm) < 4:
                return
            prio = (in_cat, 1 if eff_code in {"CHL", "HHL1P"} else 0, issue_dt or "")
            cur = num_index_best.get(norm)
            if cur is None or prio > cur[0]:
                num_index_best[norm] = (prio, did, in_cat, doc_title, src_url)

        doc_batch: list[tuple] = []
        doc_fts_batch: list[tuple] = []
        with (corpus_dir / "documents.jsonl").open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                d = json.loads(line)
                doc_id = str(d.get("id") or "")
                if not doc_id:
                    continue
                number = str(d.get("number") or "").strip()
                title = str(d.get("title") or "").strip()
                issue_date = str(d.get("issue_date") or "").strip() or None
                eff_code = str(d.get("eff_status") or "").strip() or None
                source_url = _source_url_for_doc(doc_id, title)
                in_cat = 0 if (allowed_ids is not None and doc_id not in allowed_ids) else 1
                if number and number.casefold() != "không số":
                    _register_number_index(
                        number,
                        doc_id,
                        in_cat,
                        eff_code or "",
                        issue_date or "",
                        title or number,
                        source_url,
                    )
                if title and _fold(title).startswith("hien phap nam "):
                    _register_number_index(
                        title,
                        doc_id,
                        in_cat,
                        eff_code or "",
                        issue_date or "",
                        title,
                        source_url,
                    )
                if not in_cat:
                    label = number or title
                    if label:
                        ext_doc_info[doc_id] = (
                            label,
                            title or label,
                            source_url,
                        )
                    continue
                kept_doc_ids.add(doc_id)
                title = title or "Chưa có tiêu đề"
                kind = str(d.get("doc_type") or "").strip() or None
                issuer = str(d.get("agency") or "").strip() or None
                valid_from = str(d.get("valid_from") or "").strip() or None
                valid_to = str(d.get("valid_to") or "").strip() or None
                source_status = EFF_STATUS_LABELS.get(eff_code or "", eff_code or "Chưa xác định")
                tier = str(tiers.get(doc_id) or "")
                has_content = 1 if d.get("has_content") else 0
                doc_batch.append(
                    (
                        doc_id,
                        number,
                        _fold(number),
                        title,
                        kind,
                        issuer,
                        issue_date,
                        valid_from,
                        valid_to,
                        eff_code,
                        source_status,
                        tier,
                        has_content,
                        0,
                        source_url,
                    )
                )
                doc_fts_batch.append((doc_id, number, title, issuer or "", kind or ""))
                if len(doc_batch) >= 2000:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        doc_batch,
                    )
                    conn.executemany(
                        "INSERT INTO documents_fts VALUES (?,?,?,?,?)",
                        doc_fts_batch,
                    )
                    doc_batch.clear()
                    doc_fts_batch.clear()
        if doc_batch:
            conn.executemany(
                "INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                doc_batch,
            )
            conn.executemany("INSERT INTO documents_fts VALUES (?,?,?,?,?)", doc_fts_batch)

        # 3. Nạp provisions thuộc kept_doc_ids
        prov_counts: dict[str, int] = {}
        prov_batch: list[tuple] = []
        prov_fts_batch: list[tuple] = []
        total_provs = 0
        with (corpus_dir / "provisions.jsonl").open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                # Lọc nhanh bằng chuỗi trước khi parse JSON với file 1.9GB
                p = json.loads(line)
                doc_id = str(p.get("doc_id") or "")
                if doc_id not in kept_doc_ids:
                    continue
                prov_id = str(p.get("provision_id") or "")
                if not prov_id:
                    continue
                order = prov_counts.get(doc_id, 0) + 1
                prov_counts[doc_id] = order
                raw_label = str(p.get("label") or "").strip()
                label_norm = raw_label.casefold()
                label_display = f"Điều {raw_label}" if raw_label else f"Mục {order}"
                raw_heading = str(p.get("heading") or "").strip()
                heading_text = f"{label_display}. {raw_heading}" if raw_heading else label_display
                path_parts: list[str] = []
                chap = p.get("chapter")
                if isinstance(chap, dict):
                    c_lbl = str(chap.get("label") or "").strip()
                    c_tit = str(chap.get("title") or "").strip()
                    if c_lbl or c_tit:
                        path_parts.append(
                            f"Chương {c_lbl}: {c_tit}".strip(": ") if c_lbl else c_tit
                        )
                sec = p.get("section")
                if isinstance(sec, dict):
                    s_lbl = str(sec.get("label") or "").strip()
                    s_tit = str(sec.get("title") or "").strip()
                    if s_lbl or s_tit:
                        path_parts.append(f"Mục {s_lbl}: {s_tit}".strip(": ") if s_lbl else s_tit)
                path_parts.append(label_display)
                text = str(p.get("text") or "").strip()
                expiry = expiry_map.get((doc_id, label_norm))
                prov_batch.append(
                    (
                        prov_id,
                        doc_id,
                        order,
                        label_display,
                        label_norm,
                        heading_text,
                        json.dumps(path_parts, ensure_ascii=False),
                        text,
                        expiry,
                    )
                )
                prov_fts_batch.append((prov_id, doc_id, heading_text, text))
                total_provs += 1
                if len(prov_batch) >= 2000:
                    conn.executemany(
                        "INSERT OR REPLACE INTO provisions VALUES (?,?,?,?,?,?,?,?,?)",
                        prov_batch,
                    )
                    conn.executemany(
                        "INSERT INTO provisions_fts VALUES (?,?,?,?)",
                        prov_fts_batch,
                    )
                    prov_batch.clear()
                    prov_fts_batch.clear()
        if prov_batch:
            conn.executemany(
                "INSERT OR REPLACE INTO provisions VALUES (?,?,?,?,?,?,?,?,?)",
                prov_batch,
            )
            conn.executemany("INSERT INTO provisions_fts VALUES (?,?,?,?)", prov_fts_batch)

        conn.executemany(
            "UPDATE documents SET provision_count = ? WHERE document_id = ?",
            [(cnt, did) for did, cnt in prov_counts.items()],
        )

        # 4. Nạp relations (cả relations_official.jsonl chính thức từ VBPL lẫn relations.jsonl), lọc trùng
        # Chỉ giữ quan hệ mà cả 2 đầu đều có tên/số hiệu thật (trong S3 hoặc trong external_doc_labels), không lộ UUID thô
        total_rels = 0
        seen_rels: set[tuple[str, str, str]] = set()
        used_ext_ids: set[str] = set()
        rel_batch: list[tuple] = []
        for rel_name in ("relations_official.jsonl", "relations.jsonl"):
            rel_path = corpus_dir / rel_name
            if not rel_path.is_file():
                continue
            with rel_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    r = json.loads(line)
                    src = str(r.get("source_id") or "")
                    tgt = str(r.get("target_id") or "")
                    if src not in kept_doc_ids and tgt not in kept_doc_ids:
                        continue
                    if (src not in kept_doc_ids and src not in ext_doc_info) or (
                        tgt not in kept_doc_ids and tgt not in ext_doc_info
                    ):
                        continue
                    rtype = _normalize_rel_type(r.get("type"))
                    key = (src, tgt, rtype)
                    if key in seen_rels or src == tgt:
                        continue
                    seen_rels.add(key)
                    if src not in kept_doc_ids:
                        used_ext_ids.add(src)
                    if tgt not in kept_doc_ids:
                        used_ext_ids.add(tgt)
                    rel_batch.append((src, tgt, rtype, str(r.get("part") or "") or None))
                    total_rels += 1
                    if len(rel_batch) >= 4000:
                        conn.executemany(
                            "INSERT INTO relations (source_doc_id, target_doc_id, relation_type, part) VALUES (?,?,?,?)",
                            rel_batch,
                        )
                        rel_batch.clear()
        if rel_batch:
            conn.executemany(
                "INSERT INTO relations (source_doc_id, target_doc_id, relation_type, part) VALUES (?,?,?,?)",
                rel_batch,
            )
        if used_ext_ids:
            conn.executemany(
                "INSERT OR REPLACE INTO external_doc_labels (document_id, label, title, source_url) VALUES (?,?,?,?)",
                [
                    (eid, ext_doc_info[eid][0], ext_doc_info[eid][1], ext_doc_info[eid][2])
                    for eid in used_ext_ids
                ],
            )
        if num_index_best:
            conn.executemany(
                "INSERT OR REPLACE INTO doc_number_index (number_norm, document_id, in_catalog, title, source_url) VALUES (?,?,?,?,?)",
                [
                    (norm, did, in_cat, doc_title, src_url)
                    for norm, (_prio, did, in_cat, doc_title, src_url) in num_index_best.items()
                ],
            )

        # 4b. Nạp article_links từ article_equiv.jsonl và article_edges.jsonl để hỗ trợ Đối chiếu phiên bản
        prov_by_doc_label: dict[tuple[str, str], str] = {}
        for p_id, d_id, lbl_n in conn.execute(
            "SELECT provision_id, document_id, label_norm FROM provisions"
        ):
            prov_by_doc_label.setdefault((d_id, lbl_n), p_id)

        link_batch: list[tuple[str, str, str]] = []
        equiv_path = corpus_dir / "article_equiv.jsonl"
        if equiv_path.is_file():
            with equiv_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    a_raw = str(row.get("a") or "")
                    b_raw = str(row.get("b") or "")
                    if ":" not in a_raw or ":" not in b_raw:
                        continue
                    ad, al = a_raw.split(":", 1)
                    bd, bl = b_raw.split(":", 1)
                    pa = prov_by_doc_label.get((ad, al.casefold()))
                    pb = prov_by_doc_label.get((bd, bl.casefold()))
                    if pa and pb and pa != pb:
                        link_batch.append((pa, pb, "EQUIVALENT"))
                        link_batch.append((pb, pa, "EQUIVALENT"))
        edges_path = corpus_dir / "article_edges.jsonl"
        if edges_path.is_file():
            with edges_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    sd = str(row.get("source_doc_id") or "")
                    sl = str(row.get("source_label") or "").casefold()
                    td = str(row.get("target_doc_id") or "")
                    tl = str(row.get("target_label") or "").casefold()
                    act = str(row.get("action") or "AMEND").strip().upper()
                    ps = prov_by_doc_label.get((sd, sl))
                    pt = prov_by_doc_label.get((td, tl))
                    if ps and pt and ps != pt:
                        link_batch.append((pt, ps, act))
                        link_batch.append((ps, pt, act))
        if link_batch:
            conn.executemany(
                "INSERT OR IGNORE INTO article_links (source_prov_id, target_prov_id, link_type) VALUES (?,?,?)",
                link_batch,
            )

        # 5. Tạo các index tra cứu nhanh + metadata
        conn.executescript(
            """
            CREATE INDEX idx_docs_number_norm ON documents(number_norm);
            CREATE INDEX idx_docs_issue_date ON documents(issue_date DESC, document_number DESC);
            CREATE INDEX idx_docs_kind ON documents(kind);
            CREATE INDEX idx_docs_issuer ON documents(issuer);
            CREATE INDEX idx_provs_doc_order ON provisions(document_id, display_order);
            CREATE INDEX idx_provs_doc_label ON provisions(document_id, label_norm);
            CREATE INDEX idx_rels_source ON relations(source_doc_id);
            CREATE INDEX idx_rels_target ON relations(target_doc_id);
            CREATE INDEX idx_art_links_source ON article_links(source_prov_id);
            """
        )
        fp = _corpus_fingerprint(corpus_dir, scope)
        meta_rows = [
            ("schema_version", _SCHEMA_VERSION),
            ("fingerprint", fp),
            ("snapshot_cutoff", snapshot_cutoff),
            ("scope", "OFFICIAL_V2_S3" if scope == "s3" else "OFFICIAL_V2_ALL"),
            ("documents", str(len(kept_doc_ids))),
            ("provisions", str(total_provs)),
            ("relations", str(total_rels)),
        ]
        conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", meta_rows)
        conn.commit()
    finally:
        conn.close()

    tmp_path.replace(db_path)


class OfficialV2Catalog:
    """Kho tra cứu SQLite FTS5 cho bản official_v2 r9 (9.674 văn bản Lao động S3, chốt 18/11)."""

    def __init__(self, db_path: str | Path, *, raw_dir: str | Path | None = None) -> None:
        self.db_path = Path(db_path).resolve()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA query_only = ON;")
        meta = dict(self._conn.execute("SELECT key, value FROM meta").fetchall())
        self.snapshot_cutoff = meta.get("snapshot_cutoff") or "2026-11-18"
        self.scope = meta.get("scope") or "OFFICIAL_V2_S3"
        self._doc_count = int(meta.get("documents") or 0)
        self._prov_count = int(meta.get("provisions") or 0)
        self._rel_count = int(meta.get("relations") or 0)
        self.input_hashes: dict[str, str] = {
            "logical_units/logical_retrieval_units.jsonl": meta.get(
                "fingerprint", "official-v2-r9"
            ),
            "catalog/expanded.json": meta.get("fingerprint", "official-v2-r9"),
        }
        self._facets_cache: dict | None = None
        if raw_dir is not None:
            self._raw_archive_dir = Path(raw_dir).resolve()
        else:
            root = next(
                (p for p in self.db_path.parents if (p / "pyproject.toml").is_file()),
                self.db_path.parent,
            )
            self._raw_archive_dir = root / "data/raw/vbpl_r9_s3/archive"
        self._raw_write_lock = threading.Lock()

    @classmethod
    def from_corpus_dir(
        cls,
        corpus_dir: str | Path,
        *,
        db_path: str | Path,
        scope: str = "s3",
        snapshot_cutoff: str = "2026-11-18",
    ) -> OfficialV2Catalog:
        corpus = Path(corpus_dir).resolve()
        target_db = Path(db_path).resolve()
        expected_fp = _corpus_fingerprint(corpus, scope)
        needs_build = not target_db.is_file()
        if not needs_build:
            try:
                chk = sqlite3.connect(str(target_db))
                row = chk.execute("SELECT value FROM meta WHERE key = 'fingerprint'").fetchone()
                chk.close()
                if not row or row[0] != expected_fp:
                    needs_build = True
            except sqlite3.Error:
                needs_build = True
        if needs_build:
            _build_sqlite_catalog(
                corpus,
                target_db,
                scope=scope,
                snapshot_cutoff=snapshot_cutoff,
            )
        return cls(target_db)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _get_or_fetch_vbpl_html(self, document_id: str) -> str | None:
        """Đọc trực tiếp bản raw `.json.gz` trong `data/raw/vbpl_r9_s3/archive/`; thiếu thì tải về đúng đó."""
        raw_bytes: bytes | None = None
        raw_file = self._raw_archive_dir / f"{document_id}.json.gz"
        if raw_file.is_file():
            try:
                raw_bytes = gzip.decompress(raw_file.read_bytes())
            except OSError:
                raw_bytes = None

        if raw_bytes is None:
            if os.environ.get("LEXI_DISABLE_VBPL_LIVE_FETCH") == "1":
                return None
            req = urllib.request.Request(
                _VBPL_GATEWAY_URL.format(quote(document_id, safe="")),
                headers={"User-Agent": _VBPL_USER_AGENT, "Accept-Encoding": "identity"},
            )
            try:
                with urllib.request.urlopen(req, timeout=12) as resp:
                    if resp.status != 200:
                        return None
                    raw_bytes = resp.read()
            except (urllib.error.URLError, OSError, TimeoutError):
                return None

            # Lưu nguyên bản raw `.json.gz` vào đúng kho data/raw (không ghi đè nếu crawler vừa ghi)
            try:
                with self._raw_write_lock:
                    if not raw_file.is_file():
                        self._raw_archive_dir.mkdir(parents=True, exist_ok=True)
                        tmp = self._raw_archive_dir / f".{document_id}.tmp.gz"
                        tmp.write_bytes(gzip.compress(raw_bytes))
                        tmp.replace(raw_file)
            except OSError:
                pass

        try:
            payload = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
        except ValueError:
            return None
        data = payload.get("data") if isinstance(payload, dict) else None
        raw_html = ((data or {}).get("documentContent") or {}).get("content")
        if not isinstance(raw_html, str) or len(raw_html.strip()) < 80:
            return None

        from labor_law_rag.api.source_document import sanitize_vbpl_raw_html

        return _annotate_vbpl_html_anchors(sanitize_vbpl_raw_html(raw_html))

    def _linkify_document_references(
        self,
        html: str,
        *,
        current_doc_id: str,
        current_number: str,
    ) -> str:
        """Tự động nhận diện số hiệu văn bản pháp luật khác trong toàn văn và gắn link xanh chuyển trang."""
        if not html:
            return html
        from bs4 import BeautifulSoup, NavigableString

        soup = BeautifulSoup(html, "html.parser")
        current_norm = _fold(current_number)
        candidates: set[str] = set()
        text_nodes: list[NavigableString] = []
        for node in soup.find_all(string=True):
            if not isinstance(node, NavigableString):
                continue
            parent = node.parent
            if parent is None or parent.name in {"a", "script", "style"}:
                continue
            # Không gắn link trên bảng Quốc hiệu đầu văn bản (chứa số hiệu chính văn bản này)
            if parent.find_parent("table", class_="vbpl-header-table") is not None:
                continue
            raw_txt = str(node)
            matches = list(_DOC_REF_RE.finditer(raw_txt))
            if not matches:
                continue
            text_nodes.append(node)
            for m in matches:
                norm = _fold(m.group(1))
                if norm and norm != current_norm:
                    candidates.add(norm)

        if not candidates:
            return html

        # Tra 1 câu SQL duy nhất cho toàn bộ số hiệu tìm thấy trong văn bản (< 1ms)
        lookup: dict[str, tuple[str, int, str, str | None]] = {}
        cand_list = list(candidates)
        try:
            with self._lock:
                for i in range(0, len(cand_list), 200):
                    chunk = cand_list[i : i + 200]
                    placeholders = ",".join("?" for _ in chunk)
                    for row in self._conn.execute(
                        f"SELECT number_norm, document_id, in_catalog, title, source_url "
                        f"FROM doc_number_index WHERE number_norm IN ({placeholders})",
                        chunk,
                    ):
                        if row["document_id"] != current_doc_id:
                            lookup[row["number_norm"]] = (
                                row["document_id"],
                                int(row["in_catalog"] or 0),
                                row["title"] or "",
                                row["source_url"],
                            )
        except sqlite3.OperationalError:
            return html

        if not lookup:
            return html

        changed = False
        for node in text_nodes:
            raw_txt = str(node)
            last_end = 0
            parts: list[object] = []
            node_changed = False
            for m in _DOC_REF_RE.finditer(raw_txt):
                norm = _fold(m.group(1))
                info = lookup.get(norm)
                if info is None:
                    continue
                target_id, in_cat, target_title, ext_url = info
                if in_cat:
                    href = f"/documents/{quote(target_id, safe='')}"
                    a_tag = soup.new_tag(
                        "a",
                        attrs={
                            "class": "vbpl-doc-link",
                            "href": href,
                            "title": target_title or m.group(1),
                        },
                    )
                elif ext_url:
                    a_tag = soup.new_tag(
                        "a",
                        attrs={
                            "class": "vbpl-doc-link is-external",
                            "href": ext_url,
                            "target": "_blank",
                            "rel": "noopener noreferrer",
                            "title": f"{target_title or m.group(1)} (Mở trên VBPL)",
                        },
                    )
                else:
                    continue
                a_tag.string = m.group(1)
                if m.start() > last_end:
                    parts.append(NavigableString(raw_txt[last_end : m.start()]))
                parts.append(a_tag)
                last_end = m.end()
                node_changed = True
            if node_changed:
                if last_end < len(raw_txt):
                    parts.append(NavigableString(raw_txt[last_end:]))
                first = parts[0]
                node.replace_with(first)
                cur = first
                for nxt in parts[1:]:
                    cur.insert_after(nxt)
                    cur = nxt
                changed = True
        return str(soup) if changed else html

    def _row_to_doc(self, row: sqlite3.Row) -> dict:
        source_url = _source_url_for_doc(row["document_id"], row["title"]) or row["source_url"]
        return {
            "document_id": row["document_id"],
            "document_number": row["document_number"],
            "title": row["title"],
            "kind": row["kind"],
            "issuer": row["issuer"],
            "issue_date": row["issue_date"],
            "effective_from": row["effective_from"],
            "effective_to": row["effective_to"],
            "source_status": row["source_status"],
            "identity_status": "UNIQUE_NUMBER",
            "source_urls": [source_url] if source_url else [],
            "provision_count": int(row["provision_count"] or 0),
        }

    def _row_to_provision(self, row: sqlite3.Row) -> dict:
        try:
            path_raw = json.loads(row["path_json"])
        except ValueError:
            path_raw = [row["label_raw"]]
        raw_lbl = str(row["label_raw"] or "")
        # Làm sạch nhãn nội bộ kiểu "Điều 24~2" -> "Điều 24", bỏ mã kỹ thuật
        clean_lbl = re.sub(r"~\d+$", "", raw_lbl).strip()
        heading = re.sub(r"^(Điều\s+\d+[a-z]?)~\d+", r"\1", str(row["heading_text"] or "")).strip()
        return {
            "provision_id": row["provision_id"],
            "document_id": row["document_id"],
            "parent_id": None,
            "node_type": "ARTICLE",
            "heading_text": heading or clean_lbl,
            "label_raw": clean_lbl,
            "display_order": int(row["display_order"] or 0),
            "path_raw": path_raw,
            "identity_status": "RESOLVED",
            "version_count": 1,
            "latest_version_id": row["provision_id"],
        }

    def _facets(self) -> dict:
        if self._facets_cache is not None:
            return self._facets_cache
        with self._lock:
            kinds = [
                r[0]
                for r in self._conn.execute(
                    "SELECT DISTINCT kind FROM documents WHERE kind IS NOT NULL AND kind != '' ORDER BY kind"
                )
            ]
            issuers = [
                r[0]
                for r in self._conn.execute(
                    "SELECT issuer FROM documents WHERE issuer IS NOT NULL AND issuer != '' "
                    "GROUP BY issuer ORDER BY COUNT(*) DESC, issuer ASC LIMIT 80"
                )
            ]
            years = [
                r[0]
                for r in self._conn.execute(
                    "SELECT DISTINCT substr(issue_date, 1, 4) AS y FROM documents "
                    "WHERE issue_date IS NOT NULL AND length(issue_date) >= 4 ORDER BY y DESC"
                )
            ]
        self._facets_cache = {"kinds": kinds, "issuers": issuers, "years": years}
        return self._facets_cache

    def summary(self) -> dict:
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "scope": self.scope,
            "documents": self._doc_count,
            "provisions": self._prov_count,
            "versions": self._prov_count,
            "relations": self._rel_count,
            "version_statuses": {"OFFICIAL_V2_R9": self._prov_count},
            "qa_available": False,
        }

    def health(self) -> dict:
        return {
            "status": "catalog_ready",
            "snapshot_cutoff": self.snapshot_cutoff,
            "qa_available": False,
            "scope": self.scope,
        }

    def documents(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT document_number, title, source_url FROM documents "
                "WHERE source_url IS NOT NULL ORDER BY issue_date DESC LIMIT 500"
            ).fetchall()
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "documents": [
                {
                    "document_number": r["document_number"],
                    "title": r["title"],
                    "source_url": r["source_url"],
                }
                for r in rows
            ],
        }

    def catalog(self, q="", kind="", issuer="", year="", page=1, page_size=20) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        where: list[str] = []
        params: list[object] = []
        q_clean = (q or "").strip()
        q_fold = _fold(q_clean)
        join_fts = ""
        order_by = "d.issue_date DESC, d.document_number DESC, d.document_id DESC"

        if q_clean:
            fts_expr = _fts_query(q_clean)
            if fts_expr:
                join_fts = "JOIN documents_fts f ON f.document_id = d.document_id"
                where.append("f.documents_fts MATCH ?")
                params.append(fts_expr)
                order_by = (
                    "(d.number_norm = ?) DESC, "
                    "(d.tier = 'cited') DESC, "
                    "bm25(documents_fts), d.issue_date DESC"
                )
            else:
                where.append("(d.number_norm LIKE ? OR d.title LIKE ?)")
                params.extend([f"%{q_fold}%", f"%{q_clean}%"])
        if kind:
            where.append("d.kind = ?")
            params.append(kind)
        if issuer:
            where.append("d.issuer = ?")
            params.append(issuer)
        if year:
            where.append("d.issue_date LIKE ?")
            params.append(f"{year}-%")

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        offset = (page - 1) * page_size
        with self._lock:
            total = int(
                self._conn.execute(
                    f"SELECT COUNT(*) FROM documents d {join_fts} {where_sql}",
                    params,
                ).fetchone()[0]
            )
            order_params = [q_fold] if (q_clean and join_fts) else []
            rows = self._conn.execute(
                f"""
                SELECT d.* FROM documents d {join_fts} {where_sql}
                ORDER BY {order_by}
                LIMIT ? OFFSET ?
                """,
                [*params, *order_params, page_size, offset],
            ).fetchall()
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "total": total,
            "documents": [self._row_to_doc(r) for r in rows],
            "page": page,
            "page_size": page_size,
            "facets": self._facets(),
        }

    def _document_relations(self, document_id: str, *, limit: int = 250) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT r.relation_id, r.source_doc_id, r.target_doc_id, r.relation_type, r.part,
                       sd.document_id AS src_in, sd.document_number AS src_num,
                       sd.title AS src_title, sd.source_url AS src_url,
                       sd.issue_date AS src_date, sd.source_status AS src_status,
                       td.document_id AS tgt_in, td.document_number AS tgt_num,
                       td.title AS tgt_title, td.source_url AS tgt_url,
                       td.issue_date AS tgt_date, td.source_status AS tgt_status,
                       esd.label AS esrc_label, esd.title AS esrc_title, esd.source_url AS esrc_url,
                       etd.label AS etgt_label, etd.title AS etgt_title, etd.source_url AS etgt_url
                FROM relations r
                LEFT JOIN documents sd ON sd.document_id = r.source_doc_id
                LEFT JOIN documents td ON td.document_id = r.target_doc_id
                LEFT JOIN external_doc_labels esd ON esd.document_id = r.source_doc_id
                LEFT JOIN external_doc_labels etd ON etd.document_id = r.target_doc_id
                WHERE r.source_doc_id = ? OR r.target_doc_id = ?
                ORDER BY (sd.document_id IS NOT NULL AND td.document_id IS NOT NULL) DESC,
                         CASE r.relation_type
                             WHEN 'AMENDS' THEN 1
                             WHEN 'REPLACES' THEN 2
                             WHEN 'REPEALS' THEN 3
                             WHEN 'DETAILS_OR_GUIDES' THEN 4
                             WHEN 'GUIDES_APPLICATION' THEN 5
                             WHEN 'CONSOLIDATES' THEN 6
                             WHEN 'LEGAL_BASIS' THEN 7
                             WHEN 'REFERENCES' THEN 8
                             ELSE 9
                         END ASC,
                         r.relation_id ASC
                LIMIT ?
                """,
                (document_id, document_id, limit),
            ).fetchall()
        out: list[dict] = []
        for r in rows:
            direction = "OUTGOING" if r["source_doc_id"] == document_id else "INCOMING"
            src_label = (
                r["src_num"]
                or r["src_title"]
                or r["esrc_label"]
                or r["esrc_title"]
                or r["source_doc_id"]
            )
            tgt_label = (
                r["tgt_num"]
                or r["tgt_title"]
                or r["etgt_label"]
                or r["etgt_title"]
                or r["target_doc_id"]
            )
            out.append(
                {
                    "relation_id": str(r["relation_id"]),
                    "layer": "OFFICIAL_V2",
                    "relation_type": r["relation_type"],
                    "verification_status": "VERIFIED",
                    "source_entity_id": r["source_doc_id"],
                    "target_entity_id": r["target_doc_id"],
                    "source_document_id": r["source_doc_id"],
                    "target_document_id": r["target_doc_id"],
                    "source_in_catalog": bool(r["src_in"]),
                    "target_in_catalog": bool(r["tgt_in"]),
                    "source_document_number": src_label,
                    "target_document_number": tgt_label,
                    "source_title": r["src_title"] or r["esrc_title"] or "",
                    "target_title": r["tgt_title"] or r["etgt_title"] or "",
                    "source_issue_date": r["src_date"],
                    "target_issue_date": r["tgt_date"],
                    "source_status": r["src_status"],
                    "target_status": r["tgt_status"],
                    "source_url": r["src_url"] or r["esrc_url"],
                    "target_url": r["tgt_url"] or r["etgt_url"],
                    "direction": direction,
                }
            )
        return out

    def _document_relation_counts(self, document_id: str) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT relation_type, COUNT(*) AS cnt
                FROM relations
                WHERE source_doc_id = ? OR target_doc_id = ?
                GROUP BY relation_type
                ORDER BY cnt DESC
                """,
                (document_id, document_id),
            ).fetchall()
        return {str(r["relation_type"]): int(r["cnt"]) for r in rows}

    def document(self, document_id: str) -> dict:
        with self._lock:
            doc_row = self._conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (document_id,)
            ).fetchone()
            if doc_row is None:
                raise KeyError(document_id)
            prov_rows = self._conn.execute(
                "SELECT * FROM provisions WHERE document_id = ? ORDER BY display_order ASC",
                (document_id,),
            ).fetchall()
        doc_dict = self._row_to_doc(doc_row)
        # Đếm số phiên bản đối chiếu (từ article_links) cho từng Điều của văn bản
        link_counts: dict[str, int] = {}
        try:
            with self._lock:
                for src_pid, cnt in self._conn.execute(
                    """
                    SELECT l.source_prov_id, COUNT(*)
                    FROM article_links l
                    JOIN provisions p ON p.provision_id = l.source_prov_id
                    WHERE p.document_id = ?
                    GROUP BY l.source_prov_id
                    """,
                    (document_id,),
                ):
                    link_counts[src_pid] = int(cnt)
        except sqlite3.OperationalError:
            pass
        # Bỏ các mục phụ lục/ký tên nội bộ (như `:appendix:article-4`, `whole-doc`, `section-*`) khỏi Mục lục
        clean_prov_rows = [
            r
            for r in prov_rows
            if ":appendix:" not in str(r["provision_id"])
            and not re.match(
                r"^(?:article|section|chapter|clause|whole)[-_]",
                str(r["label_norm"] or ""),
                re.IGNORECASE,
            )
        ]
        provisions = []
        for r in clean_prov_rows or prov_rows:
            item = self._row_to_provision(r)
            item["version_count"] = 1 + link_counts.get(item["provision_id"], 0)
            provisions.append(item)
        relations = self._document_relations(document_id, limit=80)
        relation_counts = self._document_relation_counts(document_id)
        relations_total = sum(relation_counts.values())
        comparable_count = sum(1 for item in provisions if int(item.get("version_count") or 0) >= 2)
        full_html = self._get_or_fetch_vbpl_html(document_id)
        if not full_html:
            full_html = _render_structured_paper_html(doc_dict, prov_rows)
        full_html = self._linkify_document_references(
            full_html,
            current_doc_id=document_id,
            current_number=str(doc_dict.get("document_number") or ""),
        )
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "document": doc_dict,
            "provisions": provisions,
            "full_html": full_html,
            "coverage_note": "",
            "relations": relations[:60],
            "relations_total": relations_total,
            "relation_counts": relation_counts,
            "comparable_count": comparable_count,
            "version_count": len(provisions),
        }

    def _build_version_payload(
        self,
        p_row: sqlite3.Row,
        doc_row: sqlite3.Row,
        *,
        version_kind: str = "SOURCE_SNAPSHOT_CANDIDATE",
        link_type: str = "",
    ) -> dict:
        doc = self._row_to_doc(doc_row)
        prov_id = p_row["provision_id"]
        interval = {
            "interval_id": f"int-{prov_id}",
            "valid_from": doc["effective_from"] or doc["issue_date"],
            "valid_to": doc["effective_to"],
            "start_bound_state": "KNOWN"
            if (doc["effective_from"] or doc["issue_date"])
            else "UNKNOWN",
            "end_bound_state": (
                "KNOWN"
                if doc["effective_to"]
                else (
                    "OPEN_ENDED_VERIFIED"
                    if doc_row["eff_status"] in {"CHL", "HHL1P"}
                    else "UNKNOWN"
                )
            ),
            "verification_status": "VERIFIED" if doc_row["eff_status"] == "CHL" else "CANDIDATE",
            "layer": "OFFICIAL_V2",
            "expiry_state": p_row["expiry_state"],
        }
        return {
            "version_id": prov_id,
            "provision_id": prov_id,
            "document_id": doc_row["document_id"],
            "document_number": doc["document_number"],
            "document_title": doc["title"],
            "link_type": link_type,
            "version_kind": version_kind,
            "verification_status": "VERIFIED",
            "content_hash": hashlib.sha256(p_row["text"].encode("utf-8")).hexdigest()[:16],
            "artifact_id": doc_row["document_id"],
            "text": p_row["text"],
            "source_locator": f"{p_row['label_raw']} · {doc['document_number']}".strip(" ·"),
            "source_url": doc["source_urls"][0] if doc["source_urls"] else None,
            "document_reader_url": (
                f"/documents/{quote(doc_row['document_id'], safe='')}"
                f"?provision={quote(prov_id, safe='')}"
            ),
            "content_verification_status": "SOURCE_CONTENT_VERIFIED",
            "layer": "OFFICIAL_V2",
            "intervals": [interval],
        }

    def provision(self, provision_id: str, page=1, page_size=20) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        with self._lock:
            p_row = self._conn.execute(
                "SELECT * FROM provisions WHERE provision_id = ?", (provision_id,)
            ).fetchone()
            if p_row is None:
                raise KeyError(provision_id)
            doc_row = self._conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (p_row["document_id"],)
            ).fetchone()
            if doc_row is None:
                raise KeyError(p_row["document_id"])
            linked_rows: list[tuple[sqlite3.Row, sqlite3.Row, str]] = []
            try:
                for lp_row in self._conn.execute(
                    """
                    SELECT p.*, l.link_type
                    FROM article_links l
                    JOIN provisions p ON p.provision_id = l.target_prov_id
                    WHERE l.source_prov_id = ?
                    LIMIT 12
                    """,
                    (provision_id,),
                ).fetchall():
                    ld_row = self._conn.execute(
                        "SELECT * FROM documents WHERE document_id = ?", (lp_row["document_id"],)
                    ).fetchone()
                    if ld_row is not None:
                        linked_rows.append((lp_row, ld_row, str(lp_row["link_type"] or "")))
            except sqlite3.OperationalError:
                pass
        doc = self._row_to_doc(doc_row)
        prov = self._row_to_provision(p_row)
        versions = [self._build_version_payload(p_row, doc_row)]
        for lp_row, ld_row, ltype in linked_rows:
            versions.append(
                self._build_version_payload(
                    lp_row, ld_row, version_kind="RELATED_VERSION", link_type=ltype
                )
            )
        prov["version_count"] = len(versions)
        relations = self._document_relations(doc_row["document_id"])
        start, end = (page - 1) * page_size, page * page_size
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "provision": prov,
            "document": doc,
            "versions": versions[start:end],
            "relations": relations[start:end],
            "relations_total": len(relations),
            "total": len(versions),
            "page": page,
            "page_size": page_size,
        }

    def compare(self, provision_id: str, left_version: str, right_version: str) -> dict:
        """Đối chiếu nguyên văn giữa hai phiên bản/điều khoản liên kết."""
        with self._lock:
            l_prov = self._conn.execute(
                "SELECT * FROM provisions WHERE provision_id = ?", (left_version,)
            ).fetchone()
            r_prov = self._conn.execute(
                "SELECT * FROM provisions WHERE provision_id = ?", (right_version,)
            ).fetchone()
            if l_prov is None or r_prov is None:
                raise KeyError(left_version if l_prov is None else right_version)
            l_doc = self._conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (l_prov["document_id"],)
            ).fetchone()
            r_doc = self._conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (r_prov["document_id"],)
            ).fetchone()
        if l_doc is None or r_doc is None:
            raise KeyError(provision_id)
        left = self._build_version_payload(l_prov, l_doc)
        right = self._build_version_payload(r_prov, r_doc, version_kind="RELATED_VERSION")
        if max(len(left["text"]), len(right["text"])) > 80_000:
            raise ValueError("Đối chiếu hỗ trợ tối đa 80.000 ký tự mỗi phiên bản")
        left_tokens = re.findall(r"\s+|[^\s]+", left["text"])
        right_tokens = re.findall(r"\s+|[^\s]+", right["text"])
        matcher = difflib.SequenceMatcher(a=left_tokens, b=right_tokens, autojunk=False)
        segments: list[dict] = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            l_txt = "".join(left_tokens[i1:i2])
            r_txt = "".join(right_tokens[j1:j2])
            if tag == "equal":
                segments.append({"kind": "equal", "left_text": l_txt, "right_text": r_txt})
            elif tag == "delete":
                segments.append({"kind": "delete", "left_text": l_txt, "right_text": ""})
            elif tag == "insert":
                segments.append({"kind": "insert", "left_text": "", "right_text": r_txt})
            else:
                segments.append({"kind": "replace", "left_text": l_txt, "right_text": r_txt})
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "provision_id": provision_id,
            "scope": "TEXTUAL_COMPARISON",
            "legal_change_verification": "NOT_EVALUATED",
            "left_version": left,
            "right_version": right,
            "segments": segments,
            "changed": left["text"] != right["text"],
            "notice": "So sánh câu chữ giữa các phiên bản/điều khoản tương đương; không thay thế kết luận hiệu lực pháp lý.",
        }

    def graph(self, document_id: str, *, provision_id="", page=1, page_size=40) -> dict:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Phân trang không hợp lệ")
        with self._lock:
            doc_row = self._conn.execute(
                "SELECT * FROM documents WHERE document_id = ?", (document_id,)
            ).fetchone()
            if doc_row is None:
                raise KeyError(document_id)
        relations = self._document_relations(document_id, limit=250)
        relation_counts = self._document_relation_counts(document_id)
        selected = relations[(page - 1) * page_size : page * page_size]
        nodes: dict[str, dict] = {
            document_id: {
                "id": document_id,
                "entity_type": "DOCUMENT",
                "label": doc_row["document_number"] or doc_row["title"],
                "title": doc_row["title"] or "",
                "issue_date": doc_row["issue_date"],
                "source_status": doc_row["source_status"],
                "document_id": document_id,
                "in_catalog": True,
                "provision_id": None,
                "node_type": doc_row["kind"],
                "source_url": _source_url_for_doc(document_id, doc_row["title"] or ""),
                "verification_status": "VERIFIED",
            }
        }
        edges: list[dict] = []
        for rel in selected:
            for eid, lbl, title, in_cat, ext_url, dt, st in (
                (
                    rel["source_document_id"],
                    rel["source_document_number"],
                    rel.get("source_title") or "",
                    rel.get("source_in_catalog", True),
                    rel.get("source_url"),
                    rel.get("source_issue_date"),
                    rel.get("source_status"),
                ),
                (
                    rel["target_document_id"],
                    rel["target_document_number"],
                    rel.get("target_title") or "",
                    rel.get("target_in_catalog", True),
                    rel.get("target_url"),
                    rel.get("target_issue_date"),
                    rel.get("target_status"),
                ),
            ):
                if eid not in nodes:
                    nodes[eid] = {
                        "id": eid,
                        "entity_type": "DOCUMENT",
                        "label": lbl or eid,
                        "title": title,
                        "issue_date": dt,
                        "source_status": st,
                        "document_id": eid if in_cat else None,
                        "in_catalog": bool(in_cat),
                        "provision_id": None,
                        "node_type": None,
                        "source_url": ext_url,
                        "verification_status": "VERIFIED",
                    }
            edges.append(
                {
                    "id": f"REL:{rel['relation_id']}",
                    "source": rel["source_document_id"],
                    "target": rel["target_document_id"],
                    "type": rel["relation_type"],
                    "kind": "relation",
                    "direction": rel.get("direction"),
                    "source_url": rel.get("source_url") or rel.get("target_url"),
                    "verification_status": "VERIFIED",
                    "layer": "OFFICIAL_V2",
                }
            )
        return {
            "snapshot_cutoff": self.snapshot_cutoff,
            "focus_id": provision_id or document_id,
            "center_document_id": document_id,
            "nodes": list(nodes.values()),
            "edges": edges,
            "total_relations": len(relations),
            "relation_counts": relation_counts,
            "page": page,
            "page_size": page_size,
            "scope": self.scope,
            "omitted_structure_children": 0,
            "notice": "Sơ đồ các mối liên hệ pháp lý giữa văn bản đang xem và các văn bản liên quan.",
        }

    def citation_target(
        self,
        version_id: str | None = None,
        *,
        document_number: str | None = None,
        locator: str | None = None,
    ) -> dict | None:
        """Ánh xạ trích dẫn (kể cả từ Kaggle GPU v51) sang đúng văn bản/Điều luật trong r9."""
        with self._lock:
            if isinstance(version_id, str) and version_id.strip():
                row = self._conn.execute(
                    "SELECT provision_id, document_id FROM provisions WHERE provision_id = ?",
                    (version_id.strip(),),
                ).fetchone()
                if row is not None:
                    doc_id = row["document_id"]
                    prov_id = row["provision_id"]
                    params = (
                        f"provision={quote(prov_id, safe='')}&version={quote(prov_id, safe='')}"
                    )
                    return {
                        "document_id": doc_id,
                        "provision_id": prov_id,
                        "version_id": prov_id,
                        "document_url": f"/documents/{quote(doc_id, safe='')}?{params}",
                    }

            if isinstance(document_number, str) and document_number.strip():
                num_norm = _fold(document_number.strip())
                doc_row = self._conn.execute(
                    """
                    SELECT document_id FROM documents
                    WHERE number_norm = ?
                    ORDER BY (eff_status = 'CHL') DESC, has_content DESC, issue_date DESC
                    LIMIT 1
                    """,
                    (num_norm,),
                ).fetchone()
                if doc_row is not None:
                    doc_id = doc_row["document_id"]
                    art_label = ""
                    if isinstance(locator, str) and locator.strip():
                        m = _ARTICLE_NUM_RE.search(locator)
                        if m:
                            art_label = m.group(1).casefold()
                    if art_label:
                        prov_row = self._conn.execute(
                            """
                            SELECT provision_id FROM provisions
                            WHERE document_id = ? AND label_norm = ?
                            ORDER BY display_order ASC LIMIT 1
                            """,
                            (doc_id, art_label),
                        ).fetchone()
                        if prov_row is not None:
                            prov_id = prov_row["provision_id"]
                            params = (
                                f"provision={quote(prov_id, safe='')}"
                                f"&version={quote(prov_id, safe='')}"
                            )
                            return {
                                "document_id": doc_id,
                                "provision_id": prov_id,
                                "version_id": prov_id,
                                "document_url": f"/documents/{quote(doc_id, safe='')}?{params}",
                            }
                    return {
                        "document_id": doc_id,
                        "provision_id": None,
                        "version_id": None,
                        "document_url": f"/documents/{quote(doc_id, safe='')}",
                    }
        return None

    def search_provisions(self, question: str, *, limit: int = 3) -> list[dict]:
        """Tìm nhanh các Điều luật sát nhất bằng FTS5 trên toàn bộ 9.674 văn bản r9 S3."""
        expr = _fts_or_query(question)
        if not expr:
            return []
        limit = max(1, min(int(limit), 10))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT p.provision_id, p.document_id, p.label_raw, p.heading_text, p.text,
                       d.document_number, d.title AS doc_title, d.source_url, d.eff_status,
                       d.kind, d.tier, bm25(provisions_fts, 3.0, 1.0) AS score
                FROM provisions_fts f
                JOIN provisions p ON p.provision_id = f.provision_id
                JOIN documents d ON d.document_id = p.document_id
                WHERE provisions_fts MATCH ?
                  AND length(p.text) >= 40
                ORDER BY (d.eff_status IN ('CHL', 'HHL1P')) DESC,
                         (d.tier = 'cited') DESC,
                         (d.kind IN ('Bộ luật', 'Luật', 'Nghị định')) DESC,
                         score ASC
                LIMIT ?
                """,
                (expr, limit),
            ).fetchall()
        return [
            {
                "provision_id": r["provision_id"],
                "document_id": r["document_id"],
                "document_number": r["document_number"],
                "doc_title": r["doc_title"],
                "locator": r["label_raw"],
                "heading": r["heading_text"],
                "text": r["text"],
                "source_url": r["source_url"],
            }
            for r in rows
        ]
