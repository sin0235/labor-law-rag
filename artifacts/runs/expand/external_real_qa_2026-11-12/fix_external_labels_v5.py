"""Vá triệt để 5 nhóm lỗi nhãn/negative tồn đọng trên EXTERNAL_QA (và negative false-negative toàn tập) tạo bộ v5.

Các lớp sửa (không ghi đè bộ v4 đã đóng băng):
1. False negative trong `negatives` (toàn tập real + synthetic): dùng `same_text` của `train_mining`
   (gồm chuẩn hóa `norm`, `norm_alnum` và cặp tương đương VBHN-văn bản gốc `>= 0.90`), sau đó
   backfill sạch từ phần đuôi chưa xét của `candidates_qsplit_*_v3.jsonl` (sau vị trí negative cuối
   cùng đã giữ theo từng loại) và qua cổng `not in_batch_masked`.
2. BKAI F3 VBHN & hiệu lực: đối soát từng `cid` với Điều positive khớp shingle cao nhất; loại Điều
   VBHN khớp nhầm (VD `5325/VBHN::11` khi đoạn gold là Điều 10 và không nhắc Điều 10) và loại câu
   BKAI ghép đoạn "Hiệu lực thi hành..." lạc văn bản / lạc chủ đề.
3. Chuẩn hóa URL trước regex, lọc `OUTDOC_FIRST` (văn bản ngoài corpus xuất hiện làm nguồn chính
   đầu tiên hoặc câu hỏi về án lệ), lọc SEO rác (`SEO_NOISE`) và câu quá ngắn `<= 3` từ (`SHORT_QUERY`).
4. Loại câu EXTERNAL_QA trùng/chồng lấn cao với Panel 143 (`norm_alnum` trùng hoặc bigram >= 0.55 &
   unigram >= 0.70) và khử trùng lặp nội bộ `norm_alnum` trên tập giữ lại.
5. CHECK D: cắt Điều positive bị ghép chéo do đồng xuất hiện tên văn bản khác trong cùng câu trả lời
   (trong phạm vi câu đã bỏ chú thích sửa đổi trong ngoặc và không đụng mẫu `"của <loại VB> này"`).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SRC_DIR = REPO / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from labor_law_rag.evaluation import train_mining as tm

UNITS_V49_REL = "tmp/release_work/release10/corpus/data/processed/expand/2026-09-04/fair_eval_v48_data_repair/logical_units/logical_retrieval_units.jsonl"
META_V49_REL = "tmp/release_work/release10/corpus/artifacts/indexes/expand/fair_eval_v48_data_repair/c1/metadata/metadata.jsonl"
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"

EXT_V3 = "data/processed/expand/training/external_real_qa_2026-11-12_v3/external_pairs.jsonl"
TVPL = "data/external/expand/2026-11-12/real_query_sources/tvpl_hoidap_200k/train.jsonl"
BKAI = (
    "data/external/expand/2026-11-12/real_query_sources/bkai_legal_retrieval/extracted/corpus.csv"
)
VLE = "data/external/expand/2026-10-09/vilegalexpert"
VILQA = (
    "data/external/expand/2026-11-12/retrieval_sources_codex_v1/vilqa/data/"
    "train-00000-of-00001.parquet"
)
PANEL_143 = "configs/evaluation/panel_unified_143_rebuild_2026-11-14.json"
RECORDS_143 = "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
DEFAULT_CANDIDATES = (
    "tmp/ds_qsplit_v3/candidates_qsplit_mix13_v3.jsonl",
    "tmp/ds_qsplit_v3/candidates_qsplit_synall_v3.jsonl",
    "tmp/ds_qsplit_v3/candidates_qsplit_real_v3.jsonl",
)

WINDOW = 100
SHINGLE = 6
MIN_WORDS = 3
PANEL_BIGRAM_JACCARD = 0.55
PANEL_UNIGRAM_JACCARD = 0.70

DOC_ID = re.compile(
    r"\d+/\d{4}/[a-zđ0-9-]+|\d+/[a-zđ]+-[a-zđ-]+|(?:bộ luật|luật)\s[^,.;:()]{2,60}?\s(?:năm\s)?(?:19|20)\d{2}\b"
)
DOC_ID_NUM = re.compile(r"\b\d+/\d{4}/(?=[a-zđ0-9-]*[a-zđ])[a-zđ0-9-]+\b|\b\d+/[a-zđ]+-[a-zđ-]+\b")
SEO_RE = re.compile(
    r"\blời chúc\b|\bbản kiểm điểm\b|\bmẫu đơn\b|\bmẫu công văn\b|\btải về mẫu\b"
    r"|\bchứng khoán\b|\bcổ phiếu\b|\bhọc sinh\b.*\bnghỉ\b|\blịch đi học\b"
    r"|\btử vi\b|\bphong thủy\b|\bxem ngày\b|\blịch vạn niên\b|\bbao nhiêu calo\b"
)
SELF_DOC_RE = re.compile(r"[\s,]*của\s+(?:bộ\s+luật|luật|nghị\s+định|thông\s+tư)\s+này\b")
PAREN_AMEND_RE = re.compile(r"\([^)]*(?:sửa đổi|bổ sung|thay thế|bãi bỏ)[^)]*\)")
SRC_PRIORITY = {"tvpl": 0, "bkai": 1, "vle": 2, "vilqa": 3}


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def strip_urls(text: str) -> str:
    return re.sub(r"https?://\S+", " ", text or "")


def shingles6(text: str) -> set[tuple[str, ...]]:
    words = tm.norm_alnum(text).split()
    return {tuple(words[i : i + SHINGLE]) for i in range(len(words) - SHINGLE + 1)}


def ngrams(words: list[str], n: int) -> set[tuple[str, ...]]:
    if len(words) < n:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def document_patterns(metadata: list[dict]) -> dict[str, re.Pattern[str]]:
    patterns: dict[str, re.Pattern[str]] = {}
    for row in metadata:
        doc = row.get("document") or {}
        number = doc.get("number")
        if not number or number.upper() in patterns:
            continue
        options = [re.escape(tm.norm(number))]
        law = re.fullmatch(r"\d+/(\d{4})/QH\d+", number.upper())
        title = tm.norm(doc.get("title") or "")
        if law and " số " in title:
            options.append(
                re.escape(title.split(" số ", 1)[0]) + r"(?:\s+năm)?\s+" + law.group(1) + r"\b"
            )
        patterns[number.upper()] = re.compile("|".join(options))
    return patterns


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Trả các khoảng (start, end) theo ranh giới dòng hoặc dấu chấm kết câu."""
    bounds: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"\n+|(?<!\d)\.(?!\d)(?=\s|$)", text):
        bounds.append((start, match.start()))
        start = match.end()
    if start <= len(text):
        bounds.append((start, len(text)))
    return bounds


