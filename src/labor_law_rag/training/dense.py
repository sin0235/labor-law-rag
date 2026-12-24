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
import collections
import gc
import hashlib
import json
import math
import random
import re
import shutil
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import torch

from labor_law_rag.evaluation.retrieval_metrics import _mrr, _recall
from labor_law_rag.evaluation.train_mining import CorpusView, build_view, in_batch_masked, same_text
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
from labor_law_rag.training.pipeline_dev import DevPipeline, load_dev_pipeline
from labor_law_rag.training.pipeline_dev import evaluate as evaluate_pipeline

DEV_ORIGINS = ("OFFICIAL_QA", "SOURCE_QA", "SYNTHETIC")
# Câu hỏi thật từ bộ dữ liệu công khai ngoài đề tài, gold đã khớp sang unit của corpus; chỉ train, không làm dev.
TRAIN_ONLY_ORIGINS = ("EXTERNAL_QA",)
MASK_DEPTH_MARGIN = 128  # lấy thêm xếp hạng để sau khi bỏ unit mask vẫn đủ độ sâu max(ks)
VALIDITY_FILE = "corpus/validity.jsonl"  # hiệu lực theo unit trong gói (make_train_package.py)
ARTICLE_DEPTH_FACTOR = 8  # hệ số lấy dư unit khi gộp Điều để đủ max(ks) Điều phân biệt
MRR_CUTOFF = 10  # MRR@10 như bảng eval
STATE_FORMAT = 2
# N_DENSE đào ở lần eval gần nhất (`mine_dense_negatives`), để phiên resume dùng lại đúng negative đó.
MINED_FILE = "mined_negatives.json"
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
    # unit của Điều gold đã thấy (dev_b): bỏ khỏi xếp hạng khi đánh giá dev (chấm kiểu lọc), không phải negative khi train
    mask: tuple[str, ...] = ()
    # unit của Điều gần trùng văn bản với Điều gold (alias) -> một unit của Điều gold tương ứng; khi đánh giá dev, truy hồi
    # được alias thì tính là truy hồi đúng Điều gold (không phải positive khi train)
    credit: tuple[tuple[str, str], ...] = ()
    # ngày hỏi (`query_time`); khi gói có `data.validity`, unit không còn hiệu lực tại ngày này bị bỏ khỏi xếp hạng dev
    # và không được đào làm N_DENSE (như bộ chấm v2 `eval_retrieval.py`); câu không có ngày thì không lọc
    time: str | None = None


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
        if not data.extra_dev_root:
            raise DenseTrainingError("data.pairs_extra đặt mà thiếu extra_dev_root (mount gói phụ)")
        pairs_extra = Path(data.extra_dev_root) / data.pairs_extra
        if _sha256(pairs_extra) != data.pairs_extra_sha256:
            raise DenseTrainingError(f"lệch sha256 so với YAML: {data.pairs_extra}")
        paths["pairs"] = pairs_extra
    if data.exclude_articles is not None:
        if not data.extra_dev_root:
            raise DenseTrainingError(
                "data.exclude_articles đặt mà thiếu extra_dev_root (mount gói phụ)"
            )
        exclude = Path(data.extra_dev_root) / data.exclude_articles
        if _sha256(exclude) != data.exclude_articles_sha256:
            raise DenseTrainingError(f"lệch sha256 so với YAML: {data.exclude_articles}")
        paths["exclude_articles"] = exclude
    if (
        data.near_duplicates is not None
    ):  # nằm trong gói, kiểm theo FREEZE.json như các tệp bắt buộc
        if data.near_duplicates not in files:
            raise DenseTrainingError(f"{data.near_duplicates} không có trong {data.freeze}")
        near = root / data.near_duplicates
        if _sha256(near) != files[data.near_duplicates]["sha256"]:
            raise DenseTrainingError(f"lệch sha256 so với {data.freeze}: {data.near_duplicates}")
        paths["near_duplicates"] = near
    if (
        data.negative_exclude_articles is not None
    ):  # Điều cấm làm negative, trong gói, kiểm theo FREEZE.json
        if data.negative_exclude_articles not in files:
            raise DenseTrainingError(
                f"{data.negative_exclude_articles} không có trong {data.freeze}"
            )
        held = root / data.negative_exclude_articles
        if _sha256(held) != files[data.negative_exclude_articles]["sha256"]:
            raise DenseTrainingError(
                f"lệch sha256 so với {data.freeze}: {data.negative_exclude_articles}"
            )
        paths["negative_exclude_articles"] = held
    if data.validity is None and VALIDITY_FILE in files:
        # 23/11/2026: pool dense P1 dev_b không lọc hiệu lực có 43,2% slot top-100 là unit hết hiệu lực; gói có hiệu lực
        # theo unit thì bắt buộc dùng, không để config quên mà chấm dev/đào N_DENSE trên unit hết hiệu lực
        raise DenseTrainingError(
            f"gói có {VALIDITY_FILE}: đặt data.validity: {VALIDITY_FILE} (lọc hiệu lực khi chấm dev và đào N_DENSE)"
        )
    if data.validity is not None:  # hiệu lực theo unit, trong gói, kiểm theo FREEZE.json
        if data.validity not in files:
            raise DenseTrainingError(f"{data.validity} không có trong {data.freeze}")
        valid = root / data.validity
        if _sha256(valid) != files[data.validity]["sha256"]:
            raise DenseTrainingError(f"lệch sha256 so với {data.freeze}: {data.validity}")
        paths["validity"] = valid
    if (
        data.mine_rerank_cache is not None
    ):  # điểm reranker chấm sẵn, trong gói, kiểm theo FREEZE.json
        if data.mine_rerank_cache not in files:
            raise DenseTrainingError(f"{data.mine_rerank_cache} không có trong {data.freeze}")
        cache = root / data.mine_rerank_cache
        if _sha256(cache) != files[data.mine_rerank_cache]["sha256"]:
            raise DenseTrainingError(f"lệch sha256 so với {data.freeze}: {data.mine_rerank_cache}")
        paths["mine_rerank_cache"] = cache
    if data.dev_pipeline is not None:
        if not data.extra_dev_root:
            raise DenseTrainingError(
                "data.dev_pipeline đặt mà thiếu extra_dev_root (mount gói phụ)"
            )
        dev_pipeline = Path(data.extra_dev_root) / data.dev_pipeline
        if _sha256(dev_pipeline) != data.dev_pipeline_sha256:
            raise DenseTrainingError(f"lệch sha256 so với YAML: {data.dev_pipeline}")
        paths["dev_pipeline"] = dev_pipeline
    return paths


def add_near_duplicates(view: CorpusView, rows: list[dict]) -> int:
    """Gộp nhóm gần trùng vào `view.text_equiv` để luật in-batch và bộ đào N_DENSE coi chúng như trùng văn bản."""
    members = collections.defaultdict(list)
    for row in rows:
        if row["unit_id"] in view.units:
            members[row["group"]].append(row["unit_id"])
    added = 0
    for group in members.values():
        for uid in group:
            others = set(group) - {uid}
            added += len(others - view.text_equiv[uid])
            view.text_equiv[uid] |= others
    return added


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
        mask = tuple(row.get("mask_units", ()))
        credit = tuple(sorted(dict(row.get("credit_units") or {}).items()))
        referenced = (
            set(positives)
            | {item["unit_id"] for item in negatives}
            | set(mask)
            | set(sum(credit, ()))
        )
        if not positives or not referenced <= unit_ids:
            raise DenseTrainingError(f"positive rỗng hoặc unit_id lạ: {qid}")
        if set(mask) & set(positives):
            raise DenseTrainingError(f"mask_units trùng positive: {qid}")
        if set(mask) & {item["unit_id"] for item in negatives}:
            raise DenseTrainingError(f"mask_units trùng hard negative: {qid}")
        if any(gold not in set(positives) or alias in set(positives) for alias, gold in credit):
            raise DenseTrainingError(
                f"credit_units sai: alias phải ngoài positive, đích phải thuộc positive: {qid}"
            )
        queries.append(
            Query(
                qid,
                row["query"],
                row["split"],
                row["origin"],
                positives,
                negatives,
                mask,
                credit,
                row.get("query_time"),
            )
        )
    return queries


