"""Nạp cấu hình train dense từ YAML, kiểm chặt, không có giá trị mặc định trong code.

Bố cục (plan mục 7): mỗi ô của lưới 2 x 2 là một file YAML có khóa ``extends`` trỏ tới
``base.yaml``. File ô chỉ được ghi đè khóa đã có trong base, nên gõ sai tên khóa thì báo lỗi
thay vì lặng lẽ thêm khóa mới. Base giữ luật chung (lưới lr x temperature, seed, luật chọn
checkpoint) để cả bốn ô có cùng số lượt thử.

File ô chỉ được ghi đè các khóa trong ``CELL_OVERRIDABLE`` (backbone, lưới lr, dữ liệu train,
output_dir); phần còn lại của base.yaml bị khóa để bốn ô và ablation so sánh công bằng.

Giá trị chưa biết ghi ``"???"`` (theo quy ước MISSING của OmegaConf). Còn ``"???"`` sau khi
gộp thì báo lỗi, kèm danh sách khóa chưa điền.

Một lượt chạy chọn ``seed``, ``lr``, ``temperature`` từ CLI; giá trị phải nằm trong danh sách
khai báo ở YAML. ``output_dir`` và ``data.root`` (đường dẫn mount của gói dữ liệu, đổi theo môi trường;
dữ liệu vẫn được kiểm bằng sha256) có thể ghi đè. Mọi ghi đè được trả lại để ghi vào receipt.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

MISSING = "???"
# Khóa mà file ô được ghi đè; mọi khóa còn lại là cấu hình chung của base.yaml, khóa để các ô so sánh
# công bằng (batch, tối ưu, lịch lr, early stopping, đánh giá, seed, temperature, dữ liệu, mining).
# Mỗi họ tự chọn lưới lr và temperature nhưng số lượt thử phải bằng base (proposal 2.4.5: cùng số lượt thử).
CELL_OVERRIDABLE = frozenset(
    {
        "model.name",
        "model.revision",
        "model.pooling",
        "model.max_seq_length",
        "search.lr",
        # Lịch lr (07/11/2026 Toàn): ô được đặt trần epoch để lr giảm tuyến tính về 0; khóa cặp với warmup.
        "train.max_epochs",
        "train.warmup_ratio",
        "train.warmup_steps",
        # 17/11/2026: lr hằng sau warmup số bước cố định, giảm một nửa sau hai lần dev không cải thiện, trần epoch.
        "train.lr_plateau",
        # 23/11/2026: số lần dev không cải thiện thì giảm lr một nửa khi lr_plateau (mặc định 2; 1 = mỗi lần không cải thiện).
        "train.lr_halve_patience",
        # 18/11/2026: dạng giảm lr khi có trần epoch và không dùng plateau: linear (mặc định) hoặc cosine về 0.
        "train.lr_decay",
        # 17/11/2026: lưu model tại các bước cố định (checkpoint đăng ký trước, không chọn theo dev).
        "train.snapshot_steps",
        "data.pairs",
        # Corpus huấn luyện khác v49 (v51): gói riêng có FREEZE.json mới và đường dẫn units, metadata, graph của nó.
        "data.freeze_sha256",
        "data.units",
        "data.metadata",
        "data.graph_edges",
        "data.drop_negative_types",
        "data.positive_level",
        "data.article_sibling_order",
        "data.article_sibling_min_ratio",
        # Giao thức dev (không đổi dữ liệu train): dev phụ SOURCE_QA và khóa chọn checkpoint đi kèm.
        "data.extra_dev",
        "data.extra_dev_sha256",
        "data.pairs_extra",
        "data.pairs_extra_sha256",
        "data.exclude_articles",
        "data.exclude_articles_sha256",
        "data.official_train_repeat",
        "eval.select_origin",
        "eval.select_level",
        "eval.select_k",
        "eval.select_guard_k",
        "eval.select_guard_margin",
        # Ô giai đoạn 2 (13/11/2026) chỉ có 257 câu OFFICIAL, khoảng 4 bước mỗi epoch: 58 bước của base là quá
        # thưa để bắt đỉnh dev. Chỉ đổi lúc đánh giá, không đổi dữ liệu train hay khóa chọn checkpoint.
        "eval.every_steps",
        # 13/11/2026 (thiết kế lại sau khi rà loss và khóa chọn): khóa chọn đo đúng recall@10 trước rerank của C1
        # trên dev (file dev pipeline), negative dense đào lại theo model đang train ở mỗi lần eval, và nhịp eval,
        # warmup tính theo epoch của chính dữ liệu ô thay vì số bước cố định của bộ dữ liệu cũ.
        "eval.select_metric",
        "eval.evals_per_epoch",
        "train.warmup_epochs",
        # Khóa pipeline dùng ngưỡng 1 câu dev nên ô đặt min_delta 0; patience vẫn khóa chung ở base.
        "train.early_stopping_min_delta",
        "data.dev_pipeline",
        "data.dev_pipeline_sha256",
        "data.mine_dense_keep",
        "data.mine_dense_top_k",
        "data.mine_dense_ratio",
        "data.near_duplicates",
        "data.mine_rerank_model",
        "data.mine_rerank_revision",
        "data.mine_rerank_threshold",
        "data.mine_rerank_pool",
        "data.mine_rerank_device",
        "data.mine_rerank_async",
        "data.mine_rerank_cache",
        "data.mine_rerank_static",
        "data.negative_exclude_articles",
        "data.validity",
        "data.positive_bag",
        # 18/11/2026 (Toàn): mỗi họ mô hình được tinh chỉnh theo đúng họ; so sánh công bằng là cùng dữ liệu, cùng khóa
        # chọn và cùng ngân sách (số lượt thử, giờ GPU), không phải cùng siêu tham số. test_training_config ghim điều này.
        "search.temperature",
        "train.batch_queries",
        "train.gradcache_mini_batch_tokens",
        "train.weight_decay",
        "train.max_grad_norm",
        "train.early_stopping_patience",
        "train.time_budget_hours",
        "train.freeze_layers",
        "train.parallel_devices",
        "eval.batch_tokens",
        # 23/11/2026 (Toàn "sửa trainer đi"): GPU phụ cùng encode corpus lúc eval; không đổi dữ liệu hay khóa chọn.
        "eval.encode_devices",
        "output_dir",
    }
)
_SHA = r"^[0-9a-f]{40}$"
_REPO = r"^[\w.-]+/[\w.-]+$"

PositiveInt = Annotated[int, Field(gt=0)]
PositiveFloat = Annotated[float, Field(gt=0)]


class TrainingConfigError(ValueError):
    """YAML train dense sai cấu trúc, thiếu giá trị hoặc vi phạm miền giá trị."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ModelSpec(_Strict):
    name: Annotated[str, Field(pattern=_REPO)]
    revision: Annotated[str, Field(pattern=_SHA)]
    pooling: Literal["mean", "cls"]
    max_seq_length: PositiveInt
    # T4 (Turing) không chạy FlashAttention 2 (chú thích trong transformers modeling_modernbert.py).
    attn_implementation: Literal["sdpa", "eager"]