def sentence_containing(text: str, pos: int) -> tuple[int, str]:
    for start, end in split_sentences(text):
        if start <= pos <= end:
            return start, text[start:end]
    return 0, text


def first_citation(
    answer: str, patterns: dict[str, re.Pattern[str]], articles: set[str]
) -> tuple[str | None, str]:
    text = tm.norm(strip_urls(answer))
    for match in re.finditer(r"điều\s+(\d+[a-zđ]?)\b", text):
        window = text[match.end() : match.end() + WINDOW]
        hits = [(m.start(), doc) for doc, pat in patterns.items() if (m := pat.search(window))]
        ident = DOC_ID.search(window)
        if hits:
            start, doc = min(hits)
            if ident and ident.start() + 5 < start:
                return "DOC_NOT_IN_CORPUS", window[:80]
            key = f"{doc}::article:{match.group(1)}"
            return (None if key in articles else "ARTICLE_NOT_IN_CORPUS"), key
        if ident and ident.start() < 30:
            return "DOC_NOT_IN_CORPUS", window[:80]
    return None, "NO_CITATION"


def check_outdoc_first(
    query: str, answer: str, patterns: dict[str, re.Pattern[str]]
) -> tuple[str | None, str]:
    """Bắt câu hỏi về án lệ hoặc câu trả lời viện dẫn văn bản ngoài corpus làm nguồn đầu."""
    q_norm = tm.norm(query)
    if re.search(r"\bán lệ\b", q_norm):
        return "OUTDOC_FIRST", "án lệ trong câu hỏi"
    ans_clean = tm.norm(strip_urls(answer))
    first_corpus = min(
        (m.start() for pat in patterns.values() if (m := pat.search(ans_clean))),
        default=len(ans_clean) + 1,
    )
    match = DOC_ID_NUM.search(ans_clean)
    if not match or match.start() >= first_corpus:
        return None, ""
    out_id = match.group(0)
    if any(pat.search(out_id) for pat in patterns.values()):
        return None, ""
    _, sent = sentence_containing(ans_clean, match.start())
    same_sent_corpus = any(pat.search(sent) for pat in patterns.values())
    q_mentions_out = out_id in q_norm
    if q_mentions_out or not same_sent_corpus:
        return "OUTDOC_FIRST", f"{out_id} | {sent[:80]}"
    return None, ""


