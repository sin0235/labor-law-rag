"""Trainer dense trên CPU: GradCache, chọn checkpoint, early stopping, lưu last/best và resume.

Dùng ModernBERT tí hon dựng tại chỗ (cùng kiến trúc mmBERT, không tải mạng) và gói dữ liệu giả có
FREEZE.json, units, metadata, graph edges, pairs đúng hợp đồng train_pairs.
"""

import hashlib
import json
from pathlib import Path

import pytest
import torch
import yaml

pytest.importorskip("sentence_transformers")

from labor_law_rag.training import dense
from labor_law_rag.training.config import resolve_run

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
            "pairs": "train/pairs.jsonl",
            "units": "corpus/units.jsonl",
            "metadata": "corpus/metadata.jsonl",
            "graph_edges": "corpus/edges.jsonl",
        },
        "train": {
            "batch_queries": 4,
            "gradcache_mini_batch_tokens": None,
            "gradient_checkpointing": False,
            "warmup_ratio": 0.1,
            "weight_decay": 0.01,
            "max_grad_norm": 1.0,
            "max_epochs": 3,
            "early_stopping_patience": None,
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

    def make(name="out", lr=1.0e-3, train=None, data_root=None):
        config = json.loads(json.dumps(base))
        config["train"].update(train or {})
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
    for rel in ("best", "last/model", "last/optimizer.pt", "last/trainer_state.json"):
        assert (out / rel).exists()
    saved = json.loads((out / "last/trainer_state.json").read_text("utf-8"))
    assert saved["status"] == "COMPLETED"
    assert saved["hyper"]["lr_peak"] == 1.0e-3 and saved["hyper"]["total_steps"] == 6
    selected = [r for r in _rows(out) if r["name"] == "selected"]
    assert len(selected) == 1 and selected[0]["step"] == state["best"]["step"]
    origins = {r.get("origin") for r in _rows(out) if r["split"] == "dev" and r["name"] == "mrr"}
    assert origins == {"OFFICIAL_QA", "SYNTHETIC"}
    receipt = json.loads((out / "receipt.json").read_text("utf-8"))
    assert receipt["extra"]["status"] == "COMPLETED"
    assert set(receipt["inputs_sha256"]) == {"freeze", "pairs", "units", "metadata", "graph_edges"}


def test_early_stopping_stops_after_patience(setup):
    run, record = setup(train={"early_stopping_patience": 1, "max_epochs": 50})
    state = dense.train(run, record, device="cpu")
    assert state["status"] == "EARLY_STOPPED"
    assert state["evals_since_improvement"] == 1
    assert state["step"] < 50 * 2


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
