"""Nội suy trọng số WiSE-FT: hai đầu mút, tensor không phải số thực, và các lỗi đầu vào."""

import pytest

torch = pytest.importorskip("torch")

from labor_law_rag.training.interpolate import interpolate_state


def states():
    zero = {"w": torch.tensor([0.0, 2.0]), "ids": torch.tensor([1, 2])}
    fine = {"w": torch.tensor([4.0, 6.0]), "ids": torch.tensor([9, 9])}
    return zero, fine


def test_endpoints_return_zero_shot_and_finetune_floats():
    zero, fine = states()
    assert torch.equal(interpolate_state(zero, fine, 0.0)["w"], zero["w"])
    assert torch.equal(interpolate_state(zero, fine, 1.0)["w"], fine["w"])


def test_midpoint_is_linear_and_integer_buffers_come_from_zero_shot():
    zero, fine = states()
    out = interpolate_state(zero, fine, 0.25)
    assert torch.allclose(out["w"], torch.tensor([1.0, 3.0]))
    assert torch.equal(out["ids"], zero["ids"])


def test_keeps_dtype_of_zero_shot():
    zero = {"w": torch.ones(2, dtype=torch.bfloat16)}
    fine = {"w": torch.full((2,), 3.0, dtype=torch.bfloat16)}
    assert interpolate_state(zero, fine, 0.5)["w"].dtype == torch.bfloat16


def test_rejects_bad_alpha_keys_and_shapes():
    zero, fine = states()
    with pytest.raises(ValueError, match="alpha"):
        interpolate_state(zero, fine, 1.5)
    with pytest.raises(ValueError, match="khóa"):
        interpolate_state(zero, {"w": fine["w"]}, 0.5)
    with pytest.raises(ValueError, match="shape"):
        interpolate_state(zero, {"w": torch.zeros(3), "ids": fine["ids"]}, 0.5)
