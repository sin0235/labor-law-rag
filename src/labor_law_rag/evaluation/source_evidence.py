"""Tạo nhãn tự động từ QA thật; giữ riêng concordance nguồn và kết luận pháp lý."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path

from .cohort import _groups, _inventory, _scope
from .cohort_sources import canonical, checked_bytes, digest, normalized, strict_json
from .source_qa import extract_dataset_qa, extract_official_qa, load_source_cases

PROTOCOL = Path(__file__).resolve().parents[3] / (
    "docs/reports/expand/temporal_evidence_gold_protocol_2026-10-17.md"
)
_DATES = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/((?:19|20)\d{2})(?!\d)")
_DOCUMENTS = re.compile(
    r"\d{1,3}/(?:19|20)\d{2}/[A-ZĐ][A-ZĐ0-9]*(?:-[A-ZĐ][A-ZĐ0-9]*)*"
    r"|(?:Bộ\s+luật\s+lao\s+động|Luật\s+(?:bảo\s+hiểm\s+xã\s+hội|BHXH|việc\s+làm|"
    r"ban\s+hành\s+văn\s+bản\s+quy\s+phạm\s+pháp\s+luật))\s+(?:năm\s+)?(?:19|20)\d{2}",
    re.IGNORECASE,
)
_ARTICLES = re.compile(r"\bĐiều\s+(\d+[a-zđ]?(?:\s*(?:,|và)\s*\d+[a-zđ]?)*)(?!\w)", re.IGNORECASE)
_QUOTES = re.compile(r'“([^”]+)”|"([^"\n]+)"')
_TASKS = ("QA", "SOURCE_CITATIONS", "SOURCE_QUOTES", "SOURCE_TIME_LINK", "SOURCE_JOINT_BASIS")
_SOURCE_DERIVED = {
    "instrument_ids",
    "scope_status",
    "disposition",
    "rule_ids",
    "scope_evidence",
    "topic",
    "split_family_id",
    "alias_of",
    "reason_codes",
    "protection_article_keys",
    "evaluation_role",
}


def _mentions(pattern, text):
    return [{"start": m.start(), "end": m.end(), "text": m.group()} for m in pattern.finditer(text)]


def _dates(text):
    rows = []
    for match in _DATES.finditer(text):
        day, month, year = map(int, match.groups())
        try:
            value = date(year, month, day).isoformat()
        except ValueError:
            continue
        rows.append(
            {
                "start": match.start(),
                "end": match.end(),
                "text": match.group(),
                "date": value,
                "field": "question",
            }
        )
    return rows


def _instrument(mention, documents):
    if re.fullmatch(
        r"\d{1,3}/(?:19|20)\d{2}/[A-ZĐ][A-ZĐ0-9]*(?:-[A-ZĐ][A-ZĐ0-9]*)*", mention, re.IGNORECASE
    ):
        return mention.upper(), "EXPLICIT_NUMBER"
    match = re.fullmatch(r"(.+?)\s+(?:năm\s+)?((?:19|20)\d{2})", mention, re.IGNORECASE)
    if not match:
        return None, "UNRESOLVED"
    name, year = normalized(match[1]), match[2]
    if name == "luật bhxh":
        name = "luật bảo hiểm xã hội"
    numbers = {
        row["number_normalized"].upper()
        for row in documents
        if normalized(row.get("title", "")).startswith(name + " ")
        and len(row.get("number_normalized", "").split("/")) == 3
        and row["number_normalized"].split("/")[1] == year
    }
    if len(numbers) == 1:
        return next(iter(numbers)), "UNIQUE_SOURCE_CATALOG_ALIAS"
    return None, "AMBIGUOUS_ALIAS" if numbers else "UNMAPPED_ALIAS"


def _information_signals(question: str, answer: str) -> list[dict]:
    """Đối chứng phát biểu thiếu thông tin; chưa đủ chứng cứ thì không tạo cảnh báo."""
    signals = []
    quotations = _mentions(_QUOTES, answer)
    topics = (
        "hợp đồng thử việc",
        "trợ cấp thôi việc",
        "trợ cấp thất nghiệp",
        "thời gian đóng bảo hiểm",
        "ngày chấm dứt",
        "loại hợp đồng",
        "thử việc",
        "bảo hiểm xã hội",
        "hợp đồng",
    )
    cues = re.compile(
        r"(?:không(?:\s+có)?|chưa(?:\s+có)?)\s+(?:đầy\s+đủ|đủ)\s+(?:thông\s+tin|dữ\s+kiện)",
        re.IGNORECASE,
    )
    for match in cues.finditer(answer):
        start = answer.rfind("\n", 0, match.start()) + 1
        end = answer.find("\n", match.end())
        end = len(answer) if end < 0 else end
        paragraph = answer[start:end]
        prefix = answer[start : match.start()]
        field = re.match(
            r"\s+(?:cần thiết\s+)?(?:về|đối với)\s+(.+?)(?=\s+(?:nên|do đó|vì vậy|để)\b|[,;.!?\n]|$)",
            answer[match.end() : end],
            re.IGNORECASE,
        )
        missing_field = field[1].strip() if field else None
        focus = missing_field or paragraph
        anchors = []
        for topic in topics:
            if topic in normalized(focus):
                anchors = _mentions(re.compile(re.escape(topic), re.IGNORECASE), question)
                if anchors:
                    break
        consequence = _mentions(
            re.compile(
                r"(?:không|chưa)\s+đủ\s+cơ\s+sở\s+(?:để\s+)?(?:trả lời|kết luận|xác định)",
                re.IGNORECASE,
            ),
            paragraph,
        )
        attribution = bool(
            re.search(
                r"câu hỏi|thông tin.{0,50}(?:ông|bà|bạn)|trường hợp.{0,30}(?:ông|bà|bạn)",
                paragraph,
                re.IGNORECASE,
            )
        )
        positive = []
        for resolved in re.finditer(
            r"(?:đã\s+cung cấp\s+|đã\s+|có\s+)(?:đầy\s+đủ|đủ)\s+(?:thông tin|dữ kiện|cơ sở)",
            paragraph,
            re.IGNORECASE,
        ):
            if not re.search(r"(?:không|chưa)\s*$", paragraph[: resolved.start()], re.IGNORECASE):
                positive.append(
                    {
                        "start": start + resolved.start(),
                        "end": start + resolved.end(),
                        "text": resolved.group(),
                    }
                )
        supplied = []
        if missing_field:
            supplied = _mentions(
                re.compile(re.escape(missing_field) + r"\s*:\s*[^.;!?\n]+", re.IGNORECASE), question
            )
        reason, assessment = "NO_CORROBORATING_CONSEQUENCE_OR_ISSUE", "UNCONFIRMED"
        if any(q["start"] <= match.start() < q["end"] for q in quotations):
            reason, assessment = "QUOTED_TEXT_NOT_CASE_FINDING", "EXCLUDED"
        elif re.search(r"không\s+(?:phải|đúng)(?:\s+là)?[^,;.!?]{0,60}$", prefix, re.IGNORECASE):
            reason, assessment = "NEGATED_MISSING_INFORMATION_ASSERTION", "EXCLUDED"
        elif re.match(r"\s*(?:nếu|giả sử|trong trường hợp)\b", prefix, re.IGNORECASE):
            reason, assessment = "HYPOTHETICAL_NOT_CASE_FINDING", "EXCLUDED"
        elif not attribution and re.search(r"\bcung\s+cấp\s*$", prefix, re.IGNORECASE):
            reason, assessment = "INFORMATION_DISCLOSURE_NOT_CASE_FINDING", "EXCLUDED"
        elif positive or supplied:
            reason, assessment = "COUNTEREVIDENCE_REQUIRES_RESOLUTION", "CONFLICT"
        elif consequence and attribution and anchors and missing_field:
            reason, assessment = (
                "SOURCE_ASSERTION_AND_CONSEQUENCE_FOR_QUESTION_TOPIC",
                "CORROBORATED_SOURCE_LIMITATION",
            )
        signals.append(
            {
                "start": match.start(),
                "end": match.end(),
                "text": match.group(),
                "signal": "CANDIDATE_MISSING_INFORMATION_MENTION",
                "assessment": assessment,
                "reason_code": reason,
                "missing_field": missing_field,
                "issue_binding": "QUESTION_TOPIC_ANCHORED" if anchors else "UNKNOWN",
                "question_topic_spans": anchors,
                "source_consequence_spans": [
                    {**span, "start": start + span["start"], "end": start + span["end"]}
                    for span in consequence
                ],
                "counterevidence": {
                    "source_resolution_spans": positive,
                    "question_supplied_field_spans": supplied,
                },
                "source_paragraph_span": {"start": start, "end": end, "text": paragraph},
                "warning_eligible": False,
                "expected_status_eligible": False,
            }
        )
    return signals


def _joint_source_bases(answer, article_mentions):
    """Chỉ nhận phát biểu nguồn yêu cầu đồng thời; không suy dependency từ mọi citation."""
    result = []
    pattern = re.compile(
        r"(?:thực hiện theo quy định tại|phải căn cứ đồng thời(?: vào)?)[^\n.!?]+", re.IGNORECASE
    )
    for match in pattern.finditer(answer):
        text = match.group()
        if not re.search(r"\bvà\b", text, re.IGNORECASE) or re.search(
            r"\bhoặc\b", text, re.IGNORECASE
        ):
            continue
        mentions = [m for m in article_mentions if match.start() <= m["start"] < match.end()]
        if len(mentions) < 2 or any(m["instrument_id"] is None for m in mentions):
            continue
        keys = sorted({f"{m['instrument_id']}::article:{m['article_id']}" for m in mentions})
        if len(keys) < 2:
            continue
        result.append(
            {
                "required_article_keys": keys,
                "source_span": {"start": match.start(), "end": match.end(), "text": text},
                "operator": "ALL_OF",
                "label_scope": "SOURCE_ASSERTED_JOINT_BASIS",
            }
        )
    return result


def derive_source_label(case: dict, documents: list[dict]) -> dict:
    """Nhãn QA kế thừa; citation/date/quote có span và trạng thái suy ra riêng."""
    answer, question = case["reference_answer"], case["question"]
    input_instruments = {
        _instrument(m.group(), documents)[0] for m in _DOCUMENTS.finditer(question)
    }
    document_mentions = _mentions(_DOCUMENTS, answer)
    for mention in document_mentions:
        mention["instrument_id"], mention["binding_status"] = _instrument(
            mention["text"], documents
        )
    article_mentions = []
    article_matches = list(_ARTICLES.finditer(answer))
    for i, match in enumerate(article_matches):
        # Chỉ nối citation nằm trước Điều kế tiếp hoặc cuối đoạn; không đoán luật từ đoạn xa.
        end = min(
            answer.find("\n", match.end()) if "\n" in answer[match.end() :] else len(answer),
            article_matches[i + 1].start() if i + 1 < len(article_matches) else len(answer),
            match.end() + 180,
        )
        following = [d for d in document_mentions if match.end() <= d["start"] < end]
        document = following[0] if following else None
        for article in re.finditer(r"\d+[a-zđ]?", match[1], re.IGNORECASE):
            start = match.start(1) + article.start()
            stop = match.start(1) + article.end()
            article_mentions.append(
                {
                    "start": start,
                    "end": stop,
                    "text": answer[start:stop],
                    "article_id": article.group().casefold(),
                    "instrument_id": document["instrument_id"] if document else None,
                    "binding_status": document["binding_status"]
                    if document
                    else "MISSING_EXPLICIT_INSTRUMENT",
                }
            )
    article_keys = sorted(
        {
            f"{m['instrument_id']}::article:{m['article_id']}"
            for m in article_mentions
            if m["instrument_id"] is not None
        }
    )
    inherited_keys = case.get("provided_article_keys", [])
    article_keys = sorted(set(article_keys) | set(inherited_keys))
    joint_bases = _joint_source_bases(answer, article_mentions)
    quotes = []
    for match in _QUOTES.finditer(answer):
        group = 1 if match[1] is not None else 2
        quote = match[group]
        if len(quote.split()) >= 5:
            quotes.append(
                {
                    "start": match.start(group),
                    "end": match.end(group),
                    "text": quote,
                    "field": "reference_answer",
                    "origin": "SOURCE_EXPLICIT_QUOTATION",
                }
            )
    dates = _dates(question)
    time_links = []
    for match in _DATES.finditer(answer):
        try:
            value = date(int(match[3]), int(match[2]), int(match[1])).isoformat()
        except ValueError:
            continue
        input_mentions = [d for d in dates if d["date"] == value]
        if not input_mentions:
            continue
        start = max(answer.rfind("\n", 0, match.start()), answer.rfind(". ", 0, match.start())) + 1
        boundaries = [
            p for p in (answer.find("\n", match.end()), answer.find(". ", match.end())) if p >= 0
        ]
        end = min(boundaries, default=len(answer))
        sentence = answer[start:end]
        instruments = sorted(
            {
                d["instrument_id"]
                for d in document_mentions
                if start <= d["start"] < end and d["instrument_id"] is not None
            }
        )
        if instruments and re.search(r"thời điểm|chấm dứt|thôi việc", sentence, re.IGNORECASE):
            time_links.append(
                {
                    "question_date_spans": input_mentions,
                    "answer_span": {"start": start, "end": end, "text": sentence},
                    "instrument_ids": instruments,
                    "label_scope": "SOURCE_DATE_INSTRUMENT_CONCORDANCE_NOT_APPLICABILITY",
                }
            )
    return {
        "query_id": case["query_id"],
        "case_checksum": case["case_checksum"],
        "family_id": case["family_id"],
        "question_instrument_ids": sorted(item for item in input_instruments if item is not None),
        "label_origin": "AUTO_SOURCE_DERIVED",
        "references": [answer],
        "source_article_keys": article_keys,
        "provided_article_keys": inherited_keys,
        "article_mentions": article_mentions,
        "document_mentions": document_mentions,
        "question_time_mentions": dates,
        "source_time_links": time_links,
        "source_quotes": quotes,
        "source_joint_bases": joint_bases,
        "source_status_signals": _information_signals(question, answer),
        "temporal_applicability_gold": None,
        "alternative_evidence_sets": None,
        "metric_membership": ["QA"]
        + (["SOURCE_CITATIONS"] if article_keys else [])
        + (["SOURCE_QUOTES"] if quotes else [])
        + (["SOURCE_TIME_LINK"] if time_links else [])
        + (["SOURCE_JOINT_BASIS"] if joint_bases else []),
    }


def _code_hashes():
    return {
        name: digest(Path(__file__).with_name(name).read_bytes())
        for name in ("source_evidence.py", "source_qa.py", "cohort_sources.py", "cohort.py")
    }


def _derive_source_records(cases, config, documents, inventory):
    records, by_id = [], {}
    for case in cases:
        label = derive_source_label(case, documents)
        record = {
            **case,
            "instrument_ids": case.get("source_instrument_ids", label["question_instrument_ids"]),
            "alias_of": None,
            "reason_codes": [],
            "protection_article_keys": label["source_article_keys"],
        }
        record["scope_status"] = _scope(record, config)
        record["disposition"] = (
            "SELECTED" if record["scope_status"] == "IN_SCOPE_BY_RULE" else "RETAINED_LEDGER"
        )
        if {"INVALID_QUESTION", "INVALID_QA_REFERENCE"} & set(case.get("metadata_issues", [])):
            record["disposition"] = "QUARANTINED_SOURCE_LABEL"
            record["reason_codes"].extend(case["metadata_issues"])
        records.append(record)
        by_id[case["query_id"]] = label
    grouping = [
        {
            "record_id": r["query_id"],
            "question": r["question"],
            "context_ids": r.get("source_context_ids") or [r["source"]["source_url"]],
            "article_keys": r["protection_article_keys"],
        }
        for r in records
    ]
    groups, _edges = _groups(grouping, inventory)
    exposed = {g["family_id"] for g in groups if g["exposed"]}
    families = {r["record_id"]: r["family_id"] for r in grouping}
    exact = defaultdict(list)
    for row in records:
        row["split_family_id"] = families[row["query_id"]]
        by_id[row["query_id"]]["family_id"] = row["split_family_id"]
        row["evaluation_role"] = (
            "DEVELOPMENT_EXPOSED"
            if row["split_family_id"] in exposed
            else "NO_MATCH_DECLARED_INVENTORY"
        )
        by_id[row["query_id"]]["evaluation_role"] = row["evaluation_role"]
        if row["disposition"] == "SELECTED":
            exact[normalized(row["question"])].append(row)
    for members in exact.values():
        references = {normalized(r["reference_answer"]) for r in members}
        if len(references) > 1:
            for row in members:
                row["disposition"] = "REFERENCE_CONFLICT"
                row["reason_codes"].append("SAME_INPUT_DIFFERENT_SOURCE_REFERENCE")
        elif len(members) > 1:
            first, *aliases = sorted(members, key=lambda r: r["query_id"])
            for row in aliases:
                row.update(disposition="ALIAS", alias_of=first["query_id"])
                row["reason_codes"].append("SAME_FIXED_CORPUS_INPUT_AND_REFERENCE")
    selected = [r for r in records if r["disposition"] == "SELECTED"]
    return (
        records,
        [by_id[r["query_id"]] for r in selected],
        [{key: r[key] for key in ("query_id", "question", "task_mode")} for r in selected],
        groups,
    )


def _source_exclusions(records):
    return [
        {
            "query_id": r["query_id"],
            "family_id": r["split_family_id"],
            "case_checksum": r["case_checksum"],
            "article_keys": r["protection_article_keys"],
            "context_ids": r.get("source_context_ids") or [r["source"]["source_url"]],
            "role": "PROTECTED_SOURCE_EVALUATION",
        }
        for r in records
    ]


def _source_counts(records, labels, groups):
    return {
        "source_cases": len(records),
        "queries": len(labels),
        "families": len(groups),
        "selected_families": len({r["family_id"] for r in labels}),
        "source_consultations": len({r["family_id"] for r in records}),
        "development_exposed_queries": sum(
            r["evaluation_role"] == "DEVELOPMENT_EXPOSED" for r in labels
        ),
        **{task: sum(task in r["metric_membership"] for r in labels) for task in _TASKS},
    }


def _source_capabilities(labels):
    return {
        "source_qa": "AVAILABLE" if labels else "NOT_MEASURED",
        "source_citation_concordance": "SOURCE_LABELS_ONLY",
        "source_joint_evidence": "SOURCE_ASSERTED_SETS_ONLY"
        if any(r["source_joint_bases"] for r in labels)
        else "NOT_MEASURED",
        "temporal_applicability": "NOT_MEASURED",
        "evidence_completeness": "NOT_MEASURED",
        "issue_status_accuracy": "NOT_MEASURED",
    }


def build_source_evidence(
    catalog_path: Path,
    config_path: Path,
    project_root: Path,
    output_dir: Path,
    *,
    identity_source: dict | None = None,
) -> dict:
    """Tạo nhãn/ledger tự động; không có gate review hoặc trường xác nhận thủ công."""
    cases = load_source_cases(catalog_path, project_root)
    config = strict_json(Path(config_path).read_bytes())
    if config.get("namespace") != "expand":
        raise ValueError("Scope config phải thuộc expand")
    documents = []
    inventory, inventory_source = _inventory(config, Path(project_root))
    if identity_source is not None:
        raw, _ = checked_bytes(identity_source, Path(project_root))
        documents = [strict_json(line) for line in raw.splitlines() if line.strip()]
    records, labels, inputs, groups = _derive_source_records(cases, config, documents, inventory)
    payloads = {
        name: b"".join(canonical(row) for row in rows)
        for name, rows in (
            ("records.jsonl", records),
            ("labels.jsonl", labels),
            ("queries.jsonl", inputs),
            ("groups.jsonl", groups),
            ("train_exclusions.jsonl", _source_exclusions(records)),
        )
    }
    payloads.update(
        {
            "build_config.json": canonical(config),
            "protocol.md": PROTOCOL.read_bytes(),
            "identity_documents.jsonl": b"".join(canonical(row) for row in documents),
            "exposure_inventory.json": canonical(inventory),
        }
    )
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "status": "SOURCE_LABELS_BUILT",
        "setting": "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
        "task_mode": "NORMATIVE_QA",
        "review_required": False,
        "label_origin": "AUTO_SOURCE_DERIVED",
        "normative_gold_certified": False,
        "counts": _source_counts(records, labels, groups),
        "capabilities": _source_capabilities(labels),
        "exposure_status": "AUDITED_DECLARED_INVENTORY" if inventory_source else "NOT_CERTIFIED",
        "exposure_inventory_complete": inventory["complete"],
        "inventory_source": inventory_source,
        "family_independence": "NOT_CERTIFIED",
        "run_ready": False,
        "run_blocker": "COMMON_CORPUS_ADAPTER_AND_EXPOSURE_AUDIT_REQUIRED",
        "files_sha256": {name: digest(raw) for name, raw in payloads.items()},
        "code_sha256": _code_hashes(),
        "protocol_sha256": digest(PROTOCOL.read_bytes()),
        "config_sha256": digest(Path(config_path).read_bytes()),
        "catalog_sha256": digest(Path(catalog_path).read_bytes()),
        "identity_source": identity_source,
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    try:
        for name, raw in payloads.items():
            (output_dir / name).write_bytes(raw)
        (output_dir / "manifest.json").write_bytes(canonical(manifest))
        verify_source_evidence(output_dir, project_root)
    except BaseException:
        shutil.rmtree(output_dir)
        raise
    return manifest


def verify_source_evidence(output_dir: Path, project_root: Path) -> dict:
    root = Path(output_dir)
    if root.is_symlink() or (root / "manifest.json").is_symlink():
        raise ValueError("Artifact không được là symlink")
    manifest = strict_json((root / "manifest.json").read_bytes())
    if (
        manifest.get("namespace"),
        manifest.get("artifact_kind"),
        manifest.get("review_required"),
    ) != ("expand", "AUTO_SOURCE_EVIDENCE_COHORT", False):
        raise ValueError("Manifest sai scope/schema")
    if manifest["code_sha256"] != _code_hashes() or manifest["protocol_sha256"] != digest(
        PROTOCOL.read_bytes()
    ):
        raise ValueError("Code/protocol khác bản khóa")
    if (
        manifest.get("normative_gold_certified") is not False
        or manifest.get("run_ready") is not False
        or manifest.get("benchmark_executed") is not False
        or manifest.get("label_origin") != "AUTO_SOURCE_DERIVED"
    ):
        raise ValueError("Manifest tự nâng trạng thái nhãn hoặc runtime")
    for name, expected in manifest["files_sha256"].items():
        if (
            Path(name).name != name
            or (root / name).is_symlink()
            or digest((root / name).read_bytes()) != expected
        ):
            raise ValueError(f"Payload sai checksum: {name}")
    rows = lambda name: [
        strict_json(line) for line in (root / name).read_bytes().splitlines() if line.strip()
    ]
    documents, records = rows("identity_documents.jsonl"), rows("records.jsonl")
    if manifest["identity_source"] is not None:
        raw, _ = checked_bytes(manifest["identity_source"], Path(project_root))
        if [strict_json(line) for line in raw.splitlines() if line.strip()] != documents:
            raise ValueError("Catalog identity khác nguồn")
    config = strict_json((root / "build_config.json").read_bytes())
    cases = []
    seen = set()
    source_cache, parsed_cache = {}, {}
    for record in records:
        case = {k: v for k, v in record.items() if k not in _SOURCE_DERIVED}
        checksum = case.pop("case_checksum")
        if digest(canonical(case)) != checksum or case["query_id"] in seen:
            raise ValueError("Case checksum/ID không hợp lệ")
        seen.add(case["query_id"])
        case["case_checksum"] = checksum
        descriptor = {k: v for k, v in case["source"].items() if k != "record_locator"}
        cache_key = digest(canonical(descriptor))
        if cache_key not in source_cache:
            source_cache[cache_key] = checked_bytes(descriptor, Path(project_root))[0]
        raw = source_cache[cache_key]
        if case.get("source_format") == "vilegalexperts":
            if cache_key not in parsed_cache:
                parsed_cache[cache_key] = strict_json(raw)
            extracted = extract_dataset_qa(parsed_cache[cache_key][case["source_record_id"]])
        else:
            extracted = extract_official_qa(raw, case["source"]["source_url"])
        if any(case[key] != value for key, value in extracted.items()):
            raise ValueError("Question/answer khác bytes nguồn")
        cases.append(case)
    inventory = strict_json((root / "exposure_inventory.json").read_bytes())
    if manifest["inventory_source"] is not None:
        expected_inventory, _ = _inventory(
            {"training_inventory": manifest["inventory_source"]}, Path(project_root)
        )
        if inventory != expected_inventory:
            raise ValueError("Exposure inventory khác nguồn")
    elif inventory != {"complete": False, "records": []}:
        raise ValueError("Exposure inventory không có nguồn")
    expected_records, expected_labels, expected_queries, groups = _derive_source_records(
        cases, config, documents, inventory
    )
    if records != expected_records or rows("groups.jsonl") != groups:
        raise ValueError("Scope/group ledger không khớp quy tắc")
    if rows("labels.jsonl") != expected_labels or rows("queries.jsonl") != expected_queries:
        raise ValueError("Nhãn/input không khớp nguồn và thuật toán")
    exclusions = _source_exclusions(expected_records)
    if rows("train_exclusions.jsonl") != exclusions:
        raise ValueError("Exclusion không khớp nguồn")
    counts = _source_counts(expected_records, expected_labels, groups)
    if manifest["counts"] != counts:
        raise ValueError("Counts không khớp nhãn nguồn")
    if (
        manifest["capabilities"] != _source_capabilities(expected_labels)
        or manifest["exposure_inventory_complete"] != inventory["complete"]
        or manifest["exposure_status"]
        != ("AUDITED_DECLARED_INVENTORY" if manifest["inventory_source"] else "NOT_CERTIFIED")
    ):
        raise ValueError("Capability/exposure không khớp bằng chứng")
    return {
        "valid": True,
        "queries": len(expected_queries),
        "source_cases": len(records),
        "review_required": False,
        "normative_gold_certified": False,
    }


def score_source_label(label: dict, prediction: dict | None) -> dict:
    """Chấm phần nguồn đã dẫn trên context từ receipt, chưa chấm đủ mọi căn cứ pháp lý."""
    prediction = prediction or {}
    contexts = prediction.get("contexts", []) if prediction.get("run_status") == "COMPLETED" else []
    if not isinstance(contexts, list) or any(
        not isinstance(c, dict) or not isinstance(c.get("text"), str) for c in contexts
    ):
        raise ValueError("Context receipt phải có text thực")
    article_keys = {c.get("article_key") for c in contexts if c["text"].strip()}
    instruments = {str(k).split("::article:")[0] for k in article_keys if isinstance(k, str)}
    scores = {}
    if label["source_article_keys"]:
        scores["source_citation_recall_context"] = len(
            article_keys & set(label["source_article_keys"])
        ) / len(label["source_article_keys"])
    if label["source_quotes"]:
        scores["source_quote_exact_coverage"] = sum(
            any(normalized(q["text"]) in normalized(c["text"]) for c in contexts)
            for q in label["source_quotes"]
        ) / len(label["source_quotes"])
    if label["source_time_links"]:
        scores["source_date_instrument_concordance"] = sum(
            len(instruments & set(link["instrument_ids"])) / len(link["instrument_ids"])
            for link in label["source_time_links"]
        ) / len(label["source_time_links"])
    if label.get("source_joint_bases"):
        scores["source_joint_basis_completion"] = sum(
            set(basis["required_article_keys"]) <= article_keys
            for basis in label["source_joint_bases"]
        ) / len(label["source_joint_bases"])
    return scores


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--catalog", type=Path, required=True)
    build.add_argument("--scope-config", type=Path, required=True)
    build.add_argument("--identity-source", type=Path)
    build.add_argument("--project-root", type=Path, required=True)
    build.add_argument("--output-dir", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("output_dir", type=Path)
    verify.add_argument("--project-root", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "build":
        identity = strict_json(args.identity_source.read_bytes()) if args.identity_source else None
        result = build_source_evidence(
            args.catalog,
            args.scope_config,
            args.project_root,
            args.output_dir,
            identity_source=identity,
        )
    else:
        result = verify_source_evidence(args.output_dir, args.project_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
