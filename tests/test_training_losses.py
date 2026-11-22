"""Loss InfoNCE có mask: đối chiếu công thức proposal 2.4.4 tính bằng toán thuần."""

import math

import pytest

torch = pytest.importorskip("torch")

from labor_law_rag.training.losses import (
    NEG_DENSE,
    NEG_INBATCH,
    NEG_LEX,
    NEG_STRUCT,
    NEG_TEMP,
    aggregate_windows,
    build_neg_type,
    group_mean,
    masked_infonce,
    window_stats,
)

TAU = 0.05


def reference(scores, positives, negatives, tau):
    """-1/|P| sum_p log( e^{s_p/t} / (e^{s_p/t} + sum_n e^{s_n/t}) ) cho một câu."""
    total = 0.0
    for p in positives:
        denominator = math.exp(scores[p] / tau) + sum(math.exp(scores[n] / tau) for n in negatives)
        total += -math.log(math.exp(scores[p] / tau) / denominator)
    return total / len(positives)


def make_batch():
    # pool 5 unit; câu 0: positive {0, 1}, hard N_LEX {2}, in-batch {3}; câu 1: positive {3}, N_TEMP {4}, mask unit 0
    scores = torch.tensor(
        [[0.8, 0.6, 0.5, 0.3, 0.1], [0.2, 0.1, 0.0, 0.7, 0.4]], dtype=torch.float32
    )
    positive = torch.tensor([[1, 1, 0, 0, 0], [0, 0, 0, 1, 0]], dtype=torch.bool)
    neg_type = torch.tensor(
        [
            [0, 0, NEG_LEX, NEG_INBATCH, NEG_INBATCH],
            [0, NEG_INBATCH, NEG_STRUCT, 0, NEG_TEMP],
        ]
    )
    return scores, positive, neg_type


def test_matches_proposal_formula_with_multiple_positives_and_masks():
    scores, positive, neg_type = make_batch()
    result = masked_infonce(scores, positive, neg_type, TAU)
    s = scores.tolist()
    expected = [
        reference(s[0], [0, 1], [2, 3, 4], TAU),
        reference(s[1], [3], [1, 2, 4], TAU),
    ]
    assert result.per_query.tolist() == pytest.approx(expected, rel=1e-5)
    assert float(result.loss) == pytest.approx(sum(expected) / 2, rel=1e-5)
    assert result.valid.tolist() == [True, True]


def test_masked_item_and_other_positives_do_not_change_loss():
    scores, positive, neg_type = make_batch()
    base = masked_infonce(scores, positive, neg_type, TAU).per_query
    changed = scores.clone()
    changed[1, 0] = 0.99  # unit bị mask với câu 1
    changed[0, 1] = 0.01  # positive khác của câu 0 không được vào mẫu số của positive còn lại
    out = masked_infonce(changed, positive, neg_type, TAU).per_query
    assert out[1] == pytest.approx(float(base[1]))
    # câu 0 chỉ đổi vì chính positive 1 đổi điểm, không vì nó trở thành negative
    assert out[0] == pytest.approx(reference(changed[0].tolist(), [0, 1], [2, 3, 4], TAU), rel=1e-5)


def test_query_without_hard_negative_still_uses_in_batch_but_no_negative_is_invalid():
    scores = torch.tensor([[0.9, 0.2, 0.1], [0.1, 0.8, 0.0]])
    positive = torch.tensor([[1, 0, 0], [0, 1, 0]], dtype=torch.bool)
    only_inbatch = torch.tensor([[0, NEG_INBATCH, NEG_INBATCH], [0, 0, 0]])
    result = masked_infonce(scores, positive, only_inbatch, TAU)
    assert result.valid.tolist() == [True, False]
    assert float(result.per_query[1]) == 0.0
    assert float(result.loss) == pytest.approx(
        reference(scores[0].tolist(), [0], [1, 2], TAU), rel=1e-5
    )
    assert result.stats["frac_zero_hard"] == 1.0


def test_no_valid_query_gives_finite_zero_loss_and_gradient():
    scores = torch.tensor([[0.9, 0.2]], requires_grad=True)
    positive = torch.tensor([[1, 0]], dtype=torch.bool)
    result = masked_infonce(scores, positive, torch.zeros(1, 2, dtype=torch.long), TAU)
    result.loss.backward()
    assert float(result.loss.detach()) == 0.0
    assert torch.isfinite(scores.grad).all()


def test_gradient_pushes_positive_up_and_unmasked_negative_down_only():
    scores, positive, neg_type = make_batch()
    scores = scores.clone().requires_grad_(True)
    masked_infonce(scores, positive, neg_type, TAU).loss.backward()
    grad = scores.grad
    assert grad[0, 0] < 0 and grad[0, 2] > 0
    assert grad[1, 0] == 0  # unit bị mask