def trim_cross_doc_positives(
    answer: str,
    positives: set[str],
    view: tm.CorpusView,
    patterns: dict[str, re.Pattern[str]],
) -> tuple[set[str], list[str]]:
    """CHECK D: cắt Điều positive bị gắn do tên văn bản khác đứng cạnh Điều cùng số ở cùng câu."""
    ans_clean = tm.norm(strip_urls(answer))
    pos_arts = sorted({view.article[u] for u in positives if view.article.get(u)})
    pos_docs = {a.split("::", 1)[0] for a in pos_arts}
    if len(pos_docs) < 2:
        return positives, []
    trimmed: list[str] = []
    remaining = set(positives)
    for art_key in pos_arts:
        doc, num = art_key.split("::article:", 1)
        mentions = list(re.finditer(rf"\bđiều\s+{re.escape(num.casefold())}\b", ans_clean))
        if not mentions:
            continue
        near_own_doc = False
        other_docs_found: set[str] = set()
        for am in mentions:
            if SELF_DOC_RE.match(ans_clean[am.end() : am.end() + 30]):
                continue
            sent_start, sent = sentence_containing(ans_clean, am.start())
            sent_clean = PAREN_AMEND_RE.sub(lambda m: " " * len(m.group(0)), sent)
            paren_spans = [m.span() for m in PAREN_AMEND_RE.finditer(sent)]
            rel_start = am.start() - sent_start
            rel_end = am.end() - sent_start
            inside = next(
                ((ps, pe) for ps, pe in paren_spans if ps <= rel_start and rel_end <= pe),
                None,
            )
            if inside is not None:
                target_text = sent[inside[0] : inside[1]]
                offset = inside[0]
            else:
                target_text = sent_clean
                offset = 0
            left = max(0, rel_start - offset - 40)
            right = min(len(target_text), rel_end - offset + WINDOW)
            if patterns[doc].search(target_text[left:right]):
                near_own_doc = True
                break
            for other_doc in pos_docs - {doc}:
                if patterns[other_doc].search(target_text[rel_end - offset : right]):
                    other_docs_found.add(other_doc)
        if not near_own_doc and other_docs_found:
            remaining -= {u for u in remaining if view.article.get(u) == art_key}
            trimmed.append(f"{art_key} (chéo {sorted(other_docs_found)})")
    return remaining, trimmed


