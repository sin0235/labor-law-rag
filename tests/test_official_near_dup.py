from labor_law_rag.official.retrieval.near_dup import groups, near_duplicate_pairs

BASE = "Người lao động có quyền đơn phương chấm dứt hợp đồng lao động không cần báo trước trong các trường hợp sau đây"


def test_near_duplicate_pairs_finds_copies_and_ignores_different_text():
    texts = [
        BASE,
        BASE + " theo quy định",
        "Thời giờ làm việc bình thường không quá 08 giờ trong 01 ngày và không quá 48 giờ trong 01 tuần",
        BASE,
    ]
    pairs = set(near_duplicate_pairs(texts, threshold=0.8))
    assert (0, 3) in pairs and (0, 1) in pairs
    assert not any(2 in p for p in pairs)
    assert groups(len(texts), sorted(pairs)) == [[0, 1, 3]]


def test_short_texts_are_skipped():
    assert near_duplicate_pairs(["một hai ba", "một hai ba"], threshold=0.8) == []
