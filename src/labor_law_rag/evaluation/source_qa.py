"""Tách câu hỏi thật và đáp án nguồn; chưa tạo nhãn áp dụng pháp luật."""

from __future__ import annotations

import gzip
import re
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from .cohort_sources import canonical, checked_bytes, digest, normalized, strict_json


def _one(soup, selector):
    nodes = soup.select(selector)
    if len(nodes) != 1:
        raise ValueError(f"Ranh giới nguồn không duy nhất: {selector}")
    return nodes[0]


def extract_official_qa(raw: bytes, source_url: str) -> dict:
    """Chỉ nhận hai layout đã kiểm; ranh giới trả lời phải xác định duy nhất."""
    decoded = gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw
    soup = BeautifulSoup(decoded.decode("utf-8", errors="strict"), "html.parser")
    for node in soup.select("script, style"):
        node.decompose()
    host = urlsplit(source_url).hostname
    non_answer_blocks = []
    if host == "chinhsachonline.chinhphu.vn":
        question = _one(soup, ".detail__cquestion").get_text(" ", strip=True)
        answer = _one(soup, ".detail__reply").get_text(" ", strip=True)
        question_locator, answer_locator = ".detail__cquestion", ".detail__reply"
    elif host == "baochinhphu.vn":
        sapo = _one(soup, ".detail-sapo").get_text(" ", strip=True)
        body = _one(soup, ".detail-content")
        divs = list(enumerate(body.find_all("div", recursive=False), 1))
        for related in body.select(':scope > div[type="RelatedNewsBox"]'):
            related.decompose()
        footers = {
            normalized("Chinhphu.vn"),
            normalized(
                "* Thông tin chuyên mục có giá trị tham khảo với người đọc, "
                "không dùng làm tài liệu trong tố tụng pháp luật."
            ),
        }
        for ordinal, block in reversed(divs):
            if block.parent is None:
                continue
            text = block.get_text(" ", strip=True)
            if normalized(text) not in footers or any(
                sibling.get_text(" ", strip=True)
                if isinstance(sibling, Tag)
                else str(sibling).strip()
                for sibling in block.next_siblings
            ):
                continue
            non_answer_blocks.insert(
                0,
                {
                    "locator": f".detail-content > div:nth-of-type({ordinal})",
                    "text": text,
                    "reason_code": "PUBLISHER_FOOTER",
                    "text_sha256": digest(text.encode()),
                },
            )
            block.decompose()
        paragraphs = body.find_all("p", recursive=False)
        if normalized(body.get_text(" ", strip=True)) != normalized(
            " ".join(p.get_text(" ", strip=True) for p in paragraphs)
        ):
            raise ValueError("Layout có nội dung ngoài các đoạn đã kiểm")
        boundaries = [
            i
            for i, p in enumerate(paragraphs)
            if p.get_text(" ", strip=True).startswith("Về vấn đề này,")
        ]
        if len(boundaries) != 1:
            raise ValueError("Không xác định duy nhất đoạn bắt đầu trả lời")
        boundary = boundaries[0]
        question = "\n".join([sapo] + [p.get_text(" ", strip=True) for p in paragraphs[:boundary]])
        answer = "\n".join(p.get_text(" ", strip=True) for p in paragraphs[boundary:])
        question_locator = f".detail-sapo; .detail-content > p[0:{boundary}]"
        answer_locator = f".detail-content > p[{boundary}:]"
    else:
        raise ValueError("Host QA chưa có adapter đã kiểm")
    if not question.strip() or not answer.strip() or question == answer:
        raise ValueError("Ranh giới question/answer rỗng hoặc trùng")
    result: dict[str, object] = {
        "question": question,
        "reference_answer": answer,
        "question_locator": question_locator,
        "answer_locator": answer_locator,
        "decoded_html_sha256": digest(decoded),
    }
    if non_answer_blocks:
        result["non_answer_blocks"] = non_answer_blocks
    return result


def load_official_cases(catalog_path: Path, project_root: Path) -> list[dict]:
    """Kiểm bytes và tách input từ catalog; không đòi phiếu review thủ công."""
    catalog = strict_json(Path(catalog_path).read_bytes())
    if catalog.get("namespace") != "expand" or not isinstance(catalog.get("records"), list):
        raise ValueError("Catalog QA không thuộc expand hoặc thiếu records")
    cases, seen = [], set()
    for entry in catalog["records"]:
        query_id = entry["source_id"]
        if not isinstance(query_id, str) or not query_id or query_id in seen:
            raise ValueError("ID nguồn QA thiếu hoặc trùng")
        seen.add(query_id)
        artifact = entry["raw_artifact"]
        descriptor = {
            **artifact,
            "source_url": entry["source_url"],
            "checked_at": entry["checked_at"],
            "revision": artifact["sha256"],
        }
        raw, source = checked_bytes(descriptor, Path(project_root))
        extracted = extract_official_qa(raw, entry["source_url"])
        if extracted["decoded_html_sha256"] != entry["decoded_html_sha256"]:
            raise ValueError("HTML giải nén khác checksum catalog")
        case = {
            "query_id": query_id,
            "task_mode": "NORMATIVE_QA",
            **extracted,
            "source": source,
            "publication_text": entry.get("publication_text"),
            "publication_is_legal_as_of": False,
            "research_features": entry.get("observed_research_features", []),
            "family_id": query_id,
            "family_status": "CONSULTATION_ONLY_PENDING_EXPOSURE_AUDIT",
            "label_origin": "AUTO_SOURCE_DERIVED",
        }
        case["case_checksum"] = digest(canonical(case))
        cases.append(case)
    if not cases and not catalog.get("question_sources"):
        raise ValueError("Catalog QA không có câu hỏi")
    return cases


