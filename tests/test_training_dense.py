"""Trainer dense trên CPU: GradCache, chọn checkpoint, early stopping, lưu last/best và resume.

Dùng ModernBERT tí hon dựng tại chỗ (cùng kiến trúc mmBERT, không tải mạng) và gói dữ liệu giả có
FREEZE.json, units, metadata, graph edges, pairs đúng hợp đồng train_pairs.
"""

import dataclasses
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest
import torch
import yaml

pytest.importorskip("sentence_transformers")

from labor_law_rag.training import dense
from labor_law_rag.training.config import DataSpec, resolve_run

DOCS = {"10/2012/QH13": "lao động", "58/2014/QH13": "bảo hiểm xã hội", "45/2019/QH14": "việc làm"}
WORDS = [
    "người",
    "lao",
    "động",
    "có",
    "quyền",
    "nghĩa",
    "vụ",
    "hợp",
    "đồng",
    "thỏa",
    "thuận",
    "tiền",
    "lương",
    "trợ",
    "cấp",
    "thôi",
    "việc",
    "thời",
    "giờ",
    "làm",
    "việc",
    "nghỉ",
    "ngơi",
    "bảo",
    "hiểm",
    "thất",
    "nghiệp",
    "đóng",
    "hưởng",
    "mức",
    "chế",
    "độ",
    "ốm",
    "đau",
    "thai",
    "sản",
]


def _body(seed: int, length: int) -> str:
    return " ".join(WORDS[(seed * 7 + i * 3) % len(WORDS)] for i in range(length))


def _units() -> tuple[list[dict], list[dict]]:
    units, metadata = [], []
    for d, (number, title) in enumerate(DOCS.items()):
        for article in range(1, 5):
            uid = f"u{d}{article}"
            header = f"[DOCUMENT] luật {title}\n[STRUCTURE] điều {article}"
            # Vài unit dài để buộc chia nhiều window ở max_seq_length 32.
            body = _body(d * 10 + article, 60 if article == 1 else 12)
            units.append(
                {
                    "unit_id": uid,
                    "context_header": header,
                    "retrieval_text": f"{header}\n[TEXT] {body}",
                    "text_raw": body,
                }
            )
            metadata.append(
                {
                    "row_id": len(metadata),
                    "unit_id": uid,
                    "source_entity_id": f"se-{uid}",
                    "document": {"number": number},
                    "structure": {"path": [f"ARTICLE:{article}"]},
                    "unit_type": "PROVISION_VERSION",
                }
            )
    return units, metadata


def _pairs(units: list[dict]) -> list[dict]:
    rows = []
    ids = [u["unit_id"] for u in units]
    for i in range(12):
        positive = ids[i % len(ids)]
        negative = ids[(i + 5) % len(ids)]
        split, origin = (
            ("train", "SYNTHETIC") if i < 8 else ("dev", ("OFFICIAL_QA", "SYNTHETIC")[i % 2])
        )
        rows.append(
            {
                "query_id": f"q{i}",
                "query": " ".join(units[i % len(units)]["text_raw"].split()[:6]),
                "query_time": None,
                "split": split,
                "family_id": f"f{i}",
                "origin": origin,
                "positives": [positive],
                "negatives": [{"unit_id": negative, "type": "N_LEX"}],
            }
        )
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


@pytest.fixture(scope="module")
def tiny_model_dir(tmp_path_factory) -> Path:
    from tokenizers import Tokenizer, models, pre_tokenizers, processors, trainers
    from transformers import ModernBertConfig, ModernBertModel, PreTrainedTokenizerFast

    out = tmp_path_factory.mktemp("tiny_modernbert")
    units, _ = _units()
    texts = [u["retrieval_text"] for u in units]
    specials = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]
    tokenizer = Tokenizer(models.WordLevel(unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.train_from_iterator(texts, trainers.WordLevelTrainer(special_tokens=specials))
    tokenizer.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 2), ("[SEP]", 3)]
    )
    fast = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        pad_token="[PAD]",
        unk_token="[UNK]",
        cls_token="[CLS]",
        sep_token="[SEP]",
        mask_token="[MASK]",
        model_input_names=["input_ids", "attention_mask"],
    )
    fast.save_pretrained(out)
    config = ModernBertConfig(
        vocab_size=fast.vocab_size,
        hidden_size=32,
        intermediate_size=48,
        num_hidden_layers=2,
        num_attention_heads=2,
        max_position_embeddings=64,
        local_attention=16,
        global_attn_every_n_layers=2,
        pad_token_id=0,
        cls_token_id=2,
        sep_token_id=3,
        bos_token_id=2,
        eos_token_id=3,
        mask_token_id=4,
    )
    torch.manual_seed(0)
    ModernBertModel(config).save_pretrained(out)
    return out


@pytest.fixture
def setup(tmp_path, monkeypatch, tiny_model_dir):
    """Gói dữ liệu giả + YAML base/ô; trả hàm dựng (run, record) với thay đổi tùy test."""
    from sentence_transformers import SentenceTransformer

    def load(spec, device, path=None):
        return SentenceTransformer(
            str(path or tiny_model_dir),
            device=device,
            model_kwargs={"attn_implementation": spec.attn_implementation},
        )

    monkeypatch.setattr(dense, "_load_model", load)
    root = tmp_path / "data"
    units, metadata = _units()
    files = {
        "corpus/units.jsonl": units,
        "corpus/metadata.jsonl": metadata,
        "corpus/edges.jsonl": [],
        "train/pairs.jsonl": _pairs(units),
    }
    for rel, rows in files.items():
        _write_jsonl(root / rel, rows)
    freeze = {
        "files": {
            rel: {"sha256": hashlib.sha256((root / rel).read_bytes()).hexdigest()} for rel in files
        }
    }
    (root / "FREEZE.json").write_text(json.dumps(freeze), "utf-8")
    freeze_sha = hashlib.sha256((root / "FREEZE.json").read_bytes()).hexdigest()
    base = {
        "model": {
            "name": "test/tiny",
            "revision": "0" * 40,
            "pooling": "mean",
            "max_seq_length": 32,
            "attn_implementation": "sdpa",
        },
        "data": {
            "root": str(root),
            "freeze": "FREEZE.json",
            "freeze_sha256": freeze_sha,
            "pairs": "train/pairs.jsonl",
            "units": "corpus/units.jsonl",
            "metadata": "corpus/metadata.jsonl",
            "graph_edges": "corpus/edges.jsonl",
            "drop_negative_types": [],
            "extra_dev": None,
            "extra_dev_sha256": None,
            "extra_dev_root": None,
        },
        "train": {
            "batch_queries": 4,
            "gradcache_mini_batch_tokens": None,
            "gradient_checkpointing": False,
            "warmup_ratio": 0.1,
            "warmup_steps": None,
            "weight_decay": 0.01,
            "max_grad_norm": 1.0,
            "max_epochs": 3,
            "early_stopping_patience": None,
            "early_stopping_min_delta": 0.0,
            "time_budget_hours": None,
            "precision": "fp32",
        },
        "search": {"lr": [1.0e-3, 5.0e-4], "temperature": [0.05]},
        "eval": {
            "every_steps": 2,
            "batch_tokens": 64,
            "select_metric": "recall@10",
            "select_origin": "OFFICIAL_QA",
            "ks": [1, 10],
        },
        "seeds": [7],
        "output_dir": str(tmp_path / "out"),
    }

    def make(name="out", lr=1.0e-3, train=None, data_root=None, data=None, evaluation=None):
        config = json.loads(json.dumps(base))
        config["train"].update(train or {})
        config["data"].update(data or {})
        config["eval"].update(evaluation or {})
        path = tmp_path / f"cell_{name}.yaml"
        path.write_text(yaml.safe_dump(config, allow_unicode=True), "utf-8")
        return resolve_run(
            path,
            seed=7,
            lr=lr,
            temperature=0.05,
            output_dir=str(tmp_path / name),
            data_root=data_root,
        )

    return make


def _model_and_batch(run, max_steps_queries=4):
    model = dense._load_model(run.config.model, "cpu")
    dense.prepare_model(model, run)
    model.train()
    paths = dense.verified_inputs(run)
    units = dense._read_jsonl(paths["units"])
    view = dense.build_view(
        units, dense._read_jsonl(paths["metadata"]), dense._read_jsonl(paths["graph_edges"])
    )
    queries = dense.parse_queries(dense._read_jsonl(paths["pairs"]), set(view.units))
    corpus = dense.build_corpus(units, model.tokenizer, run.config.model.max_seq_length)
    lengths = {q.query_id: dense._token_count(model.tokenizer, q.text) for q in queries}
    train_rows = [q for q in queries if q.split == "train"][:max_steps_queries]
    return model, dense.make_batch(train_rows, corpus, view, lengths), corpus


def _grads(model) -> list[torch.Tensor]:
    return [p.grad.clone() for p in model.parameters() if p.grad is not None]


def test_corpus_windows_follow_index_rule(setup):
    run, _ = setup()
    _, batch, corpus = _model_and_batch(run)
    assert max(corpus.window_lengths) <= 32
    assert any(len(w) > 1 for w in corpus.unit_windows)  # unit dài bị chia window
    assert batch.window_unit.max().item() == batch.num_units - 1


def test_gradcache_gradients_match_full_batch(setup):
    run, _ = setup()
    model, batch, _ = _model_and_batch(run)
    assert len(dense.token_chunks(batch.window_lengths, 40)) > 1
    full = dense.backward_batch(model, batch, 0.05, torch.device("cpu"), None, None, None)
    expected = _grads(model)
    model.zero_grad(set_to_none=True)
    cached = dense.backward_batch(model, batch, 0.05, torch.device("cpu"), None, None, 40)
    assert torch.allclose(full.loss, cached.loss, atol=1e-6)
    assert cached.stats["gc_chunks"] > full.stats["gc_chunks"] == 2
    assert cached.stats["pad_tokens"] >= cached.stats["real_tokens"] > 0
    assert {"time_encode_s", "time_reencode_s"} <= set(cached.stats)
    for a, b in zip(expected, _grads(model), strict=True):
        assert torch.allclose(a, b, atol=1e-5, rtol=1e-4)


def test_gradcache_split_over_helper_matches_single_device(setup):
    """train.parallel_devices: mini-batch chia cho bản sao, gradient cộng về model chính như một máy."""
    run, _ = setup()
    model, batch, _ = _model_and_batch(run)
    model.eval()  # tắt dropout: hai cách phải ra cùng gradient
    assert len(dense.token_chunks(batch.window_lengths, 40)) > 1
    single = dense.backward_batch(model, batch, 0.05, torch.device("cpu"), None, None, 40)
    expected = _grads(model)
    model.zero_grad(set_to_none=True)
    helpers = dense.make_encode_helpers(model, ["cpu"], trainable=True)
    with torch.no_grad():  # bản sao lệch trọng số: sync_helpers phải chép lại trước khi encode
        next(helpers[0][0].parameters()).add_(1.0)
    split = dense.backward_batch(
        model, batch, 0.05, torch.device("cpu"), None, None, 40, "mean", helpers
    )
    assert torch.allclose(single.loss, split.loss, atol=1e-6)
    for a, b in zip(expected, _grads(model), strict=True):
        assert torch.allclose(a, b, atol=1e-5, rtol=1e-4)
    assert all(p.grad is None for p in helpers[0][0].parameters())


