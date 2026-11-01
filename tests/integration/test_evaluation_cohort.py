"""Fixture phần mềm nhỏ, không phải query hoặc gold benchmark pháp lý."""

import hashlib
import json
import random
from pathlib import Path

import pytest

from labor_law_rag.evaluation.cohort import (
    build_cohort,
    near_duplicate_pairs,
    required_families,
    verify_cohort,
)

LAW = "45/2019/QH14"


def _descriptor(base, name, value):
    path = base / name
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, ensure_ascii=False) + "\n").encode()
    path.write_bytes(raw)
    return {
        "path": name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "source_url": f"https://example.org/r1/{name}",
        "revision": "r1",
        "checked_at": "2026-10-16T00:00:00+00:00",
        "locator": name,
    }


def _fixture(base):
    base.mkdir(parents=True, exist_ok=True)
    laws = [
        {
            "id": LAW,
            "articles": [
                {"id": "14", "text": "Điều 14. Fixture giao kết\n1. Nội dung fixture số một.\n"},
                {"id": "33", "text": "Điều 33. Fixture sửa đổi\n1. Nội dung fixture số hai.\n"},
            ],
        },
        {"id": "other", "articles": [{"id": "1", "text": "Distractor fixture."}]},
    ]
    questions = [
        {
            "id": "a",
            "text": "Giao kết trong fixture đầu tiên?",
            "answer": "nội dung",
            "relevant_articles": [{"law_id": LAW, "article_id": "14"}],
        },
        {
            "id": "b",
            "text": "Sửa đổi fixture thứ hai?",
            "answer": None,
            "relevant_articles": [{"law_id": LAW, "article_id": "33"}],
        },
        {
            "id": "c",
            "text": "Giao kết fixture không có nhãn Điều?",
            "answer": "đáp án",
            "relevant_articles": [],
        },
        {
            "id": "d",
            "text": "Nội dung ngoài scope fixture?",
            "answer": "khác",
            "relevant_articles": [{"law_id": "other", "article_id": "1"}],
        },
    ]
    config = {
        "schema_version": 1,
        "namespace": "expand",
        "corpus_source_id": "alqac",
        "sources": [
            {
                "source_id": "alqac",
                "format": "alqac_2022",
                "revision": "r1",
                "original_split": "train",
                "laws": _descriptor(base, "law.json", laws),
                "questions": _descriptor(base, "question.json", questions),
            }
        ],
        "scope": {
            "discovery_instruments": [LAW],
            "rules": [
                {
                    "id": "contract",
                    "pattern": "giao kết|sửa đổi",
                    "instruments": [LAW],
                    "decision": "IN_SCOPE",
                    "topic": "CONTRACT",
                },
            ],
        },
        "sampling": {"seed": 17},
    }
    path = base / "config.json"
    path.write_text(json.dumps(config, ensure_ascii=False))
    return path, config


def _save(path, config):
    path.write_text(json.dumps(config, ensure_ascii=False))


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_cohort_is_deterministic_task_membership_and_runtime_are_isolated(tmp_path):
    config, _ = _fixture(tmp_path / "source")
    first, second = tmp_path / "first", tmp_path / "second"
    result = build_cohort(config, first)
    build_cohort(config, second)
    assert {p.name: p.read_bytes() for p in first.iterdir()} == {
        p.name: p.read_bytes() for p in second.iterdir()
    }
    assert result["schema_version"] == 2
    assert result["counts"]["queries"] == 3
    assert result["counts"]["articles"] == 3
    assert result["run_readiness"]["P1"] == "BLOCKED_LEAKAGE"
    labels = _rows(first / "labels.jsonl")
    assert sorted(tuple(row["metric_membership"]) for row in labels) == [
        ("QA",),
        ("QA", "RETRIEVAL"),
        ("RETRIEVAL",),
    ]
    assert all(
        set(q) == {"query_id", "question", "task_mode"} for q in _rows(first / "queries.jsonl")
    )
    assert verify_cohort(first, require_ready=True)["valid"] is True
    assert result["capabilities"]["temporal"] == "NOT_MEASURED"
    record = next(row for row in _rows(first / "records.jsonl") if row["source_record_id"] == "a")
    evidence = record["scope_evidence"][0]
    assert evidence["text"] == "giao kết"
    assert record["question"].casefold()[evidence["start"] : evidence["end"]] == evidence["text"]


