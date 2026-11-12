"""Câu hỏi thật từ BKAI Legal Retrieval có gold khớp sang unit của corpus C1 v49, dùng để train dense (không eval).

Trần Phúc Toàn cho phép lấy thêm câu hỏi thật từ nguồn ngoài ngày 12/11/2026. Lý do: Q&A chính thức chỉ cho khoảng
140 câu thật phía train (dưới 2% dữ liệu train), và dev cho thấy câu tổng hợp không chuyển sang câu thật.

Nguồn: `tmnam20/BKAI-Legal-Retrieval` (Hugging Face, revision ghim trong `source_receipt.json`), file `train.csv`
(câu hỏi + cid đoạn luật liên quan) và `corpus.csv`. Bộ này không khai license trên card; chỉ dùng nội bộ để train,
không tái phân phối. `public_test.csv` không được đọc.

Luật khớp (tự động, không đọc output hệ thống, không dùng nhãn eval):
- Mỗi đoạn gold được khớp với một Điều của corpus bằng tỷ lệ shingle 6 từ của đoạn xuất hiện trong các unit của
  Điều đó; nhận khi tỷ lệ >= `MIN_PASSAGE_COVERAGE`. Câu chỉ được giữ khi MỌI đoạn gold đều khớp.
- Positive là unit của Điều khớp có >= `MIN_UNIT_COVERAGE` shingle nằm trong đoạn gold (không có thì lấy unit phủ
  cao nhất), cộng mọi unit cùng văn bản chuẩn hóa (version khác cùng nội dung), như luật của Q&A chính thức.
- Bỏ câu có Điều khớp thuộc danh sách bảo vệ eval/dev của train inputs (Điều-tách-rời như các nguồn train khác).
- Bỏ câu trùng chuẩn hóa trong chính bộ; trùng/gần trùng với câu eval do `build_candidates.py` loại.
Nhãn là WEAK_TRAIN_LABEL: gold của BKAI cấp đoạn, không có thông tin hiệu lực.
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

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "data/external/expand/2026-11-12/real_query_sources/bkai_legal_retrieval"
OUT = ROOT / "data/processed/expand/training/external_real_qa_2026-11-12_v1"
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
SHINGLE = 6
MIN_PASSAGE_COVERAGE, MIN_UNIT_COVERAGE, MIN_SHINGLES = 0.7, 0.5, 5


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def shingles(text):
    words = re.findall(r"\w+", norm(text))
    return {hash(tuple(words[i : i + SHINGLE])) for i in range(len(words) - SHINGLE + 1)}


def article_key(row):
    number = (row.get("document") or {}).get("number")
    parts = [p for p in (row.get("structure") or {}).get("path", []) if p.startswith("ARTICLE:")]
    return (
        f"{number.upper()}::article:{parts[0].split(':', 1)[1]}"
        if number and parts and row.get("unit_type") == "PROVISION_VERSION"
        else None
    )


def match_passage(passage, index, unit_shingles, by_article, texts):
    """Trả (Điều, tỷ lệ phủ đoạn, positive) hoặc None khi đoạn không khớp Điều nào của corpus."""
    grams = shingles(passage)
    if len(grams) < MIN_SHINGLES:
        return None
    hits = Counter(a for g in grams for a in index.get(g, ()))
    if not hits:
        return None
    article, count = max(hits.items(), key=lambda item: (item[1], item[0]))
    coverage = count / len(grams)
    if coverage < MIN_PASSAGE_COVERAGE:
        return None
    scored = sorted(
        (
            (len(unit_shingles[u] & grams) / max(1, len(unit_shingles[u])), u)
            for u in by_article[article]
        ),
        reverse=True,
    )
    chosen = [u for score, u in scored if score >= MIN_UNIT_COVERAGE and unit_shingles[u]]
    if not chosen:
        chosen = [scored[0][1]]
    same_text = {texts[u] for u in chosen}
    return article, coverage, sorted(u for u in by_article[article] if texts[u] in same_text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--protected", type=Path, required=True, help="protected_articles.json")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("Units/metadata không khớp snapshot C1 v49")
    if args.out.exists():
        raise SystemExit(f"{args.out} đã tồn tại; không ghi đè artifact")
    receipt = json.loads((SOURCE / "source_receipt.json").read_text(encoding="utf-8"))
    extracted = SOURCE / "extracted"
    for name in ("train.csv", "corpus.csv"):
        if sha(extracted / name) != receipt["files_sha256"][f"extracted/{name}"]:
            raise ValueError(f"{name} khác source_receipt")

    article_of = {r["unit_id"]: article_key(r) for r in rows(args.metadata)}
    texts, unit_shingles = {}, {}
    index, by_article = defaultdict(set), defaultdict(list)
    for unit in rows(args.units):
        article = article_of.get(unit["unit_id"])
        if not article:
            continue
        uid = unit["unit_id"]
        texts[uid], unit_shingles[uid] = norm(unit["text_raw"]), shingles(unit["text_raw"])
        by_article[article].append(uid)
        for gram in unit_shingles[uid]:
            index[gram].add(article)
    protected_doc = json.loads(args.protected.read_text(encoding="utf-8"))

    def upper(key):
        number, article = key.split("::article:", 1)
        return number.upper() + "::article:" + article

    protected = {upper(k) for k in protected_doc["eval"]} | {upper(k) for k in protected_doc["dev"]}

    csv.field_size_limit(sys.maxsize)
    with open(extracted / "train.csv", encoding="utf-8", newline="") as handle:
        train = [
            (r["qid"], r["question"], [int(x) for x in re.findall(r"\d+", r["cid"])])
            for r in csv.DictReader(handle)
        ]
    gold = {cid for _, _, cids in train for cid in cids}
    matched = {}
    with open(extracted / "corpus.csv", encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            cid = int(r["cid"])
            if cid in gold:
                matched[cid] = match_passage(r["text"], index, unit_shingles, by_article, texts)

    stats, pairs, seen = Counter(), [], set()
    for qid, question, cids in train:
        stats["source_queries"] += 1
        found = [matched.get(cid) for cid in cids]
        if not cids or not all(found):
            stats["dropped_gold_not_all_in_corpus"] += 1
            continue
        articles = sorted({item[0] for item in found})
        if set(articles) & protected:
            stats["dropped_touches_protected_article"] += 1
            continue
        text = norm(question)
        if text in seen:
            stats["dropped_duplicate_question"] += 1
            continue
        seen.add(text)
        pairs.append(
            {
                "query_id": f"bkai:{qid}",
                "query": question.strip(),
                "query_time": None,
                "family_id": f"bkai:{qid}",
                "origin": "EXTERNAL_QA",
                "source_url": receipt["source_url"],
                "source_locator": {"file": "train.csv", "qid": qid, "cid": cids},
                "source_article_keys": articles,
                "positives": sorted({u for item in found for u in item[2]}),
                "positive_method": "PASSAGE_SHINGLE_MATCH",
                "min_passage_coverage": round(min(item[1] for item in found), 4),
                "label_strength": "WEAK_TRAIN_LABEL",
                "split": "train",
            }
        )
    stats["kept"] = len(pairs)

    args.out.mkdir(parents=True)
    payload = "".join(json.dumps(p, ensure_ascii=False, sort_keys=True) + "\n" for p in pairs)
    (args.out / "external_pairs.jsonl").write_text(payload, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "EXTERNAL_REAL_QA_TRAIN_INPUT",
        "label_strength": "WEAK_TRAIN_LABEL",
        "use": "TRAIN_ONLY_NOT_EVAL",
        "selection_uses_system_output": False,
        "source": {
            k: receipt[k] for k in ("source_url", "revision", "retrieved_at_utc", "license")
        },
        "rule": {
            "shingle_words": SHINGLE,
            "min_passage_coverage": MIN_PASSAGE_COVERAGE,
            "min_unit_coverage": MIN_UNIT_COVERAGE,
            "require_all_gold_passages_matched": True,
        },
        "counts": {
            **dict(stats),
            "gold_passages": len(gold),
            "gold_passages_matched": sum(v is not None for v in matched.values()),
            "articles": len({a for p in pairs for a in p["source_article_keys"]}),
            "documents": dict(
                Counter(
                    a.split("::")[0] for p in pairs for a in p["source_article_keys"]
                ).most_common(15)
            ),
        },
        "inputs_sha256": {
            "source_receipt.json": sha(SOURCE / "source_receipt.json"),
            "train.csv": receipt["files_sha256"]["extracted/train.csv"],
            "corpus.csv": receipt["files_sha256"]["extracted/corpus.csv"],
            "protected_articles.json": sha(args.protected),
            "c1_v49_units": UNITS_SHA,
            "c1_v49_metadata": META_SHA,
        },
        "code_sha256": sha(__file__),
        "files_sha256": {"external_pairs.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-12",
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
