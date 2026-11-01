"""Kiểm closure family lịch sử bằng các ca nguồn nhỏ, tổng hợp."""

import json

import pytest

from labor_law_rag.evaluation import source_history_families
from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.parsing.source_text import visible_html_text


def _projection_clauses(tmp_path, document_number="18/2025/NĐ-CP"):
    html = (
        "<h2>Điều 20. Quy định thứ nhất</h2>"
        "<p>Quy tắc Article 20.</p>"
        "<p>Căn cứ ngày 01/01/2020.</p>"
        "<p>Căn cứ ngày hết hiệu lực.</p>"
        "<p>Căn cứ phạm vi.</p>"
        "<p>Căn cứ hành động.</p>"
        "<p>Ngày hiệu lực hành động.</p>"
        "<h2>Điều 21. Quy định thứ hai</h2>"
        "<p>Quy tắc Article 21.</p>"
    )
    raw = canonical({"data": {"documentContent": {"content": html}}})
    source_path = tmp_path / "expand" / "source.json"
    source_path.parent.mkdir(parents=True)
    source_path.write_bytes(raw)
    sha = digest(raw)
    source = {
        "path": "expand/source.json",
        "sha256": sha,
        "revision": sha,
        "source_url": "https://vbpl.example.test/source",
        "locator": "$.data.documentContent.content",
        "checked_at": "2026-10-17T00:00:00+00:00",
    }
    text = visible_html_text(html)
    values = {
        "rule": "Quy tắc Article 20.",
        "start": "Căn cứ ngày 01/01/2020.",
        "end": "Căn cứ ngày hết hiệu lực.",
        "scope": "Căn cứ phạm vi.",
        "action": "Căn cứ hành động.",
        "effective": "Ngày hiệu lực hành động.",
        "other": "Quy tắc Article 21.",
    }
    clauses = {}
    for key, value in values.items():
        start = text.index(value)
        clauses[key] = {
            "source": source,
            "source_span": {"start": start, "end": start + len(value)},
            "text": value,
            "document_number": document_number,
        }
    return clauses


def _history_label():
    return {
        "query_id": "history-q",
        "issues": [
            {
                "scope_coverage_basis": ["scope"],
                "stages": [
                    {
                        "rule_clause_ids": ["rule"],
                        "start_basis": ["start"],
                        "end_basis": ["end"],
                    }
                ],
                "actions": [{"basis": ["action"], "effective_basis": ["effective"]}],
            }
        ],
    }


def _clause(article_key, start=0, end=5, sha="f" * 64):
    return {
        "article_key": article_key,
        "source": {"sha256": sha, "source_url": "https://vbpl.example.test/source"},
        "source_span": {"start": start, "end": end},
    }


def _family_args(record_ids, targets, clauses):
    groups, exclusions = [], []
    for record_id in record_ids:
        family_id = "old:" + record_id
        groups.append(
            {
                "family_id": family_id,
                "record_ids": [record_id],
                "exposed": False,
                "exposure_matches": [],
            }
        )
        exclusions.append(
            {
                "query_id": record_id,
                "case_checksum": record_id * 64,
                "family_id": family_id,
                "article_keys": [],
                "context_ids": [],
                "role": "PROTECTED_SOURCE_EVALUATION",
            }
        )
    labels = []
    for record_id, (target_ids, proof_ids) in targets.items():
        labels.append(
            {
                "query_id": record_id,
                "case_checksum": record_id * 64,
                "issues": [
                    {
                        "alternative_evidence_sets": [[{"clause_id": key} for key in target_ids]],
                        "fact_requirements": [],
                        "temporal_applicability_gold": [
                            {
                                "candidate_clause_id": target_ids[0],
                                "basis": proof_ids,
                            }
                        ],
                    }
                ],
            }
        )
    return (
        groups,
        exclusions,
        labels,
        clauses,
        {"complete": False, "records": []},
        list(record_ids),
    )