def test_missing_vle_context_does_not_block_independent_alqac(tmp_path):
    path, config = _fixture(tmp_path / "source")
    payload = {
        "10": {
            "question": "Giao kết fixture khác nguồn?",
            "answer": "giữ nguyên",
            "contexts": {"0": {"Số hiệu:": LAW, "điều": "14", "content": "missing.json"}},
        }
    }
    config["sources"].append(
        {
            "source_id": "vle",
            "format": "vilegalexperts",
            "revision": "r1",
            "original_split": "test",
            "questions": _descriptor(path.parent, "vle.json", payload),
        }
    )
    _save(path, config)
    output = tmp_path / "output"
    manifest = build_cohort(path, output)
    assert manifest["counts"]["queries"] == 3
    assert manifest["sources"]["vle"]["readiness"] == "BLOCKED_CORPUS"
    record = next(row for row in _rows(output / "records.jsonl") if row["source_id"] == "vle")
    assert record["scope_status"] == "IN_SCOPE_BY_RULE"
    assert record["disposition"] == "QUARANTINED"
    assert record["references"] == ["giữ nguyên"]
    assert verify_cohort(output)["valid"] is True


def test_corrupt_secondary_source_is_scoped_and_bad_primary_corpus_cannot_run(tmp_path):
    path, config = _fixture(tmp_path / "source")
    config["sources"].append(
        {
            "source_id": "bad",
            "format": "vilegalexperts",
            "revision": "r1",
            "original_split": "test",
            "questions": _descriptor(path.parent, "bad.json", {}),
        }
    )
    (path.parent / "bad.json").write_text("{} ")
    _save(path, config)
    result = build_cohort(path, tmp_path / "ok")
    assert result["sources"]["bad"]["readiness"] == "BLOCKED_SOURCE"
    assert result["counts"]["queries"] == 3
    (path.parent / "law.json").write_text("[]")
    result = build_cohort(path, tmp_path / "blocked")
    assert result["status"] == "COHORT_DEFINED"
    with pytest.raises(ValueError, match="sẵn sàng"):
        verify_cohort(tmp_path / "blocked", require_ready=True)


def test_exact_conflicting_answers_only_quarantine_qa_and_aliases_keep_provenance(tmp_path):
    path, config = _fixture(tmp_path / "source")
    raw = json.loads((path.parent / "question.json").read_text())
    raw = [raw[0], {**raw[0], "id": "copy"}, {**raw[0], "id": "conflict", "answer": "khác"}]
    config["sources"][0]["questions"] = _descriptor(path.parent, "question.json", raw)
    _save(path, config)
    output = tmp_path / "output"
    build_cohort(path, output)
    labels = _rows(output / "labels.jsonl")
    assert len(labels) == 1
    assert labels[0]["metric_membership"] == ["RETRIEVAL"]
    records = _rows(output / "records.jsonl")
    assert sum(row["disposition"] == "ALIAS" for row in records) == 2
    assert all("QA_LABEL_DISAGREEMENT" in row["reason_codes"] for row in records)
    assert verify_cohort(output)["valid"] is True


