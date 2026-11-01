"""Fixture chỉ kiểm grounding và freeze; không tính thành câu hỏi đánh giá."""

import copy
import json
from pathlib import Path

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_gold import (
    build_source_gold,
    verify_source_gold,
)
from labor_law_rag.evaluation.source_scoring import score_gold_obligations


def _fixture(tmp_path):
    dataset = tmp_path / "expand" / "dataset"
    dataset.mkdir(parents=True)
    question = "Ngày 1/7/2022, quy định về hợp đồng lao động là gì?"
    query = {"query_id": "q", "question": question, "task_mode": "NORMATIVE_QA"}
    label = {
        "query_id": "q",
        "case_checksum": "c" * 64,
        "family_id": "f",
        "evaluation_role": "NO_MATCH_DECLARED_INVENTORY",
    }
    for name, value in [("queries.jsonl", query), ("labels.jsonl", label)]:
        (dataset / name).write_bytes(canonical(value))
    manifest = {
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "setting": "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
        "counts": {"queries": 1},
        "files_sha256": {
            name: digest((dataset / name).read_bytes())
            for name in ("queries.jsonl", "labels.jsonl")
        },
    }
    (dataset / "manifest.json").write_bytes(canonical(manifest))
    path = tmp_path / "expand" / "law.json"
    path.write_bytes(
        canonical(
            {
                "success": True,
                "data": {
                    "id": "fixture",
                    "docNum": "38/2022/NĐ-CP",
                    "title": "Nguồn fixture",
                    "documentContent": {
                        "content": "<p>Điều 1. Một điều kiện áp dụng phải được giữ.</p>"
                        "<p>Điều 2. Hai kết quả khác nhau tùy tình tiết.</p>"
                    },
                },
            }
        )
    )
    source = {
        "path": str(path),
        "sha256": digest(path.read_bytes()),
        "revision": digest(path.read_bytes()),
        "locator": "$.data.documentContent.content",
        "source_url": "https://vbpl.vn/fixture",
        "checked_at": "2026-10-17T00:00:00+00:00",
    }
    pack = {
        "schema_version": 2,
        "namespace": "expand",
        "source_manifest_sha256": digest((dataset / "manifest.json").read_bytes()),
        "sources": {"s": source},
        "clauses": {
            "a": {
                "source_id": "s",
                "article_key": "38/2022/NĐ-CP::article:1",
                "text": "Một điều kiện áp dụng phải được giữ.",
            },
            "b": {
                "source_id": "s",
                "article_key": "38/2022/NĐ-CP::article:2",
                "text": "Hai kết quả khác nhau tùy tình tiết.",
            },
        },
        "cases": [
            {
                "query_id": "q",
                "case_checksum": label["case_checksum"],
                "issue_coverage": "COMPLETE",
                "issues": [
                    {
                        "issue_id": "rule",
                        "question_text": "quy định về hợp đồng lao động là gì?",
                        "intent": "RULE_LOOKUP",
                        "evidence_scope": "RULE_EXPLANATION",
                        "alternative_evidence_sets": [
                            [
                                {"clause_id": "a", "role": "DIRECT_RULE"},
                                {"clause_id": "b", "role": "GUIDANCE"},
                            ],
                            [{"clause_id": "b", "role": "GUIDANCE"}],
                        ],
                        "fact_requirements": [
                            {
                                "field": "personal_history",
                                "state": "NOT_REQUIRED",
                                "basis": ["a"],
                                "rationale": "Hỏi quy tắc chung.",
                            }
                        ],
                        "temporal_applicability_gold": [
                            {
                                "candidate_clause_id": "a",
                                "role": "DIRECT_RULE",
                                "legal_date": "2022-07-01",
                                "question_date_text": "1/7/2022",
                                "expected": "TRUE",
                                "basis": ["a", "b"],
                                "rationale": "Fixture kiểm dữ liệu.",
                            }
                        ],
                    }
                ],
            }
        ],
    }
    path = tmp_path / "expand" / "pack.json"
    path.write_bytes(canonical(pack))
    return dataset, path, pack


