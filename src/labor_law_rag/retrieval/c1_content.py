"""Tra nội dung có nguồn bằng index C1; không xác lập applicability."""

from __future__ import annotations

from collections import defaultdict, deque
from math import isfinite
from time import perf_counter

from labor_law_rag.retrieval._ranking import weighted_rrf
from labor_law_rag.retrieval.dense import DenseRetriever
from labor_law_rag.retrieval.exact_reference import retrieve_exact_reference_seeds
from labor_law_rag.retrieval.graph import (
    _content_semantic_source_proof_ok,
    _content_structural_proof_ok,
)
from labor_law_rag.retrieval.query_compiler import compile_query
from labor_law_rag.retrieval.reranker import B0Reranker
from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content


def _content_units(engine):
    """Trạng thái hiệu lực chưa rõ không làm mất nguyên văn đã có proof nguồn."""
    return {
        unit["source_entity_id"]: unit
        for unit in engine.units
        if unit.get("unit_type") == "PROVISION_VERSION"
        and _verified_version_content(unit)
        and _verified_provenance(unit)
        and unit.get("temporal", {}).get("content_retrieval_eligible", True) is True
    }


def _retrieve_channels(engine, question, plan, allowed):
    """Dùng chung retrieval và kiểm mapping cho seed lẫn văn bản được dẫn chiếu."""
    channels = {
        "exact_reference": retrieve_exact_reference_seeds(
            plan,
            engine.metadata_dir,
            namespace="expand",
            eligible_row_ids=allowed,
            limit=100,
        ),
        "dense": engine.dense.retrieve(question, eligible_row_ids=allowed, limit=100),
        "bm25": engine.bm25.retrieve(question, eligible_row_ids=allowed, limit=100),
    }
    for hits in channels.values():
        if not isinstance(hits, list) or len(hits) > 100:
            raise ValueError("kênh content trả số hit không hợp lệ")
        for hit in hits:
            row = engine.metadata_by_row_id.get(hit.get("row_id"), {})
            if (
                hit.get("row_id") not in allowed
                or hit.get("unit_id") != row.get("unit_id")
                or hit.get("source_entity_id") != row.get("source_entity_id")
            ):
                raise ValueError("kênh content trả mapping ngoài source mask")
    return channels