def test_exposed_family_is_excluded_and_scope_candidates_are_kept(tmp_path):
    path, config = _fixture(tmp_path / "source")
    config["training_inventory"] = _descriptor(
        path.parent,
        "inventory.json",
        {
            "schema_version": 1,
            "namespace": "expand",
            "complete": True,
            "records": [{"question": "Giao kết trong fixture đầu tiên?", "role": "TUNING"}],
        },
    )
    _save(path, config)
    output = tmp_path / "output"
    result = build_cohort(path, output)
    assert result["counts"]["queries"] == 2
    assert any("EXPOSED_FAMILY" in row["reason_codes"] for row in _rows(output / "records.jsonl"))
    assert result["run_readiness"]["P1"] == "INVENTORY_AUDITED"
    assert _rows(output / "train_exclusions.jsonl")
    groups = _rows(output / "groups.jsonl")[0]["groups"]
    matches = [match for group in groups for match in group["exposure_matches"]]
    assert {match["inventory_index"] for match in matches} == {0}
    assert {match["role"] for match in matches} == {"TUNING"}
    assert "EXACT_QUERY" in {match["kind"] for match in matches}


def test_missing_inventory_question_does_not_match_empty_source_question(tmp_path):
    path, config = _fixture(tmp_path / "source")
    questions = json.loads((path.parent / "question.json").read_text())
    questions.append(
        {
            "id": "invalid",
            "text": "",
            "answer": "giữ",
            "relevant_articles": [{"law_id": LAW, "article_id": "14"}],
        }
    )
    config["sources"][0]["questions"] = _descriptor(path.parent, "question.json", questions)
    config["training_inventory"] = _descriptor(
        path.parent,
        "inventory.json",
        {
            "schema_version": 1,
            "namespace": "expand",
            "complete": True,
            "records": [{"record_id": "unrelated", "role": "TRAIN"}],
        },
    )
    _save(path, config)
    output = tmp_path / "output"
    result = build_cohort(path, output)
    assert result["counts"]["queries"] == 3
    assert not any(group["exposed"] for group in _rows(output / "groups.jsonl")[0]["groups"])


def test_sampling_uses_families_and_near_duplicates_are_not_label_aliases(tmp_path):
    from labor_law_rag.evaluation.cohort import near_duplicate_pairs

    texts = [
        "fixture a b c d e f g h i j k",
        "fixture a b c d e f g h i j k x",
        "đây là văn bản fixture khác hoàn toàn",
    ]
    pairs = set(near_duplicate_pairs(texts))
    grams = lambda s: {s[i : i + 3] for i in range(max(1, len(s) - 2))}
    expected = {
        (i, j)
        for i in range(len(texts))
        for j in range(i + 1, len(texts))
        if len(grams(texts[i]) & grams(texts[j])) / len(grams(texts[i]) | grams(texts[j])) >= 0.9
    }
    assert pairs == expected
    path, config = _fixture(tmp_path / "source")
    config["sampling"]["max_families"] = 1
    _save(path, config)
    output = tmp_path / "output"
    result = build_cohort(path, output)
    assert result["sampling"]["selected_family_count"] == 1
    assert all(0 < row["inclusion_probability"] <= 1 for row in result["sampling"]["strata"])
    assert result["power"]["status"] == "NOT_ESTIMATED"


def test_unmapped_qrel_stays_in_coverage_study_denominator(tmp_path):
    path, config = _fixture(tmp_path / "source")
    corpus = json.loads((path.parent / "law.json").read_text())
    corpus[0]["articles"] = corpus[0]["articles"][:1]
    config["corpus"] = _descriptor(path.parent, "runtime_law.json", corpus)
    config["setting"] = "COVERAGE_STUDY"
    _save(path, config)
    output = tmp_path / "output"
    build_cohort(path, output)
    mapping = json.loads((output / "mapping.json").read_text())
    label = next(
        row
        for row in _rows(output / "labels.jsonl")
        if any(mapping[key] is None for key in row["relevant_articles"])
    )
    assert sum(mapping[key] is None for key in label["relevant_articles"]) == 1


def test_output_and_query_tampering_are_rejected(tmp_path):
    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    with pytest.raises(FileExistsError):
        build_cohort(path, output)
    (output / "queries.jsonl").write_text("")
    with pytest.raises(ValueError, match="hash|checksum"):
        verify_cohort(output)