@pytest.mark.parametrize("split_articles", [(1,), (2,), (1, 2)])
def test_gold_accepts_article_number_in_its_own_paragraph(tmp_path, split_articles):
    dataset, pack_path, pack = _fixture(tmp_path)
    source = pack["sources"]["s"]
    source_path = Path(source["path"])
    payload = json.loads(source_path.read_bytes())
    html = payload["data"]["documentContent"]["content"]
    for number in split_articles:
        html = html.replace(f"<p>Điều {number}. ", f"<p>Điều {number}.</p><p>")
    payload["data"]["documentContent"]["content"] = html
    source_path.write_bytes(canonical(payload))
    source["sha256"] = source["revision"] = digest(source_path.read_bytes())
    pack_path.write_bytes(canonical(pack))
    out = tmp_path / "expand" / "gold"
    build_source_gold(dataset, pack_path, tmp_path, out)
    assert verify_source_gold(out, dataset, tmp_path)["valid"] is True
    invalid = copy.deepcopy(pack)
    invalid["clauses"]["b"]["article_key"] = "38/2022/NĐ-CP::article:1"
    pack_path.write_bytes(canonical(invalid))
    with pytest.raises(ValueError, match="Span căn cứ không nằm trong Điều"):
        build_source_gold(dataset, pack_path, tmp_path, tmp_path / "expand" / "wrong")


def test_replacement_articles_stay_bound_to_the_amending_article(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    source = pack["sources"]["s"]
    source_path = Path(source["path"])
    payload = json.loads(source_path.read_bytes())
    payload["data"]["documentContent"]["content"] = (
        '<p class="prov-article">Điều 1.</p>'
        "<p>1. Sửa đổi, bổ sung Điều 7a và Điều 7b như sau:</p>"
        '<p class="prov-content">“Điều 7a. Nội dung thứ nhất.</p>'
        '<p class="prov-content">Điều 7b. Nội dung thứ hai.</p>'
        '<p class="prov-content">Một điều kiện áp dụng phải được giữ.”</p>'
        '<p class="prov-article">Điều 2. Hai kết quả khác nhau tùy tình tiết.</p>'
    )
    source_path.write_bytes(canonical(payload))
    source["sha256"] = source["revision"] = digest(source_path.read_bytes())
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "expand/gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    pack["clauses"]["a"]["article_key"] = "38/2022/NĐ-CP::article:7b"
    pack_path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="Span căn cứ không nằm trong Điều"):
        build_source_gold(dataset, pack_path, tmp_path, tmp_path / "expand/wrong")


