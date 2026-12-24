"""Logger số liệu huấn luyện và script vẽ."""

import hashlib
import json

import pandas as pd
import pytest

from labor_law_rag.training.metrics_log import MetricsLogger


def write_run(folder):
    with MetricsLogger(folder) as log:
        for step in range(1, 6):
            log.log(step, "train", {"loss": 1.0 / step, "pos_cos": 0.5 + step / 20})
            log.log(step, "train", {"loss": 2.0 / step}, origin="SYNTHETIC")
            log.log(
                step,
                "train",
                {f"neg_mass/{k}": 0.25 for k in ("N_LEX", "N_STRUCT", "N_TEMP", "IN_BATCH")},
            )
        log.log(5, "dev", {"recall@10": 0.4, "mrr": 0.2}, origin="OFFICIAL_QA", epoch=1.0)
        log.log(5, "dev", {"recall@10": 0.5}, origin="SYNTHETIC")
        log.log(5, "dev", {"selected": 1.0}, origin="OFFICIAL_QA")
        log.log_config({"temperature": 0.05, "lr": 2e-5})
    return log


def test_rows_are_long_format_and_origin_is_a_separate_series(tmp_path):
    write_run(tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "metrics.jsonl").read_text().splitlines()]
    assert {"step", "split", "name", "value", "time_s"} <= rows[0].keys()

    def values(name, origin=None, split="train"):
        return [
            r["value"]
            for r in rows
            if (r["split"], r["name"], r.get("origin")) == (split, name, origin)
        ]

    assert values("loss")[:2] == [1.0, 0.5]
    assert values("loss", "SYNTHETIC")[:1] == [2.0]
    assert values("recall@10", "OFFICIAL_QA", "dev") == [0.4]
    assert json.loads((tmp_path / "config.json").read_text())["temperature"] == 0.05


def test_nonfinite_value_and_bad_split_stop_the_run(tmp_path):
    with MetricsLogger(tmp_path) as log:
        with pytest.raises(ValueError, match="không hữu hạn"):
            log.log(1, "train", {"loss": float("nan")})
        with pytest.raises(ValueError, match="split"):
            log.log(1, "test", {"loss": 1.0})


def test_receipt_records_input_hash_seed_dev_curve_and_metrics_hash(tmp_path):
    data = tmp_path / "pairs.jsonl"
    data.write_text("x\n", encoding="utf-8")
    run = tmp_path / "run"
    with MetricsLogger(run) as log:
        log.log(1, "dev", {"recall@10": 0.3}, origin="SYNTHETIC")
        receipt = log.write_receipt({"pairs": data}, seed=7, extra={"checkpoint": "step-1"})
    assert receipt["inputs_sha256"]["pairs"] == hashlib.sha256(b"x\n").hexdigest()
    assert receipt["seed"] == 7 and receipt["metrics_rows"] == 1
    assert receipt["dev_curve"] == [
        {"step": 1, "name": "recall@10", "value": 0.3, "origin": "SYNTHETIC"}
    ]
    assert (
        receipt["metrics_sha256"]
        == hashlib.sha256((run / "metrics.jsonl").read_bytes()).hexdigest()
    )
    assert json.loads((run / "receipt.json").read_text()) == receipt


def test_load_runs_and_trailing_smooth(tmp_path):
    pytest.importorskip("seaborn")
    from scripts.reporting.plot_training_curves import load_runs, smooth

    write_run(tmp_path / "run")
    data = load_runs([f"A={tmp_path / 'run'}"])
    assert set(data["run"]) == {"A"} and "all" in set(data["origin"])
    loss = data[(data["name"] == "loss") & (data["origin"] == "all")]
    assert isinstance(loss, pd.DataFrame)
    assert smooth(loss, 2)["value"].tolist()[:2] == [1.0, 0.75]
    with pytest.raises(ValueError, match="NHÃN=THƯ_MỤC"):
        load_runs(["thiếu-dấu-bằng"])


def test_plot_script_writes_all_figures(tmp_path):
    pytest.importorskip("seaborn")
    import sys

    from scripts.reporting.plot_training_curves import main

    write_run(tmp_path / "run")
    sys.argv = [
        "plot",
        "--run",
        f"A={tmp_path / 'run'}",
        "--output-dir",
        str(tmp_path / "figs"),
        "--smooth",
        "2",
    ]
    main()
    for name in ("loss.png", "scores.png", "negative_mass.png", "dev.png"):
        assert (tmp_path / "figs" / name).stat().st_size > 1000
