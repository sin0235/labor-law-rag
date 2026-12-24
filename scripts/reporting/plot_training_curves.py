"""Vẽ đường cong huấn luyện từ `metrics.jsonl` (xem `labor_law_rag.training.metrics_log`).

    python scripts/reporting/plot_training_curves.py --run PhoBERT=out/phobert --run BGE-M3=out/bge --output-dir figs

Cần extra `train` (pandas, matplotlib, seaborn). Sinh `loss.png`, `scores.png`, `negative_mass.png`,
`dev.png`. Nhãn run là phần trước dấu `=`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, cast

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

NEG_TYPES = ("N_LEX", "N_STRUCT", "N_TEMP", "IN_BATCH")
KEYS = ["run", "split", "name", "origin"]


def load_runs(specs: list[str]) -> pd.DataFrame:
    """Gộp `metrics.jsonl` của nhiều run thành một bảng dài; `origin` trống thành `all`."""
    frames = []
    for spec in specs:
        label, _, folder = spec.partition("=")
        if not folder:
            raise ValueError(f"--run phải có dạng NHÃN=THƯ_MỤC: {spec}")
        with (Path(folder) / "metrics.jsonl").open(encoding="utf-8") as stream:
            frame = pd.DataFrame([json.loads(line) for line in stream if line.strip()])
        frame["run"] = label
        frames.append(frame)
    data = pd.concat(frames, ignore_index=True)
    if "origin" not in data:
        data["origin"] = None
    data["origin"] = data["origin"].fillna("all")
    return data.sort_values([*KEYS, "step"], ignore_index=True)


def smooth(data: pd.DataFrame, window: int) -> pd.DataFrame:
    """Trung bình trượt về phía trước theo từng chuỗi (run, split, name, origin)."""
    out = data.copy()
    out["value"] = out.groupby(KEYS)["value"].transform(
        lambda s: s.rolling(window, min_periods=1).mean()
    )
    return out


def _legend_outside(ax) -> None:
    if ax.get_legend() is not None:
        sns.move_legend(ax, "upper left", bbox_to_anchor=(1.01, 1), frameon=False, fontsize=8)


def _pick(data: pd.DataFrame, split: str, names) -> pd.DataFrame:
    return cast(pd.DataFrame, data[(data["split"] == split) & data["name"].isin(names)])


def figure_loss(data: pd.DataFrame, window: int):
    train = smooth(_pick(data, "train", ["loss"]), window)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    if not train.empty:
        sns.lineplot(data=train, x="step", y="value", hue="origin", style="run", ax=ax)
    ax.set(xlabel="Bước", ylabel="Loss InfoNCE", title="Loss huấn luyện theo origin")
    _legend_outside(ax)
    return fig


def figure_scores(data: pd.DataFrame, window: int):
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.5))
    names = ["pos_cos", *[f"neg_cos/{k}" for k in NEG_TYPES]]
    cosine = smooth(_pick(data, "train", names), window)
    margin = smooth(_pick(data, "train", ["margin", "top1_acc"]), window)
    if not cosine.empty:
        sns.lineplot(data=cosine, x="step", y="value", hue="name", style="run", ax=left)
    if not margin.empty:
        sns.lineplot(data=margin, x="step", y="value", hue="name", style="run", ax=right)
    left.set(xlabel="Bước", ylabel="Cosine trung bình", title="Điểm positive và từng loại negative")
    right.set(xlabel="Bước", ylabel="Giá trị", title="Margin và top1_acc so với negative khó nhất")
    _legend_outside(left)
    _legend_outside(right)
    return fig


def figure_mass(data: pd.DataFrame, window: int):
    runs = list(dict.fromkeys(data["run"]))
    fig, axes = plt.subplots(1, len(runs), figsize=(6 * len(runs), 4.5), squeeze=False)
    colors: dict[str, Any] = dict(
        zip(NEG_TYPES, sns.color_palette("deep", len(NEG_TYPES)), strict=True)
    )
    for ax, run in zip(axes[0], runs, strict=True):
        names = [f"neg_mass/{k}" for k in NEG_TYPES]
        run_df = cast(pd.DataFrame, data[data["run"] == run])
        mass = smooth(_pick(run_df, "train", names), window)
        if not mass.empty:
            wide = mass.pivot_table(index="step", columns="name", values="value")
            kinds = [k for k in NEG_TYPES if f"neg_mass/{k}" in wide]
            ax.stackplot(
                wide.index,
                [wide[f"neg_mass/{k}"] for k in kinds],
                labels=kinds,
                colors=[colors[k] for k in kinds],
            )
            ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False, fontsize=8)
            ax.set_xlim(wide.index.min(), wide.index.max())
        ax.set(
            xlabel="Bước",
            ylabel="Tỷ trọng softmax của negative",
            title=f"{run}: negative nào chi phối loss",
            ylim=(0, 1),
        )
    return fig


def figure_dev(data: pd.DataFrame):
    dev = data[(data["split"] == "dev") & (data["name"] != "selected")]
    origins = sorted(set(dev["origin"]))
    width = max(len(origins), 1)
    fig, axes = plt.subplots(1, width, figsize=(6 * width, 4.5), squeeze=False)
    chosen = data[(data["split"] == "dev") & (data["name"] == "selected") & (data["value"] > 0)]
    for ax, origin in zip(axes[0], origins, strict=False):
        rows = dev[dev["origin"] == origin]
        sns.lineplot(data=rows, x="step", y="value", hue="name", style="run", marker="o", ax=ax)
        for step in sorted(set(chosen[chosen["origin"] == origin]["step"])):
            ax.axvline(step, color="gray", linestyle=":", alpha=0.7)
        ax.set(xlabel="Bước", ylabel="Chỉ số dev (trước rerank)", title=f"Dev {origin}")
        _legend_outside(ax)
    return fig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, metavar="NHÃN=THƯ_MỤC")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--smooth", type=int, default=50, help="cửa sổ trung bình trượt cho đường train"
    )
    args = parser.parse_args()

    sns.set_theme(style="whitegrid", palette="deep", context="talk", font_scale=0.7)
    data = load_runs(args.run)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    figures = {
        "loss.png": figure_loss(data, args.smooth),
        "scores.png": figure_scores(data, args.smooth),
        "negative_mass.png": figure_mass(data, args.smooth),
        "dev.png": figure_dev(data),
    }
    for name, fig in figures.items():
        fig.tight_layout()
        fig.savefig(args.output_dir / name, dpi=150)
        plt.close(fig)
    print(json.dumps({"output_dir": str(args.output_dir), "figures": sorted(figures)}))


if __name__ == "__main__":
    main()
