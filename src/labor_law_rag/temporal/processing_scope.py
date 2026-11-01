"""Đọc phạm vi temporal từ ledger đã khóa; không mở rộng hay tải nguồn."""

import json
from pathlib import Path

from labor_law_rag.cross_document.domain_scope import (
    load_provision_domain_scope,
    scope_processing_documents,
)
from labor_law_rag.parsing.vbpl import _sha256


def verify_processing_scope(directory: str | Path, catalog_sha256: str, upstream: dict) -> dict:
    """Ràng buộc ledger với input hiện tại trước khi cho phép loại khỏi xử lý."""
    directory = Path(directory)
    run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    if (
        run.get("stage") != "SOURCE_DEPENDENCY_VERIFICATION"
        or run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
    ):
        raise ValueError("temporal processing ledger stage/catalog mismatch")
    inputs = list(run["inputs"].values())
    for item in inputs:
        if _sha256(Path(item["path"])) != item["sha256"]:
            raise ValueError(f"temporal processing input checksum mismatch: {item['path']}")
    for key, name in {
        "identity_documents": "documents.jsonl",
        "structure_candidates": "structure_candidates.jsonl",
        "relations": "document_relation_candidates.jsonl",
        "adjudication_queue": "priority_review_queue.jsonl",
        "adjudication_adjudications.jsonl": "adjudications.jsonl",
        "action_provision_targets": "action_provision_targets.jsonl",
    }.items():
        if key not in upstream:
            continue
        hashes = [item["sha256"] for item in inputs if Path(item["path"]).name == name]
        if hashes != [upstream[key]]:
            raise ValueError(f"temporal processing lineage mismatch: {key}")
    if set(run["output_sha256"]) != {
        "source_dependency_decisions.jsonl",
        "action_processing_decisions.jsonl",
    }:
        raise ValueError("temporal processing ledger outputs are incomplete")
    for name, digest in run["output_sha256"].items():
        if _sha256(directory / name) != digest:
            raise ValueError(f"temporal processing output checksum mismatch: {name}")
    return run


def load_processing_scope(
    directory: str | Path,
    catalog_sha256: str,
    upstream: dict,
    *,
    provision_scope_producer_code_path: str | Path | None = None,
) -> dict:
    """Giữ lõi, phần chưa rõ và ngữ cảnh cùng Điều; dừng nhánh target ngoài phạm vi."""
    directory = Path(directory)
    run = verify_processing_scope(directory, catalog_sha256, upstream)
    inputs = {Path(item["path"]).name: Path(item["path"]) for item in run["inputs"].values()}
    scope_dir = inputs["provision_domain_decisions.jsonl"].parent
    load_provision_domain_scope(
        scope_dir,
        catalog_sha256,
        producer_code_path=provision_scope_producer_code_path,
    )
    documents = scope_processing_documents(scope_dir)
    node_ids = {
        node_id
        for document in documents.values()
        for node_id, required in document["source_node_processing"].items()
        if required
    }
    rows = [
        json.loads(line)
        for line in inputs["provision_domain_decisions.jsonl"].read_text().splitlines()
    ]
    by_id = {row["provision_id"]: row for row in rows}
    for row in rows:
        if row["source_node_candidate_id"] in node_ids:
            parent_id = row["parent_id"]
            seen = {row["provision_id"]}
            while parent_id is not None:
                parent = by_id.get(parent_id)
                if (
                    parent is None
                    or parent_id in seen
                    or parent["document_id"] != row["document_id"]
                ):
                    raise ValueError("temporal processing scope parent is missing or cyclic")
                seen.add(parent_id)
                node_ids.add(parent["source_node_candidate_id"])
                parent_id = parent["parent_id"]
    document_ids = {
        row["document_id"] for row in rows if row["source_node_candidate_id"] in node_ids
    }
    provision_ids = {
        row["provision_id"] for row in rows if row["source_node_candidate_id"] in node_ids
    }
    decisions = [
        json.loads(line)
        for line in (directory / "action_processing_decisions.jsonl").read_text().splitlines()
    ]
    if len({row["source_action_candidate_id"] for row in decisions}) != len(decisions):
        raise ValueError("duplicate temporal processing action")
    action_ids = {
        row["source_action_candidate_id"]
        for row in decisions
        if row["processing_required"] is True
        and "C1" in row["consumers"]
        and row["action_source_decision"] != "REJECTED"
    }
    target_rows = [
        json.loads(line)
        for line in inputs["action_provision_targets.jsonl"].read_text().splitlines()
    ]
    pairs = {
        (row["source_action_candidate_id"], row["target_document_id"])
        for row in target_rows
        if row["source_action_candidate_id"] in action_ids
        and row["target_document_id"] in document_ids
        and (
            not row["candidate_provision_ids"]
            or provision_ids.intersection(row["candidate_provision_ids"])
        )
    }
    verified_source_ids = {
        row["source_action_candidate_id"]
        for row in decisions
        if row["source_action_candidate_id"] in action_ids
        and row["action_source_decision"] == "VERIFIED"
    }
    # Giữ chứng cứ Action đang cần C1; mapping thiếu không mở thêm version target.
    source_evidence_pairs = {
        (row["source_action_candidate_id"], row["target_document_id"])
        for row in target_rows
        if row["source_action_candidate_id"] in verified_source_ids
    } - pairs
    context_only_node_ids = set()
    source_actions = {action_id for action_id, _ in pairs | source_evidence_pairs}
    by_node = {row["source_node_candidate_id"]: row for row in rows}
    for decision in decisions:
        source_id = decision.get("source_node_candidate_id")
        if decision["source_action_candidate_id"] not in source_actions or source_id is None:
            continue
        source = by_node.get(source_id)
        if source is None:
            raise ValueError("temporal action source identity is missing")
        seen = set()
        while source is not None:
            source_id = source["source_node_candidate_id"]
            if source_id in seen:
                raise ValueError("temporal action source parent is cyclic")
            seen.add(source_id)
            if source_id not in node_ids:
                context_only_node_ids.add(source_id)
            parent_id = source["parent_id"]
            if parent_id is None:
                break
            source = by_id.get(parent_id)
            if source is None:
                raise ValueError("temporal action source parent is missing")
    node_ids.update(context_only_node_ids)
    pending_by_document = {}
    for row in decisions:
        if (
            row["source_action_candidate_id"] in action_ids
            and row.get("consumer_resolution_status") == "UNKNOWN"
        ):
            for document_id in row.get("candidate_target_document_ids", []):
                if document_id in document_ids:
                    pending_by_document.setdefault(document_id, set()).add(
                        row["source_action_candidate_id"]
                    )
    return {
        "node_ids": node_ids,
        "context_only_node_ids": context_only_node_ids,
        "document_ids": document_ids,
        "action_pairs": pairs,
        "source_evidence_pairs": source_evidence_pairs,
        "pending_by_document": pending_by_document,
        "binding": {"path": str(directory), "sha256": _sha256(directory / "run.json")},
    }