def test_v2_scorer_keeps_independent_denominators_and_runtime_loads_without_labels(tmp_path):
    from labor_law_rag.evaluation.runtime import _load_runtime_dataset
    from labor_law_rag.evaluation.scoring import _load_dataset, score_records

    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    queries, labels, mapping = _load_dataset(output)
    report = score_records(queries, labels, [], mapping=mapping)
    macro = report["systems"]["B0"]["macro"]
    assert macro["token_f1"] == {"value": 0, "denominator": 2}
    assert macro["article_recall_pre_rerank@10"] == {"value": 0, "denominator": 2}
    (output / "labels.jsonl").unlink()
    manifest, articles, _, _ = _load_runtime_dataset(output)
    assert len(articles) == 3
    assert manifest["schema_version"] == 2


def test_near_prefix_filter_matches_brute_force_oracle():
    rng = random.Random(19)
    texts = ["".join(rng.choices("abcde0123 ", k=60)) for _ in range(30)]
    texts += [text[:25] + "9" + text[26:] for text in texts[:15]]
    texts += ["", "a", "ab", "ab", "abc", "aaaa"]
    grams = [{text[i : i + 3] for i in range(max(1, len(text) - 2))} for text in texts]
    expected = {
        (i, j)
        for i in range(len(texts))
        for j in range(i + 1, len(texts))
        if len(grams[i] & grams[j]) / len(grams[i] | grams[j]) >= 0.9
    }
    assert set(near_duplicate_pairs(texts)) == expected


def test_source_context_body_binds_only_when_content_matches(tmp_path):
    path, config = _fixture(tmp_path / "source")
    laws = json.loads((path.parent / "law.json").read_text())
    config["sources"].append(
        {
            "source_id": "vle",
            "format": "vilegalexperts",
            "revision": "r1",
            "original_split": "test",
            "questions": _descriptor(
                path.parent,
                "vle.json",
                {
                    "1": {
                        "question": "Sửa đổi với nhiều tình tiết fixture?",
                        "answer": "nguồn VLE",
                        "contexts": {"0": {"Số hiệu:": LAW, "điều": "33", "content": "body.json"}},
                    },
                },
            ),
            "contexts": {"body.json": _descriptor(path.parent, "body.json", laws)},
        }
    )
    _save(path, config)
    first = build_cohort(path, tmp_path / "matched")
    assert first["sources"]["vle"]["readiness"] == "READY_SNAPSHOT"
    laws[0]["articles"][1]["text"] += "Nội dung phiên bản khác."
    config["sources"][1]["contexts"]["body.json"] = _descriptor(path.parent, "body.json", laws)
    _save(path, config)
    second = build_cohort(path, tmp_path / "different")
    assert second["sources"]["vle"]["readiness"] == "BLOCKED_MAPPING"


def test_scope_conflict_and_metadata_only_candidates_remain_visible(tmp_path):
    path, config = _fixture(tmp_path / "source")
    config["scope"]["rules"].append(
        {
            "id": "exclude",
            "pattern": "đầu tiên",
            "instruments": [LAW],
            "decision": "OUT_OF_SCOPE",
            "topic": "OUTSIDE",
        }
    )
    _save(path, config)
    output = tmp_path / "output"
    build_cohort(path, output)
    row = next(r for r in _rows(output / "records.jsonl") if r["source_record_id"] == "a")
    assert row["scope_status"] == "CANDIDATE"
    assert row["rule_ids"] == ["contract", "exclude"]
    assert "UNRESOLVED_SCOPE" in row["reason_codes"]
    assert row["references"] == ["nội dung"]


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}'])
def test_strict_source_json_is_scoped_without_silently_repairing(tmp_path, raw):
    path, config = _fixture(tmp_path / "source")
    descriptor = _descriptor(path.parent, "invalid.json", {})
    (path.parent / "invalid.json").write_text(raw)
    descriptor["sha256"] = hashlib.sha256(raw.encode()).hexdigest()
    config["sources"].append(
        {
            "source_id": "invalid",
            "format": "vilegalexperts",
            "revision": "r1",
            "original_split": "test",
            "questions": descriptor,
        }
    )
    _save(path, config)
    manifest = build_cohort(path, tmp_path / "output")
    assert manifest["sources"]["invalid"]["readiness"] == "BLOCKED_SOURCE"
    assert manifest["counts"]["queries"] == 3


