"""LR thực sự giảm qua bước optimizer và không mất bộ đếm khi resume."""

import copy

import pytest
import torch
from transformers import get_constant_schedule_with_warmup

from labor_law_rag.training.lr_control import configure_lr_control, step_lr_control


def _optimizers():
    parameter = torch.nn.Parameter(torch.tensor([1.0]))
    optimizer = torch.optim.AdamW([parameter], lr=1e-5)
    scheduler = get_constant_schedule_with_warmup(optimizer, 1)
    parameter.grad = torch.ones_like(parameter)
    optimizer.step()
    scheduler.step()
    return parameter, optimizer, scheduler


def test_halves_after_two_bad_evals_and_survives_optimizer_step_and_resume():
    parameter, optimizer, scheduler = _optimizers()
    moments = optimizer.state[parameter]["exp_avg"].clone()
    state = {"step": 962}
    configure_lr_control(state, optimizer, scheduler, enabled=True, resume_lr=5e-6)
    assert torch.equal(moments, optimizer.state[parameter]["exp_avg"])
    assert optimizer.param_groups[0]["lr"] == 5e-6
    optimizer.step()
    scheduler.step()
    assert optimizer.param_groups[0]["lr"] == 5e-6
    assert step_lr_control(state, optimizer, scheduler, improved=False) is None

    _, resumed_optimizer, resumed_scheduler = _optimizers()
    resumed_optimizer.load_state_dict(optimizer.state_dict())
    resumed_scheduler.load_state_dict(scheduler.state_dict())
    state = copy.deepcopy(state)
    configure_lr_control(state, resumed_optimizer, resumed_scheduler)
    assert state["lr_control"]["bad_evals"] == 1
    event = step_lr_control(state, resumed_optimizer, resumed_scheduler, improved=False)
    assert event["to"] == 2.5e-6
    resumed_optimizer.step()
    resumed_scheduler.step()
    assert resumed_optimizer.param_groups[0]["lr"] == 2.5e-6
    assert step_lr_control(state, resumed_optimizer, resumed_scheduler, improved=False) is None
    event = step_lr_control(state, resumed_optimizer, resumed_scheduler, improved=False)
    assert event["to"] == 1.25e-6


def test_improvement_resets_only_lr_bad_counter():
    _, optimizer, scheduler = _optimizers()
    state = {"step": 962, "evals_since_improvement": 3}
    configure_lr_control(state, optimizer, scheduler, enabled=True)
    step_lr_control(state, optimizer, scheduler, improved=False)
    step_lr_control(state, optimizer, scheduler, improved=True)
    assert state["lr_control"]["bad_evals"] == 0
    assert step_lr_control(state, optimizer, scheduler, improved=False) is None
    assert state["evals_since_improvement"] == 3


@pytest.mark.parametrize("value", [0.0, -1e-6, float("nan"), float("inf"), 1e-5])
def test_refuses_invalid_or_non_decreasing_override(value):
    _, optimizer, scheduler = _optimizers()
    with pytest.raises(ValueError):
        configure_lr_control({"step": 962}, optimizer, scheduler, resume_lr=value)


def test_refuses_override_during_warmup():
    parameter = torch.nn.Parameter(torch.tensor([1.0]))
    optimizer = torch.optim.AdamW([parameter], lr=1e-5)
    scheduler = get_constant_schedule_with_warmup(optimizer, 10)
    parameter.grad = torch.ones_like(parameter)
    optimizer.step()
    scheduler.step()
    with pytest.raises(ValueError, match="warmup"):
        configure_lr_control({"step": 1}, optimizer, scheduler, resume_lr=5e-7)