def test_gold_freeze_checks_primary_spans_and_never_changes_runtime_inputs(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    before = (dataset / "queries.jsonl").read_bytes()
    out = tmp_path / "expand" / "gold"
    manifest = build_source_gold(dataset, pack_path, tmp_path, out)
    assert manifest["counts"]["queries"] == 1
    assert manifest["manual_review_required"] is False
    assert manifest["normative_gold_certified"] is False
    assert manifest["inference_executed"] is False
    assert (dataset / "queries.jsonl").read_bytes() == before
    label = json.loads((out / "labels.jsonl").read_bytes())
    assert (
        label["issues"][0]["alternative_evidence_sets"]
        == pack["cases"][0]["issues"][0]["alternative_evidence_sets"]
    )
    assert label["issues"][0]["temporal_applicability_gold"][0]["expected"] == "TRUE"
    clauses = json.loads((out / "clauses.json").read_bytes())
    assert clauses["a"]["source_span"]["text"] == pack["clauses"]["a"]["text"]
    assert verify_source_gold(out, dataset, tmp_path)["valid"] is True
    with pytest.raises(FileExistsError):
        build_source_gold(dataset, pack_path, tmp_path, out)


@pytest.mark.parametrize(
    "mutation",
    [
        "question",
        "checksum",
        "date",
        "empty_set",
        "missing_clause",
        "unproven_missing",
        "same_outcome",
        "ambiguous_span",
        "source_hash",
        "article",
        "unknown_schema",
    ],
)
def test_unbound_or_unproven_gold_is_rejected(tmp_path, mutation):
    dataset, path, pack = _fixture(tmp_path)
    changed = copy.deepcopy(pack)
    issue = changed["cases"][0]["issues"][0]
    if mutation == "question":
        issue["question_text"] = "câu không có trong input"
    if mutation == "checksum":
        changed["cases"][0]["case_checksum"] = "0" * 64
    if mutation == "date":
        issue["temporal_applicability_gold"][0]["legal_date"] = "2022-07-02"
    if mutation == "empty_set":
        issue["alternative_evidence_sets"] = [[]]
    if mutation == "missing_clause":
        issue["alternative_evidence_sets"] = [["absent"]]
    if mutation == "unproven_missing":
        issue["fact_requirements"][0]["state"] = "MISSING"
    if mutation == "same_outcome":
        issue["fact_requirements"][0].update(
            state="MISSING",
            branches=[
                {"value": "x", "outcome": "same", "basis": ["a"]},
                {"value": "y", "outcome": "same", "basis": ["b"]},
            ],
        )
    if mutation == "ambiguous_span":
        changed["clauses"]["a"]["text"] = "Điều"
    if mutation == "source_hash":
        changed["sources"]["s"]["sha256"] = "0" * 64
    if mutation == "article":
        changed["clauses"]["a"]["article_key"] = "38/2022/NĐ-CP::article:3"
    if mutation == "unknown_schema":
        changed["schema_version"] = 999
    path.write_bytes(canonical(changed))
    with pytest.raises(ValueError):
        build_source_gold(dataset, path, tmp_path, tmp_path / "expand" / "invalid")


def test_tampered_labels_cannot_verify_after_freeze(tmp_path):
    dataset, path, _pack = _fixture(tmp_path)
    out = tmp_path / "expand" / "gold"
    build_source_gold(dataset, path, tmp_path, out)
    (out / "labels.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="checksum"):
        verify_source_gold(out, dataset, tmp_path)


@pytest.mark.parametrize(
    "field,value", [("counts", {"queries": 500}), ("comprehensive_evaluation_ready", True)]
)
def test_manifest_cannot_inflate_counts_or_promote_readiness(tmp_path, field, value):
    dataset, path, _pack = _fixture(tmp_path)
    out = tmp_path / "expand" / "gold"
    manifest = build_source_gold(dataset, path, tmp_path, out)
    manifest[field] = value
    (out / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError, match="tái tạo"):
        verify_source_gold(out, dataset, tmp_path)


def test_repeated_article_number_in_annex_does_not_steal_main_body_span(tmp_path):
    dataset, path, pack = _fixture(tmp_path)
    source = pack["sources"]["s"]
    raw_path = Path(source["path"])
    payload = json.loads(raw_path.read_bytes())
    payload["data"]["documentContent"]["content"] += "<p>Điều 1. Nội dung mẫu phụ lục khác.</p>"
    raw_path.write_bytes(canonical(payload))
    source.update(sha256=digest(raw_path.read_bytes()), revision=digest(raw_path.read_bytes()))
    path.write_bytes(canonical(pack))
    result = build_source_gold(dataset, path, tmp_path, tmp_path / "expand" / "gold")
    assert result["counts"]["clauses"] == 2


def test_obligation_completion_uses_one_full_alternative_and_false_warning_denominator(tmp_path):
    dataset, path, _pack = _fixture(tmp_path)
    out = tmp_path / "expand" / "gold"
    build_source_gold(dataset, path, tmp_path, out)
    labels = [json.loads((out / "labels.jsonl").read_bytes())]
    clauses = json.loads((out / "clauses.json").read_bytes())
    prediction = {
        "query_id": "q",
        "system": "C1",
        "run_status": "COMPLETED",
        "status": "NEED_CASE_FACT_CLARIFICATION",
        "contexts": [{"article_key": clauses["b"]["article_key"], "text": clauses["b"]["text"]}],
    }
    report = score_gold_obligations(labels, clauses, [prediction])
    assert report["systems"]["C1"]["grounded_obligation_completion"]["value"] == 1
    assert report["systems"]["C1"]["missing_case_fact"]["false_positive_count"] == 1
    assert report["systems"]["C1"]["missing_case_fact"]["false_positive_rate"] == 1
    assert report["systems"]["B0"]["grounded_obligation_completion"]["value"] == 0
    assert report["systems"]["B0"]["missing_case_fact"]["false_positive_rate"] is None
    assert report["systems"]["B0"]["missing_case_fact"]["no_false_warning_success"]["value"] == 0
    prediction["contexts"][0]["text"] = ""
    assert (
        score_gold_obligations(labels, clauses, [prediction])["systems"]["C1"][
            "grounded_obligation_completion"
        ]["value"]
        == 0
    )
    prediction["contexts"][0]["text"] = clauses["b"]["text"]
    prediction["contexts"][0]["article_key"] = clauses["a"]["article_key"]
    assert (
        score_gold_obligations(labels, clauses, [prediction])["systems"]["C1"][
            "grounded_obligation_completion"
        ]["value"]
        == 0
    )


def test_partial_issue_gold_does_not_call_global_warning_false(tmp_path):
    dataset, path, pack = _fixture(tmp_path)
    pack["cases"][0]["issue_coverage"] = "PARTIAL"
    path.write_bytes(canonical(pack))
    out = tmp_path / "expand" / "gold"
    build_source_gold(dataset, path, tmp_path, out)
    labels = [json.loads((out / "labels.jsonl").read_bytes())]
    clauses = json.loads((out / "clauses.json").read_bytes())
    report = score_gold_obligations(labels, clauses, [])
    assert report["systems"]["B0"]["missing_case_fact"]["negative_cases"] == 0


def test_unannotated_fact_requirements_do_not_count_as_known_negative(tmp_path):
    dataset, path, pack = _fixture(tmp_path)
    issue = copy.deepcopy(pack["cases"][0]["issues"][0])
    issue.update(issue_id="unresolved_facts", fact_requirements=[])
    pack["cases"][0]["issues"].append(issue)
    path.write_bytes(canonical(pack))
    out = tmp_path / "expand" / "gold"
    build_source_gold(dataset, path, tmp_path, out)
    labels = [json.loads((out / "labels.jsonl").read_bytes())]
    clauses = json.loads((out / "clauses.json").read_bytes())
    report = score_gold_obligations(labels, clauses, [])
    assert report["systems"]["B0"]["missing_case_fact"]["negative_cases"] == 0


def test_missing_fact_keeps_unknown_applicability_and_measures_missed_clarification(tmp_path):
    dataset, path, pack = _fixture(tmp_path)
    issue = pack["cases"][0]["issues"][0]
    issue["intent"] = "CASE_APPLICATION"
    issue["fact_requirements"][0].update(
        state="MISSING",
        branches=[
            {"value": "x", "outcome": "granted", "basis": ["a"]},
            {"value": "y", "outcome": "denied", "basis": ["b"]},
        ],
    )
    issue["temporal_applicability_gold"][0]["expected"] = "UNKNOWN"
    path.write_bytes(canonical(pack))
    out = tmp_path / "expand" / "gold"
    build_source_gold(dataset, path, tmp_path, out)
    labels = [json.loads((out / "labels.jsonl").read_bytes())]
    clauses = json.loads((out / "clauses.json").read_bytes())
    report = score_gold_obligations(labels, clauses, [])
    assert report["systems"]["B0"]["missing_case_fact"]["positive_cases"] == 1
    assert report["systems"]["B0"]["missing_case_fact"]["missing_fact_recall"] == 0
    rows = [
        {
            "query_id": "q",
            "system": "C1",
            "run_status": "COMPLETED",
            "contexts": [],
            "status": "NEED_CASE_FACT_CLARIFICATION",
        }
    ]
    assert (
        score_gold_obligations(labels, clauses, rows)["systems"]["C1"]["missing_case_fact"][
            "missing_fact_recall"
        ]
        == 1
    )
    issue["temporal_applicability_gold"][0]["expected"] = "TRUE"
    path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="chưa rõ"):
        build_source_gold(dataset, path, tmp_path, tmp_path / "expand" / "wrong_true")


def _month_fixture(tmp_path, question_time="Tháng 7/2022"):
    dataset, path, pack = _fixture(tmp_path)
    query_path = dataset / "queries.jsonl"
    query = json.loads(query_path.read_bytes())
    query["question"] = query["question"].replace("Ngày 1/7/2022", question_time)
    query_path.write_bytes(canonical(query))
    manifest_path = dataset / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["files_sha256"]["queries.jsonl"] = digest(query_path.read_bytes())
    manifest_path.write_bytes(canonical(manifest))
    pack["source_manifest_sha256"] = digest(manifest_path.read_bytes())
    check = pack["cases"][0]["issues"][0]["temporal_applicability_gold"][0]
    check.pop("legal_date")
    check.update(
        question_date_text=question_time,
        legal_interval={"start": "2022-07-01", "end": "2022-08-01"},
        decision_scope="TEMPORAL_VALIDITY",
    )
    return dataset, path, pack, check


def test_month_anchor_preserves_the_entire_half_open_calendar_interval(tmp_path):
    dataset, path, pack, check = _month_fixture(tmp_path)
    path.write_bytes(canonical(pack))
    output = tmp_path / "expand" / "month_gold"
    build_source_gold(dataset, path, tmp_path, output)
    actual = json.loads((output / "labels.jsonl").read_bytes())["issues"][0][
        "temporal_applicability_gold"
    ][0]
    assert actual == check
    assert "legal_date" not in actual
    assert verify_source_gold(output, dataset, tmp_path)["valid"] is True


@pytest.mark.parametrize(
    "text,start,end,facet",
    [
        ("năm 2022", "2022-01-01", "2023-01-01", "YEAR_PRECISION"),
        ("từ năm 2007 đến năm 2015", "2007-01-01", "2016-01-01", "YEAR_RANGE_PRECISION"),
    ],
)
def test_year_anchor_preserves_calendar_scope_and_coverage_granularity(
    tmp_path, text, start, end, facet
):
    from labor_law_rag.evaluation.source_scoring import gold_label_coverage
    from labor_law_rag.evaluation.source_temporal_scoring import _anchor_matches, _gold_anchor

    dataset, path, pack, check = _month_fixture(tmp_path, text)
    check.update(legal_interval={"start": start, "end": end}, expected="UNKNOWN")
    path.write_bytes(canonical(pack))
    output = tmp_path / "expand/year_gold"
    build_source_gold(dataset, path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    labels = [json.loads(line) for line in (output / "labels.jsonl").read_text().splitlines()]
    queries = [json.loads(line) for line in (dataset / "queries.jsonl").read_text().splitlines()]
    clauses = json.loads((output / "clauses.json").read_bytes())
    coverage = gold_label_coverage(queries, labels, clauses)
    assert coverage["facets"][facet]["queries"] == 1
    assert coverage["facets"]["MONTH_PRECISION"]["queries"] == 0
    anchor, _ = _gold_anchor(check)
    assert not _anchor_matches({"legal_as_of": start, "legal_interval": None}, anchor)
    assert _anchor_matches(
        {
            "legal_as_of": None,
            "legal_interval": {"start": start, "end": str(int(end[:4]) - 1) + "-12-31"},
        },
        anchor,
    )


@pytest.mark.parametrize(
    "text,start,end",
    [
        ("năm 2022", "2022-01-01", "2022-02-01"),
        ("năm 2022", "2022-07-01", "2023-01-01"),
        ("từ năm 2007 đến năm 2015", "2007-01-01", "2015-01-01"),
        ("từ năm 2015 đến năm 2007", "2007-01-01", "2016-01-01"),
        ("2022", "2022-01-01", "2023-01-01"),
    ],
)
def test_year_anchor_rejects_narrowed_reversed_or_unqualified_year(tmp_path, text, start, end):
    dataset, path, pack, check = _month_fixture(tmp_path, text)
    check["legal_interval"] = {"start": start, "end": end}
    path.write_bytes(canonical(pack))
    with pytest.raises(ValueError):
        build_source_gold(dataset, path, tmp_path, tmp_path / "expand/invalid_year")


@pytest.mark.parametrize(
    "mutation", ["mid_month", "wrong_end", "invalid_month", "two_anchors", "unknown_scope", "extra"]
)
def test_calendar_anchor_rejects_invented_precision_and_unknown_fields(tmp_path, mutation):
    dataset, path, pack, check = _month_fixture(
        tmp_path, "Tháng 13/2022" if mutation == "invalid_month" else "Tháng 7/2022"
    )
    if mutation == "mid_month":
        check["legal_interval"]["start"] = "2022-07-15"
    elif mutation == "wrong_end":
        check["legal_interval"]["end"] = "2022-07-31"
    elif mutation == "two_anchors":
        check["legal_date"] = "2022-07-01"
    elif mutation == "unknown_scope":
        check["decision_scope"] = "ASSUME_ELIGIBLE"
    elif mutation == "extra":
        check["publication_as_event"] = True
    path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="temporal|tháng|thời gian"):
        build_source_gold(dataset, path, tmp_path, tmp_path / "expand" / "invalid")


def test_temporal_validity_does_not_promote_unknown_case_applicability(tmp_path):
    dataset, path, pack, check = _month_fixture(tmp_path)
    issue = pack["cases"][0]["issues"][0]
    issue["intent"] = "CASE_APPLICATION"
    issue["fact_requirements"][0].update(
        state="MISSING",
        branches=[
            {"value": "x", "outcome": "granted", "basis": ["a"]},
            {"value": "y", "outcome": "denied", "basis": ["b"]},
        ],
    )
    full = {**check, "decision_scope": "CASE_APPLICABILITY", "expected": "UNKNOWN"}
    issue["temporal_applicability_gold"].append(full)
    path.write_bytes(canonical(pack))
    output = tmp_path / "expand" / "bounded_validity"
    build_source_gold(dataset, path, tmp_path, output)
    checks = json.loads((output / "labels.jsonl").read_bytes())["issues"][0][
        "temporal_applicability_gold"
    ]
    assert [(c["decision_scope"], c["expected"]) for c in checks] == [
        ("TEMPORAL_VALIDITY", "TRUE"),
        ("CASE_APPLICABILITY", "UNKNOWN"),
    ]
    full["expected"] = "TRUE"
    path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="chưa rõ"):
        build_source_gold(dataset, path, tmp_path, tmp_path / "expand" / "promoted")


