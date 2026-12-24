"""Kiểm dependency nguồn và vai trò Action trước khi dựng version/thời gian."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from labor_law_rag.cross_document.action_targets import _DOCUMENT_NUMBER, _normalized_number
from labor_law_rag.cross_document.adjudication import (
    _SAFE_IDENTITIES,
    _atomic_json,
    _atomic_jsonl,
    _verify_review_queue,
    _verify_segment_sources,
)
from labor_law_rag.cross_document.domain_relations import (
    _decision,
    _elements_and_preamble,
    _relation_context_kind,
    _utc_now,
)
from labor_law_rag.cross_document.domain_scope import (
    load_provision_domain_scope,
    scope_processing_documents,
)
from labor_law_rag.cross_document.provision_targets import target_scope_resolved
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.source_text import project_source_segments
from labor_law_rag.parsing.vbpl import _sha256
from labor_law_rag.temporal.promotion import _run, _verified_output

_CORE = {"HDLD_LIFECYCLE", "BHXH_HDLD", "BHTN_TERMINATION"}
_LEGAL_CONTEXT = {"LEGAL_BASIS", "DETAILS_OR_GUIDES", "GUIDES_APPLICATION", "EXPLAINS"}


def _rows(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def _body_evidence(candidate: dict, node: dict, record: dict, cache: dict) -> list[dict]:
    """Đối chiếu tọa độ tham chiếu với node và từng slice raw."""
    text = node.get("direct_content")
    start, end = candidate.get("source_span_start"), candidate.get("source_span_end")
    if (
        not isinstance(text, str)
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(text)
        or text[start:end] != candidate.get("source_span_text")
        or hashlib.sha256(text.encode()).hexdigest() != candidate.get("direct_content_hash")
        or node.get("source_content_sha256") != candidate.get("source_content_hash")
        or node.get("artifact_id") != candidate.get("artifact_id")
        or node.get("source_locator") != candidate.get("artifact_locator")
    ):
        raise ValueError("dependency source content or provenance mismatch")
    if not node.get("direct_content_segments") or node.get("structure_issues"):
        return []
    segments = project_source_segments(node, start, end)
    context_segments = project_source_segments(node, 0, len(text))
    _verify_segment_sources(
        node,
        {
            "artifact_locator": segments[0]["locator"],
            "source_span_start": start,
            "source_span_end": end,
            "source_span_segments": segments,
            "source_context_start": 0,
            "source_context_end": len(text),
            "source_context_segments": context_segments,
        },
        record,
        cache,
    )
    kind, context = _relation_context_kind(text, start, end)
    return [
        {
            "artifact_id": record["artifact_id"],
            "artifact_sha256": record["sha256"],
            "artifact_locator": segments[0]["locator"],
            "source_span_start": start,
            "source_span_end": end,
            "source_span_text": text[start:end],
            "source_span_segments": segments,
            "source_context_text": context,
            "context_relation_type": kind,
        }
    ]


def _metadata_evidence(target: dict, document: dict, record: dict, cache: dict) -> list[dict]:
    """Metadata chỉ đề xuất cặp; loại và chiều lấy từ toàn văn chính thức."""
    artifact_id = record["artifact_id"]
    if artifact_id not in cache:
        path = Path(record["storage_path"])
        if path.suffix != ".json":
            return []
        data = json.loads(path.read_text(encoding="utf-8")).get("data")
        if not isinstance(data, dict) or str(data.get("id")) != document.get("external_id"):
            raise ValueError("dependency source artifact identity mismatch")
        content = (data.get("documentContent") or {}).get("content")
        cache[artifact_id] = (
            _elements_and_preamble(content) if isinstance(content, str) else ([], set())
        )
    elements, preamble = cache[artifact_id]
    number = _normalized_number(target.get("number_normalized"))
    evidence = []
    for element in elements:
        text = element["text"]
        for match in _DOCUMENT_NUMBER.finditer(text):
            if _normalized_number(match.group()) != number:
                continue
            kind, context = _relation_context_kind(text, match.start(), match.end())
            evidence.append(
                {
                    "artifact_id": artifact_id,
                    "artifact_sha256": record["sha256"],
                    "artifact_locator": f"$.data.documentContent.content.html_elements[{element['index']}]",
                    "source_span_start": match.start(),
                    "source_span_end": match.end(),
                    "source_span_text": match.group(),
                    "source_context_text": context,
                    "context_relation_type": kind,
                    "source_evidence_kind": "DOCUMENT_PREAMBLE"
                    if element["index"] in preamble
                    else "DOCUMENT_BODY_REFERENCE",
                }
            )
    return evidence


def _dependency_consumers(
    source_domains: set[str], target_domains: set[str], kind: str | None
) -> list[str]:
    """Giữ phạm vi chưa rõ và lệnh từ ngoài lõi có thể tác động vào lõi."""
    consumers = {"C1"} if source_domains & (_CORE | {"UNKNOWN"}) else set()
    if target_domains & (_CORE | {"UNKNOWN"}) and kind in {
        None,
        "AMENDS",
        "REPEALS",
        "REPLACES",
        "CORRECTS",
    }:
        consumers.update({"C1", "B0"})
    return sorted(consumers)


def _action_consumers(
    item: dict,
    decision: dict,
    targets: list[dict],
    node_consumers: dict[str, set[str]],
) -> dict:
    """Chỉ dừng Action có đích hoàn chỉnh và không còn consumer cần nó."""
    consumers = node_consumers.get(item["asserting_node_candidate_id"], {"C1", "B0"}) & {"B0"}
    pending = decision["decision"] not in {"VERIFIED", "REJECTED"}
    if decision["decision"] == "REJECTED":
        consumers.clear()
        reason = "REJECTED_NON_EXECUTED_ACTION"
    else:
        if not targets:
            pending = True
        if any(
            match.get("match_status") == "NO_SNAPSHOT_DOCUMENT_NUMBER"
            for match in item.get("number_matches") or []
        ):
            pending = True
        for target in targets:
            if not target_scope_resolved(target):
                pending = True
            ids = [
                nid
                for ref in target["parsed_references"]
                for nid in ref["source_node_candidate_ids"]
            ]
            ids.extend(
                nid
                for anchor in target["addition_anchors"]
                for nid in anchor["source_node_candidate_ids"]
            )
            ids.extend(target.get("scope_node_candidate_ids", []))
            if not ids:
                pending = True
            for node_id in ids:
                if node_id not in node_consumers:
                    pending = True
                consumers.update(node_consumers.get(node_id, {"C1", "B0"}))
        if pending:
            consumers.update({"C1", "B0"})
        reason = (
            "UNRESOLVED_ACTION_OR_TARGET"
            if pending
            else ("REQUIRED_BY_CONSUMER" if consumers else "OUT_OF_SCOPE_NO_REQUIRED_CONSUMER")
        )
    return {
        "consumers": sorted(consumers),
        "processing_required": bool(consumers),
        "consumer_resolution_status": "UNKNOWN" if pending else "RESOLVED",
        "processing_reason": reason,
    }


def _scope_node_consumers(decisions: list[dict], processing: dict) -> dict:
    """Tái dùng cùng phân hoạch consumer cho ledger và quan hệ thuộc phạm vi đó."""
    # Target cấp Điều bao phủ hậu duệ, nhưng phần B0 không tự trở thành domain C1.
    prefix_consumers = defaultdict(set)
    for row in decisions:
        own = (
            {"C1"}
            if row["domain_decision"] in _CORE
            else {"C1", "B0"}
            if row["domain_decision"] == "UNKNOWN"
            else set()
        )
        if processing[row["document_id"]]["source_node_processing"][
            row["source_node_candidate_id"]
        ]:
            own.add("B0")
        path = tuple(row["path_raw"])
        for i in range(1, len(path) + 1):
            prefix_consumers[row["document_id"], path[:i]].update(own)
    return {
        r["source_node_candidate_id"]: prefix_consumers[r["document_id"], tuple(r["path_raw"])]
        for r in decisions
    }


def _verify_target_lineage(
    run: dict,
    queue: Path,
    adjudication: Path,
    structure: Path,
    identity: Path,
    relations: Path,
    scope: Path,
) -> None:
    """Không ghép target của queue hay ảnh chụp cấu trúc khác dù cùng catalog."""
    upstream = {
        "adjudication_queue": queue,
        "adjudication_adjudications.jsonl": adjudication / "adjudications.jsonl",
        "structure_candidates": structure / "structure_candidates.jsonl",
        "structure_status": structure / "document_parse_status.jsonl",
        "identity_documents": identity / "documents.jsonl",
        "relations": relations / "document_relation_candidates.jsonl",
    }
    inputs = run.get("inputs") or {}
    for key, path in upstream.items():
        if inputs.get(key) != _sha256(path):
            raise ValueError(f"provision target upstream lineage mismatch: {key}")
    for key, path in {
        "adjudication_rule_assisted_decisions.jsonl": adjudication
        / "rule_assisted_decisions.jsonl",
        "adjudication_provision_scope_run_sha256": scope / "run.json",
    }.items():
        if key in inputs and inputs[key] != _sha256(path):
            raise ValueError(f"provision target upstream lineage mismatch: {key}")


def build_dependency_verification(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    provision_scope_dir: str | Path,
    adjudication_dir: str | Path,
    provision_targets_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Kiểm nguồn/endpoint và ghi ledger, không cấp quyền dùng normative."""
    started = _utc_now()
    catalog, catalog_hash = load_catalog(catalog_path)
    identity, structure, relations, scope, adjudication, targets, output = map(
        Path,
        (
            identity_dir,
            structure_dir,
            relations_dir,
            provision_scope_dir,
            adjudication_dir,
            provision_targets_dir,
            output_dir,
        ),
    )
    scope_run = load_provision_domain_scope(scope, catalog_hash)
    queue = adjudication / "priority_review_queue.jsonl"
    _verify_review_queue(queue)
    inputs = {"catalog": {"path": str(catalog_path), "sha256": catalog_hash}}
    inputs[str(queue)] = {"path": str(queue), "sha256": _sha256(queue)}
    for directory, receipt_name, names in (
        (identity, "run.json", ["documents.jsonl"]),
        (structure, "run.json", ["structure_candidates.jsonl"]),
        (relations, "run.json", ["document_relation_candidates.jsonl"]),
        (scope, "run.json", list(scope_run["output_sha256"])),
        (adjudication, "decision_run.json", ["adjudications.jsonl"]),
        (targets, "run.json", ["action_provision_targets.jsonl"]),
    ):
        run = _run(directory / receipt_name, receipt_name)
        if directory == targets:
            _verify_target_lineage(run, queue, adjudication, structure, identity, relations, scope)
        if directory == adjudication:
            if run.get("queue_sha256") != _sha256(queue):
                raise ValueError("dependency adjudication queue mismatch")
        elif run.get("catalog_sha256") != catalog_hash:
            raise ValueError("dependency inputs do not share a catalog")
        for name in [receipt_name, *names]:
            path = directory / name
            digest = (
                _sha256(path) if name == receipt_name else _verified_output(directory, run, name)
            )
            inputs[str(path)] = {"path": str(path), "sha256": digest}
    structure_run = _run(structure / "run.json", "structure")
    manifest_path = Path(structure_run["manifest_path"])
    if _sha256(manifest_path) != structure_run["manifest_sha256"]:
        raise ValueError("dependency source manifest checksum mismatch")
    inputs[str(manifest_path)] = {"path": str(manifest_path), "sha256": _sha256(manifest_path)}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = {r["artifact_id"]: r for r in manifest["artifacts"]}
    checked = set()

    def source_record(artifact_id):
        record = records[artifact_id]
        if artifact_id not in checked:
            if (
                record.get("quality_status") != "PASSED"
                or _sha256(Path(record["storage_path"])) != record["sha256"]
            ):
                raise ValueError(f"dependency raw source is not verified: {artifact_id}")
            checked.add(artifact_id)
        return record

    documents = {}
    for row in _rows(identity / "documents.jsonl"):
        if row["document_id"] not in documents or row.get("is_canonical"):
            documents[row["document_id"]] = row
    decisions = list(_rows(scope / "provision_domain_decisions.jsonl"))
    by_node = {r["source_node_candidate_id"]: r for r in decisions}
    processing = scope_processing_documents(scope)
    nodes = {r["node_candidate_id"]: r for r in _rows(structure / "structure_candidates.jsonl")}
    candidates = list(_rows(relations / "document_relation_candidates.jsonl"))
    candidates += list(_rows(scope / "source_dependency_candidates.jsonl"))
    metadata_cache, span_cache = {}, {}
    dependency_rows, boundary = [], set()
    for candidate in candidates:
        source_id, target_id = candidate["source_document_id"], candidate.get("target_document_id")
        source, target = documents[source_id], documents.get(target_id)
        source_record(source["artifact_id"])
        if target is not None:
            source_record(target["artifact_id"])
        node_id = candidate.get("source_node_candidate_id")
        if node_id:
            node = nodes[node_id]
            evidence = _body_evidence(
                candidate, node, source_record(node["artifact_id"]), span_cache
            )
            source_domain = by_node[node_id]["domain_decision"]
            source_core = source_domain in _CORE
            source_domains = {source_domain}
        else:
            evidence = (
                _metadata_evidence(
                    target, source, source_record(source["artifact_id"]), metadata_cache
                )
                if target
                else []
            )
            source_core = bool(set(processing[source_id]["counts"]) & _CORE)
            source_domains = set(processing[source_id]["counts"])
        status, verified, selected = _decision(candidate, evidence, [])
        if source.get("identity_status") not in _SAFE_IDENTITIES or (
            target and target.get("identity_status") not in _SAFE_IDENTITIES
        ):
            status, verified, selected = "CONFLICT_ENDPOINT_IDENTITY", False, None
        if target is None:
            status, verified, selected = "NEEDS_ENDPOINT", False, None
        elif node_id and _normalized_number(candidate["source_span_text"]) != _normalized_number(
            target.get("number_normalized")
        ):
            status, verified, selected = "NEEDS_ENDPOINT_NUMBER_SOURCE", False, None
        kind = selected["context_relation_type"] if selected else None
        legal_dependency = (
            verified
            and source_core
            and kind in _LEGAL_CONTEXT
            and (
                node_id is not None
                or (
                    selected is not None
                    and selected.get("source_evidence_kind") == "DOCUMENT_PREAMBLE"
                )
            )
        )
        if legal_dependency:
            boundary.add(target_id)
        dependency_rows.append(
            {
                "relation_candidate_id": candidate["relation_candidate_id"],
                "source_document_id": source_id,
                "target_document_id": target_id,
                "source_node_candidate_id": node_id,
                "verification_status": "VERIFIED"
                if verified
                else "CONFLICT"
                if status.startswith("CONFLICT")
                else "UNKNOWN",
                "verification_reason": status,
                "relation_type": kind,
                "review_evidence": selected,
                "consumers": _dependency_consumers(
                    source_domains,
                    set(processing.get(target_id, {}).get("counts", {"UNKNOWN": 1})),
                    kind,
                ),
                "legal_dependency_source_verified": bool(legal_dependency),
                "applicability_status": "UNKNOWN",
                "normative_graph_eligible": False,
            }
        )
    node_consumers = _scope_node_consumers(decisions, processing)
    adjudicated = {r["subject_id"]: r for r in _rows(adjudication / "adjudications.jsonl")}
    target_rows = defaultdict(list)
    for row in _rows(targets / "action_provision_targets.jsonl"):
        target_rows[row["source_action_candidate_id"]].append(row)
    action_rows = []
    for item in _rows(queue):
        if item["subject_type"] != "LEGISLATIVE_ACTION_CANDIDATE":
            continue
        decision = adjudicated[item["subject_id"]]
        action_rows.append(
            {
                "source_action_candidate_id": item["subject_id"],
                "source_adjudication_id": decision["adjudication_id"],
                "source_node_candidate_id": item["asserting_node_candidate_id"],
                "candidate_target_document_ids": item["candidate_target_document_ids"],
                "action_source_decision": decision["decision"],
                **_action_consumers(
                    item, decision, target_rows[item["subject_id"]], node_consumers
                ),
                "normative_transition_eligible": False,
            }
        )
    output.mkdir(parents=True, exist_ok=True)
    _atomic_jsonl(output / "source_dependency_decisions.jsonl", dependency_rows)
    _atomic_jsonl(output / "action_processing_decisions.jsonl", action_rows)
    run = {
        "stage": "SOURCE_DEPENDENCY_VERIFICATION",
        "schema_version": 1,
        "status": "SUCCEEDED",
        "catalog_sha256": catalog_hash,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "inputs": inputs,
        "code_sha256": _sha256(Path(__file__)),
        "started_at": started,
        "ended_at": _utc_now(),
        "verification_method": "AUTOMATED_SOURCE_SPAN_AND_ENDPOINT_CHECKS",
        "responsible_person": "Trần Phúc Toàn",
        "counts": {
            "dependencies": dict(Counter(r["verification_status"] for r in dependency_rows)),
            "dependency_reasons": dict(Counter(r["verification_reason"] for r in dependency_rows)),
            "actions": dict(Counter(r["processing_reason"] for r in action_rows)),
            "consumers": dict(Counter(c for r in action_rows for c in r["consumers"])),
            "legal_dependency_documents": len(boundary),
            "raw_artifacts_checked": len(checked),
        },
        "output_sha256": {
            name: _sha256(output / name)
            for name in ("source_dependency_decisions.jsonl", "action_processing_decisions.jsonl")
        },
    }
    _atomic_json(output / "run.json", run)
    return run


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "catalog",
        "identity",
        "structure",
        "relations",
        "scope",
        "adjudication",
        "targets",
        "output",
    ):
        parser.add_argument(name)
    args = parser.parse_args(argv)
    print(json.dumps(build_dependency_verification(*vars(args).values()), ensure_ascii=False))


if __name__ == "__main__":
    main()