def _relative_data_path(value: str) -> str:
    path = PurePosixPath(value)
    if not value or "\\" in value or path.is_absolute() or ".." in path.parts:
        raise ValueError("phải là đường dẫn tương đối dạng posix trong gói dữ liệu")
    if path.parts[0] == "eval":
        raise ValueError("không được đọc eval/ khi train, mining hay chọn checkpoint")
    return value


class DataSpec(_Strict):
    root: Annotated[str, Field(min_length=1)]
    freeze: str
    # sha256 của chính FREEZE.json: ghim đúng phiên bản gói dữ liệu, không chỉ kiểm file khớp FREEZE đang mount.
    freeze_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    pairs: str
    units: str
    metadata: str
    graph_edges: str
    # Loại negative bỏ khỏi dữ liệu train (ablation: P1 bỏ N_TEMP). [] = dùng nguyên file pairs.
    drop_negative_types: list[Literal["N_LEX", "N_STRUCT", "N_TEMP", "N_DENSE"]]
    # Dev phụ không train: jsonl cùng schema pairs (split=dev, origin=SOURCE_QA) nằm ngoài gói v49, vì gói
    # dữ liệu là bản duy nhất không sửa. `extra_dev` là đường dẫn tương đối dưới `extra_dev_root` (mount của
    # gói dev phụ, đổi theo môi trường nên không vào resume_key); sha256 ghim đúng file. null = không dùng.
    extra_dev: str | None
    extra_dev_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None
    extra_dev_root: str | None
    # unit: positive là unit gán nhãn (luật cũ). article: bổ sung unit cùng Điều (tối đa `article_positive_cap`
    # positive mỗi câu, positive gốc luôn giữ) và loss gộp positive kiểu multiple-instance (logsumexp).
    positive_level: Literal["unit", "article"] = "unit"
    # Bag positive khi positive_level=article (22/11/2026): query = một bag chung cho mọi unit của mọi Điều gold (luật
    # cũ, chỉ cần một Điều điểm cao); article = mỗi Điều gold một bag, loss trung bình trên các Điều (khớp metric
    # recall trên mọi Điều gold, và dev_b/test_b chấm Điều phụ của câu dẫn nhiều Điều).
    positive_bag: Literal["query", "article"] = "query"
    article_positive_cap: PositiveInt = 4
    # Thứ tự chọn unit cùng Điều làm positive thêm. unit_id: thứ tự băm (luật cũ). relevance: giảm dần theo độ
    # trùng từ vựng có trọng số IDF với câu hỏi; chỉ giữ unit có điểm >= min_ratio x điểm unit gốc.
    article_sibling_order: Literal["unit_id", "relevance"] = "unit_id"
    article_sibling_min_ratio: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    # Thay file pairs của gói v49 bằng file pairs dựng lại (câu tổng hợp mới) nằm trong gói phụ; đường dẫn
    # tương đối dưới `extra_dev_root`, ghim sha256. null = dùng `pairs` của gói v49.
    pairs_extra: str | None = None
    pairs_extra_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    # Điều bị loại khỏi huấn luyện (tách theo Điều với panel đánh giá): json {"article_keys": [...]} dưới
    # `extra_dev_root`, ghim sha256. Câu train có positive chạm các Điều này bị từ chối (file pairs phải đã lọc),
    # negative chạm chúng bị bỏ và N_DENSE không đào chúng. null = không loại.
    exclude_articles: str | None = None
    exclude_articles_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    # Số lần mỗi câu OFFICIAL_QA trong một epoch (câu thật dài cùng văn phong test, số lượng ít). Được lẻ (22/11/2026,
    # 3,5 để câu chính thức chiếm khoảng 33% câu train): phần lẻ là tỉ lệ câu được thêm một bản, chọn cố định theo băm.
    official_train_repeat: Annotated[float, Field(ge=1)] = 1
    # Dev pipeline (training/pipeline_dev.py): exact, BM25, tập eligible tại ngày đăng và gold chính thức của câu
    # dev OFFICIAL, tính sẵn bằng runtime C1 v49; nằm dưới `extra_dev_root` (gói phụ), ghim sha256. null = không dùng.
    dev_pipeline: str | None = None
    dev_pipeline_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    # Negative dense đào lại ở mỗi lần eval bằng chính model đang train (kiểu ANCE): với mỗi câu train lấy
    # `mine_dense_top_k` unit điểm cao nhất, bỏ positive, unit cùng Điều/trùng văn bản/liên quan (luật in-batch),
    # unit không có Điều (phụ lục, biểu mẫu) và unit có điểm >= `mine_dense_ratio` x điểm positive cao nhất
    # (lọc false negative như TopK-PercPos), giữ `mine_dense_keep` unit làm N_DENSE. 0 = tắt.
    mine_dense_keep: Annotated[int, Field(ge=0)] = 0
    mine_dense_top_k: PositiveInt = 64
    mine_dense_ratio: Annotated[float, Field(gt=0, le=1)] = 0.95
    # Nhóm unit gần trùng văn bản (jsonl {unit_id, group}, đường dẫn tương đối trong gói, ghim trong FREEZE.json):
    # unit cùng nhóm được coi là tương đương như trùng văn bản, nên không làm negative in-batch, không bị đào làm
    # N_DENSE. Văn bản pháp luật lặp nội dung giữa các văn bản; null = chỉ dùng trùng chuẩn hóa và bản sao VBHN.
    near_duplicates: str | None = None
    # Lọc N_DENSE bằng reranker (Toàn duyệt 19/11/2026; ở câu ngoài 16% N_DENSE là false negative dù đã lọc theo
    # `mine_dense_ratio`): mỗi lần eval đào tới `mine_rerank_pool` ứng viên mỗi câu theo luật trên, reranker yes/no
    # (Yuanbao) trên `mine_rerank_device` bỏ ứng viên có điểm >= `mine_rerank_threshold` rồi giữ `mine_dense_keep`.
    # `mine_rerank_async`: lọc chạy nền trên GPU đó, train tiếp với N_DENSE cũ tới khi lọc xong (bước áp dụng ghi
    # trong mined_negatives.json). `mine_rerank_cache`: điểm chấm sẵn (jsonl {q, u, s}, trong gói, ghim FREEZE.json).
    # mine_rerank_model null = tắt.
    mine_rerank_model: Annotated[str, Field(pattern=_REPO)] | None = None
    mine_rerank_revision: Annotated[str, Field(pattern=_SHA)] | None = None
    mine_rerank_threshold: Annotated[float, Field(gt=0, le=1)] = 0.95
    mine_rerank_pool: PositiveInt = 8
    mine_rerank_device: str = "cuda:1"
    mine_rerank_async: bool = True
    mine_rerank_cache: str | None = None
    # Lọc luôn negative tĩnh (N_LEX, N_STRUCT) của câu train một lần lúc bắt đầu (bỏ negative điểm >= ngưỡng, unit đó
    # vào mask của câu), thay cho bước LLM khi không chạy được ở máy cục bộ (19/11/2026).
    mine_rerank_static: bool = False
    # Điều không được làm negative (tĩnh và N_DENSE), JSON danh sách khóa Điều dạng CorpusView (`doc::article:nhãn`),
    # trong gói, ghim FREEZE.json; dùng cho A_dev cộng A_test để Điều của tập giữ ra không lọt vào mining (19/11/2026).
    negative_exclude_articles: str | None = None
    # Hiệu lực theo unit (jsonl {unit_id, valid_from, valid_to}, trong gói, ghim FREEZE.json; 22/11/2026): unit không
    # còn hiệu lực tại `query_time` của câu bị bỏ khỏi xếp hạng dev và không được đào làm N_DENSE, cùng quy ước
    # `official.validity.in_force` và bộ chấm v2 `eval_retrieval.py`. null = không lọc (dev đo kiểu không lọc thời gian).
    validity: str | None = None

    @field_validator("drop_negative_types")
    @classmethod
    def check_drop_types(cls, values: list[str]) -> list[str]:
        return _unique(values)

    @field_validator(
        "freeze",
        "pairs",
        "units",
        "metadata",
        "graph_edges",
        "extra_dev",
        "pairs_extra",
        "exclude_articles",
        "dev_pipeline",
        "mine_rerank_cache",
        "negative_exclude_articles",
        "validity",
    )
    @classmethod
    def check_relative(cls, value: str | None) -> str | None:
        return value if value is None else _relative_data_path(value)

    @model_validator(mode="after")
    def check_extra_dev_pinned(self) -> DataSpec:
        if (self.extra_dev is None) != (self.extra_dev_sha256 is None):
            raise ValueError("extra_dev và extra_dev_sha256 phải cùng có hoặc cùng null")
        if (self.pairs_extra is None) != (self.pairs_extra_sha256 is None):
            raise ValueError("pairs_extra và pairs_extra_sha256 phải cùng có hoặc cùng null")
        if (self.exclude_articles is None) != (self.exclude_articles_sha256 is None):
            raise ValueError(
                "exclude_articles và exclude_articles_sha256 phải cùng có hoặc cùng null"
            )
        if self.exclude_articles is not None and self.extra_dev is None:
            raise ValueError("exclude_articles cần extra_dev (cùng gói phụ, cùng extra_dev_root)")
        if self.article_sibling_min_ratio > 0 and self.article_sibling_order != "relevance":
            raise ValueError("article_sibling_min_ratio > 0 cần article_sibling_order = relevance")
        if self.pairs_extra is not None and self.extra_dev is None:
            raise ValueError("pairs_extra cần extra_dev (cùng gói phụ, cùng extra_dev_root)")
        if (self.dev_pipeline is None) != (self.dev_pipeline_sha256 is None):
            raise ValueError("dev_pipeline và dev_pipeline_sha256 phải cùng có hoặc cùng null")
        if self.mine_dense_keep and self.mine_dense_keep > self.mine_dense_top_k:
            raise ValueError("mine_dense_keep không được lớn hơn mine_dense_top_k")
        if (self.mine_rerank_model is None) != (self.mine_rerank_revision is None):
            raise ValueError(
                "mine_rerank_model và mine_rerank_revision phải cùng có hoặc cùng null"
            )
        if self.mine_rerank_model is not None and not (
            0 < self.mine_dense_keep <= self.mine_rerank_pool <= self.mine_dense_top_k
        ):
            raise ValueError(
                "lọc reranker cần 0 < mine_dense_keep <= mine_rerank_pool <= mine_dense_top_k"
            )
        if self.mine_rerank_static and self.mine_rerank_model is None:
            raise ValueError("mine_rerank_static cần mine_rerank_model")
        if self.mine_rerank_cache is not None and self.mine_rerank_model is None:
            raise ValueError("mine_rerank_cache cần mine_rerank_model")
        return self

    @field_validator("pairs")
    @classmethod
    def check_pairs_under_train(cls, value: str) -> str:
        if PurePosixPath(value).parts[0] != "train":
            raise ValueError("pairs phải nằm trong train/")
        return value