def _expand(engine, graph, units, seeds, question, plan):
    """Chỉ đi dẫn chiếu có exact source span; không suy quan hệ thành hiệu lực."""
    config = engine.graph_config
    versions = defaultdict(list)
    for source_id in units:
        node = graph.nodes.get(("PROVISION_VERSION", source_id), {})
        if node.get("provision_id"):
            versions[node["provision_id"]].append(source_id)
    pool = list(seeds)
    admitted = set(pool)
    seed_ranks = {source_id: rank for rank, source_id in enumerate(seeds, 1)}
    priorities = {source_id: (rank, 0, source_id) for source_id, rank in seed_ranks.items()}
    protected = set(pool[:10])
    queue = deque((value, 0) for value in pool)
    visited = set()
    paths = []
    examined = 0
    examined_nodes = set()
    document_cache = {}
    admission_decisions = []
    max_edges = config.get("max_edges_examined", 10_000)
    max_nodes = config.get("max_nodes_examined", 2_000)
    max_hops = config.get("max_hops", 2)

    def examine_node(key):
        if key not in examined_nodes and len(examined_nodes) >= max_nodes:
            return False
        examined_nodes.add(key)
        return True

    def document_targets(document_id):
        nonlocal examined
        if document_id in document_cache:
            return document_cache[document_id]
        members = {}
        if not examine_node(("DOCUMENT", document_id)):
            return []
        for contains_id in graph.outgoing.get(("DOCUMENT", document_id), ()):
            if examined >= max_edges:
                break
            examined += 1
            contains = graph.edges[contains_id]
            if contains.get("edge_type") != "CONTAINS" or not _content_structural_proof_ok(
                contains, graph
            ):
                continue
            identity = (contains["target_entity_type"], contains["target_entity_id"])
            if not examine_node(identity):
                break
            for version_id in graph.outgoing.get(identity, ()):
                if examined >= max_edges:
                    break
                examined += 1
                version = graph.edges[version_id]
                if version.get("edge_type") != "HAS_VERSION" or not _content_structural_proof_ok(
                    version, graph
                ):
                    continue
                target = version["target_entity_id"]
                if not examine_node(("PROVISION_VERSION", target)):
                    break
                if target in units:
                    members.setdefault(target, [contains_id, version_id])
        if not members:
            document_cache[document_id] = []
            return []
        allowed = {engine.row_by_entity[target] for target in members}
        channels = _retrieve_channels(engine, question, plan, allowed)
        ranked = weighted_rrf(
            channels["exact_reference"], channels["dense"], channels["bm25"], limit=100
        )
        document_cache[document_id] = [
            (row["source_entity_id"], members[row["source_entity_id"]]) for row in ranked
        ]
        return document_cache[document_id]

    while queue and examined < max_edges:
        source_id, depth = queue.popleft()
        if source_id in visited or source_id not in admitted or depth >= max_hops:
            continue
        if not examine_node(("PROVISION_VERSION", source_id)):
            break
        visited.add(source_id)
        for edge_id in graph.outgoing.get(("PROVISION_VERSION", source_id), ()):
            if examined >= max_edges:
                break
            examined += 1
            edge = graph.edges[edge_id]
            if edge.get("edge_type") not in {"REFERENCES", "DETAILS_OR_GUIDES"}:
                continue
            if not _content_semantic_source_proof_ok(edge, graph.nodes):
                continue
            target_type, target_id = edge["target_entity_type"], edge["target_entity_id"]
            if target_type == "DOCUMENT":
                targets = document_targets(target_id)
            else:
                ids = (
                    [target_id]
                    if target_type == "PROVISION_VERSION"
                    else sorted(versions.get(target_id, ()))
                    if target_type == "PROVISION_IDENTITY"
                    else []
                )
                targets = [(target, []) for target in ids]
            for target_rank, (target, structure_edges) in enumerate(targets, 1):
                if target not in units or target == source_id:
                    continue
                if not examine_node(("PROVISION_VERSION", target)):
                    break
                # Hạng target trong một văn bản không thay thế hạng truy vấn toàn corpus.
                path_cost = priorities[source_id][0] + (target_rank if structure_edges else 1)
                priority = (
                    (seed_ranks[target], 0, target)
                    if target in seed_ranks
                    else (path_cost, 1, target)
                )
                if target not in admitted:
                    victim = None
                    if len(pool) == 100:
                        victim = max(
                            (
                                value
                                for value in pool
                                if value not in protected and value != source_id
                            ),
                            key=priorities.__getitem__,
                            default=None,
                        )
                        if victim is None or priority >= priorities[victim]:
                            admission_decisions.append(
                                {
                                    "source_entity_id": source_id,
                                    "target_entity_id": target,
                                    "target_rank": target_rank,
                                    "path_rank_cost": path_cost,
                                    "reason": "NOT_BETTER_THAN_POOL_TAIL",
                                }
                            )
                            continue
                        pool.remove(victim)
                        admitted.remove(victim)
                    pool.append(target)
                    admitted.add(target)
                    admission_decisions.append(
                        {
                            "source_entity_id": source_id,
                            "target_entity_id": target,
                            "target_rank": target_rank,
                            "path_rank_cost": path_cost,
                            "priority": list(priority),
                            "replaced_priority": list(priorities[victim]) if victim else None,
                            "replaced_entity_id": victim,
                            "reason": "QUERY_RANK_PATH_ADMISSION",
                        }
                    )
                priorities[target] = min(priorities.get(target, priority), priority)
                paths.append(
                    {
                        "source_entity_id": source_id,
                        "target_entity_id": target,
                        "edge_id": edge_id,
                        "edge_ids": [edge_id, *structure_edges],
                        "depth": depth + 1,
                    }
                )
                queue.append((target, depth + 1))
    paths = [
        path
        for path in paths
        if path["source_entity_id"] in admitted and path["target_entity_id"] in admitted
    ]
    return pool, {
        "paths": paths,
        "edges_examined": examined,
        "nodes_examined": len(examined_nodes),
        "admission_policy": "QUERY_RANK_PATH_COST_V1",
        "admission_decisions": admission_decisions,
        "document_targets_scored": {key: len(value) for key, value in document_cache.items()},
    }