def test_verifier_rejects_rehashed_labels_and_inflated_readiness(tmp_path):
    from labor_law_rag.evaluation.cohort_sources import canonical, digest

    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest["run_readiness"]["P1"] = "INVENTORY_AUDITED"
    (output / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError, match="Readiness"):
        verify_cohort(output)
    manifest["run_readiness"]["P1"] = "BLOCKED_LEAKAGE"
    labels = _rows(output / "labels.jsonl")
    qa = next(row for row in labels if "QA" in row["metric_membership"])
    qa["references"] = ["nhãn bị thay đổi"]
    raw = b"".join(canonical(row) for row in labels)
    (output / "labels.jsonl").write_bytes(raw)
    manifest["output_sha256"]["labels.jsonl"] = digest(raw)
    manifest["build_id"] = digest(
        canonical({"outputs": manifest["output_sha256"], "code": manifest["code_sha256"]})
    )
    (output / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError, match="membership"):
        verify_cohort(output)


def test_runtime_rejects_changed_frozen_query_hash(tmp_path):
    from labor_law_rag.evaluation.runtime import SnapshotRuntimeError, _load_queries

    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    assert len(_load_queries(output / "queries.jsonl")) == 3
    with (output / "queries.jsonl").open("a") as stream:
        stream.write("{}\n")
    with pytest.raises(SnapshotRuntimeError, match="hash"):
        _load_queries(output / "queries.jsonl")


def test_power_is_only_an_explicit_sensitivity_calculation():
    assert required_families(0.2, 0.05) == 179
    assert required_families(0.3, 0.1) == 101
    with pytest.raises(ValueError):
        required_families(float("nan"), 0.1)