class TrainSpec(_Strict):
    batch_queries: PositiveInt
    # Chống học thuộc (18/11/2026): đóng băng lớp embedding và N lớp transformer dưới cùng của backbone, chỉ train các
    # lớp trên. 0 = train toàn bộ (luật cũ). Giảm số tham số thay đổi để giữ năng lực tổng quát của mô hình gốc.
    freeze_layers: Annotated[int, Field(ge=0)] = 0
    # GPU phụ (vd ["cuda:1"]) cùng làm bước GradCache (23/11/2026, Toàn "làm mục 1"): mini-batch chia vòng tròn cho GPU
    # train và các bản sao, gradient của bản sao cộng về model chính trước bước optimizer. Cùng batch, cùng loss toàn
    # batch nên gradient như một GPU (khác sai số số học và mặt nạ dropout). Bản sao cũng encode corpus lúc eval.
    # [] = một GPU như trước.
    parallel_devices: list[str] = Field(default_factory=list)
    # null: tắt GradCache (cả batch vừa VRAM). Số nguyên: tổng token tối đa mỗi mini-batch
    # (như ``mini_batch_num_tokens`` của sentence-transformers), vì độ dài window lệch rất xa.
    gradcache_mini_batch_tokens: PositiveInt | None
    gradient_checkpointing: bool
    # Hai cách khởi động lr, loại trừ nhau theo max_epochs: có trần thì dùng tỉ lệ trên tổng bước (lr
    # giảm tuyến tính về 0 ở bước cuối); không trần (null) thì dùng số bước cố định và lr giữ hằng.
    warmup_ratio: Annotated[float, Field(ge=0, lt=1)] | None
    warmup_steps: PositiveInt | None
    # Không trần epoch: warmup tính theo phần epoch của chính dữ liệu ô (ví dụ 0,1), thay cho warmup_steps.
    warmup_epochs: Annotated[float, Field(gt=0, le=1)] | None = None
    # lr hằng sau warmup số bước cố định, giảm một nửa sau hai lần dev liên tiếp không cải thiện (cùng tín hiệu
    # với early stopping), max_epochs là trần epoch chứ không phải điểm lr về 0. Chỉ dùng với max_epochs có trần.
    lr_plateau: bool = False
    # Số lần dev liên tiếp không cải thiện thì giảm lr một nửa (chỉ khi lr_plateau; 23/11/2026, Toàn: "cứ không cải thiện giảm 1 nửa lr").
    lr_halve_patience: PositiveInt = 2
    # Dạng giảm lr về 0 ở bước cuối của trần epoch (chỉ khi max_epochs có trần và lr_plateau false): tuyến tính hoặc cosine,
    # cùng warmup_ratio. Phải chạy hết trần epoch để lr về 0, nên cần time_budget_hours đủ cho trần epoch.
    lr_decay: Literal["linear", "cosine"] = "linear"
    # Bước optimizer cần lưu thêm model vào `step-<bước>/` (không đổi lịch, dev hay chọn best). Rỗng = không lưu.
    snapshot_steps: list[PositiveInt] = []
    weight_decay: Annotated[float, Field(ge=0)]
    max_grad_norm: PositiveFloat
    # null: không đặt trần, train tới khi early stopping dừng (bão hòa); khi đó bắt buộc có
    # early_stopping_patience và warmup_steps, vì không biết tổng bước nên lr không thể giảm tuyến tính.
    max_epochs: PositiveInt | None
    # Số lần đánh giá dev liên tiếp không cải thiện thì dừng; null: chạy hết max_epochs.
    early_stopping_patience: PositiveInt | None
    # Mức tăng tối thiểu (recall@10 hoặc MRR@10, thang 0-1) để một lần eval tính là cải thiện và reset patience.
    # Dev chính thức chỉ 41 câu nên dao động nhỏ là nhiễu; best vẫn chọn theo khóa đầy đủ, không đổi.
    early_stopping_min_delta: Annotated[float, Field(ge=0)]
    # Ngân sách một phiên (Kaggle giới hạn 12 giờ mỗi phiên); hết thì lưu last/ và thoát để resume.
    time_budget_hours: PositiveFloat | None
    precision: Literal["fp32", "fp16", "bf16"]

    @model_validator(mode="after")
    def check_schedule(self) -> TrainSpec:
        if self.lr_decay != "linear" and (self.lr_plateau or self.max_epochs is None):
            raise ValueError("lr_decay cosine cần max_epochs có trần và lr_plateau false")
        if self.lr_plateau:
            if self.max_epochs is None:
                raise ValueError("lr_plateau cần max_epochs làm trần epoch")
            if (
                self.warmup_steps is None
                or self.warmup_ratio is not None
                or self.warmup_epochs is not None
            ):
                raise ValueError(
                    "lr_plateau: dùng warmup_steps cố định, đặt warmup_ratio và warmup_epochs null"
                )
            return self
        if self.max_epochs is None:
            if self.early_stopping_patience is None:
                raise ValueError(
                    "max_epochs null cần early_stopping_patience, nếu không không bao giờ dừng"
                )
            if (self.warmup_steps is None) == (
                self.warmup_epochs is None
            ) or self.warmup_ratio is not None:
                raise ValueError(
                    "max_epochs null: dùng đúng một trong warmup_steps/warmup_epochs, đặt warmup_ratio null"
                )
        elif (
            self.warmup_ratio is None
            or self.warmup_steps is not None
            or self.warmup_epochs is not None
        ):
            raise ValueError(
                "max_epochs có trần: dùng warmup_ratio, đặt warmup_steps và warmup_epochs null"
            )
        return self


