"""Đọc snapshot nguồn để kế thừa nhãn, không tự xác lập ground truth pháp lý."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


def canonical(value) -> bytes:
    return (
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        + "\n"
    ).encode()


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def strict_json(raw: bytes):
    """Không để parser âm thầm ghi đè key hoặc nhận NaN/Infinity."""

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"JSON trùng key: {key}")
            result[key] = value
        return result

    def constant(value):
        raise ValueError(f"JSON có hằng không hợp lệ: {value}")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)


def checked_bytes(spec: dict, base: Path, revision: str | None = None):
    """Kiểm file nguồn bằng URL, revision, thời điểm, locator và bytes thực."""
    fields = {"path", "sha256", "source_url", "revision", "checked_at", "locator"}
    if not isinstance(spec, dict) or not fields <= spec.keys():
        raise ValueError("Mô tả source thiếu provenance bắt buộc")
    if any(not isinstance(spec[k], str) or not spec[k].strip() for k in fields):
        raise ValueError("Provenance source phải là chuỗi không rỗng")
    if not re.fullmatch(r"[0-9a-f]{64}", spec["sha256"]):
        raise ValueError("SHA-256 source sai định dạng")
    url = urlsplit(spec["source_url"])
    if url.scheme not in {"http", "https"} or not url.netloc or url.username or url.password:
        raise ValueError("URL source không hợp lệ")
    if revision is not None and spec["revision"] != revision:
        raise ValueError("Revision file khác revision nguồn")
    if url.hostname == "huggingface.co" and f"/{spec['revision']}/" not in url.path:
        raise ValueError("URL Hugging Face phải pin revision nguồn")
    moment = datetime.fromisoformat(spec["checked_at"])
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Thời điểm source thiếu múi giờ")
    path = base / spec["path"]
    if "baseline" in path.resolve().parts:
        raise ValueError("Không đọc namespace baseline")
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Source không phải file thường: {spec['path']}")
    raw = path.read_bytes()
    if digest(raw) != spec["sha256"]:
        raise ValueError(f"Checksum source không khớp: {spec['path']}")
    return raw, {**spec, "bytes": len(raw)}


def checked_file(spec: dict, base: Path, revision: str | None = None):
    raw, descriptor = checked_bytes(spec, base, revision)
    return strict_json(raw), descriptor


def article_rows(laws, source: dict) -> list[dict]:
    """Đọc toàn corpus định dạng law/articles, không phụ thuộc câu hỏi hoặc đáp án."""
    if not isinstance(laws, list) or not laws:
        raise ValueError("Corpus phải là danh sách văn bản không rỗng")
    result, seen_laws, seen_articles = [], set(), set()
    for i, law in enumerate(laws):
        if not isinstance(law, dict) or not isinstance(law.get("id"), str) or not law["id"]:
            raise ValueError("Văn bản corpus thiếu ID")
        law_id = law["id"]
        if law_id in seen_laws or not isinstance(law.get("articles"), list):
            raise ValueError("Văn bản corpus trùng ID hoặc sai articles")
        seen_laws.add(law_id)
        for j, article in enumerate(law["articles"]):
            if not isinstance(article, dict):
                raise TypeError("Điều corpus sai schema")
            article_id, text = article.get("id"), article.get("text")
            if not isinstance(article_id, (str, int)) or isinstance(article_id, bool):
                raise TypeError("Điều corpus thiếu ID")
            if not str(article_id).strip():
                raise ValueError("Điều corpus có ID rỗng")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Điều corpus thiếu nội dung")
            key = f"{law_id}::article:{article_id}"
            if key in seen_articles:
                raise ValueError("Điều corpus trùng ID")
            seen_articles.add(key)
            result.append(
                {
                    "article_key": key,
                    "law_id": law_id,
                    "article_id": str(article_id),
                    "text": text,
                    "text_sha256": digest(text.encode()),
                    "source": {
                        "path": source["path"],
                        "sha256": source["sha256"],
                        "locator": f"#/{i}/articles/{j}",
                    },
                }
            )
    if not result:
        raise ValueError("Corpus không có Điều")
    return result


def load_source(spec: dict, base: Path) -> dict:
    """Adapter hai nguồn thực có; giữ thiếu nhãn và binding context chưa có."""
    source_id, revision, split = spec["source_id"], spec["revision"], spec["original_split"]
    questions, question_source = checked_file(spec["questions"], base, revision)
    inputs, corpus, contexts, records, corpora = [question_source], [], {}, [], {}
    context_errors = {}
    if spec["format"] == "alqac_2022":
        laws, law_source = checked_file(spec["laws"], base, revision)
        inputs.append(law_source)
        corpus = article_rows(laws, law_source)
        corpora[f"{source_id}:{revision}:CORPUS"] = {
            a["article_key"]: a["text_sha256"] for a in corpus
        }
        if not isinstance(questions, list):
            raise ValueError("ALQAC questions phải là list")
        entries = [
            (row.get("id") if isinstance(row, dict) else None, row, f"#/{i}")
            for i, row in enumerate(questions)
        ]
    elif spec["format"] == "vilegalexperts":
        if not isinstance(questions, dict):
            raise ValueError("ViLegalExperts questions phải là object theo source ID")
        for name, descriptor in spec.get("contexts", {}).items():
            try:
                body, context_source = checked_file(descriptor, base, revision)
                contexts[name] = article_rows(body, context_source)
            except (OSError, ValueError, TypeError, KeyError) as error:
                context_errors[name] = str(error)
                continue
            inputs.append(context_source)
            corpora[f"{source_id}:{revision}:{name}"] = {
                a["article_key"]: a["text_sha256"] for a in contexts[name]
            }
        entries = [
            (key, row, "#/" + key.replace("~", "~0").replace("/", "~1"))
            for key, row in questions.items()
        ]
    else:
        raise ValueError("Adapter source không được hỗ trợ")

    seen = set()
    native = {row["article_key"]: row for row in corpus}
    for source_record_id, row, locator in entries:
        if (
            not isinstance(source_record_id, (str, int))
            or isinstance(source_record_id, bool)
            or not str(source_record_id).strip()
            or str(source_record_id) in seen
        ):
            raise ValueError("Source ID thiếu hoặc trùng")
        seen.add(str(source_record_id))
        if not isinstance(row, dict):
            raise TypeError("Record nguồn không phải object")
        question = row.get("text" if spec["format"] == "alqac_2022" else "question")
        issues, refs, context_ids, instruments = [], [], [], set()
        if not isinstance(question, str) or not question.strip():
            issues.append("INVALID_QUESTION")
            question = ""
        answer = row.get("answer")
        answers = [answer] if isinstance(answer, str) and answer.strip() else []
        if answer is not None and not answers:
            issues.append("INVALID_QA_LABEL")
        content_available = bool(corpus)
        source_articles = native
        if spec["format"] == "alqac_2022":
            raw_refs = row.get("relevant_articles", [])
            if not isinstance(raw_refs, list):
                issues.append("INVALID_RETRIEVAL_LABEL")
                raw_refs = []
            for ref in raw_refs:
                if (
                    not isinstance(ref, dict)
                    or not isinstance(ref.get("law_id"), str)
                    or not isinstance(ref.get("article_id"), (str, int))
                    or isinstance(ref.get("article_id"), bool)
                    or not str(ref.get("article_id", "")).strip()
                    or not ref.get("law_id")
                ):
                    issues.append("INVALID_RETRIEVAL_LABEL")
                    continue
                instruments.add(ref["law_id"])
                key = f"{ref['law_id']}::article:{ref['article_id']}"
                if key not in native:
                    issues.append("DANGLING_SOURCE_REFERENCE")
                refs.append(key)
        else:
            metadata = row.get("contexts", {})
            if not isinstance(metadata, dict):
                issues.append("INVALID_SOURCE_CONTEXT")
                metadata = {}
            source_articles = {}
            conflicting_articles = set()
            content_available = bool(metadata)
            for context in metadata.values():
                if not isinstance(context, dict):
                    issues.append("INVALID_SOURCE_CONTEXT")
                    content_available = False
                    continue
                instrument = context.get("Số hiệu:", "")
                if not isinstance(instrument, str) or not instrument.strip():
                    issues.append("INVALID_RETRIEVAL_LABEL")
                    instrument = ""
                instrument = instrument.strip().upper()
                instruments.add(instrument)
                name = context.get("content")
                if not isinstance(name, str) or not name:
                    issues.append("INVALID_SOURCE_CONTEXT")
                    content_available = False
                    continue
                context_ids.append(f"{source_id}:{revision}:{name}")
                body = contexts.get(name)
                if body is None:
                    content_available = False
                else:
                    for article in body:
                        key = article["article_key"]
                        previous = source_articles.get(key)
                        if previous and previous["text_sha256"] != article["text_sha256"]:
                            conflicting_articles.add(key)
                        source_articles[key] = article
                article = context.get("điều")
                if article is not None and article != "":
                    if (
                        instrument
                        and isinstance(article, str)
                        and re.fullmatch(r"\d+[a-zđ]?", article.strip(), re.IGNORECASE)
                    ):
                        refs.append(f"{instrument}::article:{article.strip().casefold()}")
                    else:
                        issues.append("INVALID_RETRIEVAL_LABEL")
            for key in conflicting_articles:
                source_articles.pop(key)
            if conflicting_articles & set(refs):
                issues.append("CONFLICTING_SOURCE_CONTENT")
        refs = sorted(set(refs))
        records.append(
            {
                "record_id": "q:"
                + digest(canonical([source_id, revision, split, str(source_record_id)]))[:24],
                "source_id": source_id,
                "source_record_id": str(source_record_id),
                "revision": revision,
                "original_split": split,
                "source_locator": locator,
                "question": question,
                "references": answers,
                "article_keys": refs,
                "source_references": [
                    {
                        "key": f"{source_id}:{digest(canonical([context_ids, key]))[:24]}",
                        "article_key": key,
                        "text_sha256": source_articles.get(key, {}).get("text_sha256"),
                    }
                    for key in refs
                ],
                "instrument_ids": sorted(instruments - {""}),
                "context_ids": sorted(context_ids),
                "content_available": content_available,
                "corpus_binding_ids": context_ids or [f"{source_id}:{revision}:CORPUS"],
                "label_issues": sorted(set(issues)),
                "source": {**question_source, "record_locator": locator},
            }
        )
    return {
        "records": records,
        "corpus": corpus,
        "inputs": inputs,
        "corpora": corpora,
        "context_errors": context_errors,
    }