def test_validation_errors():
    scores, positive, neg_type = make_batch()
    with pytest.raises(ValueError, match="temperature"):
        masked_infonce(scores, positive, neg_type, 0.0)
    with pytest.raises(ValueError, match="positive"):
        masked_infonce(scores, torch.zeros_like(positive), neg_type, TAU)
    bad = neg_type.clone()
    bad[0, 0] = NEG_LEX
    with pytest.raises(ValueError, match="vừa là positive"):
        masked_infonce(scores, positive, bad, TAU)


def test_sample_weight_changes_batch_mean_only():
    scores, positive, neg_type = make_batch()
    base = masked_infonce(scores, positive, neg_type, TAU)
    weighted = masked_infonce(scores, positive, neg_type, TAU, torch.tensor([3.0, 1.0]))
    per = base.per_query.tolist()
    assert float(weighted.loss) == pytest.approx((3 * per[0] + per[1]) / 4, rel=1e-5)
    assert weighted.per_query.tolist() == per


def test_stats_mass_sums_to_one_and_counts_by_type():
    scores, positive, neg_type = make_batch()
    stats = masked_infonce(scores, positive, neg_type, TAU).stats
    mass = sum(v for k, v in stats.items() if k.startswith("neg_mass/"))
    assert mass == pytest.approx(1.0, rel=1e-5)
    assert stats["neg_count/N_LEX"] == 0.5 and stats["neg_count/N_TEMP"] == 0.5
    assert stats["neg_count/IN_BATCH"] == 1.5
    assert 0.0 <= stats["top1_acc"] <= 1.0
    # câu 0: mean positive 0.7 trừ negative khó nhất 0.5; câu 1: 0.7 trừ 0.4
    assert stats["margin"] == pytest.approx((0.2 + 0.3) / 2, rel=1e-5)


def test_group_mean_reports_origins_separately():
    values = torch.tensor([1.0, 3.0, 5.0])
    valid = torch.tensor([True, True, False])
    assert group_mean(values, valid, ["A", "B", "A"]) == {"A": 1.0, "B": 3.0}


def test_aggregate_windows_takes_max_and_rejects_empty_unit():
    window_scores = torch.tensor([[0.1, 0.9, 0.4], [0.5, 0.2, 0.3]])
    window_unit = torch.tensor([0, 0, 1])
    out = aggregate_windows(window_scores, window_unit, 2)
    assert torch.allclose(out, torch.tensor([[0.9, 0.4], [0.5, 0.3]]))
    with pytest.raises(ValueError, match="không có window"):
        aggregate_windows(window_scores, window_unit, 3)
    stats = window_stats(window_unit, 2)
    assert stats == {"windows_per_unit": 1.5, "split_unit_frac": 0.5}


def test_build_neg_type_applies_mask_hard_and_positive_rules():
    units = ["a", "b", "c", "d"]
    positives = [["a"], ["c"]]
    hard = [[{"unit_id": "b", "type": "N_STRUCT"}], []]
    # unit d bị mask với positive của câu 1
    masked = lambda pos, uid: pos == ["c"] and uid == "d"
    neg_type, stats = build_neg_type(units, positives, hard, masked)
    assert neg_type.tolist() == [
        [0, NEG_STRUCT, NEG_INBATCH, NEG_INBATCH],
        [NEG_INBATCH, NEG_INBATCH, 0, 0],
    ]
    assert stats["inbatch_masked_frac"] == pytest.approx(1 / 5)
    with pytest.raises(ValueError, match="trùng positive"):
        build_neg_type(units, [["a"]], [[{"unit_id": "a", "type": "N_LEX"}]], masked)
    with pytest.raises(ValueError, match="Loại negative"):
        build_neg_type(units, [["a"]], [[{"unit_id": "b", "type": "X"}]], masked)


def test_build_neg_type_extra_masks_remove_inbatch_negatives_per_query():
    units = ["a", "b", "c", "d"]
    positives = [["a"], ["c"]]
    hard = [[{"unit_id": "b", "type": "N_LEX"}], []]
    never = lambda pos, uid: False
    neg_type, stats = build_neg_type(units, positives, hard, never, [{"d"}, {"a", "b"}])
    assert neg_type.tolist() == [
        [0, NEG_LEX, NEG_INBATCH, 0],
        [0, 0, 0, NEG_INBATCH],
    ]
    assert stats["inbatch_masked_frac"] == pytest.approx(3 / 5)
    with pytest.raises(ValueError, match="mask_units"):
        build_neg_type(units, positives, hard, never, [{"b"}, set()])
    with pytest.raises(ValueError, match="mỗi câu"):
        build_neg_type(units, positives, hard, never, [set()])