def _mock_history_inputs(monkeypatch, args):
    lineage = {
        "source_manifest_sha256": "a" * 64,
        "gold_manifest_sha256": "b" * 64,
        "parent_family_manifest_sha256": "c" * 64,
        "history_manifest_sha256": "d" * 64,
        "history_input_sha256": {"labels.jsonl": "e" * 64},
        "source_records_sha256": "f" * 64,
    }
    edges = []
    previous = []
    monkeypatch.setattr(
        source_history_families,
        "history_family_inputs",
        lambda *_: (args, lineage, edges, previous),
    )
    return lineage


def test_history_projection_uses_validated_headings_and_separates_target_from_proof(tmp_path):
    clauses = _projection_clauses(tmp_path)

    projected, mapped = source_history_families._history_projection(
        [_history_label()], clauses, tmp_path
    )

    issue = projected[0]["issues"][0]
    targets = {
        item["clause_id"] for branch in issue["alternative_evidence_sets"] for item in branch
    }
    proof = set(issue["temporal_applicability_gold"][0]["basis"])
    assert targets == {"history:rule", "history:action"}
    assert proof == {"history:start", "history:end", "history:scope", "history:effective"}
    assert mapped["history:rule"]["article_key"] == "18/2025/NĐ-CP::article:20"
    assert mapped["history:other"]["article_key"] == "18/2025/NĐ-CP::article:21"


def test_history_projection_leaves_numberless_article_key_unset(tmp_path):
    clauses = _projection_clauses(tmp_path, "KHÔNG SỐ")

    _, mapped = source_history_families._history_projection([], clauses, tmp_path)

    assert mapped["history:rule"]["article_key"] is None


def test_history_projection_rejects_source_span_mismatch(tmp_path):
    clauses = _projection_clauses(tmp_path)
    clauses["rule"]["text"] = "Văn bản không có trong nguồn."

    with pytest.raises(ValueError, match="Span lịch sử"):
        source_history_families._history_projection([], clauses, tmp_path)


def test_date_proof_does_not_merge_families_or_create_proof_only_edges():
    args = _family_args(
        ["a", "b"],
        {"a": (["rule20"], ["date21"]), "b": (["rule21"], [])},
        {
            "rule20": _clause("LAW::article:20"),
            "date21": _clause("LAW::article:21", 10, 15),
            "rule21": _clause("LAW::article:21", 20, 25),
        },
    )

    outputs = source_history_families._derive(args, [], [])

    assert {tuple(group["record_ids"]) for group in outputs["groups.jsonl"]} == {
        ("a",),
        ("b",),
    }
    assert outputs["gold_ledger.jsonl"][0]["verification_only_article_keys"] == ["LAW::article:21"]
    assert outputs["additional_edges.jsonl"] == []


def test_true_article_20_targets_merge_families():
    args = _family_args(
        ["a", "b"],
        {"a": (["target-a"], []), "b": (["target-b"], [])},
        {
            "target-a": _clause("LAW::article:20", 0, 5),
            "target-b": _clause("LAW::article:20", 10, 15),
        },
    )

    outputs = source_history_families._derive(args, [], [])

    assert [group["record_ids"] for group in outputs["groups.jsonl"]] == [["a", "b"]]
    assert outputs["additional_edges.jsonl"][0]["article_key"] == "LAW::article:20"


def test_unknown_source_falls_back_to_overlapping_target_spans():
    args = _family_args(
        ["a", "b"],
        {"a": (["span-a"], []), "b": (["span-b"], [])},
        {
            "span-a": _clause(None, 0, 10),
            "span-b": _clause(None, 5, 15),
        },
    )

    outputs = source_history_families._derive(args, [], [])

    assert [group["record_ids"] for group in outputs["groups.jsonl"]] == [["a", "b"]]
    assert outputs["gold_ledger.jsonl"][0]["target_article_keys"] == []
    assert outputs["additional_edges.jsonl"][0]["kind"] == "GOLD_TARGET_SOURCE_SPAN"


