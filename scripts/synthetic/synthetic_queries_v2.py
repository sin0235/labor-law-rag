"""Bộ sinh câu hỏi tổng hợp v2 (LLM qua proxy local tương thích OpenAI), sửa các lỗi rà soát ngày 18/11/2026.

Bản v1 (`artifacts/runs/expand/synthetic_qa_2026-11-05_luna/gen_luna.py`, `filter_luna.py`) giữ nguyên vì manifest
dữ liệu đã ghi checksum. Số đo lỗi của v1 ở `artifacts/reports/expand/luna_synthetic_audit_2026-11-18/`. Khác v1:
1. Seed lấy mẫu theo Điều, tối đa `--per-article` đoạn mỗi Điều. v1 sinh một câu cho mỗi Khoản/Điểm nên Điều nhiều
   Khoản chiếm phần lớn dữ liệu (10% Điều giữ 30% câu, một Điều 59 câu).
2. Generator và bộ chấm thấy tiêu đề văn bản, Chương, Mục, Điều và câu dẫn (phần [STRUCTURAL_CONTEXT] của header),
   không thấy tag hiệu lực. v1 cắt header ở 300 ký tự nên 96% câu sinh khi không thấy tiêu đề Điều.
3. Hình thức câu hỏi bốc theo dạng (ngắn, kể tình huống, xác nhận, thủ tục); vai trò, ngành, địa danh chỉ gợi ý ở
   một phần seed; cho dùng thuật ngữ thông dụng và con số về hoàn cảnh người hỏi. v1 ép một khuôn 40-90 từ, 81% câu
   có địa danh gợi ý, cấm thuật ngữ và con số nên tách khỏi câu thật (phân loại theo chữ AUC 1,0).
4. Mốc thời gian chỉ gắn khi khoảng hiệu lực của đoạn đã xác minh cả hai đầu (KNOWN, hoặc đầu cuối
   OPEN_ENDED_VERIFIED); seed còn lại được dặn không nêu năm. Câu nêu năm sau đầu cuối khoảng hiệu lực bị loại.
5. Bộ chấm phải là model khác generator, thêm tiêu chí câu có giống người dân hỏi thật; chỉ giữ FULL.
6. Seed dựng thẳng trên corpus đích (không phải ánh xạ unit_id từ corpus cũ) và bỏ Điều trong `--exclude-articles`.

Lệnh: seeds -> generate -> filter -> audit. Chỉ `generate` gọi API; khóa đọc từ file ở biến môi trường KEY_FILE,
không ghi ra log hay manifest. Output chỉ dùng cho train (WEAK_TRAIN_LABEL).
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from labor_law_rag.evaluation.cohort import near_duplicate_pairs
from labor_law_rag.evaluation.cohort_sources import normalized
from labor_law_rag.evaluation.train_mining import article_key

MIN_TOKENS = 20  # như v1: đoạn ngắn hơn không đủ nội dung để hỏi
MIN_WORDS, MAX_WORDS = 10, 250
COPY_RATIO = 0.6  # như v1: >= 60% trigram của câu nằm trong đoạn quy định
COPY_SPAN = 8  # chuỗi từ liên tiếp chép nguyên từ đoạn quy định; prompt dặn dưới 6
STRUCTURE_CHARS, TEXT_CHARS = 1500, 6000
TIME_RATE = 0.6  # câu thật OFFICIAL có năm 4 chữ số ở 58%
ROLE_RATE, SECTOR_RATE, PLACE_RATE = 0.5, 0.3, 0.1
ROUNDS = 2
REFERENCE = re.compile(
    r"\b(?:điều|khoản|điểm)\s+\d|\d+/\d{4}/|\bnghị định số\b|\bthông tư số\b", re.IGNORECASE
)
YEAR = re.compile(r"\b((?:19|20)\d\d)\b")
WORD = re.compile(r"\w+")

FORMS = {
    "NGAN": (
        0.35,
        (15, 35),
        "câu hỏi ngắn 15 đến 35 từ, hỏi thẳng vào vấn đề, có thể kèm một chi tiết về hoàn cảnh.",
    ),
    "KE_TINH_HUONG": (
        0.35,
        (40, 120),
        (
            "dài 40 đến 100 từ, 2 đến 4 câu: kể tình huống đang gặp với vài chi tiết cụ thể rồi"
            " hỏi 1 đến 2 ý liên quan."
        ),
    ),
    "XAC_NHAN": (
        0.15,
        (25, 90),
        (
            "dài 25 đến 70 từ: người hỏi nêu điều mình nghe nói hoặc tự hiểu nhưng chưa chắc, rồi"
            " hỏi như vậy có đúng không; không nêu nguyên mức, số, cơ quan hay điều kiện mà đoạn"
            " quy định trả lời."
        ),
    ),
    "THU_TUC": (
        0.15,
        (20, 70),
        (
            "dài 20 đến 60 từ: hỏi phải làm gì, nộp ở đâu, cần giấy tờ gì hoặc ai giải quyết; nếu"
            " đoạn quy định không nói về thủ tục thì viết câu hỏi ngắn hỏi thẳng vào vấn đề."
        ),
    ),
}
ROLES = ["người lao động đang làm hợp đồng", "người lao động đã nghỉ việc", "chủ doanh nghiệp nhỏ", "cán bộ nhân sự", "cán bộ công đoàn cơ sở", "người sắp nghỉ hưu", "người thân của người lao động", "người mới được tuyển dụng", "lao động nữ đang mang thai hoặc nuôi con nhỏ", "người lao động bị tai nạn hoặc ốm đau", "kế toán phụ trách bảo hiểm", "người đang tìm việc"]  # fmt: skip
SECTORS = ["xây dựng", "vận tải và logistics", "bán lẻ siêu thị", "nhà hàng khách sạn", "giáo dục tư thục", "bệnh viện tư nhân", "công nghệ thông tin", "nông nghiệp trồng trọt", "chăn nuôi thủy sản", "cơ khí chế tạo", "điện tử lắp ráp", "ngân hàng tài chính", "bảo vệ vệ sinh công nghiệp", "in ấn bao bì", "khai thác khoáng sản", "may mặc da giày", "thương mại điện tử", "cơ quan nhà nước", "tổ chức phi lợi nhuận", "làm việc tự do hoặc hộ kinh doanh", "doanh nghiệp có vốn nước ngoài", "hợp tác xã", "trường học công lập", "dịch vụ chăm sóc sức khỏe tại nhà"]  # fmt: skip
PLACES = ["Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng", "Cần Thơ", "Hải Phòng", "Đồng Nai", "Nghệ An", "Thanh Hóa", "Lâm Đồng", "Quảng Ninh", "Bắc Ninh", "An Giang"]  # fmt: skip

SYSTEM = "Bạn tạo dữ liệu huấn luyện cho hệ thống tìm kiếm văn bản pháp luật lao động Việt Nam."
USER = """Dưới đây là một đoạn quy định pháp luật và vị trí của nó trong văn bản.
Văn bản: {document}
Ngữ cảnh cấu trúc (Chương, Mục, Điều, câu dẫn):
{structure}
Đoạn quy định:
\"\"\"{text}\"\"\"