def test_primary_text_without_articles_keeps_source_spans_without_inventing_article_ids(tmp_path):
    dataset, path, pack = _fixture(tmp_path)
    source = pack["sources"]["s"]
    raw_path = Path(source["path"])
    payload = json.loads(raw_path.read_bytes())
    payload["data"]["documentContent"]["content"] = (
        "<p>I. Điều kiện áp dụng</p><p>1. Một điều kiện áp dụng phải được giữ.</p>"
        "<p>II. Phạm vi</p><p>2. Hai kết quả khác nhau tùy tình tiết.</p>"
    )
    raw_path.write_bytes(canonical(payload))
    source.update(sha256=digest(raw_path.read_bytes()), revision=digest(raw_path.read_bytes()))
    for clause in pack["clauses"].values():
        clause["article_key"] = None
    path.write_bytes(canonical(pack))
    output = tmp_path / "expand" / "unarticled_gold"
    build_source_gold(dataset, path, tmp_path, output)
    clauses = json.loads((output / "clauses.json").read_bytes())
    assert clauses["a"]["document_number"] == "38/2022/NĐ-CP"
    assert clauses["a"]["article_key"] is None
    assert json.loads((output / "train_exclusions.jsonl").read_bytes())["article_keys"] == []
    assert verify_source_gold(output, dataset, tmp_path)["valid"] is True