def _unique(values: list) -> list:
    if len(set(values)) != len(values):
        raise ValueError("không được có giá trị trùng")
    return values


class SearchSpec(_Strict):
    """Lưới chỉnh tham số; giữ chung ở base.yaml để bốn ô có cùng số lượt thử."""

    lr: Annotated[list[PositiveFloat], Field(min_length=1)]
    temperature: Annotated[list[PositiveFloat], Field(min_length=1)]

    @field_validator("lr", "temperature")
    @classmethod
    def check_distinct(cls, values: list[float]) -> list[float]:
        return _unique(values)


class EvalSpec(_Strict):
    # Đúng một trong hai: số bước cố định giữa hai lần eval, hoặc số lần eval mỗi epoch của dữ liệu ô.
    every_steps: PositiveInt | None
    evals_per_epoch: PositiveInt | None = None
    # Tổng token sau padding mỗi batch khi encode corpus/dev để đánh giá (không gradient).
    batch_tokens: PositiveInt
    # recall@10: dense thuần trên toàn corpus (luật cũ, cùng select_origin/select_level/select_k/guard).
    # pipeline_recall@10: recall@10 cấp Điều trước rerank của C1 trên file dev pipeline (đúng thước đo panel);
    # best và early stopping cùng một luật: chỉ tính cải thiện khi vượt best ít nhất 1 câu dev (1/n).
    select_metric: Literal["recall@10", "pipeline_recall@10"]
    # OFFICIAL_QA: luật gốc. OFFICIAL_QA+SOURCE_QA: trung bình đều recall@10 của hai nhóm dev (cần extra_dev).
    select_origin: Literal["OFFICIAL_QA", "OFFICIAL_QA+SOURCE_QA"]
    # unit: recall@10 cấp unit (luật 02/11). article: recall@10 cấp Điều, cùng cấp với Article Recall@10 của bộ test.
    select_level: Literal["unit", "article"] = "unit"
    # Độ sâu recall dùng chọn checkpoint: 10 (luật cũ) hoặc 100 (pool trước rerank, cần 100 trong `ks`).
    select_k: Literal[10, 100] = 10
    # Tiêu chí phụ (07/11/2026): checkpoint chỉ được chọn làm best khi recall cấp `select_level` ở độ sâu
    # `select_guard_k` trên `select_origin` không thấp hơn lần eval đầu (chưa train) quá `select_guard_margin`.
    # null: không áp dụng (luật cũ). Eval bước 0 luôn đủ điều kiện nên best không bao giờ rỗng.
    select_guard_k: Literal[10, 100] | None = None
    select_guard_margin: Annotated[float, Field(ge=0, le=1)] = 0.02
    ks: Annotated[list[PositiveInt], Field(min_length=1)]
    # GPU phụ (vd ["cuda:1"]) giữ bản sao encoder, đồng bộ trọng số trước mỗi lần eval và encode một phần corpus song
    # song với GPU train (23/11/2026: mỗi lần eval khoảng 45 phút, gần như toàn bộ là encode corpus trên một GPU).
    # [] = encode trên GPU train như trước.
    encode_devices: list[str] = Field(default_factory=list)

    @field_validator("ks")
    @classmethod
    def check_ks(cls, values: list[int]) -> list[int]:
        if values != sorted(set(values)) or 10 not in values:
            raise ValueError("ks phải tăng dần, không trùng và có 10")
        return values

    @model_validator(mode="after")
    def check_select_k_in_ks(self) -> EvalSpec:
        if (self.every_steps is None) == (self.evals_per_epoch is None):
            raise ValueError("dùng đúng một trong every_steps và evals_per_epoch")
        if self.select_metric == "pipeline_recall@10" and self.select_guard_k is not None:
            raise ValueError("pipeline_recall@10 không dùng guard")
        if self.select_k not in self.ks:
            raise ValueError("select_k phải nằm trong ks")
        if self.select_guard_k is not None and self.select_guard_k not in self.ks:
            raise ValueError("select_guard_k phải nằm trong ks")
        return self