def extract_dataset_qa(row: dict) -> dict:
    """Kế thừa QA/metadata VLE; không khôi phục hoặc bịa body của context bị thiếu."""
    row = row if isinstance(row, dict) else {}
    issues = []
    question, answer = row.get("question"), row.get("answer")
    if not isinstance(question, str) or not question.strip():
        issues.append("INVALID_QUESTION")
        question = ""
    if not isinstance(answer, str) or not answer.strip():
        issues.append("INVALID_QA_REFERENCE")
        answer = ""
    contexts = row.get("contexts", {})
    if not isinstance(contexts, dict) or any(not isinstance(c, dict) for c in contexts.values()):
        issues.append("INVALID_SOURCE_CONTEXT_METADATA")
        contexts = {}
    instruments, references, context_ids = set(), set(), set()
    for context in contexts.values():
        number = context.get("Số hiệu:")
        if isinstance(number, str) and re.fullmatch(
            r"\d{1,3}/(?:19|20)\d{2}/[A-ZĐ][A-ZĐ0-9]*(?:-[A-ZĐ][A-ZĐ0-9]*)*",
            number.strip(),
            re.IGNORECASE,
        ):
            number = number.strip().upper()
            instruments.add(number)
            article = context.get("điều")
            if isinstance(article, str) and re.fullmatch(
                r"\d+[a-zđ]?", article.strip(), re.IGNORECASE
            ):
                references.add(number + "::article:" + article.strip().casefold())
            elif article not in (None, ""):
                issues.append("INVALID_SOURCE_ARTICLE_METADATA")
        else:
            issues.append("UNRESOLVED_SOURCE_INSTRUMENT")
        if isinstance(context.get("content"), str) and context["content"]:
            context_ids.add(context["content"])
    return {
        "question": question,
        "reference_answer": answer,
        "question_locator": "/question",
        "answer_locator": "/answer",
        "source_instrument_ids": sorted(instruments),
        "provided_article_keys": sorted(references),
        "native_context_filenames": sorted(context_ids),
        "metadata_issues": sorted(set(issues)),
        "native_content_equivalence": "NOT_ESTABLISHED",
    }


def load_source_cases(catalog_path: Path, project_root: Path) -> list[dict]:
    """Hai nguồn có setting corpus TLCN riêng; context native thiếu vẫn được khai báo."""
    cases = load_official_cases(catalog_path, project_root)
    catalog = strict_json(Path(catalog_path).read_bytes())
    for spec in catalog.get("question_sources", []):
        if spec.get("format") != "vilegalexperts":
            raise ValueError("Nguồn câu hỏi bổ sung chưa có adapter")
        raw, source = checked_bytes(spec["questions"], Path(project_root), spec["revision"])
        payload = strict_json(raw)
        if not isinstance(payload, dict):
            raise TypeError("VLE phải là object có ID nguồn")
        for record_id, row in payload.items():
            extracted = extract_dataset_qa(row)
            source_record_id = f"{spec['source_id']}:{spec['revision']}:{record_id}"
            case = {
                "query_id": "source-qa:" + digest(source_record_id.encode())[:24],
                "task_mode": "NORMATIVE_QA",
                **extracted,
                "source": {
                    **source,
                    "record_locator": "#/" + record_id.replace("~", "~0").replace("/", "~1"),
                },
                "source_record_id": record_id,
                "source_format": "vilegalexperts",
                "source_context_ids": [
                    f"{spec['source_id']}:{spec['revision']}:{v}"
                    for v in extracted["native_context_filenames"]
                ],
                "publication_text": None,
                "publication_is_legal_as_of": False,
                "research_features": [],
                "family_id": source_record_id,
                "family_status": "SOURCE_CONTEXT_GROUPING_REQUIRED",
                "label_origin": "SOURCE_QA_AND_METADATA_INHERITED",
            }
            case["case_checksum"] = digest(canonical(case))
            cases.append(case)
    if not cases or len({r["query_id"] for r in cases}) != len(cases):
        raise ValueError("Pool nguồn rỗng hoặc trùng ID")
    return cases
