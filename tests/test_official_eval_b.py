from labor_law_rag.official.dataset.eval_b import classify

A_DEV, A_TEST = {"d:1", "d:2"}, {"t:1", "t:2"}


def test_test_b_scores_only_unseen_in_force_gold_and_masks_the_rest():
    got = classify({"t:1", "tr:9"}, {"t:1", "tr:9"}, A_DEV, A_TEST)
    assert got == {"test_b": {"gold": {"t:1"}, "mask": {"tr:9"}}}


def test_dev_b_excludes_questions_that_touch_the_test_set():
    assert "dev_b" in classify({"d:1", "tr:9"}, {"d:1"}, A_DEV, A_TEST)
    both = classify({"d:1", "t:1"}, {"d:1", "t:1"}, A_DEV, A_TEST)
    assert set(both) == {"test_b"} and both["test_b"]["mask"] == {"d:1"}


def test_gold_not_in_force_is_dropped_and_a_question_without_unseen_gold_is_skipped():
    assert classify({"t:1"}, set(), A_DEV, A_TEST) == {}
    got = classify({"t:1", "t:2"}, {"t:2"}, A_DEV, A_TEST)
    assert got["test_b"]["gold"] == {"t:2"} and got["test_b"]["mask"] == {"t:1"}
    assert classify({"tr:1", "tr:2"}, {"tr:1", "tr:2"}, A_DEV, A_TEST) == {}