def test_grouping_preserves_previous_protections_and_removes_parent_family_edges():
    args = _family_args(
        ["a", "b"],
        {"a": (["target-a"], []), "b": (["target-b"], [])},
        {
            "target-a": _clause("LAW::article:20", 0, 5),
            "target-b": _clause("LAW::article:20", 10, 15),
        },
    )
    previous = [
        {
            "query_id": "a",
            "article_keys": ["PROTECTED::article:9"],
            "context_ids": ["protected-context"],
        }
    ]
    edges = [
        {"key": "parent-family:old:a"},
        {"key": "question-neighbor:1"},
    ]

    outputs = source_history_families._derive(args, edges, previous)

    protected = next(row for row in outputs["train_exclusions.jsonl"] if row["query_id"] == "a")
    assert "PROTECTED::article:9" in protected["article_keys"]
    assert "protected-context" in protected["context_ids"]
    assert [edge["key"] for edge in outputs["question_edges.jsonl"]] == ["question-neighbor:1"]


def test_build_and_verify_keep_fixed_input_denominators(tmp_path, monkeypatch):
    args = _family_args(
        ["a", "b", "c"],
        {"a": (["target-a"], []), "b": (["target-b"], [])},
        {
            "target-a": _clause("LAW::article:20", 0, 5),
            "target-b": _clause("LAW::article:20", 10, 15),
        },
    )
    _mock_history_inputs(monkeypatch, args)
    output = tmp_path / "expand" / "history-families"

    manifest = source_history_families.build_history_family_audit(
        tmp_path / "dataset",
        tmp_path / "gold",
        tmp_path / "parent",
        tmp_path / "history",
        tmp_path,
        output,
    )

    assert manifest["namespace"] == "expand"
    assert manifest["counts"]["records"] == 3
    assert manifest["counts"]["queries"] == 3
    assert manifest["counts"]["gold_queries"] == 2
    assert source_history_families.verify_history_family_audit(
        output,
        tmp_path / "dataset",
        tmp_path / "gold",
        tmp_path / "parent",
        tmp_path / "history",
        tmp_path,
    ) == {"valid": True, "records": 3, "queries": 3}


def test_build_does_not_overwrite_existing_audit(tmp_path, monkeypatch):
    args = _family_args(["a"], {"a": (["target"], [])}, {"target": _clause("LAW::article:20")})
    _mock_history_inputs(monkeypatch, args)
    output = tmp_path / "expand" / "history-families"
    call = lambda: source_history_families.build_history_family_audit(
        tmp_path / "dataset",
        tmp_path / "gold",
        tmp_path / "parent",
        tmp_path / "history",
        tmp_path,
        output,
    )
    call()

    with pytest.raises(FileExistsError):
        call()


@pytest.mark.parametrize("tamper", ["manifest", "payload"])
def test_verify_rejects_forged_manifest_or_tampered_payload(tmp_path, monkeypatch, tamper):
    args = _family_args(["a"], {"a": (["target"], [])}, {"target": _clause("LAW::article:20")})
    _mock_history_inputs(monkeypatch, args)
    output = tmp_path / "expand" / "history-families"
    source_history_families.build_history_family_audit(
        tmp_path / "dataset",
        tmp_path / "gold",
        tmp_path / "parent",
        tmp_path / "history",
        tmp_path,
        output,
    )
    if tamper == "manifest":
        manifest_path = output / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["counts"]["queries"] = 999
        manifest_path.write_bytes(canonical(manifest))
    else:
        payload_path = output / "groups.jsonl"
        payload_path.write_bytes(payload_path.read_bytes() + b"{}\n")

    with pytest.raises(ValueError):
        source_history_families.verify_history_family_audit(
            output,
            tmp_path / "dataset",
            tmp_path / "gold",
            tmp_path / "parent",
            tmp_path / "history",
            tmp_path,
        )


