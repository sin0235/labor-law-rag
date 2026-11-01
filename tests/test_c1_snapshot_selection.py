"""Snapshot dùng selector C1 theo issue/target, không tạo quyết định hiệu lực giả."""

import hashlib
from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content, c1_snapshot
from labor_law_rag.retrieval.c1_snapshot import expand_snapshot_candidates, select_snapshot_evidence


def _unit(uid, number, path, body):
    header = f"[DOCUMENT] {number} — Văn bản fixture\n[STRUCTURE] " + " > ".join(path)
    text = header + "\n[TEXT] " + body
    unit = {
        "unit_id": uid,
        "source_entity_id": "v-" + uid,
        "source_entity_type": "PROVISION_VERSION",
        "unit_type": "PROVISION_VERSION",
        "text_raw": body,
        "context_header": header,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "verification_status": "VERIFIED",
        "temporal": {"fixture": "UNKNOWN"},
        "provenance": {
            "artifact_id": "a-" + uid,
            "artifact_sha256": "a" * 64,
            "source_content_hash": "b" * 64,
            "source_locator": "$.text",
            "official_source_url": "https://example.test/" + uid,
        },
    }
    metadata = {
        "unit_id": uid,
        "source_entity_id": unit["source_entity_id"],
        "unit_type": "PROVISION_VERSION",
        "document": {"number": number, "title": "Văn bản fixture"},
        "structure": {"path": path},
        "provenance": unit["provenance"],
    }
    return unit, metadata


def _inputs():
    question = "Đọc Điều 1 của 01/TEST và Điều 2 của 02/TEST."
    issues = [
        {
            "issue_id": f"I{i}",
            "text": question,
            "evidence_role": "DIRECT_RULE",
            "required_evidence_roles": ["DIRECT_RULE"],
            "time_basis": "EXPLICIT_QUERY_DATE",
            "legal_interval": {"start": "2030-01-01", "end": "2031-01-01"},
            "case_fact_ids": [],
            "explicit_document_refs": [{"number": f"0{i}/TEST"}],
            "explicit_provision_refs": [
                {"document_number": f"0{i}/TEST", "path": [f"ARTICLE:{i}"]}
            ],
        }
        for i in (1, 2)
    ]
    plan = {
        "question": question,
        "issues": issues,
        "case_facts": [],
        "legal_as_of": None,
        "explicit_document_refs": [],
        "explicit_provision_refs": [],
        "unresolved_fields": [],
    }
    specs = [
        ("long", "01/TEST", ["ARTICLE:1"], "x" * 80, 5.0),
        ("short", "01/TEST", ["ARTICLE:1"], "A", 4.0),
        ("second", "02/TEST", ["ARTICLE:2"], "B" * 25, 3.0),
    ]
    units, metadata, ranked = {}, {}, []
    for uid, number, path, body, score in specs:
        unit, row = _unit(uid, number, path, body)
        units[unit["source_entity_id"]] = unit
        metadata[uid] = row
        ranked.append(
            {
                "unit_id": uid,
                "source_entity_id": unit["source_entity_id"],
                "text": unit["retrieval_text"],
                "reranker_score": score,
            }
        )
    result = {
        "task_mode": "SNAPSHOT_QA",
        "query_plan": plan,
        "fused_candidates": [{"source_entity_id": r["source_entity_id"]} for r in ranked],
        "reranked_candidates": ranked,
        "graph_expansion": {"paths": []},
    }
    return units, metadata, result


def _select(units, metadata, result, budget):
    return select_snapshot_evidence(
        result,
        units,
        metadata,
        SimpleNamespace(nodes={}, edges={}, outgoing={}),
        token_budget=budget,
        count_evidence_tokens=lambda rows: sum(len(r["text"]) for r in rows),
    )


def test_snapshot_reuses_backtracking_to_keep_both_requested_targets():
    units, metadata, result = _inputs()
    before = deepcopy((units, result))
    selected = _select(units, metadata, result, 90)
    assert selected["status"] == "READY"
    assert {r["unit_id"] for r in selected["selected_evidence"]} == {"short", "second"}
    assert selected["generator_context"]["task_mode"] == "SNAPSHOT_QA"
    assert selected["token_count"] <= 90
    assert selected["normative_answer_verified"] is False
    assert selected["eligibility"] is None
    assert (units, result) == before


def test_snapshot_cannot_replace_requested_whole_article_with_a_child():
    units, metadata, result = _inputs()
    child, row = _unit("child", "01/TEST", ["ARTICLE:1", "CLAUSE:1"], "A")
    units[child["source_entity_id"]] = child
    metadata["child"] = row
    result["reranked_candidates"] = [
        {
            "unit_id": "child",
            "source_entity_id": child["source_entity_id"],
            "text": child["retrieval_text"],
            "reranker_score": 9.0,
        }
    ]
    result["fused_candidates"] = [{"source_entity_id": child["source_entity_id"]}]
    selected = _select(units, metadata, result, 90)
    assert selected["status"] == "INSUFFICIENT_EVIDENCE"
    assert any(r["reason_code"] == "MISSING_REFERENCED_EVIDENCE" for r in selected["diagnostics"])