def test_article_binding_cannot_be_omitted_for_a_document_structured_in_articles(tmp_path):
    dataset, path, pack = _fixture(tmp_path)
    pack["clauses"]["a"]["article_key"] = None
    path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="Điều"):
        build_source_gold(dataset, path, tmp_path, tmp_path / "expand" / "unbound")


@pytest.mark.parametrize("document_number", [None, "OTHER", "38/2022/NĐ-CP"])
def test_unarticled_span_needs_the_same_source_document(document_number):
    from labor_law_rag.evaluation.source_scoring import _span_covered

    clause = {"article_key": None, "document_number": "38/2022/NĐ-CP", "text": "Căn cứ gốc."}
    context = {
        "article_key": None,
        "text": clause["text"],
        "citation": {"document_number": document_number},
    }
    assert _span_covered(clause, [context]) is (document_number == clause["document_number"])


@pytest.mark.parametrize(
    "mutation", [None, "different_version", "different_prompt", "missing_word"]
)
def test_full_source_span_can_be_covered_by_overlapping_chunks_of_same_version_and_prompt(mutation):
    words = [f"mốc{i}" for i in range(24)]
    clauses = {"a": {"article_key": "LAW::article:1", "text": " ".join(words)}}
    labels = [
        {
            "query_id": "q",
            "family_id": "f",
            "evaluation_role": "DEVELOPMENT_EXPOSED",
            "issue_coverage": "PARTIAL",
            "issues": [
                {
                    "alternative_evidence_sets": [[{"clause_id": "a", "role": "DIRECT_RULE"}]],
                    "fact_requirements": [],
                }
            ],
        }
    ]
    contexts = [
        {
            "article_key": "LAW::article:1",
            "text": " ".join(part),
            "version_id": "v1",
            "context_sha256": "prompt1",
        }
        for part in (words[:16], words[8:])
    ]
    if mutation == "different_version":
        contexts[1]["version_id"] = "v2"
    if mutation == "different_prompt":
        contexts[1]["context_sha256"] = "prompt2"
    if mutation == "missing_word":
        contexts[0]["text"] = contexts[0]["text"].replace("mốc3 ", "")
    prediction = {
        "query_id": "q",
        "system": "B0",
        "run_status": "COMPLETED",
        "status": "PARTIAL",
        "contexts": contexts,
    }
    report = score_gold_obligations(labels, clauses, [prediction])
    assert report["systems"]["B0"]["grounded_obligation_completion"]["value"] == float(
        mutation is None
    )