def retrieve_content(engine, question):
    """Chạy nhánh nội dung tường minh; không dùng receipt eligibility giả."""
    started = perf_counter()
    plan = compile_query(question, document_aliases=engine.document_aliases)
    units = _content_units(engine)
    allowed = {engine.row_by_entity[source_id] for source_id in units}
    if not allowed:
        raise ValueError("C1 content không có provision với proof nguồn hợp lệ")
    graph = engine._load_content_graph()
    if engine.dense is None:
        engine.dense = DenseRetriever(engine.index_dir / "dense", engine.metadata_dir)
    channels = _retrieve_channels(engine, question, plan, allowed)
    fused = weighted_rrf(
        channels["exact_reference"], channels["dense"], channels["bm25"], limit=100
    )
    pool, expansion = _expand(
        engine, graph, units, [row["source_entity_id"] for row in fused], question, plan
    )
    windows = [
        {
            "unit_id": units[source_id]["unit_id"],
            "source_entity_id": source_id,
            "text": units[source_id]["retrieval_text"],
        }
        for source_id in pool
    ]
    if engine.reranker is None:
        engine.reranker = B0Reranker(
            device=engine.device,
            max_length=engine.reranker_max_length,
            batch_size=engine.reranker_batch_size,
        )
    info = engine.reranker.model_info
    if (
        info.get("name") != "BAAI/bge-reranker-v2-m3"
        or info.get("revision") != "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
        or info.get("max_length") != engine.reranker_max_length
        or info.get("batch_size") != engine.reranker_batch_size
    ):
        raise ValueError("content reranker khác model/config dùng chung")
    expected = {row["unit_id"]: row for row in windows}
    reranked = engine.reranker.rerank(question, windows) if windows else []
    if not isinstance(reranked, list) or len(reranked) != len(windows):
        raise ValueError("reranker content thiếu hoặc thừa unit")
    seen = set()
    ranked = []
    for row in reranked:
        original = expected.get(row.get("unit_id"))
        score = row.get("reranker_score")
        if (
            original is None
            or row["unit_id"] in seen
            or row.get("text") != original["text"]
            or row.get("source_entity_id") != original["source_entity_id"]
            or isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not isfinite(score)
        ):
            raise ValueError("reranker content đổi mapping/text hoặc score không hữu hạn")
        seen.add(row["unit_id"])
        ranked.append(
            {
                **row,
                "row_id": engine.row_by_entity[row["source_entity_id"]],
                "source_provenance": units[row["source_entity_id"]]["provenance"],
            }
        )
    ranked.sort(key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]))
    return {
        "system": "C1",
        "task_mode": "SNAPSHOT_QA",
        "scope": "SOURCE_CONTENT_RETRIEVAL",
        "status": "RETRIEVAL_COMPLETE",
        "end_stage": "RERANKER",
        "normative_answer_verified": False,
        "eligibility": None,
        "snapshot_cutoff": engine.snapshot_cutoff,
        "query_plan": plan,
        "channels": channels,
        "fused_candidates": fused,
        "reranked_candidates": ranked,
        "graph_expansion": expansion,
        "graph_binding": engine.graph_binding,
        "index_input_hashes": engine.index_input_hashes,
        "latency_seconds": perf_counter() - started,
    }