def check_bkai_row(
    row: dict,
    cids: list[int],
    bkai: dict[int, str],
    view: tm.CorpusView,
    unit_shingles,
) -> tuple[str | None, set[str], str]:
    """Kiểm tra passage gold BKAI: (1) Hiệu lực thi hành lạc ngữ cảnh, (2) VBHN khớp nhầm Điều."""
    positives = set(row["positives"])
    q_norm = tm.norm(row["query"])
    pos_by_art: dict[str, list[str]] = defaultdict(list)
    for uid in positives:
        if art := view.article.get(uid):
            pos_by_art[art].append(uid)
    if not pos_by_art:
        return None, positives, ""

    pos_docs = {a.split("::", 1)[0] for a in pos_by_art}
    q_doc_nums = re.findall(r"\b(\d+/\d{4}/[a-zđ0-9-]+)\b", q_norm)
    q_missing_doc = any(qd.upper() not in pos_docs for qd in q_doc_nums)

    trimmed_notes: list[str] = []
    for cid in cids:
        p_txt = tm.norm(bkai[cid])
        c_sh = shingles6(p_txt)
        scored_arts = sorted(
            (max((len(c_sh & unit_shingles(u)) for u in pos_by_art[pa]), default=0), pa)
            for pa in pos_by_art
        )
        matched_pa = scored_arts[-1][1]
        if p_txt.startswith(("hiệu lực thi hành", "hiệu lực của")) and (
            q_missing_doc or "hiệu lực" not in q_norm
        ):
            return (
                "BKAI_EFFECTIVE_DATE_NOISE",
                set(),
                f"cid={cid} khớp {matched_pa} | {p_txt[:70]}",
            )
        head = re.match(r"[\"“'\s]*điều\s+(\d+[a-zđ]?)\.", p_txt)
        if not head:
            continue
        gold_num = head.group(1)
        passage_arts = set(re.findall(r"điều\s+(\d+[a-zđ]?)\.", p_txt))
        part_num = matched_pa.split("::article:", 1)[1]
        if part_num.casefold() in (passage_arts | {gold_num}):
            continue
        sample_u = pos_by_art[matched_pa][0]
        if not tm._is_vbhn(view.meta[sample_u]):
            continue
        mentions_gold = any(
            re.search(rf"\bđiều\s+{re.escape(gold_num)}\b", view.text[u])
            for u in pos_by_art[matched_pa]
        )
        if not mentions_gold:
            positives -= set(pos_by_art[matched_pa])
            trimmed_notes.append(f"cid={cid} Điều {gold_num} vs {matched_pa}")

    if not positives:
        return "F3_BKAI_VBHN_ARTICLE_MISMATCH", set(), "; ".join(trimmed_notes)
    return None, positives, "; ".join(trimmed_notes)


def clean_and_backfill_negatives(
    row: dict,
    positives: list[str],
    view: tm.CorpusView,
    cand_pool: list[dict] | None,
) -> tuple[list[dict], int, int]:
    """Loại negative `same_text` với positive và bù sạch từ đuôi `negative_candidates` v3."""
    old_negs = list(row.get("negatives") or [])
    pos_set = set(positives)
    kept: list[dict] = []
    removed_by_type: Counter[str] = Counter()
    last_old_by_type: dict[str, str] = {}

    for neg in old_negs:
        uid = neg["unit_id"]
        kind = neg["type"]
        last_old_by_type[kind] = uid
        if uid in pos_set or any(tm.same_text(view, uid, p) for p in positives):
            removed_by_type[kind] += 1
        else:
            kept.append(neg)

    removed_total = sum(removed_by_type.values())
    if removed_total == 0 or not cand_pool:
        return kept, removed_total, 0

    cand_pos = {c["unit_id"]: idx for idx, c in enumerate(cand_pool)}
    used = {n["unit_id"] for n in kept}
    added = 0
    for kind, need in removed_by_type.items():
        if need <= 0:
            continue
        last_uid = last_old_by_type.get(kind)
        start_idx = cand_pos[last_uid] + 1 if last_uid in cand_pos else len(cand_pool)
        taken = 0
        for cand in cand_pool[start_idx:]:
            if cand["type"] != kind:
                continue
            cuid = cand["unit_id"]
            if cuid in used or cuid in pos_set or tm.in_batch_masked(view, positives, cuid):
                continue
            kept.append(cand)
            used.add(cuid)
            taken += 1
            added += 1
            if taken >= need:
                break
    return kept, removed_total, added


