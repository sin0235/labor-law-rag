"""Metric version phải phạt Điều hết hiệu lực và tách gold theo thời kỳ."""

import pytest

from scripts.evaluation.score_version_panels import (
    article_ends,
    article_status,
    check_gold_in_corpus,
    document_ends,
    score,
)


def _unit(number, article, valid_to, unit_type="PROVISION_VERSION"):
    return {
        "unit_type": unit_type,
        "document": {"number": number},
        "structure": {"path": ["CHAPTER:I", f"ARTICLE:{article}"]},
        "temporal": {"legal_interval": {"valid_from": "2015-01-01", "valid_to": valid_to}},
    }


def test_status_needs_every_version_ended():
    status = article_status(
        [
            _unit("old", "1", "2026-01-01"),
            _unit("new", "1", None),
            _unit("mix", "1", "2020-01-01"),
            _unit("mix", "1", None),
        ],
        "2026-09-04",
    )
    assert status == {
        "old::article:1": "ENDED",
        "new::article:1": "NOT_ENDED",
        "mix::article:1": "NOT_ENDED",
    }


def test_legislative_action_rows_do_not_keep_an_ended_article_current():
    status = article_status(
        [
            _unit("old", "1", "2026-01-01"),
            _unit("old", "1", None, unit_type="LEGISLATIVE_ACTION"),
            _unit("new", "2", None),
            _unit("new", "2", "2020-01-01", unit_type="LEGISLATIVE_ACTION"),
        ],
        "2026-09-04",
    )
    assert status == {"old::article:1": "ENDED", "new::article:2": "NOT_ENDED"}


def test_scores_split_epochs_and_penalize_ended_articles():
    ends = article_ends([_unit("old", "1", "2026-01-01"), _unit("new", "1", None)])
    labels = [
        {"query_id": "stale", "source_article_keys": ["old::article:1"]},
        {"query_id": "current", "source_article_keys": ["new::article:1"]},
        {"query_id": "nogold", "source_article_keys": []},
    ]
    runs = {"B0": ["old::article:1", "new::article:1"], "C1": ["new::article:1"]}
    rows = [
        {
            "panel": "main",
            "system": system,
            "query_id": qid,
            "run_status": "COMPLETED",
            "result": {"status": "RETRIEVAL_COMPLETE"},
            "retrieval": {"pre_rerank": checkpoint, "post_rerank": checkpoint},
        }
        for system, checkpoint in runs.items()
        for qid in ("stale", "current")
    ]
    summary, scored = score(rows, labels, ends, "main", "2026-09-04")
    post = summary["ALL"]["post_rerank"]
    assert post["wrong_version_at_10"]["B0"]["value"] == 0.5
    assert post["wrong_version_at_10"]["C1"]["value"] == 0
    assert summary["STALE"]["post_rerank"]["article_recall_at_10"]["C1"]["value"] == 0
    current = summary["CURRENT"]["post_rerank"]
    assert current["correct_version_at_1"]["B0"]["value"] == 0
    assert current["correct_version_at_1"]["C1"]["value"] == 1
    assert summary["STALE"]["post_rerank"]["correct_version_at_1"]["B0"]["denominator"] == 0
    assert len(scored) == 4
    with pytest.raises(ValueError, match="Thiếu"):
        score(rows[:-1], labels, ends, "main", "2026-09-04")


def test_lookup_date_from_c1_context_changes_epoch():
    ends = article_ends([_unit("old", "1", "2026-01-01")])
    labels = [{"query_id": "q", "source_article_keys": ["old::article:1"]}]
    context = {"query_plan": {"query_time_context": {"lookup_date": "2022-07-21"}}}
    rows = [
        {
            "panel": "main",
            "system": system,
            "query_id": "q",
            "run_status": "COMPLETED",
            "result": context if system == "C1" else {},
            "retrieval": {"pre_rerank": ["old::article:1"], "post_rerank": ["old::article:1"]},
        }
        for system in ("B0", "C1")
    ]
    summary, scored = score(rows, labels, ends, "main", "2026-09-04")
    assert scored[0]["as_of"] == "2022-07-21"
    assert scored[0]["gold_epoch"] == "CURRENT"
    assert summary["CURRENT"]["post_rerank"]["correct_version_at_1"]["C1"]["value"] == 1


def test_document_ends_only_full_repeal_counts():
    metadata = [
        _unit("A", "1", None),
        _unit("B", "1", None),
        _unit("C", "1", None),
        _unit("D", "1", None),
    ]
    documents = [
        {
            "number_normalized": "a",
            "is_canonical": True,
            "effectivity_status_raw": "Hết hiệu lực toàn bộ",
            "effective_to": "2021-01-01",
        },
        {
            "number_normalized": "b",
            "is_canonical": True,
            "effectivity_status_raw": "Hết hiệu lực một phần",
            "effective_to": "2021-01-01",
        },
        {
            "number_normalized": "c",
            "is_canonical": True,
            "effectivity_status_raw": "Còn hiệu lực",
            "effective_to": None,
        },
    ]
    ends = document_ends(metadata, documents)
    assert ends == {"A::article:1": ["2021-01-01"], "B::article:1": [None], "C::article:1": [None]}


def test_lookup_date_prefers_the_date_c1_filtered_on():
    from scripts.evaluation.score_version_panels import lookup_date

    plan = {"legal_as_of": "2022-03-01", "query_time_context": {"lookup_date": "2026-09-04"}}
    assert lookup_date({"result": {"query_plan": plan}}, "2000-01-01") == "2022-03-01"
    plan = {"legal_as_of": None, "query_time_context": {"lookup_date": "2026-09-04"}}
    assert lookup_date({"result": {"query_plan": plan}}, "2000-01-01") == "2026-09-04"