def test_required_clauses_cannot_be_combined_across_generation_attempts():
    clauses = {
        key: {"article_key": "LAW::article:1", "text": value}
        for key, value in [("a", "Quy tắc chính cần đủ."), ("b", "Ngoại lệ bắt buộc giữ.")]
    }
    labels = [
        {
            "query_id": "q",
            "family_id": "f",
            "evaluation_role": "DEVELOPMENT_EXPOSED",
            "issue_coverage": "PARTIAL",
            "issues": [
                {
                    "alternative_evidence_sets": [
                        [{"clause_id": key, "role": "DIRECT_RULE"} for key in clauses]
                    ],
                    "fact_requirements": [],
                }
            ],
        }
    ]
    contexts = [
        {
            "article_key": "LAW::article:1",
            "text": value["text"],
            "version_id": "v1",
            "context_sha256": key,
        }
        for key, value in clauses.items()
    ]
    prediction = {
        "query_id": "q",
        "system": "B0",
        "run_status": "COMPLETED",
        "status": "PARTIAL",
        "contexts": contexts,
    }
    assert (
        score_gold_obligations(labels, clauses, [prediction])["systems"]["B0"][
            "grounded_obligation_completion"
        ]["value"]
        == 0
    )


@pytest.mark.parametrize("same_prompt", [False, True])
def test_query_completion_requires_every_issue_in_one_prompt(same_prompt):
    clauses = {
        key: {"article_key": "LAW::article:1", "text": value}
        for key, value in [("a", "Quy tắc chính cần đủ."), ("b", "Ngoại lệ bắt buộc giữ.")]
    }
    labels = [
        {
            "query_id": "q",
            "family_id": "f",
            "evaluation_role": "DEVELOPMENT_EXPOSED",
            "issue_coverage": "COMPLETE",
            "issues": [
                {
                    "alternative_evidence_sets": [[{"clause_id": key, "role": "DIRECT_RULE"}]],
                    "fact_requirements": [],
                }
                for key in clauses
            ],
        }
    ]
    contexts = [
        {
            "article_key": "LAW::article:1",
            "text": value["text"],
            "version_id": "v1",
            "context_sha256": "same" if same_prompt else key,
        }
        for key, value in clauses.items()
    ]
    prediction = {
        "query_id": "q",
        "system": "B0",
        "run_status": "COMPLETED",
        "status": "PARTIAL",
        "contexts": contexts,
    }
    scores = score_gold_obligations(labels, clauses, [prediction])["systems"]["B0"]
    assert scores["grounded_obligation_completion"]["value"] == 1
    assert scores["grounded_query_obligation_completion"]["value"] == float(same_prompt)
    assert scores["family_count"] == 1
