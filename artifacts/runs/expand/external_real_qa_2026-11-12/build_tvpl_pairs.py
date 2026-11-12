"""Câu hỏi thật từ bộ hỏi đáp thuvienphapluat (`phuocsang/hoidap-thuvienphapluat-200k`) có câu trả lời trích nguyên
văn Điều của corpus C1 v49, dùng để train dense (không eval).

Nguồn và giới hạn quyền ghi ở `source_receipt.json`. Chỉ đọc split train (đã chuyển sang `train.jsonl`, checksum
ghim dưới đây); split test không tải.

Luật khớp (tự động, không đọc output hệ thống, không dùng nhãn eval). Câu trả lời của nguồn có dạng "Căn cứ Điều N
<văn bản> quy định: <trích nguyên văn>":
- Tìm các Điều của corpus có shingle 6 từ xuất hiện trong câu trả lời. Một unit là positive khi tỷ lệ shingle của
  unit nằm trong câu trả lời >= `MIN_UNIT_COVERAGE` và có >= `MIN_SHARED` shingle chung; hoặc khi Điều đó có
  >= `MIN_ARTICLE_SHARED` shingle chung (trích một phần Điều dài) thì lấy unit có nhiều shingle chung nhất.
- Kiểm chéo: câu trả lời phải nhắc đúng số Điều ("Điều N") của Điều khớp VÀ nhắc đúng văn bản: số hiệu đầy đủ
  (ví dụ "12/2022/NĐ-CP"), hoặc với luật do Quốc hội ban hành thì tên luật kèm năm ("Bộ luật Lao động 2019",
  "Luật Bảo hiểm xã hội năm 2014"). Thiếu một trong hai thì bỏ Điều đó (tránh khớp nhầm đoạn văn mẫu giống nhau
  giữa các nghị định xử phạt hoặc các Điều định nghĩa).
- Unit cùng văn bản chuẩn hóa với positive (version khác cùng nội dung) cũng là positive.
- Bỏ câu trùng chuẩn hóa trong bộ; trùng/gần trùng với câu eval do `build_candidates.py` loại.
Không lọc theo Điều bảo vệ: tách train/eval theo câu hỏi (xem `build_train_inputs_v4.py`).
Nhãn là WEAK_TRAIN_LABEL: suy từ đoạn trích, không có thông tin hiệu lực.
"""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "data/external/expand/2026-11-12/real_query_sources/tvpl_hoidap_200k"
TRAIN_JSONL_SHA = "55e79ff0c480a29bc257996ae60abc7171222199bcd61c5007ab0fcadcba8a35"
OUT = ROOT / "data/processed/expand/training/external_real_qa_2026-11-12_v2_tvpl"
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
SHINGLE = 6
MIN_UNIT_COVERAGE, MIN_SHARED, MIN_ARTICLE_SHARED = 0.5, 10, 30


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def rows(path):
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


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


def document_patterns(metadata_rows):
    """Mỗi số hiệu văn bản -> regex nhận diện văn bản trong câu trả lời đã chuẩn hóa."""
    patterns = {}
    for row in metadata_rows:
        doc = row.get("document") or {}
        number = doc.get("number")
        if not number or number.upper() in patterns:
            continue
        options = [re.escape(norm(number))]
        law = re.fullmatch(r"\d+/(\d{4})/QH\d+", number.upper())
        title = norm(doc.get("title") or "")
        if law and " số " in title:
            name = re.escape(title.split(" số ", 1)[0])
            options.append(name + r"(?:\s+năm)?\s+" + law.group(1) + r"\b")
        patterns[number.upper()] = re.compile("|".join(options))
    return patterns


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("Units/metadata không khớp snapshot C1 v49")
    if sha(SOURCE / "train.jsonl") != TRAIN_JSONL_SHA:
        raise ValueError("train.jsonl khác checksum đã ghim")
    if args.out.exists():
        raise SystemExit(f"{args.out} đã tồn tại; không ghi đè artifact")
    receipt = json.loads((SOURCE / "source_receipt.json").read_text(encoding="utf-8"))

    metadata = list(rows(args.metadata))
    article_of = {r["unit_id"]: article_key(r) for r in metadata}
    doc_pattern = document_patterns(metadata)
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

    stats, pairs, seen = Counter(), [], set()
    for r in rows(SOURCE / "train.jsonl"):
        stats["source_queries"] += 1
        question, answer = (r["question"] or "").strip(), r["answer"] or ""
        grams = shingles(answer)
        hits = Counter(a for g in grams for a in index.get(g, ()))
        answer_norm = norm(answer)
        mentioned = set(re.findall(r"điều\s+(\d+[a-zđ]?)\b", answer_norm))
        positives, articles = set(), []
        for article, count in hits.items():
            if count < MIN_SHARED:
                continue
            if article.rsplit(":", 1)[1].casefold() not in mentioned:
                stats["article_hits_without_matching_mention"] += 1
                continue
            if not doc_pattern[article.split("::", 1)[0]].search(answer_norm):
                stats["article_hits_without_document_mention"] += 1
                continue
            scored = sorted(
                ((len(unit_shingles[u] & grams), u) for u in by_article[article]), reverse=True
            )
            chosen = [
                u
                for shared, u in scored
                if shared >= MIN_SHARED and shared / len(unit_shingles[u]) >= MIN_UNIT_COVERAGE
            ]
            if not chosen and count >= MIN_ARTICLE_SHARED:
                chosen = [scored[0][1]]
            if not chosen:
                continue
            same_text = {texts[u] for u in chosen}
            positives |= {u for u in by_article[article] if texts[u] in same_text}
            articles.append(article)
        if not question or not positives:
            stats["dropped_no_corpus_quote"] += 1
            continue
        text = norm(question)
        if text in seen:
            stats["dropped_duplicate_question"] += 1
            continue
        seen.add(text)
        pairs.append(
            {
                "query_id": f"tvpl:{r['id']}",
                "query": question,
                "query_time": None,
                "family_id": f"tvpl:{r['id']}",
                "origin": "EXTERNAL_QA",
                "source_url": r["url"],
                "source_locator": {"file": "train.jsonl", "id": r["id"], "type": r["type"]},
                "source_published": r["time_published"],
                "source_article_keys": sorted(articles),
                "positives": sorted(positives),
                "positive_method": "ANSWER_QUOTE_SHINGLE_MATCH",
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
            "min_unit_coverage": MIN_UNIT_COVERAGE,
            "min_shared": MIN_SHARED,
            "min_article_shared": MIN_ARTICLE_SHARED,
            "require_article_number_mention": True,
            "require_document_mention": "NUMBER_OR_LAW_NAME_WITH_YEAR",
            "article_protection": "NONE_QUERY_DISJOINT_SPLIT",
        },
        "counts": {
            **dict(stats),
            "articles": len({a for p in pairs for a in p["source_article_keys"]}),
            "by_source_type": dict(
                Counter(p["source_locator"]["type"] for p in pairs).most_common(12)
            ),
            "documents": dict(
                Counter(
                    a.split("::")[0] for p in pairs for a in p["source_article_keys"]
                ).most_common(15)
            ),
        },
        "inputs_sha256": {
            "source_receipt.json": sha(SOURCE / "source_receipt.json"),
            "train.jsonl": TRAIN_JSONL_SHA,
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
