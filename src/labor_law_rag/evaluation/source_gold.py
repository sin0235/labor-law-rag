"""Khóa assertion theo vấn đề từ văn bản gốc, độc lập output và gate B0/C1."""

from __future__ import annotations

import argparse
import importlib.metadata
import platform
import re
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

from labor_law_rag.indexing.metadata import normalize_reference_key
from labor_law_rag.parsing.source_text import visible_html_text
from labor_law_rag.parsing.structure import _HtmlElements, _replacement_continuation_indexes

from .cohort_sources import canonical, checked_bytes, digest, strict_json
from .source_binding import _safe
from .source_docx import DOCX_SOURCE_FORMAT, check_docx_span, load_docx_source
from .source_evidence import _dates
from .source_pdf import PDF_SOURCE_FORMATS, check_pdf_span, load_pdf_source
from .source_runtime import load_source_queries


def _dependencies():
    package = Path(__file__).resolve().parents[1]
    return {
        name: digest((package / name).read_bytes())
        for name in (
            "evaluation/cohort_sources.py",
            "evaluation/source_binding.py",
            "evaluation/source_evidence.py",
            "evaluation/source_runtime.py",
            "evaluation/source_pdf.py",
            "evaluation/source_docx.py",
            "indexing/metadata.py",
            "parsing/source_text.py",
            "parsing/structure.py",
        )
    }


def _counts(clauses, labels):
    issues = [issue for label in labels for issue in label["issues"]]
    return {
        "queries": len(labels),
        "issues": len(issues),
        "clauses": len(clauses),
        "temporal_assertions": sum(len(i["temporal_applicability_gold"]) for i in issues),
        "evidence_sets": sum(len(i["alternative_evidence_sets"]) for i in issues),
        "missing_fact_issues": sum(
            any(f["state"] == "MISSING" for f in i["fact_requirements"]) for i in issues
        ),
    }


def _exclusions(clauses, labels):
    rows = []
    for label in labels:
        ids = set()
        for issue in label["issues"]:
            ids.update(
                item["clause_id"]
                for branch in issue["alternative_evidence_sets"]
                for item in branch
            )
            for fact in issue["fact_requirements"]:
                ids.update(fact["basis"])
                for branch in fact.get("branches", []):
                    ids.update(branch["basis"])
            for check in issue["temporal_applicability_gold"]:
                ids.update(check["basis"])
                ids.add(check["candidate_clause_id"])
        rows.append(
            {
                "query_id": label["query_id"],
                "family_id": label["family_id"],
                "case_checksum": label["case_checksum"],
                "article_keys": sorted(
                    {clauses[key]["article_key"] for key in ids if clauses[key]["article_key"]}
                ),
                "context_ids": sorted({clauses[key]["source"]["source_url"] for key in ids}),
                "role": "PROTECTED_SOURCE_EVALUATION",
            }
        )
    return b"".join(canonical(row) for row in rows)


def _span(text, quote):
    if not isinstance(quote, str) or not quote.strip() or text.count(quote) != 1:
        raise ValueError("Span không có hoặc không duy nhất trong nguồn/input")
    start = text.index(quote)
    return {
        "start": start,
        "end": start + len(quote),
        "text": quote,
        "text_sha256": digest(quote.encode()),
    }


