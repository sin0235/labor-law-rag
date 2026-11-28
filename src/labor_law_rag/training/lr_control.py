"""Giảm LR một nửa sau hai lượt dev không cải thiện, giữ trạng thái qua resume."""

import math


def _set_lr(optimizer, scheduler, value):
    if not math.isfinite(value) or value <= 0:
        raise ValueError("LR phải hữu hạn và dương")
    for group in optimizer.param_groups:
        group["lr"] = group["initial_lr"] = value
    # LambdaLR gọi lại base_lrs ở mỗi bước; chỉ sửa optimizer sẽ bị ghi đè.
    scheduler.base_lrs = [value] * len(optimizer.param_groups)
    scheduler._last_lr = [value] * len(optimizer.param_groups)


def configure_lr_control(state, optimizer, scheduler, *, enabled=False, resume_lr=None, patience=2):
    """Được gọi sau khi nạp optimizer/scheduler; không nới resume_key hoặc hash dữ liệu.

    `patience` (23/11/2026, `train.lr_halve_patience`): số lần dev liên tiếp không cải thiện thì giảm lr một nửa; mặc định 2
    như chính sách cũ, đặt 1 để cứ một lần không cải thiện là giảm."""
    if patience < 1:
        raise ValueError("patience của lịch LR phải >= 1")
    control = state.get("lr_control")
    if not enabled and control is None and resume_lr is None:
        return
    if resume_lr is not None and (not math.isfinite(resume_lr) or resume_lr <= 0):
        raise ValueError("resume_lr phải hữu hạn và dương")
    # Bước 0 của lượt mới còn trong warmup nên lr chưa bằng base; chỉ kiểm khi resume (đã qua warmup).
    if state["step"] > 0 and any(
        not math.isclose(group["lr"], base)
        for group, base in zip(optimizer.param_groups, scheduler.base_lrs, strict=True)
    ):
        raise ValueError("chỉ bật lịch giảm LR sau khi warmup kết thúc")
    if control is None:
        control = state["lr_control"] = {
            "factor": 0.5,
            "patience": patience,
            "bad_evals": 0,
            "reductions": [],
        }
    if control["factor"] != 0.5 or control["patience"] != patience:
        raise ValueError("lịch LR trong checkpoint không khớp chính sách đã khóa")
    if resume_lr is not None:
        previous = optimizer.param_groups[0]["lr"]
        if resume_lr >= previous:
            raise ValueError("resume_lr phải nhỏ hơn LR đang lưu")
        _set_lr(optimizer, scheduler, resume_lr)
        control["bad_evals"] = 0
        control["reductions"].append(
            {"step": state["step"], "from": previous, "to": resume_lr, "reason": "EXPLICIT_RESUME"}
        )
    control["lr_current"] = optimizer.param_groups[0]["lr"]


def step_lr_control(state, optimizer, scheduler, *, improved):
    """Dùng cùng tín hiệu cải thiện với early stopping; mỗi lần giảm reset bộ đếm LR."""
    control = state.get("lr_control")
    if control is None:
        return None
    control["bad_evals"] = 0 if improved else control["bad_evals"] + 1
    if control["bad_evals"] < control["patience"]:
        return None
    previous = optimizer.param_groups[0]["lr"]
    value = previous * 0.5
    _set_lr(optimizer, scheduler, value)
    event = {
        "step": state["step"],
        "from": previous,
        "to": value,
        "reason": {
            1: "ONE_DEV_EVAL_WITHOUT_IMPROVEMENT",
            2: "TWO_DEV_EVALS_WITHOUT_IMPROVEMENT",
        }.get(control["patience"], f"{control['patience']}_DEV_EVALS_WITHOUT_IMPROVEMENT"),
    }
    control["bad_evals"] = 0
    control["lr_current"] = value
    control["reductions"].append(event)
    return event
