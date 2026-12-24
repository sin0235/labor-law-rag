"""Nạp YAML train dense: thiếu/thừa khóa, miền giá trị, gộp base, sha256, ghi đè CLI."""

import json
import shutil
from pathlib import Path

import pytest
import yaml

from labor_law_rag.training.config import (
    TrainingConfigError,
    load_config,
    resolve_run,
)
from labor_law_rag.training.metrics_log import MetricsLogger

CONFIG_DIR = Path(__file__).resolve().parents[1] / "configs" / "training" / "dense"
CELLS = ("c1_mmbert_dpr", "c1_mmbert_proposed", "p1_bge_m3_dpr", "p1_bge_m3_proposed")
# Giá trị thử cho các ô "???"; giá trị thật chốt sau smoke.
FILLED_BASE = {
    "train": {"gradcache_mini_batch_tokens": 16384, "early_stopping_patience": 3},
    "eval": {"every_steps": 50},
    "seeds": [11, 22, 33],
}


def _write(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _deep_update(target: dict, changes: dict) -> dict:
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _deep_update(target[key], value)
        else:
            target[key] = value
    return target


def _setup(tmp_path, cell="p1_bge_m3_dpr", base_changes=None, cell_changes=None) -> Path:
    """Chép base + một ô thật vào tmp, điền các ô "???" rồi áp thay đổi của test."""
    base = yaml.safe_load((CONFIG_DIR / "base.yaml").read_text(encoding="utf-8"))
    _deep_update(base, FILLED_BASE)
    _deep_update(base, base_changes or {})
    _write(tmp_path / "base.yaml", base)
    data = yaml.safe_load((CONFIG_DIR / f"{cell}.yaml").read_text(encoding="utf-8"))
    if data["model"]["max_seq_length"] == "???":
        data["model"]["max_seq_length"] = 1024
    _deep_update(data, cell_changes or {})
    _write(tmp_path / f"{cell}.yaml", data)
    return tmp_path / f"{cell}.yaml"


@pytest.mark.parametrize("cell", CELLS)
def test_repo_cells_load_once_placeholders_are_filled(tmp_path, cell):
    config, files = load_config(_setup(tmp_path, cell))
    assert set(files) == {f"{cell}.yaml", "base.yaml"}
    assert config.search.temperature == [0.02, 0.05, 0.1]
    assert config.data.pairs.startswith("train/pairs")
    if cell.startswith("c1_mmbert"):
        assert config.model.name == "jhu-clsp/mmBERT-base"
        assert (config.model.pooling, config.model.max_seq_length) == ("mean", 8192)
        assert config.search.lr == [8.0e-5]
    else:
        assert config.model.name == "BAAI/bge-m3"
        assert (config.model.pooling, config.model.max_seq_length) == ("cls", 8192)
        assert config.search.lr == [1.0e-5]
    assert config.model.attn_implementation == "sdpa"
    assert config.train.gradient_checkpointing is True


@pytest.mark.parametrize("cell", CELLS)
def test_repo_cells_load_as_committed(cell):
    config, _ = load_config(CONFIG_DIR / f"{cell}.yaml")
    assert config.model.max_seq_length == 8192
    assert (config.train.gradcache_mini_batch_tokens, config.eval.batch_tokens) == (8192, 16384)
    assert (config.eval.every_steps, config.train.early_stopping_patience) == (58, 6)
    assert config.seeds == [11, 22, 33]


def test_placeholder_is_refused_with_key_list(tmp_path):
    path = _setup(tmp_path, cell_changes={"model": {"max_seq_length": "???"}})
    with pytest.raises(TrainingConfigError, match=r"chưa điền.*model\.max_seq_length"):
        load_config(path)


def test_missing_key_is_rejected(tmp_path):
    path = _setup(tmp_path)
    base = yaml.safe_load((tmp_path / "base.yaml").read_text(encoding="utf-8"))
    del base["train"]["max_epochs"]
    _write(tmp_path / "base.yaml", base)
    with pytest.raises(TrainingConfigError, match="max_epochs"):
        load_config(path)


def test_cell_cannot_add_key_missing_from_base(tmp_path):
    path = _setup(tmp_path, cell_changes={"train": {"learning_rate": 1.0e-5}})
    with pytest.raises(
        TrainingConfigError, match=r"khóa không có trong base: train\.learning_rate"
    ):
        load_config(path)


def test_unknown_key_in_base_is_rejected(tmp_path):
    path = _setup(tmp_path, base_changes={"train": {"lr_typo": 1.0}})
    with pytest.raises(TrainingConfigError, match="lr_typo"):
        load_config(path)


def test_cell_cannot_replace_section_with_scalar(tmp_path):
    path = _setup(tmp_path, cell_changes={"train": 3})
    with pytest.raises(TrainingConfigError, match="khác loại mapping"):
        load_config(path)


@pytest.mark.parametrize(
    "changes",
    [
        {"model": {"revision": "main"}},
        {"model": {"pooling": "max"}},
        {"model": {"max_seq_length": 0}},
        {"data": {"pairs": "eval/primary_official_qa/queries.jsonl"}},
        {"data": {"pairs": "corpus/pairs.jsonl"}},
        {"data": {"units": "/kaggle/input/x/units.jsonl"}},
        {"data": {"metadata": "corpus/../eval/labels.jsonl"}},
        {"data": {"graph_edges": "eval/manifest.json"}},
        {"train": {"precision": "fp8"}},
        {"train": {"warmup_ratio": 1.0}},
        {"train": {"max_grad_norm": 0}},
        {"train": {"gradcache_mini_batch_tokens": 0}},
        {"search": {"lr": []}},
        {"search": {"lr": [1.0e-5, 1.0e-5]}},
        {"search": {"temperature": [-0.05]}},
        {"eval": {"ks": [50, 100]}},
        {"eval": {"ks": [100, 10]}},
        {"eval": {"select_metric": "recall@100"}},
        {"eval": {"select_origin": "SYNTHETIC"}},
        {"seeds": [1, 1, 2]},
    ],
)
def test_out_of_domain_values_are_rejected(tmp_path, changes):
    # Ghi vào file của ô: ô ghi đè được mọi khóa có trong base (model.*, data.pairs đều ở ô).
    with pytest.raises(TrainingConfigError):
        load_config(_setup(tmp_path, cell_changes=changes))


def test_string_numbers_are_not_coerced(tmp_path):
    # PyYAML (YAML 1.1) đọc 1e-5 không có dấu chấm thành chuỗi: phải lỗi, không tự ép kiểu.
    path = _setup(tmp_path)
    text = (tmp_path / "base.yaml").read_text(encoding="utf-8")
    (tmp_path / "base.yaml").write_text(text.replace("- 1.0e-05", "- 1e-5"), encoding="utf-8")
    assert "1e-5" in (tmp_path / "base.yaml").read_text(encoding="utf-8")
    with pytest.raises(TrainingConfigError, match="search.lr"):
        load_config(path)


def test_gradcache_can_be_disabled_with_null(tmp_path):
    config, _ = load_config(
        _setup(tmp_path, base_changes={"train": {"gradcache_mini_batch_tokens": None}})
    )
    assert config.train.gradcache_mini_batch_tokens is None


def test_extends_must_stay_in_same_directory(tmp_path):
    path = _setup(tmp_path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["extends"] = "../base.yaml"
    _write(path, data)
    with pytest.raises(TrainingConfigError, match="extends"):
        load_config(path)


def test_same_yaml_gives_same_hashes_and_change_gives_new(tmp_path):
    first_dir, second_dir = tmp_path / "a", tmp_path / "b"
    first_dir.mkdir()
    second_dir.mkdir()
    first = _setup(first_dir)
    shutil.copy(first_dir / "base.yaml", second_dir / "base.yaml")
    shutil.copy(first, second_dir / first.name)
    _, record_a = resolve_run(first, seed=11, lr=1.0e-5, temperature=0.05)
    _, record_b = resolve_run(second_dir / first.name, seed=11, lr=1.0e-5, temperature=0.05)
    assert record_a["yaml_sha256"] == record_b["yaml_sha256"]
    assert record_a["resolved_sha256"] == record_b["resolved_sha256"]

    _setup(second_dir, base_changes={"train": {"warmup_steps": 100}})
    _, record_c = resolve_run(second_dir / first.name, seed=11, lr=1.0e-5, temperature=0.05)
    assert record_c["yaml_sha256"]["base.yaml"] != record_a["yaml_sha256"]["base.yaml"]
    assert record_c["resolved_sha256"] != record_a["resolved_sha256"]


def test_run_choice_must_come_from_declared_grid(tmp_path):
    path = _setup(tmp_path)
    with pytest.raises(TrainingConfigError, match="seed"):
        resolve_run(path, seed=99, lr=1.0e-5, temperature=0.05)
    with pytest.raises(TrainingConfigError, match="lr"):
        resolve_run(path, seed=11, lr=3.0e-5, temperature=0.05)
    with pytest.raises(TrainingConfigError, match="temperature"):
        resolve_run(path, seed=11, lr=1.0e-5, temperature=0.07)


def test_cli_overrides_are_recorded_in_config_and_receipt(tmp_path):
    path = _setup(tmp_path)
    run, record = resolve_run(
        path, seed=22, lr=1.0e-5, temperature=0.02, output_dir=str(tmp_path / "out")
    )
    assert (run.seed, run.lr, run.temperature) == (22, 1.0e-5, 0.02)
    assert run.output_dir == str(tmp_path / "out")
    assert record["cli_overrides"] == {
        "seed": 22,
        "lr": 1.0e-5,
        "temperature": 0.02,
        "output_dir": str(tmp_path / "out"),
    }
    assert record["resolved"]["config"]["output_dir"] == "/kaggle/working/p1_bge_m3_dpr"

    with MetricsLogger(tmp_path / "out") as logger:
        logger.log_config(record)
        receipt = logger.write_receipt({"config": path}, seed=run.seed, extra={"config": record})
    saved = json.loads((tmp_path / "out" / "config.json").read_text(encoding="utf-8"))
    assert saved["cli_overrides"]["seed"] == 22
    assert receipt["extra"]["config"]["resolved_sha256"] == record["resolved_sha256"]


def test_output_dir_defaults_to_yaml_and_is_not_listed_as_override(tmp_path):
    run, record = resolve_run(_setup(tmp_path), seed=11, lr=1.0e-5, temperature=0.05)
    assert run.output_dir == "/kaggle/working/p1_bge_m3_dpr"
    assert "output_dir" not in record["cli_overrides"]


def test_loaded_config_is_frozen(tmp_path):
    config, _ = load_config(_setup(tmp_path))
    with pytest.raises(Exception, match="frozen"):
        config.train.max_epochs = 10


def test_data_root_override_is_applied_and_recorded(tmp_path):
    run, record = resolve_run(
        _setup(tmp_path), seed=11, lr=1.0e-5, temperature=0.05, data_root="/kaggle/input/x"
    )
    assert run.config.data.root == "/kaggle/input/x"
    assert record["cli_overrides"]["data_root"] == "/kaggle/input/x"
    assert record["resolved"]["config"]["data"]["root"] == "/kaggle/input/x"


def test_ablation_cell_differs_from_p1_only_in_dropped_negative_type(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    ablation, _ = load_config(_setup(tmp_path / "a", "p1_bge_m3_no_ntemp"))
    proposed, _ = load_config(_setup(tmp_path / "b", "p1_bge_m3_proposed"))
    assert ablation.data.drop_negative_types == ["N_TEMP"]
    assert proposed.data.drop_negative_types == []
    ignored = {"output_dir": True, "data": {"drop_negative_types": True}}
    assert ablation.model_dump(exclude=ignored) == proposed.model_dump(exclude=ignored)


@pytest.mark.parametrize("value", [["N_TYPO"], ["N_TEMP", "N_TEMP"], "N_TEMP"])
def test_invalid_dropped_negative_types_are_rejected(tmp_path, value):
    path = _setup(tmp_path, base_changes={"data": {"drop_negative_types": value}})
    with pytest.raises(TrainingConfigError):
        load_config(path)


@pytest.mark.parametrize("value", ["", "abc", "E" * 64, "0" * 63])
def test_malformed_freeze_pin_is_rejected(tmp_path, value):
    path = _setup(tmp_path, base_changes={"data": {"freeze_sha256": value}})
    with pytest.raises(TrainingConfigError):
        load_config(path)


_UNCAPPED = {
    "max_epochs": None,
    "warmup_ratio": None,
    "warmup_steps": 5,
    "early_stopping_patience": 2,
}


def test_uncapped_epochs_need_patience_and_warmup_steps(tmp_path):
    config, _ = load_config(_setup(tmp_path, base_changes={"train": _UNCAPPED}))
    assert config.train.max_epochs is None and config.train.warmup_steps == 5


@pytest.mark.parametrize(
    "changes",
    [
        {"early_stopping_patience": None},  # không trần và không patience: không bao giờ dừng
        {"warmup_steps": None},
        {"warmup_ratio": 0.1},
    ],
)
def test_uncapped_epochs_reject_inconsistent_schedule(tmp_path, changes):
    with pytest.raises(TrainingConfigError):
        load_config(_setup(tmp_path, base_changes={"train": _UNCAPPED | changes}))


_CAPPED = {"max_epochs": 5, "warmup_ratio": 0.1, "warmup_steps": None}


def test_capped_epochs_use_warmup_ratio_only(tmp_path):
    config, _ = load_config(_setup(tmp_path, base_changes={"train": _CAPPED}))
    assert config.train.max_epochs == 5 and config.train.warmup_ratio == 0.1
    for changes in ({"warmup_steps": 5}, {"warmup_ratio": None}):
        with pytest.raises(TrainingConfigError):
            load_config(_setup(tmp_path, base_changes={"train": _CAPPED | changes}))


@pytest.mark.parametrize(
    "changes",
    [
        {"train": {"precision": "bf16"}},
        {"seeds": [1, 2, 3]},
        {"data": {"root": "/kaggle/input/other"}},
        {"data": {"article_positive_cap": 2}},
    ],
)
def test_shared_settings_are_locked_against_cell_override(tmp_path, changes):
    with pytest.raises(TrainingConfigError, match="khóa|không có trong"):
        load_config(_setup(tmp_path, cell_changes=changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"train": {"batch_queries": 32}},
        {"train": {"early_stopping_patience": 5}},
        {"eval": {"batch_tokens": 8192}},
        {"search": {"temperature": [0.02, 0.05, 0.1]}},
    ],
)
def test_family_hyperparameters_may_be_set_per_cell(tmp_path, changes):
    # 18/11/2026: mỗi họ mô hình tinh chỉnh theo đúng họ; công bằng là cùng dữ liệu, khóa chọn và ngân sách.
    load_config(_setup(tmp_path, cell_changes=changes))


def test_cell_grid_must_keep_trial_budget(tmp_path):
    with pytest.raises(TrainingConfigError, match="lượt thử"):
        load_config(_setup(tmp_path, cell_changes={"search": {"temperature": [0.05]}}))


def test_cell_may_set_eval_interval(tmp_path):
    # Ô giai đoạn 2 chỉ có khoảng 4 bước mỗi epoch nên được đặt nhịp đánh giá dev riêng.
    config, _ = load_config(_setup(tmp_path, cell_changes={"eval": {"every_steps": 4}}))
    assert config.eval.every_steps == 4


def test_cell_lr_grid_must_keep_trial_count(tmp_path):
    with pytest.raises(TrainingConfigError, match="cùng số giá trị"):
        load_config(_setup(tmp_path, cell_changes={"search": {"lr": [8.0e-5, 1.0e-4]}}))
    config, _ = load_config(_setup(tmp_path, cell_changes={"search": {"lr": [8.0e-5]}}))
    assert config.search.lr == [8.0e-5]


def test_repo_cells_only_override_allowed_keys_and_share_locked_values():
    cells = sorted(
        (Path(__file__).resolve().parents[1] / "configs/training/dense").glob("*_*.yaml")
    )
    # Ô devx cố ý đổi giao thức dev; test_devx_cell_differs_from_p1_only_in_dev_protocol ghim đúng khóa khác.
    cells = [
        path
        for path in cells
        if not path.stem.endswith(
            (
                "_devx",
                "_article",
                "_luna",
                "_luna_v2",
                "_luna_v3",
                "_luna_v4",
                "_luna_v4_lr5e6",
                "_luna_v4_sched",
                "_luna_v4_sched2e5",
                "_luna_v4_guard",
                "_real_mix",
                "_real_only",
                "_qsplit_real",
                "_qsplit_real_v3",
                "_qsplit_real_v3_sched",
                "_qsplit_mix13_v3",
                "_qsplit_mix",
                "_qsplit_s2_v3",
                "_qsplit_real_v3_rep1",
                "_qsplit_synoff_v3",
                "_qsplit_tb_v3",
                "_ance",
                "bge_m3_v2",  # corpus v2 r4: gói dữ liệu, lịch lr và khóa chọn checkpoint riêng (dev_b, dense thuần)
                "mmbert_v2",
                "bge_m3_v2_rr",  # 19/11: ô v2 lọc reranker, 2 epoch, eval 2 lần mỗi epoch
                "_v2_fix",  # 22/11: ô P1 và C1-mmBERT trên gói đã sửa (train_package_fix), lọc reranker tĩnh
                "_v2_fix_off33",  # 22/11: như _v2_fix, câu chính thức lặp 3,5 lần (33% câu train)
                "_v2_fixtv_off33",  # 22/11: như _v2_fix_off33, gói lọc hiệu lực và data.validity
                "_v2_r5_off33",  # 22/11: như _v2_fixtv_off33, corpus r5 (header có tên Điều)
                "_v2_r6_off33",  # 22/11: như _v2_r5_off33, corpus r6 (chia Điều theo ranh giới), không cache điểm
                "_v2_r7_off33",  # 22/11: như _v2_r6_off33, corpus r7 (bỏ văn bản dịch, VBHN, bản nạp trùng; cụm giữ ra)
                "_v2_r7ab_off33",  # 22/11: như _v2_r7_off33, positive_bag=article
                "_v2_r8ab_off40",  # 23/11: như _v2_r7ab_off33, corpus r8, không external, syn nhiều Điều
                "_v2_r9ab_5ep",
                "_v2_r9ab_10ep",
                "_v2_r9ab_10ep_off4",
                "_v2_r9ab_10ep_halve1",  # 24/11: như _v2_r9ab_10ep, lr_halve_patience 1
                "_v2_r9ab_from360",  # 24/11: như _v2_r9ab_10ep, lr_halve_patience 1, resume tua về best bước 360
                "_v2_r9b_10ep",  # 23/11: P1 trên gói multi3 (không câu một Điều của lô 2b), 4:6  # 23/11: như _v2_r9ab_10ep, official_train_repeat 4  # 23/11: như _v2_r9ab_5ep, trần 10 epoch  # 23/11: như _v2_r8ab_off40, corpus r9, thêm lô 2b, 5 epoch patience 4
            )
        )
    ]
    assert len(cells) >= 5
    loaded = [load_config(path)[0] for path in cells]
    for config in loaded:
        assert config.train == loaded[0].train
        assert (config.eval, config.seeds, config.search.temperature) == (
            loaded[0].eval,
            loaded[0].seeds,
            loaded[0].search.temperature,
        )
        assert config.data.freeze_sha256 == loaded[0].data.freeze_sha256


def test_time_budget_override_is_applied_recorded_and_validated(tmp_path):
    path = _setup(tmp_path)
    run, record = resolve_run(path, seed=11, lr=1.0e-5, temperature=0.05, time_budget_hours=3.5)
    assert run.config.train.time_budget_hours == 3.5
    assert record["cli_overrides"]["time_budget_hours"] == 3.5
    with pytest.raises(TrainingConfigError, match="time_budget_hours"):
        resolve_run(path, seed=11, lr=1.0e-5, temperature=0.05, time_budget_hours=0)


def test_extra_dev_selection_loads_when_pinned(tmp_path):
    changes = {
        "data": {"extra_dev": "dev_source_qa.jsonl", "extra_dev_sha256": "a" * 64},
        "eval": {"select_origin": "OFFICIAL_QA+SOURCE_QA"},
    }
    config, _ = load_config(_setup(tmp_path, "p1_bge_m3_proposed", cell_changes=changes))
    assert config.eval.select_origin == "OFFICIAL_QA+SOURCE_QA"
    assert config.data.extra_dev == "dev_source_qa.jsonl"


@pytest.mark.parametrize(
    "changes",
    [
        {"data": {"extra_dev": "dev_source_qa.jsonl"}},  # thiếu sha256
        {"data": {"extra_dev_sha256": "a" * 64}},  # thiếu đường dẫn
        {
            "eval": {"select_origin": "OFFICIAL_QA+SOURCE_QA"}
        },  # chọn theo SOURCE_QA mà không có dữ liệu
        {"data": {"extra_dev": "../eval/x.jsonl", "extra_dev_sha256": "a" * 64}},
        {"data": {"extra_dev": "eval/x.jsonl", "extra_dev_sha256": "a" * 64}},
    ],
)
def test_extra_dev_misconfiguration_is_rejected(tmp_path, changes):
    with pytest.raises(TrainingConfigError):
        load_config(_setup(tmp_path, "p1_bge_m3_proposed", cell_changes=changes))


def test_devx_cell_differs_from_p1_only_in_dev_protocol():
    devx, _ = load_config(CONFIG_DIR / "p1_bge_m3_proposed_devx.yaml")
    proposed, _ = load_config(CONFIG_DIR / "p1_bge_m3_proposed.yaml")
    ignored = {
        "output_dir": True,
        "data": {"extra_dev": True, "extra_dev_sha256": True},
        "eval": {"select_origin": True},
    }
    assert devx.model_dump(exclude=ignored) == proposed.model_dump(exclude=ignored)
    assert devx.eval.select_origin == "OFFICIAL_QA+SOURCE_QA" and devx.data.extra_dev
    assert proposed.eval.select_origin == "OFFICIAL_QA" and proposed.data.extra_dev is None


def test_article_cell_differs_from_p1_only_in_objective_and_selection():
    article, _ = load_config(CONFIG_DIR / "p1_bge_m3_article.yaml")
    proposed, _ = load_config(CONFIG_DIR / "p1_bge_m3_proposed.yaml")
    ignored = {
        "output_dir": True,
        "data": {"positive_level": True},
        "eval": {"select_level": True, "select_k": True},
    }
    assert article.model_dump(exclude=ignored) == proposed.model_dump(exclude=ignored)
    assert (article.data.positive_level, article.eval.select_level, article.eval.select_k) == (
        "article",
        "article",
        100,
    )
    assert (proposed.data.positive_level, proposed.eval.select_level, proposed.eval.select_k) == (
        "unit",
        "unit",
        10,
    )


def test_article_devx_cell_is_article_cell_plus_extra_dev():
    both, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_devx.yaml")
    article, _ = load_config(CONFIG_DIR / "p1_bge_m3_article.yaml")
    devx, _ = load_config(CONFIG_DIR / "p1_bge_m3_proposed_devx.yaml")
    ignored = {
        "output_dir": True,
        "data": {"extra_dev": True, "extra_dev_sha256": True},
        "eval": {"select_origin": True},
    }
    assert both.model_dump(exclude=ignored) == article.model_dump(exclude=ignored)
    assert (both.data.extra_dev, both.data.extra_dev_sha256) == (
        devx.data.extra_dev,
        devx.data.extra_dev_sha256,
    )
    assert both.eval.select_origin == "OFFICIAL_QA+SOURCE_QA"


def test_pairs_extra_must_be_pinned_and_come_with_extra_dev():
    base, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_devx.yaml")
    data = base.data.model_dump()
    with pytest.raises(ValueError, match="pairs_extra"):
        type(base.data)(**{**data, "pairs_extra": "pairs.jsonl"})
    with pytest.raises(ValueError, match="extra_dev"):
        type(base.data)(
            **{
                **data,
                "extra_dev": None,
                "extra_dev_sha256": None,
                "pairs_extra": "pairs.jsonl",
                "pairs_extra_sha256": "0" * 64,
            }
        )


def test_luna_cell_is_article_devx_cell_with_replaced_pairs():
    luna, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna.yaml")
    devx, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_devx.yaml")
    ignored = {"output_dir": True, "data": {"pairs_extra": True, "pairs_extra_sha256": True}}
    assert luna.model_dump(exclude=ignored) == devx.model_dump(exclude=ignored)
    assert luna.data.pairs_extra == "pairs_luna.jsonl"
    assert luna.data.pairs_extra_sha256 is not None
    assert len(luna.data.pairs_extra_sha256) == 64


def test_luna_v2_cell_differs_from_luna_only_in_sibling_selection():
    v2, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v2.yaml")
    luna, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna.yaml")
    ignored = {
        "output_dir": True,
        "data": {"article_sibling_order": True, "article_sibling_min_ratio": True},
    }
    assert v2.model_dump(exclude=ignored) == luna.model_dump(exclude=ignored)
    assert (v2.data.article_sibling_order, v2.data.article_sibling_min_ratio) == ("relevance", 0.5)
    assert (luna.data.article_sibling_order, luna.data.article_sibling_min_ratio) == (
        "unit_id",
        0.0,
    )
    with pytest.raises(ValueError, match="article_sibling_min_ratio"):
        type(luna.data)(**{**luna.data.model_dump(), "article_sibling_min_ratio": 0.5})


def test_luna_v3_cell_differs_from_luna_v2_only_in_pairs_and_selection_key():
    v3, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v3.yaml")
    v2, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v2.yaml")
    ignored = {
        "output_dir": True,
        "data": {"pairs_extra": True, "pairs_extra_sha256": True},
        "eval": {"select_origin": True},
    }
    assert v3.model_dump(exclude=ignored) == v2.model_dump(exclude=ignored)
    assert v3.data.pairs_extra == "pairs_luna_v2.jsonl"
    assert v3.data.pairs_extra_sha256 != v2.data.pairs_extra_sha256
    assert v3.eval.select_origin == "OFFICIAL_QA"
    assert v2.eval.select_origin == "OFFICIAL_QA+SOURCE_QA"


def test_luna_v4_cell_differs_from_luna_v3_only_in_pairs():
    v4, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v4.yaml")
    v3, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v3.yaml")
    ignored = {"output_dir": True, "data": {"pairs_extra": True, "pairs_extra_sha256": True}}
    assert v4.model_dump(exclude=ignored) == v3.model_dump(exclude=ignored)
    assert v4.data.pairs_extra == "pairs_luna_dense.jsonl"
    assert v4.data.pairs_extra_sha256 != v3.data.pairs_extra_sha256


def test_luna_v4_lr5e6_cell_differs_from_luna_v4_only_in_lr():
    lr5, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v4_lr5e6.yaml")
    v4, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v4.yaml")
    ignored = {
        "output_dir": True,
        "search": {"lr": True},
        "eval": {"select_guard_k": True, "select_guard_margin": True},
    }
    assert lr5.model_dump(exclude=ignored) == v4.model_dump(exclude=ignored)
    assert lr5.search.lr == [5.0e-6]
    assert v4.search.lr == [1.0e-5]


def test_luna_v4_sched_cells_differ_from_luna_v4_only_in_schedule_and_lr():
    v4, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v4.yaml")
    ignored = {
        "output_dir": True,
        "search": {"lr": True},
        "eval": {"select_guard_k": True, "select_guard_margin": True},
        "train": {"max_epochs": True, "warmup_ratio": True, "warmup_steps": True},
    }
    for name, lr in (("luna_v4_sched", 1.0e-5), ("luna_v4_sched2e5", 2.0e-5)):
        cell, _ = load_config(CONFIG_DIR / f"p1_bge_m3_article_{name}.yaml")
        assert cell.model_dump(exclude=ignored) == v4.model_dump(exclude=ignored)
        assert cell.search.lr == [lr]
        assert (cell.train.max_epochs, cell.train.warmup_ratio, cell.train.warmup_steps) == (
            4,
            0.1,
            None,
        )


def test_luna_v4_guard_cell_differs_from_luna_v4_only_in_guard():
    guard, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v4_guard.yaml")
    v4, _ = load_config(CONFIG_DIR / "p1_bge_m3_article_luna_v4.yaml")
    ignored = {"output_dir": True, "eval": {"select_guard_k": True}}
    assert guard.model_dump(exclude=ignored) == v4.model_dump(exclude=ignored)
    assert (guard.eval.select_guard_k, v4.eval.select_guard_k) == (10, None)


def test_ance_cells_change_only_selection_mining_and_schedule():
    """Bốn ô *_ance giữ dữ liệu ô v3 gốc, chỉ đổi khóa chọn, N_DENSE và nhịp eval/warmup, và giống nhau ngoài dữ liệu.

    synall_ance so với synoff_v3 và mixall_ance so với mix13_v3: cùng công thức, chỉ đổi file pairs (toàn bộ
    synthetic thay vì 4.818 câu).
    """
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    changed_data = {"dev_pipeline", "dev_pipeline_sha256", "mine_dense_keep"}
    changed_train = {"warmup_steps", "warmup_epochs", "early_stopping_min_delta"}
    changed_eval = {"every_steps", "evals_per_epoch", "select_metric"}
    loaded = {}
    for cell, base in (
        ("real_ance", "real_v3"),
        ("mix13_ance", "mix13_v3"),
        ("synoff_ance", "synoff_v3"),
        ("synall_ance", "synoff_v3"),
        ("mixall_ance", "mix13_v3"),
    ):
        new = load_config(root / f"p1_bge_m3_qsplit_{cell}.yaml")[0]
        old = load_config(root / f"p1_bge_m3_qsplit_{base}.yaml")[0]
        loaded[cell] = new
        assert new.model == old.model and new.search == old.search and new.seeds == old.seeds
        for part, allowed in (
            (
                "data",
                changed_data
                | (
                    {"pairs_extra", "pairs_extra_sha256"}
                    if cell in ("synall_ance", "mixall_ance")
                    else set()
                ),
            ),
            ("train", changed_train),
            ("eval", changed_eval),
        ):
            a, b = getattr(new, part).model_dump(), getattr(old, part).model_dump()
            assert {k for k in a if a[k] != b[k]} <= allowed, part
        assert new.eval.select_metric == "pipeline_recall@10" and new.data.mine_dense_keep == 4
        assert new.train.early_stopping_min_delta == 0.0
    first = loaded["real_ance"]
    for config in loaded.values():
        assert (config.train, config.eval) == (first.train, first.eval)
        a, b = config.data.model_dump(), first.data.model_dump()
        assert {k for k in a if a[k] != b[k]} <= {"pairs_extra", "pairs_extra_sha256"}


def test_v4_cells_change_only_external_label_fix():
    """Ô *_v4_ance giống hệt ô *_ance tương ứng, chỉ đổi file pairs sang bản vá nhãn EXTERNAL_QA v4."""
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    for cell in ("real", "mix13", "mixall"):
        new = load_config(root / f"p1_bge_m3_qsplit_{cell}_v4_ance.yaml")[0]
        old = load_config(root / f"p1_bge_m3_qsplit_{cell}_ance.yaml")[0]
        assert new.data.pairs_extra == f"train_pairs_qsplit_{cell}_v4.jsonl"
        assert new.data.pairs_extra_sha256 != old.data.pairs_extra_sha256
        ignored = {"data": {"pairs_extra", "pairs_extra_sha256"}, "output_dir": True}
        assert new.model_dump(exclude=ignored) == old.model_dump(exclude=ignored)


def test_mix13_v5_cell_changes_only_external_label_fix():
    """Ô mix13_v5_ance giống hệt mix13_ance, chỉ đổi file pairs sang bản vá nhãn EXTERNAL_QA v5."""
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    new = load_config(root / "p1_bge_m3_qsplit_mix13_v5_ance.yaml")[0]
    old = load_config(root / "p1_bge_m3_qsplit_mix13_ance.yaml")[0]
    assert new.data.pairs_extra == "train_pairs_qsplit_mix13_v5.jsonl"
    assert (
        new.data.pairs_extra_sha256
        == "658df8d4d3894b030ddafffc26f8a59951c538f7e182501b1036a33ca767e196"
    )
    assert new.data.pairs_extra_sha256 != old.data.pairs_extra_sha256
    assert new.output_dir.endswith("p1_bge_m3_qsplit_mix13_v5_ance")
    ignored = {"data": {"pairs_extra", "pairs_extra_sha256"}, "output_dir": True}
    assert new.model_dump(exclude=ignored) == old.model_dump(exclude=ignored)


def test_real_v5_cell_changes_only_external_label_fix():
    """Ô real_v5_ance giống hệt real_ance, chỉ đổi file pairs sang bản vá nhãn EXTERNAL_QA v5."""
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    new = load_config(root / "p1_bge_m3_qsplit_real_v5_ance.yaml")[0]
    old = load_config(root / "p1_bge_m3_qsplit_real_ance.yaml")[0]
    assert new.data.pairs_extra == "train_pairs_qsplit_real_v5.jsonl"
    assert (
        new.data.pairs_extra_sha256
        == "a87139c60df6e41c47c6dc48505143cc79b0f3fe7a8af29b8dfb059dfc4af772"
    )
    assert new.data.pairs_extra_sha256 != old.data.pairs_extra_sha256
    assert new.output_dir.endswith("p1_bge_m3_qsplit_real_v5_ance")
    ignored = {"data": {"pairs_extra", "pairs_extra_sha256"}, "output_dir": True}
    assert new.model_dump(exclude=ignored) == old.model_dump(exclude=ignored)


def test_mix4k3k_v5_cell_changes_only_curated_pairs():
    """Ô mix4k3k_v5_ance giống hệt mix13_v5_ance, chỉ đổi file pairs sang bản tinh lọc v5 mix4k3k."""
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    new = load_config(root / "p1_bge_m3_qsplit_mix4k3k_v5_ance.yaml")[0]
    old = load_config(root / "p1_bge_m3_qsplit_mix13_v5_ance.yaml")[0]
    assert new.data.pairs_extra == "train_pairs_qsplit_mix4k3k_v5.jsonl"
    assert (
        new.data.pairs_extra_sha256
        == "2262ff2f52e2888710e27674c27870c42748d51499a91b418ccf3196e0d095dd"
    )
    assert new.data.pairs_extra_sha256 != old.data.pairs_extra_sha256
    assert new.output_dir.endswith("p1_bge_m3_qsplit_mix4k3k_v5_ance")
    ignored = {"data": {"pairs_extra", "pairs_extra_sha256"}, "output_dir": True}
    assert new.model_dump(exclude=ignored) == old.model_dump(exclude=ignored)


def test_off_ance_is_real_ance_with_official_only_pairs():
    """Ô mốc off_ance giống hệt real_ance, chỉ đổi file pairs sang các dòng OFFICIAL_QA của real v3."""
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    new = load_config(root / "p1_bge_m3_qsplit_off_ance.yaml")[0]
    old = load_config(root / "p1_bge_m3_qsplit_real_ance.yaml")[0]
    assert new.data.pairs_extra == "train_pairs_qsplit_official_v3.jsonl"
    ignored = {"data": {"pairs_extra", "pairs_extra_sha256"}, "output_dir": True}
    assert new.model_dump(exclude=ignored) == old.model_dump(exclude=ignored)


def test_mmbert_ance_cells_mirror_bge_m3_cells():
    """Các ô mmBERT của lưới tỉ lệ synthetic (v3 và v5) chỉ khác ô BGE-M3 cùng tên ở backbone và lr.

    Dữ liệu, khóa chọn pipeline_recall@10, N_DENSE, nhịp eval, warmup và early stopping phải trùng để lưới 2 x 2
    (backbone x tỉ lệ synthetic) so được; backbone và lr lấy đúng như c1_mmbert_proposed.yaml.
    """
    mmbert, _ = load_config(CONFIG_DIR / "c1_mmbert_proposed.yaml")
    # snapshot_steps chỉ lưu thêm file, không đổi quá trình train nên không thuộc phần phải trùng.
    ignored = {"model": True, "search": True, "output_dir": True, "train": {"snapshot_steps"}}
    for cell in ("real", "mix13", "mixall", "real_v5", "mix13_v5", "mix4k3k_v5", "real_v51_adisj"):
        mm, _ = load_config(CONFIG_DIR / f"c1_mmbert_qsplit_{cell}_ance.yaml")
        bge, _ = load_config(CONFIG_DIR / f"p1_bge_m3_qsplit_{cell}_ance.yaml")
        assert mm.model == mmbert.model and mm.search == mmbert.search
        assert mm.model_dump(exclude=ignored) == bge.model_dump(exclude=ignored)
        assert mm.output_dir.endswith(f"c1_mmbert_qsplit_{cell}_ance")


def test_lr_plateau_needs_epoch_cap_and_fixed_warmup(tmp_path):
    ok = {"max_epochs": 4, "warmup_ratio": None, "warmup_steps": 16, "lr_plateau": True}
    config, _ = load_config(_setup(tmp_path, base_changes={"train": _CAPPED | ok}))
    assert config.train.lr_plateau and config.train.max_epochs == 4
    for changes in (
        {"max_epochs": None, "early_stopping_patience": 6},
        {"warmup_ratio": 0.1},
        {"warmup_steps": None},
    ):
        with pytest.raises(TrainingConfigError):
            load_config(_setup(tmp_path, base_changes={"train": _CAPPED | ok | changes}))


def test_lr_decay_cosine_needs_epoch_cap_and_no_plateau(tmp_path):
    ok = {"max_epochs": 2, "warmup_ratio": 0.05, "warmup_steps": None, "lr_decay": "cosine"}
    config, _ = load_config(_setup(tmp_path, base_changes={"train": _CAPPED | ok}))
    assert config.train.lr_decay == "cosine" and not config.train.lr_plateau
    for changes in (
        {"lr_plateau": True, "warmup_ratio": None, "warmup_steps": 16},
        {
            "max_epochs": None,
            "early_stopping_patience": 6,
            "warmup_ratio": None,
            "warmup_steps": 16,
        },
    ):
        with pytest.raises(TrainingConfigError):
            load_config(_setup(tmp_path, base_changes={"train": _CAPPED | ok | changes}))


def test_v2_family_cells_share_data_selection_and_budget():
    """18/11/2026: P1 và C1-mmBERT trên corpus v2 tinh chỉnh theo họ, nhưng cùng dữ liệu, khóa chọn và ngân sách."""
    root = Path(__file__).resolve().parents[1] / "configs/training/dense"
    bge, _ = load_config(root / "p1_bge_m3_v2.yaml")
    mmbert, _ = load_config(root / "c1_mmbert_v2.yaml")
    assert bge.data == mmbert.data
    assert bge.data.near_duplicates == "corpus/near_duplicates.jsonl"
    assert bge.eval == mmbert.eval and bge.eval.select_metric == "recall@10"
    assert bge.eval.select_level == "article" and bge.data.dev_pipeline is None
    for config in (bge, mmbert):
        assert len(config.search.lr) * len(config.search.temperature) == 3
    assert bge.train.time_budget_hours == mmbert.train.time_budget_hours
    assert bge.train.max_epochs == mmbert.train.max_epochs
    assert bge.train.lr_decay == mmbert.train.lr_decay == "cosine"
    assert bge.model.name != mmbert.model.name


_RR = {
    "mine_dense_keep": 4,
    "mine_rerank_model": "Yuanbao-Search/Yuanbao-Reranker-0.6B",
    "mine_rerank_revision": "0101299a7937a016848d8d55b092f6e31cfa312d",
}


def test_mine_rerank_valid_config_loads(tmp_path):
    config, _ = load_config(_setup(tmp_path, base_changes={"data": _RR}))
    assert config.data.mine_rerank_pool == 8 and config.data.mine_rerank_async is True


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"mine_rerank_revision": None}, "mine_rerank_revision"),
        ({"mine_rerank_pool": 3}, "mine_rerank_pool"),
        ({"mine_dense_keep": 0}, "mine_rerank_pool"),
        ({"mine_rerank_cache": "/abs/scores.jsonl"}, "tương đối"),
    ],
)
def test_mine_rerank_invalid_config_is_rejected(tmp_path, changes, message):
    with pytest.raises(TrainingConfigError, match=message):
        load_config(_setup(tmp_path, base_changes={"data": {**_RR, **changes}}))


def test_mine_rerank_cache_needs_model(tmp_path):
    with pytest.raises(TrainingConfigError, match="mine_rerank_cache cần mine_rerank_model"):
        load_config(_setup(tmp_path, base_changes={"data": {"mine_rerank_cache": "train/s.jsonl"}}))