def test_current_split_by_verified_version():
    ends = article_ends([_unit("a", "1", None), _unit("b", "1", None)])
    labels = [
        {"query_id": "ver", "source_article_keys": ["a::article:1"]},
        {"query_id": "unk", "source_article_keys": ["b::article:1"]},
    ]
    rows = [
        {
            "panel": "main",
            "system": system,
            "query_id": qid,
            "run_status": "COMPLETED",
            "result": {"status": "RETRIEVAL_COMPLETE"},
            "retrieval": {"pre_rerank": [f"{k}::article:1"], "post_rerank": [f"{k}::article:1"]},
        }
        for system in ("B0", "C1")
        for qid, k in (("ver", "a"), ("unk", "b"))
    ]
    summary, scored = score(
        rows, labels, ends, "main", "2026-09-04", lambda as_of: {"a::article:1"}
    )
    assert summary["CURRENT"]["query_count"] == 2
    assert summary["CURRENT_VERIFIED"]["query_count"] == 1
    assert summary["CURRENT_UNVERIFIED"]["query_count"] == 1
    assert {row["query_id"]: row["current_detail"] for row in scored if row["system"] == "C1"} == {
        "ver": "CURRENT_VERIFIED",
        "unk": "CURRENT_UNVERIFIED",
    }
    summary, _ = score(rows, labels, ends, "main", "2026-09-04")
    assert "CURRENT_VERIFIED" not in summary


def test_frozen_panel_overrides_recomputed_epoch_and_requires_every_query():
    ends = article_ends([_unit("a", "1", "2016-01-01")])  # tính lại sẽ ra STALE
    labels = [{"query_id": "q", "source_article_keys": ["a::article:1"]}]
    rows = [
        {
            "panel": "main",
            "system": system,
            "query_id": "q",
            "run_status": "COMPLETED",
            "result": {"status": "RETRIEVAL_COMPLETE"},
            "retrieval": {"pre_rerank": ["a::article:1"], "post_rerank": ["a::article:1"]},
        }
        for system in ("B0", "C1")
    ]
    frozen = {"q": {"gold_epoch": "CURRENT", "current_detail": "CURRENT_UNVERIFIED"}}
    summary, scored = score(rows, labels, ends, "main", "2026-09-04", frozen=frozen)
    assert summary["CURRENT"]["query_count"] == 1
    assert "STALE" not in summary
    assert summary["CURRENT_UNVERIFIED"]["query_count"] == 1
    assert {row["gold_epoch"] for row in scored} == {"CURRENT"}
    with pytest.raises(ValueError, match="file đóng băng"):
        score(rows, labels, ends, "main", "2026-09-04", frozen={})


def test_gold_outside_corpus_is_an_error_not_current():
    ends = article_ends([_unit("a", "1", None)])
    check_gold_in_corpus([{"query_id": "ok", "source_article_keys": ["a::article:1"]}], ends)
    with pytest.raises(ValueError, match="không có trong corpus"):
        check_gold_in_corpus([{"query_id": "x", "source_article_keys": ["b::article:9"]}], ends)


def test_score_accepts_extra_systems_and_pairs_first_two():
    ends = article_ends([_unit("new", "1", None)])
    labels = [{"query_id": "q", "source_article_keys": ["new::article:1"]}]
    hits = {"B0": [], "C1": ["new::article:1"], "C1-BM25": ["new::article:1"]}
    rows = [
        {
            "panel": "main",
            "system": system,
            "query_id": "q",
            "run_status": "COMPLETED",
            "result": {},
            "retrieval": {"pre_rerank": checkpoint, "post_rerank": checkpoint},
        }
        for system, checkpoint in hits.items()
    ]
    systems = ("B0", "C1", "C1-BM25")
    summary, scored = score(rows, labels, ends, "main", "2026-09-04", systems=systems)
    recall = summary["ALL"]["post_rerank"]["article_recall_at_10"]
    assert [recall[name]["value"] for name in systems] == [0, 1, 1]
    assert summary["ALL"]["paired_post_recall"] == {"C1": 1}
    assert len(scored) == 3
    with pytest.raises(ValueError, match="Thiếu"):
        score(rows[:2], labels, ends, "main", "2026-09-04", systems=systems)


def test_score_ablation_systems_use_c1_rows_only_for_as_of():
    # Ablation N_TEMP: chấm P1 và P1-noNTEMP; dòng C1 đóng băng chỉ cấp as_of, không vào kết quả.
    ends = article_ends([_unit("new", "1", None)])
    labels = [{"query_id": "q", "source_article_keys": ["new::article:1"]}]
    hits = {"C1": [], "P1": ["new::article:1"], "P1-noNTEMP": []}
    rows = [
        {
            "panel": "main",
            "system": system,
            "query_id": "q",
            "run_status": "COMPLETED",
            "result": {"query_plan": {"legal_as_of": "2026-01-01"}} if system == "C1" else {},
            "retrieval": {"pre_rerank": checkpoint, "post_rerank": checkpoint},
        }
        for system, checkpoint in hits.items()
    ]
    summary, scored = score(rows, labels, ends, "main", "2026-09-04", systems=("P1", "P1-noNTEMP"))
    assert {item["system"] for item in scored} == {"P1", "P1-noNTEMP"}
    assert {item["as_of"] for item in scored} == {"2026-01-01"}
    recall = summary["ALL"]["post_rerank"]["article_recall_at_10"]
    assert [recall[name]["value"] for name in ("P1", "P1-noNTEMP")] == [1, 0]
    with pytest.raises(KeyError):
        score(rows[1:], labels, ends, "main", "2026-09-04", systems=("P1", "P1-noNTEMP"))
