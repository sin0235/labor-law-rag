"""Suy ra phạm vi miền lao động từ tiêu đề chính thức và hành vi lập pháp đã xác minh."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256
from labor_law_rag.temporal.promotion import (
    _atomic_outputs,
    _load_selected,
    _run,
    _verified_output,
)

_TITLE_TERMS = (
    "an toàn lao động",
    "an toàn, vệ sinh lao động",
    "bảo hiểm thất nghiệp",
    "bảo hiểm xã hội",
    "bệnh nghề nghiệp",
    "bộ luật lao động",
    "công đoàn",
    "đăng ký lao động",
    "điều kiện lao động",
    "hợp đồng lao động",
    "kỷ luật lao động",
    "lao động hợp đồng",
    "lao động nước ngoài",
    "lao động việt nam",
    "người lao động",
    "người sử dụng lao động",
    "nội quy lao động",
    "pháp luật lao động",
    "quan hệ lao động",
    "sử dụng lao động",
    "tai nạn lao động",
    "thanh tra lao động",
    "thị trường lao động",
    "thỏa ước lao động tập thể",
    "thương lượng tập thể",
    "thời giờ làm việc",
    "thời giờ nghỉ ngơi",
    "tiền công",
    "tiền lương",
    "tranh chấp lao động",
    "việc làm",
    "vệ sinh lao động",
    "y tế lao động",
)
_AGENCY_PATTERNS = (
    re.compile(r"(?:bộ trưởng\s+)?bộ\s+lao động\s*[-–—]\s*thương binh và xã hội"),
    re.compile(r"ngành\s+lao động\s*[-–—]\s*thương binh và xã hội"),
)
_PROVISION_SCOPE_TERMS = (
    "cán bộ",
    "công chức",
    "giáo dục nghề nghiệp",
    "phạm nhân",
    "vị trí việc làm",
    "viên chức",
)
_TEXT_SCOPE_BLOCKING_TITLE_TERMS = (
    "bảo hiểm y tế",
    "chuyển biên chế",
    "chức danh nghề nghiệp",
    "kinh phí",
    "mã số và tiêu chuẩn",
    "ngạch viên chức",
    "quản lý công chức",
    "quy chế phân công",
    "tiêu chuẩn nghiệp vụ",
    "vị trí việc làm",
)
_WEAK_STRUCTURAL_CONTEXT_TERMS = {"người lao động", "tiền công", "tiền lương"}
_SAFE_IDENTITIES = {
    "UNIQUE_NUMBER",
    "UNIQUE_COMPOSITE_KEY",
    "EXACT_DUPLICATE",
    "COMPOSITE_KEY_MATCH",
}
_OUTPUTS = (
    "domain_documents.jsonl",
    "verified_action_domain_decisions.jsonl",
    "promoted_transition_domain_decisions.jsonl",
    "provision_domain_decisions.jsonl",
    "domain_normative_provision_versions.jsonl",
    "domain_normative_effectivity_intervals.jsonl",
    "domain_normative_legislative_actions.jsonl",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _strong_title_terms(title: str) -> list[str]:
    normalized = " ".join(title.casefold().split())
    for pattern in _AGENCY_PATTERNS:
        normalized = pattern.sub(" ", normalized)
    normalized = normalized.replace("vị trí việc làm", " ")
    return sorted(term for term in _TITLE_TERMS if re.search(rf"\b{re.escape(term)}\b", normalized))


def _requires_provision_scope(title: str) -> bool:
    normalized = " ".join(title.casefold().split())
    return any(term in normalized for term in _PROVISION_SCOPE_TERMS)


def _provision_content_terms(text: str, document_title: str = "") -> list[str]:
    terms = _strong_title_terms(text)
    normalized_title = " ".join(document_title.casefold().split())
    if any(term in normalized_title for term in _TEXT_SCOPE_BLOCKING_TITLE_TERMS):
        return []
    public_context = any(term in normalized_title for term in ("cán bộ", "công chức", "viên chức"))
    worker_context = any(
        term in normalized_title for term in ("công nhân", "lao động hợp đồng", "người lao động")
    )
    title_terms = _strong_title_terms(document_title)
    if (
        public_context
        and not worker_context
        and title_terms
        and set(title_terms)
        <= {
            "tiền công",
            "tiền lương",
        }
    ):
        return []
    if (_requires_provision_scope(text) or _requires_provision_scope(document_title)) and set(
        terms
    ) <= {"tiền công", "tiền lương"}:
        return []
    return terms


def _provision_domain_decision(
    whole_document: bool, action_ids: list[str], matched_terms: list[str]
) -> tuple[str, bool]:
    if action_ids:
        return "IN_SCOPE_VERIFIED_ACTION_PATH", True
    if whole_document:
        return "IN_SCOPE_WHOLE_DOCUMENT_ANCHOR", True
    if matched_terms:
        return "IN_SCOPE_PROVISION_TEXT_SOURCE", True
    return "UNRESOLVED_PROVISION_SCOPE", False


def _structural_context_source(
    provision: dict, decisions_by_id: dict[str, dict], document_title: str
) -> str | None:
    title_terms = set(_strong_title_terms(document_title)) - _WEAK_STRUCTURAL_CONTEXT_TERMS
    if not title_terms and "giáo dục nghề nghiệp" not in document_title.casefold():
        return None
    parent_id = provision.get("parent_id")
    seen = set()
    while isinstance(parent_id, str) and parent_id not in seen:
        seen.add(parent_id)
        parent = decisions_by_id.get(parent_id)
        if parent is None:
            return None
        if (
            parent.get("domain_decision") == "IN_SCOPE_PROVISION_TEXT_SOURCE"
            and set(parent.get("matched_content_terms", ())) - _WEAK_STRUCTURAL_CONTEXT_TERMS
        ):
            return parent_id
        parent_id = parent.get("parent_id")
    return None


def _transition_domain_decision(
    source_backed: bool, target_anchor: bool, matched_terms: list[str]
) -> tuple[str, bool]:
    if source_backed:
        return "IN_SCOPE_SOURCE_BACKED", True
    if target_anchor and matched_terms:
        return "IN_SCOPE_TARGET_PROVISION_SOURCE", True
    if matched_terms:
        return "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION", False
    return "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED", False


def _source_backed_closure(
    anchors: dict[str, dict], actions: list[dict]
) -> tuple[dict[str, dict], set[str]]:
    """Chỉ đưa vào các hành vi tác động trực tiếp đến văn bản miền đáng tin cậy."""

    documents = {document_id: evidence | {"hop": 0} for document_id, evidence in anchors.items()}
    included_actions = set()
    for action in actions:
        source_id = action["source_document_id"]
        target_id = action["target_document_id"]
        if target_id not in anchors:
            continue
        included_actions.add(action["action_id"])
        if source_id not in documents:
            documents[source_id] = {
                "basis": "VERIFIED_ACTION_TO_DOMAIN_ANCHOR",
                "hop": 1,
                "parent_document_id": target_id,
                "parent_action_id": action["action_id"],
            }
    return documents, included_actions


def _required_seed_candidates(catalog: dict) -> set[str]:
    candidates = set()
    for artifact in catalog.get("artifacts", []):
        if artifact.get("selection_reason") != "required_seed" or artifact.get("source") != "vbpl":
            continue
        match = re.search(r"/doc/([0-9]+)(?:$|[/?])", artifact.get("url", ""))
        if match:
            candidates.add(f"vbpl:{match[1]}")
    return candidates


def build_domain_scope(
    catalog_path: str | Path,
    identity_dir: str | Path,
    adjudication_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Ghi quyết định miền lao động mà không dùng bao đóng quan hệ khởi tạo làm bằng chứng."""

    started_at = _utc_now()
    identity_dir = Path(identity_dir)
    adjudication_dir = Path(adjudication_dir)
    reconstruction_dir = Path(reconstruction_dir)
    promotion_dir = Path(promotion_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    catalog, catalog_sha256 = load_catalog(catalog_path)

    identity_run = _run(identity_dir / "run.json", "identity run")
    adjudication_run = _run(adjudication_dir / "run.json", "adjudication run")
    reconstruction_run = _run(reconstruction_dir / "run.json", "reconstruction run")
    promotion_run = _run(promotion_dir / "run.json", "promotion run")
    if {
        identity_run.get("catalog_sha256"),
        adjudication_run.get("catalog_sha256"),
        reconstruction_run.get("catalog_sha256"),
        promotion_run.get("catalog_sha256"),
    } != {catalog_sha256}:
        raise ValueError("domain scope inputs do not share one catalog snapshot")

    input_checksums = {
        "identity_documents": _verified_output(identity_dir, identity_run, "documents.jsonl"),
        "adjudication_queue": _verified_output(
            adjudication_dir, adjudication_run, "priority_review_queue.jsonl"
        ),
        "reconstruction_legislative_actions.jsonl": _verified_output(
            reconstruction_dir, reconstruction_run, "legislative_actions.jsonl"
        ),
        "reconstruction_provision_identities.jsonl": _verified_output(
            reconstruction_dir, reconstruction_run, "provision_identities.jsonl"
        ),
        "reconstruction_provision_versions.jsonl": _verified_output(
            reconstruction_dir, reconstruction_run, "provision_versions.jsonl"
        ),
        "promotion_normative_legislative_actions.jsonl": _verified_output(
            promotion_dir, promotion_run, "normative_legislative_actions.jsonl"
        ),
        "promotion_normative_provision_versions.jsonl": _verified_output(
            promotion_dir, promotion_run, "normative_provision_versions.jsonl"
        ),
        "promotion_normative_effectivity_intervals.jsonl": _verified_output(
            promotion_dir, promotion_run, "normative_effectivity_intervals.jsonl"
        ),
        "promotion_transition_promotion_decisions.jsonl": _verified_output(
            promotion_dir, promotion_run, "transition_promotion_decisions.jsonl"
        ),
    }
    if (
        reconstruction_run.get("inputs", {}).get("identity_documents")
        != input_checksums["identity_documents"]
        or reconstruction_run.get("inputs", {}).get("adjudication_queue")
        != input_checksums["adjudication_queue"]
        or promotion_run.get("inputs", {}).get("reconstruction_legislative_actions.jsonl")
        != input_checksums["reconstruction_legislative_actions.jsonl"]
    ):
        raise ValueError("domain scope inputs are not provenance-compatible")

    identity_rows = _load_selected(identity_dir / "documents.jsonl", "document_id")
    identity_by_id = {row["document_id"]: row for row in identity_rows}
    required_candidates = _required_seed_candidates(catalog)
    anchors = {}
    anchor_counts = Counter()
    for document in identity_rows:
        if document.get("identity_status") not in _SAFE_IDENTITIES:
            continue
        terms = _strong_title_terms(document.get("title") or "")
        required = document.get("document_candidate_id") in required_candidates
        if not required and not terms:
            continue
        bases = []
        if required:
            bases.append("CURATED_REQUIRED_SEED")
            anchor_counts["CURATED_REQUIRED_SEED"] += 1
        if terms:
            bases.append("OFFICIAL_TITLE_TERMS")
            anchor_counts["OFFICIAL_TITLE_TERMS"] += 1
        anchors[document["document_id"]] = {
            "basis": "+".join(bases),
            "matched_title_terms": terms,
            "artifact_id": document.get("artifact_id"),
            "artifact_locator": document.get("artifact_locator"),
        }

    reconstructed_actions = _load_selected(
        reconstruction_dir / "legislative_actions.jsonl", "action_id"
    )
    source_candidate_ids = {row["source_action_candidate_id"] for row in reconstructed_actions}
    review_items = _load_selected(
        adjudication_dir / "priority_review_queue.jsonl", "subject_id", source_candidate_ids
    )
    item_by_subject = {row["subject_id"]: row for row in review_items}
    action_edges = []
    for action in reconstructed_actions:
        item = item_by_subject.get(action["source_action_candidate_id"])
        if item is None:
            raise ValueError(f"missing action review item: {action['source_action_candidate_id']}")
        action_edges.append(
            {
                "action_id": action["action_id"],
                "source_action_candidate_id": action["source_action_candidate_id"],
                "source_document_id": item["asserting_document"]["document_id"],
                "target_document_id": action["target_entity_id"],
            }
        )
    transition_anchors = {
        document_id: evidence
        for document_id, evidence in anchors.items()
        if not _requires_provision_scope(identity_by_id[document_id].get("title") or "")
    }
    domain_documents, domain_action_ids = _source_backed_closure(transition_anchors, action_edges)
    for document_id, evidence in anchors.items():
        domain_documents.setdefault(document_id, evidence | {"hop": 0})

    document_rows = []
    for document_id, evidence in sorted(domain_documents.items()):
        document = identity_by_id.get(document_id)
        if document is None:
            raise ValueError(f"missing domain document identity: {document_id}")
        document_rows.append(
            {
                "document_id": document_id,
                "document_candidate_id": document.get("document_candidate_id"),
                "number": document.get("number_normalized"),
                "title": document.get("title"),
                **evidence,
                "verification_status": "SOURCE_BACKED_DOMAIN_ELIGIBLE",
                "labor_domain_eligible": True,
                "normative_gold_eligible": False,
            }
        )

    action_decisions = []
    for edge in sorted(action_edges, key=lambda row: row["action_id"]):
        eligible = edge["action_id"] in domain_action_ids
        action_decisions.append(
            edge
            | {
                "domain_decision": (
                    "IN_SCOPE_SOURCE_BACKED" if eligible else "UNRESOLVED_NO_SOURCE_PATH"
                ),
                "labor_domain_eligible": eligible,
                "normative_gold_eligible": False,
            }
        )

    promoted_actions = _load_selected(
        promotion_dir / "normative_legislative_actions.jsonl", "action_id"
    )
    promotion_decisions = _load_selected(
        promotion_dir / "transition_promotion_decisions.jsonl", "action_id"
    )
    transition_by_action = {row["action_id"]: row for row in promotion_decisions}
    transition_version_ids = {
        version_id
        for action in promoted_actions
        for version_id in (action.get("creates_version_id"), action.get("ends_version_id"))
        if isinstance(version_id, str)
    }
    all_promoted_versions = _load_selected(
        promotion_dir / "normative_provision_versions.jsonl",
        "version_id",
        transition_version_ids,
    )
    found_version_ids = {row["version_id"] for row in all_promoted_versions}
    all_reconstructed_versions = _load_selected(
        reconstruction_dir / "provision_versions.jsonl",
        "version_id",
        transition_version_ids - found_version_ids,
    )
    transition_version_by_id = {
        row["version_id"]: row for row in [*all_promoted_versions, *all_reconstructed_versions]
    }
    if set(transition_version_by_id) != transition_version_ids:
        missing = sorted(transition_version_ids - set(transition_version_by_id))
        raise ValueError(f"missing promoted transition versions: {missing[:3]}")

    transition_review = {}
    for action in promoted_actions:
        versions = [
            transition_version_by_id[version_id]
            for version_id in (action.get("creates_version_id"), action.get("ends_version_id"))
            if isinstance(version_id, str)
        ]
        target_provision_ids = sorted({version["provision_id"] for version in versions})
        target_document_id = action["target_entity_id"]
        target_document = identity_by_id.get(target_document_id)
        if target_document is None:
            raise ValueError(f"missing transition target document: {target_document_id}")
        matched_terms = sorted(
            {
                term
                for version in versions
                for term in _provision_content_terms(
                    version.get("text_normalized") or "", target_document.get("title") or ""
                )
            }
        )
        decision, eligible = _transition_domain_decision(
            action["action_id"] in domain_action_ids,
            target_document_id in anchors,
            matched_terms,
        )
        transition_review[action["action_id"]] = {
            "domain_decision": decision,
            "labor_domain_eligible": eligible,
            "target_provision_ids": target_provision_ids,
            "matched_target_content_terms": matched_terms,
        }
        if eligible:
            domain_action_ids.add(action["action_id"])

    for row in action_decisions:
        review = transition_review.get(row["action_id"])
        if review and review["labor_domain_eligible"]:
            row["domain_decision"] = review["domain_decision"]
            row["labor_domain_eligible"] = True

    transition_decisions = []
    for action in sorted(promoted_actions, key=lambda row: row["action_id"]):
        promotion = transition_by_action.get(action["action_id"])
        if promotion is None:
            raise ValueError(f"missing promotion decision: {action['action_id']}")
        review = transition_review[action["action_id"]]
        transition_decisions.append(
            {
                "transition_candidate_id": promotion["transition_candidate_id"],
                "action_id": action["action_id"],
                "source_action_candidate_id": action["source_action_candidate_id"],
                **review,
                "normative_transition_eligible": True,
                "normative_gold_eligible": False,
            }
        )

    domain_normative_actions = [
        action
        | {
            "domain_decision": "IN_SCOPE_VERIFIED_ACTION_PATH",
            "labor_domain_eligible": True,
            "normative_gold_eligible": False,
        }
        for action in promoted_actions
        if action["action_id"] in domain_action_ids
    ]
    selected_version_ids = {
        version_id
        for action in domain_normative_actions
        for version_id in (action.get("creates_version_id"), action.get("ends_version_id"))
        if isinstance(version_id, str)
    }
    version_by_id = {
        version_id: transition_version_by_id[version_id] for version_id in selected_version_ids
    }

    action_ids_by_provision: dict[str, set[str]] = {}
    for action in domain_normative_actions:
        action_id = action["action_id"]
        provision_ids = {action["asserted_by_provision_id"]}
        provision_ids.update(
            version_by_id[version_id]["provision_id"]
            for version_id in (action.get("creates_version_id"), action.get("ends_version_id"))
            if isinstance(version_id, str)
        )
        for provision_id in provision_ids:
            action_ids_by_provision.setdefault(provision_id, set()).add(action_id)

    provision_identity_path = reconstruction_dir / "provision_identities.jsonl"
    anchor_provisions = _load_selected(provision_identity_path, "document_id", set(anchors))
    provision_by_id = {row["provision_id"]: row for row in anchor_provisions}
    missing_action_provisions = set(action_ids_by_provision) - set(provision_by_id)
    for row in _load_selected(provision_identity_path, "provision_id", missing_action_provisions):
        provision_by_id[row["provision_id"]] = row
    if set(action_ids_by_provision) - set(provision_by_id):
        missing = sorted(set(action_ids_by_provision) - set(provision_by_id))
        raise ValueError(f"missing domain action provisions: {missing[:3]}")

    mixed_document_ids = set(anchors) - set(transition_anchors)
    mixed_provision_ids = {
        row["provision_id"] for row in anchor_provisions if row["document_id"] in mixed_document_ids
    }
    provision_terms: dict[str, set[str]] = {}
    for version in _load_selected(
        reconstruction_dir / "provision_versions.jsonl",
        "provision_id",
        mixed_provision_ids,
    ):
        document_id = provision_by_id[version["provision_id"]]["document_id"]
        terms = _provision_content_terms(
            version.get("text_normalized") or "",
            identity_by_id[document_id].get("title") or "",
        )
        if terms:
            provision_terms.setdefault(version["provision_id"], set()).update(terms)
    for version in version_by_id.values():
        provision = provision_by_id.get(version["provision_id"])
        document_title = (
            identity_by_id[provision["document_id"]].get("title") or "" if provision else ""
        )
        terms = _provision_content_terms(version.get("text_normalized") or "", document_title)
        if terms:
            provision_terms.setdefault(version["provision_id"], set()).update(terms)

    provision_decisions = []
    for provision_id, provision in sorted(provision_by_id.items()):
        action_ids = sorted(action_ids_by_provision.get(provision_id, set()))
        matched_terms = sorted(provision_terms.get(provision_id, set()))
        decision, eligible = _provision_domain_decision(
            provision["document_id"] in transition_anchors,
            action_ids,
            matched_terms,
        )
        provision_decisions.append(
            {
                **provision,
                "domain_decision": decision,
                "domain_action_ids": action_ids,
                "matched_content_terms": matched_terms,
                "labor_domain_eligible": eligible,
                "normative_gold_eligible": False,
            }
        )

    decisions_by_id = {row["provision_id"]: row for row in provision_decisions}
    for row in provision_decisions:
        if row["domain_decision"] != "UNRESOLVED_PROVISION_SCOPE":
            continue
        document_title = identity_by_id[row["document_id"]].get("title") or ""
        context_source = _structural_context_source(row, decisions_by_id, document_title)
        if context_source is not None:
            row.update(
                {
                    "domain_decision": "IN_SCOPE_STRUCTURAL_CONTEXT",
                    "domain_context_provision_id": context_source,
                    "domain_review_basis": "STRONG_ANCESTOR_AND_DOCUMENT_CONTEXT",
                    "labor_domain_eligible": True,
                }
            )
        else:
            row.update(
                {
                    "domain_decision": "OUT_OF_SCOPE_PROVISION_REVIEWED",
                    "domain_review_basis": "NO_DIRECT_OR_STRONG_STRUCTURAL_LABOR_NEXUS",
                    "labor_domain_eligible": False,
                }
            )

    domain_normative_versions = [
        version_by_id[version_id]
        | {
            "domain_decision": "IN_SCOPE_VERIFIED_ACTION_PATH",
            "labor_domain_eligible": True,
            "normative_transition_eligible": True,
            "normative_gold_eligible": False,
        }
        for version_id in sorted(selected_version_ids)
    ]
    domain_normative_intervals = [
        interval
        | {
            "domain_decision": "IN_SCOPE_VERIFIED_ACTION_PATH",
            "labor_domain_eligible": True,
            "normative_transition_eligible": True,
            "normative_gold_eligible": False,
        }
        for interval in _load_selected(
            promotion_dir / "normative_effectivity_intervals.jsonl",
            "version_id",
            selected_version_ids,
        )
    ]
    if selected_version_ids - {row["version_id"] for row in domain_normative_intervals}:
        raise ValueError("domain transition version is missing a verified effectivity interval")

    output_rows = {
        "domain_documents.jsonl": document_rows,
        "verified_action_domain_decisions.jsonl": action_decisions,
        "promoted_transition_domain_decisions.jsonl": transition_decisions,
        "provision_domain_decisions.jsonl": provision_decisions,
        "domain_normative_provision_versions.jsonl": domain_normative_versions,
        "domain_normative_effectivity_intervals.jsonl": domain_normative_intervals,
        "domain_normative_legislative_actions.jsonl": domain_normative_actions,
    }
    _atomic_outputs(output_dir, output_rows)
    counts = Counter(
        f"promoted_transition_domain:{row['domain_decision']}" for row in transition_decisions
    )
    counts.update(
        {
            "anchor_documents": len(anchors),
            "transition_anchor_documents": len(transition_anchors),
            "domain_documents": len(document_rows),
            "verified_action_domain_decisions": len(action_decisions),
            "verified_actions_in_domain": len(domain_action_ids),
            "promoted_transition_domain_decisions": len(transition_decisions),
            "provision_domain_decisions": len(provision_decisions),
            "domain_normative_provision_versions": len(domain_normative_versions),
            "domain_normative_effectivity_intervals": len(domain_normative_intervals),
            "domain_normative_legislative_actions": len(domain_normative_actions),
            **{f"anchor_basis:{key}": value for key, value in anchor_counts.items()},
            **dict(
                Counter(f"provision_domain:{row['domain_decision']}" for row in provision_decisions)
            ),
        }
    )
    run = {
        "schema_version": 1,
        "domain_scope_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(input_checksums.items())),
        "status": "SUCCEEDED",
        "normative_gold_status": "BLOCKED_PENDING_BENCHMARK_ADJUDICATION",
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
    parser.add_argument("adjudication_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("promotion_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = build_domain_scope(
            args.catalog,
            args.identity_dir,
            args.adjudication_dir,
            args.reconstruction_dir,
            args.promotion_dir,
            args.output_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