def test_loss_decreases_on_repeated_batch(setup):
    run, _ = setup()
    model, batch, _ = _model_and_batch(run)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    losses = []
    for _ in range(8):
        result = dense.backward_batch(model, batch, 0.05, torch.device("cpu"), None, None, 40)
        optimizer.step()
        optimizer.zero_grad(set_to_none=True)
        losses.append(result.loss.item())
    assert losses[-1] < losses[0]


def test_token_chunks_respect_budget():
    lengths = [5, 30, 7, 12, 30, 3]
    chunks = dense.token_chunks(lengths, 32)
    assert sorted(i for c in chunks for i in c) == list(range(len(lengths)))
    for chunk in chunks:
        assert len(chunk) == 1 or max(lengths[i] for i in chunk) * len(chunk) <= 32


def _rows(out: Path) -> list[dict]:
    return [json.loads(line) for line in (out / "metrics.jsonl").read_text("utf-8").splitlines()]


def test_full_run_saves_best_last_receipt_and_selected(setup, tmp_path):
    run, record = setup()
    state = dense.train(run, record, device="cpu")
    out = tmp_path / "out"
    assert state["status"] == "COMPLETED"
    assert state["step"] == 6  # 3 epoch x ceil(8 / 4)
    assert [h["step"] for h in state["dev_history"]] == [0, 2, 4, 6]
    for rel in ("best", "last/model", "last/trainer_state.json"):
        assert (out / rel).exists()
    assert not (out / "last/optimizer.pt").exists()  # lượt đã kết thúc không resume được nữa
    saved = json.loads((out / "last/trainer_state.json").read_text("utf-8"))
    assert saved["status"] == "COMPLETED"
    assert (
        saved["sessions"][-1]["status"] == "COMPLETED" and saved["sessions"][-1]["ended_step"] == 6
    )
    assert saved["hyper"]["lr_peak"] == 1.0e-3 and saved["hyper"]["total_steps"] == 6
    selected = [r for r in _rows(out) if r["name"] == "selected"]
    assert len(selected) == 1 and selected[0]["step"] == state["best"]["step"]
    origins = {r.get("origin") for r in _rows(out) if r["split"] == "dev" and r["name"] == "mrr"}
    assert origins == {"OFFICIAL_QA", "SYNTHETIC"}
    receipt = json.loads((out / "receipt.json").read_text("utf-8"))
    assert receipt["extra"]["status"] == "COMPLETED"
    assert set(receipt["inputs_sha256"]) == {"freeze", "pairs", "units", "metadata", "graph_edges"}


def test_uncapped_epochs_run_until_early_stopping_with_constant_lr(setup):
    train = {
        "max_epochs": None,
        "warmup_ratio": None,
        "warmup_steps": 2,
        "early_stopping_patience": 1,
    }
    run, record = setup(train=train)
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "EARLY_STOPPED" and state["evals_since_improvement"] == 1
    saved = json.loads(Path(run.output_dir, "last/trainer_state.json").read_text("utf-8"))
    assert saved["hyper"]["total_steps"] is None and saved["hyper"]["warmup_steps"] == 2
    assert saved["hyper"]["lr_current"] == saved["hyper"]["lr_peak"]  # không decay sau warmup


def test_significant_gain_uses_reference_and_threshold():
    ref = [0.5, 0.40, 0.60]
    assert dense.significant_gain([0.5, 0.41, 0.60, -9], ref, 0.005)
    assert not dense.significant_gain([0.5, 0.402, 0.60, -9], ref, 0.005)  # tăng quá nhỏ
    assert not dense.significant_gain([0.5, 0.40, 0.60, -9], ref, 0.0)  # bằng nhau
    assert not dense.significant_gain(
        [0.45, 0.90, 0.99, -9], ref, 0.0
    )  # recall chính tụt: không hơn
    assert dense.significant_gain([0.5, 0.401, 0.60, -9], ref, 0.0)  # min_delta 0 = mọi tăng


def test_full_run_with_parallel_device_completes_and_reuses_replica_for_eval(setup, tmp_path):
    """Nối dây train.parallel_devices trong vòng train: chạy hết lịch, chấm dev đủ lần, encode eval dùng bản sao."""
    run, record = setup(train={"parallel_devices": ["cpu"]})
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED" and state["step"] == 6
    assert [h["step"] for h in state["dev_history"]] == [0, 2, 4, 6]
    with pytest.raises(dense.DenseTrainingError, match="encode_devices"):
        dense.train(
            *setup(
                name="bad",
                train={"parallel_devices": ["cpu"]},
                evaluation={"encode_devices": ["cuda:3"]},
            ),
            device="cpu",
        )


def test_min_delta_makes_small_gains_count_toward_patience(setup):
    train = {"early_stopping_patience": 1, "max_epochs": 50, "early_stopping_min_delta": 10.0}
    state = dense.train(*setup(train=train), device="cpu")
    assert state["status"] == "EARLY_STOPPED" and len(state["dev_history"]) == 2
    assert state["plateau_ref"] is not None


def test_early_stopping_stops_after_patience(setup):
    run, record = setup(train={"early_stopping_patience": 1, "max_epochs": 50})
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "EARLY_STOPPED"
    assert state["evals_since_improvement"] == 1
    assert state["step"] < 50 * 2


def test_article_level_training_runs_end_to_end_and_selects_on_article_metric(setup):
    run, record = setup(
        data={"positive_level": "article", "article_positive_cap": 4},
        evaluation={"select_level": "article", "select_k": 10},
        train={"max_epochs": 2},
    )
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    official = state["best"]["metrics"]["OFFICIAL_QA"]
    assert "article_recall@10" in official and "article_mrr" in official
    assert state["best"]["key"][0] == official["article_recall@10"]


def test_article_bag_training_runs_and_groups_positives_by_article(setup):
    """positive_bag=article (22/11/2026): trainer dùng bag theo từng Điều và train chạy hết."""
    run, record = setup(
        data={"positive_level": "article", "article_positive_cap": 4, "positive_bag": "article"},
        evaluation={"select_level": "article", "select_k": 10},
        train={"max_epochs": 2},
    )
    assert dense.positive_pooling_of(run.config.data) == "article"
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"


def _train_losses(out: Path) -> list[tuple[int, float]]:
    return [
        (r["step"], r["value"])
        for r in _rows(out)
        if r["split"] == "train" and r["name"] == "loss" and "origin" not in r
    ]


def _params(path: Path) -> list[torch.Tensor]:
    from sentence_transformers import SentenceTransformer

    return [p.detach().clone() for p in SentenceTransformer(str(path)).parameters()]


def test_resume_into_new_dir_matches_uninterrupted_run(setup, tmp_path):
    run, record = setup("full")
    full = dense.train(run, record, device="cpu")

    run, record = setup("part")
    part = dense.train(run, record, device="cpu", max_steps=3)
    assert part["status"] == "MAX_STEPS"
    run, record = setup("resumed")
    resumed = dense.train(run, record, device="cpu", resume_from=tmp_path / "part")

    assert resumed["status"] == "COMPLETED"
    assert resumed["best"]["step"] == full["best"]["step"]
    assert _train_losses(tmp_path / "resumed") == pytest.approx(_train_losses(tmp_path / "full"))
    for a, b in zip(
        _params(tmp_path / "full/last/model"), _params(tmp_path / "resumed/last/model"), strict=True
    ):
        assert torch.allclose(a, b, atol=1e-6)
    receipt = json.loads((tmp_path / "resumed/receipt.json").read_text("utf-8"))
    assert [s["started_step"] for s in receipt["extra"]["sessions"]] == [0, 3]
    assert [r["step"] for r in receipt["dev_curve"] if r["name"] == "mrr"].count(0) == 2


def test_time_budget_pauses_then_resumes_in_same_dir(setup, tmp_path):
    run, record = setup("budget", train={"time_budget_hours": 1e-9})
    paused = dense.train(run, record, device="cpu")
    assert paused["status"] == "PAUSED" and paused["step"] == 0
    run, record = setup("budget")  # phiên sau đổi ngân sách vẫn được resume
    done = dense.train(run, record, device="cpu", resume_from=tmp_path / "budget")
    assert done["status"] == "COMPLETED" and done["step"] == 6


def test_resume_refuses_changed_hyperparameters(setup, tmp_path):
    run, record = setup("part")
    dense.train(run, record, device="cpu", max_steps=1)
    run, record = setup("other", lr=5.0e-4)
    with pytest.raises(dense.DenseTrainingError, match="config khác"):
        dense.train(run, record, device="cpu", resume_from=tmp_path / "part")


def test_resume_refuses_finished_run(setup, tmp_path):
    run, record = setup("done")
    dense.train(run, record, device="cpu")
    run, record = setup("again")
    with pytest.raises(dense.DenseTrainingError, match="đã kết thúc"):
        dense.train(run, record, device="cpu", resume_from=tmp_path / "done")


def test_refuses_input_changed_after_freeze(setup, tmp_path):
    run, record = setup()
    pairs = tmp_path / "data/train/pairs.jsonl"
    pairs.write_text(pairs.read_text("utf-8") + "\n", "utf-8")
    with pytest.raises(dense.DenseTrainingError, match="lệch sha256"):
        dense.train(run, record, device="cpu")


def test_refuses_non_empty_output_without_resume(setup, tmp_path):
    run, record = setup()
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "x").write_text("x", "utf-8")
    with pytest.raises(dense.DenseTrainingError, match="đã có dữ liệu"):
        dense.train(run, record, device="cpu")


def test_fp16_requires_gpu(setup):
    run, record = setup(train={"precision": "fp16"})
    with pytest.raises(dense.DenseTrainingError, match="chỉ chạy trên GPU"):
        dense.train(run, record, device="cpu")


def test_resume_accepts_data_mounted_elsewhere(setup, tmp_path):
    """Đường dẫn mount đổi giữa hai phiên Kaggle; dữ liệu vẫn được kiểm bằng sha256."""
    import shutil

    run, record = setup("part")
    dense.train(run, record, device="cpu", max_steps=2)
    moved = tmp_path / "mounted_elsewhere"
    shutil.copytree(tmp_path / "data", moved)
    run, record = setup("resumed", data_root=str(moved))
    assert record["cli_overrides"]["data_root"] == str(moved)
    state = dense.train(run, record, device="cpu", resume_from=tmp_path / "part")
    assert state["status"] == "COMPLETED"


def test_refuses_token_budget_below_max_seq_length(setup):
    run, record = setup(train={"gradcache_mini_batch_tokens": 16})
    with pytest.raises(dense.DenseTrainingError, match="nhỏ hơn max_seq_length"):
        dense.train(run, record, device="cpu")


def _step_fixture(grad_value: float, warmup: int = 2):
    from transformers import get_linear_schedule_with_warmup

    param = torch.nn.Parameter(torch.ones(3))
    optimizer = torch.optim.AdamW([param], lr=0.1)
    scheduler = get_linear_schedule_with_warmup(optimizer, warmup, 10)
    scaler = torch.amp.GradScaler("cpu", init_scale=8.0)
    # Gradient tạo qua scaler.scale(loss) như lúc train (GradScaler khởi tạo hệ số ở đây).
    scaler.scale((param * grad_value).sum()).backward()
    return param, optimizer, scheduler, scaler