@pytest.mark.parametrize("issue_id_present", [True, False])
def test_snapshot_keeps_ambiguous_locator_scoped_and_does_not_treat_it_as_time_clarification(
    issue_id_present,
):
    units, metadata, result = _inputs()
    result["query_plan"]["unresolved_fields"] = [
        {
            "field": "document_number",
            "reason": "AMBIGUOUS_PROVISION_SCOPE",
            "source_span": {"start": 2, "end": 10},
            **({"issue_id": "I1"} if issue_id_present else {}),
        },
        {"issue_id": "I2", "field": "legal_as_of", "reason": "MISSING_LEGAL_TIME"},
    ]
    for issue, start in zip(result["query_plan"]["issues"], (0, 20), strict=True):
        issue["source_span"] = {"start": start, "end": start + 20}
    selected = _select(units, metadata, result, 1000)
    assert selected["status"] == "INSUFFICIENT_EVIDENCE"
    assert selected["reason_code"] == "AMBIGUOUS_PROVISION_SCOPE"
    assert selected["missing_issue_roles"] == [("I1", "SOURCE_CONTENT")]


@pytest.mark.parametrize("tamper", ["text", "source_entity_id", "reranker_score"])
def test_snapshot_rejects_foreign_ranked_text_or_mapping(tamper):
    units, metadata, result = _inputs()
    result["reranked_candidates"][0][tamper] = (
        float("nan") if tamper == "reranker_score" else "outside"
    )
    with pytest.raises(ValueError):
        _select(units, metadata, result, 1000)


@pytest.mark.parametrize("proof", [True, False])
@pytest.mark.parametrize("has_interval", [True, False])
def test_snapshot_admits_a_proved_path_group_without_requiring_target_top100(
    proof, has_interval, monkeypatch
):
    units, metadata, complete = {}, {}, []
    for i in range(101):
        unit, row = _unit(f"s{i}", "01/TEST", [f"ARTICLE:{i + 1}"], f"Nguồn {i}")
        sid = unit["source_entity_id"]
        units[sid] = unit
        metadata[unit["unit_id"]] = row
        complete.append({"source_entity_id": sid, "rank": i + 1, "score": 3 / (61 + i)})
    source, target = complete[0]["source_entity_id"], complete[-1]["source_entity_id"]
    edge = {
        "edge_id": "reference",
        "edge_type": "REFERENCES",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": source,
        "target_entity_type": "PROVISION_VERSION",
        "target_entity_id": target,
    }
    graph = SimpleNamespace(
        nodes={}, edges={"reference": edge}, outgoing={("PROVISION_VERSION", source): ["reference"]}
    )
    for module in (c1_content, c1_snapshot):
        monkeypatch.setattr(module, "_content_semantic_source_proof_ok", lambda *args: proof)
    plan = {
        "question": "Đọc quy định và dẫn chiếu",
        "issues": [
            {
                "issue_id": "I1",
                "text": "Đọc quy định",
                "explicit_document_refs": [],
                "explicit_provision_refs": [],
                "case_fact_ids": [],
            }
        ],
    }
    if has_interval:
        plan["issues"][0]["legal_interval"] = {"start": "2030-01-01", "end": "2031-01-01"}
    engine = SimpleNamespace(graph_config={}, metadata_by_unit_id=metadata)
    ids, expansion = expand_snapshot_candidates(
        engine, graph, units, plan, complete[:100], complete, {sid: (sid,) for sid in units}
    )
    assert len(ids) == len(set(ids)) == 100
    assert (target in ids) is proof
    if proof:
        assert {source, target} <= set(ids[:2])
        assert expansion["paths"][0]["edge_ids"] == ["reference"]
    else:
        assert expansion["paths"] == []


@pytest.mark.parametrize("failure", ["proof", "source", "target", "edge_chain"])
def test_snapshot_path_replay_rejects_tampered_proof_or_endpoints(failure, monkeypatch):
    edge = {
        "edge_id": "r",
        "edge_type": "REFERENCES",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": "source",
        "target_entity_type": "PROVISION_VERSION",
        "target_entity_id": "target",
    }
    graph = SimpleNamespace(nodes={}, edges={"r": edge})
    path = {"source_entity_id": "source", "target_entity_id": "target", "edge_ids": ["r"]}
    monkeypatch.setattr(
        c1_snapshot, "_content_semantic_source_proof_ok", lambda *args: failure != "proof"
    )
    if failure == "source":
        edge["source_entity_id"] = "other"
    if failure == "target":
        edge["target_entity_id"] = "other"
    if failure == "edge_chain":
        path["edge_ids"].append("missing")
    with pytest.raises(ValueError, match="snapshot"):
        c1_snapshot.validated_source_paths(graph, {"source": {}, "target": {}}, [path])