class DenseTrainConfig(_Strict):
    model: ModelSpec
    data: DataSpec
    train: TrainSpec
    search: SearchSpec
    eval: EvalSpec
    seeds: Annotated[list[int], Field(min_length=1)]
    output_dir: Annotated[str, Field(min_length=1)]

    @field_validator("seeds")
    @classmethod
    def check_distinct_seeds(cls, values: list[int]) -> list[int]:
        return _unique(values)

    @model_validator(mode="after")
    def check_selection_has_data(self) -> DenseTrainConfig:
        if "SOURCE_QA" in self.eval.select_origin and self.data.extra_dev is None:
            raise ValueError("select_origin có SOURCE_QA nhưng data.extra_dev là null")
        if (self.eval.select_metric == "pipeline_recall@10") != (
            self.data.dev_pipeline is not None
        ):
            raise ValueError("pipeline_recall@10 dùng khi và chỉ khi có data.dev_pipeline")
        if self.eval.select_metric == "pipeline_recall@10" and self.train.early_stopping_min_delta:
            raise ValueError(
                "pipeline_recall@10 dùng ngưỡng 1 câu dev; đặt early_stopping_min_delta 0 để không có hai ngưỡng"
            )
        return self


class RunConfig(_Strict):
    """Cấu hình đã phân giải của một lượt chạy: config chung + lựa chọn trong lưới."""

    config: DenseTrainConfig
    seed: int
    lr: PositiveFloat
    temperature: PositiveFloat
    output_dir: Annotated[str, Field(min_length=1)]

    @model_validator(mode="after")
    def check_choice_in_declared_grid(self) -> RunConfig:
        if self.seed not in self.config.seeds:
            raise ValueError(f"seed {self.seed} không có trong seeds {self.config.seeds}")
        if self.lr not in self.config.search.lr:
            raise ValueError(f"lr {self.lr} không có trong search.lr {self.config.search.lr}")
        if self.temperature not in self.config.search.temperature:
            raise ValueError(
                f"temperature {self.temperature} không có trong "
                f"search.temperature {self.config.search.temperature}"
            )
        return self


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise TrainingConfigError(f"không đọc được {path}: {error}") from error
    if not isinstance(data, dict):
        raise TrainingConfigError(f"{path} phải là mapping YAML")
    return data


