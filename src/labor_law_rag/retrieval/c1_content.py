"""Tra nội dung có nguồn bằng index C1; không xác lập applicability."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict, deque
from math import isfinite
from time import perf_counter

from labor_law_rag.chunking.b0_units import _window_slices
from labor_law_rag.retrieval._ranking import (
    _fuse_ranked_channels,
    rank_channel_hits,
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


def _retrieve_channels(engine, question, plan, allowed, source_groups):
    """Chấm một lần trên mask nguồn; giữ đuôi điểm cho graph nhưng seed vẫn top 100/kênh."""
    channels = {
        "exact_reference": retrieve_exact_reference_seeds(
            plan,
            engine.metadata_dir,
            namespace="expand",
            eligible_row_ids=allowed,
            limit=100,
        ),
    }
    for name, retriever in [("dense", engine.dense), ("bm25", engine.bm25)]:
        channels[name] = rank_channel_hits(
            name,
            retriever.score_rows(question, eligible_row_ids=allowed),
            retriever.metadata,
            len(allowed),
        )
    for hits in channels.values():
        if not isinstance(hits, list) or len(hits) > max(100, len(allowed)):
            raise ValueError("kênh content trả số hit không hợp lệ")
        for hit in hits:
            row = engine.metadata_by_row_id.get(hit.get("row_id"), {})
            if (
                hit.get("row_id") not in allowed
                or hit.get("unit_id") != row.get("unit_id")
                or hit.get("source_entity_id") != row.get("source_entity_id")
            ):
                raise ValueError("kênh content trả mapping ngoài source mask")
    complete = _fuse_ranked_channels([channels[k] for k in ("exact_reference", "dense", "bm25")])
    # Graph so seed và target trên cùng thang context; score PV riêng vẫn giữ để audit.
    contexts = {
        source_groups[row["source_entity_id"]]: row
        for row in _fuse_context_candidates(channels, source_groups, limit=None)
    }
    complete = sorted(
        (
            {
                **row,
                "source_score": row["score"],
                "score": contexts[source_groups[row["source_entity_id"]]]["score"],
                "context_group_id": contexts[source_groups[row["source_entity_id"]]][
                    "context_group_id"
                ],
            }
            for row in complete
        ),
        key=lambda row: (-row["score"], -row["source_score"], row["source_entity_id"]),
    )
    complete = [{**row, "rank": rank} for rank, row in enumerate(complete, 1)]
    return _context_channel_hits(channels, source_groups), complete


def _article_groups(engine, units):
    """Nhóm ngữ cảnh nguồn theo Điều/biểu mẫu/Khoản, không gộp identity/version."""
    groups = {}
    for source_id, unit in units.items():
        row = engine.metadata_by_unit_id[unit["unit_id"]]
        path = (row.get("structure") or {}).get("path", [])
        anchor_index = None
        for kind in ("ARTICLE", "FORM", "CLAUSE"):
            anchor_index = next(
                (i for i, part in enumerate(path) if part.startswith(kind + ":")), None
            )
            if anchor_index is not None:
                break
        artifact = unit["provenance"].get("artifact_id")
        groups[source_id] = (
            (artifact, *path[: anchor_index + 1])
            if anchor_index is not None and artifact
            else (source_id,)
        )
    return groups


def _context_channel_hits(channels, groups, *, limit: int | None = 100):
    """Lấy hit mạnh nhất mỗi ngữ cảnh trước cutoff, giữ riêng ID provision đại diện."""
    result = {}
    for name, hits in channels.items():
        selected, seen = [], set()
        for hit in hits:
            group = groups[hit["source_entity_id"]]
            if group in seen:
                continue
            seen.add(group)
            selected.append({**hit, "rank": len(selected) + 1})
            if len(selected) == limit:
                break
        result[name] = selected
    return result


def _fuse_context_candidates(channels, groups, *, limit: int | None = 100):
    """Cộng hỗ trợ trong cùng ngữ cảnh; limit=None giữ toàn bảng hỗ trợ cho graph."""
    weights = (3.0, 2.0, 1.0)
    names = ("exact_reference", "dense", "bm25")
    grouped = _context_channel_hits(channels, groups, limit=limit)
    proxies = []
    for name in names:
        members = []
        for hit in grouped[name]:
            group_id = (
                "context:"
                + hashlib.sha256(json.dumps(groups[hit["source_entity_id"]]).encode()).hexdigest()
            )
            members.append(
                {
                    **hit,
                    "source_entity_id": group_id,
                    "member_source_entity_id": hit["source_entity_id"],
                }
            )
        proxies.append(members)
    result = []
    for row in _fuse_ranked_channels(proxies, weights)[:limit]:
        supports = [
            (weight / (60 + hit["rank"]), hit["member_source_entity_id"], hit)
            for name, weight in zip(names, weights, strict=True)
            if (hit := row["channel_hits"][name]) is not None
        ]
        winner = min(supports, key=lambda value: (-value[0], value[1]))[2]
        hits = {
            name: (
                {**hit, "source_entity_id": hit["member_source_entity_id"]}
                if hit is not None
                else None
            )
            for name, hit in row["channel_hits"].items()
        }
        for hit in hits.values():
            if hit is not None:
                hit.pop("member_source_entity_id")
        result.append(
            {
                **row,
                "source_entity_id": winner["member_source_entity_id"],
                "channel_hits": hits,
                "fusion_scope": "SOURCE_CONTEXT",
                "context_group_id": row["source_entity_id"],
            }
        )
    return result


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
        parent_edges = [
            graph.edges[eid]
            for eid in graph.outgoing.get(("PROVISION_IDENTITY", identity_id), ())
            if graph.edges[eid].get("edge_type") == "STRUCTURAL_PARENT"
            and _content_structural_proof_ok(graph.edges[eid], graph)
        ]
        parents = {edge["target_entity_id"] for edge in parent_edges}
        if len(parents) != 1:
            break
        parent_id = next(iter(parents))
        candidates = [
            units[value]
            for value in versions_by_identity.get(parent_id, ())
            if units[value]["provenance"]["artifact_id"] == artifact
        ]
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


def content_reranker_windows(graph, units, pool):
    """Chấm đầy đủ chuỗi nguồn đã kiểm, không lặp con trong nguyên văn cha."""
    windows, context_units, structure_sources = [], {}, {}
    versions = defaultdict(list)
    for (kind, version_id), node in graph.nodes.items():
        if kind == "PROVISION_VERSION" and version_id in units:
            versions[node["provision_id"]].append(version_id)
    for source_id in pool:
        unit = units[source_id]
        selected = content_context_units(content_unit_chain(graph, units, source_id, versions))
        parts = []
        for position, context in enumerate(selected):
            text = context["retrieval_text"]
            marker = "[TEXT] " if text.startswith("[TEXT] ") else "\n[TEXT] "
            header, separator, body = text.partition(marker)
            if not separator or body != context["text_raw"]:
                raise ValueError("unit đích không có body/header nguồn nhất quán")
            sources = context.get("structural_context_sources", [])
            if not isinstance(sources, list) or ("[STRUCTURAL_CONTEXT]" in header) != bool(sources):
                raise ValueError("context index thiếu source binding hoặc không khớp header")
            # Ngữ cảnh của ancestor cao nhất chưa có trong chain; các đoạn con đã có cha.
            if position:
                header = header.partition("\n[STRUCTURAL_CONTEXT]\n")[0]
            parts.append(f"{header}\n[TEXT] {body}" if header else f"[TEXT] {body}")
        text = "\n\n".join(parts)
        windows.append({"unit_id": unit["unit_id"], "source_entity_id": source_id, "text": text})
        context_units[unit["unit_id"]] = [context["unit_id"] for context in selected]
        structure_sources[unit["unit_id"]] = [
            {
                "unit_id": context["unit_id"],
                "source_entity_id": context["source_entity_id"],
                "source_provenance": context["provenance"],
            }
            for context in selected
        ]
    return windows, context_units, structure_sources


def content_context_units(chain):
    """Không lặp descendant nếu nguyên văn của nó đã nằm trọn trong ancestor có proof."""
    selected = []
    for unit in chain:
        if not any(unit["text_raw"] in parent["text_raw"] for parent in selected):
            selected.append(unit)
    return selected


def content_target_text(unit):
    """Passage riêng của unit đích giữ nguyên văn và các heading có nguồn."""
    text, raw = unit["retrieval_text"], unit["text_raw"]
    marker = "[TEXT] " if text.startswith("[TEXT] ") else "\n[TEXT] "
    header, separator, body = text.partition(marker)
    sources = unit.get("structural_context_sources", [])
    if (
        not separator
        or body != raw
        or not raw.strip()
        or not isinstance(sources, list)
        or ("[STRUCTURAL_CONTEXT]" in header) != bool(sources)
    ):
        raise ValueError("passage đích không khớp body/header nguồn")
    documents = list(
        dict.fromkeys(line for line in header.splitlines() if line.startswith("[DOCUMENT] "))
    )
    if len(documents) > 1:
        raise ValueError("passage đích có nhiều tài liệu nguồn")
    scopes = []
    for source in sources:
        scope = source.get("text")
        if not isinstance(scope, str) or not scope.strip():
            raise ValueError("passage đích thiếu heading nguồn")
        if scope not in scopes and scope not in raw:
            scopes.append(scope)
    return "\n\n".join([*documents, *scopes, raw])


def canonical_content_windows(window, context_unit_ids, metadata):
    """Dùng cùng cửa sổ nguồn B0 cho relevance; context/citation gốc vẫn được giữ."""
    blocks = window["text"].split("\n\n[DOCUMENT] ")
    if not context_unit_ids or len(blocks) != len(context_unit_ids):
        raise ValueError("context nguồn thiếu unit hoặc không khớp block")
    owner = metadata[window["unit_id"]]
    if owner["source_entity_id"] != window["source_entity_id"]:
        raise ValueError("context nguồn đổi mapping của unit đích")
    artifact = owner["provenance"]["artifact_id"]
    bound = []
    for index, (uid, block) in enumerate(zip(context_unit_ids, blocks, strict=True)):
        block = ("[DOCUMENT] " if index else "") + block
        header, marker, body = block.partition("\n[TEXT] ")
        member = metadata[uid]
        documents = [line for line in header.splitlines() if line.startswith("[DOCUMENT] ")]
        if (
            not marker
            or not body.strip()
            or len(documents) != 1
            or member["provenance"]["artifact_id"] != artifact
        ):
            raise ValueError("context nguồn thiếu body hoặc trộn artifact")
        path = member["structure"]["path"]
        if not path or path != owner["structure"]["path"][: len(path)]:
            raise ValueError("context nguồn không phải ancestor của unit đích")
        bound.append(
            {
                "uid": uid,
                "path": member["structure"]["path"],
                "document": documents[0],
                "body": body,
            }
        )
    anchor = next(
        (
            i
            for i, value in enumerate(bound)
            if value["path"] and value["path"][-1].startswith("ARTICLE:")
        ),
        None,
    )
    selected = bound[anchor:] if anchor is not None else bound
    if len({value["document"] for value in selected}) != 1:
        raise ValueError("context nguồn trộn tài liệu")
    path = selected[0]["path"][-1] if anchor is not None else " > ".join(owner["structure"]["path"])
    header = selected[0]["document"] + "\n[STRUCTURE] " + path
    body = "\n\n".join(value["body"] for value in selected)
    return [
        {
            "text": header + "\n[TEXT] " + part["text"],
            "word_start": part["word_start"],
            "word_end": part["word_end"],
            "provider_unit_ids": [value["uid"] for value in selected],
        }
        for part in _window_slices(body)
    ]


def rerank_content_windows(reranker, question, windows, units, context_windows):
    """Chấm các cửa sổ nguồn cùng định dạng; giữ context gốc cho bước sau."""
    expected = {row["unit_id"]: row for row in windows}
    if len(expected) != len(windows) or len({row["source_entity_id"] for row in windows}) > 100:
        raise ValueError("reranker content trùng unit hoặc vượt budget source")
    if set(context_windows) != set(expected):
        raise ValueError("reranker content thiếu hoặc thừa context nguồn")
    inputs, windows_by_unit = {}, {}
    for row in windows:
        unit = units[row["source_entity_id"]]
        if unit["unit_id"] != row["unit_id"]:
            raise ValueError("reranker content đổi mapping/text của unit")
        content_target_text(unit)  # Vẫn kiểm body/header của owner, không chấm thêm view đích.
        frames = context_windows[row["unit_id"]]
        if not isinstance(frames, list) or not frames:
            raise ValueError("reranker content không có cửa sổ nguồn")
        context_ids = []
        for frame in frames:
            text = frame["text"]
            if (
                not isinstance(text, str)
                or not text.strip()
                or not isinstance(frame["provider_unit_ids"], list)
                or not frame["provider_unit_ids"]
                or any(not isinstance(uid, str) or not uid for uid in frame["provider_unit_ids"])
                or type(frame["word_start"]) is not int
                or type(frame["word_end"]) is not int
                or not 0 <= frame["word_start"] < frame["word_end"]
            ):
                raise ValueError("reranker content sai body hoặc span nguồn")
            wid = (
                "content-source-window:"
                + hashlib.sha256(
                    json.dumps([row["unit_id"], text], ensure_ascii=False).encode()
                ).hexdigest()
            )
            value = {"unit_id": wid, "source_entity_id": row["source_entity_id"], "text": text}
            if wid in inputs and inputs[wid] != value:
                raise ValueError("reranker content trùng window nguồn")
            inputs[wid] = value
            context_ids.append((wid, frame))
        windows_by_unit[row["unit_id"]] = context_ids
    actual = reranker.rerank(question, list(inputs.values())) if inputs else []
    if not isinstance(actual, list) or len(actual) != len(inputs):
        raise ValueError("reranker content thiếu hoặc thừa passage")
    scored = {}
    for row in actual:
        if not isinstance(row, dict):
            raise TypeError("reranker content đổi mapping/text của passage")
        original = inputs.get(row.get("unit_id"))
        value = row.get("reranker_score")
        if (
            original is None
            or row["unit_id"] in scored
            or any(row.get(key) != field_value for key, field_value in original.items())
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(value)
        ):
            raise ValueError("reranker content đổi mapping/text hoặc score không hữu hạn")
        scored[row["unit_id"]] = row
    result = []
    for uid, original in expected.items():
        contexts = [
            {**frame, **inputs[wid], "reranker_score": scored[wid]["reranker_score"]}
            for wid, frame in windows_by_unit[uid]
        ]
        context = max(contexts, key=lambda row: row["reranker_score"])
        result.append(
            {
                **original,
                "reranker_score": context["reranker_score"],
                "reranker_best_view": "context",
                "reranker_input_views": {"context": context},
                "reranker_context_window_scores": contexts,
            }
        )
    return sorted(
        result, key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"])
    )


def _expand(engine, graph, units, seeds, query_candidates, article_groups):
    """Chỉ đi dẫn chiếu có exact source span; không suy quan hệ thành hiệu lực."""
    config = engine.graph_config
    pool = list(seeds)
    admitted = set(pool)
    seed_ranks = {source_id: rank for rank, source_id in enumerate(seeds, 1)}
    query_ranks = {row["source_entity_id"]: row["rank"] for row in query_candidates}
    query_scores = {row["source_entity_id"]: row["score"] for row in query_candidates}
    priorities = {source_id: (-query_scores[source_id], 0, source_id) for source_id in seeds}
    protected = set(pool[:10])
    protected.update(
        row["source_entity_id"]
        for row in query_candidates
        if row["source_entity_id"] in seed_ranks
        and row.get("channel_hits", {}).get("exact_reference")
    )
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

    def identity_targets(identity_id):
        nonlocal examined
        members = []
        identity = ("PROVISION_IDENTITY", identity_id)
        if not examine_node(identity):
            return members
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
                members.append((target, [version_id]))
        return members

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
            for target, path in identity_targets(identity[1]):
                members.setdefault(target, [contains_id, *path])
        if not members:
            document_cache[document_id] = []
            return []
        # Toàn bộ score đã có: target sau top 100 vẫn được discovery trong văn bản có proof.
        document_cache[document_id] = [
            (row["source_entity_id"], members[row["source_entity_id"]])
            for row in query_candidates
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
            elif target_type == "PROVISION_IDENTITY":
                targets = identity_targets(target_id)
            else:
                ids = [target_id] if target_type == "PROVISION_VERSION" else []
                targets = [(target, []) for target in ids]
            for target_rank, (target, structure_edges) in enumerate(targets, 1):
                if target not in units or target == source_id:
                    continue
                if not examine_node(("PROVISION_VERSION", target)):
                    break
                if target not in query_scores:
                    admission_decisions.append(
                        {
                            "source_entity_id": source_id,
                            "target_entity_id": target,
                            "reason": "NO_GLOBAL_QUERY_SUPPORT",
                        }
                    )
                    continue
                priority = (-query_scores[target], 0 if target in seed_ranks else 1, target)
                if target not in admitted:
                    group = article_groups[target]
                    victim = None
                    if len(pool) == 100:
                        counts = Counter(article_groups[value] for value in pool)
                        duplicate_slots = [
                            value
                            for value in pool
                            if value not in protected
                            and value != source_id
                            and counts[article_groups[value]] > 1
                        ]
                        replaceable = duplicate_slots or [
                            value
                            for value in pool
                            if value not in protected
                            and value != source_id
                            and (group not in counts or article_groups[value] == group)
                        ]
                        victim = max(replaceable, key=priorities.__getitem__, default=None)
                        if victim is None or priority >= priorities[victim]:
                            admission_decisions.append(
                                {
                                    "source_entity_id": source_id,
                                    "target_entity_id": target,
                                    "target_rank": target_rank,
                                    "global_query_rank": query_ranks[target],
                                    "reason": "NOT_BETTER_GLOBAL_QUERY_SUPPORT",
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
                            "global_query_rank": query_ranks[target],
                            "global_query_score": query_scores[target],
                            "priority": list(priority),
                            "replaced_priority": list(priorities[victim]) if victim else None,
                            "replaced_entity_id": victim,
                            "reason": "GLOBAL_QUERY_SUPPORT_ADMISSION",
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
        "admission_policy": "GLOBAL_QUERY_SUPPORT_ARTICLE_COVERAGE_V3",
        "query_supported_candidates": len(query_candidates),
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
    article_groups = _article_groups(engine, units)
    channels, complete = _retrieve_channels(engine, question, plan, allowed, article_groups)
    fused = _fuse_context_candidates(channels, article_groups)
    pool, expansion = _expand(
        engine, graph, units, [row["source_entity_id"] for row in fused], complete, article_groups
    )
    windows, context_units, structure_sources = content_reranker_windows(graph, units, pool)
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
    canonical = {
        row["unit_id"]: canonical_content_windows(
            row, context_units[row["unit_id"]], engine.metadata_by_unit_id
        )
        for row in windows
    }
    reranked = rerank_content_windows(engine.reranker, question, windows, units, canonical)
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
        "reranker_context_units": context_units,
        "reranker_structural_context_sources": structure_sources,
        "reranker_view_policy": "SOURCE_CONTEXT_WINDOWS_V1",
        "graph_expansion": expansion,
        "graph_binding": engine.graph_binding,
        "index_input_hashes": engine.index_input_hashes,
        "latency_seconds": perf_counter() - started,
    }
