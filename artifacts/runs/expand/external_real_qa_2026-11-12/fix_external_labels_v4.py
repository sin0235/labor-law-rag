"""Vá ba lỗi nhãn EXTERNAL_QA tìm thấy khi đọc kiểm 30 câu (14/11/2026, Trần Phúc Toàn yêu cầu) trên các file pairs v3.

Chỉ bỏ câu hoặc bỏ Điều positive, không thêm positive hay negative, nên không cần lọc false negative lại (negative đã lọc
theo tập positive rộng hơn). Dòng không phải EXTERNAL_QA giữ nguyên từng byte.
- F1 (TVPL, VLE, ViLQA): lần trích đầu tiên trong câu trả lời ("Điều N" kèm văn bản trong 100 ký tự sau) phải trỏ tới
  Điều có trong corpus. Văn bản ngoài corpus (thông báo, công văn...) thì bỏ câu (câu 6 của gói đọc kiểm). Điều không có
  trong corpus thì chỉ bỏ khi positive cùng văn bản với Điều đó, tức nhãn trượt sang Điều kế bên (câu 5); Điều thiếu ở
  văn bản khác (chuỗi sửa đổi, định nghĩa ở luật khác) giữ câu.
- F2 (TVPL): Điều positive chỉ qua nhánh dự phòng của build_tvpl_pairs.py (không unit nào phủ >= 0,5, cấp Điều >= 30
  shingle chung) phải có unit tốt nhất phủ >= 0,10; dưới mức đó là văn mẫu dùng chung (câu 9, Điều 39 NĐ 12/2022 phủ
  4%). Bỏ Điều đó khỏi positive; câu hết positive thì bỏ câu.
- F3 (BKAI): đoạn gold mở đầu bằng "Điều N." mà Điều khớp thuộc văn bản sửa đổi, có số không xuất hiện thành đầu
  Điều trong đoạn, thì unit positive phải nhắc "Điều N" (khoản sửa Điều N); không thì bỏ câu (câu 18 khớp nhầm sang
  luật sửa đổi 51/2024). Đoạn gold chứa nhiều Điều liền nhau (câu 17) không bị bỏ.
- F1 chỉ coi văn bản là ngoài corpus khi định danh được (số hiệu hoặc tên luật kèm năm).
"""

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
EXT_V3 = "data/processed/expand/training/external_real_qa_2026-11-12_v3/external_pairs.jsonl"
TVPL = "data/external/expand/2026-11-12/real_query_sources/tvpl_hoidap_200k/train.jsonl"
BKAI = (
    "data/external/expand/2026-11-12/real_query_sources/bkai_legal_retrieval/extracted/corpus.csv"
)
VLE = "data/external/expand/2026-10-09/vilegalexpert"
VILQA = "data/external/expand/2026-11-12/retrieval_sources_codex_v1/vilqa/data/train-00000-of-00001.parquet"
SHINGLE, MIN_SHARED, MIN_UNIT_COVERAGE, FALLBACK_MIN_COVERAGE = 6, 10, 0.5, 0.10
WINDOW = 100
# Văn bản định danh được: số hiệu (12/2022/nđ-cp, 5015/tb-lđtbxh) hoặc tên luật kèm năm (luật viên chức 2010).
DOC_ID = re.compile(
    r"\d+/\d{4}/[a-zđ0-9-]+|\d+/[a-zđ]+-[a-zđ-]+|(?:bộ luật|luật)\s[^,.;:()]{2,60}?\s(?:năm\s)?(?:19|20)\d{2}\b"
)


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def shingles(text):
    words = re.findall(r"\w+", norm(text))
    return {hash(tuple(words[i : i + SHINGLE])) for i in range(len(words) - SHINGLE + 1)}


def article_key(row):
    number = (row.get("document") or {}).get("number")
    parts = [p for p in (row.get("structure") or {}).get("path", []) if p.startswith("ARTICLE:")]
    if number and parts and row.get("unit_type") == "PROVISION_VERSION":
        return f"{number.upper()}::article:{parts[0].split(':', 1)[1]}"
    return None


