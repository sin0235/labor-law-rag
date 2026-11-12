"""Nội suy trọng số giữa BGE-M3 zero-shot và một checkpoint fine-tune (WiSE-FT) rồi đo dev cho từng alpha.

`w(alpha) = (1 - alpha) * w_zero_shot + alpha * w_finetune`. alpha = 0 phải trả đúng kết quả zero-shot (bước 0) và
alpha = 1 đúng kết quả của checkpoint; hai đầu mút này là phép tự kiểm của script. Không train, không đụng test:
chỉ đọc dev của chính ô YAML và dùng đúng `evaluate_dev` + `selection_key` của trainer, nên số dev so được với log
train. Chọn alpha trên dev cũng là một lần chọn trên dev (thêm nguy cơ chọn trúng nhiễu), nên lưới alpha nhỏ và
cố định trước.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch

from labor_law_rag.training.config import resolve_run
from labor_law_rag.training.dense import (
    _amp_dtype,
    _load_model,
    evaluate_dev,
    prepare_run,
    selection_key,
    verified_inputs,
)

DEFAULT_ALPHAS = (0.0, 0.25, 0.5, 0.75, 1.0)


def interpolate_state(
    zero: dict[str, torch.Tensor], fine: dict[str, torch.Tensor], alpha: float
) -> dict[str, torch.Tensor]:
    """Nội suy tuyến tính mọi tensor số thực; tensor khác (chỉ số, buffer nguyên) lấy từ zero-shot."""
    if not 0.0 <= alpha <= 1.0:
        raise ValueError(f"alpha phải nằm trong [0, 1]: {alpha}")
    if zero.keys() != fine.keys():
        raise ValueError("Hai state_dict không cùng tập khóa")
    out = {}
    for name, base in zero.items():
        other = fine[name]
        if base.shape != other.shape:
            raise ValueError(f"Khác shape ở {name}: {tuple(base.shape)} và {tuple(other.shape)}")
        if base.is_floating_point():
            out[name] = ((1.0 - alpha) * base.float() + alpha * other.float()).to(base.dtype)
        else:
            out[name] = base.clone()
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Nội suy trọng số zero-shot và checkpoint, đo dev")
    parser.add_argument("--config", required=True, help="YAML của ô đã train checkpoint")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--lr", type=float, required=True)
    parser.add_argument("--temperature", type=float, required=True)
    parser.add_argument("--checkpoint", required=True, help="thư mục best/ của lượt train")
    parser.add_argument("--data-root", help="đường dẫn gói dữ liệu, ghi đè data.root của YAML")
    parser.add_argument("--extra-dev-root", help="mount gói dev phụ")
    parser.add_argument("--alphas", type=float, nargs="+", default=list(DEFAULT_ALPHAS))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    run, _ = resolve_run(
        args.config,
        seed=args.seed,
        lr=args.lr,
        temperature=args.temperature,
        data_root=args.data_root,
        extra_dev_root=args.extra_dev_root,
    )
    cfg = run.config
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    amp = _amp_dtype(cfg.train.precision, device)
    prep = prepare_run(run, verified_inputs(run), device)
    model = prep.model
    zero = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    fine = {
        k: v.detach().cpu()
        for k, v in _load_model(cfg.model, "cpu", args.checkpoint).state_dict().items()
    }
    results = []
    for alpha in sorted(set(args.alphas)):
        model.load_state_dict(interpolate_state(zero, fine, alpha))
        metrics = evaluate_dev(
            model,
            prep.corpus,
            prep.dev_rows,
            prep.lengths,
            cfg.eval.ks,
            cfg.model.max_seq_length,
            device,
            amp,
            cfg.eval.batch_tokens,
            article_of=prep.view.article,
        )
        key = selection_key(
            metrics, 0, cfg.eval.select_origin, cfg.eval.select_level, cfg.eval.select_k
        )
        results.append({"alpha": alpha, "key": key, "metrics": metrics})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                "config": args.config,
                "checkpoint": args.checkpoint,
                "select": [cfg.eval.select_origin, cfg.eval.select_level, cfg.eval.select_k],
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