def drop_negatives(
    queries: list[Query], types: Sequence[str]
) -> tuple[list[Query], dict[str, int]]:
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
        negatives = tuple(
            n
            for n in q.negatives
            if n["unit_id"] not in pos_set
            and not any(same_text(view, n["unit_id"], p) for p in positives)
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
    if train.freeze_layers:
        freeze_bottom(model[0].auto_model, train.freeze_layers)


def _transformer_layers(backbone) -> torch.nn.ModuleList:
    """Danh sách lớp transformer của backbone: XLM-R/BERT (`encoder.layer`) hoặc ModernBERT (`layers`)."""
    for path in ("encoder.layer", "layers"):
        module = backbone
        for name in path.split("."):
            module = getattr(module, name, None)
            if module is None:
                break
        if isinstance(module, torch.nn.ModuleList):
            return module
    raise DenseTrainingError(
        f"không tìm thấy danh sách lớp transformer trong {type(backbone).__name__}"
    )


def freeze_bottom(backbone, n_layers: int) -> int:
    """Tắt gradient của lớp embedding và `n_layers` lớp dưới cùng; trả số tham số bị đóng băng."""
    layers = _transformer_layers(backbone)
    if n_layers >= len(layers):
        raise DenseTrainingError(f"freeze_layers {n_layers} không nhỏ hơn số lớp {len(layers)}")
    frozen = 0
    for module in [backbone.embeddings, *layers[:n_layers]]:
        for param in module.parameters():
            if param.requires_grad:
                param.requires_grad_(False)
                frozen += param.numel()
    return frozen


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
    # chỉ số Điều của positive trong câu (0..), -1 ở ô không phải positive; dùng cho positive_pooling=article
    positive_group: torch.Tensor | None = None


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
        unit_ids,
        positives,
        [list(q.negatives) for q in queries],
        partial(in_batch_masked, view),
        [set(q.mask) for q in queries],
    )
    positive_mask = torch.tensor([[uid in set(pos) for uid in unit_ids] for pos in positives])
    column = {uid: j for j, uid in enumerate(unit_ids)}
    positive_group = torch.full(positive_mask.shape, -1, dtype=torch.long)
    for i, pos in enumerate(positives):
        order = {}
        for uid in pos:  # unit không có Điều (phụ lục) là một nhóm riêng
            key = view.article.get(uid) or uid
            positive_group[i, column[uid]] = order.setdefault(key, len(order))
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
        positive_group,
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


def positive_pooling_of(data) -> str:
    """Cách gộp positive: unit -> mean; article -> lse (bag chung cả câu, luật cũ) hoặc article (bag theo từng Điều)."""
    if data.positive_level != "article":
        return "mean"
    return "article" if data.positive_bag == "article" else "lse"