def _merge(base: dict, override: dict, prefix: str = "") -> dict:
    """Gộp đệ quy; khóa của override phải có sẵn trong base, cùng loại mapping/không mapping."""
    merged = dict(base)
    for key, value in override.items():
        dotted = f"{prefix}{key}"
        if key not in base:
            raise TrainingConfigError(f"khóa không có trong base: {dotted}")
        if isinstance(base[key], dict) != isinstance(value, dict):
            raise TrainingConfigError(f"khóa {dotted} khác loại mapping so với base")
        if not isinstance(value, dict) and dotted not in CELL_OVERRIDABLE:
            raise TrainingConfigError(
                f"khóa dùng chung đã khóa trong base.yaml, ô không được ghi đè: {dotted}"
            )
        merged[key] = _merge(base[key], value, f"{dotted}.") if isinstance(value, dict) else value
    return merged


def _missing_keys(data: Any, prefix: str = "") -> list[str]:
    if isinstance(data, dict):
        return [
            key for name, value in data.items() for key in _missing_keys(value, f"{prefix}{name}.")
        ]
    if isinstance(data, list):
        return [
            key
            for index, value in enumerate(data)
            for key in _missing_keys(value, f"{prefix}{index}.")
        ]
    return [prefix.rstrip(".")] if data == MISSING else []


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_config(path: str | Path) -> tuple[DenseTrainConfig, dict[str, str]]:
    """Đọc YAML của một ô (và base nếu có ``extends``); trả config và sha256 từng file."""
    path = Path(path)
    data = _read_yaml(path)
    files = {path.name: _sha256(path)}
    if "extends" in data:
        extends = data.pop("extends")
        if not isinstance(extends, str) or Path(extends).name != extends:
            raise TrainingConfigError("extends phải là tên file cùng thư mục")
        base_path = path.parent / extends
        base = _read_yaml(base_path)
        if "extends" in base:
            raise TrainingConfigError("base không được extends tiếp")
        data = _merge(base, data)
        # Ngân sách tinh chỉnh (18/11/2026): mỗi họ tự chọn lưới lr và temperature, nhưng số lượt thử
        # len(lr) x len(temperature) phải bằng của base.yaml (cùng công sức tìm, proposal 2.4.5).
        trials = len(data["search"]["lr"]) * len(data["search"]["temperature"])
        if trials != len(base["search"]["lr"]) * len(base["search"]["temperature"]):
            raise TrainingConfigError(
                "số lượt thử len(search.lr) x len(search.temperature) của ô phải bằng base.yaml "
                "(cùng số giá trị lượt thử)"
            )
        files[base_path.name] = _sha256(base_path)
    missing = _missing_keys(data)
    if missing:
        raise TrainingConfigError(f"chưa điền giá trị ({MISSING}): {', '.join(missing)}")
    try:
        config = DenseTrainConfig.model_validate(data)
    except ValidationError as error:
        raise TrainingConfigError(str(error)) from error
    return config, files