@pytest.mark.parametrize(
    "field,value",
    [
        ("setting", "COVERAGE_STUDY"),
        ("power", {"status": "CERTIFIED"}),
        ("exposure", {"unseen_pretraining": True}),
        ("corpus_snapshot_id", "unbound"),
    ],
)
def test_verifier_rejects_changed_interpretation_of_cohort(tmp_path, field, value):
    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest[field] = value
    (output / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Setting/scope/lineage/power/exposure"):
        verify_cohort(output)


def test_verifier_rejects_inflated_source_readiness(tmp_path):
    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest["sources"]["alqac"]["readiness"] = "BLOCKED_SOURCE"
    (output / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Readiness nguồn"):
        verify_cohort(output)


def test_invalid_retrieval_label_does_not_discard_valid_qa(tmp_path):
    path, config = _fixture(tmp_path / "source")
    raw = json.loads((path.parent / "question.json").read_text())
    raw[0]["relevant_articles"] = [{"law_id": LAW, "article_id": "999"}]
    config["sources"][0]["questions"] = _descriptor(path.parent, "question.json", raw)
    _save(path, config)
    output = tmp_path / "output"
    build_cohort(path, output)
    records = _rows(output / "records.jsonl")
    row = next(row for row in records if row["source_record_id"] == "a")
    assert row["disposition"] == "CONTINUE"
    label = next(
        label for label in _rows(output / "labels.jsonl") if label["query_id"] == row["record_id"]
    )
    assert label["metric_membership"] == ["QA"]


def test_one_invalid_context_only_blocks_its_dependent_rows(tmp_path):
    path, config = _fixture(tmp_path / "source")
    laws = json.loads((path.parent / "law.json").read_text())
    bad = _descriptor(path.parent, "bad_body.json", laws)
    (path.parent / "bad_body.json").write_text("[]")
    config["sources"].append(
        {
            "source_id": "vle",
            "format": "vilegalexperts",
            "revision": "r1",
            "original_split": "test",
            "questions": _descriptor(
                path.parent,
                "vle.json",
                {
                    "good": {
                        "question": "Sửa đổi trong nguồn fixture hợp lệ?",
                        "answer": "giữ",
                        "contexts": {"0": {"Số hiệu:": LAW, "điều": "33", "content": "good"}},
                    },
                    "bad": {
                        "question": "Giao kết trong nguồn fixture bị hỏng?",
                        "answer": "giữ",
                        "contexts": {"0": {"Số hiệu:": LAW, "điều": "14", "content": "bad"}},
                    },
                },
            ),
            "contexts": {"good": _descriptor(path.parent, "good_body.json", laws), "bad": bad},
        }
    )
    _save(path, config)
    output = tmp_path / "output"
    manifest = build_cohort(path, output)
    assert manifest["sources"]["vle"]["readiness"] == "READY_SNAPSHOT"
    rows = {
        row["source_record_id"]: row
        for row in _rows(output / "records.jsonl")
        if row["source_id"] == "vle"
    }
    assert rows["good"]["disposition"] == "CONTINUE"
    assert rows["bad"]["disposition"] == "QUARANTINED"
    assert "BLOCKED_CORPUS" in rows["bad"]["reason_codes"]


def test_versions_are_not_aliased_in_coverage_study(tmp_path):
    path, config = _fixture(tmp_path / "source")
    laws = json.loads((path.parent / "law.json").read_text())
    alternate = json.loads(json.dumps(laws))
    alternate[0]["articles"][0]["text"] += "Phiên bản khác."
    original = json.loads((path.parent / "question.json").read_text())[0]
    config["sources"].append(
        {
            "source_id": "other_version",
            "format": "alqac_2022",
            "revision": "r1",
            "original_split": "test",
            "laws": _descriptor(path.parent, "alternate.json", alternate),
            "questions": _descriptor(path.parent, "alternate_queries.json", [original]),
        }
    )
    config["setting"] = "COVERAGE_STUDY"
    _save(path, config)
    output = tmp_path / "output"
    build_cohort(path, output)
    kept = [
        row
        for row in _rows(output / "records.jsonl")
        if row["question"] == original["text"] and row["disposition"] == "CONTINUE"
    ]
    assert len(kept) == 2
    assert len({row["mapping_status"] for row in kept}) == 2


def test_conflicting_context_content_stays_unmapped_without_blocking_other_rows(tmp_path):
    path, config = _fixture(tmp_path / "source")
    laws = json.loads((path.parent / "law.json").read_text())
    alternate = json.loads(json.dumps(laws))
    alternate[0]["articles"][0]["text"] += "Phiên bản khác."
    config["setting"] = "COVERAGE_STUDY"
    config["sources"].append(
        {
            "source_id": "vle",
            "format": "vilegalexperts",
            "revision": "r1",
            "original_split": "test",
            "questions": _descriptor(
                path.parent,
                "vle.json",
                {
                    "conflict": {
                        "question": "Giao kết fixture có context bất đồng?",
                        "answer": "giữ",
                        "contexts": {
                            "a": {"Số hiệu:": LAW, "điều": "14", "content": "a"},
                            "b": {"Số hiệu:": LAW, "điều": "14", "content": "b"},
                        },
                    },
                    "bad_metadata": {
                        "question": "Giao kết fixture có metadata sai?",
                        "answer": "giữ",
                        "contexts": ["sai schema"],
                    },
                    "valid": {
                        "question": "Sửa đổi fixture nguồn độc lập hợp lệ?",
                        "answer": "giữ",
                        "contexts": {"a": {"Số hiệu:": LAW, "điều": "33", "content": "a"}},
                    },
                },
            ),
            "contexts": {
                "a": _descriptor(path.parent, "a.json", laws),
                "b": _descriptor(path.parent, "b.json", alternate),
            },
        }
    )
    _save(path, config)
    output = tmp_path / "output"
    build_cohort(path, output)
    rows = {
        row["source_record_id"]: row
        for row in _rows(output / "records.jsonl")
        if row["source_id"] == "vle"
    }
    assert rows["valid"]["disposition"] == "CONTINUE"
    assert rows["bad_metadata"]["disposition"] == "QUARANTINED"
    assert "CONFLICTING_SOURCE_CONTENT" in rows["conflict"]["reason_codes"]
    assert rows["conflict"]["disposition"] == "CONTINUE"
    mapping = json.loads((output / "mapping.json").read_text())
    assert all(mapping[ref["key"]] is None for ref in rows["conflict"]["source_references"])


def test_cohort_runs_b0_c1_and_scores_without_runtime_gold_reads(tmp_path, monkeypatch):
    from labor_law_rag.evaluation import runtime
    from labor_law_rag.evaluation.scoring import _load_dataset, score_records
    from tests.integration.test_snapshot_runtime import FakeEncoder, FakeGenerator, FakeReranker

    path, _ = _fixture(tmp_path / "source")
    output, index_dir = tmp_path / "output", tmp_path / "index"
    manifest = build_cohort(path, output)
    original_open = Path.open

    def reject_gold(file, *args, **kwargs):
        if file.name in {
            "labels.jsonl",
            "records.jsonl",
            "mapping.json",
            "groups.jsonl",
            "inventory.json",
            "source_bindings.json",
            "build_config.json",
        }:
            raise AssertionError(f"Runtime không được đọc {file.name}")
        return original_open(file, *args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(Path, "open", reject_gold)
        encoder = FakeEncoder()
        index = runtime.build_snapshot_indexes(output, index_dir, encoder=encoder)
        query_hash = index["inputs"]["runtime_files"]["queries.jsonl"]["sha256"]
        assert query_hash == manifest["runtime_inputs"]["queries.jsonl"]
        queries = runtime._load_queries(output / "queries.jsonl", expected_sha256=query_hash)
        predictions = []
        for system in ("B0", "C1"):
            pipeline = runtime.SnapshotPipeline(
                index_dir,
                system,
                dense_encoder=encoder,
                reranker=FakeReranker(),
                generator=FakeGenerator(answer="nội dung"),
            )
            predictions.extend(pipeline.run(query) for query in queries)
        assert all(row["run_status"] == "COMPLETED" for row in predictions)

    queries, labels, mapping = _load_dataset(output)
    report = score_records(queries, labels, predictions, mapping=mapping)
    for system in ("B0", "C1"):
        macro = report["systems"][system]["macro"]
        assert macro["token_f1"] == {"value": 0.5, "denominator": 2}
        assert macro["article_recall_pre_rerank@10"] == {"value": 1.0, "denominator": 2}

    copied = tmp_path / "copied_queries.jsonl"
    copied.write_bytes((output / "queries.jsonl").read_bytes() + b"{}\n")
    with pytest.raises(runtime.SnapshotRuntimeError, match="hash.*index"):
        runtime._load_queries(copied, expected_sha256=query_hash)
    with pytest.raises(SystemExit) as error:
        runtime.main(
            [
                "run",
                str(index_dir),
                str(copied),
                str(tmp_path / "predictions.jsonl"),
                "--system",
                "B0",
            ]
        )
    assert error.value.code == 2
    assert not (tmp_path / "predictions.jsonl").exists()


def test_index_builder_rejects_changed_cohort_queries_before_encoding(tmp_path):
    from labor_law_rag.evaluation.runtime import SnapshotRuntimeError, build_snapshot_indexes
    from tests.integration.test_snapshot_runtime import FakeEncoder

    path, _ = _fixture(tmp_path / "source")
    output = tmp_path / "output"
    build_cohort(path, output)
    with (output / "queries.jsonl").open("a") as stream:
        stream.write("{}\n")
    encoder = FakeEncoder()
    with pytest.raises(SnapshotRuntimeError, match="checksum"):
        build_snapshot_indexes(output, tmp_path / "indexes", encoder=encoder)
    assert encoder.calls == []