def backward_batch(
    model,
    batch: Batch,
    temperature,
    device,
    amp,
    scaler,
    budget,
    positive_pooling="mean",
    helpers=(),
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
            unit_scores,
            positive_mask,
            neg_type,
            temperature,
            positive_pooling=positive_pooling,
            positive_group=batch.positive_group,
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

    # GradCache bước 1: encode không gradient, giữ trạng thái RNG của từng mini-batch. Có `helpers`
    # (train.parallel_devices) thì mini-batch thứ j của mỗi phía giao cho máy j % số máy (plan đã xếp theo độ dài nên
    # các máy nhận gần bằng token); mỗi máy chạy trong một thread riêng, embedding gom về `device`.
    from concurrent.futures import ThreadPoolExecutor

    from sentence_transformers.base.losses.gradcache import RandContext

    workers = [(model, device), *helpers]
    if helpers:
        sync_helpers(model, helpers)

    def run_workers(job):
        if len(workers) == 1:
            return [job(0)]
        with ThreadPoolExecutor(len(workers)) as pool:
            futures = [pool.submit(job, w) for w in range(len(workers))]
            return [f.result() for f in futures]

    started = _phase_start(device)
    cached = []
    for (texts, lengths), plan in zip(sides, plans, strict=True):

        def encode_part(w, texts=texts, lengths=lengths, plan=plan):
            enc, dev = workers[w]
            out = []
            for idx in plan[w :: len(workers)]:
                features = _features(enc, [texts[i] for i in idx], dev)
                state = RandContext(*[v for v in features.values() if isinstance(v, torch.Tensor)])
                try:
                    with torch.no_grad():
                        emb = _forward(enc, features, amp)
                except torch.OutOfMemoryError as error:
                    _oom_note(error, lengths, idx, budget)
                    raise
                out.append((idx, features, state, emb))
            return out

        rep_emb, chunks = None, []
        for w, part in enumerate(run_workers(encode_part)):
            for idx, features, state, emb in part:
                if rep_emb is None:
                    rep_emb = torch.empty(
                        (len(texts), emb.shape[1]), dtype=emb.dtype, device=device
                    )
                rep_emb[idx] = emb.to(device)
                chunks.append((w, idx, features, state))
        assert rep_emb is not None
        cached.append((rep_emb.detach().requires_grad_(), chunks, lengths))
    _phase_end(device, started, "encode", diag)
    # Bước 2: loss trên embedding, lấy gradient theo embedding.
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    started = time.monotonic()
    result = loss_of(cached[0][0], cached[1][0])
    scaled(result.loss).backward()

    # Bước 3: encode lại có gradient từng mini-batch, nối gradient đã cache; mỗi máy làm đúng mini-batch của mình.
    def reencode_part(w):
        enc, dev = workers[w]
        for rep_emb, chunks, lengths in cached:
            for owner, idx, features, state in chunks:
                if owner != w:
                    continue
                try:
                    with state:
                        emb = _forward(enc, features, amp)
                    grad = rep_emb.grad[idx].to(dev)
                    torch.dot(emb.flatten(), grad.flatten()).backward()
                except torch.OutOfMemoryError as error:
                    _oom_note(error, lengths, idx, budget)
                    raise

    run_workers(reencode_part)
    if helpers:
        gather_helper_grads(model, helpers)
    _phase_end(device, started, "reencode", diag)
    result.stats.update(diag)
    return result


def backward_training_batch(
    model, batch, temperature, device, amp, scaler, budget, positive_pooling, optimizer, helpers=()
):
    """Thử lại cùng batch khi GradCache OOM; xóa gradient dở và khôi phục RNG trước khi chia nhỏ."""
    rng = _rng_state() if budget is not None else None
    retries = 0
    while True:
        try:
            result = backward_batch(
                model, batch, temperature, device, amp, scaler, budget, positive_pooling, helpers
            )
            result.stats["gc_oom_retries"] = float(retries)
            if budget is not None:
                result.stats["gc_effective_token_budget"] = float(budget)
            return result
        except torch.OutOfMemoryError:
            lengths = (batch.query_lengths, batch.window_lengths)
            if (
                budget is None
                or budget <= 1
                or all(len(chunk) == 1 for side in lengths for chunk in token_chunks(side, budget))
            ):
                raise
        # Ra khỏi except trước khi thu hồi tensor trong traceback của lần backward lỗi.
        optimizer.zero_grad(set_to_none=True)
        for replica, _ in helpers:
            replica.zero_grad(set_to_none=True)
        gc.collect()
        if device.type == "cuda":
            torch.cuda.empty_cache()
        if rng is not None:
            _set_rng_state(rng)
        budget = max(1, budget // 2)
        retries += 1
        print(
            json.dumps({"stage": "gradcache_oom_retry", "retry": retries, "token_budget": budget}),
            flush=True,
        )


# ---------------------------------------------------------------------------------------------
# Đánh giá dev


@dataclass(frozen=True)
class UnitValidity:
    """Hiệu lực theo thứ tự `corpus.unit_ids`: ngày bắt đầu và ngày đầu tiên hết hiệu lực dạng số YYYYMMDD
    (thiếu ngày bắt đầu = 0, thiếu ngày kết thúc = mở), cùng quy ước `official.validity.in_force`."""

    start: torch.Tensor
    end: torch.Tensor


_OPEN_END = 99_999_999


def _day_number(value: str | None, default: int) -> int:
    return int(value[:10].replace("-", "")) if value else default


def load_unit_validity(path: Path, unit_ids: list[str]) -> UnitValidity:
    rows = {r["unit_id"]: r for r in _read_jsonl(path)}
    missing = [u for u in unit_ids if u not in rows]
    if missing:
        raise DenseTrainingError(f"{len(missing)} unit thiếu hiệu lực, vd {missing[:3]}")
    return UnitValidity(
        torch.tensor([_day_number(rows[u]["valid_from"], 0) for u in unit_ids], dtype=torch.int32),
        torch.tensor(
            [_day_number(rows[u]["valid_to"], _OPEN_END) for u in unit_ids], dtype=torch.int32
        ),
    )


def not_live(validity: UnitValidity | None, times: list[str | None], device) -> torch.Tensor | None:
    """[b, U] True khi unit không còn hiệu lực tại ngày hỏi của câu; None khi không có gì để lọc."""
    if validity is None or not any(times):
        return None
    day = torch.tensor(
        [_day_number(t, -1) for t in times], dtype=torch.int32, device=device
    ).unsqueeze(1)
    dead = (day < validity.start.to(device)) | (day >= validity.end.to(device))
    return dead & (day >= 0)


def _ranked_units(
    model,
    corpus,
    window_emb,
    window_unit,
    queries,
    lengths,
    max_len,
    k,
    device,
    amp,
    budget,
    validity=None,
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
        dead = not_live(validity, [q.time for q in part], unit_scores.device)
        if dead is not None:
            unit_scores = unit_scores.masked_fill(dead, float("-inf"))
        values, top = unit_scores.topk(min(k, len(corpus.unit_ids)), dim=1)
        for q, vals, row in zip(part, values.tolist(), top.tolist(), strict=True):
            ranked[q.query_id] = [
                corpus.unit_ids[j] for v, j in zip(vals, row, strict=True) if v != float("-inf")
            ]
    return ranked


def article_ranking(units: list[str], article_of: dict[str, str | None]) -> list[str]:
    """Điều theo thứ tự xuất hiện đầu tiên trong danh sách unit; unit không có Điều (phụ lục) bị bỏ."""
    return list(dict.fromkeys(a for u in units if (a := article_of.get(u))))


def encode_split(model, texts, lengths, device, amp, budget, helpers=()) -> torch.Tensor:
    """Như `encode_texts`, nhưng chia văn bản cho `model` và các bản sao `helpers` [(model, device)] chạy song song.

    Văn bản xếp theo độ dài rồi chia vòng tròn, để mỗi GPU nhận phần có tổng token gần bằng nhau; mỗi bản sao encode
    trong một thread riêng (CUDA nhả GIL), kết quả gom về `device` theo đúng thứ tự gốc.
    """
    if not helpers:
        return encode_texts(model, texts, lengths, device, amp, budget)
    from concurrent.futures import ThreadPoolExecutor

    workers = [(model, device), *helpers]
    order = sorted(range(len(texts)), key=lambda i: (lengths[i], i))
    parts = [order[w :: len(workers)] for w in range(len(workers))]

    def run(w: int) -> torch.Tensor:
        enc, dev = workers[w]
        idx = parts[w]
        return encode_texts(
            enc, [texts[i] for i in idx], [lengths[i] for i in idx], dev, amp, budget
        )

    with ThreadPoolExecutor(len(workers)) as pool:
        results = list(pool.map(run, range(len(workers))))
    out = None
    for idx, emb in zip(parts, results, strict=True):
        if emb is None:  # phần rỗng (ít văn bản hơn số GPU)
            continue
        if out is None:
            out = torch.empty((len(texts), emb.shape[1]), dtype=emb.dtype, device=device)
        out[torch.tensor(idx, dtype=torch.long, device=device)] = emb.to(device)
    return out


def make_encode_helpers(model, devices, trainable: bool = False) -> list:
    """Bản sao encoder trên từng GPU phụ; trọng số đồng bộ bằng `sync_helpers`.

    `trainable=False` (`eval.encode_devices`): bản sao chỉ encode lúc eval, đóng băng mọi tham số.
    `trainable=True` (`train.parallel_devices`): bản sao còn làm một phần bước GradCache, giữ nguyên cờ
    `requires_grad` của model chính (kể cả lớp bị `freeze_layers`).
    """
    import copy

    helpers = []
    for name in devices:
        dev = torch.device(name)
        if dev.type == "cuda" and torch.cuda.device_count() <= (dev.index or 0):
            raise DenseTrainingError(
                f"GPU phụ {name} không có, máy chỉ có {torch.cuda.device_count()} GPU"
            )
        replica = copy.deepcopy(model).to(dev)
        replica.train(trainable and model.training)
        if not trainable:
            for param in replica.parameters():
                param.requires_grad_(False)
        helpers.append((replica, dev))
    return helpers


@torch.no_grad()
def sync_helpers(model, helpers) -> None:
    """Chép trọng số của model train sang mọi bản sao (cùng chế độ train/eval), xóa gradient của bản sao."""
    for replica, _ in helpers:
        for dst, src in zip(replica.parameters(), model.parameters(), strict=True):
            dst.copy_(src)
        for dst, src in zip(replica.buffers(), model.buffers(), strict=True):
            dst.copy_(src)
        replica.train(model.training)
        replica.zero_grad(set_to_none=True)


@torch.no_grad()
def gather_helper_grads(model, helpers) -> None:
    """Cộng gradient của các bản sao vào gradient của model chính (sau GradCache, trước optimizer)."""
    for replica, _ in helpers:
        for dst, src in zip(model.parameters(), replica.parameters(), strict=True):
            if src.grad is None:
                continue
            grad = src.grad.to(dst.device)
            if dst.grad is None:
                dst.grad = grad
            else:
                dst.grad.add_(grad)
        replica.zero_grad(set_to_none=True)


def encode_corpus(
    model, corpus, device, amp, budget, helpers=()
) -> tuple[torch.Tensor, torch.Tensor]:
    """Embedding mọi window của corpus (không gradient) và cột unit của từng window."""
    window_emb = encode_split(
        model, corpus.window_texts, corpus.window_lengths, device, amp, budget, helpers
    )
    window_unit = torch.tensor(corpus.window_unit, dtype=torch.long, device=window_emb.device)
    return window_emb, window_unit


def unit_score_chunks(model, corpus, encoded, texts, lengths, device, amp, budget, size=64):
    """Cosine (max qua window) của từng nhóm câu với mọi unit: lần lượt `(vị trí đầu, tensor [b, U])`."""
    window_emb, window_unit = encoded
    for start in range(0, len(texts), size):
        query_emb = encode_texts(
            model, texts[start : start + size], lengths[start : start + size], device, amp, budget
        )
        yield (
            start,
            aggregate_windows(
                cosine_scores(query_emb, window_emb), window_unit, len(corpus.unit_ids)
            ),
        )


def pipeline_dev_metrics(model, corpus, encoded, pipeline, dev_rows, lengths, device, amp, budget):
    """Khóa chọn theo thước đo panel (`training/pipeline_dev.py`) trên câu dev OFFICIAL của file dev pipeline."""
    text = {q.query_id: q.text for q in dev_rows}
    ids = [q.query_id for q in pipeline.queries]
    scores = np.empty((len(ids), len(corpus.unit_ids)), dtype=np.float32)
    for start, part in unit_score_chunks(
        model,
        corpus,
        encoded,
        [text[q] for q in ids],
        [lengths[q] for q in ids],
        device,
        amp,
        budget,
    ):
        scores[start : start + part.shape[0]] = part.float().cpu().numpy()
    return evaluate_pipeline(pipeline, scores)


def mine_dense_negatives(
    model,
    corpus,
    view,
    encoded,
    queries,
    lengths,
    device,
    amp,
    budget,
    keep,
    top_k,
    ratio,
    exclude=frozenset(),
    pool=None,
    validity=None,
) -> tuple[dict[str, tuple[dict, ...]], dict[str, float]]:
    """N_DENSE cho từng câu train theo model hiện tại (luật ở `DataSpec.mine_dense_keep`).

    Bỏ positive, unit bị mask như in-batch (cùng Điều, trùng văn bản, quan hệ VERIFIED), unit không có Điều
    (phụ lục, biểu mẫu) và unit có điểm >= `ratio` x điểm positive cao nhất (nghi false negative). Trả negative
    theo query_id và thống kê. `pool` (lọc reranker, `mine_rerank.py`): giữ tới `pool` ứng viên thay vì `keep`,
    reranker chọn lại `keep` sau; thống kê vẫn tính thiếu theo `keep`."""
    limit = pool or keep
    mined: dict[str, tuple[dict, ...]] = {}
    dropped_fn = short = 0
    gap = []
    for start, part in unit_score_chunks(
        model,
        corpus,
        encoded,
        [q.text for q in queries],
        [lengths[q.query_id] for q in queries],
        device,
        amp,
        budget,
    ):
        part_cpu = part.float().cpu()  # điểm positive lấy trước khi lọc hiệu lực
        dead = not_live(
            validity, [q.time for q in queries[start : start + part.shape[0]]], part.device
        )
        if (
            dead is not None
        ):  # unit không còn hiệu lực tại ngày hỏi: không đào (như C1 lọc hiệu lực)
            part = part.masked_fill(dead, float("-inf"))
        values, indices = part.topk(min(top_k, part.shape[1]), dim=1)
        for row, (vals, idx) in enumerate(zip(values.tolist(), indices.tolist(), strict=True)):
            q = queries[start + row]
            positives = list(q.positives)
            pos_set = set(positives)
            # mask_units của dòng train: nghi false negative, không đào lại
            masked_units = set(q.mask)
            best = max(float(part_cpu[row, corpus.column[u]]) for u in positives)
            kept = []
            for value, j in zip(vals, idx, strict=True):
                if value == float("-inf"):
                    break
                uid = corpus.unit_ids[j]
                article = view.article.get(uid)
                if uid in pos_set or uid in masked_units or article is None or article in exclude:
                    continue
                if in_batch_masked(view, positives, uid):
                    continue
                if value >= ratio * best:
                    dropped_fn += 1
                    continue
                kept.append({"unit_id": uid, "type": "N_DENSE"})
                gap.append(best - value)
                if len(kept) == limit:
                    break
            short += len(kept) < keep
            mined[q.query_id] = tuple(kept)
    n = max(len(queries), 1)
    stats = {
        "mine/queries": float(len(queries)),
        "mine/kept_per_query": sum(len(v) for v in mined.values()) / n,
        "mine/short_frac": short / n,
        "mine/dropped_fn_per_query": dropped_fn / n,
    }
    if gap:  # log metric không nhận NaN
        stats["mine/pos_minus_neg_cos"] = float(np.mean(gap))
    return mined, stats


def with_mined(rows: list[Query], base: dict[str, tuple[dict, ...]], mined: dict) -> list[Query]:
    """Negative của câu = negative gốc (không N_DENSE cũ) + N_DENSE mới đào, bỏ unit trùng."""
    out = []
    for q in rows:
        original = base[q.query_id]
        have = {item["unit_id"] for item in original}
        extra = tuple(item for item in mined.get(q.query_id, ()) if item["unit_id"] not in have)
        out.append(replace(q, negatives=original + extra))
    return out


def _apply_mask_and_credit(units: list[str], query: Query) -> list[str]:
    """Áp mask (bỏ unit đã thấy) và credit (gộp alias về unit gold giữ thứ tự) cho một câu."""
    if query.mask:
        dropped = set(query.mask)
        units = [u for u in units if u not in dropped]
    if query.credit:
        alias = dict(query.credit)
        units = list(dict.fromkeys(alias.get(u, u) for u in units))
    return units


def _has_more_live_units(
    corpus: Corpus,
    validity: UnitValidity | None,
    query_time: str | None,
    depth: int,
) -> bool:
    """True khi corpus vẫn còn unit còn hiệu lực ngoài `depth` unit đã lấy."""
    if len(corpus.unit_ids) <= depth:
        return False
    if validity is None or not query_time:
        return True
    dead = not_live(validity, [query_time], validity.start.device)
    return dead is None or int((~dead[0]).sum().item()) > depth


def _write_jsonl_atomic(path: Path, rows: list[dict]) -> None:
    """Ghi danh sách dòng JSONL qua file tạm rồi thay nguyên tử."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    tmp.replace(path)


def evaluate_dev(
    model,
    corpus,
    queries,
    lengths,
    ks,
    max_len,
    device,
    amp,
    budget,
    article_of=None,
    encoded=None,
    validity=None,
    *,
    rankings_path: str | Path | None = None,
    step: int | None = None,
    ranking_origins: Iterable[str] | None = None,
) -> dict:
    """recall@k, MRR@10 dense trên toàn corpus, theo origin (`evaluation/retrieval_metrics`).

    Có `article_of` (unit -> khóa Điều) thì lấy sâu `max(ks) * ARTICLE_DEPTH_FACTOR + MASK_DEPTH_MARGIN`
    unit để gộp Điều, thêm `article_recall@k`, `article_mrr` và `article_depth_short` (số câu còn dưới
    `max(ks)` Điều phân biệt trong khi corpus còn unit sống); chấm cấp unit vẫn giữ đúng độ sâu cũ.
    Khi truyền `rankings_path` và `step`, ghi top `max(ks)` Điều sau mask, hiệu lực và credit cho các
    origin trong `ranking_origins` (mặc định `DEV_ORIGINS`)."""
    if rankings_path is not None:
        if article_of is None:
            raise DenseTrainingError("ghi xếp hạng dev cần article_of")
        if step is None:
            raise DenseTrainingError("ghi xếp hạng dev cần step")
    max_k = max(ks)
    unit_depth = max_k + (MASK_DEPTH_MARGIN if any(q.mask for q in queries) else 0)
    depth = (
        max(unit_depth, max_k * ARTICLE_DEPTH_FACTOR + MASK_DEPTH_MARGIN)
        if article_of is not None
        else unit_depth
    )
    was_training = model.training
    model.eval()
    window_emb, window_unit = (
        encoded if encoded is not None else encode_corpus(model, corpus, device, amp, budget)
    )
    raw_ranked = _ranked_units(
        model,
        corpus,
        window_emb,
        window_unit,
        queries,
        lengths,
        max_len,
        depth,
        device,
        amp,
        budget,
        validity,
    )
    model.train(was_training)
    target_origins = set(ranking_origins) if ranking_origins is not None else set(DEV_ORIGINS)
    ranking_rows: list[dict] = []
    metrics = {}
    for origin in DEV_ORIGINS:
        rows = [q for q in queries if q.origin == origin]
        if not rows:
            continue
        values = {f"recall@{k}": [] for k in ks} | {"mrr": []}
        if article_of is not None:
            values |= {f"article_recall@{k}": [] for k in ks} | {"article_mrr": []}
        short_articles = 0
        for q in rows:
            gold = set(q.positives)
            raw_units = raw_ranked[q.query_id]
            unit_ranked = _apply_mask_and_credit(raw_units[:unit_depth], q)
            if article_of is not None:
                article_units = _apply_mask_and_credit(raw_units, q)
                gold_articles = {a for u in q.positives if (a := article_of.get(u))}
                ranked_articles = article_ranking(article_units, article_of)
                if (
                    len(ranked_articles) < max_k
                    and len(raw_units) == depth
                    and _has_more_live_units(corpus, validity, q.time, depth)
                ):
                    short_articles += 1
                if gold_articles:  # positive chỉ ở phụ lục thì không có Điều để chấm
                    for k in ks:
                        values[f"article_recall@{k}"].append(
                            _recall(ranked_articles, gold_articles, k)["value"]
                        )
                    values["article_mrr"].append(
                        _mrr(ranked_articles, gold_articles, MRR_CUTOFF)["value"]
                    )
                if rankings_path is not None and origin in target_origins:
                    assert step is not None
                    ranking_rows.append(
                        {
                            "query_id": q.query_id,
                            "step": int(step),
                            "origin": origin,
                            "gold_articles": sorted(gold_articles),
                            "ranked_articles": ranked_articles[:max_k],
                        }
                    )
            for k in ks:
                values[f"recall@{k}"].append(_recall(unit_ranked, gold, k)["value"])
            values["mrr"].append(_mrr(unit_ranked, gold, MRR_CUTOFF)["value"])
        metrics[origin] = {name: float(np.mean(v)) for name, v in values.items() if v}
        metrics[origin]["n"] = float(len(rows))
        metrics[origin]["rejected"] = float(sum(lengths[q.query_id] > max_len for q in rows))
        if article_of is not None:
            metrics[origin]["article_depth_short"] = float(short_articles)
    if rankings_path is not None:
        _write_jsonl_atomic(Path(rankings_path), ranking_rows)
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


# Ở bước 0 với BGE-M3 gốc, kênh dense của proxy phải trùng lượt C1 v49 đã tiền tính; thấp hơn là lỗi ánh xạ
# (row/unit/source) chứ không phải sai số số học fp16 so với fp32.
PARITY_MIN_OVERLAP = 0.9


def check_pipeline_parity(values: dict, step: int, resume_from, model_spec) -> None:
    """Dừng ngay nếu proxy ở bước 0 (model gốc, không resume) lệch lượt C1 gốc của file dev pipeline."""
    if step != 0 or resume_from is not None:
        return
    if (model_spec.name, model_spec.revision) != (BASE_BGE_M3, BASE_BGE_M3_REVISION):
        return
    overlap = values.get("base_dense_overlap@100")
    if overlap is None:
        raise DenseTrainingError("file dev pipeline thiếu lượt dense C1 gốc để kiểm proxy ở bước 0")
    print(
        f"[parity] dense trùng C1 gốc {overlap:.3f}; recall@10 proxy"
        f" {values['pipeline_recall@10']:.4f} so với C1 gốc {values['c1_base_recall@10']:.4f}",
        flush=True,
    )
    if not overlap >= PARITY_MIN_OVERLAP:
        raise DenseTrainingError(
            f"proxy dev pipeline lệch C1 gốc: trùng top 100 dense {overlap:.3f}"
        )


BASE_BGE_M3 = "BAAI/bge-m3"
BASE_BGE_M3_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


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
    pipeline = metrics.get("OFFICIAL_QA_PIPELINE")
    if pipeline is not None:  # khóa chọn theo thước đo panel
        best_pipe = best["metrics"]["OFFICIAL_QA_PIPELINE"]["pipeline_recall@10"]
        article_part += (
            f" | C1 trước rerank recall@10 {pipeline['pipeline_recall@10']:.3f}"
            f" (dense trong eligible {pipeline['pipeline_dense_recall@10']:.3f}, best {best_pipe:.3f})"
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
    # lr_halve_patience chỉ quyết định lần giảm lr kế tiếp, không đổi quỹ đạo đã chạy: khóa bỏ trường này
    # để resume được với patience khác (bản cũ chỉ bỏ khi bằng 2, mặc định); resume tua về best đổi patience có chủ đích.
    resolved["config"]["train"].pop("lr_halve_patience", None)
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


def save_snapshot(out: Path, model, step: int) -> None:
    """Lưu model sau đúng `step` bước optimizer vào `step-<step>/` (ghi đè nếu bước được chạy lại khi resume)."""
    tmp = out / f"step-{step}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    _save_model(model, tmp)
    _replace_dir(tmp, out / f"step-{step}")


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


def _rewind_state_to_best(state: dict) -> dict:
    """Đưa trạng thái trainer về đúng bước của `best/`: bước, epoch, vị trí trong epoch, lịch sử dev, bộ đếm.

    Thứ tự dữ liệu của mỗi epoch suy từ (seed, epoch) nên tua lại là tái dựng đúng. Optimizer, scheduler và rng
    vẫn lấy từ `last/` (bước sau best): không có bản optimizer tại best vì `last/` bị ghi đè mỗi lần lưu.
    """
    best = state["best"]
    if best is None:
        raise DenseTrainingError("chưa có best để tua về")
    step = best["step"]
    if step > state["step"]:
        raise DenseTrainingError(f"best ở bước {step} sau bước {state['step']} của last/")
    if step == state["step"]:
        return state
    if state["plateau_ref"] != best["key"][:3]:
        raise DenseTrainingError(
            "plateau_ref khác khóa của best: không dựng lại được bộ đếm tại best"
        )
    control = state.get("lr_control")
    if control and control["reductions"] and control["reductions"][-1]["step"] > step:
        raise DenseTrainingError("lr đã giảm sau bước của best: không tua về best được")
    if state["epoch"] > 0:
        per_epoch, rest = divmod(state["step"] - state["batch_in_epoch"], state["epoch"])
        if rest:
            raise DenseTrainingError(
                "epoch và batch_in_epoch không khớp bước: không suy ra bước mỗi epoch"
            )
        state["epoch"], state["batch_in_epoch"] = divmod(step, per_epoch)
    else:
        state["batch_in_epoch"] = step
    state["rewound_from_step"] = state["step"]
    state["step"] = step
    state["dev_history"] = [h for h in state["dev_history"] if h["step"] <= step]
    state["evals_since_improvement"] = 0
    if control:
        control["bad_evals"] = 0
    state.pop("saved_at_step", None)
    return state


def _prepare_resume(
    resume_from: Path, out: Path, record: dict, inputs_sha: dict, rewind_to_best: bool = False
) -> dict:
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
    if rewind_to_best:
        state = _rewind_state_to_best(state)
    if resume_from.resolve() != out.resolve():
        out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise DenseTrainingError(f"{out} phải rỗng khi resume từ thư mục khác")
        shutil.copy2(resume_from / "metrics.jsonl", out / "metrics.jsonl")
        best = checkpoint_dir(resume_from, "best")
        if best is not None:
            shutil.copytree(best, out / "best")
        if (resume_from / MINED_FILE).exists():
            shutil.copy2(resume_from / MINED_FILE, out / MINED_FILE)
        for ranking_file in sorted(resume_from.glob("dev_rankings_step*.jsonl")):
            step_text = ranking_file.stem.removeprefix("dev_rankings_step")
            if step_text.isdigit() and int(step_text) <= state["step"]:
                shutil.copy2(ranking_file, out / ranking_file.name)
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
    model: Any
    corpus: Corpus
    view: CorpusView
    lengths: dict[str, int]
    train_rows: list[Query]
    dev_rows: list[Query]
    dropped: set[str]
    dropped_negatives: dict[str, int] = field(default_factory=dict)
    dev_pipeline: DevPipeline | None = None
    exclude_articles: frozenset[str] = frozenset()
    validity: UnitValidity | None = None


def apply_article_exclusion(
    queries: list[Query], view: CorpusView, excluded: frozenset[str]
) -> tuple[list[Query], int]:
    """Tách theo Điều: câu train có positive chạm Điều bị loại là lỗi dữ liệu (file pairs phải đã lọc); negative
    chạm Điều bị loại bị bỏ. Câu dev giữ nguyên vì không đi vào loss. Trả danh sách mới và số negative bỏ."""
    out, removed = [], 0
    for q in queries:
        if q.split != "train":
            out.append(q)
            continue
        hit = sorted({a for u in q.positives if (a := view.article.get(u)) in excluded})
        if hit:
            raise DenseTrainingError(
                f"câu train {q.query_id} có positive thuộc Điều bị loại: {hit[:3]}"
            )
        negatives = tuple(n for n in q.negatives if view.article.get(n["unit_id"]) not in excluded)
        removed += len(q.negatives) - len(negatives)
        out.append(replace(q, negatives=negatives))
    return out, removed


def repeat_official(train_rows: list[Query], repeat: float) -> list[Query]:
    """Thêm bản lặp của câu OFFICIAL_QA vào cuối danh sách train (thứ tự epoch do seed xáo).

    Mỗi câu có `floor(repeat) - 1` bản thêm; phần lẻ `repeat - floor(repeat)` là tỉ lệ câu được thêm một bản nữa, chọn
    cố định theo băm sha256 của query_id (không phụ thuộc seed), nên số bản lặp trung bình đúng `repeat`."""
    official = [q for q in train_rows if q.origin == "OFFICIAL_QA"]
    whole = math.floor(repeat)
    part = repeat - whole
    extra = [
        q
        for q in official
        if int(hashlib.sha256(q.query_id.encode("utf-8")).hexdigest()[:8], 16) / 2**32 < part
    ]
    return train_rows + official * (whole - 1) + extra


def prepare_run(run: RunConfig, paths: dict[str, Path], device, model_dir=None) -> Prepared:
    """Nạp dữ liệu đã kiểm sha256, model và window toàn corpus; dùng chung cho train và đo bộ nhớ."""
    cfg = run.config
    units = _read_jsonl(paths["units"])
    view = build_view(units, _read_jsonl(paths["metadata"]), _read_jsonl(paths["graph_edges"]))
    if "near_duplicates" in paths:
        add_near_duplicates(view, _read_jsonl(paths["near_duplicates"]))
    rows = _read_jsonl(paths["pairs"])
    if "extra_dev" in paths:  # gộp trước khi parse để query_id trùng giữa hai file bị từ chối
        rows += _read_jsonl(paths["extra_dev"])
    queries = parse_queries(rows, set(view.units))
    queries, dropped_negatives = drop_negatives(queries, cfg.data.drop_negative_types)
    excluded: frozenset[str] = frozenset()
    if "exclude_articles" in paths:
        excluded = frozenset(
            json.loads(paths["exclude_articles"].read_text(encoding="utf-8"))["article_keys"]
        )
        queries, removed = apply_article_exclusion(queries, view, excluded)
        print(
            f"[data] tách theo Điều: {len(excluded)} Điều bị loại, bỏ {removed} negative",
            flush=True,
        )
    if (
        "negative_exclude_articles" in paths
    ):  # A_dev + A_test: không làm negative tĩnh, không bị đào N_DENSE
        held = frozenset(json.loads(paths["negative_exclude_articles"].read_text(encoding="utf-8")))
        unknown = held - set(view.article.values())
        if unknown:
            raise DenseTrainingError(
                f"{len(unknown)} khóa Điều cấm không có trong corpus, vd {sorted(unknown)[:3]}"
            )
        excluded = excluded | held
        queries, removed = apply_article_exclusion(queries, view, held)
        print(f"[data] Điều cấm làm negative: {len(held)}, bỏ {removed} negative", flush=True)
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
    validity = None
    if "validity" in paths:  # lọc hiệu lực theo ngày hỏi khi chấm dev và đào N_DENSE
        validity = load_unit_validity(paths["validity"], corpus.unit_ids)
        timed = sum(q.time is not None for q in queries)
        print(
            f"[data] hiệu lực theo unit: {len(corpus.unit_ids)} unit, {timed} câu có ngày hỏi",
            flush=True,
        )
    lengths = {q.query_id: _token_count(model.tokenizer, q.text) for q in queries}
    # Query dài hơn max_seq_length: runtime từ chối, nên bỏ khỏi train và tính trượt ở dev.
    dropped = {q.query_id for q in queries if q.split == "train" and lengths[q.query_id] > max_len}
    train_rows = [q for q in queries if q.split == "train" and q.query_id not in dropped]
    # Lặp câu OFFICIAL_QA train (cùng văn phong với test, số lượng ít) trong mỗi epoch; 1 = không lặp.
    train_rows = repeat_official(train_rows, cfg.data.official_train_repeat)
    dev_rows = [q for q in queries if q.split == "dev"]
    if not train_rows or not dev_rows:
        raise DenseTrainingError("cần cả câu train và câu dev")
    dev_pipeline = None
    if "dev_pipeline" in paths:
        texts = {q.query_id: q.text for q in dev_rows if q.origin == "OFFICIAL_QA"}
        dev_pipeline = load_dev_pipeline(paths["dev_pipeline"], corpus.unit_ids, view.meta, texts)
        too_long = [q.query_id for q in dev_pipeline.queries if lengths[q.query_id] > max_len]
        if too_long:
            raise DenseTrainingError(f"câu dev pipeline dài hơn max_seq_length: {too_long[:3]}")
        print(
            f"[data] dev pipeline: {len(dev_pipeline.queries)} câu, sha {dev_pipeline.sha256[:12]}",
            flush=True,
        )
    return Prepared(
        model,
        corpus,
        view,
        lengths,
        train_rows,
        dev_rows,
        dropped,
        dropped_negatives,
        dev_pipeline,
        excluded,
        validity,
    )


def train(
    run: RunConfig,
    record: dict,
    *,
    max_steps: int | None = None,
    resume_from: str | Path | None = None,
    device: str | None = None,
    resume_lr: float | None = None,
    halve_lr_after_two_evals: bool = False,
    rewind_to_best: bool = False,
) -> dict:
    """Chạy (hoặc resume) một lượt; trả trạng thái cuối (`status`, `best`, ...).

    `rewind_to_best` (khi resume): tiếp tục từ đúng bước của `best/` (trọng số, bước, epoch, lịch sử dev) thay vì từ
    `last/`; optimizer và rng vẫn lấy từ `last/`."""
    from transformers import (
        get_constant_schedule_with_warmup,
        get_cosine_schedule_with_warmup,
        get_linear_schedule_with_warmup,
    )

    started = time.monotonic()
    cfg = run.config
    plateau = cfg.train.lr_plateau
    if (resume_lr is not None or halve_lr_after_two_evals) and resume_from is None:
        raise DenseTrainingError("lịch LR plateau chỉ dùng khi resume từ checkpoint")
    if (
        (halve_lr_after_two_evals or resume_lr is not None)
        and cfg.train.max_epochs is not None
        and not plateau
    ):
        raise DenseTrainingError("lịch LR plateau chỉ áp dụng cho lịch hằng sau warmup")
    if rewind_to_best and resume_from is None:
        raise DenseTrainingError("--rewind-to-best chỉ dùng khi resume")
    out = Path(run.output_dir)
    torch_device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
    amp = _amp_dtype(cfg.train.precision, torch_device)
    paths = verified_inputs(run)
    inputs_sha = {key: _sha256(path) for key, path in sorted(paths.items())}

    resume_path = Path(resume_from) if resume_from is not None else None
    if resume_path is None and out.exists() and any(out.iterdir()):
        raise DenseTrainingError(f"{out} đã có dữ liệu; dùng --resume-from hoặc thư mục mới")
    state = (
        _prepare_resume(resume_path, out, record, inputs_sha, rewind_to_best)
        if resume_path is not None
        else None
    )
    last_dir = (
        checkpoint_dir(resume_path, "last")
        if state is not None and resume_path is not None
        else None
    )
    if state is not None:
        sweep_leftovers(out)

    _seed_all(run.seed)
    model_dir = str(last_dir / "model") if last_dir is not None else None
    if state is not None and rewind_to_best and resume_path is not None:
        best_dir = checkpoint_dir(resume_path, "best")
        if best_dir is None:
            raise DenseTrainingError(f"{resume_path} không có best/ để tua về")
        model_dir = str(best_dir)
    prep = prepare_run(run, paths, torch_device, model_dir)
    model, corpus, view, lengths = prep.model, prep.corpus, prep.view, prep.lengths
    train_rows, dev_rows, dropped = prep.train_rows, prep.dev_rows, prep.dropped
    max_len = cfg.model.max_seq_length

    batch_size = cfg.train.batch_queries
    steps_per_epoch = math.ceil(len(train_rows) / batch_size)
    optimizer = torch.optim.AdamW(_decay_groups(model, cfg.train.weight_decay), lr=run.lr)
    if plateau:  # lr hằng sau warmup cố định, max_epochs chỉ là trần; giảm lr do lr_control
        assert cfg.train.max_epochs is not None and cfg.train.warmup_steps is not None
        total_steps = cfg.train.max_epochs * steps_per_epoch
        warmup_steps = cfg.train.warmup_steps
        scheduler = get_constant_schedule_with_warmup(optimizer, warmup_steps)
    elif (
        cfg.train.max_epochs is None
    ):  # train tới bão hòa: không biết tổng bước nên lr giữ hằng sau warmup
        total_steps = None
        if cfg.train.warmup_steps is not None:
            warmup_steps = cfg.train.warmup_steps
        else:
            assert cfg.train.warmup_epochs is not None
            warmup_steps = math.ceil(cfg.train.warmup_epochs * steps_per_epoch)
        scheduler = get_constant_schedule_with_warmup(optimizer, warmup_steps)
    else:
        assert cfg.train.warmup_ratio is not None
        total_steps = cfg.train.max_epochs * steps_per_epoch
        warmup_steps = math.ceil(cfg.train.warmup_ratio * total_steps)
        decay = (
            get_cosine_schedule_with_warmup
            if cfg.train.lr_decay == "cosine"
            else get_linear_schedule_with_warmup
        )
        scheduler = decay(optimizer, warmup_steps, total_steps)
    scaler = torch.amp.GradScaler(torch_device.type) if amp == torch.float16 else None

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
        assert last_dir is not None
        resumed = torch.load(
            last_dir / "optimizer.pt", map_location=torch_device, weights_only=False
        )
        optimizer.load_state_dict(resumed["optimizer"])
        scheduler.load_state_dict(resumed["scheduler"])
        if scaler is not None:
            scaler.load_state_dict(resumed["scaler"])
        _set_rng_state(resumed["rng"])
        if state["epoch"] * steps_per_epoch + state["batch_in_epoch"] != state["step"]:
            raise DenseTrainingError(
                "bước, epoch và vị trí trong epoch không khớp số bước mỗi epoch"
            )
        if rewind_to_best:
            scheduler.last_epoch = state["step"]
            control = state.get("lr_control")
            if control:  # chính sách giảm lr kế tiếp theo YAML (khóa resume không gắn trường này)
                control["patience"] = cfg.train.lr_halve_patience
        dev_rows_kept = _truncate_metrics(out / "metrics.jsonl", state["step"])
        state["status"] = "RUNNING"
    if state.get("lr_control") and cfg.train.max_epochs is not None and not plateau:
        raise DenseTrainingError("checkpoint LR plateau không dùng lịch giảm tuyến tính")
    configure_lr_control(
        state,
        optimizer,
        scheduler,
        enabled=halve_lr_after_two_evals or plateau,
        resume_lr=resume_lr,
        patience=cfg.train.lr_halve_patience,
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
        "resumed": resume_path is not None,
        **(
            {"rewound_from_step": state["rewound_from_step"]}
            if rewind_to_best and "rewound_from_step" in state
            else {}
        ),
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
        "device": _device_info(torch_device),
    }
    budget_s = cfg.train.time_budget_hours * 3600 if cfg.train.time_budget_hours else None
    if cfg.eval.every_steps is not None:
        every = cfg.eval.every_steps
    else:
        assert cfg.eval.evals_per_epoch is not None
        every = math.ceil(steps_per_epoch / cfg.eval.evals_per_epoch)
    record_extra["schedule"]["eval_every_steps"] = every
    dev_pipeline = prep.dev_pipeline
    if dev_pipeline is not None:
        record_extra["dev_pipeline"] = {
            "sha256": dev_pipeline.sha256,
            "queries": len(dev_pipeline.queries),
            "min_gain": dev_pipeline.min_gain,
        }
    # Negative gốc của file pairs; N_DENSE đào lại thay phần N_DENSE ở mỗi lần eval.
    base_negatives = {
        q.query_id: tuple(item for item in q.negatives if item["type"] != "N_DENSE")
        for q in train_rows
    }
    mine_rows = list({q.query_id: q for q in train_rows}.values())
    if cfg.data.mine_dense_keep and (out / MINED_FILE).exists():
        saved = json.loads((out / MINED_FILE).read_text(encoding="utf-8"))
        train_rows[:] = with_mined(train_rows, base_negatives, saved["negatives"])
        print(f"[mine] dùng lại N_DENSE đào ở bước {saved['step']}", flush=True)
    reranker, rerank_async, static_done = None, None, None
    if cfg.data.mine_rerank_model:  # lọc N_DENSE bằng reranker trên GPU riêng (mine_rerank.py)
        from labor_law_rag.training.mine_rerank import AsyncFilter, MineReranker, yuanbao_scorer

        rr_device = cfg.data.mine_rerank_device
        if rr_device.startswith("cuda") and (
            torch.cuda.device_count() <= int(rr_device.partition(":")[2] or 0)
        ):
            raise DenseTrainingError(
                f"lọc reranker cần {rr_device}, máy chỉ có {torch.cuda.device_count()} GPU"
            )
        unit_text = {}
        with paths["units"].open(encoding="utf-8") as handle:
            for line in handle:
                unit = json.loads(line)
                unit_text[unit["unit_id"]] = unit["retrieval_text"]
        cache = {}
        if "mine_rerank_cache" in paths:
            cache = {(r["q"], r["u"]): r["s"] for r in _read_jsonl(paths["mine_rerank_cache"])}
        assert cfg.data.mine_rerank_revision is not None
        reranker = MineReranker(
            yuanbao_scorer(cfg.data.mine_rerank_model, cfg.data.mine_rerank_revision, rr_device),
            {q.query_id: q.text for q in mine_rows},
            unit_text,
            cfg.data.mine_rerank_threshold,
            cache,
        )
        rerank_async = AsyncFilter(reranker) if cfg.data.mine_rerank_async else None
        if (
            cfg.data.mine_rerank_static
        ):  # lọc negative tĩnh một lần (bỏ điểm >= ngưỡng, unit đó vào mask)
            static_pools = {qid: list(items) for qid, items in base_negatives.items()}
            if rerank_async is not None:
                rerank_async.submit_static(static_pools)
            else:
                static_done = reranker.filter(static_pools, None)
        print(
            f"[rerank] {cfg.data.mine_rerank_model} trên {rr_device}, cache {len(cache)} cặp, "
            f"{'nền' if rerank_async else 'đồng bộ'}",
            flush=True,
        )

    if cfg.train.parallel_devices and cfg.eval.encode_devices not in (
        [],
        cfg.train.parallel_devices,
    ):
        raise DenseTrainingError("eval.encode_devices phải rỗng hoặc trùng train.parallel_devices")
    train_helpers = make_encode_helpers(model, cfg.train.parallel_devices, trainable=True)
    # bản sao train cũng encode corpus lúc eval (không giữ hai bản sao trên cùng GPU)
    encode_helpers = train_helpers or make_encode_helpers(model, cfg.eval.encode_devices)
    if train_helpers:
        print(
            f"[train] GradCache song song trên {torch_device} + {cfg.train.parallel_devices}",
            flush=True,
        )
    if encode_helpers:
        devices = cfg.train.parallel_devices or cfg.eval.encode_devices
        print(f"[eval] encode corpus song song trên {torch_device} + {devices}", flush=True)

    current_mined: dict = {}
    if cfg.data.mine_dense_keep and (out / MINED_FILE).exists():  # resume: N_DENSE đang dùng
        current_mined.update(
            json.loads((out / MINED_FILE).read_text(encoding="utf-8"))["negatives"]
        )

    def apply_static(kept: dict, stats: dict, logger) -> None:
        """Negative tĩnh đã lọc thay negative gốc; unit bị bỏ vào mask của câu (không in-batch, không đào lại)."""
        dropped = {
            qid: {x["unit_id"] for x in base_negatives[qid]} - {x["unit_id"] for x in kept[qid]}
            for qid in kept
        }
        base_negatives.update({qid: tuple(items) for qid, items in kept.items()})

        def with_mask(q):
            extra = dropped.get(q.query_id)
            return replace(q, mask=tuple(sorted(set(q.mask) | extra))) if extra else q

        mine_rows[:] = [with_mask(q) for q in mine_rows]
        train_rows[:] = [
            with_mask(q) for q in with_mined(train_rows, base_negatives, current_mined)
        ]
        stats = {f"rerank_static/{k.split('/', 1)[1]}": v for k, v in stats.items()}
        logger.log(state["step"], "train", stats, epoch=state["step"] / steps_per_epoch)
        print("[rerank_static] " + json.dumps(stats, ensure_ascii=False), flush=True)

    def apply_mined(mined_step: int, mined: dict, stats: dict, logger) -> None:
        """Thay N_DENSE của câu train và ghi mined_negatives.json (bước đào, bước áp dụng) để resume."""
        current_mined.clear()
        current_mined.update(mined)
        train_rows[:] = with_mined(train_rows, base_negatives, mined)
        tmp = out / (MINED_FILE + ".tmp")
        tmp.write_text(
            json.dumps(
                {"step": mined_step, "applied_at": state["step"], "negatives": mined},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        tmp.replace(out / MINED_FILE)
        stats = {**stats, "mine/applied_lag_steps": float(state["step"] - mined_step)}
        logger.log(state["step"], "train", stats, epoch=state["step"] / steps_per_epoch)
        print("[mine] " + json.dumps(stats, ensure_ascii=False), flush=True)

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
        """Đánh giá dev (và đào lại N_DENSE nếu bật); trả True nếu early stopping yêu cầu dừng."""
        step = state["step"]
        was_training = model.training
        model.eval()
        if encode_helpers:
            sync_helpers(model, encode_helpers)
        encoded = encode_corpus(
            model, corpus, torch_device, amp, cfg.eval.batch_tokens, encode_helpers
        )
        metrics = evaluate_dev(
            model,
            corpus,
            dev_rows,
            lengths,
            cfg.eval.ks,
            max_len,
            torch_device,
            amp,
            cfg.eval.batch_tokens,
            article_of=prep.view.article,
            encoded=encoded,
            validity=prep.validity,
            rankings_path=out / f"dev_rankings_step{step}.jsonl",
            step=step,
            ranking_origins=tuple(cfg.eval.select_origin.split("+")),
        )
        if dev_pipeline is not None:
            metrics["OFFICIAL_QA_PIPELINE"] = pipeline_dev_metrics(
                model,
                corpus,
                encoded,
                dev_pipeline,
                dev_rows,
                lengths,
                torch_device,
                amp,
                cfg.eval.batch_tokens,
            )
            check_pipeline_parity(metrics["OFFICIAL_QA_PIPELINE"], step, resume_path, cfg.model)
        if cfg.data.mine_dense_keep:
            mined, mine_stats = mine_dense_negatives(
                model,
                corpus,
                view,
                encoded,
                mine_rows,
                lengths,
                torch_device,
                amp,
                cfg.eval.batch_tokens,
                cfg.data.mine_dense_keep,
                cfg.data.mine_dense_top_k,
                cfg.data.mine_dense_ratio,
                prep.exclude_articles,
                pool=cfg.data.mine_rerank_pool if reranker is not None else None,
                validity=prep.validity,
            )
            if (
                rerank_async is not None
            ):  # lọc nền trên GPU riêng; áp dụng ở đầu bước train khi xong
                rerank_async.submit(step, mined, cfg.data.mine_dense_keep)
                logger.log(step, "train", mine_stats, epoch=step / steps_per_epoch)
                print("[mine] ứng viên " + json.dumps(mine_stats, ensure_ascii=False), flush=True)
            elif reranker is not None:
                kept, rerank_stats = reranker.filter(mined, cfg.data.mine_dense_keep)
                apply_mined(step, kept, {**mine_stats, **rerank_stats}, logger)
            else:
                apply_mined(step, mined, mine_stats, logger)
        del encoded
        if torch_device.type == "cuda":
            torch.cuda.empty_cache()
        model.train(was_training)
        epoch = step / steps_per_epoch
        for origin, values in metrics.items():
            logger.log(step, "dev", values, origin=origin, epoch=epoch)
        state["dev_history"].append({"step": step, "metrics": metrics})
        best = state["best"]
        if dev_pipeline is not None:
            # Một luật cho cả chọn best và early stopping: cải thiện khi vượt best ít nhất một câu dev.
            key = [metrics["OFFICIAL_QA_PIPELINE"]["pipeline_recall@10"], -float(step)]
            improved = best is None or key[0] >= best["key"][0] + dev_pipeline.min_gain - 1e-9
            if improved:
                state["best"] = {"step": step, "key": key, "metrics": metrics, "eligible": True}
                save_best(out, model)
                state["evals_since_improvement"] = 0
            else:
                state["evals_since_improvement"] += 1
        else:
            key = selection_key(
                metrics, step, cfg.eval.select_origin, cfg.eval.select_level, cfg.eval.select_k
            )
            eligible = guard_ok(
                metrics,
                state["dev_history"][0]["metrics"],
                cfg.eval.select_origin,
                cfg.eval.select_level,
                cfg.eval.select_guard_k,
                cfg.eval.select_guard_margin,
            )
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
        if static_done is not None:  # lọc negative tĩnh đồng bộ đã xong trước vòng train
            apply_static(*static_done, logger)
        logger._dev.extend(  # đường cong dev của các phiên trước, để receipt đủ cả lượt
            {k: row[k] for k in ("step", "name", "value", "origin") if k in row}
            for row in dev_rows_kept
        )
        logger.log_config(record | {"hyper": hyper()})
        orders: dict[int, list[int]] = {}
        if state["step"] == 0 and not state["dev_history"] and run_eval(logger):
            state["status"] = "EARLY_STOPPED"
        while state["status"] == "RUNNING":
            if rerank_async is not None and (static := rerank_async.poll_static()) is not None:
                apply_static(*static, logger)
            if rerank_async is not None and (done := rerank_async.poll()) is not None:
                mined_step, kept, rerank_stats = done  # N_DENSE đã lọc của lần eval ở `mined_step`
                apply_mined(mined_step, kept, rerank_stats, logger)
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
            result = backward_training_batch(
                model,
                batch,
                run.temperature,
                torch_device,
                amp,
                scaler,
                cfg.train.gradcache_mini_batch_tokens,
                positive_pooling_of(cfg.data),
                optimizer,
                train_helpers,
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
            if step in cfg.train.snapshot_steps:
                save_snapshot(out, model, step)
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
            if torch_device.type == "cuda":
                # Đỉnh của bước: pha encode (bộ đếm riêng) và pha encode lại + bước optimizer.
                values["cuda_max_mem_gb"] = max(
                    result.stats.get("mem_peak_encode_gb", 0.0),
                    torch.cuda.max_memory_allocated(torch_device) / 2**30,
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
        "--rewind-to-best",
        action="store_true",
        help="resume từ đúng bước của best/ (trọng số, bước, epoch, lịch sử dev); optimizer và rng lấy từ last/",
    )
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
        rewind_to_best=args.rewind_to_best,
    )
    print(
        json.dumps(
            {"status": state["status"], "step": state["step"], "best": state["best"]},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