def document_patterns(metadata):
    """Như build_tvpl_pairs.py: số hiệu, hoặc tên luật kèm năm với luật của Quốc hội."""
    patterns = {}
    for row in metadata:
        doc = row.get("document") or {}
        number = doc.get("number")
        if not number or number.upper() in patterns:
            continue
        options = [re.escape(norm(number))]
        law = re.fullmatch(r"\d+/(\d{4})/QH\d+", number.upper())
        title = norm(doc.get("title") or "")
        if law and " số " in title:
            options.append(
                re.escape(title.split(" số ", 1)[0]) + r"(?:\s+năm)?\s+" + law.group(1) + r"\b"
            )
        patterns[number.upper()] = re.compile("|".join(options))
    return patterns


def first_citation(answer, patterns, articles):
    """Trả (lý do bỏ hoặc None, mô tả) cho lần trích "Điều N <văn bản>" đầu tiên của câu trả lời.

    Văn bản chỉ coi là ngoài corpus khi nhận diện được (số hiệu, hoặc tên luật kèm năm) ngay sau "Điều N" mà không khớp
    văn bản nào của corpus; tham chiếu không định danh ("Bộ luật Lao động" không năm, "Nghị định này") thì bỏ qua lần
    trích đó và xét lần sau.
    """
    text = norm(answer)
    for match in re.finditer(r"điều\s+(\d+[a-zđ]?)\b", text):
        window = text[match.end() : match.end() + WINDOW]
        hits = [(m.start(), doc) for doc, p in patterns.items() if (m := p.search(window))]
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument(
        "--pairs", type=Path, nargs="+", required=True, help="các file pairs v3 cần vá"
    )
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--data-root", type=Path, default=REPO, help="thư mục repo chứa data/ (dữ liệu không track)"
    )
    args = parser.parse_args()
    root = args.data_root
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("units/metadata không khớp snapshot C1 v49")
    metadata = [json.loads(x) for x in args.metadata.open(encoding="utf-8")]
    art = {r["unit_id"]: article_key(r) for r in metadata}
    articles = {a for a in art.values() if a}
    patterns = document_patterns(metadata)
    amending_title = {
        (r.get("document") or {}).get("number", "").upper(): norm(
            (r.get("document") or {}).get("title") or ""
        )
        for r in metadata
        if (r.get("document") or {}).get("number")
    }
    unit_text, by_article = {}, defaultdict(list)
    for line in args.units.open(encoding="utf-8"):
        u = json.loads(line)
        if art.get(u["unit_id"]):
            unit_text[u["unit_id"]] = u["text_raw"]
            by_article[art[u["unit_id"]]].append(u["unit_id"])

    ext = {}
    for line in (root / EXT_V3).open(encoding="utf-8"):
        r = json.loads(line)
        ext[r["query_id"]] = r
    tvpl = {}
    for line in (root / TVPL).open(encoding="utf-8"):
        r = json.loads(line)
        tvpl[r["id"]] = r["answer"] or ""
    csv.field_size_limit(sys.maxsize)
    with (root / BKAI).open(encoding="utf-8", newline="") as handle:
        bkai = {int(r["cid"]): r["text"] for r in csv.DictReader(handle)}
    vle = {}

    def vle_answer(evidence):
        name = evidence["source_file"]
        if name not in vle:
            vle[name] = json.loads((root / VLE / name).read_text(encoding="utf-8"))
        return vle[name][evidence["locator"].lstrip("#/")]["answer"]

    import pyarrow.parquet as pq

    vilqa = pq.read_table(root / VILQA).column("Answer").to_pylist()

    def answer_of(qid):
        e, src = ext[qid], qid.split(":")[0]
        if src == "tvpl":
            return tvpl[e["source_locator"]["id"]]
        if src == "vle":
            return vle_answer(e["source_evidence"][0])
        if src == "vilqa":
            return vilqa[int(e["source_evidence"][0]["row_idx"])]
        return None

    decisions, stats, examples = {}, Counter(), defaultdict(list)
    cache = {}

    def unit_shingles(uid):
        if uid not in cache:
            cache[uid] = shingles(unit_text[uid])
        return cache[uid]

    def decide(row):
        qid, src = row["query_id"], row["query_id"].split(":")[0]
        positives = set(row["positives"])
        answer = answer_of(qid)
        if answer is not None:
            reason, detail = first_citation(answer, patterns, articles)
            positive_docs = {art[u].split("::", 1)[0] for u in positives if art.get(u)}
            if reason == "ARTICLE_NOT_IN_CORPUS" and detail.split("::", 1)[0] not in positive_docs:
                reason = (
                    None  # Điều thiếu ở văn bản khác positive: nhãn không trượt sang Điều kế bên
                )
            if reason:
                return reason, None, detail
        if src == "tvpl":
            grams = shingles(answer)
            for article in {art[u] for u in positives if art.get(u)}:
                scored = sorted(
                    ((len(unit_shingles(u) & grams), u) for u in by_article[article]), reverse=True
                )
                strict = any(
                    s >= MIN_SHARED and s / max(len(unit_shingles(u)), 1) >= MIN_UNIT_COVERAGE
                    for s, u in scored
                )
                best_shared, best = scored[0]
                coverage = best_shared / max(len(unit_shingles(best)), 1)
                if not strict and coverage < FALLBACK_MIN_COVERAGE:
                    positives -= {u for u in positives if art.get(u) == article}
                    stats["F2_article_removed"] += 1
                    examples["F2"].append(f"{qid} {article} phủ {coverage:.3f}")
            if not positives:
                return "F2_NO_POSITIVE_LEFT", None, ""
        if src == "bkai":
            for cid in ext[qid]["source_locator"]["cid"]:
                head = re.match(r"[\"“'\s]*điều\s+(\d+[a-zđ]?)\.", norm(bkai[cid]))
                if not head:
                    continue
                number = head.group(1)
                passage_articles = set(re.findall(r"điều\s+(\d+[a-zđ]?)\.", norm(bkai[cid])))
                for article in {art[u] for u in positives if art.get(u)}:
                    if article.rsplit(":", 1)[1].casefold() in passage_articles | {number}:
                        continue
                    if "sửa đổi" not in amending_title.get(article.split("::", 1)[0], ""):
                        continue
                    texts = [norm(unit_text[u]) for u in positives if art.get(u) == article]
                    if not any(re.search(rf"điều\s+{number}\b", t) for t in texts):
                        return (
                            "F3_BKAI_ARTICLE_MISMATCH",
                            None,
                            f"đoạn gold Điều {number}, khớp {article}",
                        )
        changed = sorted(positives) != sorted(row["positives"])
        return ("KEEP_POSITIVES_TRIMMED" if changed else "KEEP"), sorted(positives), ""

    args.out_dir.mkdir(parents=True, exist_ok=True)
    report = {"files": {}}
    for path in args.pairs:
        out_lines, counts = [], Counter()
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["origin"] != "EXTERNAL_QA":
                out_lines.append(line)
                counts[f"{row['split']}/{row['origin']}"] += 1
                continue
            if row["query_id"] not in decisions:
                decisions[row["query_id"]] = decide(row)
                stats[decisions[row["query_id"]][0]] += 1
                if decisions[row["query_id"]][0] not in ("KEEP", "KEEP_POSITIVES_TRIMMED"):
                    examples[decisions[row["query_id"]][0]].append(
                        f"{row['query_id']} | {row['query'][:80]} | {decisions[row['query_id']][2]}"
                    )
            _, positives, _ = decisions[row["query_id"]]
            if positives is None:
                counts["dropped_external"] += 1
                continue
            if positives != row["positives"]:
                row = {**row, "positives": positives}
                line = json.dumps(row, ensure_ascii=False)
            out_lines.append(line)
            counts[f"{row['split']}/{row['origin']}"] += 1
        name = path.name.replace("_v3.jsonl", "_v4.jsonl")
        out = args.out_dir / name
        out.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
        report["files"][name] = {
            "source": path.name,
            "source_sha256": sha(path),
            "sha256": sha(out),
            "counts": dict(sorted(counts.items())),
        }
    report.update(
        {
            "schema_version": 1,
            "namespace": "expand",
            "artifact_kind": "TRAIN_PAIRS",
            "label_strength": "WEAK_TRAIN_LABEL",
            "external_decisions": dict(sorted(stats.items())),
            "examples": {k: v[:15] for k, v in sorted(examples.items())},
            "rules": {"window": WINDOW, "fallback_min_coverage": FALLBACK_MIN_COVERAGE},
            "code_sha256": sha(Path(__file__)),
            "responsible_person": "Trần Phúc Toàn",
        }
    )
    (args.out_dir / "fix_external_labels_v4.receipt.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.out_dir / "decisions.json").write_text(
        json.dumps({q: d[0] for q, d in sorted(decisions.items())}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "examples"}, ensure_ascii=False, indent=1
        )
    )


if __name__ == "__main__":
    main()
