"""Phân giải đích văn bản theo hướng thận trọng cho ứng viên hành vi lập pháp."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class ActionTargetError(ValueError):
    """Ứng viên hành vi hoặc bản ghi định danh chưa phải đầu ra đã xác minh khớp danh mục."""


_DOCUMENT_NUMBER = re.compile(
    r"(?<![\w/])(?:"
    r"\d{1,4}/\d{2,4}/[A-ZĐ](?:[A-ZĐ0-9/-]*[A-ZĐ0-9])?"
    r"|\d{1,4}/(?:CP|HĐBT|TTg|QĐ|QĐ-TTg|NQ-TVQH|TT-[A-ZĐ-]+|[A-ZĐ-]+-(?:TT|QĐ))"
    r"|\d{1,4}-[A-ZĐ-]+/(?:TT|QĐ)"
    r"|KHÔNG\s+SỐ"
    r")(?![\w/-])",
    re.IGNORECASE,
)
_DOCUMENT_NUMBER_ALIASES = {
    "198/CP": "198-CP",
    "06/LĐ-TBXH-TT": "06/TT-LĐTBXH",
    "12/2001/BLĐTBXH-TT": "12/2001/TT-BLĐTBXH",
    "47/2015/TT-BLĐTXH": "47/2015/TT-BLĐTBXH",
}
_OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES = {
    "49/2019/QH14": "45/2019/QH14",
}
_TITLE_NUMBER_ALIASES = {
    (
        "19/2008/TT-BLĐTBXH",
        "03/2007/TT-LLĐTBXH",
    ): "03/2007/TT-BLĐTBXH",
    (
        "35/2002/QH10",
        "Bộ luật Lao động",
    ): "KHÔNG SỐ",
    (
        "44/2009/QH12",
        "Luật Giáo dục",
    ): "38/2005/QH11",
    (
        "46/2014/QH13",
        "Luật bảo hiểm y tế",
    ): "25/2008/QH12",
    (
        "48/2014/QH13",
        "Luật Giao thông đường thủy nội địa",
    ): "23/2004/QH11",
}
_PASSIVE_HISTORY = re.compile(
    r"\((?:đã\s+)?được\s+(?:sửa\s+đổi(?:,\s*bổ\s+sung)?|bổ\s+sung|thay\s+thế|bãi\s+bỏ)[^)]*\)"
    r"|(?:đã\s+)?được\s+(?:sửa\s+đổi(?:,\s*bổ\s+sung)?|bổ\s+sung|thay\s+thế|bãi\s+bỏ)\s+"
    r"[^.;:]{0,80}\b(?:theo|tại|bởi)\b[^.;:]{0,240}",
    re.IGNORECASE,
)
_NEW_CONTENT = re.compile(r"\b(?:như\s+sau|thành)\b", re.IGNORECASE)
_CONJOINED_DOCUMENT = re.compile(
    r"(?:,|\bvà)\s+(?:(?:Điều|Khoản|Điểm)\s+[^.;:]{1,80}\s+(?:của|tại)\s+)?"
    r"(?:Thông\s+tư|Nghị\s+định|Quyết\s+định|Luật|Bộ\s+luật)\s+số\s*$",
    re.IGNORECASE,
)
_ISSUE_DATE_AFTER_NUMBER = re.compile(
    r"^\s*,?\s*ngày\s+(\d{1,2})(?:\s+tháng\s+|[/.-])(\d{1,2})(?:\s+năm\s+|[/.-])(\d{4})",
    re.IGNORECASE,
)
_DOCUMENT_TYPE_MENTION = re.compile(
    r"\b(?:thông\s+tư\s+liên\s+tịch|văn\s+bản\s+hợp\s+nhất|bộ\s+luật|nghị\s+quyết|"
    r"nghị\s+định|thông\s+tư|quyết\s+định|pháp\s+lệnh|chỉ\s+thị|luật)\b"
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _normalized_number(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    return value.upper() or None


def _run(path: Path, label: str) -> dict:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ActionTargetError(f"invalid {label} run: {path}") from error
    if not isinstance(run, dict):
        raise ActionTargetError(f"invalid {label} run: {path}")
    return run


def _verified_file(run: dict, path: Path, catalog_sha256: str, label: str) -> None:
    expected_sha256 = run.get("output_sha256", {}).get(path.name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not path.is_file()
        or _sha256(path) != expected_sha256
    ):
        raise ActionTargetError(f"{label} is not a verified catalog-matching output")


def _normalized_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(
        "".join(character if character.isalnum() else " " for character in value).split()
    )


def _document_numbers(
    path: Path,
) -> tuple[dict[str, list[str]], dict[str, str | None], dict[str, dict]]:
    numbers: dict[str, set[str]] = defaultdict(set)
    issue_dates = {}
    documents = {}
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise ActionTargetError(f"invalid identity JSON at {path}:{line_number}") from error
            number = _normalized_number(document.get("number_normalized"))
            document_id = document.get("document_id")
            if not isinstance(document, dict) or not isinstance(document_id, str):
                raise ActionTargetError(f"invalid identity document at {path}:{line_number}")
            if number:
                numbers[number].add(document_id)
            issue_dates[document_id] = document.get("issue_date")
            documents[document_id] = document
    return {number: sorted(ids) for number, ids in numbers.items()}, issue_dates, documents


def _modification_relations(path: Path) -> dict[str, dict[str, list[str]]]:
    relations: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                relation = json.loads(line)
            except json.JSONDecodeError as error:
                raise ActionTargetError(
                    f"invalid relation candidate JSON at {path}:{line_number}"
                ) from error
            if not isinstance(relation, dict):
                raise ActionTargetError(f"invalid relation candidate at {path}:{line_number}")
            source_id = relation.get("source_document_id")
            target_id = relation.get("target_document_id")
            assertion_id = relation.get("assertion_id")
            if not isinstance(source_id, str):
                raise ActionTargetError(f"invalid relation candidate at {path}:{line_number}")
            if (
                relation.get("relation_type_raw") == 10
                and relation.get("endpoint_resolution_status") == "RESOLVED_EXTERNAL_ALIAS"
                and isinstance(target_id, str)
                and isinstance(assertion_id, str)
            ):
                relations[source_id][target_id].add(assertion_id)
    return {
        source_id: {
            target_id: sorted(assertion_ids) for target_id, assertion_ids in sorted(targets.items())
        }
        for source_id, targets in relations.items()
    }


def _source_issue_date(context: str, number_end: int) -> str | None:
    match = _ISSUE_DATE_AFTER_NUMBER.match(context[number_end : number_end + 80])
    if not match:
        return None
    day, month, year = map(int, match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _identity_anchor_matches(
    context: str,
    number_start: int,
    number_end: int,
    document_ids: list[str],
    documents: dict[str, dict],
) -> tuple[list[str], str | None]:
    """Chỉ phân giải khi issuer, tiêu đề hoặc loại trong nguồn chọn đúng một định danh."""

    suffix = _normalized_text(context[number_end : number_end + 240])
    issuer_matches = [
        document_id
        for document_id in document_ids
        if (issuer := _normalized_text(documents.get(document_id, {}).get("issuer_name_raw")))
        and issuer in suffix
    ]
    if len(issuer_matches) == 1:
        return issuer_matches, "EXACT_NUMBER_AND_SOURCE_ISSUER"

    normalized_context = _normalized_text(context)
    title_matches = [
        document_id
        for document_id in document_ids
        if (title := _normalized_text(documents.get(document_id, {}).get("title")))
        and title in normalized_context
    ]
    if len(title_matches) == 1:
        return title_matches, "EXACT_NUMBER_AND_SOURCE_TITLE"

    prefix = _normalized_text(context[max(0, number_start - 240) : number_start])
    mentions = list(_DOCUMENT_TYPE_MENTION.finditer(prefix))
    if not mentions:
        return document_ids, None
    source_type = mentions[-1].group()
    type_matches = [
        document_id
        for document_id in document_ids
        if _normalized_text(documents.get(document_id, {}).get("type_raw")) == source_type
    ]
    if len(type_matches) == 1:
        return type_matches, "EXACT_NUMBER_AND_SOURCE_DOCUMENT_TYPE"
    return document_ids, None


def _matches(
    context: str,
    numbers: dict[str, list[str]],
    issue_dates: dict[str, str | None],
    documents: dict[str, dict],
    action_type: str,
) -> list[dict]:
    matches = []
    direct_context = _PASSIVE_HISTORY.sub("", context)
    if action_type in {"ADD", "AMEND"}:
        direct_context = _NEW_CONTENT.split(direct_context, maxsplit=1)[0]
    number_matches = list(_DOCUMENT_NUMBER.finditer(direct_context))
    if action_type in {"ADD", "AMEND", "REPEAL", "REPLACE"} and number_matches:
        number_matches = [number_matches[0]] + [
            match
            for match in number_matches[1:]
            if _CONJOINED_DOCUMENT.search(
                direct_context[max(0, match.start() - 80) : match.start()]
            )
        ]
    for number_match in number_matches:
        raw = number_match.group()
        if any(item["number_raw"] == raw for item in matches):
            continue
        normalized = _normalized_number(raw)
        canonical = _DOCUMENT_NUMBER_ALIASES.get(normalized or "", normalized)
        typo_corrected = False
        if (
            canonical not in numbers
            and canonical in _OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES
            and "bộ luật lao động" in _normalized_text(direct_context)
            and _OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES[canonical] in numbers
        ):
            canonical = _OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES[canonical]
            typo_corrected = True
        document_ids = numbers.get(canonical or "", [])
        source_issue_date = _source_issue_date(direct_context, number_match.end())
        date_matches = [
            document_id
            for document_id in document_ids
            if source_issue_date and issue_dates.get(document_id) == source_issue_date
        ]
        if len(date_matches) == 1:
            document_ids = date_matches
        identity_basis = None
        if len(document_ids) > 1:
            document_ids, identity_basis = _identity_anchor_matches(
                direct_context,
                number_match.start(),
                number_match.end(),
                document_ids,
                documents,
            )
        matches.append(
            {
                "number_raw": raw,
                "number_normalized": normalized,
                "canonical_number_normalized": canonical,
                "candidate_document_ids": document_ids,
                "source_issue_date": source_issue_date,
                "match_basis": (
                    "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
                    if typo_corrected
                    else
                    "EXACT_NUMBER_AND_SOURCE_ISSUE_DATE"
                    if len(date_matches) == 1
                    else identity_basis
                    if identity_basis is not None
                    else "EXACT_NUMBER"
                ),
                "match_status": (
                    "CANDIDATE_UNIQUE_EXACT_NUMBER"
                    if len(document_ids) == 1
                    else "AMBIGUOUS_EXACT_NUMBER"
                    if document_ids
                    else "NO_SNAPSHOT_DOCUMENT_NUMBER"
                ),
            }
        )
    return matches


def _asserting_title_matches(
    action: dict,
    numbers: dict[str, list[str]],
    issue_dates: dict[str, str | None],
    documents: dict[str, dict],
) -> tuple[list[dict], dict | None]:
    if action.get("action_type") not in {"ADD", "AMEND"}:
        return [], None
    asserting_id = action.get("asserting_document_id")
    asserting = documents.get(asserting_id, {})
    title = asserting.get("title")
    if not isinstance(title, str) or not re.search(
        r"\b(?:sửa\s+đổi|bổ\s+sung|thay\s+thế|bãi\s+bỏ|đính\s+chính)\b",
        title,
        re.IGNORECASE,
    ):
        return [], None
    if not asserting.get("artifact_id") or not asserting.get("artifact_locator"):
        return [], None
    context = title
    for source_number in (asserting.get("number_raw"), asserting.get("number_normalized")):
        if isinstance(source_number, str) and source_number:
            context = re.sub(re.escape(source_number), " ", context, flags=re.IGNORECASE)
    source_number = _normalized_number(asserting.get("number_normalized"))
    for (asserting_number, observed_number), canonical_number in _TITLE_NUMBER_ALIASES.items():
        if source_number == asserting_number:
            context = re.sub(
                re.escape(observed_number), canonical_number, context, flags=re.IGNORECASE
            )
    matches = [
        match
        for match in _matches(
            context, numbers, issue_dates, documents, str(action.get("action_type") or "")
        )
        if match["candidate_document_ids"]
        and match["number_normalized"] != _normalized_number(asserting.get("number_normalized"))
    ]
    if not matches:
        return [], None
    evidence = {
        "kind": "ASSERTING_DOCUMENT_TITLE",
        "document_id": asserting_id,
        "document_candidate_id": asserting.get("document_candidate_id"),
        "artifact_id": asserting.get("artifact_id"),
        "artifact_locator": asserting.get("artifact_locator"),
        "text": title,
        "normalized_text": context,
        "number_matches": matches,
    }
    return matches, evidence


def resolve_action_targets(
    catalog_path: str | Path,
    legal_candidates_dir: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
    relations_dir: str | Path | None = None,
) -> dict:
    """Ghi ứng viên đích bằng số hiệu, ngày và điểm neo định danh trực tiếp trong nguồn."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    legal_candidates_dir = Path(legal_candidates_dir)
    identity_dir = Path(identity_dir)
    actions_path = legal_candidates_dir / "legislative_action_candidates.jsonl"
    legal_run = _run(legal_candidates_dir / "run.json", "legal candidates")
    _verified_file(legal_run, actions_path, catalog_sha256, "action candidates")
    documents_path = identity_dir / "documents.jsonl"
    identity_run = _run(identity_dir / "run.json", "identity")
    _verified_file(identity_run, documents_path, catalog_sha256, "identity documents")
    numbers, issue_dates, documents = _document_numbers(documents_path)
    modification_relations = {}
    relations_run = None
    relations_path = None
    if relations_dir is not None:
        relations_dir = Path(relations_dir)
        relations_path = relations_dir / "document_relation_candidates.jsonl"
        relations_run = _run(relations_dir / "run.json", "relation candidates")
        _verified_file(
            relations_run,
            relations_path,
            catalog_sha256,
            "relation candidates",
        )
        modification_relations = _modification_relations(relations_path)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "action_target_candidates.jsonl"
    counts = {
        "action_candidates": 0,
        "no_exact_document_number": 0,
        "no_snapshot_document_number": 0,
        "unique_exact_number": 0,
        "unique_official_modification_relation": 0,
        "ambiguous_exact_number": 0,
        "multiple_unique_exact_numbers": 0,
    }
    started_at = _utc_now()
    action_targets_run_id = str(uuid.uuid4())
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            with actions_path.open(encoding="utf-8") as actions:
                for line_number, line in enumerate(actions, 1):
                    try:
                        action = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise ActionTargetError(
                            f"invalid action candidate JSON at {actions_path}:{line_number}"
                        ) from error
                    action_id = action.get("action_candidate_id")
                    context = action.get("source_context")
                    ancestor_context = action.get("ancestor_context", [])
                    if (
                        not isinstance(action, dict)
                        or not isinstance(action_id, str)
                        or not isinstance(context, str)
                        or not isinstance(ancestor_context, list)
                        or not all(
                            isinstance(item, dict) and isinstance(item.get("heading_text"), str)
                            for item in ancestor_context
                        )
                    ):
                        raise ActionTargetError(
                            f"invalid action candidate at {actions_path}:{line_number}"
                        )
                    contexts = [
                        context,
                        str(action.get("asserting_heading_text") or ""),
                        *(item["heading_text"] for item in ancestor_context[::-1]),
                    ]
                    match_groups = [
                        found
                        for candidate_context in contexts
                        if candidate_context
                        and (
                            found := _matches(
                                candidate_context,
                                numbers,
                                issue_dates,
                                documents,
                                str(action.get("action_type") or ""),
                            )
                        )
                    ]
                    matches = match_groups[0] if match_groups else []
                    title_evidence = None
                    if not matches:
                        matches, title_evidence = _asserting_title_matches(
                            action, numbers, issue_dates, documents
                        )
                    direct_numbers = {match["number_normalized"] for match in matches}
                    if any(match["match_status"] == "AMBIGUOUS_EXACT_NUMBER" for match in matches):
                        matches = next(
                            (
                                found
                                for found in match_groups[1:]
                                if {match["number_normalized"] for match in found} == direct_numbers
                                and all(
                                    match["match_status"] != "AMBIGUOUS_EXACT_NUMBER"
                                    for match in found
                                )
                            ),
                            matches,
                        )
                    candidate_ids = sorted(
                        {
                            document_id
                            for match in matches
                            for document_id in match["candidate_document_ids"]
                        }
                    )
                    relation_assertion_ids = []
                    relation_targets = modification_relations.get(
                        str(action.get("asserting_document_id") or ""), {}
                    )
                    if (
                        not matches
                        and action.get("action_type") in {"ADD", "AMEND"}
                        and len(relation_targets) == 1
                    ):
                        candidate_ids = list(relation_targets)
                        relation_assertion_ids = next(iter(relation_targets.values()))
                    counts["action_candidates"] += 1
                    if relation_assertion_ids:
                        status = "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION"
                        counts["unique_official_modification_relation"] += 1
                    elif not matches:
                        status = "NO_EXACT_DOCUMENT_NUMBER"
                        counts["no_exact_document_number"] += 1
                    elif any(
                        match["match_status"] == "AMBIGUOUS_EXACT_NUMBER" for match in matches
                    ):
                        status = "AMBIGUOUS_EXACT_NUMBER"
                        counts["ambiguous_exact_number"] += 1
                    elif not candidate_ids:
                        status = "NO_SNAPSHOT_DOCUMENT_NUMBER"
                        counts["no_snapshot_document_number"] += 1
                    elif len(candidate_ids) > 1:
                        status = "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS"
                        counts["multiple_unique_exact_numbers"] += 1
                    elif len(candidate_ids) == 1:
                        status = "CANDIDATE_UNIQUE_EXACT_NUMBER"
                        counts["unique_exact_number"] += 1
                    else:
                        status = "AMBIGUOUS_EXACT_NUMBER"
                        counts["ambiguous_exact_number"] += 1
                    _write_line(
                        file,
                        {
                            "action_target_candidate_id": _stable_id(
                                "action-target-candidate", action_id
                            ),
                            "action_candidate_id": action_id,
                            "action_type": action.get("action_type"),
                            "asserting_document_id": action.get("asserting_document_id"),
                            "number_matches": matches,
                            "relation_assertion_ids": relation_assertion_ids,
                            "candidate_document_ids": candidate_ids,
                            "target_resolution_status": status,
                            "target_resolution_basis": (
                                "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER"
                                if title_evidence
                                else "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
                                if any(
                                    match.get("match_basis")
                                    == "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
                                    for match in matches
                                )
                                else "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET"
                                if relation_assertion_ids
                                else "SOURCE_OR_ANCESTOR_EXACT_NUMBER"
                                if matches
                                else None
                            ),
                            "target_resolution_evidence": title_evidence,
                            "verification_status": "CANDIDATE",
                        },
                    )
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise
        file.flush()
        os.fsync(file.fileno())
    temporary_path.replace(output_path)
    run = {
        "schema_version": 1,
        "action_targets_run_id": action_targets_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "legal_candidates_dir": legal_candidates_dir.as_posix(),
        "identity_dir": identity_dir.as_posix(),
        "input_action_candidates_sha256": legal_run["output_sha256"][actions_path.name],
        "input_identity_documents_sha256": identity_run["output_sha256"][documents_path.name],
        "relations_dir": Path(relations_dir).as_posix() if relations_dir is not None else None,
        "input_relation_candidates_sha256": (
            relations_run["output_sha256"][relations_path.name]
            if relations_run is not None and relations_path is not None
            else None
        ),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": {output_path.name: _sha256(output_path)},
    }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("identity_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--relations-dir")
    args = parser.parse_args(argv)
    try:
        result = resolve_action_targets(
            args.catalog,
            args.legal_candidates_dir,
            args.identity_dir,
            args.output_dir,
            args.relations_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
