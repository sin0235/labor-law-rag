"""Nối bằng chứng đọc nguồn theo issue với selector C1, không dựng eligibility giả."""

import copy
from math import isfinite

from labor_law_rag.generation.context import render_evidence_body
from labor_law_rag.indexing.metadata import normalize_reference_key
from labor_law_rag.retrieval.c1_evidence import select_c1_evidence
from labor_law_rag.retrieval.exact_reference import _validated_query_references
from labor_law_rag.retrieval.graph import (
    _content_semantic_source_proof_ok,
    _content_structural_proof_ok,
)
from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content


def source_matches_issue(issue: dict, metadata: dict) -> bool:
    """Định tuyến locator đọc nguồn; không suy relevance hoặc applicability từ path."""
    documents, references = _validated_query_references(
        {
            "explicit_document_refs": issue.get("explicit_document_refs", []),
            "explicit_provision_refs": issue.get("explicit_provision_refs", []),
            "unresolved_fields": issue.get("unresolved_fields", []),
        }
    )
    number = (metadata.get("document") or {}).get("number")
    number = normalize_reference_key(number) if isinstance(number, str) else None
    path = [normalize_reference_key(p) for p in metadata.get("structure", {}).get("path", [])]
    if references:
        for document, target in references:
            document = document or (documents[0] if len(set(documents)) == 1 else None)
            if document is not None and document != number:
                continue
            if any(path[i : i + len(target)] == target for i in range(len(path))):
                return True
        return False
    return not documents or number in documents


def validated_source_paths(graph, units: dict, paths: list[dict]) -> list[dict]:
    """Replay từng cạnh và endpoint; path không có proof không thành nhóm evidence."""
    result = []
    for path in paths:
        source, target = path.get("source_entity_id"), path.get("target_entity_id")
        edge_ids = path.get("edge_ids")
        if (
            source not in units
            or target not in units
            or not isinstance(edge_ids, list)
            or not edge_ids
        ):
            raise ValueError("path snapshot thiếu endpoint nguồn hoặc edge IDs")
        current = ("PROVISION_VERSION", source)
        steps = []
        for edge_id in edge_ids:
            edge = graph.edges.get(edge_id)
            if not isinstance(edge, dict) or current != (
                edge.get("source_entity_type"),
                edge.get("source_entity_id"),
            ):
                raise ValueError("path snapshot không nối đúng endpoint")
            structural = edge.get("edge_type") in {"CONTAINS", "HAS_VERSION", "STRUCTURAL_PARENT"}
            if not (
                _content_structural_proof_ok(edge, graph)
                if structural
                else edge.get("edge_type") in {"REFERENCES", "DETAILS_OR_GUIDES"}
                and _content_semantic_source_proof_ok(edge, graph.nodes)
            ):
                raise ValueError("path snapshot thiếu proof nguồn")
            current = (edge["target_entity_type"], edge["target_entity_id"])
            steps.append({"edge_id": edge_id, "edge_type": edge["edge_type"]})
        if current != ("PROVISION_VERSION", target):
            raise ValueError("path snapshot đổi target version")
        result.append(
            {
                "source_entity_id": source,
                "target_entity_id": target,
                "edge_ids": list(edge_ids),
                "steps": steps,
            }
        )
    return result


def _source_plan(query_plan):
    plan = copy.deepcopy(query_plan)
    if not isinstance(plan.get("issues"), list) or not isinstance(plan.get("question"), str):
        raise TypeError("snapshot selection thiếu issues hoặc question")
    if not plan["issues"]:
        # Đọc text nguồn vẫn có phạm vi dù compiler không phân được intent pháp lý.
        plan["issues"] = [
            {
                "issue_id": "SOURCE_READ",
                "text": plan["question"],
                "time_basis": "SOURCE_CONTENT_ONLY",
                "case_fact_ids": [],
            }
        ]
    plan["task_mode"] = "SNAPSHOT_QA"
    for issue in plan["issues"]:
        issue["evidence_role"] = "SOURCE_CONTENT"
        issue["required_evidence_roles"] = ["SOURCE_CONTENT"]
        for field in ("explicit_document_refs", "explicit_provision_refs"):
            issue.setdefault(field, plan.get(field, []))
        unresolved = []
        for row in plan.get("unresolved_fields", []):
            if row.get("issue_id") is not None:
                applies = row["issue_id"] == issue["issue_id"]
            elif isinstance(row.get("source_span"), dict):
                span = row["source_span"]
                owners = {
                    other["issue_id"]
                    for other in plan["issues"]
                    if isinstance(other.get("source_span"), dict)
                    and span["start"] < other["source_span"]["end"]
                    and other["source_span"]["start"] < span["end"]
                }
                applies = not owners or issue["issue_id"] in owners
            else:
                applies = True
            if applies:
                unresolved.append(row)
        issue["unresolved_fields"] = unresolved
    return plan