def _ids(values, clauses):
    if (
        not isinstance(values, list)
        or not values
        or any(not isinstance(v, str) or v not in clauses for v in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError("Danh sách căn cứ rỗng, trùng hoặc chưa grounding")


def _time_anchor(check, question):
    required = {
        "candidate_clause_id",
        "role",
        "expected",
        "basis",
        "rationale",
        "question_date_text",
    }
    if (
        not required <= set(check)
        or set(check) - required - {"legal_date", "legal_interval", "decision_scope"}
        or check.get("decision_scope", "CASE_APPLICABILITY")
        not in {"CASE_APPLICABILITY", "TEMPORAL_VALIDITY"}
        or ("legal_date" in check) == ("legal_interval" in check)
    ):
        raise ValueError("Nhãn temporal sai schema hoặc có nhiều mốc thời gian")
    text = check["question_date_text"]
    _span(question, text)
    if "legal_date" in check:
        if [d["date"] for d in _dates(text)] != [check["legal_date"]]:
            raise ValueError("Ngày pháp lý không khớp ngày được trích từ question")
        return
    match = re.fullmatch(r"tháng\s+(\d{1,2})(?:/|\s+năm\s+)((?:19|20)\d{2})", text, re.IGNORECASE)
    year_match = re.fullmatch(r"năm\s+((?:19|20)\d{2})", text, re.IGNORECASE)
    years_match = re.fullmatch(
        r"từ\s+năm\s+((?:19|20)\d{2})\s+đến\s+(?:hết\s+)?năm\s+((?:19|20)\d{2})",
        text,
        re.IGNORECASE,
    )
    try:
        if match:
            month, year = map(int, match.groups())
            start, end = date(year, month, 1), date(year + (month == 12), month % 12 + 1, 1)
        elif year_match or years_match:
            matched_years = year_match or years_match
            assert matched_years is not None
            years = list(map(int, matched_years.groups()))
            if years[-1] < years[0]:
                raise ValueError("Khoảng năm đảo chiều")
            start, end = date(years[0], 1, 1), date(years[-1] + 1, 1, 1)
        else:
            raise ValueError("Không có mốc tháng hoặc năm đã khai báo rõ")
    except ValueError as error:
        raise ValueError("Mốc tháng/năm không hợp lệ hoặc chưa đủ độ chính xác") from error
    expected = {"start": start.isoformat(), "end": end.isoformat()}
    if check["legal_interval"] != expected:
        raise ValueError("Khoảng thời gian phải giữ trọn tháng/năm đã nêu, cận cuối không bao gồm")


def _derive(dataset, pack, project_root):
    manifest, queries = load_source_queries(dataset)
    if (
        set(pack)
        != {"schema_version", "namespace", "source_manifest_sha256", "sources", "clauses", "cases"}
        or pack["schema_version"] != 2
        or pack["namespace"] != "expand"
        or pack["source_manifest_sha256"] != digest((dataset / "manifest.json").read_bytes())
    ):
        raise ValueError("Assertion pack khác schema hoặc cohort đã khóa")
    raw = _safe(dataset / "labels.jsonl").read_bytes()
    if digest(raw) != manifest["files_sha256"]["labels.jsonl"]:
        raise ValueError("Label nguồn sai checksum")
    parents = [strict_json(line) for line in raw.splitlines()]
    questions = {q["query_id"]: q["question"] for q in queries}
    parent_labels = {r["query_id"]: r for r in parents}
    if len(parents) != len(parent_labels) or set(parent_labels) != set(questions):
        raise ValueError("Label nguồn trùng hoặc khác input")
    if not isinstance(pack["sources"], dict) or not pack["sources"]:
        raise ValueError("Thiếu văn bản gốc")
    sources = {}
    for key, spec in pack["sources"].items():
        if spec.get("source_format") == DOCX_SOURCE_FORMAT:
            sources[key] = load_docx_source(spec, project_root)
            continue
        if spec.get("source_format") in PDF_SOURCE_FORMATS:
            sources[key] = load_pdf_source(spec, project_root)
            continue
        if spec.get("locator") != "$.data.documentContent.content":
            raise ValueError("Chỉ nhận text gốc VBPL tại locator đã kiểm")
        raw, source = checked_bytes(spec, project_root)
        payload = strict_json(raw)
        data = payload.get("data", {})
        html = (data.get("documentContent") or {}).get("content")
        if (
            payload.get("success") is not True
            or not isinstance(html, str)
            or not isinstance(data.get("docNum"), str)
            or not data.get("docNum")
        ):
            raise ValueError("Văn bản gốc thiếu identity hoặc full text")
        text = visible_html_text(html)
        headings = []
        structure = _HtmlElements()
        structure.feed(html)
        structure.close()
        continuation_indexes = _replacement_continuation_indexes(structure.elements)
        replacement_texts = {
            element["text"]
            for element in structure.elements
            if element["index"] in continuation_indexes
        }
        for node in BeautifulSoup(html, "html.parser").find_all(["p", "h1", "h2", "h3"]):
            value = visible_html_text(str(node))
            if value in replacement_texts:
                continue
            match = re.match(r"Điều\s+(\d+[a-zđ]?)\.(?:\s+|$)", value, re.IGNORECASE)
            if match:
                headings.append((match[1].casefold(), _span(text, value)["start"]))
        if not text:
            raise ValueError("Văn bản gốc không có text")
        sources[key] = {
            "text": text,
            "headings": headings,
            "source": source,
            "number": normalize_reference_key(data["docNum"]).upper(),
        }
    clauses = {}
    if not isinstance(pack["clauses"], dict) or not pack["clauses"]:
        raise ValueError("Thiếu căn cứ có span")
    for key, row in pack["clauses"].items():
        if set(row) != {"source_id", "article_key", "text"} or row["source_id"] not in sources:
            raise ValueError("Căn cứ chưa có nguồn gốc hoặc sai schema")
        source = sources[row["source_id"]]
        span = _span(source["text"], row["text"])
        is_pdf = source["source"].get("source_format") in PDF_SOURCE_FORMATS
        if is_pdf:
            check_pdf_span(source, span["start"], span["end"])
        if source["source"].get("source_format") == DOCX_SOURCE_FORMAT:
            check_docx_span(source, span["start"], span["end"])
        if row["article_key"] is None:
            if source["headings"] and not (is_pdf and span["end"] <= source["header_end"]):
                raise ValueError("Căn cứ của văn bản có Điều phải giữ binding Điều")
        else:
            if not isinstance(row["article_key"], str):
                raise ValueError("Binding Điều phải là chuỗi hoặc null cho văn bản không có Điều")
            match = re.fullmatch(r"(.+)::article:(\d+[a-zđ]?)", row["article_key"])
            if not match or normalize_reference_key(match[1]).upper() != source["number"]:
                raise ValueError("Căn cứ khác identity văn bản gốc")
            intervals = [
                (
                    start,
                    source["headings"][i + 1][1]
                    if i + 1 < len(source["headings"])
                    else source.get("body_end", len(source["text"])),
                )
                for i, (article, start) in enumerate(source["headings"])
                if article == match[2]
            ]
            if sum(start <= span["start"] < span["end"] <= end for start, end in intervals) != 1:
                raise ValueError("Span căn cứ không nằm trong Điều đã khai báo")
        clauses[key] = {
            **row,
            "document_number": source["number"],
            "source_span": span,
            "source": source["source"],
            "source_text_sha256": digest(source["text"].encode()),
        }
    labels, seen = [], set()
    if not isinstance(pack["cases"], list) or not pack["cases"]:
        raise ValueError("Pack không có câu hỏi thật")
    for case in pack["cases"]:
        if set(case) != {"query_id", "case_checksum", "issue_coverage", "issues"} or case[
            "issue_coverage"
        ] not in {"COMPLETE", "PARTIAL"}:
            raise ValueError("Ca gold ngoài schema")
        query_id = case["query_id"]
        if query_id in seen or query_id not in questions:
            raise ValueError("Ca gold trùng hoặc ngoài cohort")
        seen.add(query_id)
        parent = parent_labels[query_id]
        if case["case_checksum"] != parent["case_checksum"]:
            raise ValueError("Ca gold khác case checksum nguồn")
        if not isinstance(case["issues"], list) or not case["issues"]:
            raise ValueError("Ca gold không có issue")
        issues, issue_ids = [], set()
        for issue in case["issues"]:
            if (
                set(issue)
                != {
                    "issue_id",
                    "question_text",
                    "intent",
                    "evidence_scope",
                    "alternative_evidence_sets",
                    "fact_requirements",
                    "temporal_applicability_gold",
                }
                or not isinstance(issue["issue_id"], str)
                or not issue["issue_id"].strip()
                or issue["issue_id"] in issue_ids
                or issue["intent"] not in {"RULE_LOOKUP", "CASE_APPLICATION"}
                or issue["evidence_scope"] not in {"RULE_EXPLANATION", "CASE_CONCLUSION"}
            ):
                raise ValueError("Issue gold sai schema hoặc trùng ID")
            issue_ids.add(issue["issue_id"])
            bound = {**issue, "question_span": _span(questions[query_id], issue["question_text"])}
            alternatives = issue["alternative_evidence_sets"]
            if not isinstance(alternatives, list) or not alternatives:
                raise ValueError("Issue chưa có tập căn cứ đã xác lập")
            for alternative in alternatives:
                if not isinstance(alternative, list) or any(
                    not isinstance(item, dict)
                    or set(item) != {"clause_id", "role"}
                    or item["role"]
                    not in {
                        "DIRECT_RULE",
                        "HISTORICAL_BACKGROUND",
                        "TRANSITION",
                        "EXCEPTION",
                        "GUIDANCE",
                        "DEFINITION_SCOPE",
                        "CONDITION_EXCEPTION",
                        "DETAIL_GUIDANCE",
                        "PROCEDURE_BENEFIT",
                    }
                    for item in alternative
                ):
                    raise ValueError("Yêu cầu bằng chứng thiếu role hoặc sai schema")
                _ids([item["clause_id"] for item in alternative], clauses)
            facts = issue["fact_requirements"]
            if not isinstance(facts, list):
                raise TypeError("Yêu cầu facts phải là list")
            for fact in facts:
                if (
                    not isinstance(fact.get("field"), str)
                    or not fact["field"].strip()
                    or fact.get("state") not in {"PRESENT", "MISSING", "UNKNOWN", "NOT_REQUIRED"}
                    or not isinstance(fact.get("rationale"), str)
                    or not fact["rationale"].strip()
                ):
                    raise ValueError("Yêu cầu facts thiếu trạng thái hoặc lý do")
                _ids(fact.get("basis"), clauses)
                if fact["state"] == "PRESENT":
                    _span(questions[query_id], fact.get("question_text"))
                if fact["state"] == "NOT_REQUIRED" and issue["intent"] != "RULE_LOOKUP":
                    raise ValueError("Không miễn facts áp dụng vụ việc bằng nhãn rule lookup")
                if fact["state"] == "MISSING":
                    branches = fact.get("branches")
                    if (
                        not isinstance(branches, list)
                        or len(branches) < 2
                        or any(
                            not isinstance(b.get("value"), str)
                            or not b["value"].strip()
                            or not isinstance(b.get("outcome"), str)
                            or not b["outcome"].strip()
                            for b in branches
                        )
                        or len({b["value"] for b in branches}) < 2
                        or len({b["outcome"] for b in branches}) < 2
                    ):
                        raise ValueError(
                            "Thiếu facts chưa có hai nhánh kết quả khác nhau để đối chứng"
                        )
                    for branch in branches:
                        _ids(branch.get("basis"), clauses)
            times = issue["temporal_applicability_gold"]
            if not isinstance(times, list):
                raise TypeError("Nhãn temporal phải là list")
            for check in times:
                if (
                    not isinstance(check, dict)
                    or check.get("candidate_clause_id") not in clauses
                    or check.get("expected") not in {"TRUE", "FALSE", "UNKNOWN"}
                    or check.get("role")
                    not in {"DIRECT_RULE", "HISTORICAL_BACKGROUND", "TRANSITION"}
                    or not isinstance(check.get("rationale"), str)
                    or not check["rationale"].strip()
                ):
                    raise ValueError("Nhãn temporal thiếu candidate, role hoặc căn cứ quyết định")
                _ids(check.get("basis"), clauses)
                _time_anchor(check, questions[query_id])
                if (
                    check["expected"] == "TRUE"
                    and check.get("decision_scope", "CASE_APPLICABILITY") == "CASE_APPLICABILITY"
                    and issue["intent"] == "CASE_APPLICATION"
                    and any(f["state"] in {"MISSING", "UNKNOWN"} for f in facts)
                ):
                    raise ValueError("Không nâng facts chưa rõ thành applicability TRUE")
            issues.append(bound)
        labels.append(
            {
                "query_id": query_id,
                "case_checksum": case["case_checksum"],
                "issue_coverage": case["issue_coverage"],
                "family_id": parent["family_id"],
                "evaluation_role": parent["evaluation_role"],
                "label_origin": "SOURCE_GROUNDED_ANNOTATION",
                "issues": issues,
            }
        )
    return clauses, labels


def build_source_gold(
    dataset_dir: Path, pack_path: Path, project_root: Path, output_dir: Path
) -> dict:
    """Kiểm grounding trước freeze; assertion chưa phải chứng nhận suy luận pháp lý."""
    dataset, output = _safe(dataset_dir), _safe(output_dir)
    raw = _safe(pack_path).read_bytes()
    pack = strict_json(raw)
    clauses, labels = _derive(dataset, pack, project_root)
    output.mkdir(parents=True, exist_ok=False)
    payloads = {
        "assertions.json": raw,
        "clauses.json": canonical(clauses),
        "labels.jsonl": b"".join(canonical(label) for label in labels),
        "train_exclusions.jsonl": _exclusions(clauses, labels),
    }
    for name, content in payloads.items():
        with (output / name).open("xb") as stream:
            stream.write(content)
    manifest = {
        "schema_version": 2,
        "namespace": "expand",
        "artifact_kind": "SOURCE_GROUNDED_GOLD_SUPPLEMENT",
        "status": "PRIMARY_SOURCE_SPANS_GROUNDED",
        "source_dataset": str(dataset),
        "source_manifest_sha256": pack["source_manifest_sha256"],
        "files_sha256": {name: digest(content) for name, content in payloads.items()},
        "code_sha256": digest(Path(__file__).read_bytes()),
        "dependency_code_sha256": _dependencies(),
        "runtime_versions": {
            "python": platform.python_version(),
            "beautifulsoup4": importlib.metadata.version("beautifulsoup4"),
        },
        "counts": _counts(clauses, labels),
        "expected_value_validation": "ASSERTIONS_LOCKED_NOT_AUTOMATIC_SEMANTIC_CERTIFICATION",
        "evaluation_role": "DEVELOPMENT_GOLD_SEED_PENDING_EXTENDED_FAMILY_AUDIT",
        "manual_review_required": False,
        "normative_gold_certified": False,
        "inference_executed": False,
        "comprehensive_evaluation_ready": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    with (output / "manifest.json").open("xb") as stream:
        stream.write(canonical(manifest))
    return manifest


def verify_source_gold(output_dir: Path, dataset_dir: Path, project_root: Path) -> dict:
    """Tái grounding từ raw gốc và input đã khóa, không đọc output B0/C1."""
    output = _safe(output_dir)
    manifest = strict_json(_safe(output / "manifest.json").read_bytes())
    if (
        manifest.get("namespace") != "expand"
        or manifest.get("artifact_kind") != "SOURCE_GROUNDED_GOLD_SUPPLEMENT"
        or manifest.get("schema_version") != 2
        or set(manifest.get("files_sha256", {}))
        != {"assertions.json", "clauses.json", "labels.jsonl", "train_exclusions.jsonl"}
        or manifest.get("code_sha256") != digest(Path(__file__).read_bytes())
        or manifest.get("dependency_code_sha256") != _dependencies()
    ):
        raise ValueError("Manifest gold khác schema hoặc code đóng băng")
    payloads = {}
    for name, expected in manifest["files_sha256"].items():
        raw = _safe(output / name).read_bytes()
        if digest(raw) != expected:
            raise ValueError("Gold payload sai checksum")
        payloads[name] = raw
    clauses, labels = _derive(
        _safe(dataset_dir), strict_json(payloads["assertions.json"]), project_root
    )
    if (
        canonical(clauses) != payloads["clauses.json"]
        or b"".join(canonical(row) for row in labels) != payloads["labels.jsonl"]
        or _exclusions(clauses, labels) != payloads["train_exclusions.jsonl"]
        or manifest.get("counts") != _counts(clauses, labels)
        or manifest.get("status") != "PRIMARY_SOURCE_SPANS_GROUNDED"
        or manifest.get("manual_review_required") is not False
        or manifest.get("normative_gold_certified") is not False
        or manifest.get("inference_executed") is not False
        or manifest.get("comprehensive_evaluation_ready") is not False
        or manifest["source_manifest_sha256"]
        != digest((_safe(dataset_dir) / "manifest.json").read_bytes())
    ):
        raise ValueError("Gold không tái tạo được từ input đã khóa")
    return {
        "valid": True,
        "queries": len(labels),
        "clauses": len(clauses),
        "manual_review_required": False,
        "semantic_certification": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--pack", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    if args.action == "build":
        if args.pack is None:
            parser.error("build cần --pack")
        result = build_source_gold(args.dataset, args.pack, args.project_root, args.output_dir)
    else:
        result = verify_source_gold(args.output_dir, args.dataset, args.project_root)
    print(canonical(result).decode().strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
