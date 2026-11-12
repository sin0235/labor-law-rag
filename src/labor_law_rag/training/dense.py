"""Trainer InfoNCE cho khe dense, dùng chung cho C1-mmBERT và P1 (lưới 2 x 2, proposal 2.4.5).

Một lượt: `config.resolve_run` đọc YAML -> kiểm sha256 đầu vào theo `FREEZE.json` -> chia window toàn
corpus bằng đúng `indexing.dense._unit_windows` (như lúc dựng index) -> train -> đánh giá dev định kỳ ->
chọn checkpoint theo luật đã khóa -> lưu `best/` và `last/` -> receipt.

Mỗi bước train (hợp đồng `docs/TRAIN_PAIRS_CONTRACT.md`, mục "Luật loss"):
1. lấy `batch_queries` câu `split=train`; thứ tự mỗi epoch cố định theo seed;
2. pool unit = positive và hard negative của cả batch, không trùng;
3. encode query (nguyên văn, không prefix) và mọi window của pool;
4. `cosine_scores` -> `aggregate_windows` (max qua window) -> `build_neg_type` -> `masked_infonce`.
GradCache (luyug/GradCache, như `CachedLossMixin` của sentence-transformers 5.7): encode không gradient
theo mini-batch tổng token, lấy gradient của loss theo embedding, rồi encode lại có gradient từng
mini-batch và nối gradient vào. Kết quả bằng train cả batch một lần.

Tối ưu: AdamW (không weight decay cho bias và tham số norm, như Trainer của transformers), lịch lr
tuyến tính có warmup (`get_linear_schedule_with_warmup`; khi `max_epochs` null thì lr hằng sau warmup,
`get_constant_schedule_with_warmup`, và chỉ early stopping hoặc time budget mới dừng lượt), AMP fp16 với `GradScaler`, clip grad,
gradient checkpointing.

Chọn checkpoint (plan, Toàn chốt 02/11): so lần lượt recall@10 dev OFFICIAL_QA, MRR@10 OFFICIAL_QA,
recall@10 SYNTHETIC, rồi ít bước hơn. Early stopping đếm số lần đánh giá liên tiếp không cải thiện.

Resume: `last/` chứa model, trạng thái optimizer/scheduler/GradScaler/RNG, vị trí trong epoch, lịch
sử dev, early stopping và hyperparameter tại thời điểm lưu. Hết `train.time_budget_hours` thì lưu
`last/` và thoát với trạng thái PAUSED; phiên sau chạy lại cùng lệnh kèm `--resume-from <output cũ>`.

Dọn checkpoint: chỉ giữ một `last/` và một `best/` (mỗi lần lưu thay bản cũ qua `*.tmp` rồi `*.old`).
Bản lưu dở của phiên bị ngắt được dọn khi resume (`sweep_leftovers`); nếu phiên bị ngắt giữa hai lệnh
rename thì resume đọc `last.old/` (`checkpoint_dir`). Lượt kết thúc (COMPLETED, EARLY_STOPPED) bỏ
`last/optimizer.pt` vì không resume được nữa (`drop_resume_state`); MAX_STEPS và PAUSED giữ nguyên.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import shutil
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

import numpy as np
import torch

from labor_law_rag.evaluation.retrieval_metrics import _mrr, _recall
from labor_law_rag.evaluation.train_mining import CorpusView, build_view, in_batch_masked
from labor_law_rag.indexing.dense import (
    _WINDOW_OVERLAP,
    _token_count,
    _unit_windows,
)
from labor_law_rag.training.config import ModelSpec, RunConfig, resolve_run
from labor_law_rag.training.losses import (
    NEG_CODES,
    aggregate_windows,
    build_neg_type,
    cosine_scores,
    group_mean,
    masked_infonce,
    window_stats,
)
from labor_law_rag.training.lr_control import configure_lr_control, step_lr_control
from labor_law_rag.training.metrics_log import MetricsLogger

DEV_ORIGINS = ("OFFICIAL_QA", "SOURCE_QA", "SYNTHETIC")
# Câu hỏi thật từ bộ dữ liệu công khai ngoài đề tài, gold đã khớp sang unit của corpus; chỉ train, không làm dev.
TRAIN_ONLY_ORIGINS = ("EXTERNAL_QA",)
MRR_CUTOFF = 10  # MRR@10 như bảng eval
STATE_FORMAT = 2
_INPUTS = ("pairs", "units", "metadata", "graph_edges")


class DenseTrainingError(ValueError):
    """Đầu vào, cấu hình hoặc trạng thái resume không hợp lệ."""


# ---------------------------------------------------------------------------------------------
# Đầu vào


@dataclass(frozen=True)
class Query:
    query_id: str
    text: str
    split: str
    origin: str
    positives: tuple[str, ...]
    negatives: tuple[dict, ...]


@dataclass
class Corpus:
    unit_ids: list[str]
    column: dict[str, int]
    window_texts: list[str]
    window_lengths: list[int]
    window_unit: list[int]
    unit_windows: list[list[int]]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def verified_inputs(run: RunConfig) -> dict[str, Path]:
    """Đường dẫn đầu vào sau khi kiểm sha256 với `FREEZE.json` của gói dữ liệu."""
    data = run.config.data
    root = Path(data.root)
    freeze_path = root / data.freeze
    if _sha256(freeze_path) != data.freeze_sha256:
        raise DenseTrainingError(f"{data.freeze} không phải bản dữ liệu đã ghim trong YAML")
    files = json.loads(freeze_path.read_text(encoding="utf-8")).get("files", {})
    paths = {"freeze": freeze_path}
    for key in _INPUTS:
        rel = getattr(data, key)
        if rel not in files:
            raise DenseTrainingError(f"{rel} không có trong {data.freeze}")
        path = root / rel
        if _sha256(path) != files[rel]["sha256"]:
            raise DenseTrainingError(f"lệch sha256 so với {data.freeze}: {rel}")
        paths[key] = path
    if data.extra_dev is not None:
        if not data.extra_dev_root:
            raise DenseTrainingError(
                "data.extra_dev đặt mà thiếu extra_dev_root (mount gói dev phụ)"
            )
        extra = Path(data.extra_dev_root) / data.extra_dev
        if _sha256(extra) != data.extra_dev_sha256:
            raise DenseTrainingError(f"lệch sha256 so với YAML: {data.extra_dev}")
        paths["extra_dev"] = extra
    if data.pairs_extra is not None:
        pairs_extra = Path(data.extra_dev_root) / data.pairs_extra
        if _sha256(pairs_extra) != data.pairs_extra_sha256:
            raise DenseTrainingError(f"lệch sha256 so với YAML: {data.pairs_extra}")
        paths["pairs"] = pairs_extra
    return paths


def parse_queries(rows: list[dict], unit_ids: set[str]) -> list[Query]:
    queries, seen = [], set()
    for row in rows:
        qid = row["query_id"]
        if qid in seen:
            raise DenseTrainingError(f"query_id trùng: {qid}")
        seen.add(qid)
        if row["split"] not in ("train", "dev") or row["origin"] not in (
            *DEV_ORIGINS,
            *TRAIN_ONLY_ORIGINS,
        ):
            raise DenseTrainingError(f"split/origin không hợp lệ: {qid}")
        if row["origin"] in TRAIN_ONLY_ORIGINS and row["split"] != "train":
            raise DenseTrainingError(f"{row['origin']} chỉ dùng để train: {qid}")
        if row["origin"] == "SOURCE_QA" and row["split"] != "dev":
            raise DenseTrainingError(f"SOURCE_QA chỉ dùng làm dev, không train: {qid}")
        positives = tuple(row["positives"])
        negatives = tuple(row["negatives"])
        bad = [item for item in negatives if item.get("type") not in NEG_CODES]
        if bad:  # lỗi lúc nạp, không để dừng giữa chừng ở batch đầu tiên chứa loại lạ
            raise DenseTrainingError(f"loại negative lạ ở {qid}: {bad[0].get('type')!r}")
        referenced = set(positives) | {item["unit_id"] for item in negatives}
        if not positives or not referenced <= unit_ids:
            raise DenseTrainingError(f"positive rỗng hoặc unit_id lạ: {qid}")
        queries.append(Query(qid, row["query"], row["split"], row["origin"], positives, negatives))
    return queries


def drop_negatives(queries: list[Query], types: list[str]) -> tuple[list[Query], dict[str, int]]:
    """Bỏ các negative có `type` trong `types`; trả câu đã lọc và số negative bị bỏ theo loại.

    Câu hỏi không còn hard negative vẫn train bằng in-batch negative (`build_neg_type`).
    """
    if not types:
        return queries, {}
    removed: Counter[str] = Counter()
    kept = []
    for query in queries:
        negatives = tuple(item for item in query.negatives if item["type"] not in types)
        removed.update(item["type"] for item in query.negatives if item["type"] in types)
        kept.append(replace(query, negatives=negatives))
    return kept, {name: removed[name] for name in types}


_TOKEN = re.compile(r"\w+")


class _Relevance:
    """Độ liên quan từ vựng câu hỏi - unit: phần trăm tổng IDF của từ trong câu hỏi có mặt trong unit."""

    def __init__(self, texts: dict[str, str]):
        self.tokens = {uid: set(_TOKEN.findall(text.casefold())) for uid, text in texts.items()}
        self.df = Counter(word for tokens in self.tokens.values() for word in tokens)
        self.n = len(texts)

    def idf(self, word: str) -> float:
        return math.log((self.n + 1) / (self.df[word] + 1)) + 1.0

    def score(self, query: set[str], uid: str) -> float:
        total = sum(self.idf(w) for w in query)
        return sum(self.idf(w) for w in query & self.tokens[uid]) / total if total else 0.0


def expand_article_positives(
    queries: list[Query],
    view: CorpusView,
    cap: int,
    order: str = "unit_id",
    min_ratio: float = 0.0,
) -> tuple[list[Query], dict[str, float]]:
    """Cấp Điều cho câu train: giữ positive gốc, thêm unit cùng Điều cho đủ `cap`.

    `order="unit_id"`: theo thứ tự unit_id (băm). `order="relevance"`: giảm dần theo độ trùng từ vựng IDF với
    câu hỏi, bỏ unit có điểm < `min_ratio` x điểm tốt nhất của positive gốc. Negative trùng id hoặc trùng văn bản
    chuẩn hóa với một positive bị bỏ, để không có false negative. Câu dev không đổi. Trả thêm thống kê số positive
    trước và sau, số negative bị bỏ, số unit bị loại vì dưới ngưỡng liên quan."""
    relevance = _Relevance(view.text) if order == "relevance" else None
    out, before, after, dropped, below = [], 0, 0, 0, 0
    for q in queries:
        if q.split != "train":
            out.append(q)
            continue
        positives = list(q.positives)
        have = set(positives)
        articles = dict.fromkeys(a for u in q.positives if (a := view.article.get(u)))
        extra = [u for a in articles for u in sorted(view.by_article[a]) if u not in have]
        if relevance is not None:
            words = set(_TOKEN.findall(q.text.casefold()))
            base = max(relevance.score(words, u) for u in positives)
            ranked = sorted(
                ((relevance.score(words, u), u) for u in extra), key=lambda x: (-x[0], x[1])
            )
            kept = [u for score, u in ranked if score >= min_ratio * base]
            below += len(extra) - len(kept)
            extra = kept
        positives += extra[: max(cap - len(positives), 0)]
        pos_set = set(positives)
        pos_text = {view.text[u] for u in positives}
        negatives = tuple(
            n
            for n in q.negatives
            if n["unit_id"] not in pos_set and view.text[n["unit_id"]] not in pos_text
        )
        before += len(q.positives)
        after += len(positives)
        dropped += len(q.negatives) - len(negatives)
        out.append(replace(q, positives=tuple(positives), negatives=negatives))
    n_train = max(sum(q.split == "train" for q in queries), 1)
    return out, {
        "mean_positives_before": before / n_train,
        "mean_positives_after": after / n_train,
        "negatives_dropped": float(dropped),
        "siblings_below_ratio": float(below),
    }


def build_corpus(units: list[dict], tokenizer, max_seq_length: int) -> Corpus:
    """Window của mọi unit, đúng hàm và overlap của `build_dense_index` (`indexing/dense.py`)."""
    overlap = min(_WINDOW_OVERLAP, max_seq_length // 4)
    corpus = Corpus([], {}, [], [], [], [])
    for unit in units:
        row = len(corpus.unit_ids)
        corpus.unit_ids.append(unit["unit_id"])
        corpus.column[unit["unit_id"]] = row
        indices = []
        for text in _unit_windows(unit, tokenizer, max_seq_length, overlap):
            indices.append(len(corpus.window_texts))
            corpus.window_texts.append(text)
            corpus.window_lengths.append(_token_count(tokenizer, text))
            corpus.window_unit.append(row)
        corpus.unit_windows.append(indices)
    return corpus


# ---------------------------------------------------------------------------------------------
# Model và encode


def _load_model(spec: ModelSpec, device: str, path: str | None = None):
    """Nạp encoder từ HF (name + revision) hoặc từ thư mục `last/model` khi resume."""
    from sentence_transformers import SentenceTransformer

    kwargs = {"model_kwargs": {"attn_implementation": spec.attn_implementation}, "device": device}
    if path is not None:
        return SentenceTransformer(path, **kwargs)
    return SentenceTransformer(spec.name, revision=spec.revision, **kwargs)


def prepare_model(model, run: RunConfig) -> None:
    spec, train = run.config.model, run.config.train
    pooling = [module for module in model if type(module).__name__ == "Pooling"]
    if len(pooling) != 1 or pooling[0].pooling_mode != spec.pooling:
        raise DenseTrainingError(f"pooling của model khác YAML ({spec.pooling})")
    if spec.max_seq_length > model.max_seq_length:
        raise DenseTrainingError(
            f"max_seq_length {spec.max_seq_length} vượt giới hạn model {model.max_seq_length}"
        )
    model.max_seq_length = spec.max_seq_length
    if train.gradient_checkpointing:
        model.gradient_checkpointing_enable({"use_reentrant": False})


def _amp_dtype(precision: str, device: torch.device) -> torch.dtype | None:
    if precision == "fp32":
        return None
    if device.type != "cuda":
        raise DenseTrainingError(f"precision {precision} chỉ chạy trên GPU; CPU dùng fp32")
    return torch.float16 if precision == "fp16" else torch.bfloat16


def _features(model, texts: list[str], device: torch.device) -> dict:
    features = model.preprocess(texts)
    return {k: v.to(device) if isinstance(v, torch.Tensor) else v for k, v in features.items()}


def _forward(model, features: dict, amp: torch.dtype | None) -> torch.Tensor:
    with torch.autocast(features["input_ids"].device.type, dtype=amp, enabled=amp is not None):
        return model(features)["sentence_embedding"].float()


def token_chunks(lengths: list[int], budget: int) -> list[list[int]]:
    """Mini-batch GradCache: gom chuỗi gần độ dài, tổng token sau padding không quá `budget`."""
    order = sorted(range(len(lengths)), key=lambda i: (lengths[i], i))
    chunks, chunk, longest = [], [], 0
    for index in order:
        grown = max(longest, lengths[index])
        if chunk and grown * (len(chunk) + 1) > budget:
            chunks.append(chunk)
            chunk, grown = [], lengths[index]
        chunk.append(index)
        longest = grown
    if chunk:
        chunks.append(chunk)
    return chunks


@torch.no_grad()
def encode_texts(model, texts, lengths, device, amp, budget: int) -> torch.Tensor:
    """Encode không gradient theo ngân sách token (`eval.batch_tokens`).

    Không dùng `_length_sorted_batches` của lúc dựng index: kernel tlcn-dense-backbone-check v2
    đo encode toàn corpus theo cách đó đạt đỉnh 14,29 GB trên T4 14,56 GB khi chỉ có model, còn
    trong lúc train optimizer đã chiếm 5,8 GB (mmBERT) đến 11,7 GB (BGE-M3).
    """
    out = None
    for batch in token_chunks(lengths, budget):
        emb = _forward(model, _features(model, [texts[i] for i in batch], device), amp)
        if out is None:
            out = emb.new_empty((len(texts), emb.shape[1]))
        out[batch] = emb
    return out


# ---------------------------------------------------------------------------------------------
# Một bước train


@dataclass
class Batch:
    query_texts: list[str]
    query_lengths: list[int]
    origins: list[str]
    window_texts: list[str]
    window_lengths: list[int]
    window_unit: torch.Tensor
    num_units: int
    positive_mask: torch.Tensor
    neg_type: torch.Tensor
    mask_stats: dict[str, float]


def make_batch(
    queries: list[Query], corpus: Corpus, view: CorpusView, query_lengths: dict[str, int]
) -> Batch:
    pool: dict[str, None] = {}
    for query in queries:
        for uid in (*query.positives, *(item["unit_id"] for item in query.negatives)):
            pool.setdefault(uid)
    unit_ids = list(pool)
    window_texts, window_lengths, window_unit = [], [], []
    for j, uid in enumerate(unit_ids):
        for w in corpus.unit_windows[corpus.column[uid]]:
            window_texts.append(corpus.window_texts[w])
            window_lengths.append(corpus.window_lengths[w])
            window_unit.append(j)
    positives = [list(q.positives) for q in queries]
    neg_type, mask_stats = build_neg_type(
        unit_ids, positives, [list(q.negatives) for q in queries], partial(in_batch_masked, view)
    )
    positive_mask = torch.tensor([[uid in set(pos) for uid in unit_ids] for pos in positives])
    return Batch(
        [q.text for q in queries],
        [query_lengths[q.query_id] for q in queries],
        [q.origin for q in queries],
        window_texts,
        window_lengths,
        torch.tensor(window_unit, dtype=torch.long),
        len(unit_ids),
        positive_mask,
        neg_type,
        mask_stats,
    )


def _phase_start(device: torch.device) -> float:
    if device.type == "cuda":
        torch.cuda.synchronize(device)
        torch.cuda.reset_peak_memory_stats(device)
    return time.monotonic()


def _phase_end(device: torch.device, started: float, name: str, diag: dict) -> None:
    if device.type == "cuda":
        torch.cuda.synchronize(device)
        diag[f"mem_peak_{name}_gb"] = torch.cuda.max_memory_allocated(device) / 2**30
    diag[f"time_{name}_s"] = time.monotonic() - started


def _oom_note(error: Exception, lengths: list[int], idx: list[int], budget) -> None:
    error.add_note(
        f"mini-batch {len(idx)} chuỗi, dài nhất {max(lengths[i] for i in idx)} token, "
        f"ngân sách {budget} token"
    )


def backward_batch(
    model, batch: Batch, temperature, device, amp, scaler, budget, positive_pooling="mean"
):
    """Tính loss của batch và backward vào tham số; GradCache khi `budget` là số nguyên.

    Ghi chẩn đoán vào `result.stats`: số mini-batch, số chuỗi nhiều nhất trong một mini-batch,
    token thật và token sau padding, thời gian và VRAM đỉnh từng pha (encode; loss + encode lại).
    Pha cuối không đặt lại bộ đếm VRAM, nên `max_memory_allocated` đọc sau bước optimizer vẫn
    tính cả pha này.
    """
    window_unit = batch.window_unit.to(device)
    positive_mask = batch.positive_mask.to(device)
    neg_type = batch.neg_type.to(device)

    def loss_of(query_emb, window_emb):
        unit_scores = aggregate_windows(
            cosine_scores(query_emb, window_emb), window_unit, batch.num_units
        )
        return masked_infonce(
            unit_scores, positive_mask, neg_type, temperature, positive_pooling=positive_pooling
        )

    def scaled(loss):
        return scaler.scale(loss) if scaler is not None else loss

    sides = ((batch.query_texts, batch.query_lengths), (batch.window_texts, batch.window_lengths))
    plans = [
        [list(range(len(lengths)))] if budget is None else token_chunks(lengths, budget)
        for _, lengths in sides
    ]
    diag = {
        "gc_chunks": float(sum(len(plan) for plan in plans)),
        "max_chunk_seqs": float(max(len(chunk) for plan in plans for chunk in plan)),
        "real_tokens": float(sum(sum(lengths) for _, lengths in sides)),
        "pad_tokens": float(
            sum(
                max(lengths[i] for i in chunk) * len(chunk)
                for (_, lengths), plan in zip(sides, plans, strict=True)
                for chunk in plan
            )
        ),
    }
    if budget is None:
        started = _phase_start(device)
        reps = [_forward(model, _features(model, texts, device), amp) for texts, _ in sides]
        result = loss_of(*reps)
        scaled(result.loss).backward()
        _phase_end(device, started, "full", diag)
        result.stats.update(diag)
        return result

    # GradCache bước 1: encode không gradient, giữ trạng thái RNG của từng mini-batch.
    from sentence_transformers.base.losses.gradcache import RandContext

    started = _phase_start(device)
    cached = []
    for (texts, lengths), plan in zip(sides, plans, strict=True):
        chunks = []
        rep = None
        for idx in plan:
            features = _features(model, [texts[i] for i in idx], device)
            state = RandContext(*[v for v in features.values() if isinstance(v, torch.Tensor)])
            try:
                with torch.no_grad():
                    emb = _forward(model, features, amp)
            except torch.OutOfMemoryError as error:
                _oom_note(error, lengths, idx, budget)
                raise
            if rep is None:
                rep = emb.new_empty((len(texts), emb.shape[1]))
            rep[idx] = emb
            chunks.append((idx, features, state))
        cached.append((rep.detach().requires_grad_(), chunks, lengths))
    _phase_end(device, started, "encode", diag)
    # Bước 2: loss trên embedding, lấy gradient theo embedding.
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    started = time.monotonic()
    result = loss_of(cached[0][0], cached[1][0])
    scaled(result.loss).backward()
    # Bước 3: encode lại có gradient từng mini-batch, nối gradient đã cache.
    for rep, chunks, lengths in cached:
        for idx, features, state in chunks:
            try:
                with state:
                    emb = _forward(model, features, amp)
                torch.dot(emb.flatten(), rep.grad[idx].flatten()).backward()
            except torch.OutOfMemoryError as error:
                _oom_note(error, lengths, idx, budget)
                raise
    _phase_end(device, started, "reencode", diag)
    result.stats.update(diag)
    return result


# ---------------------------------------------------------------------------------------------
# Đánh giá dev


def _ranked_units(
    model, corpus, window_emb, window_unit, queries, lengths, max_len, k, device, amp, budget
):
    ranked: dict[str, list[str]] = {}
    accepted = [q for q in queries if lengths[q.query_id] <= max_len]
    for q in queries:
        ranked[q.query_id] = []  # query quá dài bị từ chối như runtime: tính là trượt
    for start in range(0, len(accepted), 64):
        part = accepted[start : start + 64]
        query_emb = encode_texts(
            model,
            [q.text for q in part],
            [lengths[q.query_id] for q in part],
            device,
            amp,
            budget,
        )
        unit_scores = aggregate_windows(
            cosine_scores(query_emb, window_emb), window_unit, len(corpus.unit_ids)
        )
        top = unit_scores.topk(min(k, len(corpus.unit_ids)), dim=1).indices.tolist()
        for q, row in zip(part, top, strict=True):
            ranked[q.query_id] = [corpus.unit_ids[j] for j in row]
    return ranked


def article_ranking(units: list[str], article_of: dict[str, str | None]) -> list[str]:
    """Điều theo thứ tự xuất hiện đầu tiên trong danh sách unit; unit không có Điều (phụ lục) bị bỏ."""
    return list(dict.fromkeys(a for u in units if (a := article_of.get(u))))


def evaluate_dev(
    model, corpus, queries, lengths, ks, max_len, device, amp, budget, article_of=None
) -> dict:
    """recall@k, MRR@10 dense trên toàn corpus, theo origin (`evaluation/retrieval_metrics`).

    Có `article_of` (unit -> khóa Điều) thì thêm `article_recall@10` và `article_mrr`: gold là các Điều của
    positive, như cách bộ test chấm (Article Recall@10)."""
    was_training = model.training
    model.eval()
    window_emb = encode_texts(
        model, corpus.window_texts, corpus.window_lengths, device, amp, budget
    )
    window_unit = torch.tensor(corpus.window_unit, dtype=torch.long, device=window_emb.device)
    ranked = _ranked_units(
        model,
        corpus,
        window_emb,
        window_unit,
        queries,
        lengths,
        max_len,
        max(ks),
        device,
        amp,
        budget,
    )
    model.train(was_training)
    metrics = {}
    for origin in DEV_ORIGINS:
        rows = [q for q in queries if q.origin == origin]
        if not rows:
            continue
        values = {f"recall@{k}": [] for k in ks} | {"mrr": []}
        if article_of is not None:
            values |= {f"article_recall@{k}": [] for k in ks} | {"article_mrr": []}
        for q in rows:
            gold = set(q.positives)
            if article_of is not None:
                gold_articles = {a for u in q.positives if (a := article_of.get(u))}
                ranked_articles = article_ranking(ranked[q.query_id], article_of)
                if gold_articles:  # positive chỉ ở phụ lục thì không có Điều để chấm
                    for k in ks:
                        values[f"article_recall@{k}"].append(
                            _recall(ranked_articles, gold_articles, k)["value"]
                        )
                    values["article_mrr"].append(
                        _mrr(ranked_articles, gold_articles, MRR_CUTOFF)["value"]
                    )
            for k in ks:
                values[f"recall@{k}"].append(_recall(ranked[q.query_id], gold, k)["value"])
            values["mrr"].append(_mrr(ranked[q.query_id], gold, MRR_CUTOFF)["value"])
        metrics[origin] = {name: float(np.mean(v)) for name, v in values.items() if v}
        metrics[origin]["n"] = float(len(rows))
        metrics[origin]["rejected"] = float(sum(lengths[q.query_id] > max_len for q in rows))
    return metrics


def significant_gain(key: list[float], ref: list[float], min_delta: float) -> bool:
    """Early stopping: `key` (ba số đầu của khóa chọn) hơn `ref` theo thứ tự từ điển và ít nhất một số tăng
    quá `min_delta`. `ref` là mốc ở lần cải thiện đáng kể gần nhất, nên tăng nhỏ dồn lại vẫn được tính."""
    new = key[:3]
    return new > ref and max(n - r for n, r in zip(new, ref, strict=True)) > min_delta


def selection_key(
    metrics: dict,
    step: int,
    select_origin: str = "OFFICIAL_QA",
    select_level: str = "unit",
    select_k: int = 10,
) -> list[float]:
    """Khóa chọn: (recall@10 chọn, MRR OFFICIAL, recall@10 SYNTHETIC, -bước). `select_origin` dạng
    "A" hoặc "A+B": trung bình đều recall@10 của các nhóm dev nêu tên (macro, không theo số câu).
    `select_level` "article" dùng recall/MRR cấp Điều (cần `article_of` ở `evaluate_dev`) thay cấp unit."""
    prefix = "article_" if select_level == "article" else ""
    recall, mrr = f"{prefix}recall@{select_k}", f"{prefix}mrr"
    official = metrics.get("OFFICIAL_QA", {})
    synthetic = metrics.get("SYNTHETIC", {})
    groups = select_origin.split("+")
    primary = sum(metrics.get(g, {}).get(recall, 0.0) for g in groups) / len(groups)
    return [
        primary,
        official.get(mrr, 0.0),
        synthetic.get(recall, 0.0),
        -float(step),
    ]


def guard_ok(
    metrics: dict,
    baseline: dict,
    select_origin: str,
    select_level: str,
    guard_k: int | None,
    margin: float,
) -> bool:
    """Tiêu chí phụ: recall ở độ sâu `guard_k` (trung bình các nhóm của `select_origin`) không thấp hơn
    lần eval đầu (chưa train) quá `margin`. `guard_k` null: luôn đạt."""
    if guard_k is None:
        return True
    name = f"{'article_' if select_level == 'article' else ''}recall@{guard_k}"
    groups = select_origin.split("+")

    def score(values: dict) -> float:
        return sum(values.get(g, {}).get(name, 0.0) for g in groups) / len(groups)

    return score(metrics) >= score(baseline) - margin - 1e-9


PROGRESS_EVERY = (
    5  # in một dòng tiến độ train mỗi 5 bước (stdout, hiện trực tiếp ở Logs của Kaggle)
)


def dev_line(step: int, epoch: float, metrics: dict, state: dict, patience: int | None) -> str:
    """Một dòng tóm tắt sau mỗi lần eval dev: số hiện tại, best, và bộ đếm early stopping."""
    official = metrics.get("OFFICIAL_QA", {})
    synthetic = metrics.get("SYNTHETIC", {})
    best = state["best"]
    best_official = best["metrics"].get("OFFICIAL_QA", {}).get("recall@10", 0.0)
    source_part = source_best = ""
    if "SOURCE_QA" in metrics:  # chỉ có khi cấu hình dùng dev phụ
        source_part = f" | SOURCE recall@10 {metrics['SOURCE_QA'].get('recall@10', 0.0):.3f}"
        source_best = (
            f", SOURCE {best['metrics'].get('SOURCE_QA', {}).get('recall@10', 0.0):.3f}"
            f", khóa chọn {best['key'][0]:.3f}"
        )
    article_part = ""
    for name, group in (("OFFICIAL", official), ("SOURCE", metrics.get("SOURCE_QA", {}))):
        if "article_recall@10" in group:  # chỉ có khi trainer truyền article_of
            article_part += (
                f" | {name} cấp Điều recall@10 {group['article_recall@10']:.3f}"
                f" @100 {group.get('article_recall@100', 0.0):.3f}"
                f" mrr {group.get('article_mrr', 0.0):.3f}"
            )
    return (
        f"[dev] bước {step} | epoch {epoch:.2f}"
        f" | OFFICIAL recall@10 {official.get('recall@10', 0.0):.3f} mrr {official.get('mrr', 0.0):.3f}"
        f"{article_part}"
        f"{source_part}"
        f" | SYNTHETIC recall@10 {synthetic.get('recall@10', 0.0):.3f}"
        f" | best bước {best['step']} (OFFICIAL recall@10 {best_official:.3f}{source_best})"
        f" | chưa cải thiện {state['evals_since_improvement']}/{patience if patience is not None else '-'}"
    )


# ---------------------------------------------------------------------------------------------
# Checkpoint và resume


def _resume_key(record: dict) -> str:
    """sha256 của config đã phân giải, bỏ ba giá trị vận hành của từng phiên: output_dir (phiên
    resume có thể ghi ra thư mục khác), data.root (đường dẫn mount; dữ liệu kiểm bằng sha256 riêng)
    và train.time_budget_hours (ngân sách của phiên)."""
    resolved = json.loads(json.dumps(record["resolved"]))
    resolved.pop("output_dir")
    resolved["config"]["train"].pop("time_budget_hours")
    resolved["config"]["data"].pop("root")
    resolved["config"]["data"].pop("extra_dev_root")
    canonical = json.dumps(resolved, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _rng_state() -> dict:
    return {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
        "cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else [],
    }


def _set_rng_state(state: dict) -> None:
    """Generator CPU và CUDA chỉ nhận ByteTensor trên CPU (`check_rng_state`, ATen Generator.h),
    còn `torch.load(map_location="cuda")` lúc resume đã chuyển các tensor này sang GPU."""
    random.setstate(state["python"])
    np.random.set_state(state["numpy"])
    torch.set_rng_state(state["torch"].cpu())
    if state["cuda"]:
        torch.cuda.set_rng_state_all([s.cpu() for s in state["cuda"]])


def _replace_dir(tmp: Path, final: Path) -> None:
    """Thay thư mục gần như nguyên tử: phiên bị dừng giữa lúc lưu vẫn còn bản cũ hoặc bản mới."""
    old = final.with_name(final.name + ".old")
    if old.exists():
        shutil.rmtree(old)
    if final.exists():
        final.rename(old)
    tmp.rename(final)
    if old.exists():
        shutil.rmtree(old)


def _remove_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


def checkpoint_dir(root: Path, name: str) -> Path | None:
    """`name/`, hoặc `name.old/` khi phiên bị ngắt giữa hai lệnh rename của `_replace_dir`."""
    for candidate in (root / name, root / f"{name}.old"):
        if candidate.is_dir():
            return candidate
    return None


def sweep_leftovers(out: Path) -> None:
    """Xóa phần dư của lần lưu bị ngắt: `*.tmp` chưa hoàn chỉnh và `*.old` khi bản mới đã có.

    `X.old` đứng một mình là bản duy nhất còn lại (xem `checkpoint_dir`), nên được giữ.
    """
    for name in ("last", "best"):
        _remove_dir(out / f"{name}.tmp")
        if (out / name).is_dir():
            _remove_dir(out / f"{name}.old")


def drop_resume_state(out: Path) -> None:
    """Lượt đã kết thúc (COMPLETED, EARLY_STOPPED) không resume được nữa: bỏ optimizer.pt.

    Đây là file lớn nhất của `last/` (AdamW giữ hai tensor fp32 cho mỗi tham số). `last/model`
    và `trainer_state.json` ở lại: `best/` là checkpoint được chọn, trainer_state làm bằng chứng
    và để lần resume nhầm bị từ chối.
    """
    (out / "last" / "optimizer.pt").unlink(missing_ok=True)


def _save_model(model, path: Path) -> None:
    """Lưu model rồi trả lại chế độ train/eval như trước khi lưu.

    `SentenceTransformer.save` (5.7.0) sinh model card khi model gốc chưa có card (như mmBERT); lúc
    đó nó chạy `encode()` trên câu mẫu, và `encode()` gọi `eval()`. Không trả lại thì phần còn lại
    của lượt train chạy ở eval: gradient checkpointing tắt (smoke 2: mmBERT 13 GB thay vì 6,6 GB)
    và dropout tắt.
    """
    was_training = model.training
    model.save(str(path))
    model.train(was_training)


def save_last(out: Path, model, optimizer, scheduler, scaler, state: dict) -> None:
    tmp = out / "last.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    _save_model(model, tmp / "model")
    torch.save(
        {
            "optimizer": optimizer.state_dict(),
            "scheduler": scheduler.state_dict(),
            "scaler": scaler.state_dict() if scaler is not None else None,
            "rng": _rng_state(),
        },
        tmp / "optimizer.pt",
    )
    (tmp / "trainer_state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _replace_dir(tmp, out / "last")


def save_best(out: Path, model) -> None:
    tmp = out / "best.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    _save_model(model, tmp)
    _replace_dir(tmp, out / "best")


def _truncate_metrics(path: Path, step: int) -> list[dict]:
    """Bỏ các dòng ghi sau lần lưu last/ (bước đó sẽ chạy lại); trả các dòng dev còn giữ."""
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    kept = [row for row in rows if row["step"] <= step]
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept), encoding="utf-8"
    )
    return [row for row in kept if row["split"] == "dev"]


def _prepare_resume(resume_from: Path, out: Path, record: dict, inputs_sha: dict) -> dict:
    last = checkpoint_dir(resume_from, "last")
    if last is None:
        raise DenseTrainingError(f"{resume_from} không có last/ để resume")
    state = json.loads((last / "trainer_state.json").read_text(encoding="utf-8"))
    if state["format"] != STATE_FORMAT:
        raise DenseTrainingError(f"trainer_state format {state['format']} không hỗ trợ")
    if state["resume_key"] != _resume_key(record):
        raise DenseTrainingError("config khác lượt đang resume (YAML, seed, lr hoặc temperature)")
    if state["inputs_sha256"] != inputs_sha:
        raise DenseTrainingError("dữ liệu đầu vào khác lượt đang resume")
    # RUNNING: phiên trước bị ngắt (ví dụ Kaggle dừng ở 12 giờ) sau lần lưu last/ gần nhất.
    if state["status"] not in ("RUNNING", "PAUSED", "MAX_STEPS"):
        raise DenseTrainingError(f"lượt trước đã kết thúc ({state['status']}), không resume")
    if resume_from.resolve() != out.resolve():
        out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise DenseTrainingError(f"{out} phải rỗng khi resume từ thư mục khác")
        shutil.copy2(resume_from / "metrics.jsonl", out / "metrics.jsonl")
        best = checkpoint_dir(resume_from, "best")
        if best is not None:
            shutil.copytree(best, out / "best")
    return state


# ---------------------------------------------------------------------------------------------
# Vòng train


def _seed_all(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def epoch_order(n: int, seed: int, epoch: int) -> list[int]:
    order = list(range(n))
    random.Random(seed * 1_000_003 + epoch).shuffle(order)
    return order


def _decay_groups(model, weight_decay: float) -> list[dict]:
    decay, no_decay = [], []
    for param in model.parameters():
        if param.requires_grad:
            (decay if param.ndim >= 2 else no_decay).append(param)
    return [
        {"params": decay, "weight_decay": weight_decay},
        {"params": no_decay, "weight_decay": 0.0},
    ]


def optimizer_step(parameters, optimizer, scheduler, scaler, max_grad_norm) -> tuple[float, bool]:
    """Unscale, clip grad, bước optimizer; chỉ tiến lịch lr khi optimizer thực sự chạy.

    GradScaler bỏ qua `optimizer.step()` khi gradient có inf/NaN và khi đó `update()` giảm hệ số
    (backoff); hệ số không giảm nghĩa là bước đã chạy. Như `Trainer` của transformers 4.57.6
    (`if not self.accelerator.optimizer_step_was_skipped: self.lr_scheduler.step()`), bước bị bỏ
    qua không tiến lịch lr, để warmup và decay tính theo số lần cập nhật thật.
    Trả (grad_norm trước clip, có bị bỏ qua không).
    """
    if scaler is not None:
        scaler.unscale_(optimizer)
    grad_norm = float(torch.nn.utils.clip_grad_norm_(parameters, max_grad_norm))
    if scaler is not None:
        scale_before = scaler.get_scale()
        scaler.step(optimizer)
        scaler.update()
        skipped = scaler.get_scale() < scale_before
    else:
        optimizer.step()
        skipped = False
    if not skipped:
        scheduler.step()
    optimizer.zero_grad(set_to_none=True)
    return grad_norm, skipped


@dataclass
class Prepared:
    model: object
    corpus: Corpus
    view: CorpusView
    lengths: dict[str, int]
    train_rows: list[Query]
    dev_rows: list[Query]
    dropped: set[str]
    dropped_negatives: dict[str, int] = field(default_factory=dict)


def repeat_official(train_rows: list[Query], repeat: int) -> list[Query]:
    """Thêm `repeat - 1` bản lặp của mỗi câu OFFICIAL_QA vào cuối danh sách train (thứ tự epoch do seed xáo)."""
    return train_rows + [q for q in train_rows if q.origin == "OFFICIAL_QA"] * (repeat - 1)


def prepare_run(run: RunConfig, paths: dict[str, Path], device, model_dir=None) -> Prepared:
    """Nạp dữ liệu đã kiểm sha256, model và window toàn corpus; dùng chung cho train và đo bộ nhớ."""
    cfg = run.config
    units = _read_jsonl(paths["units"])
    view = build_view(units, _read_jsonl(paths["metadata"]), _read_jsonl(paths["graph_edges"]))
    rows = _read_jsonl(paths["pairs"])
    if "extra_dev" in paths:  # gộp trước khi parse để query_id trùng giữa hai file bị từ chối
        rows += _read_jsonl(paths["extra_dev"])
    queries = parse_queries(rows, set(view.units))
    queries, dropped_negatives = drop_negatives(queries, cfg.data.drop_negative_types)
    if cfg.data.positive_level == "article":
        queries, expansion = expand_article_positives(
            queries,
            view,
            cfg.data.article_positive_cap,
            cfg.data.article_sibling_order,
            cfg.data.article_sibling_min_ratio,
        )
        print(f"[data] positive cấp Điều: {expansion}", flush=True)
    model = _load_model(cfg.model, str(device), model_dir)
    prepare_model(model, run)
    model.train()
    max_len = cfg.model.max_seq_length
    for name, budget in (
        ("train.gradcache_mini_batch_tokens", cfg.train.gradcache_mini_batch_tokens),
        ("eval.batch_tokens", cfg.eval.batch_tokens),
    ):
        if budget is not None and budget < max_len:
            raise DenseTrainingError(f"{name} {budget} nhỏ hơn max_seq_length {max_len}")
    corpus = build_corpus(units, model.tokenizer, max_len)
    lengths = {q.query_id: _token_count(model.tokenizer, q.text) for q in queries}
    # Query dài hơn max_seq_length: runtime từ chối, nên bỏ khỏi train và tính trượt ở dev.
    dropped = {q.query_id for q in queries if q.split == "train" and lengths[q.query_id] > max_len}
    train_rows = [q for q in queries if q.split == "train" and q.query_id not in dropped]
    # Lặp câu OFFICIAL_QA train (cùng văn phong với test, số lượng ít) trong mỗi epoch; 1 = không lặp.
    train_rows = repeat_official(train_rows, cfg.data.official_train_repeat)
    dev_rows = [q for q in queries if q.split == "dev"]
    if not train_rows or not dev_rows:
        raise DenseTrainingError("cần cả câu train và câu dev")
    return Prepared(model, corpus, view, lengths, train_rows, dev_rows, dropped, dropped_negatives)


def train(
    run: RunConfig,
    record: dict,
    *,
    max_steps: int | None = None,
    resume_from: str | Path | None = None,
    device: str | None = None,
    resume_lr: float | None = None,
    halve_lr_after_two_evals: bool = False,
) -> dict:
    """Chạy (hoặc resume) một lượt; trả trạng thái cuối (`status`, `best`, ...)."""
    from transformers import get_constant_schedule_with_warmup, get_linear_schedule_with_warmup

    started = time.monotonic()
    cfg = run.config
    if (resume_lr is not None or halve_lr_after_two_evals) and resume_from is None:
        raise DenseTrainingError("lịch LR plateau chỉ dùng khi resume từ checkpoint")
    if (halve_lr_after_two_evals or resume_lr is not None) and cfg.train.max_epochs is not None:
        raise DenseTrainingError("lịch LR plateau chỉ áp dụng cho lịch hằng sau warmup")
    out = Path(run.output_dir)
    device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
    amp = _amp_dtype(cfg.train.precision, device)
    paths = verified_inputs(run)
    inputs_sha = {key: _sha256(path) for key, path in sorted(paths.items())}

    resume_from = Path(resume_from) if resume_from is not None else None
    if resume_from is None and out.exists() and any(out.iterdir()):
        raise DenseTrainingError(f"{out} đã có dữ liệu; dùng --resume-from hoặc thư mục mới")
    state = _prepare_resume(resume_from, out, record, inputs_sha) if resume_from else None
    last_dir = checkpoint_dir(resume_from, "last") if state else None
    if state:
        sweep_leftovers(out)

    _seed_all(run.seed)
    model_dir = str(last_dir / "model") if state else None
    prep = prepare_run(run, paths, device, model_dir)
    model, corpus, view, lengths = prep.model, prep.corpus, prep.view, prep.lengths
    train_rows, dev_rows, dropped = prep.train_rows, prep.dev_rows, prep.dropped
    max_len = cfg.model.max_seq_length

    batch_size = cfg.train.batch_queries
    steps_per_epoch = math.ceil(len(train_rows) / batch_size)
    optimizer = torch.optim.AdamW(_decay_groups(model, cfg.train.weight_decay), lr=run.lr)
    if (
        cfg.train.max_epochs is None
    ):  # train tới bão hòa: không biết tổng bước nên lr giữ hằng sau warmup
        total_steps, warmup_steps = None, cfg.train.warmup_steps
        scheduler = get_constant_schedule_with_warmup(optimizer, warmup_steps)
    else:
        total_steps = cfg.train.max_epochs * steps_per_epoch
        warmup_steps = math.ceil(cfg.train.warmup_ratio * total_steps)
        scheduler = get_linear_schedule_with_warmup(optimizer, warmup_steps, total_steps)
    scaler = torch.amp.GradScaler(device.type) if amp == torch.float16 else None

    if state is None:
        state = {
            "format": STATE_FORMAT,
            "resume_key": _resume_key(record),
            "inputs_sha256": inputs_sha,
            "status": "RUNNING",
            "step": 0,
            "epoch": 0,
            "batch_in_epoch": 0,
            "best": None,
            "evals_since_improvement": 0,
            "plateau_ref": None,
            "dev_history": [],
            "sessions": [],
        }
        dev_rows_kept: list[dict] = []
    else:
        resumed = torch.load(last_dir / "optimizer.pt", map_location=device, weights_only=False)
        optimizer.load_state_dict(resumed["optimizer"])
        scheduler.load_state_dict(resumed["scheduler"])
        if scaler is not None:
            scaler.load_state_dict(resumed["scaler"])
        _set_rng_state(resumed["rng"])
        dev_rows_kept = _truncate_metrics(out / "metrics.jsonl", state["step"])
        state["status"] = "RUNNING"
    if state.get("lr_control") and cfg.train.max_epochs is not None:
        raise DenseTrainingError("checkpoint LR plateau không dùng lịch giảm tuyến tính")
    configure_lr_control(
        state, optimizer, scheduler, enabled=halve_lr_after_two_evals, resume_lr=resume_lr
    )
    if resume_lr is not None:
        state.pop("saved_at_step", None)  # LR optimizer đã đổi, phải lưu lại đầy đủ.
    if state.get("lr_control"):
        out.mkdir(parents=True, exist_ok=True)
        record["lr_control"] = json.loads(json.dumps(state["lr_control"]))
        print("[lr_control] " + json.dumps(state["lr_control"], ensure_ascii=False), flush=True)
        (out / "resume_lr_receipt.json").write_text(
            json.dumps(
                {
                    "status": "APPLIED",
                    "step": state["step"],
                    "resume_key": state["resume_key"],
                    "inputs_sha256": inputs_sha,
                    "control": state["lr_control"],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    session = {
        "started_step": state["step"],
        "max_steps": max_steps,
        "resumed": resume_from is not None,
    }
    state["sessions"].append(session)

    corpus_stats = window_stats(torch.tensor(corpus.window_unit), len(corpus.unit_ids))
    record_extra = {
        "config": record,
        "dropped_train_queries": sorted(dropped),
        "dropped_negatives": prep.dropped_negatives,
        "n_train": len(train_rows),
        "n_dev": {o: sum(q.origin == o for q in dev_rows) for o in DEV_ORIGINS},
        "corpus_windows": {"n_windows": len(corpus.window_texts), **corpus_stats},
        "schedule": {
            "steps_per_epoch": steps_per_epoch,
            "total_steps": total_steps,
            "warmup_steps": warmup_steps,
        },
        "device": _device_info(device),
    }
    budget_s = cfg.train.time_budget_hours * 3600 if cfg.train.time_budget_hours else None
    every = cfg.eval.every_steps

    def hyper() -> dict:
        return {
            "seed": run.seed,
            "lr_peak": run.lr,
            "lr_current": scheduler.get_last_lr()[0],
            "temperature": run.temperature,
            "batch_queries": batch_size,
            "weight_decay": cfg.train.weight_decay,
            "max_grad_norm": cfg.train.max_grad_norm,
            "precision": cfg.train.precision,
            "gradient_checkpointing": cfg.train.gradient_checkpointing,
            "gradcache_mini_batch_tokens": cfg.train.gradcache_mini_batch_tokens,
            "max_seq_length": max_len,
            "amp_scale": scaler.get_scale() if scaler is not None else None,
            **record_extra["schedule"],
        }

    def checkpoint(status: str) -> None:
        state["status"] = status
        state["hyper"] = hyper()
        if state.get("saved_at_step") == state["step"] and (out / "last").exists():
            # Model và optimizer đã lưu ở bước này; chỉ ghi lại trạng thái.
            (out / "last" / "trainer_state.json").write_text(
                json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            return
        state["saved_at_step"] = state["step"]
        save_last(out, model, optimizer, scheduler, scaler, state)

    def run_eval(logger: MetricsLogger) -> bool:
        """Đánh giá dev; trả True nếu early stopping yêu cầu dừng."""
        step = state["step"]
        metrics = evaluate_dev(
            model,
            corpus,
            dev_rows,
            lengths,
            cfg.eval.ks,
            max_len,
            device,
            amp,
            cfg.eval.batch_tokens,
            article_of=prep.view.article,
        )
        epoch = step / steps_per_epoch
        for origin, values in metrics.items():
            logger.log(step, "dev", values, origin=origin, epoch=epoch)
        key = selection_key(
            metrics, step, cfg.eval.select_origin, cfg.eval.select_level, cfg.eval.select_k
        )
        state["dev_history"].append({"step": step, "metrics": metrics})
        eligible = guard_ok(
            metrics,
            state["dev_history"][0]["metrics"],
            cfg.eval.select_origin,
            cfg.eval.select_level,
            cfg.eval.select_guard_k,
            cfg.eval.select_guard_margin,
        )
        best = state["best"]
        best_eligible = best is None or best.get("eligible", True)
        if best is None or (eligible and (not best_eligible or key > best["key"])):
            state["best"] = {"step": step, "key": key, "metrics": metrics, "eligible": eligible}
            save_best(out, model)
        # Chọn best theo khóa đầy đủ (luật đã khóa); bộ đếm patience chỉ reset khi cải thiện đáng kể.
        ref = state["plateau_ref"]
        improved = ref is None or significant_gain(key, ref, cfg.train.early_stopping_min_delta)
        if improved:
            state["plateau_ref"] = key[:3]
            state["evals_since_improvement"] = 0
        else:
            state["evals_since_improvement"] += 1
        lr_event = step_lr_control(state, optimizer, scheduler, improved=improved)
        if lr_event:
            print("[lr_control] " + json.dumps(lr_event, ensure_ascii=False), flush=True)
        patience = cfg.train.early_stopping_patience
        print(dev_line(step, epoch, metrics, state, patience), flush=True)
        return patience is not None and state["evals_since_improvement"] >= patience

    with MetricsLogger(out) as logger:
        logger._dev.extend(  # đường cong dev của các phiên trước, để receipt đủ cả lượt
            {k: row[k] for k in ("step", "name", "value", "origin") if k in row}
            for row in dev_rows_kept
        )
        logger.log_config(record | {"hyper": hyper()})
        orders: dict[int, list[int]] = {}
        if state["step"] == 0 and not state["dev_history"] and run_eval(logger):
            state["status"] = "EARLY_STOPPED"
        while state["status"] == "RUNNING":
            if total_steps is not None and state["step"] >= total_steps:
                state["status"] = "COMPLETED"
                break
            if max_steps is not None and state["step"] >= max_steps:
                state["status"] = "MAX_STEPS"
                break
            if budget_s is not None and time.monotonic() - started >= budget_s:
                state["status"] = "PAUSED"
                break
            if state["epoch"] not in orders:
                orders.clear()
                orders[state["epoch"]] = epoch_order(len(train_rows), run.seed, state["epoch"])
            order = orders[state["epoch"]]
            start = state["batch_in_epoch"] * batch_size
            picked = [train_rows[i] for i in order[start : start + batch_size]]
            step_started = time.monotonic()
            batch = make_batch(picked, corpus, view, lengths)
            result = backward_batch(
                model,
                batch,
                run.temperature,
                device,
                amp,
                scaler,
                cfg.train.gradcache_mini_batch_tokens,
                "lse" if cfg.data.positive_level == "article" else "mean",
            )
            lr_used = scheduler.get_last_lr()[0]
            grad_norm, skipped = optimizer_step(
                model.parameters(), optimizer, scheduler, scaler, cfg.train.max_grad_norm
            )

            state["step"] += 1
            state["batch_in_epoch"] += 1
            if state["batch_in_epoch"] >= steps_per_epoch:
                state["epoch"] += 1
                state["batch_in_epoch"] = 0
            step = state["step"]
            values = {
                "loss": result.loss.item(),
                "lr": lr_used,
                "temperature": run.temperature,
                "step_time_s": time.monotonic() - step_started,
                "amp_skipped": float(skipped),
                **result.stats,
                **batch.mask_stats,
                **window_stats(batch.window_unit, batch.num_units),
            }
            if math.isfinite(grad_norm):
                values["grad_norm"] = grad_norm
            if device.type == "cuda":
                # Đỉnh của bước: pha encode (bộ đếm riêng) và pha encode lại + bước optimizer.
                values["cuda_max_mem_gb"] = max(
                    result.stats.get("mem_peak_encode_gb", 0.0),
                    torch.cuda.max_memory_allocated(device) / 2**30,
                )
            epoch = step / steps_per_epoch
            logger.log(step, "train", values, epoch=epoch)
            for origin, loss in group_mean(result.per_query, result.valid, batch.origins).items():
                logger.log(step, "train", {"loss": loss}, origin=origin, epoch=epoch)
            if step % PROGRESS_EVERY == 0:
                used_h = (time.monotonic() - started) / 3600
                limit = f"/{budget_s / 3600:.1f}h" if budget_s else ""
                print(
                    f"[train] bước {step} | epoch {epoch:.2f}"
                    f" | loss {values['loss']:.4f} | top1 {values.get('top1_acc', float('nan')):.2f}"
                    f" | bag_top1 {values.get('bag_top1_acc', float('nan')):.2f}"
                    f" | lr {lr_used:.2e} | grad_norm {grad_norm:.1f}"
                    f" | {values['step_time_s']:.1f}s/bước | phiên {used_h:.2f}h{limit}"
                    f" | eval kế tiếp ở bước {(step // every + 1) * every}",
                    flush=True,
                )

            if step % every == 0 or step == total_steps:
                if run_eval(logger):
                    state["status"] = "EARLY_STOPPED"
                else:
                    checkpoint("RUNNING")

        if state["status"] in ("COMPLETED", "EARLY_STOPPED"):
            if state["dev_history"][-1]["step"] != state["step"]:
                run_eval(logger)  # bước cuối chưa được đánh giá
            logger.log(state["best"]["step"], "dev", {"selected": 1.0})
        # Điền phiên trước khi lưu để trainer_state.json cũng có ended_step, status, elapsed_s.
        session["ended_step"] = state["step"]
        session["status"] = state["status"]
        session["elapsed_s"] = round(time.monotonic() - started, 1)
        checkpoint(state["status"])
        if state["status"] in ("COMPLETED", "EARLY_STOPPED"):
            drop_resume_state(out)
        logger.write_receipt(
            paths,
            seed=run.seed,
            extra=record_extra
            | {
                "status": state["status"],
                "best": state["best"],
                "sessions": state["sessions"],
                "hyper": state["hyper"],
            },
        )
    return state


def _device_info(device: torch.device) -> dict:
    if device.type != "cuda":
        return {"type": device.type}
    props = torch.cuda.get_device_properties(device)
    return {
        "type": "cuda",
        "name": props.name,
        "total_memory_gb": round(props.total_memory / 2**30, 2),
        "device_count": torch.cuda.device_count(),
        "cuda": torch.version.cuda,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Train dense bi-encoder theo YAML (lưới 2 x 2)")
    parser.add_argument("--config", required=True, help="YAML của một ô, ví dụ c1_mmbert_dpr.yaml")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--lr", type=float, required=True)
    parser.add_argument("--temperature", type=float, required=True)
    parser.add_argument("--output-dir")
    parser.add_argument("--data-root", help="đường dẫn gói dữ liệu, ghi đè data.root của YAML")
    parser.add_argument("--extra-dev-root", help="mount gói dev phụ, ghi đè data.extra_dev_root")
    parser.add_argument(
        "--time-budget-hours", type=float, help="ghi đè train.time_budget_hours của YAML"
    )
    parser.add_argument("--resume-from", help="thư mục output của phiên trước (có last/)")
    parser.add_argument("--resume-lr", type=float, help="giảm LR sau khi nạp optimizer khi resume")
    parser.add_argument(
        "--halve-lr-after-two-evals",
        action="store_true",
        help="giảm LR một nửa sau hai lượt dev liên tiếp không cải thiện",
    )
    parser.add_argument("--max-steps", type=int, help="chỉ cho smoke: dừng ở bước này, lưu last/")
    args = parser.parse_args(argv)
    run, record = resolve_run(
        args.config,
        seed=args.seed,
        lr=args.lr,
        temperature=args.temperature,
        output_dir=args.output_dir,
        data_root=args.data_root,
        extra_dev_root=args.extra_dev_root,
        time_budget_hours=args.time_budget_hours,
    )
    if args.max_steps is not None:
        record["cli_overrides"]["max_steps"] = args.max_steps
    state = train(
        run,
        record,
        max_steps=args.max_steps,
        resume_from=args.resume_from,
        resume_lr=args.resume_lr,
        halve_lr_after_two_evals=args.halve_lr_after_two_evals,
    )
    print(
        json.dumps(
            {"status": state["status"], "step": state["step"], "best": state["best"]},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