def test_skipped_amp_step_does_not_advance_lr_schedule():
    param, optimizer, scheduler, scaler = _step_fixture(float("inf"))
    _, skipped = dense.optimizer_step([param], optimizer, scheduler, scaler, 1.0)
    assert skipped is True
    assert scheduler.last_epoch == 0 and scaler.get_scale() == 4.0
    assert torch.equal(param.detach(), torch.ones(3)) and param.grad is None


def test_amp_step_that_runs_advances_lr_schedule():
    param, optimizer, scheduler, scaler = _step_fixture(0.5, warmup=0)  # lr > 0 ngay bước đầu
    grad_norm, skipped = dense.optimizer_step([param], optimizer, scheduler, scaler, 1.0)
    assert skipped is False and scheduler.last_epoch == 1
    assert grad_norm == pytest.approx((3 * 0.5**2) ** 0.5)  # gradient đã unscale
    assert not torch.equal(param.detach(), torch.ones(3))


@pytest.mark.parametrize("which", ["best", "last"])
def test_checkpoint_save_keeps_training_mode(tmp_path, tiny_model_dir, which):
    # SentenceTransformer.save sinh model card bằng encode(), mà encode() gọi eval(): checkpointing
    # (chỉ chạy khi training) và dropout sẽ tắt cho phần còn lại của lượt train.
    from sentence_transformers import SentenceTransformer
    from transformers import get_linear_schedule_with_warmup

    model = SentenceTransformer(str(tiny_model_dir), device="cpu")
    model.gradient_checkpointing_enable({"use_reentrant": False})
    model.train()
    if which == "best":
        dense.save_best(tmp_path, model)
    else:
        optimizer = torch.optim.AdamW(model.parameters(), lr=0.1)
        scheduler = get_linear_schedule_with_warmup(optimizer, 1, 2)
        dense.save_last(tmp_path, model, optimizer, scheduler, None, {"step": 0})
    assert (tmp_path / which).is_dir()
    assert all(module.training for module in model.modules())


class _NotOnCpu:
    """Đóng vai tensor trạng thái RNG mà `torch.load(map_location="cuda")` đã chuyển sang GPU:
    chỉ trả tensor CPU thật qua `.cpu()`."""

    def __init__(self, tensor: torch.Tensor):
        self._tensor = tensor

    def cpu(self) -> torch.Tensor:
        return self._tensor


def test_rng_state_restores_after_load_moved_it_off_cpu():
    # Kernel tlcn-smoke-c1-mmbert-dpr-r2 v1 (03/11): resume trên GPU dừng với
    # "TypeError: RNG state must be a torch.ByteTensor" vì generator chỉ nhận ByteTensor trên CPU.
    state = dense._rng_state()
    expected = torch.rand(4)
    moved = state | {
        "torch": _NotOnCpu(state["torch"]),
        "cuda": [_NotOnCpu(s) for s in state["cuda"]],
    }
    dense._set_rng_state(moved)
    assert torch.equal(torch.rand(4), expected)


@pytest.mark.skipif(not torch.cuda.is_available(), reason="cần GPU")
def test_rng_state_roundtrip_through_cuda_map_location(tmp_path):
    torch.save({"rng": dense._rng_state()}, tmp_path / "optimizer.pt")
    expected = (torch.rand(4), torch.rand(4, device="cuda"))
    loaded = torch.load(tmp_path / "optimizer.pt", map_location="cuda", weights_only=False)
    dense._set_rng_state(loaded["rng"])
    assert torch.equal(torch.rand(4), expected[0])
    assert torch.equal(torch.rand(4, device="cuda"), expected[1])


# ---------------------------------------------------------------------------------------------
# Dọn checkpoint và resume sau lần lưu bị ngắt


def test_early_stopped_run_drops_optimizer_state(setup, tmp_path):
    run, record = setup(train={"early_stopping_patience": 1, "max_epochs": 50})
    assert dense.train(run, record, device="cpu")["status"] == "EARLY_STOPPED"
    assert not (tmp_path / "out/last/optimizer.pt").exists()
    assert (tmp_path / "out/last/model").is_dir() and (tmp_path / "out/best").is_dir()


@pytest.mark.parametrize("budget", [None, 1e-9])
def test_unfinished_run_keeps_optimizer_state(setup, tmp_path, budget):
    # MAX_STEPS (smoke) và PAUSED (hết giờ phiên) còn resume được nên phải giữ trạng thái optimizer.
    if budget is None:
        run, record = setup()
        state = dense.train(run, record, device="cpu", max_steps=3)
        assert state["status"] == "MAX_STEPS"
    else:
        run, record = setup(train={"time_budget_hours": budget})
        assert dense.train(run, record, device="cpu")["status"] == "PAUSED"
    assert (tmp_path / "out/last/optimizer.pt").exists()


def test_resume_reads_last_old_when_interrupted_between_renames(setup, tmp_path):
    run, record = setup("part")
    dense.train(run, record, device="cpu", max_steps=3)
    part = tmp_path / "part"
    (part / "last").rename(part / "last.old")  # phiên bị ngắt giữa hai lệnh rename của _replace_dir
    (part / "best").rename(part / "best.old")
    assert dense.checkpoint_dir(part, "last") == part / "last.old"

    run, record = setup("resumed")
    done = dense.train(run, record, device="cpu", resume_from=part)
    assert done["status"] == "COMPLETED" and done["step"] == 6
    assert (tmp_path / "resumed/best").is_dir()

    run, record = setup("same")  # resume ngay trong thư mục có last.old
    dense.train(run, record, device="cpu", max_steps=3)
    same = tmp_path / "same"
    (same / "last").rename(same / "last.old")
    done = dense.train(run, record, device="cpu", resume_from=same)
    assert done["status"] == "COMPLETED"
    assert (same / "last").is_dir() and not (same / "last.old").exists()


def test_resume_without_last_is_refused(setup, tmp_path):
    (tmp_path / "empty").mkdir()
    run, record = setup("resumed")
    with pytest.raises(dense.DenseTrainingError, match="không có last/"):
        dense.train(run, record, device="cpu", resume_from=tmp_path / "empty")


def test_sweep_leftovers_keeps_only_copy_and_drops_stale(tmp_path):
    for name in ("last.tmp", "best.tmp", "best", "best.old", "last.old"):
        (tmp_path / name).mkdir()
    dense.sweep_leftovers(tmp_path)
    # last.old là bản duy nhất (không có last/); best.old thừa vì best/ đã có.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["best", "last.old"]


def test_resume_cleans_stale_partial_save(setup, tmp_path):
    run, record = setup("budget", train={"time_budget_hours": 1e-9})
    dense.train(run, record, device="cpu")
    stale = tmp_path / "budget/last.tmp"
    stale.mkdir()
    (stale / "half_written").write_text("x", "utf-8")
    run, record = setup("budget")
    dense.train(run, record, device="cpu", resume_from=tmp_path / "budget")
    assert not stale.exists()


# ---------------------------------------------------------------------------------------------
# Ablation: bỏ một loại negative khỏi dữ liệu train


def _query(qid: str, types: list[str]) -> dense.Query:
    negatives = tuple({"unit_id": f"n{i}", "type": t} for i, t in enumerate(types))
    return dense.Query(qid, "câu hỏi", "train", "SYNTHETIC", ("p",), negatives)


def test_drop_negatives_removes_only_requested_types():
    queries = [_query("a", ["N_LEX", "N_TEMP", "N_STRUCT"]), _query("b", ["N_TEMP"])]
    kept, removed = dense.drop_negatives(queries, ["N_TEMP"])
    assert [[n["type"] for n in q.negatives] for q in kept] == [["N_LEX", "N_STRUCT"], []]
    assert removed == {"N_TEMP": 2}
    assert [q.negatives for q in queries] != [q.negatives for q in kept]  # đầu vào giữ nguyên


def test_drop_negatives_without_types_is_identity():
    queries = [_query("a", ["N_LEX", "N_TEMP"])]
    kept, removed = dense.drop_negatives(queries, [])
    assert kept is queries and removed == {}


def test_run_without_a_negative_type_trains_and_records_what_was_dropped(setup, tmp_path):
    run, record = setup(data={"drop_negative_types": ["N_LEX"]})
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    receipt = json.loads((tmp_path / "out/receipt.json").read_text("utf-8"))
    assert receipt["extra"]["dropped_negatives"] == {"N_LEX": 12}
    counts = [r["value"] for r in _rows(tmp_path / "out") if r["name"] == "neg_count/N_LEX"]
    assert counts and set(counts) == {0.0}  # không còn hard negative N_LEX trong batch


def test_resume_refuses_changed_negative_filter(setup, tmp_path):
    run, record = setup("part")
    dense.train(run, record, device="cpu", max_steps=1)
    run, record = setup("other", data={"drop_negative_types": ["N_TEMP"]})
    with pytest.raises(dense.DenseTrainingError, match="config khác"):
        dense.train(run, record, device="cpu", resume_from=tmp_path / "part")


def test_resume_lr_override_is_saved_with_optimizer_and_keeps_resume_key(setup, tmp_path):
    settings = {
        "max_epochs": None,
        "warmup_ratio": None,
        "warmup_steps": 1,
        "early_stopping_patience": 6,
    }
    # Gói runtime đã khóa có ba trường dev phụ bắt buộc; fixture này không dùng dev phụ.
    data = {
        key: None
        for key in ("extra_dev", "extra_dev_sha256", "extra_dev_root")
        if key in DataSpec.model_fields
    }
    run, record = setup("lr_part", train=settings, data=data)
    before = dense.train(run, record, device="cpu", max_steps=2)
    run, record = setup("lr_resume", train=settings, data=data)
    after = dense.train(
        run,
        record,
        device="cpu",
        max_steps=3,
        resume_from=tmp_path / "lr_part",
        resume_lr=5e-6,
        halve_lr_after_two_evals=True,
    )
    assert after["resume_key"] == before["resume_key"]
    assert after["sessions"][-1]["started_step"] == 2
    assert after["hyper"]["lr_current"] == 5e-6
    assert after["lr_control"]["reductions"][0]["reason"] == "EXPLICIT_RESUME"
    saved = torch.load(tmp_path / "lr_resume/last/optimizer.pt", weights_only=False)
    assert saved["optimizer"]["param_groups"][0]["lr"] == 5e-6
    assert saved["scheduler"]["base_lrs"][0] == 5e-6
    receipt = json.loads((tmp_path / "lr_resume/resume_lr_receipt.json").read_text())
    assert receipt["status"] == "APPLIED"
    assert receipt["step"] == 2


def test_resume_lr_counter_continues_across_sessions(setup, tmp_path, monkeypatch):
    settings = {
        "max_epochs": None,
        "warmup_ratio": None,
        "warmup_steps": 1,
        "early_stopping_patience": 6,
    }
    data = {
        key: None
        for key in ("extra_dev", "extra_dev_sha256", "extra_dev_root")
        if key in DataSpec.model_fields
    }
    monkeypatch.setattr(
        dense,
        "evaluate_dev",
        lambda *args, **kwargs: {
            "OFFICIAL_QA": {"recall@10": 0.4, "mrr": 0.2},
            "SYNTHETIC": {"recall@10": 0.5},
        },
    )

    def prepare(name):
        return setup(name, train=settings, data=data, evaluation={"every_steps": 1})

    run, record = prepare("lr_first")
    dense.train(run, record, device="cpu", max_steps=1)
    run, record = prepare("lr_second")
    state = dense.train(
        run,
        record,
        device="cpu",
        max_steps=2,
        resume_from=tmp_path / "lr_first",
        resume_lr=5e-6,
        halve_lr_after_two_evals=True,
    )
    assert state["lr_control"]["bad_evals"] == 1
    run, record = prepare("lr_third")
    state = dense.train(run, record, device="cpu", max_steps=3, resume_from=tmp_path / "lr_second")
    assert state["lr_control"]["bad_evals"] == 0
    assert state["hyper"]["lr_current"] == 2.5e-6
    assert state["evals_since_improvement"] == 3