def load_panel_143(panel_path: Path, records_path: Path) -> list[tuple[str, str, set[str], set]]:
    panel = json.loads(panel_path.read_text(encoding="utf-8"))
    rec_map = {
        r["query_id"]: r["question"]
        for r in (json.loads(x) for x in records_path.open(encoding="utf-8"))
    }
    out = []
    for q in panel["queries"]:
        qid = q["query_id"]
        text = rec_map[qid]
        w = tm.norm_alnum(text).split()
        out.append((qid, tm.norm_alnum(text), set(w), ngrams(w, 2)))
    return out


def panel_overlap_reason(
    query: str, panel_items: list[tuple[str, str, set[str], set]]
) -> str | None:
    alnum = tm.norm_alnum(query)
    w = alnum.split()
    w1, b2 = set(w), ngrams(w, 2)
    for pqid, p_alnum, pw1, pb2 in panel_items:
        if alnum == p_alnum:
            return f"exact=={pqid}"
        jb, ju = jaccard(b2, pb2), jaccard(w1, pw1)
        if jb >= PANEL_BIGRAM_JACCARD and ju >= PANEL_UNIGRAM_JACCARD:
            return f"bi={jb:.3f},uni={ju:.3f} vs {pqid}"
    return None


def load_candidates(paths: list[Path]) -> dict[str, list[dict]]:
    cand_map: dict[str, list[dict]] = {}
    for path in paths:
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                cand_map.setdefault(row["query_id"], row["negative_candidates"])
    return cand_map


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, default=REPO / UNITS_V49_REL)
    parser.add_argument("--metadata", type=Path, default=REPO / META_V49_REL)
    parser.add_argument("--pairs", type=Path, nargs="+", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=REPO)
    parser.add_argument("--panel", type=Path, default=REPO / PANEL_143)
    parser.add_argument("--records", type=Path, default=REPO / RECORDS_143)
    parser.add_argument(
        "--cand-files",
        type=Path,
        nargs="*",
        default=[REPO / rel for rel in DEFAULT_CANDIDATES],
    )
    parser.add_argument("--skip-snapshot-hash-check", action="store_true")
    return parser.parse_args()


def load_sources(root: Path) -> tuple[dict, dict, dict, list[str], dict]:
    ext = {
        r["query_id"]: r for r in (json.loads(x) for x in (root / EXT_V3).open(encoding="utf-8"))
    }
    tvpl_path = root / TVPL
    tvpl = (
        {
            r["id"]: (r["answer"] or "")
            for r in (json.loads(x) for x in tvpl_path.open(encoding="utf-8"))
        }
        if tvpl_path.exists()
        else {}
    )
    csv.field_size_limit(sys.maxsize)
    bkai_path = root / BKAI
    if bkai_path.exists():
        with bkai_path.open(encoding="utf-8", newline="") as handle:
            bkai = {int(r["cid"]): r["text"] for r in csv.DictReader(handle)}
    else:
        bkai = {}
    vilqa_path = root / VILQA
    if vilqa_path.exists():
        import pyarrow.parquet as pq

        vilqa = pq.read_table(vilqa_path).column("Answer").to_pylist()
    else:
        vilqa = []
    return ext, tvpl, bkai, vilqa, {}