def source_retrieval_rows(query_plan, metadata, allowed):
    """Áp locator đã resolve trước top-k; phần chưa rõ không được suy thành loại nguồn."""
    plan = _source_plan(query_plan)
    selected = set()
    for issue in plan["issues"]:
        if any(
            row.get("reason") in {"AMBIGUOUS_DOCUMENT_ALIAS", "AMBIGUOUS_PROVISION_SCOPE"}
            for row in issue["unresolved_fields"]
        ):
            return set(allowed)
        selected.update(
            row["row_id"]
            for row in metadata
            if row["row_id"] in allowed and source_matches_issue(issue, row)
        )
    return selected


def _source_packets(plan, units, metadata, candidates, seeds, paths):
    packets = []
    for issue in plan["issues"]:
        issue_id = issue["issue_id"]
        ambiguous = next(
            (
                row.get("reason")
                for row in issue["unresolved_fields"]
                if row.get("reason") in {"AMBIGUOUS_DOCUMENT_ALIAS", "AMBIGUOUS_PROVISION_SCOPE"}
            ),
            None,
        )
        if ambiguous:
            packets.append(
                {
                    "issue_id": issue_id,
                    "status": "UNSUPPORTED",
                    "reason_code": ambiguous,
                    "evidence_nodes": [],
                    "paths": [],
                }
            )
            continue
        direct = {
            sid
            for sid in candidates
            if source_matches_issue(issue, metadata[units[sid]["unit_id"]])
        }
        scoped = direct & seeds
        issue_paths = []
        pending = list(paths)
        while pending:
            remaining = []
            for path in pending:
                source, target = path["source_entity_id"], path["target_entity_id"]
                if source not in scoped:
                    remaining.append(path)
                    continue
                if source not in candidates or target not in candidates:
                    continue
                scoped.add(target)
                path_id = "source-path:" + ":".join(path["edge_ids"])
                issue_paths.append(
                    {
                        "path_id": path_id,
                        "node_refs": [
                            {"entity_type": "PROVISION_VERSION", "entity_id": sid}
                            for sid in (source, target)
                        ],
                        "steps": path["steps"],
                    }
                )
            if len(remaining) == len(pending):
                break
            pending = remaining
        nodes = [
            {
                **units[sid],
                "version_id": sid,
                "evidence_id": units[sid]["unit_id"],
                "issue_ids": [issue_id],
                "roles": ["SOURCE_CONTENT"],
                "origin": "SEED" if sid in seeds and sid in direct else "GRAPH",
            }
            for sid in sorted(scoped)
        ]
        packets.append({"issue_id": issue_id, "evidence_nodes": nodes, "paths": issue_paths})
    return packets


