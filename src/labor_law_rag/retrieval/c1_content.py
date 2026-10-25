"""Tra nội dung có nguồn bằng index C1; không xác lập applicability."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from math import isfinite
from time import perf_counter

from labor_law_rag.retrieval._ranking import (
    _fuse_ranked_channels,
    rank_channel_hits,
    rank_fusion_candidates,
)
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
    """Chấm một lần trên mask nguồn; giữ đuôi điểm cho graph nhưng seed vẫn top 100/kênh."""
    channels = {
        "exact_reference": retrieve_exact_reference_seeds(
            plan, engine.metadata_dir, namespace="expand", eligible_row_ids=allowed, limit=100,
        ),
    }
    for name, retriever in [("dense", engine.dense), ("bm25", engine.bm25)]:
        channels[name] = rank_channel_hits(
            name, retriever.score_rows(question, eligible_row_ids=allowed),
            retriever.metadata, len(allowed),
        )
    for hits in channels.values():
        if not isinstance(hits, list) or len(hits) > max(100, len(allowed)):
            raise ValueError("kênh content trả số hit không hợp lệ")
        for hit in hits:
            row = engine.metadata_by_row_id.get(hit.get("row_id"), {})
            if (hit.get("row_id") not in allowed or hit.get("unit_id") != row.get("unit_id")
                    or hit.get("source_entity_id") != row.get("source_entity_id")):
                raise ValueError("kênh content trả mapping ngoài source mask")
    complete = _fuse_ranked_channels([channels[k] for k in ("exact_reference", "dense", "bm25")])
    return {name: hits[:100] for name, hits in channels.items()}, complete


def _article_groups(engine, units):
    """Nhóm ngữ cảnh cùng Điều/bản nguồn; không gộp provision identity/version."""
    groups = {}
    for source_id, unit in units.items():
        row = engine.metadata_by_unit_id[unit["unit_id"]]
        path = (row.get("structure") or {}).get("path", [])
        article = next((part for part in path if part.startswith("ARTICLE:")), None)
        artifact = unit["provenance"].get("artifact_id")
        groups[source_id] = (artifact, article) if article and artifact else (source_id,)
    return groups


def _diverse_seeds(candidates, article_groups):
    """Giữ một unit mỗi Điều nguồn trước khi dành thêm slot cho cùng Điều."""
    groups = defaultdict(deque)
    for row in candidates:
        groups[article_groups[row["source_entity_id"]]].append(row)
    selected = []
    while groups and len(selected) < 100:
        for key in list(groups):
            row = groups[key].popleft()
            selected.append({**row, "fusion_rank": row["rank"], "rank": len(selected) + 1})
            if not groups[key]:
                del groups[key]
            if len(selected) == 100:
                break
    return selected


def content_unit_chain(graph, units, source_id, versions_by_identity):
    """Ancestor phải cùng artifact, duy nhất và có cạnh cấu trúc được kiểm nguồn."""
    unit = units[source_id]
    artifact = unit["provenance"]["artifact_id"]
    chain = [unit]
    identity_id = graph.nodes.get(("PROVISION_VERSION", source_id), {}).get("provision_id")
    visited = set()
    while identity_id and identity_id not in visited:
        visited.add(identity_id)
        parent_edges = [graph.edges[eid]
                        for eid in graph.outgoing.get(("PROVISION_IDENTITY", identity_id), ())
                        if graph.edges[eid].get("edge_type") == "STRUCTURAL_PARENT"
                        and _content_structural_proof_ok(graph.edges[eid], graph)]
        parents = {edge["target_entity_id"] for edge in parent_edges}
        if len(parents) != 1:
            break
        parent_id = next(iter(parents))
        candidates = [units[value] for value in versions_by_identity.get(parent_id, ())
                      if units[value]["provenance"]["artifact_id"] == artifact]
        if len(candidates) != 1:
            break
        parent = candidates[0]
        bound = any(
            graph.edges[eid].get("edge_type") == "HAS_VERSION"
            and graph.edges[eid].get("target_entity_id") == parent["source_entity_id"]
            and _content_structural_proof_ok(graph.edges[eid], graph)
            for eid in graph.outgoing.get(("PROVISION_IDENTITY", parent_id), ())
        )
        if not bound or parent["source_entity_id"] in {r["source_entity_id"] for r in chain}:
            break
        chain.append(parent)
        identity_id = parent_id
    return list(reversed(chain))


def _structural_context_parts(graph, unit):
    """Heading thuộc source snapshot; không cần suy chọn version cha hoặc ghép toàn Điều."""
    source = unit["provenance"]
    identity = graph.nodes.get(("PROVISION_VERSION", unit["source_entity_id"]), {}).get("provision_id")
    visited, parts = set(), []
    while identity and identity not in visited:
        visited.add(identity)
        parents = {graph.edges[eid]["target_entity_id"]
                   for eid in graph.outgoing.get(("PROVISION_IDENTITY", identity), ())
                   if graph.edges[eid].get("edge_type") == "STRUCTURAL_PARENT"
                   and _content_structural_proof_ok(graph.edges[eid], graph)}
        if len(parents) != 1:
            break
        parent_id = next(iter(parents))
        if parent_id in visited:
            break
        parent = graph.nodes.get(("PROVISION_IDENTITY", parent_id), {})
        binding = parent.get("source_structure_binding") or {}
        candidate_id = parent.get("source_node_candidate_id")
        if (binding.get("artifact_id") != source.get("artifact_id")
                or binding.get("artifact_sha256") != source.get("artifact_sha256")
                or binding.get("source_content_sha256") != source.get("source_content_hash")
                or not candidate_id or binding.get("node_candidate_id") != candidate_id):
            break
        rows = graph._source_context_structure_rows.get(candidate_id, [])
        fields = ("node_candidate_id", "document_id", "artifact_id", "source_content_sha256",
                  "source_locator", "source_element_indexes")
        if len(rows) != 1 or any(rows[0].get(key) != binding.get(key) for key in fields):
            break
        heading = rows[0].get("heading_text")
        if not isinstance(heading, str) or not heading.strip():
            break
        heading = heading.strip()
        if heading not in unit["text_raw"] and unit["text_raw"] not in heading:
            parts.append({"provision_id": parent_id, "node_candidate_id": candidate_id,
                          "text": heading, "source_locator": binding["source_locator"],
                          "source_element_indexes": binding["source_element_indexes"],
                          "artifact_id": binding["artifact_id"],
                          "artifact_sha256": binding["artifact_sha256"],
                          "source_content_sha256": binding["source_content_sha256"],
                          "verification_basis": "SOURCE_BOUND_STRUCTURE"})
        identity = parent_id
    return list(reversed(parts))


def content_reranker_windows(graph, units, pool):
    """Giữ nguyên unit đích; thêm heading cùng nguồn, không thay bằng toàn văn ancestor."""
    windows, context_units, structure_sources = [], {}, {}
    for source_id in pool:
        unit = units[source_id]
        parts = _structural_context_parts(graph, unit)
        text = unit["retrieval_text"]
        if parts:
            header, separator, body = text.partition("\n[TEXT] ")
            if not separator or body != unit["text_raw"]:
                raise ValueError("unit đích không có body/header nguồn nhất quán")
            context = "\n".join(part["text"] for part in parts)
            text = f"{header}\n[STRUCTURAL_CONTEXT]\n{context}{separator}{body}"
        windows.append({"unit_id": unit["unit_id"], "source_entity_id": source_id, "text": text})
        context_units[unit["unit_id"]] = [unit["unit_id"]]
        structure_sources[unit["unit_id"]] = parts
    return windows, context_units, structure_sources


def content_context_units(chain):
    """Không lặp descendant nếu nguyên văn của nó đã nằm trọn trong ancestor có proof."""
    selected = []
    for unit in chain:
        if not any(unit["text_raw"] in parent["text_raw"] for parent in selected):
            selected.append(unit)
    return selected


def _expand(engine, graph, units, seeds, query_candidates, article_groups):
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
    query_ranks = {row["source_entity_id"]: row["rank"] for row in query_candidates}
    query_scores = {row["source_entity_id"]: row["score"] for row in query_candidates}
    priorities = {source_id: (-query_scores[source_id], 0, source_id) for source_id in seeds}
    protected = set(pool[:10])
    protected.update(row["source_entity_id"] for row in query_candidates
                     if row["source_entity_id"] in seed_ranks
                     and row.get("channel_hits", {}).get("exact_reference"))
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
            if (contains.get("edge_type") != "CONTAINS"
                    or not _content_structural_proof_ok(contains, graph)):
                continue
            identity = (contains["target_entity_type"], contains["target_entity_id"])
            if not examine_node(identity):
                break
            for version_id in graph.outgoing.get(identity, ()):
                if examined >= max_edges:
                    break
                examined += 1
                version = graph.edges[version_id]
                if (version.get("edge_type") != "HAS_VERSION"
                        or not _content_structural_proof_ok(version, graph)):
                    continue
                target = version["target_entity_id"]
                if not examine_node(("PROVISION_VERSION", target)):
                    break
                if target in units:
                    members.setdefault(target, [contains_id, version_id])
        if not members:
            document_cache[document_id] = []
            return []
        # Toàn bộ score đã có: target sau top 100 vẫn được discovery trong văn bản có proof.
        document_cache[document_id] = [
            (row["source_entity_id"], members[row["source_entity_id"]]) for row in query_candidates
            if row["source_entity_id"] in members
        ]
        return document_cache[document_id]

    while queue and examined < max_edges:
        source_id, depth = queue.popleft()
        if source_id in visited or source_id not in admitted or depth >= max_hops:
            continue
        if not examine_node(("PROVISION_VERSION", source_id)):
            break
        visited.add(source_id)
        for edge_id in sorted(graph.outgoing.get(("PROVISION_VERSION", source_id), ())):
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
                ids = ([target_id] if target_type == "PROVISION_VERSION"
                       else sorted(versions.get(target_id, ()))
                       if target_type == "PROVISION_IDENTITY" else [])
                targets = [(target, []) for target in ids]
            for target_rank, (target, structure_edges) in enumerate(targets, 1):
                if target not in units or target == source_id:
                    continue
                if not examine_node(("PROVISION_VERSION", target)):
                    break
                if target not in query_scores:
                    admission_decisions.append({"source_entity_id": source_id,
                                                "target_entity_id": target,
                                                "reason": "NO_GLOBAL_QUERY_SUPPORT"})
                    continue
                priority = (-query_scores[target], 0 if target in seed_ranks else 1, target)
                if target not in admitted:
                    group = article_groups[target]
                    victim = None
                    if len(pool) == 100:
                        counts = Counter(article_groups[value] for value in pool)
                        duplicate_slots = [value for value in pool
                                           if value not in protected and value != source_id
                                           and counts[article_groups[value]] > 1]
                        replaceable = duplicate_slots or [
                            value for value in pool if value not in protected and value != source_id
                            and (group not in counts or article_groups[value] == group)
                        ]
                        victim = max(replaceable, key=priorities.__getitem__, default=None)
                        if victim is None or priority >= priorities[victim]:
                            admission_decisions.append({
                                "source_entity_id": source_id, "target_entity_id": target,
                                "target_rank": target_rank,
                                "global_query_rank": query_ranks[target],
                                "reason": "NOT_BETTER_GLOBAL_QUERY_SUPPORT",
                            })
                            continue
                        pool.remove(victim)
                        admitted.remove(victim)
                    pool.append(target)
                    admitted.add(target)
                    admission_decisions.append({
                        "source_entity_id": source_id, "target_entity_id": target,
                        "target_rank": target_rank, "global_query_rank": query_ranks[target],
                        "global_query_score": query_scores[target],
                        "priority": list(priority),
                        "replaced_priority": list(priorities[victim]) if victim else None,
                        "replaced_entity_id": victim, "reason": "GLOBAL_QUERY_SUPPORT_ADMISSION",
                    })
                priorities[target] = min(priorities.get(target, priority), priority)
                paths.append({"source_entity_id": source_id, "target_entity_id": target,
                              "edge_id": edge_id, "edge_ids": [edge_id, *structure_edges],
                              "depth": depth + 1})
                queue.append((target, depth + 1))
    paths = [path for path in paths if path["source_entity_id"] in admitted
             and path["target_entity_id"] in admitted]
    return pool, {"paths": paths, "edges_examined": examined,
                  "nodes_examined": len(examined_nodes),
                  "admission_policy": "GLOBAL_QUERY_SUPPORT_ARTICLE_COVERAGE_V3",
                  "query_supported_candidates": len(query_candidates),
                  "admission_decisions": admission_decisions,
                  "document_targets_scored": {key: len(value)
                                              for key, value in document_cache.items()}}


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
    article_groups = _article_groups(engine, units)
    channels, complete = _retrieve_channels(engine, question, plan, allowed)
    candidates = rank_fusion_candidates(channels["exact_reference"], channels["dense"], channels["bm25"])
    fused = _diverse_seeds(candidates, article_groups)
    pool, expansion = _expand(engine, graph, units,
                              [row["source_entity_id"] for row in fused], complete, article_groups)
    windows, context_units, structure_sources = content_reranker_windows(graph, units, pool)
    if engine.reranker is None:
        engine.reranker = B0Reranker(device=engine.device, max_length=engine.reranker_max_length,
                                    batch_size=engine.reranker_batch_size)
    info = engine.reranker.model_info
    if (info.get("name") != "BAAI/bge-reranker-v2-m3"
            or info.get("revision") != "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
            or info.get("max_length") != engine.reranker_max_length
            or info.get("batch_size") != engine.reranker_batch_size):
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
        if (original is None or row["unit_id"] in seen
                or row.get("text") != original["text"]
                or row.get("source_entity_id") != original["source_entity_id"]
                or isinstance(score, bool) or not isinstance(score, (int, float))
                or not isfinite(score)):
            raise ValueError("reranker content đổi mapping/text hoặc score không hữu hạn")
        seen.add(row["unit_id"])
        ranked.append({**row, "row_id": engine.row_by_entity[row["source_entity_id"]],
                       "source_provenance": units[row["source_entity_id"]]["provenance"]})
    ranked.sort(key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]))
    return {
        "system": "C1", "task_mode": "SNAPSHOT_QA", "scope": "SOURCE_CONTENT_RETRIEVAL",
        "status": "RETRIEVAL_COMPLETE", "end_stage": "RERANKER",
        "normative_answer_verified": False, "eligibility": None,
        "snapshot_cutoff": engine.snapshot_cutoff, "query_plan": plan,
        "channels": channels, "fused_candidates": fused, "reranked_candidates": ranked,
        "reranker_context_units": context_units,
        "reranker_structural_context_sources": structure_sources,
        "graph_expansion": expansion, "graph_binding": engine.graph_binding,
        "index_input_hashes": engine.index_input_hashes,
        "latency_seconds": perf_counter() - started,
    }