def test_lr_plateau_halves_from_first_session_with_epoch_cap(setup, tmp_path, monkeypatch):
    """lr_plateau: lr hằng sau warmup cố định, giảm một nửa sau hai lần dev không cải thiện, ngay từ lượt đầu."""
    settings = {
        "max_epochs": 3,
        "warmup_ratio": None,
        "warmup_steps": 1,
        "lr_plateau": True,
        "early_stopping_patience": 6,
    }
    data = {
        key: None
        for key in ("extra_dev", "extra_dev_sha256", "extra_dev_root")
        if key in DataSpec.model_fields
    }
    monkeypatch.setattr(
        dense,
        "evaluate_dev",
        lambda *args, **kwargs: {
            "OFFICIAL_QA": {"recall@10": 0.4, "mrr": 0.2},
            "SYNTHETIC": {"recall@10": 0.5},
        },
    )
    run, record = setup("plateau", train=settings, data=data, evaluation={"every_steps": 1})
    state = dense.train(run, record, device="cpu", max_steps=2)
    reductions = state["lr_control"]["reductions"]
    # Eval bước 0 đặt mốc; hai eval kế tiếp (bước 1 và 2) không cải thiện nên lr giảm ở bước 2.
    assert [r["step"] for r in reductions] == [2]
    assert reductions[0]["reason"] == "TWO_DEV_EVALS_WITHOUT_IMPROVEMENT"
    assert state["hyper"]["lr_current"] == reductions[0]["to"] == reductions[0]["from"] / 2


def test_snapshot_steps_save_model_at_registered_step_only(setup, tmp_path):
    """snapshot_steps: lưu model vào step-<bước>/ đúng bước đăng ký, không ảnh hưởng lịch hay best."""
    run, record = setup("snap", train={"snapshot_steps": [2]})
    dense.train(run, record, device="cpu", max_steps=3)
    out = tmp_path / "snap"
    assert (out / "step-2").is_dir()
    assert not (out / "step-1").exists() and not (out / "step-3").exists()
    assert not list(out.glob("step-*.tmp"))


# ---------------------------------------------------------------------------------------------
# Loader: ghim phiên bản dữ liệu và kiểm loại negative lúc nạp


def test_refuses_data_package_other_than_the_pinned_one(setup, tmp_path):
    run, record = setup()
    freeze = tmp_path / "data/FREEZE.json"
    freeze.write_text(freeze.read_text("utf-8") + " ", "utf-8")  # gói khác, vẫn tự nhất quán
    with pytest.raises(dense.DenseTrainingError, match="không phải bản dữ liệu đã ghim"):
        dense.train(run, record, device="cpu")


def test_unknown_negative_type_is_refused_at_load(setup, tmp_path):
    run, record = setup()
    pairs = tmp_path / "data/train/pairs.jsonl"
    rows = [json.loads(line) for line in pairs.read_text("utf-8").splitlines()]
    rows[-1]["negatives"][0]["type"] = "N_TYPO"
    _write_jsonl(pairs, rows)
    freeze = tmp_path / "data/FREEZE.json"  # cập nhật sha file để chỉ còn lỗi loại negative
    meta = json.loads(freeze.read_text("utf-8"))
    meta["files"]["train/pairs.jsonl"]["sha256"] = hashlib.sha256(pairs.read_bytes()).hexdigest()
    freeze.write_text(json.dumps(meta), "utf-8")
    run, record = setup(
        "again", data={"freeze_sha256": hashlib.sha256(freeze.read_bytes()).hexdigest()}
    )
    with pytest.raises(dense.DenseTrainingError, match="loại negative lạ ở q11: 'N_TYPO'"):
        dense.train(run, record, device="cpu")


def test_dev_line_summarizes_current_best_and_patience():
    metrics = {
        "OFFICIAL_QA": {"recall@10": 0.25, "mrr": 0.1},
        "SYNTHETIC": {"recall@10": 0.75},
    }
    best = {"step": 116, "metrics": {"OFFICIAL_QA": {"recall@10": 0.3}}}
    state = {"best": best, "evals_since_improvement": 2}
    line = dense.dev_line(174, 0.76, metrics, state, 6)
    assert "bước 174" in line
    assert "OFFICIAL recall@10 0.250 mrr 0.100" in line
    assert "best bước 116 (OFFICIAL recall@10 0.300)" in line
    assert line.endswith("chưa cải thiện 2/6")
    assert dense.dev_line(174, 0.76, metrics, state, None).endswith("2/-")


def test_dev_line_prints_article_metrics_for_official_and_source():
    group = {"recall@10": 0.2, "mrr": 0.1, "article_recall@10": 0.4, "article_recall@100": 0.9}
    metrics = {"OFFICIAL_QA": group, "SOURCE_QA": group, "SYNTHETIC": {"recall@10": 0.5}}
    state = {"best": {"step": 58, "key": [0.9], "metrics": metrics}, "evals_since_improvement": 0}
    line = dense.dev_line(58, 0.2, metrics, state, 6)
    assert "OFFICIAL cấp Điều recall@10 0.400 @100 0.900" in line
    assert "SOURCE cấp Điều recall@10 0.400 @100 0.900" in line


def test_selection_key_macro_averages_named_groups_and_keeps_default():
    metrics = {
        "OFFICIAL_QA": {"recall@10": 0.4, "mrr": 0.2},
        "SOURCE_QA": {"recall@10": 0.8, "mrr": 0.5},
        "SYNTHETIC": {"recall@10": 0.9},
    }
    assert dense.selection_key(metrics, 58) == [0.4, 0.2, 0.9, -58.0]
    macro = dense.selection_key(metrics, 58, "OFFICIAL_QA+SOURCE_QA")
    assert macro == pytest.approx([0.6, 0.2, 0.9, -58.0])  # MRR phá hòa vẫn của OFFICIAL


def test_article_ranking_dedupes_in_order_and_skips_appendix_units():
    article_of = {"u1": "A::article:1", "u2": "A::article:1", "u3": "B::article:2", "u4": None}
    assert dense.article_ranking(["u4", "u1", "u3", "u2"], article_of) == [
        "A::article:1",
        "B::article:2",
    ]


def test_selection_key_article_level_uses_article_metrics_only():
    metrics = {
        "OFFICIAL_QA": {
            "recall@10": 0.4,
            "mrr": 0.2,
            "article_recall@10": 0.55,
            "article_mrr": 0.3,
        },
        "SYNTHETIC": {"recall@10": 0.9, "article_recall@10": 0.95},
    }
    assert dense.selection_key(metrics, 58, "OFFICIAL_QA", "article") == [0.55, 0.3, 0.95, -58.0]
    assert dense.selection_key(metrics, 58) == [0.4, 0.2, 0.9, -58.0]  # mặc định vẫn cấp unit


def test_expand_article_positives_keeps_gold_caps_and_drops_colliding_negatives():
    def unit(uid, text):
        return {"unit_id": uid, "text_raw": text}

    def meta(uid, article):
        return {
            "unit_id": uid,
            "source_entity_id": f"se-{uid}",
            "document": {"number": "1/2020"},
            "structure": {"path": [f"ARTICLE:{article}"]},
            "unit_type": "PROVISION_VERSION",
        }

    units = [unit("a1", "một"), unit("a2", "hai"), unit("a3", "ba"), unit("b1", "bốn")]
    metadata = [meta("a1", 1), meta("a2", 1), meta("a3", 1), meta("b1", 2)]
    view = dense.build_view(units, metadata, [])
    negatives = (
        {"unit_id": "a3", "type": "N_LEX"},  # cùng Điều: thành positive nên bị bỏ
        {"unit_id": "b1", "type": "N_LEX"},
    )
    train = dense.Query("t", "q", "train", "OFFICIAL_QA", ("a2",), negatives)
    dev = dense.Query("d", "q", "dev", "OFFICIAL_QA", ("a2",), negatives)
    out, stats = dense.expand_article_positives([train, dev], view, cap=3)
    assert out[0].positives == ("a2", "a1", "a3")  # gốc trước, rồi theo unit_id
    assert [n["unit_id"] for n in out[0].negatives] == ["b1"]
    assert out[1] == dev  # dev không đổi
    assert stats["mean_positives_before"] == 1.0 and stats["mean_positives_after"] == 3.0
    capped, _ = dense.expand_article_positives([train], view, cap=2)
    assert capped[0].positives == ("a2", "a1")


def test_apply_article_exclusion_drops_negatives_and_rejects_positives():
    def meta(uid, article):
        return {
            "unit_id": uid,
            "source_entity_id": f"se-{uid}",
            "document": {"number": "1/2020"},
            "structure": {"path": [f"ARTICLE:{article}"]},
            "unit_type": "PROVISION_VERSION",
        }

    units = [{"unit_id": u, "text_raw": u} for u in ("a1", "b1", "c1")]
    view = dense.build_view(units, [meta("a1", 1), meta("b1", 2), meta("c1", 3)], [])
    excluded = frozenset({"1/2020::article:2"})
    negatives = ({"unit_id": "b1", "type": "N_LEX"}, {"unit_id": "c1", "type": "N_STRUCT"})
    train = dense.Query("t", "q", "train", "OFFICIAL_QA", ("a1",), negatives)
    dev = dense.Query("d", "q", "dev", "OFFICIAL_QA", ("b1",), negatives)
    out, removed = dense.apply_article_exclusion([train, dev], view, excluded)
    assert [n["unit_id"] for n in out[0].negatives] == ["c1"] and removed == 1
    assert out[1] == dev  # dev giữ nguyên dù chạm Điều bị loại
    bad = dense.Query("x", "q", "train", "OFFICIAL_QA", ("b1",), ())
    with pytest.raises(dense.DenseTrainingError, match="Điều bị loại"):
        dense.apply_article_exclusion([bad], view, excluded)