def test_infonce_lse_pooling_equals_bag_softmax():
    scores = torch.tensor([[0.9, 0.2, 0.5, 0.1]])
    positive = torch.tensor([[True, True, False, False]])
    neg_type = torch.tensor([[0, 0, 1, 1]])
    t = 0.05
    result = masked_infonce(scores, positive, neg_type, t, positive_pooling="lse")
    e = (scores.double() / t).exp()[0]  # float64: loss ~3e-4, float32 mất chữ số cuối
    expected = -math.log(float((e[0] + e[1]) / (e[0] + e[1] + e[2] + e[3])))
    assert float(result.loss) == pytest.approx(expected, rel=1e-4)
    # Một positive: lse trùng với công thức mean (mỗi positive đối đầu riêng với negative).
    single = positive.clone()
    single[0, 1] = False
    neg_type_single = torch.tensor([[0, 1, 1, 1]])
    mean = masked_infonce(scores, single, neg_type_single, t)
    lse = masked_infonce(scores, single, neg_type_single, t, positive_pooling="lse")
    assert float(lse.loss) == pytest.approx(float(mean.loss), rel=1e-5)
    with pytest.raises(ValueError):
        masked_infonce(scores, positive, neg_type, t, positive_pooling="max")


def test_bag_top1_counts_one_winning_positive_while_top1_counts_all():
    # 1 câu, 4 positive: chỉ positive đầu (0,9) thắng negative khó nhất (0,5); ba positive còn lại (0,2) thua.
    scores = torch.tensor([[0.9, 0.2, 0.2, 0.2, 0.5, 0.1]])
    positive = torch.tensor([[True, True, True, True, False, False]])
    neg_type = torch.tensor([[0, 0, 0, 0, 1, 4]])
    stats = masked_infonce(scores, positive, neg_type, 0.05, positive_pooling="lse").stats
    assert stats["top1_acc"] == pytest.approx(0.25)
    assert stats["bag_top1_acc"] == 1.0
    assert stats["bag_size"] == 4.0


def test_dense_negative_counts_as_hard_and_is_reported_by_type():
    units = ["a", "b", "c"]
    hard = [[{"unit_id": "b", "type": "N_DENSE"}], []]
    neg_type, _ = build_neg_type(units, [["a"], ["c"]], hard, lambda pos, uid: False)
    assert neg_type[0, 1].item() == NEG_DENSE
    scores = torch.tensor([[0.9, 0.6, 0.1], [0.2, 0.3, 0.8]])
    positive = torch.tensor([[True, False, False], [False, False, True]])
    stats = masked_infonce(scores, positive, neg_type, TAU).stats
    assert stats["neg_count/N_DENSE"] == 0.5
    assert stats["frac_zero_hard"] == 0.5


def test_infonce_article_pooling_requires_every_gold_article():
    """22/11/2026: bag theo từng Điều; bag chung cả câu (lse) thỏa mãn khi chỉ một Điều điểm cao."""
    t = 0.05
    # cột: Điều A (2 unit), Điều B (1 unit), 2 negative
    positive = torch.tensor([[True, True, True, False, False]])
    group = torch.tensor([[0, 0, 1, -1, -1]])
    neg_type = torch.tensor([[0, 0, 0, 1, 1]])
    one_high = torch.tensor([[0.9, 0.1, 0.1, 0.5, 0.4]])  # chỉ Điều A cao, Điều B thua negative
    both_high = torch.tensor([[0.9, 0.1, 0.9, 0.5, 0.4]])
    lse_one = float(masked_infonce(one_high, positive, neg_type, t, positive_pooling="lse").loss)
    art_one = float(
        masked_infonce(
            one_high, positive, neg_type, t, positive_pooling="article", positive_group=group
        ).loss
    )
    art_both = float(
        masked_infonce(
            both_high, positive, neg_type, t, positive_pooling="article", positive_group=group
        ).loss
    )
    assert lse_one < 0.01 and art_one > 1.0 and art_both < 0.01
    # một Điều: article trùng lse
    single_pos = torch.tensor([[True, True, False, False, False]])
    single_neg = torch.tensor([[0, 0, 1, 1, 1]])
    g1 = torch.tensor([[0, 0, -1, -1, -1]])
    a = masked_infonce(
        one_high, single_pos, single_neg, t, positive_pooling="article", positive_group=g1
    )
    b = masked_infonce(one_high, single_pos, single_neg, t, positive_pooling="lse")
    assert float(a.loss) == pytest.approx(float(b.loss), rel=1e-5)
    with pytest.raises(ValueError, match="positive_group"):
        masked_infonce(one_high, positive, neg_type, t, positive_pooling="article")
