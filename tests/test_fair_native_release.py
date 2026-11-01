"""Kiểm tập nguồn được khóa trước inference, không chọn theo điểm hệ thống."""

import pytest

from labor_law_rag.evaluation.fair_native_release import select_questions, split_shards


def record(query_id, article="13", law="45/2019/QH14"):
    return {
        "id": query_id,
        "text": "Nội dung câu hỏi?",
        "answer": "Đáp án nguồn",
        "relevant_articles": [{"law_id": law, "article_id": article}],
    }


def test_selection_keeps_all_native_labor_questions_without_retrieval_results():
    queries, labels, ledger = select_questions(
        [record("a"), record("b", "14"), record("outside", law="91/2015/QH13")]
    )
    assert [row["query_id"] for row in queries] == ["a", "b"]
    assert all(set(row) == {"query_id", "question", "task_mode"} for row in queries)
    assert labels[0]["relevant_articles"] == ["45/2019/QH14::article:13"]
    assert len(ledger) == 3 and ledger[-1]["disposition"] == "OUTSIDE_NATIVE_LABOR_SCOPE"


def test_duplicate_or_unlabelled_native_records_are_rejected():
    with pytest.raises(ValueError, match="trùng"):
        select_questions([record("a"), record("a")])
    with pytest.raises(ValueError, match="nhãn"):
        select_questions([record("a") | {"relevant_articles": []}])


def test_shards_cover_every_query_and_keep_family_together():
    groups = [
        {"family_id": "f1", "query_ids": ["a", "b"]},
        {"family_id": "f2", "query_ids": ["c"]},
        {"family_id": "f3", "query_ids": ["d"]},
    ]
    shards = split_shards(groups)
    assert not set(shards["a"]) & set(shards["b"])
    assert set(shards["a"] + shards["b"]) == {"a", "b", "c", "d"}
    assert any({"a", "b"} <= set(ids) for ids in shards.values())