def test_expand_article_positives_drops_alnum_and_vbhn_equiv_negatives():
    base = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng."
    )
    sibling = (
        "Người lao động làm việc đủ mười hai tháng tại doanh nghiệp thì được nghỉ "
        "thêm ngày phép hằng năm theo quy định."
    )
    sibling_punct = (
        "Người lao động làm việc đủ mười hai tháng tại doanh nghiệp; thì được nghỉ "
        "thêm ngày phép hằng năm theo quy định!"
    )
    sibling_vbhn = (
        "Người lao động làm việc đủ mười hai tháng tại doanh nghiệp thì được nghỉ "
        "thêm ngày phép hằng năm theo quy"
    )
    other = "Thời giờ làm việc bình thường không quá tám giờ trong một ngày và bốn mươi tám giờ."

    def meta(uid, doc, article, title=""):
        return {
            "unit_id": uid,
            "source_entity_id": f"se-{uid}",
            "document": {"number": doc, "title": title},
            "structure": {"path": [f"ARTICLE:{article}"]},
            "unit_type": "PROVISION_VERSION",
        }

    units = [
        {"unit_id": "a1", "text_raw": base},
        {"unit_id": "a2", "text_raw": sibling},
        {"unit_id": "n_punct", "text_raw": sibling_punct},
        {"unit_id": "n_vbhn", "text_raw": sibling_vbhn},
        {"unit_id": "n_other", "text_raw": other},
    ]
    metadata = [
        meta("a1", "45/2019/QH14", 113, "Bộ luật Lao động"),
        meta("a2", "45/2019/QH14", 113, "Bộ luật Lao động"),
        meta("n_punct", "145/2020/NĐ-CP", 66, "Nghị định 145"),
        meta("n_vbhn", "5325/VBHN-BLĐTBXH", 10, "Văn bản hợp nhất"),
        meta("n_other", "45/2019/QH14", 105, "Bộ luật Lao động"),
    ]
    view = dense.build_view(units, metadata, [])
    q = dense.Query(
        "q_alnum",
        "nghỉ phép hằng năm",
        "train",
        "EXTERNAL_QA",
        ("a1",),
        (
            {"unit_id": "n_punct", "type": "N_LEX"},
            {"unit_id": "n_vbhn", "type": "N_LEX"},
            {"unit_id": "n_other", "type": "N_LEX"},
        ),
    )
    out, stats = dense.expand_article_positives([q], view, cap=4)
    assert out[0].positives == ("a1", "a2")
    assert [n["unit_id"] for n in out[0].negatives] == ["n_other"]
    assert stats["negatives_dropped"] == 2.0


def test_expand_article_positives_by_relevance_orders_and_filters_siblings():
    def unit(uid, text):
        return {"unit_id": uid, "text_raw": text}

    def meta(uid, article):
        return {
            "unit_id": uid,
            "source_entity_id": f"se-{uid}",
            "document": {"number": "1/2020"},
            "structure": {"path": [f"ARTICLE:{article}"]},
            "unit_type": "PROVISION_VERSION",
        }

    units = [
        unit("a1", "nghỉ phép năm có lương mười hai ngày"),  # unit gốc
        unit(
            "a2", "tiền lương làm thêm giờ ban đêm"
        ),  # thứ tự băm đứng trước a3 nhưng ít liên quan
        unit("a3", "nghỉ phép năm tăng theo thâm niên làm việc"),
        unit("a4", "quy định về an toàn vệ sinh"),  # không liên quan
        unit("b1", "bốn"),
    ]
    metadata = [meta(u, 2 if u == "b1" else 1) for u in ("a1", "a2", "a3", "a4", "b1")]
    view = dense.build_view(units, metadata, [])
    query = dense.Query(
        "t", "nghỉ phép năm có lương bao nhiêu ngày", "train", "SYNTHETIC", ("a1",), ()
    )
    by_hash, _ = dense.expand_article_positives([query], view, cap=3)
    assert by_hash[0].positives == ("a1", "a2", "a3")
    by_relevance, stats = dense.expand_article_positives([query], view, cap=3, order="relevance")
    assert by_relevance[0].positives == (
        "a1",
        "a3",
        "a2",
    )  # a3 liên quan hơn a2, a4 xếp cuối bị cap loại
    floored, stats = dense.expand_article_positives(
        [query], view, cap=4, order="relevance", min_ratio=0.3
    )
    assert floored[0].positives[:2] == ("a1", "a3")
    assert "a4" not in floored[0].positives and stats["siblings_below_ratio"] >= 1.0


def test_selection_key_depth_100_uses_deeper_article_recall():
    metrics = {
        "OFFICIAL_QA": {"article_recall@10": 0.3, "article_recall@100": 0.8, "article_mrr": 0.1}
    }
    assert dense.selection_key(metrics, 58, "OFFICIAL_QA", "article", 100)[:2] == [0.8, 0.1]


def _row(qid, split, origin):
    return {
        "query_id": qid,
        "query": "q",
        "split": split,
        "origin": origin,
        "positives": ["u1"],
        "negatives": [],
        "family_id": "f",
        "query_time": None,
    }


def test_source_qa_is_dev_only_and_ids_must_be_unique():
    assert dense.parse_queries([_row("a", "dev", "SOURCE_QA")], {"u1"})[0].origin == "SOURCE_QA"
    with pytest.raises(dense.DenseTrainingError, match="chỉ dùng làm dev"):
        dense.parse_queries([_row("a", "train", "SOURCE_QA")], {"u1"})
    with pytest.raises(dense.DenseTrainingError, match="trùng"):
        dense.parse_queries(
            [_row("a", "dev", "SOURCE_QA"), _row("a", "dev", "OFFICIAL_QA")], {"u1"}
        )


def test_run_with_extra_dev_logs_source_group_and_selects_by_macro(setup, tmp_path):
    root = tmp_path / "extra"
    gold = dense._read_jsonl(tmp_path / "data/corpus/units.jsonl")[0]["unit_id"]
    _write_jsonl(
        root / "dev_source_qa.jsonl",
        [_row("source-qa:1", "dev", "SOURCE_QA") | {"positives": [gold]}],
    )
    sha = hashlib.sha256((root / "dev_source_qa.jsonl").read_bytes()).hexdigest()
    run, record = setup(
        data={
            "extra_dev": "dev_source_qa.jsonl",
            "extra_dev_sha256": sha,
            "extra_dev_root": str(root),
        },
        evaluation={"select_origin": "OFFICIAL_QA+SOURCE_QA"},
    )
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    best = state["best"]
    recalls = [best["metrics"][o]["recall@10"] for o in ("OFFICIAL_QA", "SOURCE_QA")]
    assert best["key"][0] == pytest.approx(sum(recalls) / 2)
    receipt = json.loads((tmp_path / "out/receipt.json").read_text("utf-8"))
    assert receipt["extra"]["n_dev"]["SOURCE_QA"] == 1


def test_extra_dev_file_with_wrong_sha_is_refused(setup, tmp_path):
    root = tmp_path / "extra"
    _write_jsonl(root / "dev_source_qa.jsonl", [_row("source-qa:1", "dev", "SOURCE_QA")])
    run, _ = setup(
        data={
            "extra_dev": "dev_source_qa.jsonl",
            "extra_dev_sha256": "0" * 64,
            "extra_dev_root": str(root),
        }
    )
    with pytest.raises(dense.DenseTrainingError, match="lệch sha256"):
        dense.verified_inputs(run)


def test_pairs_extra_replaces_pairs_of_data_package(setup, tmp_path):
    root = tmp_path / "extra"
    _write_jsonl(root / "dev_source_qa.jsonl", [_row("source-qa:1", "dev", "SOURCE_QA")])
    _write_jsonl(root / "pairs_new.jsonl", [_row("synthetic:new", "train", "SYNTHETIC")])
    digest = {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ("dev_source_qa.jsonl", "pairs_new.jsonl")
    }
    run, _ = setup(
        data={
            "extra_dev": "dev_source_qa.jsonl",
            "extra_dev_sha256": digest["dev_source_qa.jsonl"],
            "extra_dev_root": str(root),
            "pairs_extra": "pairs_new.jsonl",
            "pairs_extra_sha256": digest["pairs_new.jsonl"],
        }
    )
    paths = dense.verified_inputs(run)
    assert paths["pairs"] == root / "pairs_new.jsonl"


def test_pairs_extra_with_wrong_sha_is_refused(setup, tmp_path):
    root = tmp_path / "extra"
    _write_jsonl(root / "dev_source_qa.jsonl", [_row("source-qa:1", "dev", "SOURCE_QA")])
    _write_jsonl(root / "pairs_new.jsonl", [_row("synthetic:new", "train", "SYNTHETIC")])
    sha = hashlib.sha256((root / "dev_source_qa.jsonl").read_bytes()).hexdigest()
    run, _ = setup(
        data={
            "extra_dev": "dev_source_qa.jsonl",
            "extra_dev_sha256": sha,
            "extra_dev_root": str(root),
            "pairs_extra": "pairs_new.jsonl",
            "pairs_extra_sha256": "0" * 64,
        }
    )
    with pytest.raises(dense.DenseTrainingError, match="lệch sha256"):
        dense.verified_inputs(run)


def test_external_qa_is_train_only():
    assert dense.parse_queries([_row("a", "train", "EXTERNAL_QA")], {"u1"})[0].origin == (
        "EXTERNAL_QA"
    )
    with pytest.raises(dense.DenseTrainingError, match="chỉ dùng để train"):
        dense.parse_queries([_row("a", "dev", "EXTERNAL_QA")], {"u1"})


def test_repeat_official_only_multiplies_official_train_rows():
    rows = dense.parse_queries(
        [_row("a", "train", "OFFICIAL_QA"), _row("b", "train", "SYNTHETIC")], {"u1"}
    )
    assert dense.repeat_official(rows, 1) == rows
    repeated = dense.repeat_official(rows, 4)
    assert [q.query_id for q in repeated] == ["a", "b", "a", "a", "a"]


def test_repeat_official_fractional_adds_hash_chosen_share_once():
    ids = [f"q{i}" for i in range(400)]
    rows = dense.parse_queries(
        [_row(i, "train", "OFFICIAL_QA") for i in ids] + [_row("s", "train", "SYNTHETIC")], {"u1"}
    )
    repeated = dense.repeat_official(rows, 3.5)
    counts = Counter(q.query_id for q in repeated)
    assert counts["s"] == 1 and {counts[i] for i in ids} == {3, 4}
    assert 180 <= sum(counts[i] == 4 for i in ids) <= 220  # khoảng một nửa, theo băm
    assert dense.repeat_official(rows, 3.5) == repeated  # cố định, không phụ thuộc seed
    assert dense.repeat_official(rows, 1.0) == rows


# ---------------------------------------------------------------------------------------------
# Khóa chọn theo thước đo panel (dev pipeline) và N_DENSE đào lại theo model đang train


def _dev_pipeline_file(tmp_path) -> tuple[Path, str]:
    """File dev pipeline cho hai câu dev OFFICIAL của dữ liệu giả: mọi row eligible, BM25 có positive ở hạng 3."""
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys
    from labor_law_rag.training.pipeline_dev import text_sha256

    units, metadata = _units()
    keys = _retrieval_keys(
        [
            {
                "stage": "RRF",
                "candidates": [
                    {"unit_id": m["unit_id"], "source_entity_id": m["source_entity_id"]}
                    for m in metadata
                ],
            }
        ],
        metadata,
    )["pre_rerank"]
    key_of = dict(zip([m["unit_id"] for m in metadata], keys, strict=True))
    queries = []
    for row in _pairs(units):
        if row["split"] != "dev" or row["origin"] != "OFFICIAL_QA":
            continue
        positive = row["positives"][0]
        queries.append(
            {
                "query_id": row["query_id"],
                "text_sha256": text_sha256(row["query"]),
                "legal_as_of": "2022-01-01",
                "eligible_row_ids": [m["row_id"] for m in metadata],
                "exact": [],
                "bm25": [
                    [m["source_entity_id"], r]
                    for r, m in enumerate(
                        [m for m in metadata if m["unit_id"] != positive][:2]
                        + [m for m in metadata if m["unit_id"] == positive],
                        1,
                    )
                ],
                "gold": [key_of[positive]],
                "base_dense": [],
                "base_pre_rerank_keys": [],
            }
        )
    path = tmp_path / "extra" / "dev_pipeline.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema": 1, "unit_article_key": key_of, "queries": queries}), "utf-8"
    )
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _pipeline_cell(tmp_path, **train):
    path, sha = _dev_pipeline_file(tmp_path)
    data = {
        "dev_pipeline": "dev_pipeline.json",
        "dev_pipeline_sha256": sha,
        "extra_dev_root": str(path.parent),
        "mine_dense_keep": 2,
        "mine_dense_top_k": 8,
        "mine_dense_ratio": 0.95,
    }
    evaluation = {"select_metric": "pipeline_recall@10"}
    return {"data": data, "evaluation": evaluation, "train": train}