def expand_snapshot_candidates(engine, graph, units, query_plan, fused, complete, groups):
    """Tách discovery có proof khỏi B_pre; admission C1 giữ nhóm theo issue."""
    from .c1_content import _expand
    from .c1_pipeline import C1Pipeline

    plan = _source_plan(query_plan)
    seed_support = {row["source_entity_id"]: row for row in fused}
    seeds = set(seed_support)
    # Owner hợp lệ có thể không có raw hit riêng; seed giữ support đã hợp nhất.
    discovery_support = [*fused, *[row for row in complete if row["source_entity_id"] not in seeds]]
    discovered, expansion = _expand(
        engine,
        graph,
        units,
        [r["source_entity_id"] for r in fused],
        discovery_support,
        groups,
        # Giữ nguyên lời gọi hậu rollback C1 v49 để không thay đổi hành vi runtime.
        discovery_only=True,  # type: ignore[call-arg]
    )
    paths = validated_source_paths(graph, units, expansion["paths"])
    packets = _source_packets(
        plan, units, engine.metadata_by_unit_id, set(discovered), seeds, paths
    )
    support = {row["source_entity_id"]: row for row in complete}
    pool = {}
    for packet in packets:
        issue_id = packet["issue_id"]
        for node in packet["evidence_nodes"]:
            sid = node["source_entity_id"]
            row = pool.setdefault(
                sid,
                {
                    "source_entity_id": sid,
                    "unit_id": node["unit_id"],
                    "fusion_rank": seed_support[sid]["rank"] if sid in seeds else None,
                    "fusion_score": seed_support.get(sid, support.get(sid, {})).get("score", 0.0),
                    "issue_roles": {},
                    "graph_rank": {},
                },
            )
            row["issue_roles"][issue_id] = node["roles"]
            if sid not in seeds:
                row["graph_rank"][issue_id] = support.get(sid, {}).get("rank", 10**9)
    # Locator chưa rõ chặn kết luận của selector, không xóa nguồn đã tìm thấy.
    unresolved_seeds = []
    if any(packet.get("status") == "UNSUPPORTED" for packet in packets):
        for sid, seed in seed_support.items():
            if sid not in pool:
                pool[sid] = {
                    "source_entity_id": sid,
                    "unit_id": units[sid]["unit_id"],
                    "fusion_rank": seed["rank"],
                    "fusion_score": seed["score"],
                    "issue_roles": {},
                    "graph_rank": {},
                }
                unresolved_seeds.append(sid)
    admitted = C1Pipeline._admit_full_candidates(engine, plan, packets, pool)
    ids = [row["source_entity_id"] for row in admitted]
    expansion.update(
        paths=[
            p
            for p in expansion["paths"]
            if p["source_entity_id"] in ids and p["target_entity_id"] in ids
        ],
        admission_policy="C1_SOURCE_ISSUE_GROUPS_V1",
        discovered_candidates=len(discovered),
        admitted_candidates=len(ids),
        unresolved_locator_seed_ids=unresolved_seeds,
        issue_groups=[{"issue_id": p["issue_id"], "paths": p["paths"]} for p in packets],
        issue_blockers=[
            {"issue_id": p["issue_id"], "reason_code": p["reason_code"]}
            for p in packets
            if p.get("status") == "UNSUPPORTED"
        ],
    )
    if expansion["lookup_budget_exhausted"]:
        expansion.update(
            reason_code="LOOKUP_BUDGET_EXHAUSTED",
            stage="GRAPH_DISCOVERY",
            affected_issue_ids=[issue["issue_id"] for issue in plan["issues"]],
        )
    return ids, expansion


def select_snapshot_evidence(
    result: dict, units: dict, metadata: dict, graph, *, token_budget: int, count_evidence_tokens
) -> dict:
    """Dùng cùng bounded search/target coverage của C1 cho phạm vi SOURCE_CONTENT."""
    if result.get("task_mode") != "SNAPSHOT_QA" or not isinstance(result.get("query_plan"), dict):
        raise ValueError("snapshot selection cần QueryPlan và task_mode đã khóa")
    plan = _source_plan(result["query_plan"])
    by_unit = {}
    for unit in units.values():
        if (
            unit.get("unit_type") != "PROVISION_VERSION"
            or not _verified_version_content(unit)
            or not _verified_provenance(unit)
        ):
            raise ValueError("snapshot selection nhận unit ngoài proof nguồn")
        by_unit[unit["unit_id"]] = unit
    ranked = result.get("reranked_candidates")
    if not isinstance(ranked, list) or len(ranked) > 100:
        raise ValueError("snapshot selection vượt budget hoặc thiếu ranked candidates")
    ranked_ids = set()
    for row in ranked:
        uid, sid, score = row.get("unit_id"), row.get("source_entity_id"), row.get("reranker_score")
        unit = units.get(sid)
        if (
            unit is None
            or uid != unit["unit_id"]
            or sid in ranked_ids
            or row.get("text") != unit["retrieval_text"]
            or isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not isfinite(score)
        ):
            raise ValueError("snapshot selection đổi mapping/text/score reranker")
        ranked_ids.add(sid)
    paths = validated_source_paths(graph, units, result.get("graph_expansion", {}).get("paths", []))
    seeds = {row["source_entity_id"] for row in result.get("fused_candidates", [])}
    packets = _source_packets(plan, units, metadata, ranked_ids, seeds, paths)
    selected = select_c1_evidence(
        plan,
        packets,
        ranked,
        metadata,
        by_unit,
        token_budget=token_budget,
        render_evidence_body=render_evidence_body,
        count_evidence_body_tokens=count_evidence_tokens,
    )
    if selected["status"] != "READY" and result.get("graph_expansion", {}).get(
        "lookup_budget_exhausted"
    ):
        selected["diagnostics"].append(
            {
                "reason_code": "LOOKUP_BUDGET_EXHAUSTED",
                "stage": "GRAPH_DISCOVERY",
                "issue_ids": [issue["issue_id"] for issue in plan["issues"]],
            }
        )
    return {
        **selected,
        "issue_packets": packets,
        "eligibility": None,
        "normative_answer_verified": False,
        "selection_scope": "SOURCE_ISSUE_TARGET_AND_PATH",
    }
