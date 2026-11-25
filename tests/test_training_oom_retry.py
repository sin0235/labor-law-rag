"""Không để OOM tạo bước optimizer dở, đổi batch hoặc tiêu thụ RNG hai lần."""

from types import SimpleNamespace

import pytest
import torch

pytest.importorskip("sentence_transformers")

from labor_law_rag.training import dense


def test_retry_clears_partial_gradients_and_restores_rng(monkeypatch):
    model = torch.nn.Linear(1, 1)
    optimizer = torch.optim.SGD(model.parameters(), lr=1.0)
    batch = SimpleNamespace(query_lengths=[3, 3], window_lengths=[3, 3])
    calls, draws = [], []
    before = {k: v.clone() for k, v in model.state_dict().items()}

    def backward(_model, observed, _temperature, _device, _amp, _scaler, budget, _pooling, *_):
        assert observed is batch
        calls.append(budget)
        draws.append(torch.rand(1))
        if len(calls) == 1:
            for parameter in model.parameters():
                parameter.grad = torch.ones_like(parameter)
            raise torch.OutOfMemoryError("OOM sau một phần backward")
        assert all(p.grad is None for p in model.parameters())
        return SimpleNamespace(stats={})

    monkeypatch.setattr(dense, "backward_batch", backward)
    result = dense.backward_training_batch(
        model, batch, 0.05, torch.device("cpu"), None, None, 8, "lse", optimizer
    )
    assert calls == [8, 4]
    assert torch.equal(draws[0], draws[1])
    assert all(torch.equal(before[k], v) for k, v in model.state_dict().items())
    assert result.stats == {"gc_oom_retries": 1.0, "gc_effective_token_budget": 4.0}


@pytest.mark.parametrize("budget", [None, 2])
def test_single_sequence_or_no_gradcache_does_not_loop(monkeypatch, budget):
    model = torch.nn.Linear(1, 1)
    optimizer = torch.optim.SGD(model.parameters(), lr=1.0)
    batch = SimpleNamespace(query_lengths=[3], window_lengths=[3])
    calls = []

    def backward(*args):
        calls.append(args)
        raise torch.OutOfMemoryError("Một chuỗi không vừa GPU")

    monkeypatch.setattr(dense, "backward_batch", backward)
    with pytest.raises(torch.OutOfMemoryError, match="Một chuỗi"):
        dense.backward_training_batch(
            model, batch, 0.05, torch.device("cpu"), None, None, budget, "lse", optimizer
        )
    assert len(calls) == 1


def test_non_oom_error_is_not_retried(monkeypatch):
    model = torch.nn.Linear(1, 1)
    optimizer = torch.optim.SGD(model.parameters(), lr=1.0)
    batch = SimpleNamespace(query_lengths=[3, 3], window_lengths=[3, 3])

    def backward(*_args):
        raise ValueError("Input sai")

    monkeypatch.setattr(dense, "backward_batch", backward)
    with pytest.raises(ValueError, match="Input sai"):
        dense.backward_training_batch(
            model, batch, 0.05, torch.device("cpu"), None, None, 8, "lse", optimizer
        )
