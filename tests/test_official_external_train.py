from labor_law_rag.official.dataset.external_train import is_trivial


def test_keeps_only_questions_with_at_least_18_words():
    assert is_trivial("Đình công là gì?")
    assert is_trivial(" ".join(["từ"] * 17))  # 17 từ: bị loại
    assert not is_trivial(" ".join(["từ"] * 18))  # đúng 18 từ: giữ
