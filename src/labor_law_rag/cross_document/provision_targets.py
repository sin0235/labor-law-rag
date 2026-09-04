"""Phân giải các hành vi lập pháp đã xác minh tới đúng ứng viên quy định bị tác động."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate
from labor_law_rag.temporal.reconstruct import _load_adjudicated_candidates, _provision_id


class ProvisionTargetError(ValueError):
    """Không thể phân giải an toàn hành vi đã xác minh hoặc ảnh chụp cấu trúc."""


_LABEL = r"\d+[a-zđ]?"
_POINT_LABEL = r"[a-zđ]"
_POINT_PATH = re.compile(
    rf"\bđiểm\s+(?P<points>{_POINT_LABEL}(?:\s*(?:,|và)\s*(?:điểm\s+)?{_POINT_LABEL})*)"
    rf"\s*,?\s*khoản\s+(?P<clause>{_LABEL})\s+điều\s+(?P<article>{_LABEL})",
    re.IGNORECASE,
)
_CLAUSE_PATH = re.compile(
    rf"\bkhoản\s+(?P<clauses>{_LABEL}(?:\s*(?:,|và)\s*(?:khoản\s+)?{_LABEL})*)"
    rf"\s+điều\s+(?P<article>{_LABEL})",
    re.IGNORECASE,
)
_ARTICLE_BARE_LIST = re.compile(
    rf"\b(?:các\s+)?điều\s+(?P<articles>{_LABEL}(?:\s*(?:,|và)\s*{_LABEL})+)",
    re.IGNORECASE,
)
_ARTICLE_PATH = re.compile(rf"\bđiều\s+(?P<article>{_LABEL})", re.IGNORECASE)
_REFERENCE_WORD = re.compile(r"\b(?:tiết|điểm|khoản|điều|chương|mục|phụ\s+lục)\b", re.IGNORECASE)
_UNSAFE_REFERENCE = re.compile(
    rf"\b(?:điểm|khoản|điều)\s+{_LABEL}\s+(?:đến|tới|-)\s+"
    rf"(?:(?:điểm|khoản|điều)\s+)?{_LABEL}\b|"
    rf"\b(?:điểm|khoản|điều)\s+{_LABEL}\s+thứ\b|\btrừ\b",
    re.IGNORECASE,
)
_NEW_CONTENT = re.compile(r"\bnhư\s+sau\b|[\"“]", re.IGNORECASE)
_HISTORICAL_AMENDMENT = re.compile(
    r",?\s*(?:đã\s+)?được\s+sửa\s+đổi(?:,\s*bổ\s+sung)?\s+(?:tại|bởi)\b",
    re.IGNORECASE,
)
_EDITORIAL_TARGET_PREFIX = re.compile(
    r"^điều\s+và\s+sửa\s+đổi(?:,\s*bổ\s+sung)?\s+",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_label(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _labels(value: str, kind: str, pattern: str) -> list[str]:
    value = re.sub(rf"\b{kind}\b", "", value, flags=re.IGNORECASE)
    labels = [item.strip() for item in re.split(r"\s*(?:,|\bvà\b)\s*", value)]
    return [_normalize_label(item) for item in labels if re.fullmatch(pattern, item, re.IGNORECASE)]


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    return any(span[0] < end and start < span[1] for start, end in spans)


def _reference_paths(values: list[str]) -> tuple[list[dict], bool]:
    references = []
    complete = bool(values)
    for raw in values:
        prefix = _NEW_CONTENT.split(raw, maxsplit=1)[0].strip(" :,;")
        prefix = _HISTORICAL_AMENDMENT.split(prefix, maxsplit=1)[0].strip(" :,;(")
        prefix = _EDITORIAL_TARGET_PREFIX.sub("", prefix, count=1).strip(" :,;")
        if not prefix or _UNSAFE_REFERENCE.search(prefix):
            complete = False
            continue
        covered: list[tuple[int, int]] = []
        for match in _POINT_PATH.finditer(prefix):
            covered.append(match.span())
            article = _normalize_label(match["article"])
            clause = _normalize_label(match["clause"])
            for point in _labels(match["points"], "điểm", _POINT_LABEL):
                references.append(
                    {
                        "reference_raw": match.group(),
                        "structure_key": [
                            f"ARTICLE:{article}",
                            f"CLAUSE:{clause}",
                            f"POINT:{point}",
                        ],
                    }
                )
        for match in _CLAUSE_PATH.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            article = _normalize_label(match["article"])
            for clause in _labels(match["clauses"], "khoản", _LABEL):
                references.append(
                    {
                        "reference_raw": match.group(),
                        "structure_key": [f"ARTICLE:{article}", f"CLAUSE:{clause}"],
                    }
                )
        for match in _ARTICLE_BARE_LIST.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            for article in _labels(match["articles"], "điều", _LABEL):
                references.append(
                    {
                        "reference_raw": match.group(),
                        "structure_key": [f"ARTICLE:{article}"],
                    }
                )
        for match in _ARTICLE_PATH.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            article = _normalize_label(match["article"])
            references.append(
                {
                    "reference_raw": match.group(),
                    "structure_key": [f"ARTICLE:{article}"],
                }
            )
        complete &= all(
            any(start <= match.start() < end for start, end in covered)
            for match in _REFERENCE_WORD.finditer(prefix)
        )
    unique = {tuple(reference["structure_key"]): reference for reference in references}
    return [unique[key] for key in sorted(unique)], complete


def _node_key(node: dict) -> tuple[str, ...] | None:
    parts = {}
    for part in node.get("structure_path", []):
        if not isinstance(part, str) or ":" not in part:
            continue
        kind, label = part.split(":", 1)
        if kind in {"ARTICLE", "CLAUSE", "POINT"}:
            parts[kind] = _normalize_label(label)
    if node.get("node_type") == "POINT" and all(
        key in parts for key in ("ARTICLE", "CLAUSE", "POINT")
    ):
        return (
            f"ARTICLE:{parts['ARTICLE']}",
            f"CLAUSE:{parts['CLAUSE']}",
            f"POINT:{parts['POINT']}",
        )
    if node.get("node_type") == "CLAUSE" and all(key in parts for key in ("ARTICLE", "CLAUSE")):
        return (f"ARTICLE:{parts['ARTICLE']}", f"CLAUSE:{parts['CLAUSE']}")
    if node.get("node_type") == "ARTICLE" and "ARTICLE" in parts:
        return (f"ARTICLE:{parts['ARTICLE']}",)
    return None


def resolve_provision_targets(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Phân giải chính xác ứng viên cấu trúc mà không tạo chuyển tiếp quy phạm."""

    started_at = _utc_now()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    input_gate = reconciliation_gate(
        catalog_path,
        identity_dir,
        structure_dir,
        relations_dir,
        legal_candidates_dir,
        action_targets_dir,
        output_dir / "input_gate.json",
        adjudication_dir,
    )
    actions = _load_adjudicated_candidates(Path(adjudication_dir))[1]
    prepared = []
    needed: set[tuple[str, tuple[str, ...]]] = set()
    counts = Counter(verified_actions=len(actions))
    for item, decision in actions:
        references, complete = _reference_paths(item.get("target_references_raw", []))
        targets = item.get("candidate_target_documents", [])
        direct_target = (
            decision.get("review_evidence", {}).get("target_resolution_basis")
            == "SOURCE_OR_ANCESTOR_EXACT_NUMBER"
            and len(targets) == 1
        )
        for target in targets:
            document_id = target.get("document_id")
            if not isinstance(document_id, str):
                raise ProvisionTargetError(f"invalid target document: {item['subject_id']}")
            prepared.append((item, decision, document_id, references, complete, direct_target))
            for reference in references:
                needed.add((document_id, tuple(reference["structure_key"])))

    matches: dict[tuple[str, tuple[str, ...]], list[dict]] = defaultdict(list)
    structure_path = Path(structure_dir) / "structure_candidates.jsonl"
    with structure_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                node = json.loads(line)
            except json.JSONDecodeError as error:
                raise ProvisionTargetError(
                    f"invalid structure JSON at {structure_path}:{line_number}"
                ) from error
            doc_id = node.get("document_id")
            key = _node_key(node)
            if isinstance(doc_id, str) and key is not None:
                index_key = (doc_id, key)
                if index_key in needed:
                    matches[index_key].append(node)

    output_path = output_dir / "action_provision_targets.jsonl"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            for item, decision, document_id, references, complete, direct_target in prepared:
                resolved = []
                ambiguous = False
                missing = False
                for reference in references:
                    nodes = matches[(document_id, tuple(reference["structure_key"]))]
                    ambiguous |= len(nodes) > 1
                    missing |= not nodes
                    resolved.append(
                        reference
                        | {
                            "candidate_provision_ids": sorted(
                                pid
                                for node in nodes
                                if (pid := _provision_id(node["node_candidate_id"])) is not None
                            ),
                            "source_node_candidate_ids": sorted(
                                node["node_candidate_id"] for node in nodes
                            ),
                        }
                    )
                if not direct_target:
                    status = "UNSUPPORTED_TARGET_RESOLUTION"
                elif not references:
                    status = "NO_EXACT_PROVISION_REFERENCE"
                elif ambiguous:
                    status = "AMBIGUOUS_STRUCTURE_MATCH"
                elif missing:
                    status = "NO_STRUCTURE_MATCH"
                elif not complete:
                    status = "PARTIAL_EXACT_MATCH"
                else:
                    status = "EXACT_UNIQUE"
                provision_ids = sorted(
                    {
                        provision_id
                        for reference in resolved
                        for provision_id in reference["candidate_provision_ids"]
                    }
                )
                counts["action_document_targets"] += 1
                counts[f"resolution_status:{status}"] += 1
                counts["parsed_reference_paths"] += len(references)
                counts["candidate_provision_ids"] += len(provision_ids)
                _write_line(
                    file,
                    {
                        "action_provision_target_id": _stable_id(
                            "action-provision-target", item["subject_id"], document_id
                        ),
                        "source_action_candidate_id": item["subject_id"],
                        "source_adjudication_id": decision["adjudication_id"],
                        "action_type": item["action_type"],
                        "asserting_document_id": item["asserting_document"]["document_id"],
                        "target_document_id": document_id,
                        "target_references_raw": item.get("target_references_raw", []),
                        "parsed_references": resolved,
                        "candidate_provision_ids": provision_ids,
                        "resolution_status": status,
                        "resolution_basis": (
                            "SOURCE_EXACT_STRUCTURAL_PATH" if status == "EXACT_UNIQUE" else None
                        ),
                        "artifact_id": decision["review_evidence"]["artifact_id"],
                        "artifact_locator": decision["review_evidence"]["artifact_locator"],
                        "source_span_start": decision["review_evidence"]["source_span_start"],
                        "source_span_end": decision["review_evidence"]["source_span_end"],
                        "verification_status": "CANDIDATE_TRANSITION_MAPPING",
                        "normative_transition_eligible": False,
                        "normative_gold_eligible": False,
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
        "provision_targets_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": input_gate["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": input_gate["catalog_sha256"],
        "inputs": input_gate["output_sha256"],
        "status": "SUCCEEDED",
        "counts": dict(sorted(counts.items())),
        "started_at": started_at,
        "ended_at": _utc_now(),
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
    parser.add_argument("identity_dir")
    parser.add_argument("structure_dir")
    parser.add_argument("relations_dir")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("action_targets_dir")
    parser.add_argument("adjudication_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = resolve_provision_targets(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.adjudication_dir,
            args.output_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
