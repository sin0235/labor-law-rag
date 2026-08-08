"""Review typed relations inside the labor-domain slice against official source text."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.action_targets import _DOCUMENT_NUMBER, _normalized_number
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id
from labor_law_rag.temporal.promotion import _atomic_outputs, _run, _verified_output

_OUTPUTS = (
    "domain_relation_decisions.jsonl",
    "source_verified_domain_relations.jsonl",
    "priority_relation_review_queue.jsonl",
    "deferred_transition_relation_decisions.jsonl",
)
_RAW_CONTEXT_TYPES = {
    3: "LEGAL_BASIS",
    4: "REFERENCES",
    7: "CONSOLIDATES",
    8: "GUIDES_APPLICATION",
    9: "DETAILS_OR_GUIDES",
    14: "EXPLAINS",
}
_ACTION_RAW_TYPES = {"AMEND": 10, "REPEAL": 1, "REPLACE": 12, "CORRECT": 6}
_ACTION_RELATION_TYPES = {
    "AMEND": "AMENDS",
    "REPEAL": "REPEALS",
    "REPLACE": "REPLACES",
    "CORRECT": "CORRECTS",
}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def _relation_context_kind(text: str, start: int, end: int) -> tuple[str, str]:
    context = text[max(0, start - 320) : min(len(text), end + 320)]
    before = " ".join(text[max(0, start - 320) : start].casefold().split())
    subjects = list(re.finditer(r"(?:thông tư|nghị định|văn bản)(?: liên tịch)? này\b", before))
    if subjects:
        tail = before[subjects[-1].end() :]
        guidance = re.search(
            r"hướng dẫn áp dụng|quy định chi tiết|hướng dẫn thi hành|hướng dẫn thực hiện",
            tail,
        )
        if (
            guidance
            and not _DOCUMENT_NUMBER.search(tail[: guidance.start()])
            and not _DOCUMENT_NUMBER.search(tail[guidance.end() :])
        ):
            if guidance.group() == "hướng dẫn áp dụng":
                return "GUIDES_APPLICATION", context
            return "DETAILS_OR_GUIDES", context
    if re.search(
        r"(?:^|[.;:]\s*)căn cứ\s+(?:bộ luật|luật|pháp lệnh|nghị quyết|nghị định|"
        r"quyết định|thông tư)[^.;:]{0,220}$",
        before,
    ):
        return "LEGAL_BASIS", context
    return "REFERENCES", context


def _slice_name(
    source_id: str, target_id: str | None, domain_ids: set[str], priority_boundary_ids: set[str]
) -> str | None:
    if source_id not in domain_ids and target_id not in domain_ids:
        return None
    if source_id in domain_ids and target_id in domain_ids:
        return "DOMAIN_INTERNAL"
    if source_id in priority_boundary_ids or target_id in priority_boundary_ids:
        return "DOMAIN_PRIORITY_BOUNDARY"
    return "DOMAIN_OTHER_BOUNDARY"


def _decision(
    candidate: dict, evidence: list[dict], action_ids: list[str]
) -> tuple[str, bool, dict | None]:
    if candidate.get("endpoint_resolution_status") != "RESOLVED_EXTERNAL_ALIAS":
        return "NEEDS_ENDPOINT", False, None
    if action_ids:
        return "VERIFIED_ACTION_BACKED", True, None
    expected = _RAW_CONTEXT_TYPES.get(candidate.get("relation_type_raw"))
    matching = next((item for item in evidence if item["context_relation_type"] == expected), None)
    if matching is not None:
        return "VERIFIED_SOURCE_SPAN", True, matching
    if evidence:
        return "CONFLICT_SOURCE_SPAN_TYPE", False, evidence[0]
    if expected is None:
        return "NEEDS_ACTION_OR_TYPE_SOURCE", False, None
    return "NEEDS_SOURCE_SPAN", False, None


def review_domain_relations(
    catalog_path: str | Path,
    identity_dir: str | Path,
    relations_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    domain_scope_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Review every relation touching the frozen labor-domain slice."""

    started_at = _utc_now()
    identity_dir = Path(identity_dir)
    relations_dir = Path(relations_dir)
    reconstruction_dir = Path(reconstruction_dir)
    promotion_dir = Path(promotion_dir)
    domain_scope_dir = Path(domain_scope_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    catalog, catalog_sha256 = load_catalog(catalog_path)
    runs = {
        "identity": _run(identity_dir / "run.json", "identity run"),
        "relations": _run(relations_dir / "run.json", "relation run"),
        "reconstruction": _run(reconstruction_dir / "run.json", "reconstruction run"),
        "promotion": _run(promotion_dir / "run.json", "promotion run"),
        "domain_scope": _run(domain_scope_dir / "run.json", "domain scope run"),
    }
    if {run.get("catalog_sha256") for run in runs.values()} != {catalog_sha256}:
        raise ValueError("domain relation inputs do not share one catalog snapshot")
    input_checksums = {
        "identity_documents.jsonl": _verified_output(
            identity_dir, runs["identity"], "documents.jsonl"
        ),
        "document_relation_candidates.jsonl": _verified_output(
            relations_dir, runs["relations"], "document_relation_candidates.jsonl"
        ),
        "reconstruction_provision_identities.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "provision_identities.jsonl"
        ),
        "reconstruction_provision_versions.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "provision_versions.jsonl"
        ),
        "promotion_normative_legislative_actions.jsonl": _verified_output(
            promotion_dir, runs["promotion"], "normative_legislative_actions.jsonl"
        ),
        "domain_documents.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "domain_documents.jsonl"
        ),
        "promoted_transition_domain_decisions.jsonl": _verified_output(
            domain_scope_dir,
            runs["domain_scope"],
            "promoted_transition_domain_decisions.jsonl",
        ),
        "domain_normative_legislative_actions.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "domain_normative_legislative_actions.jsonl"
        ),
    }

    documents = {row["document_id"]: row for row in _load_jsonl(identity_dir / "documents.jsonl")}
    domain_ids = {
        row["document_id"] for row in _load_jsonl(domain_scope_dir / "domain_documents.jsonl")
    }
    deferred_transition_rows = [
        row
        for row in _load_jsonl(domain_scope_dir / "promoted_transition_domain_decisions.jsonl")
        if row["domain_decision"] == "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION"
    ]
    deferred_action_ids = {row["action_id"] for row in deferred_transition_rows}
    deferred_transition_by_action = {row["action_id"]: row for row in deferred_transition_rows}
    promoted_actions = {
        row["action_id"]: row
        for row in _load_jsonl(promotion_dir / "normative_legislative_actions.jsonl")
    }
    priority_boundary_ids = {
        promoted_actions[action_id]["target_entity_id"] for action_id in deferred_action_ids
    }

    candidates = []
    candidates_by_source_number: dict[str, dict[str, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for candidate in _load_jsonl(relations_dir / "document_relation_candidates.jsonl"):
        slice_name = _slice_name(
            candidate["source_document_id"],
            candidate.get("target_document_id"),
            domain_ids,
            priority_boundary_ids,
        )
        if slice_name is None:
            continue
        candidate = candidate | {"domain_slice": slice_name}
        candidates.append(candidate)
        target = documents.get(candidate.get("target_document_id"))
        number = _normalized_number(
            candidate.get("target_number_raw") or (target or {}).get("number_normalized")
        )
        if number:
            candidates_by_source_number[candidate["source_document_id"]][number].append(
                candidate["relation_candidate_id"]
            )

    source_document_ids = set(candidates_by_source_number)
    domain_actions = _load_jsonl(domain_scope_dir / "domain_normative_legislative_actions.jsonl")
    deferred_actions = [promoted_actions[action_id] for action_id in sorted(deferred_action_ids)]
    relation_actions = [*domain_actions, *deferred_actions]
    action_provision_ids = {row["asserted_by_provision_id"] for row in relation_actions}
    provision_document = {}
    with (reconstruction_dir / "provision_identities.jsonl").open(encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            if (
                row["document_id"] in source_document_ids
                or row["provision_id"] in action_provision_ids
            ):
                provision_document[row["provision_id"]] = row["document_id"]

    actions_by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for action in relation_actions:
        source_id = provision_document.get(action["asserted_by_provision_id"])
        if source_id is None:
            raise ValueError(
                f"missing action source provision: {action['asserted_by_provision_id']}"
            )
        actions_by_pair[(source_id, action["target_entity_id"])].append(action)

    deferred_pairs = {
        (provision_document[action["asserted_by_provision_id"]], action["target_entity_id"])
        for action in deferred_actions
    }
    metadata_by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    with (relations_dir / "document_relation_candidates.jsonl").open(encoding="utf-8") as file:
        for line in file:
            candidate = json.loads(line)
            pair = (candidate["source_document_id"], candidate.get("target_document_id"))
            if pair in deferred_pairs:
                metadata_by_pair[pair].append(candidate)

    evidence_by_candidate: dict[str, list[dict]] = defaultdict(list)
    with (reconstruction_dir / "provision_versions.jsonl").open(encoding="utf-8") as file:
        for line in file:
            version = json.loads(line)
            source_id = provision_document.get(version["provision_id"])
            if source_id not in candidates_by_source_number:
                continue
            text = version.get("text_normalized") or ""
            for match in _DOCUMENT_NUMBER.finditer(text):
                number = _normalized_number(match.group())
                candidate_ids = candidates_by_source_number[source_id].get(number or "")
                if not candidate_ids:
                    continue
                context_type, context = _relation_context_kind(text, match.start(), match.end())
                evidence = {
                    "legal_basis_provision_id": version["provision_id"],
                    "source_version_id": version["version_id"],
                    "artifact_id": version.get("artifact_id"),
                    "artifact_locator": version.get("artifact_locator"),
                    "normalized_text_span_start": match.start(),
                    "normalized_text_span_end": match.end(),
                    "source_span_text": context,
                    "context_relation_type": context_type,
                }
                for candidate_id in candidate_ids:
                    evidence_by_candidate[candidate_id].append(evidence)

    decisions = []
    verified_by_key = {}
    deferred_transition_decisions = []
    counts = Counter()
    for action in deferred_actions:
        source_id = provision_document[action["asserted_by_provision_id"]]
        pair = (source_id, action["target_entity_id"])
        metadata_candidates = metadata_by_pair.get(pair, [])
        aligned_candidate_ids = sorted(
            candidate["relation_candidate_id"]
            for candidate in metadata_candidates
            if candidate.get("relation_type_raw") == _ACTION_RAW_TYPES[action["action_type"]]
        )
        key = ("ACTION", action["action_id"])
        verified_by_key[key] = {
            "relation_id": _stable_id("domain-relation", *key),
            "source_relation_candidate_ids": aligned_candidate_ids,
            "source_entity_type": "DOCUMENT",
            "source_entity_id": source_id,
            "target_entity_type": "DOCUMENT",
            "target_entity_id": action["target_entity_id"],
            "relation_type": _ACTION_RELATION_TYPES[action["action_type"]],
            "legal_basis_provision_id": action["asserted_by_provision_id"],
            "verified_action_id": action["action_id"],
            "artifact_id": action.get("artifact_id"),
            "artifact_locator": action.get("artifact_locator"),
            "source_span_start": action.get("source_span_start"),
            "source_span_end": action.get("source_span_end"),
            "event_date": action.get("effective_date"),
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
            "verification_status": "VERIFIED_ACTION_BACKED_RELATION",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        }
        metadata_status = (
            "ACTION_AND_METADATA_RELATION_VERIFIED"
            if aligned_candidate_ids
            else "ACTION_RELATION_VERIFIED_METADATA_ABSENT"
        )
        transition = deferred_transition_by_action[action["action_id"]]
        deferred_transition_decisions.append(
            {
                "transition_candidate_id": transition["transition_candidate_id"],
                "action_id": action["action_id"],
                "source_document_id": source_id,
                "target_document_id": action["target_entity_id"],
                "relation_type": _ACTION_RELATION_TYPES[action["action_type"]],
                "relation_id": verified_by_key[key]["relation_id"],
                "verified_relation_candidate_ids": aligned_candidate_ids,
                "metadata_relation_candidate_count": len(metadata_candidates),
                "relation_metadata_status": metadata_status,
                "relation_path_verification_status": "VERIFIED_ACTION_BACKED_RELATION_PATH",
                "effective_date": action.get("effective_date"),
                "effective_date_bound_state": action.get("effective_date_bound_state"),
                "labor_domain_relation_path_eligible": True,
                "normative_graph_eligible": False,
                "normative_gold_eligible": False,
            }
        )
        counts[f"deferred_transition_relation:{metadata_status}"] += 1
    queue = []
    for candidate in candidates:
        pair_actions = actions_by_pair.get(
            (candidate["source_document_id"], candidate.get("target_document_id")), []
        )
        aligned_actions = [
            action
            for action in pair_actions
            if _ACTION_RAW_TYPES.get(action["action_type"]) == candidate.get("relation_type_raw")
        ]
        action_ids = sorted(action["action_id"] for action in aligned_actions)
        evidence = evidence_by_candidate.get(candidate["relation_candidate_id"], [])
        decision, source_verified, selected_evidence = _decision(candidate, evidence, action_ids)
        row = candidate | {
            "relation_type_candidate": _RAW_CONTEXT_TYPES.get(candidate.get("relation_type_raw")),
            "relation_review_decision": decision,
            "verified_action_ids": action_ids,
            "source_span_candidates": len(evidence),
            "selected_source_evidence": selected_evidence,
            "source_relation_verified": source_verified,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        }
        decisions.append(row)
        counts[f"domain_slice:{candidate['domain_slice']}"] += 1
        counts[f"relation_review:{decision}"] += 1
        if candidate["domain_slice"] == "DOMAIN_PRIORITY_BOUNDARY":
            counts[
                "priority_boundary_source_verified"
                if source_verified
                else "priority_boundary_unresolved"
            ] += 1
        if source_verified:
            if aligned_actions:
                relation_inputs = [
                    (
                        ("ACTION", action["action_id"]),
                        _ACTION_RELATION_TYPES[action["action_type"]],
                        {
                            "legal_basis_provision_id": action["asserted_by_provision_id"],
                            "verified_action_id": action["action_id"],
                            "artifact_id": action.get("artifact_id"),
                            "artifact_locator": action.get("artifact_locator"),
                            "source_span_start": action.get("source_span_start"),
                            "source_span_end": action.get("source_span_end"),
                        },
                        "VERIFIED_ACTION_BACKED_RELATION",
                    )
                    for action in aligned_actions
                ]
            else:
                key = (
                    "SPAN",
                    candidate["source_document_id"],
                    candidate["target_document_id"],
                    selected_evidence["context_relation_type"],
                    selected_evidence["source_version_id"],
                    selected_evidence["normalized_text_span_start"],
                )
                relation_inputs = [
                    (
                        key,
                        selected_evidence["context_relation_type"],
                        selected_evidence,
                        "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
                    )
                ]
            for key, relation_type, evidence_fields, verification_status in relation_inputs:
                verified_row = verified_by_key.setdefault(
                    key,
                    {
                        "relation_id": _stable_id("domain-relation", *key),
                        "source_relation_candidate_ids": [],
                        "source_entity_type": "DOCUMENT",
                        "source_entity_id": candidate["source_document_id"],
                        "target_entity_type": "DOCUMENT",
                        "target_entity_id": candidate["target_document_id"],
                        "relation_type": relation_type,
                        **evidence_fields,
                        "valid_from": None,
                        "valid_to": None,
                        "start_bound_state": "UNKNOWN",
                        "end_bound_state": "UNKNOWN",
                        "verification_status": verification_status,
                        "normative_graph_eligible": False,
                        "normative_gold_eligible": False,
                    },
                )
                verified_row["source_relation_candidate_ids"].append(
                    candidate["relation_candidate_id"]
                )
        elif candidate["domain_slice"] in {"DOMAIN_INTERNAL", "DOMAIN_PRIORITY_BOUNDARY"}:
            queue.append(
                row
                | {
                    "review_priority": (
                        "CRITICAL"
                        if candidate["domain_slice"] == "DOMAIN_PRIORITY_BOUNDARY"
                        else "HIGH"
                    )
                }
            )

    queue.sort(
        key=lambda row: (
            row["review_priority"] != "CRITICAL",
            row["relation_review_decision"],
            row["relation_candidate_id"],
        )
    )
    verified = sorted(verified_by_key.values(), key=lambda row: row["relation_id"])
    for row in verified:
        row["source_relation_candidate_ids"] = sorted(set(row["source_relation_candidate_ids"]))
    output_rows = {
        "domain_relation_decisions.jsonl": decisions,
        "source_verified_domain_relations.jsonl": verified,
        "priority_relation_review_queue.jsonl": queue,
        "deferred_transition_relation_decisions.jsonl": deferred_transition_decisions,
    }
    _atomic_outputs(output_dir, output_rows)
    counts.update(
        {
            "domain_relation_decisions": len(decisions),
            "source_verified_domain_relations": len(verified),
            "priority_relation_review_queue": len(queue),
            "deferred_transition_relation_decisions": len(deferred_transition_decisions),
        }
    )
    run = {
        "schema_version": 1,
        "domain_relation_review_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(input_checksums.items())),
        "status": "SUCCEEDED",
        "normative_graph_status": "BLOCKED_PENDING_TEMPORAL_RELATION_RECONCILIATION",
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
    parser.add_argument("relations_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("promotion_dir")
    parser.add_argument("domain_scope_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = review_domain_relations(
            args.catalog,
            args.identity_dir,
            args.relations_dir,
            args.reconstruction_dir,
            args.promotion_dir,
            args.domain_scope_dir,
            args.output_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