Hãy viết MỘT câu hỏi mà người dân hoặc doanh nghiệp có thể gửi lên cổng hỏi đáp chính sách, sao cho đoạn quy định trên, đặt trong ngữ cảnh Điều của nó, là căn cứ để trả lời.
Dạng câu hỏi: {form}
{hints}{time}Yêu cầu:
- Mọi ý hỏi phải trả lời được bằng đoạn quy định trên. Không hỏi thêm ý mà đoạn quy định không nói tới.
- Dùng cách nói tự nhiên của người hỏi. Được dùng thuật ngữ quen thuộc mà người dân vẫn dùng (ví dụ "người lao động", "BHXH", "hợp đồng lao động"), nhưng không chép nguyên một cụm từ 6 từ liên tiếp trở lên của đoạn quy định.
- Được nêu con số về hoàn cảnh của người hỏi (tuổi, số năm làm việc hoặc đóng bảo hiểm, mức lương đang nhận). Không nêu sẵn đáp án: không nêu mức tiền, số ngày, tỉ lệ, thời hạn, cơ quan hay điều kiện mà đoạn quy định trả lời; không hỏi dạng "A hay B?" khi đáp án là A hoặc B.
- Không nhắc số hiệu văn bản, số Điều, Khoản, Điểm. Tình huống phải nhất quán với đoạn quy định, không bịa quy định.
Nếu đoạn quy định chỉ về hiệu lực thi hành, bãi bỏ, trách nhiệm thi hành, chỉ về tổ chức bộ máy hoặc chức năng nhiệm vụ của cơ quan nhà nước mà người dân, doanh nghiệp không có nhu cầu hỏi, hoặc không đủ nội dung để hỏi, chỉ trả lời đúng một từ: BỎ_QUA
{examples}{feedback}
Chỉ trả về câu hỏi, không giải thích."""
JUDGE = """Bạn kiểm tra chất lượng dữ liệu huấn luyện cho hệ thống tìm kiếm văn bản pháp luật.
Văn bản: {document}
Ngữ cảnh cấu trúc:
{structure}
Đoạn quy định:
\"\"\"{text}\"\"\"

Câu hỏi:
\"\"\"{q}\"\"\"

