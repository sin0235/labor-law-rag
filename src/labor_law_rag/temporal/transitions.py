"""Tạo ứng viên tiền nhiệm/kế nhiệm và ứng viên điều chỉnh khoảng theo hướng thận trọng."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate
from labor_law_rag.temporal.reconstruct import (
    _COMPOSED_VERSION_KIND,
    _load_adjudicated_candidates,
    _provision_id,
)


class TransitionCandidateError(ValueError):
    """Đầu vào chuyển tiếp không nhất quán với các lượt chạy thượng nguồn đã xác minh."""


_FULL_REPLACEMENT = re.compile(
    r"(?:như\s+sau\s*:|bằng)\s*[“\"](?P<body>.+)[”\"]\s*[;.]?\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CLAUSE_LABEL = re.compile(
    r"^(?P<label>\d+[a-zđ]?)\s*[.)]\s*(?P<text>.+)$", re.IGNORECASE | re.DOTALL
)
_POINT_LABEL = re.compile(r"^(?P<label>[a-zđ])\s*[.)]\s*(?P<text>.+)$", re.IGNORECASE | re.DOTALL)
_CLAUSE_MARKER = re.compile(r"(?<!\S)(?P<label>\d+[a-zđ]?)\.\s+", re.IGNORECASE)
_OUTPUTS = (
    "provision_transition_candidates.jsonl",
    "successor_version_candidates.jsonl",
    "interval_adjustment_candidates.jsonl",
)


_ARTICLE_LABEL = re.compile(r"^Điều\s+(?P<label>\d+[a-zđ]?)\s*[.:]", re.IGNORECASE)


def _has_composed_base_version(base_versions: dict, provision_id: str) -> bool:
    """Cho biết phiên bản nền của provision được tổng hợp từ hậu duệ hay không.

    Chỉ khi phiên bản nền đã bao phủ toàn bộ cây con thì việc thay thế toàn văn mới
    so sánh được với trích dẫn trong văn bản sửa đổi. Nếu phiên bản nền chỉ là
    direct_content của node cha thì node con vẫn nằm ngoài phạm vi và phải giữ
    nguyên rào TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE.
    """
    versions = base_versions.get(provision_id) or []
    return len(versions) == 1 and versions[0].get("version_kind") == _COMPOSED_VERSION_KIND


def _extracted(text: str, source_span_start: int, source_span_end: int) -> dict:
    text = " ".join(text.strip().split()).rstrip(";").strip()
    if not text:
        return {"status": "EMPTY_REPLACEMENT_CONTENT"}
    return {
        "status": "FULL_REPLACEMENT_EXTRACTED",
        "text_normalized": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "source_span_start": source_span_start,
        "source_span_end": source_span_end,
    }


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _replacement_content(
    direct_content: str, structure_key: list[str], *, allow_article: bool = False
) -> dict:
    if len(structure_key) == 1 and not allow_article:
        return {"status": "ARTICLE_REQUIRES_STRUCTURAL_REPARSE"}
    match = _FULL_REPLACEMENT.search(direct_content)
    if not match:
        return {"status": "NO_FULL_REPLACEMENT_QUOTE"}
    body = " ".join(match["body"].strip().split()).rstrip(";").strip()
    expected = structure_key[-1].split(":", 1)[1].casefold()
    source_span_start = match.start("body")
    source_span_end = match.end("body")
    if len(structure_key) == 1:
        article_match = _ARTICLE_LABEL.match(body)
        if not article_match or article_match["label"].casefold() != expected:
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        return _extracted(body, source_span_start, source_span_end)
    label_match = (_POINT_LABEL if len(structure_key) == 3 else _CLAUSE_LABEL).match(body)
    if not label_match or label_match["label"].casefold() != expected:
        if len(structure_key) != 2:
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        raw_body = match["body"]
        markers = [
            marker
            for marker in _CLAUSE_MARKER.finditer(raw_body)
            if raw_body[: marker.start()].strip().casefold() != "điều"
        ]
        selected = next(
            (marker for marker in markers if marker["label"].casefold() == expected),
            None,
        )
        if selected is None:
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        next_marker = next(
            (marker for marker in markers if marker.start() > selected.start()),
            None,
        )
        text = raw_body[selected.end() : next_marker.start() if next_marker else None]
        source_span_start += selected.start()
        source_span_end = match.start("body") + (
            next_marker.start() if next_marker else len(raw_body)
        )
    else:
        text = label_match["text"]
    return _extracted(text, source_span_start, source_span_end)


_MAX_ASSEMBLED_CHILDREN = 20


def _assembled_direct_content(
    node: dict, children_by_parent: dict[str, list[dict]]
) -> tuple[str, int]:
    """Nối thêm nội dung các node con liền sau khi trích dẫn thay thế bị cắt cụt.

    Structural parser đôi khi tách một danh sách (a), b), c)... nằm BÊN TRONG
    trích dẫn thay thế thành các node con riêng thay vì giữ trong direct_content
    của node cha, khiến _FULL_REPLACEMENT không tìm thấy dấu đóng ngoặc kép.
    Hàm này thử nối thêm nội dung các node con theo đúng thứ tự node_order cho
    tới khi _FULL_REPLACEMENT khớp được hoặc hết node con (giới hạn
    _MAX_ASSEMBLED_CHILDREN để tránh nối tràn lan node không liên quan).
    Không thay đổi hành vi với các node đã trích dẫn đầy đủ trong direct_content
    gốc, vì chỉ được gọi sau khi _FULL_REPLACEMENT thất bại trên văn bản gốc.
    """
    text = node.get("direct_content")
    if not isinstance(text, str):
        return text, 0
    if _FULL_REPLACEMENT.search(text):
        return text, 0
    node_id = node.get("node_candidate_id")
    children = sorted(
        children_by_parent.get(node_id, []),
        key=lambda child: child.get("node_order", 0),
    )
    used = 0
    for child in children[:_MAX_ASSEMBLED_CHILDREN]:
        child_content = child.get("direct_content")
        if not isinstance(child_content, str):
            break
        text = text + " " + child_content
        used += 1
        if _FULL_REPLACEMENT.search(text):
            break
    return text, used


def _supports_multi_clause_replacement(
    direct_content: str, provision_keys: dict[str, set[tuple[str, ...]]]
) -> bool:
    keys = [next(iter(keys)) for keys in provision_keys.values() if len(keys) == 1]
    if (
        len(keys) != len(provision_keys)
        or len(keys) < 2
        or any(len(key) != 2 for key in keys)
        or len({key[0] for key in keys}) != 1
    ):
        return False
    match = _FULL_REPLACEMENT.search(direct_content)
    article = keys[0][0].split(":", 1)[1]
    if match is None or not re.match(
        rf"\s*Điều\s+{re.escape(article)}\s*[.]", match["body"], re.IGNORECASE
    ):
        return False
    return all(
        _replacement_content(direct_content, list(key))["status"] == "FULL_REPLACEMENT_EXTRACTED"
        for key in keys
    )


def _is_no_content_change(current_version_id: str, event: dict) -> bool:
    return (
        event.get("content_status") == "FULL_REPLACEMENT_EXTRACTED"
        and event.get("successor_version_id") == current_version_id
    )


def _predecessor_effectivity_status(
    base_start: str, effective_date: str, *, is_base_version: bool
) -> str:
    if is_base_version and effective_date == base_start:
        return "NEVER_EFFECTIVE"
    return "ACTIVE_BEFORE_ACTION"


def _load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                raise TransitionCandidateError(f"invalid JSON at {path}:{line_number}") from error
            if not isinstance(item, dict):
                raise TransitionCandidateError(f"invalid record at {path}:{line_number}")
            rows.append(item)
    return rows


def build_transition_candidates(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    reconstruction_dir: str | Path,
    provision_targets_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Ghi các ứng viên chuyển tiếp; không ứng viên nào được thăng hạng để dùng làm quy phạm."""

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
        reconstruction_dir,
        provision_targets_dir,
    )
    target_rows = _load_jsonl(Path(provision_targets_dir) / "action_provision_targets.jsonl")
    actions = {
        item["subject_id"]: (item, decision)
        for item, decision in _load_adjudicated_candidates(Path(adjudication_dir))[1]
    }
    action_nodes_needed = {
        actions[row["source_action_candidate_id"]][0]["asserting_node_candidate_id"]
        for row in target_rows
    }
    target_node_ids = {
        node_id
        for row in target_rows
        for reference in row.get("parsed_references", [])
        for node_id in reference.get("source_node_candidate_ids", [])
    }
    action_nodes = {}
    target_nodes_with_children = set()
    action_node_children: dict[str, list[dict]] = defaultdict(list)
    structure_path = Path(structure_dir) / "structure_candidates.jsonl"
    with structure_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                node = json.loads(line)
            except json.JSONDecodeError as error:
                raise TransitionCandidateError(
                    f"invalid structure JSON at {structure_path}:{line_number}"
                ) from error
            node_id = node.get("node_candidate_id")
            if node_id in action_nodes_needed:
                action_nodes[node_id] = node
            parent_id = node.get("parent_node_candidate_id")
            if parent_id in target_node_ids:
                target_nodes_with_children.add(parent_id)
            if parent_id in action_nodes_needed:
                action_node_children[parent_id].append(node)

    reconstruction_dir = Path(reconstruction_dir)
    reconstructed_actions = {
        (item["source_action_candidate_id"], item["target_entity_id"]): item
        for item in _load_jsonl(reconstruction_dir / "legislative_actions.jsonl")
    }
    needed_provisions = {
        provision_id for row in target_rows for provision_id in row["candidate_provision_ids"]
    }
    base_versions: dict[str, list[dict]] = defaultdict(list)
    with (reconstruction_dir / "provision_versions.jsonl").open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            if item["provision_id"] in needed_provisions:
                base_versions[item["provision_id"]].append(item)
    base_version_ids = {
        version["version_id"] for versions in base_versions.values() for version in versions
    }
    base_intervals: dict[str, list[dict]] = defaultdict(list)
    with (reconstruction_dir / "effectivity_intervals.jsonl").open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            if item["version_id"] in base_version_ids:
                base_intervals[item["version_id"]].append(item)

    events_by_provision: dict[str, list[dict]] = defaultdict(list)
    successors = {}
    counts = Counter(action_document_targets=len(target_rows))
    for row in target_rows:
        action_key = (row["source_action_candidate_id"], row["target_document_id"])
        action = reconstructed_actions.get(action_key)
        if action is None:
            raise TransitionCandidateError(f"missing reconstructed action: {action_key}")
        item, _ = actions[row["source_action_candidate_id"]]
        asserting_node_id = item["asserting_node_candidate_id"]
        source_node = action_nodes.get(asserting_node_id)
        provision_keys = defaultdict(set)
        provision_nodes = defaultdict(set)
        for reference in row.get("parsed_references", []):
            key = tuple(reference["structure_key"])
            for node_id in reference.get("source_node_candidate_ids", []):
                provision_id = _provision_id(node_id)
                provision_keys[provision_id].add(key)
                provision_nodes[provision_id].add(node_id)
        multi_clause_replacement = (
            row["resolution_status"] == "EXACT_UNIQUE"
            and row["action_type"] in {"AMEND", "REPLACE"}
            and isinstance(source_node, dict)
            and isinstance(source_node.get("direct_content"), str)
            and _supports_multi_clause_replacement(source_node["direct_content"], provision_keys)
        )
        for provision_id in row["candidate_provision_ids"]:
            keys = provision_keys[provision_id]
            node_ids = provision_nodes[provision_id]
            composed_base = _has_composed_base_version(base_versions, provision_id)
            content = {"status": "TARGET_NOT_EXACT"}
            if row["resolution_status"] != "EXACT_UNIQUE":
                content = {"status": f"TARGET_{row['resolution_status']}"}
            elif len(keys) != 1 or (
                len(row["candidate_provision_ids"]) != 1 and not multi_clause_replacement
            ):
                content = {"status": "MULTI_PROVISION_ACTION"}
            elif (
                any(node_id in target_nodes_with_children for node_id in node_ids)
                and not composed_base
            ):
                content = {"status": "TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE"}
            elif row["action_type"] == "REPEAL":
                content = {"status": "REPEAL_END_ONLY"}
            elif row["action_type"] not in {"AMEND", "REPLACE"}:
                content = {"status": f"UNSUPPORTED_ACTION_{row['action_type']}"}
            elif source_node is None or not isinstance(source_node.get("direct_content"), str):
                content = {"status": "SOURCE_CONTENT_MISSING"}
            else:
                content = _replacement_content(
                    source_node["direct_content"],
                    list(next(iter(keys))),
                    allow_article=composed_base,
                )
                if content["status"] != "FULL_REPLACEMENT_EXTRACTED":
                    assembled_text, assembled_child_count = _assembled_direct_content(
                        source_node, action_node_children
                    )
                    if assembled_child_count:
                        assembled_content = _replacement_content(
                            assembled_text,
                            list(next(iter(keys))),
                            allow_article=composed_base,
                        )
                        if assembled_content["status"] == "FULL_REPLACEMENT_EXTRACTED":
                            assembled_content["assembled_child_count"] = assembled_child_count
                            content = assembled_content
            successor_id = None
            if content["status"] == "FULL_REPLACEMENT_EXTRACTED":
                successor_id = _stable_id(
                    "provision-version", provision_id, content["content_hash"]
                )
                evidence = {
                    "source_action_candidate_id": row["source_action_candidate_id"],
                    "source_adjudication_id": row["source_adjudication_id"],
                    "artifact_id": source_node["artifact_id"],
                    "artifact_locator": source_node["source_locator"],
                    "source_node_candidate_id": asserting_node_id,
                    "source_content_sha256": source_node["source_content_sha256"],
                    "replacement_span_start": content["source_span_start"],
                    "replacement_span_end": content["source_span_end"],
                    "assembled_child_count": content.get("assembled_child_count", 0),
                }
                existing = successors.get(successor_id)
                if existing is None:
                    successors[successor_id] = {
                        "version_id": successor_id,
                        "provision_id": provision_id,
                        "text_raw": None,
                        "text_normalized": content["text_normalized"],
                        "content_hash": content["content_hash"],
                        "language": "vi",
                        "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT_CANDIDATE",
                        "evidence": [evidence],
                        "verification_status": "CANDIDATE_CHAIN_UNRESOLVED",
                        "normative_gold_eligible": False,
                    }
                else:
                    existing["evidence"].append(evidence)
            event = {
                "transition_candidate_id": _stable_id(
                    "provision-transition-candidate",
                    row["source_action_candidate_id"],
                    row["target_document_id"],
                    provision_id,
                ),
                "provision_id": provision_id,
                "action_id": action["action_id"],
                "source_action_candidate_id": row["source_action_candidate_id"],
                "source_adjudication_id": row["source_adjudication_id"],
                "action_type": row["action_type"],
                "effective_date": action["effective_date"],
                "target_resolution_status": row["resolution_status"],
                "structure_keys": [list(key) for key in sorted(keys)],
                "content_status": content["status"],
                "successor_version_id": successor_id,
                "predecessor_version_id": None,
                "predecessor_effectivity_status": None,
                "chain_status": None,
                "artifact_id": row["artifact_id"],
                "artifact_locator": row["artifact_locator"],
                "verification_status": "CANDIDATE",
                "normative_transition_eligible": False,
                "normative_gold_eligible": False,
            }
            events_by_provision[provision_id].append(event)
            counts[f"content_status:{content['status']}"] += 1
            if composed_base and content["status"] == "FULL_REPLACEMENT_EXTRACTED":
                counts["composed_base_version_unlocked"] += 1

    interval_adjustments = []
    for provision_id, events in events_by_provision.items():
        versions = base_versions[provision_id]
        unknown_date = any(event["effective_date"] is None for event in events)
        intervals = base_intervals[versions[0]["version_id"]] if len(versions) == 1 else []
        base_start = intervals[0].get("valid_from") if len(intervals) == 1 else None
        if (
            len(versions) != 1
            or len(intervals) != 1
            or intervals[0].get("start_bound_state") != "KNOWN"
            or not isinstance(base_start, str)
            or unknown_date
        ):
            if len(versions) != 1:
                status = "BLOCKED_BASE_VERSION_MISSING_OR_MULTIPLE"
            elif (
                len(intervals) != 1
                or intervals[0].get("start_bound_state") != "KNOWN"
                or not isinstance(base_start, str)
            ):
                status = "BLOCKED_BASE_INTERVAL_NOT_KNOWN"
            else:
                status = "BLOCKED_CHAIN_UNKNOWN_EFFECTIVE_DATE"
            for event in events:
                event["chain_status"] = status
            continue
        base_version_id = versions[0]["version_id"]
        current_version_id = base_version_id
        blocked = False
        ordered = sorted(events, key=lambda event: (event["effective_date"], event["action_id"]))
        if ordered[0]["effective_date"] < base_start:
            for event in events:
                event["chain_status"] = "BLOCKED_ACTION_BEFORE_BASE_INTERVAL"
            continue
        for _, same_date_iterator in groupby(ordered, key=lambda event: event["effective_date"]):
            same_date = list(same_date_iterator)
            if len(same_date) > 1:
                for event in same_date:
                    event["chain_status"] = "BLOCKED_SAME_DATE_MULTIPLE_ACTIONS"
                blocked = True
                continue
            event = same_date[0]
            if blocked or current_version_id is None:
                event["chain_status"] = "BLOCKED_BY_PRIOR_EVENT"
                continue
            if event["content_status"] not in {
                "FULL_REPLACEMENT_EXTRACTED",
                "REPEAL_END_ONLY",
            }:
                event["chain_status"] = "BLOCKED_UNSUPPORTED_EVENT"
                blocked = True
                continue
            event["predecessor_version_id"] = current_version_id
            event["predecessor_effectivity_status"] = _predecessor_effectivity_status(
                base_start,
                event["effective_date"],
                is_base_version=current_version_id == base_version_id,
            )
            if _is_no_content_change(current_version_id, event):
                event["chain_status"] = "CHAIN_NO_CONTENT_CHANGE"
                continue
            event["chain_status"] = (
                "CHAIN_READY_REPLACEMENT" if event["successor_version_id"] else "CHAIN_READY_REPEAL"
            )
            if event["predecessor_effectivity_status"] != "NEVER_EFFECTIVE":
                interval_adjustments.append(
                    {
                        "interval_adjustment_candidate_id": _stable_id(
                            "interval-adjustment", event["transition_candidate_id"], "END"
                        ),
                        "transition_candidate_id": event["transition_candidate_id"],
                        "version_id": current_version_id,
                        "adjustment_type": "END_AT",
                        "valid_from": None,
                        "valid_to": event["effective_date"],
                        "start_bound_state": "UNCHANGED",
                        "end_bound_state": "KNOWN",
                        "legal_basis_action_id": event["action_id"],
                        "verification_status": "CANDIDATE_CHAIN_READY",
                        "normative_gold_eligible": False,
                    }
                )
            current_version_id = event["successor_version_id"]
            if current_version_id is not None:
                interval_adjustments.append(
                    {
                        "interval_adjustment_candidate_id": _stable_id(
                            "interval-adjustment", event["transition_candidate_id"], "START"
                        ),
                        "transition_candidate_id": event["transition_candidate_id"],
                        "version_id": current_version_id,
                        "adjustment_type": "START_AT",
                        "valid_from": event["effective_date"],
                        "valid_to": None,
                        "start_bound_state": "KNOWN",
                        "end_bound_state": "UNKNOWN",
                        "legal_basis_action_id": event["action_id"],
                        "verification_status": "CANDIDATE_CHAIN_READY_END_UNKNOWN",
                        "normative_gold_eligible": False,
                    }
                )

    events = sorted(
        (event for bucket in events_by_provision.values() for event in bucket),
        key=lambda event: (
            event["provision_id"],
            event["effective_date"] or "",
            event["action_id"],
        ),
    )
    for event in events:
        counts[f"chain_status:{event['chain_status']}"] += 1
    counts["transition_candidates"] = len(events)
    counts["successor_version_candidates"] = len(successors)
    counts["interval_adjustment_candidates"] = len(interval_adjustments)

    output_rows = {
        "provision_transition_candidates.jsonl": events,
        "successor_version_candidates.jsonl": [successors[key] for key in sorted(successors)],
        "interval_adjustment_candidates.jsonl": sorted(
            interval_adjustments, key=lambda item: item["interval_adjustment_candidate_id"]
        ),
    }
    temporary_paths = {}
    try:
        for name, rows in output_rows.items():
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=output_dir, delete=False
            ) as file:
                temporary_paths[name] = Path(file.name)
                for row in rows:
                    _write_line(file, row)
                file.flush()
                os.fsync(file.fileno())
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for temporary_path in temporary_paths.values():
            temporary_path.unlink(missing_ok=True)

    run = {
        "schema_version": 1,
        "transition_candidates_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": input_gate["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": input_gate["catalog_sha256"],
        "inputs": input_gate["output_sha256"],
        "status": "SUCCEEDED",
        "counts": dict(sorted(counts.items())),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": {name: _sha256(output_dir / name) for name in _OUTPUTS},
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
    parser.add_argument("reconstruction_dir")
    parser.add_argument("provision_targets_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = build_transition_candidates(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.adjudication_dir,
            args.reconstruction_dir,
            args.provision_targets_dir,
            args.output_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
