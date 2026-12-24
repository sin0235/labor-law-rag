import json

from labor_law_rag.official.dataset.gold_review import excluded


def test_excluded_is_empty_without_review_file_and_eval_only_group_spares_train(tmp_path):
    assert excluded(tmp_path) == set()
    review = {"exclude": {"q1": ["x"]}, "exclude_eval": {"q2": ["y"]}}
    (tmp_path / "gold_review.json").write_text(json.dumps(review))
    assert excluded(tmp_path) == {"q1", "q2"}
    assert excluded(tmp_path, train=True) == {"q1"}