def test_pipeline_selection_and_dense_mining_run_end_to_end(setup, tmp_path):
    run, record = setup(**_pipeline_cell(tmp_path, max_epochs=2))
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    best = state["best"]
    pipeline = best["metrics"]["OFFICIAL_QA_PIPELINE"]
    assert best["key"] == [pipeline["pipeline_recall@10"], -float(best["step"])]
    assert pipeline["n"] == 2.0
    # Một luật cho cả best và patience: mỗi lần best đổi, khóa tăng ít nhất 1 câu dev (1/2).
    keys = [
        h["metrics"]["OFFICIAL_QA_PIPELINE"]["pipeline_recall@10"] for h in state["dev_history"]
    ]
    running, changes = keys[0], 0
    for value in keys[1:]:
        if value >= running + 0.5 - 1e-9:
            running, changes = value, changes + 1
    assert best["key"][0] == running
    mined = json.loads((tmp_path / "out" / dense.MINED_FILE).read_text("utf-8"))
    units, metadata = _units()
    view = dense.build_view(units, metadata, [])
    pairs = {r["query_id"]: r for r in _pairs(units)}
    for qid, items in mined["negatives"].items():
        positives = pairs[qid]["positives"]
        assert pairs[qid]["split"] == "train" and len(items) <= 2
        for item in items:
            assert item["type"] == "N_DENSE" and item["unit_id"] not in positives
            assert not dense.in_batch_masked(view, positives, item["unit_id"])
    names = {r["name"] for r in _rows(tmp_path / "out") if r["split"] == "train"}
    assert {"mine/kept_per_query", "mine/dropped_fn_per_query"} <= names
    receipt = json.loads((tmp_path / "out/receipt.json").read_text("utf-8"))
    assert receipt["extra"]["dev_pipeline"]["queries"] == 2
    assert "dev_pipeline" in receipt["inputs_sha256"]


def test_pipeline_selection_stops_when_no_gain_of_one_dev_question(setup, tmp_path):
    cell = _pipeline_cell(tmp_path, max_epochs=50, early_stopping_patience=1)
    state = dense.train(*setup(**cell), device="cpu")
    assert state["status"] == "EARLY_STOPPED" and state["evals_since_improvement"] == 1
    last = state["dev_history"][-1]["metrics"]["OFFICIAL_QA_PIPELINE"]["pipeline_recall@10"]
    assert last < state["best"]["key"][0] + 0.5


def test_pipeline_selection_refuses_second_threshold(setup, tmp_path):
    cell = _pipeline_cell(tmp_path, early_stopping_min_delta=0.005)
    with pytest.raises(Exception, match="early_stopping_min_delta 0"):
        setup(**cell)


def test_mined_negatives_are_reused_after_resume(setup, tmp_path):
    cell = _pipeline_cell(tmp_path, max_epochs=3)
    part = dense.train(*setup("part", **cell), device="cpu", max_steps=3)
    assert part["status"] == "MAX_STEPS"
    saved = json.loads((tmp_path / "part" / dense.MINED_FILE).read_text("utf-8"))
    resumed = dense.train(*setup("resumed", **cell), device="cpu", resume_from=tmp_path / "part")
    assert resumed["status"] == "COMPLETED"
    assert saved["step"] == 2  # đào ở lần eval gần nhất trước khi dừng


def test_eval_interval_and_warmup_follow_epoch_of_the_cell(setup):
    train = {
        "max_epochs": None,
        "warmup_ratio": None,
        "warmup_steps": None,
        "warmup_epochs": 0.5,
        "early_stopping_patience": 2,
    }
    run, record = setup(train=train, evaluation={"every_steps": None, "evals_per_epoch": 2})
    state = dense.train(run, record, device="cpu")
    saved = json.loads(Path(run.output_dir, "last/trainer_state.json").read_text("utf-8"))
    # 8 câu train / batch 4 = 2 bước mỗi epoch: eval mỗi 1 bước, warmup 1 bước.
    assert saved["hyper"]["warmup_steps"] == 1 and saved["hyper"]["steps_per_epoch"] == 2
    steps = [h["step"] for h in state["dev_history"]]
    assert steps == list(range(len(steps)))


def test_parse_queries_reads_mask_units_and_rejects_overlap_with_positives():
    from labor_law_rag.training.dense import DenseTrainingError, parse_queries

    row = {
        "query_id": "q1",
        "query": "x",
        "split": "dev",
        "origin": "OFFICIAL_QA",
        "positives": ["u1"],
        "negatives": [],
        "mask_units": ["u2"],
    }
    (query,) = parse_queries([row], {"u1", "u2"})
    assert query.mask == ("u2",) and query.positives == ("u1",)
    with pytest.raises(DenseTrainingError):
        parse_queries([row | {"mask_units": ["u1"]}], {"u1", "u2"})
    with pytest.raises(DenseTrainingError):
        parse_queries([row | {"mask_units": ["u9"]}], {"u1", "u2"})


def test_parse_queries_reads_credit_units_and_rejects_bad_mapping():
    from labor_law_rag.training.dense import DenseTrainingError, parse_queries

    row = {
        "query_id": "q1",
        "query": "x",
        "split": "dev",
        "origin": "OFFICIAL_QA",
        "positives": ["u1"],
        "negatives": [],
        "credit_units": {"u3": "u1"},
    }
    (query,) = parse_queries([row], {"u1", "u3"})
    assert query.credit == (("u3", "u1"),)
    with pytest.raises(DenseTrainingError):  # alias không được là positive
        parse_queries([row | {"credit_units": {"u1": "u1"}}], {"u1", "u3"})
    with pytest.raises(DenseTrainingError):  # đích phải là positive
        parse_queries([row | {"credit_units": {"u3": "u3"}}], {"u1", "u3"})