def main() -> None:
    args = parse_args()
    root = args.data_root
    if not args.skip_snapshot_hash_check and (
        sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA
    ):
        raise ValueError("units/metadata không khớp snapshot C1 v49")

    units = [json.loads(x) for x in args.units.open(encoding="utf-8")]
    metadata = [json.loads(x) for x in args.metadata.open(encoding="utf-8")]
    view = tm.build_view(units, metadata, [])
    patterns = document_patterns(metadata)
    articles = {a for a in view.article.values() if a}
    panel_items = load_panel_143(args.panel, args.records) if args.panel.exists() else []
    cand_map = load_candidates(args.cand_files)
    ext, tvpl, bkai, vilqa, vle_cache = load_sources(root)

    def answer_of(qid: str) -> str | None:
        e = ext.get(qid)
        if not e:
            return None
        src = qid.split(":", 1)[0]
        if src == "tvpl":
            return tvpl.get(e["source_locator"]["id"])
        if src == "vle":
            ev = e["source_evidence"][0]
            name = ev["source_file"]
            if name not in vle_cache:
                vle_cache[name] = json.loads((root / VLE / name).read_text(encoding="utf-8"))
            return vle_cache[name][ev["locator"].lstrip("#/")]["answer"]
        if src == "vilqa":
            return vilqa[int(e["source_evidence"][0]["row_idx"])]
        return None

    shingle_cache: dict[str, set[tuple[str, ...]]] = {}

    def unit_shingles(uid: str) -> set[tuple[str, ...]]:
        if uid not in shingle_cache:
            shingle_cache[uid] = shingles6(view.units[uid]["text_raw"])
        return shingle_cache[uid]

    # Gom toàn bộ dòng EXTERNAL_QA qua các file để lọc và khử trùng lặp nhất quán giữa real/mix13/mixall.
    all_ext_rows: dict[str, dict] = {}
    for path in args.pairs:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row["origin"] == "EXTERNAL_QA":
                    all_ext_rows.setdefault(row["query_id"], row)

    decisions: dict[str, tuple[str, list[str] | None, str]] = {}
    stats: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)

    def evaluate_external(row: dict) -> tuple[str, list[str] | None, str]:
        qid = row["query_id"]
        src = qid.split(":", 1)[0]
        q_norm = tm.norm(row["query"])
        if len(tm.norm_alnum(row["query"]).split()) <= MIN_WORDS:
            return "SHORT_QUERY", None, row["query"]
        if m_seo := SEO_RE.search(q_norm):
            return "SEO_NOISE", None, m_seo.group(0)
        if ov := panel_overlap_reason(row["query"], panel_items):
            return "PANEL_143_OVERLAP", None, ov

        positives = set(row["positives"])
        notes: list[str] = []

        if answer := answer_of(qid):
            reason, detail = first_citation(answer, patterns, articles)
            pos_docs = {view.article[u].split("::", 1)[0] for u in positives if view.article.get(u)}
            if reason == "ARTICLE_NOT_IN_CORPUS" and detail.split("::", 1)[0] not in pos_docs:
                reason = None
            if reason:
                return reason, None, detail
            out_reason, out_detail = check_outdoc_first(row["query"], answer, patterns)
            if out_reason:
                return out_reason, None, out_detail
            positives, check_d_notes = trim_cross_doc_positives(answer, positives, view, patterns)
            notes.extend(check_d_notes)
            if not positives:
                return "CHECK_D_NO_POSITIVE_LEFT", None, "; ".join(notes)

        if src == "bkai" and qid in ext and bkai:
            cids = ext[qid]["source_locator"]["cid"]
            b_reason, positives, b_detail = check_bkai_row(
                {**row, "positives": sorted(positives)}, cids, bkai, view, unit_shingles
            )
            if b_detail:
                notes.append(b_detail)
            if b_reason:
                return b_reason, None, b_detail

        new_pos = sorted(positives)
        status = "KEEP_POSITIVES_TRIMMED" if new_pos != sorted(row["positives"]) else "KEEP"
        return status, new_pos, "; ".join(notes)

    surviving_by_alnum: dict[str, list[tuple[dict, list[str]]]] = defaultdict(list)
    for qid in sorted(all_ext_rows):
        row = all_ext_rows[qid]
        status, new_pos, detail = evaluate_external(row)
        decisions[qid] = (status, new_pos, detail)
        if new_pos is None:
            stats[status] += 1
            examples[status].append(f"{qid} | {row['query'][:80]} | {detail}")
        else:
            surviving_by_alnum[tm.norm_alnum(row["query"])].append((row, new_pos))

    for group in surviving_by_alnum.values():
        if len(group) > 1:
            ranked = sorted(
                group,
                key=lambda item: (
                    -len(item[1]),
                    SRC_PRIORITY.get(item[0]["query_id"].split(":", 1)[0], 9),
                    item[0]["query_id"],
                ),
            )
            keeper_qid = ranked[0][0]["query_id"]
            for dup_row, _ in ranked[1:]:
                dqid = dup_row["query_id"]
                decisions[dqid] = ("INTERNAL_EXACT_DUP", None, f"trùng với {keeper_qid}")
                stats["INTERNAL_EXACT_DUP"] += 1
                examples["INTERNAL_EXACT_DUP"].append(
                    f"{dqid} | {dup_row['query'][:70]} | keeper={keeper_qid}"
                )

    for qid, (status, new_pos, detail) in decisions.items():
        if new_pos is not None:
            stats[status] += 1
            if status == "KEEP_POSITIVES_TRIMMED":
                examples[status].append(f"{qid} | {detail}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"files": {}}
    fn_stats: dict[str, dict[str, int]] = {}
    neg_cache: dict[tuple, tuple[list[dict], int, int]] = {}

    for path in args.pairs:
        out_lines: list[str] = []
        counts: Counter[str] = Counter()
        f_removed_queries = f_removed_negs = f_backfilled = 0

        with path.open(encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.rstrip("\n")
                row = json.loads(line)
                changed = False
                if row["origin"] == "EXTERNAL_QA":
                    _, new_pos, _ = decisions[row["query_id"]]
                    if new_pos is None:
                        counts["dropped_external"] += 1
                        continue
                    if new_pos != row["positives"]:
                        row = {**row, "positives": new_pos}
                        changed = True

                cache_key = (
                    row["query_id"],
                    tuple(row["positives"]),
                    tuple(n["unit_id"] for n in row.get("negatives") or []),
                )
                if cache_key not in neg_cache:
                    neg_cache[cache_key] = clean_and_backfill_negatives(
                        row, row["positives"], view, cand_map.get(row["query_id"])
                    )
                new_negs, n_rem, n_add = neg_cache[cache_key]
                if n_rem:
                    f_removed_queries += 1
                    f_removed_negs += n_rem
                    f_backfilled += n_add
                    row = {**row, "negatives": new_negs}
                    changed = True

                out_lines.append(json.dumps(row, ensure_ascii=False) if changed else line)
                counts[f"{row['split']}/{row['origin']}"] += 1

        out_name = path.name.replace("_v4.jsonl", "_v5.jsonl")
        if out_name == path.name:
            out_name = path.stem + "_v5.jsonl"
        out_path = args.out_dir / out_name
        out_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
        report["files"][out_name] = {
            "source": path.name,
            "source_sha256": sha(path),
            "sha256": sha(out_path),
            "counts": dict(sorted(counts.items())),
        }
        fn_stats[out_name] = {
            "queries_with_fn_removed": f_removed_queries,
            "negatives_removed": f_removed_negs,
            "negatives_backfilled": f_backfilled,
        }

    report.update(
        {
            "schema_version": 1,
            "namespace": "expand",
            "artifact_kind": "TRAIN_PAIRS",
            "label_strength": "WEAK_TRAIN_LABEL",
            "external_decisions": dict(sorted(stats.items())),
            "fn_cleanup_and_backfill": fn_stats,
            "examples": {k: v[:25] for k, v in sorted(examples.items())},
            "rules": {
                "window": WINDOW,
                "min_words": MIN_WORDS,
                "vbhn_overlap": tm.VBHN_OVERLAP,
                "panel_143_overlap": {
                    "bigram": PANEL_BIGRAM_JACCARD,
                    "unigram": PANEL_UNIGRAM_JACCARD,
                },
            },
            "code_sha256": sha(Path(__file__)),
            "responsible_person": "Trần Phúc Toàn",
        }
    )
    (args.out_dir / "fix_external_labels_v5.receipt.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.out_dir / "decisions.json").write_text(
        json.dumps({q: d[0] for q, d in sorted(decisions.items())}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "examples"}, ensure_ascii=False, indent=2
        )
    )


if __name__ == "__main__":
    main()