def resolve_run(
    path: str | Path,
    *,
    seed: int,
    lr: float,
    temperature: float,
    output_dir: str | None = None,
    data_root: str | None = None,
    extra_dev_root: str | None = None,
    time_budget_hours: float | None = None,
) -> tuple[RunConfig, dict]:
    """Phân giải một lượt chạy và dựng bản ghi để đưa vào ``config.json``/``receipt.json``.

    Bản ghi gồm config đã phân giải, sha256 từng file YAML, sha256 của config đã phân giải
    (JSON chuẩn hóa) và mọi giá trị lấy từ CLI.
    """
    config, files = load_config(path)
    overrides = {"seed": seed, "lr": lr, "temperature": temperature}
    if output_dir is not None:
        overrides["output_dir"] = output_dir
    if data_root is not None:
        if not data_root:
            raise TrainingConfigError("data_root rỗng")
        overrides["data_root"] = data_root
        config = config.model_copy(
            update={"data": config.data.model_copy(update={"root": data_root})}
        )
    if extra_dev_root is not None:
        if not extra_dev_root:
            raise TrainingConfigError("extra_dev_root rỗng")
        overrides["extra_dev_root"] = extra_dev_root
        config = config.model_copy(
            update={"data": config.data.model_copy(update={"extra_dev_root": extra_dev_root})}
        )
    if time_budget_hours is not None:
        # Ngân sách phiên theo hạn mức GPU còn lại của tài khoản; không nằm trong resume_key (xem dense._resume_key).
        if time_budget_hours <= 0:
            raise TrainingConfigError("time_budget_hours phải dương")
        overrides["time_budget_hours"] = time_budget_hours
        config = config.model_copy(
            update={
                "train": config.train.model_copy(update={"time_budget_hours": time_budget_hours})
            }
        )
    try:
        run = RunConfig.model_validate(
            {
                "config": config,
                "seed": seed,
                "lr": lr,
                "temperature": temperature,
                "output_dir": config.output_dir if output_dir is None else output_dir,
            }
        )
    except ValidationError as error:
        raise TrainingConfigError(str(error)) from error
    resolved = run.model_dump(mode="json")
    canonical = json.dumps(resolved, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    record = {
        "resolved": resolved,
        "resolved_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "yaml_sha256": files,
        "cli_overrides": overrides,
    }
    return run, record