def _overlapping_history_inputs(tmp_path, monkeypatch, mutation=None, existing_gold=True):
    args = _family_args(
        ["a", "b"],
        {"a": (["main"], [])} if existing_gold else {},
        {"main": _clause("LAW::article:1")},
    )
    groups, exclusions = args[:2]
    groups[0].update(exposed=True, exposure_matches=[{"inventory_index": 0}])
    question = "Quy định thay đổi như thế nào?"
    url = "https://example.test/published-qa"
    records = [
        {
            "query_id": rid,
            "question": question if rid == "a" else "Câu khác?",
            "source": {"source_url": url if rid == "a" else url + "/b"},
        }
        for rid in ("a", "b")
    ]
    history_query = {"query_id": "a", "question": question, "task_mode": "NORMATIVE_QA"}
    history_label = {"query_id": "a", "question_source": {"source_url": url}}
    if mutation == "question":
        history_query["question"] += " Nội dung khác."
    elif mutation == "source":
        history_label["question_source"]["source_url"] += "/other"
    projected = [
        {
            "query_id": "a",
            "issues": [
                {
                    "alternative_evidence_sets": [[{"clause_id": "history:rule"}]],
                    "fact_requirements": [],
                    "temporal_applicability_gold": [],
                }
            ],
        }
    ]
    rowbytes = lambda rows: b"".join(canonical(row) for row in rows)
    parent_files = {
        "groups.jsonl": rowbytes(groups),
        "train_exclusions.jsonl": rowbytes(exclusions),
    }
    history_files = {
        "labels.jsonl": rowbytes([history_label]),
        "clauses.json": canonical({}),
        "cohort/queries.jsonl": rowbytes([history_query]),
    }
    lineage = {"source_manifest_sha256": "a" * 64, "gold_manifest_sha256": "b" * 64}
    monkeypatch.setattr(source_history_families, "family_inputs", lambda *_: (args, dict(lineage)))
    monkeypatch.setattr(
        source_history_families.source_families, "verify_family_audit", lambda *_: {}
    )

    def checked(path, *_):
        if path.name == "parent":
            return dict(lineage), "c" * 64, parent_files
        if path.name == "history":
            return {"counts": {"queries": 1}}, "d" * 64, history_files
        return {}, "a" * 64, {"records.jsonl": rowbytes(records)}

    monkeypatch.setattr(source_history_families, "_checked", checked)
    monkeypatch.setattr(
        source_history_families,
        "_history_projection",
        lambda *_: (projected, {"history:rule": _clause("LAW::article:2")}),
    )
    return source_history_families.history_family_inputs(
        tmp_path / "dataset", tmp_path / "gold", tmp_path / "parent", tmp_path / "history", tmp_path
    )


@pytest.mark.parametrize("existing_gold", [True, False])
def test_existing_question_can_gain_history_labels_without_duplicate_record(
    tmp_path, monkeypatch, existing_gold
):
    args, _lineage, edges, previous = _overlapping_history_inputs(
        tmp_path, monkeypatch, existing_gold=existing_gold
    )
    assert args[-1] == ["a", "b"]
    assert len(args[1]) == 2
    assert len(args[2]) == 1
    assert args[2][0]["case_checksum"] == "a" * 64
    assert len(args[2][0]["issues"]) == (2 if existing_gold else 1)
    result = source_history_families._derive(args, edges, previous)
    assert sum(len(g["record_ids"]) for g in result["groups.jsonl"]) == 2
    original = next(g for g in result["groups.jsonl"] if "a" in g["record_ids"])
    assert original["exposed"] is True
    protected = next(r for r in result["train_exclusions.jsonl"] if r["query_id"] == "a")
    assert "LAW::article:2" in protected["article_keys"]
    if existing_gold:
        assert "LAW::article:1" in protected["article_keys"]


@pytest.mark.parametrize("mutation", ["question", "source"])
def test_existing_history_id_requires_same_question_and_published_source(
    tmp_path, monkeypatch, mutation
):
    with pytest.raises(ValueError, match="khác câu hỏi hoặc nguồn"):
        _overlapping_history_inputs(tmp_path, monkeypatch, mutation=mutation)