Đánh giá ba điều, chỉ dựa vào đoạn quy định trong ngữ cảnh trên:
1. answerable: "FULL" nếu MỌI ý hỏi đều trả lời được trực tiếp bằng đoạn quy định; "PARTIAL" nếu chỉ một phần; "NO" nếu đoạn quy định không trả lời được ý chính.
2. leak: true nếu câu hỏi đã nêu sẵn đáp án hoặc chép gần nguyên văn cụm từ then chốt của đoạn quy định; ngược lại false.
3. realistic: true nếu người dân hoặc doanh nghiệp thật có thể hỏi câu này với cách nói này; false nếu câu gượng ép, hỏi việc mà người ngoài cơ quan nhà nước không có nhu cầu hỏi, hoặc bối cảnh mâu thuẫn với đoạn quy định.
Chỉ trả về một dòng JSON: {{"answerable":"FULL|PARTIAL|NO","leak":true|false,"realistic":true|false,"reason":"một câu ngắn"}}"""
PROMPT_SHA256 = hashlib.sha256(
    json.dumps(
        [SYSTEM, USER, JUDGE, FORMS, ROLES, SECTORS, PLACES],
        ensure_ascii=False,
        sort_keys=True,
    ).encode()
).hexdigest()

# shortcut: lọc seed bằng mẫu đầu đoạn, giữ nguyên từ v1 (gen_luna.py); nới hoặc siết khi đọc thêm mẫu bị loại.
PATTERNS = [
    r"^(điều\s+\d+[a-z]?\.\s*)?(sửa đổi|bổ sung|thay thế|bãi bỏ|sửa|bỏ)\b",
    r"^ban hành kèm theo",
    r"^(phụ lục|mẫu số|biểu mẫu|danh mục)\b",
    r"^điều\s+\d+[a-z]?\.\s*(hiệu lực thi hành|tổ chức thực hiện|trách nhiệm thi hành|điều khoản (thi hành|chuyển tiếp))",
]
REF = r"(đối tượng áp dụng|phạm vi (điều chỉnh|áp dụng)|được thực hiện theo|thực hiện theo quy định|theo quy định tại (khoản|điều|điểm))"


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def words(text):
    return WORD.findall(normalized(text))


def drop(text):
    """Luật bỏ seed của v1, giữ nguyên."""
    n = len(text.split())
    if n < 25:
        return True
    if n <= 60 and re.search(REF, text.strip().casefold()[:140]):
        return True
    head = text.strip().casefold()[:240]
    if any(re.search(p, head) for p in PATTERNS):
        return True
    return sum(c.isdigit() for c in text) / max(len(text), 1) > 0.25


# ---------------------------------------------------------------------------------------------
# seeds


def structural_context(header):
    """Phần [STRUCTURAL_CONTEXT] của header: tiêu đề Chương, Mục, Điều và câu dẫn; không có tag hiệu lực."""
    if "[STRUCTURAL_CONTEXT]" not in header:
        return ""
    return header.split("[STRUCTURAL_CONTEXT]", 1)[1].strip()


def anchor_range(unit):
    """[đầu, cuối] để chọn mốc thời gian; None nếu khoảng hiệu lực chưa xác minh đủ hai đầu."""
    li = (unit.get("temporal") or {}).get("legal_interval") or {}
    start, end, cutoff = li.get("valid_from"), li.get("valid_to"), unit.get("snapshot_cutoff")
    if li.get("start_bound_state") != "KNOWN" or not start or not cutoff:
        return None
    if li.get("end_bound_state") == "KNOWN" and end:
        last = (dt.date.fromisoformat(end) - dt.timedelta(days=1)).isoformat()
        hi = min(last, cutoff)
    elif li.get("end_bound_state") == "OPEN_ENDED_VERIFIED":
        hi = cutoff
    else:
        return None
    return [start, hi] if start <= hi else None


def latest_year(unit):
    """Năm muộn nhất câu hỏi được nêu: năm đầu cuối khoảng hiệu lực nếu KNOWN, nếu không là năm snapshot."""
    li = (unit.get("temporal") or {}).get("legal_interval") or {}
    years = [int(unit["snapshot_cutoff"][:4])]
    if li.get("end_bound_state") == "KNOWN" and li.get("valid_to"):
        years.append(int(li["valid_to"][:4]))
    return min(years)


def _rank(salt, seed_id):
    return hashlib.sha256(f"{salt}:{seed_id}".encode()).hexdigest()


def build_seeds(units, metadata, exclude=frozenset(), per_article=2, salt="v2"):
    """Gom unit PROVISION_VERSION trùng văn bản chuẩn hóa thành một seed (mọi unit là positive), rồi giữ tối đa
    `per_article` seed mỗi Điều theo thứ tự băm cố định. Seed có unit thuộc Điều trong `exclude` bị bỏ."""
    meta = {m["unit_id"]: m for m in metadata}
    groups = collections.defaultdict(list)
    for unit in units:
        m = meta.get(unit["unit_id"])
        if unit.get("unit_type") != "PROVISION_VERSION" or m is None:
            continue
        key = article_key(m)
        if key is not None:
            groups[normalized(unit["text_raw"])].append((unit, key))
    stats = collections.Counter(groups=len(groups))
    by_article = collections.defaultdict(list)
    for text, members in groups.items():
        keys = {k for _, k in members}
        if keys & exclude:
            stats["excluded_article"] += 1
            continue
        first, key = min(members, key=lambda x: x[0]["unit_id"])
        if len(text.split()) < MIN_TOKENS or drop(first["text_raw"]):
            stats["dropped_text"] += 1
            continue
        doc = meta[first["unit_id"]].get("document") or {}
        by_article[key].append(
            {
                "seed_id": "seed:" + hashlib.sha256(text.encode()).hexdigest()[:24],
                "article_key": key,
                "article_keys": sorted(keys),
                "unit_ids": sorted(u["unit_id"] for u, _ in members),
                "document_title": doc.get("title") or doc.get("number") or "",
                "structure": structural_context(first["context_header"])[:STRUCTURE_CHARS],
                "text": first["text_raw"][:TEXT_CHARS],
                "tokens": len(text.split()),
                "anchor_range": anchor_range(first),
                "latest_year": latest_year(first),
            }
        )
    seeds = []
    for key in sorted(by_article):
        candidates = sorted(by_article[key], key=lambda s: _rank(salt, s["seed_id"]))
        seeds += candidates[:per_article]
        stats["capped"] += max(len(candidates) - per_article, 0)
    stats.update(articles=len(by_article), seeds=len(seeds))
    stats["anchorable"] = sum(s["anchor_range"] is not None for s in seeds)
    return sorted(seeds, key=lambda s: s["seed_id"]), dict(stats)


def blocked_articles(root):
    """(khóa Điều dev và test, văn bản chuẩn hóa của các Điều đó) theo `split_articles.json` và `provisions.jsonl`."""
    root = Path(root)
    split = json.loads((root / "split_articles.json").read_text(encoding="utf-8"))
    blocked = frozenset(split["a_dev"]) | frozenset(split["a_test"])
    texts = set()
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["kind"] == "article" and f"{row['doc_id']}:{row['label']}" in blocked:
                texts.add(normalized(row["text"]))
    return blocked, texts


def build_seeds_v2(root, cutoff="2026-11-18"):
    """Seed từ corpus official_v2: mỗi dòng `syn_seeds.jsonl` là một Điều. Bỏ Điều `drop()` loại, bỏ Điều trùng nguyên văn
    (chuẩn hóa) với một Điều dev hoặc test, gộp Điều trùng văn bản thành một seed (mọi unit là positive).
    Ghi `syn_seeds_generator.jsonl` và `exclude_articles.json` (cho `filter --exclude-articles`) vào `root`."""
    root = Path(root)
    blocked, blocked_text = blocked_articles(root)
    end_known = {d["id"]: d.get("end_known") for d in rows(root / "documents.jsonl")}
    units = collections.defaultdict(list)
    for u in rows(root / "units.jsonl"):
        if u["kind"] == "article":
            units[u["provision_id"]].append(u["unit_id"])
    stats, groups = collections.Counter(), collections.defaultdict(list)
    for r in rows(root / "syn_seeds.jsonl"):
        key = f"{r['doc_id']}:{r['provision_id'].split(':', 2)[2]}"
        text = normalized(r["text"])
        if key in blocked:
            stats["blocked_article"] += 1
        elif text in blocked_text:
            stats["same_text_as_dev_test"] += 1
        elif drop(r["text"]):
            stats["dropped_text"] += 1
        elif not units.get(r["provision_id"]):
            stats["no_units"] += 1
        else:
            groups[text].append((r, key))
    seeds = []
    for members in groups.values():
        first, key = min(members, key=lambda m: m[0]["provision_id"])
        start, end = first["valid_from"], first["valid_to"]
        if end:
            hi = min((dt.date.fromisoformat(end) - dt.timedelta(days=1)).isoformat(), cutoff)
        else:
            hi = cutoff if end_known.get(first["doc_id"]) else None
        years = [int(cutoff[:4])] + ([int(end[:4])] if end else [])
        seeds.append(
            {
                "seed_id": "seed:"
                + hashlib.sha256(first["provision_id"].encode()).hexdigest()[:24],
                "article_key": key,
                "article_keys": sorted(k for _, k in members),
                "unit_ids": sorted(u for m, _ in members for u in units[m["provision_id"]]),
                "document_title": first["doc_title"],
                "structure": "",
                "text": first["text"][:TEXT_CHARS],
                "tokens": len(first["text"].split()),
                "anchor_range": [start, hi] if start and hi and start <= hi else None,
                "latest_year": min(years),
            }
        )
        stats["merged_duplicates"] += len(members) - 1
    seeds.sort(key=lambda s: s["seed_id"])
    stats.update(seeds=len(seeds), anchorable=sum(s["anchor_range"] is not None for s in seeds))
    (root / "syn_seeds_generator.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in seeds), encoding="utf-8"
    )
    (root / "exclude_articles.json").write_text(
        json.dumps({"article_keys": sorted(blocked)}, ensure_ascii=False), encoding="utf-8"
    )
    return dict(stats)


def pick_batch(root, cited, core, salt="batch1"):
    """Chọn lô seed từ `syn_seeds_generator.jsonl`: `cited` seed thuộc văn bản được Q&A trích, `core` seed thuộc văn bản
    ngành lao động, bảo hiểm, nội vụ (không trích); không lấy văn bản láng giềng. Thứ tự theo băm cố định nên tái lập được.
    Lý do: Điều gold của câu thật train gần như hoàn toàn nằm ở văn bản được trích (đo 18/11: 5.150 trong 5.266)."""
    from labor_law_rag.official.corpus.units import LABOR_AGENCY_WORDS, LABOR_MAJORS

    root = Path(root)
    docs = {d["id"]: d for d in rows(root / "documents.jsonl")}
    cited_docs = {c["doc_id"] for r in rows(root / "gold_candidates.jsonl") for c in r["citations"]}
    core_docs = {
        i
        for i, d in docs.items()
        if set(d["majors"]) & LABOR_MAJORS
        or any(w in (d["agency"] or "") for w in LABOR_AGENCY_WORDS)
    }
    groups = {"cited": [], "core": []}
    for seed in rows(root / "syn_seeds_generator.jsonl"):
        doc = seed["article_key"].split(":")[0]
        if doc in cited_docs:
            groups["cited"].append(seed)
        elif doc in core_docs:
            groups["core"].append(seed)
    chosen = []
    for name, n in (("cited", cited), ("core", core)):
        ranked = sorted(groups[name], key=lambda x: _rank(salt, x["seed_id"]))
        chosen += ranked[:n]
    chosen.sort(key=lambda x: x["seed_id"])
    out = root / f"syn_seeds_{salt}.jsonl"
    out.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in chosen), encoding="utf-8"
    )
    return {
        "available": {k: len(v) for k, v in groups.items()},
        "picked": len(chosen),
        "file": str(out),
    }


def theme_of(doc):
    """Chủ đề thô của văn bản theo tiêu đề, ngành và lĩnh vực: bhxh, lao_dong, noi_vu hoặc khac (chỉ để chọn lô seed)."""
    text = " ".join(
        [doc.get("title") or "", *(doc.get("majors") or []), *(doc.get("fields") or [])]
    ).lower()
    if "bảo hiểm" in text or "bhxh" in text or "bhyt" in text:
        return "bhxh"
    if "lao động" in text:
        return "lao_dong"
    if "công chức" in text or "viên chức" in text or "nội vụ" in text:
        return "noi_vu"
    return "khac"


def pick_theme(root, used, counts, salt="batch2"):
    """Chọn lô seed theo chủ đề từ `syn_seeds_generator.jsonl` của `root`, bỏ seed trong `used` (jsonl lô đã sinh).
    `counts` = {chủ đề: số seed}; thứ tự theo băm cố định. Ghi `syn_seeds_<salt>.jsonl`."""
    root = Path(root)
    docs = {d["id"]: d for d in rows(root / "documents.jsonl")}
    taken = {r["seed_id"] for r in rows(used)}
    groups = collections.defaultdict(list)
    for seed in rows(root / "syn_seeds_generator.jsonl"):
        if seed["seed_id"] in taken:
            continue
        groups[theme_of(docs.get(seed["article_key"].split(":")[0], {}))].append(seed)
    chosen = []
    for name, n in counts.items():
        ranked = sorted(groups[name], key=lambda x: _rank(salt, x["seed_id"]))
        chosen += ranked[:n]
    chosen.sort(key=lambda x: x["seed_id"])
    out = root / f"syn_seeds_{salt}.jsonl"
    out.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in chosen), encoding="utf-8"
    )
    return {
        "available": {k: len(v) for k, v in groups.items()},
        "picked": len(chosen),
        "file": str(out),
    }


def cmd_pick_theme(args):
    counts = {
        "bhxh": args.bhxh,
        "lao_dong": args.lao_dong,
        "noi_vu": args.noi_vu,
        "khac": args.khac,
    }
    print(json.dumps(pick_theme(args.root, args.used, counts, args.salt), ensure_ascii=False))


def cmd_pick(args):
    print(json.dumps(pick_batch(args.root, args.cited, args.core, args.salt), ensure_ascii=False))


def cmd_seeds_v2(args):
    print(json.dumps(build_seeds_v2(args.root), ensure_ascii=False))


# ---------------------------------------------------------------------------------------------
# generate


def load_examples(path):
    """Câu thật dùng làm ví dụ văn phong; chỉ lấy dòng split train (dòng không có split coi là train)."""
    if not path:
        return []
    out = []
    for r in rows(path):
        if r.get("split", "train") == "train":
            q = r.get("query") or r.get("question")
            if q:
                out.append(" ".join(q.split()))
    return out


def pick_form(rr):
    names = sorted(FORMS)
    return rr.choices(names, weights=[FORMS[n][0] for n in names])[0]


def plan(seed, round_no, examples=()):
    """Mọi lựa chọn ngẫu nhiên của một lượt sinh, cố định theo (seed_id, vòng) để chạy lại cho cùng prompt."""
    rr = random.Random(f"{seed['seed_id']}:{round_no}")
    form = pick_form(rr)
    hints = {
        "role": rr.choice(ROLES) if rr.random() < ROLE_RATE else None,
        "sector": rr.choice(SECTORS) if rr.random() < SECTOR_RATE else None,
        "place": rr.choice(PLACES) if rr.random() < PLACE_RATE else None,
    }
    anchor = None
    if seed["anchor_range"] and rr.random() < TIME_RATE:
        lo, hi = (dt.date.fromisoformat(x) for x in seed["anchor_range"])
        anchor = (lo + dt.timedelta(days=rr.randint(0, (hi - lo).days))).isoformat()
    low, high = FORMS[form][1]
    fitting = [q for q in examples if low <= len(q.split()) <= high]
    shots = rr.sample(fitting, 2) if len(fitting) >= 2 else []
    return {"form": form, "hints": hints, "anchor": anchor, "examples": shots}


def build_prompt(seed, p, feedback=""):
    hint = [
        f"người hỏi là {p['hints']['role']}" if p["hints"]["role"] else "",
        f"lĩnh vực {p['hints']['sector']}" if p["hints"]["sector"] else "",
        f"ở {p['hints']['place']}" if p["hints"]["place"] else "",
    ]
    hint = [h for h in hint if h]
    hints = (
        "Gợi ý bối cảnh (chỉ dùng nếu hợp với đoạn quy định, nếu không hợp thì bỏ qua): "
        + ", ".join(hint)
        + ".\n"
        if hint
        else ""
    )
    if p["anchor"]:
        d = dt.date.fromisoformat(p["anchor"])
        time_line = (
            f"Sự việc diễn ra vào tháng {d.month}/{d.year}; nêu mốc thời gian này trong câu hỏi.\n"
        )
    else:
        time_line = "Không nêu năm hay ngày tháng cụ thể.\n"
    examples = (
        "Hai câu hỏi thật để tham khảo cách nói (đừng bám nội dung):\n"
        + "\n".join(f"Ví dụ {i + 1}: {q}" for i, q in enumerate(p["examples"]))
        + "\n"
        if p["examples"]
        else ""
    )
    return USER.format(
        document=seed["document_title"],
        structure=seed["structure"] or "(không có)",
        text=seed["text"],
        form=FORMS[p["form"]][2],
        hints=hints,
        time=time_line,
        examples=examples,
        feedback=feedback,
    )


def parse_verdict(reply):
    found = re.search(r"\{.*\}", reply, re.DOTALL)
    if not found:
        raise ValueError("bộ chấm không trả JSON")
    verdict = json.loads(found.group(0))
    if verdict.get("answerable") not in {"FULL", "PARTIAL", "NO"}:
        raise ValueError(f"answerable lạ: {verdict.get('answerable')!r}")
    for field in ("leak", "realistic"):
        if not isinstance(verdict.get(field), bool):
            raise TypeError(f"{field} không phải true/false")
    return verdict


def run(seed, call, model, judge_model, examples=()):
    """Sinh tối đa ROUNDS lượt; chỉ câu FULL, không lộ đáp án, realistic có status OK."""
    log, feedback = [], ""
    for round_no in range(ROUNDS):
        p = plan(seed, round_no, examples)
        try:
            question = call(
                model,
                [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": build_prompt(seed, p, feedback)},
                ],
                3000,
            )
            if "BỎ_QUA" in question:
                return {"seed_id": seed["seed_id"], "status": "BO_QUA", "rounds": log}
            judge_prompt = JUDGE.format(
                document=seed["document_title"],
                structure=seed["structure"] or "(không có)",
                text=seed["text"],
                q=question,
            )
            verdict = parse_verdict(
                call(judge_model, [{"role": "user", "content": judge_prompt}], 1500)
            )
        except Exception as error:  # noqa: BLE001 - lỗi API/parse ghi thành status ERROR của seed
            return {
                "seed_id": seed["seed_id"],
                "status": "ERROR",
                "err": str(error)[:200],
                "rounds": log,
            }
        log.append(
            {"query": question, **{k: v for k, v in p.items() if k != "examples"}, **verdict}
        )
        if verdict["answerable"] == "FULL" and not verdict["leak"] and verdict["realistic"]:
            return {
                "seed_id": seed["seed_id"],
                "status": "OK",
                "query": question,
                "round": round_no + 1,
                "form": p["form"],
                "anchor": p["anchor"],
                "rounds": log,
            }
        feedback = (
            "\n\nBản trước bị loại vì: "
            + str(verdict.get("reason", ""))
            + ". Hãy viết một câu hỏi mới với tình huống khác, sửa đúng lỗi đó.\n"
        )
    return {"seed_id": seed["seed_id"], "status": "FAIL", "rounds": log}


def check_models(model, judge_model, allow_self_judge=False):
    if model == judge_model and not allow_self_judge:
        raise SystemExit(
            "bộ chấm phải là model khác generator (v1 tự chấm); dùng --allow-self-judge"
        )


MAX_RESET_SECONDS = 900  # khóa dài hơn (hết hạn mức ngày/tuần) thì báo lỗi ngay, không chờ


def reset_seconds(detail):
    """Số giây tới khi proxy mở khóa model, đọc từ thông báo kiểu "(reset after 3m 29s)"; None nếu không có."""
    m = re.search(r"reset after\s*(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)?", detail)
    if not m or not any(m.groups()):
        return None
    h, mi, sec = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + sec


class Gate:
    """Điều tiết lượt gọi dùng chung giữa các luồng (22/11/2026). Proxy 9router khóa model của từng tài khoản vài phút khi
    gặp 429 và báo thời điểm mở khóa; gửi dồn trong lúc khóa chỉ nhận thêm 429 và làm khóa dài hơn. Khi một lượt gặp 429 có
    thời điểm mở khóa, mọi luồng chờ tới lúc đó và số lượt đồng thời giảm một nửa (một lần cho mỗi đợt khóa); cứ `limit`
    lượt thành công thì tăng thêm 1, tối đa `ceiling`."""

    def __init__(self, start=12, ceiling=64):
        self.lock = threading.Lock()
        self.limit, self.ceiling, self.active, self.ok, self.pause_until = start, ceiling, 0, 0, 0.0

    def enter(self):
        while True:
            with self.lock:
                wait = self.pause_until - time.time()
                if wait <= 0 and self.active < self.limit:
                    self.active += 1
                    return
            time.sleep(min(max(wait, 0.2), 5))

    def leave(self, ok, pause=0.0):
        with self.lock:
            self.active -= 1
            if ok:
                self.ok += 1
                if self.ok >= self.limit and self.limit < self.ceiling:
                    self.limit, self.ok = self.limit + 1, 0
            elif pause:
                now = time.time()
                if now >= self.pause_until:  # đợt khóa mới: giảm một lần
                    old, self.limit, self.ok = self.limit, max(2, self.limit // 2), 0
                    print(
                        f"[gate] 429, chờ {pause:.0f}s, đồng thời {old} -> {self.limit}", flush=True
                    )
                self.pause_until = max(self.pause_until, now + pause)


def make_call(base, key, gate=None):
    gate = gate or Gate()

    def call(model, messages, max_tokens):
        body = json.dumps(
            {
                "model": model,
                "messages": messages,
                "max_completion_tokens": max_tokens,
                "stream": False,
            }
        ).encode()
        err, transient = "", 0
        # 429 có thời điểm mở khóa: chờ đúng tới lúc đó, tối đa 12 lượt; lỗi tạm khác: lùi dần, tối đa 6 lượt
        for _ in range(12):
            gate.enter()
            ok, pause = False, 0.0
            try:
                req = urllib.request.Request(
                    base,
                    body,
                    {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                )
                reply = json.load(urllib.request.urlopen(req, timeout=180))
                content = reply["choices"][0]["message"]["content"].strip()
                ok = True
                return content
            except urllib.error.HTTPError as error:
                detail = error.read().decode("utf-8", "replace")
                err = f"HTTP {error.code} {detail[:160]}"
                # proxy gói mọi lỗi nhà cung cấp thành 503; mã gốc nằm trong thân ("[400]"). 400 là lỗi vĩnh viễn
                # (model không hỗ trợ, yêu cầu sai) nên không thử lại; 401, 403, 404 và 5xx có thể tự hết nên vẫn thử lại
                if error.code == 400 or "[400]" in detail:
                    raise RuntimeError(err) from error
                if error.code == 429 or "[429]" in detail:
                    reset = reset_seconds(detail)
                    if reset is not None and reset > MAX_RESET_SECONDS:
                        raise RuntimeError(err) from error
                    pause = (reset if reset is not None else 3 * 2**transient) + 3
                    if reset is not None:
                        continue  # chờ ở gate.enter() tới khi mở khóa
                transient += 1
            except Exception as error:  # noqa: BLE001 - thử lại rồi báo lỗi cuối
                err = repr(error)[:150]
                transient += 1
            finally:
                gate.leave(ok, pause)
            if transient >= 6:
                break
            time.sleep(3 * 2 ** (transient - 1))  # lùi dần khi mạng hoặc proxy lỗi
        raise RuntimeError(err)

    return call


def cmd_generate(args):
    check_models(args.model, args.judge_model, args.allow_self_judge)
    seeds = {s["seed_id"]: s for s in rows(args.seeds)}
    examples = load_examples(args.examples)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res = out / "results.jsonl"
    old = out / "manifest.json"
    if old.exists():
        before = json.loads(old.read_text(encoding="utf-8"))
        if (before["model"], before["judge_model"], before["seeds_sha256"]) != (
            args.model,
            args.judge_model,
            sha(args.seeds),
        ):
            raise SystemExit("thư mục đã có lượt sinh với model hoặc seed khác: dùng --out-dir mới")
    ids = random.Random(args.sample_seed).sample(sorted(seeds), min(args.limit, len(seeds)))
    done = (  # seed lỗi (ERROR) được thử lại ở lần chạy sau; OK, FAIL, BO_QUA đã có kết luận
        {r["seed_id"] for r in rows(res) if r["status"] != "ERROR"} if res.exists() else set()
    )
    todo = [i for i in ids if i not in done]
    manifest = {
        "model": args.model,
        "judge_model": args.judge_model,
        "prompt_sha256": PROMPT_SHA256,
        "code_sha256": sha(__file__),
        "seeds_sha256": sha(args.seeds),
        "examples_sha256": sha(args.examples) if args.examples else None,
        "seeds_total": len(seeds),
        "sampled": len(ids),
        "sample_seed": args.sample_seed,
        "rounds_max": ROUNDS,
        "rates": {"time": TIME_RATE, "role": ROLE_RATE, "sector": SECTOR_RATE, "place": PLACE_RATE},
        "forms": {k: v[0] for k, v in FORMS.items()},
        "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "label_strength": "WEAK_TRAIN_LABEL",
        "use": "TRAIN_ONLY",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("cần chạy", len(todo), "/", len(ids), "| đã có", len(done), flush=True)
    call = make_call(
        os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions"),
        Path(os.environ["KEY_FILE"]).read_text().strip(),
    )
    lock, count, streak, started = threading.Lock(), [0], [0], time.time()

    def work(seed_id):
        result = run(seeds[seed_id], call, args.model, args.judge_model, examples)
        with lock:
            streak[0] = streak[0] + 1 if result["status"] == "ERROR" else 0
            if streak[0] >= 40:  # proxy hỏng kéo dài: dừng để không đốt thời gian và token
                print("DỪNG: 40 lỗi liên tiếp", flush=True)
                os._exit(3)
            with res.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(result, ensure_ascii=False) + "\n")
            count[0] += 1
            if count[0] % 100 == 0:
                print(f"{count[0]}/{len(todo)} | {round(time.time() - started)}s", flush=True)

    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    last = {r["seed_id"]: r for r in rows(res)}
    print("xong", dict(collections.Counter(r["status"] for r in last.values())), flush=True)


# ---------------------------------------------------------------------------------------------
# filter


def clean(output):
    text = output.strip().strip('"“”').strip()
    text = re.sub(r"^(?:câu hỏi|question)\s*:\s*", "", text, flags=re.IGNORECASE).strip()
    return " ".join(text.split())


def ngrams(tokens, n):
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def copies_seed(text, seed_text):
    q, s = words(text), words(seed_text)
    tri = ngrams(q, 3)
    if tri and len(tri & ngrams(s, 3)) / len(tri) >= COPY_RATIO:
        return True
    return bool(ngrams(q, COPY_SPAN) & ngrams(s, COPY_SPAN))


def filter_results(
    results, seeds, protected=(), exclude=frozenset(), blocked_text=frozenset(), units=None
):
    """Giữ câu status OK qua các kiểm tất định; trả (câu giữ lại, đếm lý do loại)."""
    reasons, kept, seen = collections.Counter(), [], set()
    for r in results:
        if r["status"] != "OK":
            reasons[f"STATUS_{r['status']}"] += 1
            continue
        seed, text = seeds[r["seed_id"]], clean(r["query"])
        years = [int(y) for y in YEAR.findall(text)]
        if not MIN_WORDS <= len(text.split()) <= MAX_WORDS:
            reasons["LENGTH"] += 1
        elif REFERENCE.search(text):
            reasons["CITES_REFERENCE"] += 1
        elif copies_seed(text, seed["text"]):
            reasons["COPIES_SEED"] += 1
        elif years and max(years) > seed["latest_year"]:
            reasons["YEAR_AFTER_VALIDITY"] += 1
        elif set(seed["article_keys"]) & exclude:
            reasons["EXCLUDED_ARTICLE"] += 1
        elif normalized(seed["text"]) in blocked_text:
            reasons["SAME_TEXT_AS_DEV_TEST"] += 1
        elif units is not None and not set(seed["unit_ids"]) <= units:
            reasons["OUT_OF_SCOPE"] += (
                1  # seed thuộc văn bản không còn trong corpus (units.jsonl của --root)
            )
        elif normalized(text) in seen:
            reasons["DUPLICATE"] += 1
        else:
            seen.add(normalized(text))
            kept.append((r, seed, text, years))
    texts = [normalized(t) for _, _, t, _ in kept] + [normalized(q) for q in protected]
    exact = set(texts[len(kept) :])
    near = {i for i, j in near_duplicate_pairs(texts) if i < len(kept) <= j}
    out = []
    for i, (r, seed, text, years) in enumerate(kept):
        if texts[i] in exact or i in near:
            reasons["NEAR_DUPLICATE_PROTECTED"] += 1
            continue
        anchor = r.get("anchor")
        query_time = anchor if anchor and int(anchor[:4]) in years else None
        if anchor and query_time is None:
            reasons["ANCHOR_NOT_STATED"] += 1  # vẫn giữ câu, chỉ không gán query_time
        out.append(
            {
                "query_id": "synthetic:"
                + hashlib.sha256((seed["seed_id"] + text).encode()).hexdigest()[:24],
                "query": text,
                "family_id": "synthetic:" + seed["article_key"],
                "origin": "SYNTHETIC",
                "positives": seed["unit_ids"],
                "seed_id": seed["seed_id"],
                "article_key": seed["article_key"],
                "form": r["form"],
                "query_time": query_time,
                "judge_tier": "FULL",
            }
        )
    return out, reasons


def parse_protected(specs):
    """`path:field` -> danh sách câu cần tránh trùng (eval, dev)."""
    out = []
    for spec in specs:
        path, _, field = spec.rpartition(":")
        out += [r[field] for r in rows(path) if r.get(field)]
    return out


def load_exclude(path):
    return (
        frozenset(json.loads(Path(path).read_text(encoding="utf-8"))["article_keys"])
        if path
        else frozenset()
    )


def cmd_filter(args):
    gen_manifest = json.loads((args.run_dir / "manifest.json").read_text(encoding="utf-8"))
    if sha(args.seeds) != gen_manifest["seeds_sha256"]:
        raise SystemExit("seeds.jsonl không khớp manifest của lượt sinh")
    seeds = {s["seed_id"]: s for s in rows(args.seeds)}
    results = list(
        {r["seed_id"]: r for r in rows(args.run_dir / "results.jsonl")}.values()
    )  # dòng cuối mỗi seed
    protected = parse_protected(args.protected)
    exclude = load_exclude(args.exclude_articles)
    blocked_text = frozenset(blocked_articles(args.root)[1]) if args.root else frozenset()
    if args.root and not exclude:
        exclude = frozenset(blocked_articles(args.root)[0])
    units = None
    if args.root and (args.root / "units.jsonl").exists():
        units = {u["unit_id"] for u in rows(args.root / "units.jsonl")}
    out, reasons = filter_results(results, seeds, protected, exclude, blocked_text, units)
    for x in out:
        x["generator"] = {
            "model": gen_manifest["model"],
            "judge_model": gen_manifest["judge_model"],
            "revision": "proxy-local",
            "prompt_sha256": gen_manifest["prompt_sha256"],
        }
    args.output_dir.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in out)
    (args.output_dir / "synthetic_queries.jsonl").write_text(payload, encoding="utf-8")
    per_article = collections.Counter(x["article_key"] for x in out)
    manifest = {
        "schema_version": 2,
        "artifact_kind": "SYNTHETIC_QUERIES_FILTERED",
        "use": "TRAIN_ONLY",
        "label_strength": "WEAK_TRAIN_LABEL",
        "generator": gen_manifest,
        "thresholds": {
            "min_words": MIN_WORDS,
            "max_words": MAX_WORDS,
            "copy_ratio": COPY_RATIO,
            "copy_span": COPY_SPAN,
        },
        "counts": {
            "results": len(results),
            "kept": len(out),
            "dropped": dict(reasons),
            "protected_questions": len(protected),
            "excluded_articles": len(exclude),
            "forms": dict(collections.Counter(x["form"] for x in out)),
            "with_query_time": sum(x["query_time"] is not None for x in out),
            "articles": len(per_article),
            "max_per_article": max(per_article.values(), default=0),
        },
        "inputs_sha256": {
            "seeds": sha(args.seeds),
            "results.jsonl": sha(args.run_dir / "results.jsonl"),
            **({"exclude_articles": sha(args.exclude_articles)} if args.exclude_articles else {}),
            **{spec.rpartition(":")[0]: sha(spec.rpartition(":")[0]) for spec in args.protected},
        },
        "code_sha256": sha(__file__),
        "files_sha256": {"synthetic_queries.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


# ---------------------------------------------------------------------------------------------
# audit

TERMS = ("người lao động", "người sử dụng lao động", "bhxh", "bảo hiểm xã hội", "luật", "xin hỏi")


def surface_stats(queries):
    n = [normalized(q) for q in queries]
    lengths = sorted(len(q.split()) for q in queries)

    def pct(p):
        return lengths[min(len(lengths) - 1, int(p / 100 * len(lengths)))]

    places = [normalized(p) for p in PLACES] + ["hồ chí minh", "tp.hcm"]
    return {
        "n": len(queries),
        "words_p10_p50_p90": [pct(10), pct(50), pct(90)],
        "rate_place": round(sum(any(p in q for p in places) for q in n) / len(n), 3),
        "rate_digit": round(sum(bool(re.search(r"\d", q)) for q in n) / len(n), 3),
        "rate_year": round(sum(bool(YEAR.search(q)) for q in n) / len(n), 3),
        **{f"rate_term:{t}": round(sum(t in q for q in n) / len(n), 3) for t in TERMS},
    }


def opening_share(queries, size, rr, reps=5):
    """Tỉ lệ câu thuộc 20 mở đầu 3 từ phổ biến nhất, trên mẫu cùng cỡ để so được giữa hai tập."""
    shares = []
    for _ in range(reps):
        sample = rr.sample(queries, size)
        c = collections.Counter(" ".join(words(q)[:3]) for q in sample)
        shares.append(sum(v for _, v in c.most_common(20)) / size)
    return round(sum(shares) / len(shares), 3)


def style_auc(synthetic, real, rr, reps=5):
    """AUC của LR TF-IDF 1-2gram phân biệt synthetic với câu thật (5-fold, cân bằng). 0,5 là không tách được.
    Có lẫn khác biệt chủ đề nếu tập câu thật lệch chủ đề."""
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import cross_val_predict

    size = min(len(synthetic), len(real))
    aucs = []
    for _ in range(reps):
        texts = [normalized(q) for q in rr.sample(synthetic, size) + rr.sample(real, size)]
        y = np.array([1] * size + [0] * size)
        x = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True).fit_transform(texts)
        clf = LogisticRegression(max_iter=2000, C=4)
        p = np.asarray(cross_val_predict(clf, x, y, cv=5, method="predict_proba"))[:, 1]
        aucs.append(roc_auc_score(y, p))
    return round(sum(aucs) / len(aucs), 3)


def audit(synthetic_rows, real_queries, seed=7, with_auc=True):
    rr = random.Random(seed)
    syn = [r["query"] for r in synthetic_rows]
    size = min(len(syn), len(real_queries))
    per_article = sorted(
        collections.Counter(
            r.get("article_key") or r["family_id"] for r in synthetic_rows
        ).values(),
        reverse=True,
    )
    top = per_article[: max(len(per_article) // 10, 1)]
    report = {
        "synthetic": surface_stats(syn),
        "real": surface_stats(real_queries),
        "opening_top20_share": {
            "synthetic": opening_share(syn, size, rr),
            "real": opening_share(real_queries, size, rr),
            "sample_size": size,
        },
        "per_article": {
            "articles": len(per_article),
            "max": per_article[0] if per_article else 0,
            "top10pct_share": round(sum(top) / max(len(syn), 1), 3),
        },
        "forms": dict(collections.Counter(r.get("form") for r in synthetic_rows)),
    }
    if with_auc and size >= 50:
        report["style_auc"] = style_auc(syn, real_queries, rr)
    return report


def cmd_audit(args):
    synthetic = rows(args.synthetic)
    real = parse_protected(args.real)
    report = audit(synthetic, real)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    if args.max_auc is not None and report.get("style_auc", 0) > args.max_auc:
        raise SystemExit(
            f"style_auc {report['style_auc']} > {args.max_auc}: văn phong còn tách khỏi câu thật"
        )


# ---------------------------------------------------------------------------------------------


def cmd_seeds(args):
    exclude = load_exclude(args.exclude_articles)
    seeds, stats = build_seeds(
        rows(args.units), rows(args.metadata), exclude, args.per_article, args.salt
    )
    args.out_dir.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in seeds)
    (args.out_dir / "seeds.jsonl").write_text(payload, encoding="utf-8")
    manifest = {
        "schema_version": 2,
        "artifact_kind": "SYNTHETIC_QA_SEEDS",
        "contains_eval_queries_or_gold": False,
        "per_article": args.per_article,
        "salt": args.salt,
        "min_tokens": MIN_TOKENS,
        "counts": stats,
        "inputs_sha256": {
            "units": sha(args.units),
            "metadata": sha(args.metadata),
            **({"exclude_articles": sha(args.exclude_articles)} if args.exclude_articles else {}),
        },
        "code_sha256": sha(__file__),
        "files_sha256": {"seeds.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(stats, ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("seeds", help="dựng seed theo Điều từ corpus đích")
    p.add_argument("--units", type=Path, required=True, help="logical_retrieval_units.jsonl")
    p.add_argument("--metadata", type=Path, required=True, help="metadata.jsonl cùng corpus")
    p.add_argument("--exclude-articles", type=Path, help="JSON có article_keys (Điều gold panel)")
    p.add_argument("--per-article", type=int, default=2)
    p.add_argument("--salt", default="v2", help="đổi để chọn bộ đoạn khác trong mỗi Điều")
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(func=cmd_seeds)
    p = sub.add_parser(
        "seeds-v2", help="seed từ corpus official_v2 (syn_seeds.jsonl), không cần units cũ"
    )
    p.add_argument("--root", type=Path, required=True)
    p.set_defaults(func=cmd_seeds_v2)
    p = sub.add_parser("pick", help="chọn lô seed theo nhóm văn bản (được trích, ngành lao động)")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--cited", type=int, required=True)
    p.add_argument("--core", type=int, required=True)
    p.add_argument("--salt", default="batch1")
    p.set_defaults(func=cmd_pick)
    p = sub.add_parser("pick-theme", help="chọn lô seed theo chủ đề, bỏ seed đã dùng")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--used", type=Path, required=True, help="jsonl seed của lô đã sinh")
    p.add_argument("--bhxh", type=int, default=0)
    p.add_argument("--lao-dong", type=int, default=0)
    p.add_argument("--noi-vu", type=int, default=0)
    p.add_argument("--khac", type=int, default=0)
    p.add_argument("--salt", default="batch2")
    p.set_defaults(func=cmd_pick_theme)
    p = sub.add_parser("generate", help="gọi LLM sinh và chấm (cần KEY_FILE)")
    p.add_argument("--seeds", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--judge-model", required=True, help="model khác generator")
    p.add_argument("--allow-self-judge", action="store_true")
    p.add_argument("--examples", type=Path, help="jsonl câu thật split train (query/question)")
    p.add_argument("--limit", type=int, required=True)
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--sample-seed", type=int, default=20261118)
    p.set_defaults(func=cmd_generate)
    p = sub.add_parser("filter", help="lọc tất định thành synthetic_queries.jsonl")
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--seeds", type=Path, required=True)
    p.add_argument(
        "--protected", action="append", required=True, help="path:field câu eval/dev, lặp được"
    )
    p.add_argument("--exclude-articles", type=Path)
    p.add_argument(
        "--root",
        type=Path,
        help="gốc corpus v2: loại cả Điều dev, test và Điều trùng nguyên văn với chúng (thay cho --exclude-articles)",
    )
    p.add_argument("--output-dir", type=Path, required=True)
    p.set_defaults(func=cmd_filter)
    p = sub.add_parser("audit", help="đo khuôn mẫu so với câu thật")
    p.add_argument("--synthetic", type=Path, required=True)
    p.add_argument("--real", action="append", required=True, help="path:field câu thật")
    p.add_argument("--max-auc", type=float, help="trả mã lỗi nếu style_auc vượt ngưỡng")
    p.add_argument("--out", type=Path)
    p.set_defaults(func=cmd_audit)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