def test_freeze_bottom_freezes_embeddings_and_lower_layers_only():
    from labor_law_rag.training.dense import DenseTrainingError, freeze_bottom

    class Encoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.layer = torch.nn.ModuleList([torch.nn.Linear(4, 4) for _ in range(4)])

    class Backbone(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.embeddings = torch.nn.Embedding(10, 4)
            self.encoder = Encoder()

    model = Backbone()
    frozen = freeze_bottom(model, 2)
    assert frozen == 10 * 4 + 2 * (4 * 4 + 4)
    assert not model.embeddings.weight.requires_grad
    assert [layer.weight.requires_grad for layer in model.encoder.layer] == [
        False,
        False,
        True,
        True,
    ]
    with pytest.raises(DenseTrainingError):
        freeze_bottom(Backbone(), 4)


@pytest.mark.parametrize(("is_async", "score"), [(False, 0.99), (True, 0.1)])
def test_mine_rerank_filters_dense_negatives_end_to_end(
    setup, tmp_path, monkeypatch, is_async, score
):
    """Lọc N_DENSE bằng reranker (19/11/2026): điểm >= ngưỡng thì bỏ; chế độ nền áp dụng ở đầu bước train sau."""
    from labor_law_rag.training import mine_rerank

    seen = []

    def fake_scorer(name, revision, device):
        assert (name, device) == ("Yuanbao-Search/Yuanbao-Reranker-0.6B", "cpu")

        def run(pairs):
            seen.extend(pairs)
            return [score] * len(pairs)

        return run

    monkeypatch.setattr(mine_rerank, "yuanbao_scorer", fake_scorer)
    cell = _pipeline_cell(tmp_path, max_epochs=2)
    cell["data"] |= {
        "mine_rerank_model": "Yuanbao-Search/Yuanbao-Reranker-0.6B",
        "mine_rerank_revision": "0101299a7937a016848d8d55b092f6e31cfa312d",
        "mine_rerank_device": "cpu",
        "mine_rerank_pool": 4,
        "mine_rerank_async": is_async,
    }
    run, record = setup(**cell)
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    assert seen, "reranker phải được gọi"
    mined = json.loads((tmp_path / "out" / dense.MINED_FILE).read_text("utf-8"))
    assert mined["applied_at"] >= mined["step"]
    sizes = [len(items) for items in mined["negatives"].values()]
    if score >= 0.95:
        assert sizes and all(n == 0 for n in sizes)  # mọi ứng viên bị reranker bỏ
    else:
        assert all(n <= 2 for n in sizes) and any(sizes)
    names = {r["name"] for r in _rows(tmp_path / "out") if r["split"] == "train"}
    assert "rerank/dropped_per_query" in names


@pytest.mark.parametrize("is_async", [False, True])
def test_mine_rerank_static_drops_and_masks_high_scored_negatives(
    setup, tmp_path, monkeypatch, is_async
):
    """Lọc negative tĩnh (19/11/2026): negative điểm >= ngưỡng bị bỏ và vào mask; N_DENSE không đào lại unit đó."""
    from labor_law_rag.training import mine_rerank

    def fake_scorer(name, revision, device):
        return lambda pairs: [0.99] * len(pairs)  # mọi cặp bị coi là liên quan

    monkeypatch.setattr(mine_rerank, "yuanbao_scorer", fake_scorer)
    cell = _pipeline_cell(tmp_path, max_epochs=2)
    cell["data"] |= {
        "mine_rerank_model": "Yuanbao-Search/Yuanbao-Reranker-0.6B",
        "mine_rerank_revision": "0101299a7937a016848d8d55b092f6e31cfa312d",
        "mine_rerank_device": "cpu",
        "mine_rerank_pool": 4,
        "mine_rerank_async": is_async,
        "mine_rerank_static": True,
    }
    run, record = setup(**cell)
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    names = {r["name"] for r in _rows(tmp_path / "out") if r["split"] == "train"}
    assert "rerank_static/dropped_per_query" in names
    static_rows = [
        r for r in _rows(tmp_path / "out") if r["name"] == "rerank_static/kept_per_query"
    ]
    assert static_rows and static_rows[0]["value"] == 0.0


def test_negative_exclude_articles_blocks_static_and_mined_negatives(setup, tmp_path, monkeypatch):
    """Điều A_dev + A_test (19/11/2026): không làm negative tĩnh, không bị đào làm N_DENSE."""
    units, metadata = _units()
    view = dense.build_view(units, metadata, [])
    pairs = [r for r in _pairs(units) if r["split"] == "train"]
    positive_articles = {view.article[u] for r in pairs for u in r["positives"]}
    negative_articles = {view.article[n["unit_id"]] for r in pairs for n in r["negatives"]}
    held = sorted(a for a in (negative_articles - positive_articles) if a is not None)[:2]
    assert held
    held_path = tmp_path / "held.json"
    held_path.write_text(json.dumps(held), "utf-8")
    original = dense.verified_inputs

    def with_held(run):
        paths = original(run)
        paths["negative_exclude_articles"] = held_path
        return paths

    monkeypatch.setattr(dense, "verified_inputs", with_held)
    run, record = setup(**_pipeline_cell(tmp_path, max_epochs=2))
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    mined = json.loads((tmp_path / "out" / dense.MINED_FILE).read_text("utf-8"))
    for items in mined["negatives"].values():
        assert all(view.article[x["unit_id"]] not in held for x in items)


def _in_force(validity: dict, as_of: str) -> bool:
    """Quy tắc hiệu lực của corpus v2, chép nguyên từ `labor_law_rag.official.validity.in_force` (module đó chưa được git
    theo dõi nên CI không import được): [valid_from, valid_to), thiếu cận thì mở."""
    start, end = validity["valid_from"], validity["valid_to"]
    if start is not None and as_of < start:
        return False
    if end is not None:
        return as_of < end
    return True


def test_not_live_matches_official_in_force():
    in_force = _in_force
    rows = [
        {"unit_id": "a", "valid_from": "2020-01-01", "valid_to": "2021-01-01"},
        {"unit_id": "b", "valid_from": None, "valid_to": "2020-06-01"},
        {"unit_id": "c", "valid_from": "2020-03-01", "valid_to": None},
        {"unit_id": "d", "valid_from": None, "valid_to": None},
    ]
    path = Path(__file__).parent / "_tmp_validity.jsonl"
    try:
        path.write_text("\n".join(json.dumps(r) for r in rows), "utf-8")
        validity = dense.load_unit_validity(path, ["a", "b", "c", "d"])
    finally:
        path.unlink()
    times = ["2019-12-31", "2020-01-01", "2020-05-31", "2020-06-01", "2021-01-01", None]
    dead = dense.not_live(validity, times, "cpu")
    assert dead is not None
    for i, t in enumerate(times):
        for j, r in enumerate(rows):
            expected = False if t is None else not in_force(r, t)
            assert bool(dead[i, j]) == expected, (t, r["unit_id"])
    assert dense.not_live(validity, [None, None], "cpu") is None
    assert dense.not_live(None, ["2020-01-01"], "cpu") is None


def test_validity_blocks_dead_units_from_mining_and_dev_ranking(setup, tmp_path, monkeypatch):
    """22/11/2026: unit hết hiệu lực tại ngày hỏi không được đào làm N_DENSE và không vào xếp hạng dev."""
    units, _ = _units()
    pairs = _pairs(units)
    by_query = {r["query_id"]: set(r["positives"]) for r in pairs}
    ordered = sorted(by_query)
    dead = set().union(*(by_query[q] for q in ordered[: len(ordered) // 2]))
    # câu có positive trong `dead` hỏi năm 2018 (lúc đó còn hiệu lực), câu khác hỏi năm 2020 (đã hết)
    times = {q: ("2018-06-01" if by_query[q] & dead else "2020-01-01") for q in ordered}
    late = {q for q, t in times.items() if t == "2020-01-01"}
    assert dead and late
    valid_path = tmp_path / "validity.jsonl"
    valid_path.write_text(
        "\n".join(
            json.dumps(
                {
                    "unit_id": u["unit_id"],
                    "valid_from": None,
                    "valid_to": "2019-01-01" if u["unit_id"] in dead else None,
                }
            )
            for u in units
        ),
        "utf-8",
    )
    original_inputs, original_parse = dense.verified_inputs, dense.parse_queries

    def with_validity(run):
        paths = original_inputs(run)
        paths["validity"] = valid_path
        return paths

    def with_time(rows, unit_ids):
        return [
            dataclasses.replace(q, time=times[q.query_id]) for q in original_parse(rows, unit_ids)
        ]

    ranked_seen = []
    original_ranked = dense._ranked_units

    def spy(*args, **kwargs):
        out = original_ranked(*args, **kwargs)
        ranked_seen.append(out)
        return out

    monkeypatch.setattr(dense, "verified_inputs", with_validity)
    monkeypatch.setattr(dense, "parse_queries", with_time)
    monkeypatch.setattr(dense, "_ranked_units", spy)
    run, record = setup(**_pipeline_cell(tmp_path, max_epochs=2))
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "COMPLETED"
    mined = json.loads((tmp_path / "out" / dense.MINED_FILE).read_text("utf-8"))
    late_mined = [items for q, items in mined["negatives"].items() if q in late]
    assert any(late_mined)
    assert all(x["unit_id"] not in dead for items in late_mined for x in items)
    late_ranked = [units_ for out in ranked_seen for q, units_ in out.items() if q in late]
    assert late_ranked and all(not (set(units_) & dead) for units_ in late_ranked)


class _DummyEncoder:
    def __init__(self):
        self.training = False

    def eval(self):
        self.training = False

    def train(self, mode: bool = True):
        self.training = mode


def _angle_corpus(n_units: int) -> tuple[dense.Corpus, dict[str, torch.Tensor]]:
    """Corpus `n_units` unit có embedding góc tăng đều để cosine giảm ngặt theo thứ tự unit."""
    unit_ids = [f"u{i}" for i in range(n_units)]
    window_texts = [f"doc {uid}" for uid in unit_ids]
    corpus = dense.Corpus(
        unit_ids=unit_ids,
        column={uid: i for i, uid in enumerate(unit_ids)},
        window_texts=window_texts,
        window_lengths=[1] * n_units,
        window_unit=list(range(n_units)),
        unit_windows=[[i] for i in range(n_units)],
    )
    vectors = {
        text: torch.tensor([torch.cos(torch.tensor(i * 0.001)), torch.sin(torch.tensor(i * 0.001))])
        for i, text in enumerate(window_texts)
    }
    vectors["q"] = torch.tensor([1.0, 0.0])
    last = (n_units - 1) * 0.001
    vectors["q_rev"] = torch.tensor([torch.cos(torch.tensor(last)), torch.sin(torch.tensor(last))])
    return corpus, vectors


def test_evaluate_dev_article_depth_handles_multi_unit_articles_mask_credit_and_preserves_unit_metrics(
    monkeypatch,
    tmp_path,
):
    """Độ sâu cấp Điều vượt qua Điều nhiều unit, áp mask/credit trước khi cắt và giữ nguyên cấp unit."""
    assert dense.ARTICLE_DEPTH_FACTOR == 8
    n_units = 170
    corpus, vectors = _angle_corpus(n_units)
    monkeypatch.setattr(
        dense,
        "encode_texts",
        lambda model, texts, lengths, device, amp, budget: torch.stack([vectors[t] for t in texts]),
    )

    article_of: dict[str, str | None] = {}
    for i in range(140):
        article_of[f"u{i}"] = "A_heavy"
    for i in range(140, 144):
        article_of[f"u{i}"] = "A_mask"
    article_of["u144"] = "A_alias"
    article_of["u145"] = "A_alias"
    article_of["u146"] = "A_third"
    for i in range(147, 160):
        article_of[f"u{i}"] = f"A_extra_{i}"
    article_of["u160"] = "A_gold"
    for i in range(161, n_units):
        article_of[f"u{i}"] = f"A_tail_{i}"

    queries = [
        dense.Query(
            "q_alias",
            "q",
            "dev",
            "OFFICIAL_QA",
            ("u160",),
            (),
            mask=("u140", "u141", "u142", "u143"),
            credit=(("u144", "u160"), ("u145", "u160")),
        ),
        # 140 unit đầu của A_heavy bị mask (> MASK_DEPTH_MARGIN=128): bản cũ độ sâu 131 rỗng ở cấp unit.
        dense.Query(
            "q_deep_mask",
            "q",
            "dev",
            "OFFICIAL_QA",
            ("u140",),
            (),
            mask=tuple(f"u{i}" for i in range(140)),
        ),
        dense.Query("q_top1", "q", "dev", "OFFICIAL_QA", ("u0",), ()),
    ]
    lengths = {q.query_id: 1 for q in queries}
    seen_ks = []
    original_ranked = dense._ranked_units

    def spy_ranked(*args, **kwargs):
        seen_ks.append(args[7])
        return original_ranked(*args, **kwargs)

    monkeypatch.setattr(dense, "_ranked_units", spy_ranked)
    model = _DummyEncoder()
    unit_only = dense.evaluate_dev(
        model, corpus, queries, lengths, [1, 3], 32, torch.device("cpu"), None, 64
    )
    rankings_file = tmp_path / "dev_rankings_step5.jsonl"
    with_articles = dense.evaluate_dev(
        model,
        corpus,
        queries,
        lengths,
        [1, 3],
        32,
        torch.device("cpu"),
        None,
        64,
        article_of=article_of,
        rankings_path=rankings_file,
        step=5,
        ranking_origins=("OFFICIAL_QA",),
    )
    assert seen_ks == [
        3 + dense.MASK_DEPTH_MARGIN,
        3 * dense.ARTICLE_DEPTH_FACTOR + dense.MASK_DEPTH_MARGIN,
    ]
    # Chấm cấp unit phải giữ nguyên y hệt trước khi sửa dù đã lấy sâu hơn cho cấp Điều.
    for key in ("recall@1", "recall@3", "mrr", "n", "rejected"):
        assert with_articles["OFFICIAL_QA"][key] == unit_only["OFFICIAL_QA"][key]
    # q_alias (0/1 ở @1/@3: A_gold ở hạng 2), q_deep_mask (A_mask hạng 1), q_top1 (A_heavy hạng 1).
    assert with_articles["OFFICIAL_QA"]["article_recall@1"] == pytest.approx(2 / 3)
    assert with_articles["OFFICIAL_QA"]["article_recall@3"] == pytest.approx(1.0)
    assert with_articles["OFFICIAL_QA"]["article_mrr"] == pytest.approx((0.5 + 1.0 + 1.0) / 3)
    assert with_articles["OFFICIAL_QA"]["article_depth_short"] == 0.0

    rows = [json.loads(line) for line in rankings_file.read_text("utf-8").splitlines()]
    assert [r["query_id"] for r in rows] == ["q_alias", "q_deep_mask", "q_top1"]
    assert rows[0]["ranked_articles"] == ["A_heavy", "A_gold", "A_third"]
    assert rows[1]["ranked_articles"] == ["A_mask", "A_alias", "A_third"]


def test_evaluate_dev_article_depth_short_tracks_underfilled_queries_with_live_units(monkeypatch):
    """article_depth_short chỉ đếm câu thiếu max(ks) Điều khi corpus còn unit sống chưa xét."""
    n_units = 170  # với ks=[1, 3], độ sâu là 3 * 8 + 128 = 152 < 170
    corpus, vectors = _angle_corpus(n_units)
    monkeypatch.setattr(
        dense,
        "encode_texts",
        lambda model, texts, lengths, device, amp, budget: torch.stack([vectors[t] for t in texts]),
    )
    article_of = {f"u{i}": f"A{i % 2}" for i in range(152)}
    article_of |= {f"u{i}": f"B{i}" for i in range(152, n_units)}
    queries = [
        dense.Query("q_short", "q", "dev", "OFFICIAL_QA", ("u0",), (), time="2025-01-01"),
        dense.Query("q_enough", "q_rev", "dev", "OFFICIAL_QA", ("u169",), (), time="2025-01-01"),
        dense.Query("q_rejected", "q", "dev", "OFFICIAL_QA", ("u0",), (), time="2025-01-01"),
    ]
    lengths = {"q_short": 1, "q_enough": 1, "q_rejected": 100}
    model = _DummyEncoder()

    metrics = dense.evaluate_dev(
        model,
        corpus,
        queries,
        lengths,
        [1, 3],
        32,
        torch.device("cpu"),
        None,
        64,
        article_of=article_of,
    )
    assert metrics["OFFICIAL_QA"]["article_depth_short"] == 1.0
    assert metrics["OFFICIAL_QA"]["rejected"] == 1.0

    # Khi validity lọc khiến tổng unit sống <= depth (150 <= 152), không tính là thiếu độ sâu.
    validity = dense.UnitValidity(
        torch.zeros(n_units, dtype=torch.int32),
        torch.tensor(
            [99_999_999 if i < 150 else 20240101 for i in range(n_units)], dtype=torch.int32
        ),
    )
    exhausted = dense.evaluate_dev(
        model,
        corpus,
        [queries[0]],
        lengths,
        [1, 3],
        32,
        torch.device("cpu"),
        None,
        64,
        article_of=article_of,
        validity=validity,
    )
    assert exhausted["OFFICIAL_QA"]["article_depth_short"] == 0.0


def test_evaluate_dev_writes_rankings_schema_without_hashes_and_filters_origin(
    monkeypatch, tmp_path
):
    """dev_rankings_step ghi đúng schema cho select_origin, không thêm hash và giữ đủ câu kể cả rejected."""
    corpus, vectors = _angle_corpus(20)
    monkeypatch.setattr(
        dense,
        "encode_texts",
        lambda model, texts, lengths, device, amp, budget: torch.stack([vectors[t] for t in texts]),
    )
    article_of = {f"u{i}": f"Art_{i}" for i in range(20)}
    queries = [
        dense.Query("q_off_1", "q", "dev", "OFFICIAL_QA", ("u2", "u0"), ()),
        dense.Query("q_off_rej", "q", "dev", "OFFICIAL_QA", ("u1",), ()),
        dense.Query("q_syn", "q", "dev", "SYNTHETIC", ("u3",), ()),
    ]
    lengths = {"q_off_1": 1, "q_off_rej": 99, "q_syn": 1}
    out_file = tmp_path / "dev_rankings_step7.jsonl"

    dense.evaluate_dev(
        _DummyEncoder(),
        corpus,
        queries,
        lengths,
        [1, 2],
        32,
        torch.device("cpu"),
        None,
        64,
        article_of=article_of,
        rankings_path=out_file,
        step=7,
        ranking_origins=("OFFICIAL_QA",),
    )
    assert not list(tmp_path.glob("*.tmp"))
    rows = [json.loads(line) for line in out_file.read_text("utf-8").splitlines()]
    assert [r["query_id"] for r in rows] == ["q_off_1", "q_off_rej"]
    for row in rows:
        assert set(row) == {"query_id", "step", "origin", "gold_articles", "ranked_articles"}
        assert row["step"] == 7 and row["origin"] == "OFFICIAL_QA"
        assert len(row["ranked_articles"]) <= 2
    assert rows[0]["gold_articles"] == ["Art_0", "Art_2"]
    assert rows[0]["ranked_articles"] == ["Art_0", "Art_1"]
    assert rows[1]["ranked_articles"] == []


def test_train_writes_dev_rankings_for_select_origin_and_copies_on_resume(setup, tmp_path):
    """Trainer ghi dev_rankings_step{N}.jsonl vào output_dir ở mỗi eval và giữ đủ khi resume."""
    part_run, part_record = setup(
        "part",
        evaluation={"select_level": "article", "select_k": 10, "every_steps": 2},
    )
    part_state = dense.train(part_run, part_record, device="cpu", max_steps=3)
    assert part_state["status"] == "MAX_STEPS"
    part_dir = tmp_path / "part"
    assert (part_dir / "dev_rankings_step0.jsonl").is_file()
    assert (part_dir / "dev_rankings_step2.jsonl").is_file()

    res_run, res_record = setup(
        "resumed",
        evaluation={"select_level": "article", "select_k": 10, "every_steps": 2},
    )
    res_state = dense.train(res_run, res_record, device="cpu", resume_from=part_dir)
    assert res_state["status"] == "COMPLETED"
    res_dir = tmp_path / "resumed"
    for step in (0, 2, 4, 6):
        path = res_dir / f"dev_rankings_step{step}.jsonl"
        assert path.is_file()
        rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        assert len(rows) == 2
        assert {r["query_id"] for r in rows} == {"q8", "q10"}  # chỉ select_origin=OFFICIAL_QA
        for row in rows:
            assert set(row) == {"query_id", "step", "origin", "gold_articles", "ranked_articles"}
            assert row["step"] == step
            assert row["origin"] == "OFFICIAL_QA"
            assert len(row["ranked_articles"]) <= 10
    assert any(r["name"] == "article_depth_short" for r in _rows(res_dir) if r["split"] == "dev")


def test_package_with_validity_requires_config_to_use_it(setup, tmp_path):
    """23/11/2026: gói có corpus/validity.jsonl mà config để data.validity null thì từ chối (không chấm dev, đào N_DENSE
    trên unit hết hiệu lực)."""
    root = tmp_path / "data"
    _write_jsonl(root / "corpus/validity.jsonl", [])
    freeze_path = root / "FREEZE.json"
    freeze = json.loads(freeze_path.read_text("utf-8"))
    freeze["files"]["corpus/validity.jsonl"] = {
        "sha256": hashlib.sha256((root / "corpus/validity.jsonl").read_bytes()).hexdigest()
    }
    freeze_path.write_text(json.dumps(freeze), "utf-8")
    sha = hashlib.sha256(freeze_path.read_bytes()).hexdigest()
    run, _ = setup(data={"freeze_sha256": sha})
    with pytest.raises(dense.DenseTrainingError, match="data.validity"):
        dense.verified_inputs(run)
    run, _ = setup(data={"freeze_sha256": sha, "validity": "corpus/validity.jsonl"})
    assert dense.verified_inputs(run)["validity"] == root / "corpus/validity.jsonl"


def test_encode_split_spreads_texts_over_helpers_and_keeps_original_order(monkeypatch):
    """Encode corpus song song (eval.encode_devices): mỗi GPU một nửa theo độ dài, kết quả đúng thứ tự gốc."""
    seen: dict[str, list[str]] = {}

    def fake(model, texts, lengths, device, amp, budget):
        seen[model] = list(texts)
        return torch.tensor([[float(t[1:]), 1.0] for t in texts])

    monkeypatch.setattr(dense, "encode_texts", fake)
    texts = [f"t{i}" for i in range(7)]
    lengths = [5, 1, 9, 3, 7, 2, 8]
    single = dense.encode_split("main", texts, lengths, torch.device("cpu"), None, 64)
    split = dense.encode_split(
        "main", texts, lengths, torch.device("cpu"), None, 64, [("helper", torch.device("cpu"))]
    )
    assert torch.equal(single, split)
    assert torch.equal(split[:, 0], torch.arange(7, dtype=torch.float32))
    assert sorted(seen["main"] + seen["helper"]) == sorted(texts)
    assert abs(len(seen["main"]) - len(seen["helper"])) <= 1
    # chia vòng tròn theo độ dài: hai phần có tổng độ dài gần nhau
    total = {k: sum(lengths[int(t[1:])] for t in v) for k, v in seen.items()}
    assert abs(total["main"] - total["helper"]) <= max(lengths)


def test_encode_helpers_are_frozen_copies_synced_before_each_eval():
    model = torch.nn.Linear(3, 2)
    helpers = dense.make_encode_helpers(model, ["cpu"])
    replica, device = helpers[0]
    assert device == torch.device("cpu") and replica is not model
    assert not any(p.requires_grad for p in replica.parameters()) and not replica.training
    with torch.no_grad():
        model.weight.add_(1.0)
    assert not torch.equal(replica.weight, model.weight)
    dense.sync_helpers(model, helpers)
    assert torch.equal(replica.weight, model.weight)
    assert dense.make_encode_helpers(model, []) == []


def test_resume_key_ignores_lr_halve_patience():
    """lr_halve_patience chỉ quyết định lần giảm lr kế tiếp: lượt cũ và đổi sang giá trị khác đều giữ nguyên khóa resume."""
    record = {
        "resolved": {
            "output_dir": "x",
            "config": {
                "train": {"time_budget_hours": 1, "max_epochs": 5},
                "data": {"root": "r", "extra_dev_root": None},
            },
        }
    }
    legacy = dense._resume_key(json.loads(json.dumps(record)))
    with_default = json.loads(json.dumps(record))
    with_default["resolved"]["config"]["train"]["lr_halve_patience"] = 2
    with_one = json.loads(json.dumps(record))
    with_one["resolved"]["config"]["train"]["lr_halve_patience"] = 1
    assert dense._resume_key(with_default) == legacy
    assert dense._resume_key(with_one) == legacy


def test_rewind_to_best_resumes_from_best_step_with_halved_lr(setup, tmp_path, monkeypatch):
    """Tua về best: trọng số, bước, epoch và lịch sử dev về bước của best/; optimizer lấy từ last/; lr giảm bằng resume_lr."""
    settings = {
        "max_epochs": 3,
        "warmup_ratio": None,
        "warmup_steps": 1,
        "lr_plateau": True,
        "lr_halve_patience": 5,
        "early_stopping_patience": 8,
    }
    data = {
        key: None
        for key in ("extra_dev", "extra_dev_sha256", "extra_dev_root")
        if key in DataSpec.model_fields
    }
    recalls = iter([0.30, 0.50, 0.40, 0.35, 0.60, 0.60])  # best ở bước 1, sau đó giảm
    monkeypatch.setattr(
        dense,
        "evaluate_dev",
        lambda *args, **kwargs: {
            "OFFICIAL_QA": {"recall@10": next(recalls), "mrr": 0.2},
            "SYNTHETIC": {"recall@10": 0.5},
        },
    )

    def prepare(name, **extra):
        return setup(name, train=settings | extra, data=data, evaluation={"every_steps": 1})

    run, record = prepare("rw_first")
    first = dense.train(run, record, device="cpu", max_steps=3)
    assert first["best"]["step"] == 1 and first["step"] == 3

    loaded = []
    original = dense._load_model
    monkeypatch.setattr(
        dense,
        "_load_model",
        lambda spec, device, path=None: (loaded.append(path), original(spec, device, path))[1],
    )
    run, record = prepare("rw_second", lr_halve_patience=1)
    state = dense.train(
        run,
        record,
        device="cpu",
        max_steps=2,
        resume_from=tmp_path / "rw_first",
        resume_lr=5e-4,
        rewind_to_best=True,
    )
    assert loaded[-1] == str(
        tmp_path / "rw_first" / "best"
    )  # trọng số lấy từ best/, không phải last/model
    session = state["sessions"][-1]
    assert session["started_step"] == 1 and session["rewound_from_step"] == 3
    assert state["step"] == 2
    assert [h["step"] for h in state["dev_history"]] == [
        0,
        1,
        2,
    ]  # bước 2 và 3 của lượt cũ bị bỏ, bước 2 chạy lại
    control = state["lr_control"]
    assert control["patience"] == 1
    assert control["reductions"][0] == {
        "step": 1,
        "from": 1e-3,
        "to": 5e-4,
        "reason": "EXPLICIT_RESUME",
    }


def test_rewind_to_best_requires_resume(setup):
    run, record = setup("rw_alone")
    with pytest.raises(dense.DenseTrainingError, match="chỉ dùng khi resume"):
        dense.train(run, record, device="cpu", rewind_to_best=True)
