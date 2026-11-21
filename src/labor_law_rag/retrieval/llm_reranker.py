"""Reranker dạng LLM (zerank-2, Qwen3-Reranker) và reranker gộp, cùng hợp đồng `rerank` như `B0Reranker`.

Cách chấm theo model card (ghim revision):
- zerank-2: prompt chat với câu hỏi ở vai `system`, văn bản ở vai `user`; điểm là logit của token "Yes"
  (id 9454, `1_LogitScore/config.json`) tại vị trí cuối.
- Qwen3-Reranker: prompt yes/no có instruct; prefix, thân và suffix tokenize riêng rồi ghép như mã mẫu của model
  card; điểm là logit "yes" trừ logit "no" tại vị trí cuối.

Văn bản dài chia cửa sổ như `B0Reranker` (budget = max_length - phần cố định của prompt, overlap
min(64, budget // 4)) và lấy điểm lớn nhất. Mô hình chạy fp16 nhưng phép chiếu cuối (hidden x hàng lm_head) tính ở
fp32 để giảm điểm trùng. Cặp được sắp theo độ dài và gom batch theo tổng token, không cố định số cặp.

`EnsembleReranker` chấm cùng danh sách cửa sổ bằng từng model thành viên, chuẩn hóa z-score điểm của mỗi model trên
chính danh sách đó (pool của một câu) rồi cộng với trọng số bằng nhau; không có tham số học.
"""

from __future__ import annotations

from math import isfinite, sqrt

from labor_law_rag.retrieval.reranker import B0RerankerError

ZERANK2 = {
    "name": "zeroentropy/zerank-2-reranker",
    "revision": "5eae30d5ee3c6b2df2ef6d723bde45172d761c4c",
    "kind": "zerank",
    "yes_token_id": 9454,
}
QWEN3_RERANKER_8B = {
    "name": "Qwen/Qwen3-Reranker-8B",
    "revision": "77d193c791ed757ca307ee72715aa132723da912",
    "kind": "qwen3",
}
LLM_RERANKERS = {spec["name"]: spec for spec in (ZERANK2, QWEN3_RERANKER_8B)}
ENSEMBLE_ZR2_QWEN3_8B = {
    "name": "ensemble/zerank-2+qwen3-reranker-8b",
    "members": [ZERANK2["name"], QWEN3_RERANKER_8B["name"]],
    "fusion": "zscore_sum",
}
ENSEMBLE_ZR2_QWEN3_8B["revision"] = "+".join(
    LLM_RERANKERS[name]["revision"] for name in ENSEMBLE_ZR2_QWEN3_8B["members"]
)
ENSEMBLE_RERANKERS = {ENSEMBLE_ZR2_QWEN3_8B["name"]: ENSEMBLE_ZR2_QWEN3_8B}
# Mọi reranker ngoài bge-reranker-v2-m3 mà `C1Pipeline` nhận, kèm revision ghim.
RERANKER_SPECS = {**LLM_RERANKERS, **ENSEMBLE_RERANKERS}

QWEN3_INSTRUCT = (
    "Given a Vietnamese labor law question, retrieve legal provisions that answer the question"
)
QWEN3_PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the "
    'Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
)
QWEN3_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
# Prompt cố định có thể gộp token ở chỗ nối khác với khi tính phần cố định; giữ thêm chỗ dư như bản rà.
_FIXED_SLACK = 8
_LENGTH_SLACK = 16


def _prompt(question: str, passage: str) -> str:
    """Prompt của zerank-2."""
    return (
        f"<|im_start|>system\n{question}<|im_end|>\n<|im_start|>user\n{passage}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def zscore_fuse(member_scores: list[list[float]]) -> list[float]:
    """Cộng z-score của từng thành viên trên cùng danh sách; độ lệch chuẩn 0 thì chỉ trừ trung bình."""
    if not member_scores or len({len(scores) for scores in member_scores}) != 1:
        raise B0RerankerError("điểm thành viên phải cùng độ dài")
    fused = [0.0] * len(member_scores[0])
    for scores in member_scores:
        mean = sum(scores) / len(scores)
        std = sqrt(sum((value - mean) ** 2 for value in scores) / len(scores)) or 1.0
        for index, value in enumerate(scores):
            fused[index] += (value - mean) / std
    return fused


class LlmYesReranker:
    """Chấm cửa sổ bằng LLM reranker đã ghim; giữ model trên GPU suốt lượt chạy.

    `device="auto"` chia model qua các GPU nhìn thấy (accelerate `device_map="auto"`, giới hạn từng GPU bằng
    `max_memory`), dùng khi model không vừa một GPU (Qwen3-Reranker-8B fp16 trên T4).
    """

    def __init__(
        self,
        model_name: str,
        *,
        device: str | None = None,
        max_length: int = 1024,
        tokens_per_batch: int = 8192,
        dtype: str = "float16",
        max_memory: dict | None = None,
    ):
        spec = LLM_RERANKERS.get(model_name)
        if spec is None:
            raise B0RerankerError(f"reranker LLM không được hỗ trợ: {model_name}")
        if type(max_length) is not int or max_length <= 64:
            raise B0RerankerError("max_length phải là số nguyên lớn hơn 64")
        if type(tokens_per_batch) is not int or tokens_per_batch < max_length + _LENGTH_SLACK:
            raise B0RerankerError("tokens_per_batch phải chứa được ít nhất một cặp dài nhất")
        if dtype not in {"float16", "bfloat16", "float32"}:
            raise B0RerankerError("dtype phải là float16, bfloat16 hoặc float32")
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as error:
            raise RuntimeError("reranker LLM cần torch và transformers") from error

        self.torch = torch
        self.spec = spec
        self.kind = spec["kind"]
        self.max_length = max_length
        self.tokens_per_batch = tokens_per_batch
        self.tokenizer = AutoTokenizer.from_pretrained(spec["name"], revision=spec["revision"])
        if not getattr(self.tokenizer, "is_fast", False):
            raise B0RerankerError("reranker LLM cần fast tokenizer để chia cửa sổ theo offset")
        self.score_ids = self._score_token_ids()
        self.tokenizer.padding_side = "left"
        if self.tokenizer.pad_token_id is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
        target_device = device or (
            "cuda:1"
            if torch.cuda.is_available() and torch.cuda.device_count() > 1
            else "cuda"
            if torch.cuda.is_available()
            else "cpu"
        )
        try:
            load_kwargs = {"revision": spec["revision"], "torch_dtype": getattr(torch, dtype)}
            if target_device == "auto":
                load_kwargs["device_map"] = "auto"
                if max_memory:
                    load_kwargs["max_memory"] = max_memory
            elif torch.device(target_device).type == "cuda":
                # Nạp thẳng lên GPU, tránh giữ thêm một bản trọng số trong RAM (cần accelerate).
                load_kwargs["device_map"] = {"": target_device}
            self.model = AutoModelForCausalLM.from_pretrained(spec["name"], **load_kwargs)
            if target_device != "auto":
                self.model.to(torch.device(target_device))
            self.model.eval()
        except (RuntimeError, TypeError, ValueError) as error:
            raise B0RerankerError(
                f"không khởi tạo được reranker LLM trên {target_device}"
            ) from error
        self.device = self.model.get_input_embeddings().weight.device
        weight = self.model.get_output_embeddings().weight
        self.head = weight[self.score_ids].detach().to(torch.float32).clone()
        self.model_info = {
            "name": spec["name"],
            "revision": spec["revision"],
            "max_length": max_length,
            "tokens_per_batch": tokens_per_batch,
            "dtype": dtype,
            "score": "yes_logit_fp32_head"
            if self.kind == "zerank"
            else "yes_minus_no_logit_fp32_head",
            "device": target_device,
            "residency_policy": "GPU_RESIDENT",
        }

    def _score_token_ids(self) -> list[int]:
        if self.kind == "zerank":
            token_id = self.spec["yes_token_id"]
            if self.tokenizer.convert_ids_to_tokens(token_id) != "Yes":
                raise B0RerankerError("token chấm điểm của reranker không phải 'Yes'")
            return [token_id]
        ids = [self.tokenizer.convert_tokens_to_ids(token) for token in ("no", "yes")]
        if any(type(token_id) is not int or token_id < 0 for token_id in ids):
            raise B0RerankerError("tokenizer Qwen3-Reranker thiếu token 'no' hoặc 'yes'")
        return ids

    def _encode(self, text: str) -> list[int]:
        return self.tokenizer(text, add_special_tokens=False)["input_ids"]

    def _build(self, question: str, passage: str) -> list[int]:
        """Token ids đầy đủ của một cặp theo template của model."""
        if self.kind == "qwen3":
            body = f"<Instruct>: {QWEN3_INSTRUCT}\n<Query>: {question}\n<Document>: {passage}"
            return self._encode(QWEN3_PREFIX) + self._encode(body) + self._encode(QWEN3_SUFFIX)
        return self._encode(_prompt(question, passage))

    def _windows(self, question: str, passage: str) -> list[str]:
        fixed = len(self._build(question, "")) + _FIXED_SLACK
        budget = self.max_length - fixed
        if budget <= 16:
            raise B0RerankerError("question không vừa max_length của reranker")
        offsets = self.tokenizer(passage, add_special_tokens=False, return_offsets_mapping=True)[
            "offset_mapping"
        ]
        if len(offsets) <= budget:
            return [passage]
        windows, start, overlap = [], 0, min(64, budget // 4)
        while start < len(offsets):
            end = min(start + budget, len(offsets))
            windows.append(passage[offsets[start][0] : offsets[end - 1][1]])
            if end == len(offsets):
                break
            start = max(start + 1, end - overlap)
        return windows

    def _score_batch(self, batch: list[list[int]]) -> list[float]:
        torch = self.torch
        width = max(len(ids) for ids in batch)
        pad = self.tokenizer.pad_token_id
        input_ids = torch.tensor([[pad] * (width - len(x)) + x for x in batch], device=self.device)
        mask = torch.tensor(
            [[0] * (width - len(x)) + [1] * len(x) for x in batch], device=self.device
        )
        with torch.inference_mode():
            hidden = self.model.model(
                input_ids=input_ids, attention_mask=mask, use_cache=False
            ).last_hidden_state
            selected = hidden[:, -1].to(torch.float32) @ self.head.to(hidden.device).T
            logits = selected[:, 0] if self.kind == "zerank" else selected[:, 1] - selected[:, 0]
        if not bool(torch.isfinite(logits).all().item()):
            raise B0RerankerError("reranker LLM trả score NaN hoặc vô hạn")
        return logits.cpu().tolist()

    def rerank(self, question: str, windows: list[dict], *, source_budget: int = 100) -> list[dict]:
        """Trả cửa sổ đã xếp hạng theo điểm giảm dần; giữ nguyên text để audit và context."""
        _validate(question, windows, source_budget)
        if not windows:
            return []
        items = []
        for owner, row in enumerate(windows):
            for passage in self._windows(question, row["text"]):
                ids = self._build(question, passage)
                if len(ids) > self.max_length + _LENGTH_SLACK:
                    raise B0RerankerError("cặp vượt max_length sau khi chia cửa sổ")
                items.append((len(ids), owner, ids))
        items.sort(key=lambda item: item[0])
        best: list[float | None] = [None] * len(windows)
        batch: list[tuple[int, int, list[int]]] = []
        for item in [*items, None]:
            if item is not None and (
                not batch or (len(batch) + 1) * item[0] <= self.tokens_per_batch
            ):
                batch.append(item)
                continue
            if batch:
                for (_, owner, _), score in zip(
                    batch, self._score_batch([ids for _, _, ids in batch]), strict=True
                ):
                    if not isfinite(score):
                        raise B0RerankerError("reranker LLM trả score NaN hoặc vô hạn")
                    if best[owner] is None or score > best[owner]:
                        best[owner] = score
            batch = [item] if item is not None else []
        if any(score is None for score in best):
            raise B0RerankerError("window không nhận được score")
        return _ranked(windows, best)


class EnsembleReranker:
    """Gộp nhiều `LlmYesReranker` bằng tổng z-score trên danh sách cửa sổ của mỗi câu.

    `placement` ánh xạ tên model thành viên sang `{"device": ..., "max_memory": ...}`; thiếu thì dùng `device`.
    Điểm gốc của từng thành viên ở lần gọi gần nhất giữ trong `last_member_scores` (unit_id -> điểm) để audit.
    """

    def __init__(
        self,
        name: str,
        *,
        device: str | None = None,
        max_length: int = 1024,
        tokens_per_batch: int = 8192,
        placement: dict | None = None,
        members: list | None = None,
    ):
        spec = ENSEMBLE_RERANKERS.get(name)
        if spec is None:
            raise B0RerankerError(f"reranker gộp không được hỗ trợ: {name}")
        self.spec = spec
        if members is None:
            placement = placement or {}
            members = [
                LlmYesReranker(
                    member,
                    device=(placement.get(member) or {}).get("device", device),
                    max_length=max_length,
                    tokens_per_batch=tokens_per_batch,
                    max_memory=(placement.get(member) or {}).get("max_memory"),
                )
                for member in spec["members"]
            ]
        if [member.model_info["name"] for member in members] != spec["members"]:
            raise B0RerankerError("thành viên reranker gộp không khớp spec")
        self.members = members
        self.last_member_scores: dict[str, dict[str, float]] = {}
        self.model_info = {
            "name": spec["name"],
            "revision": spec["revision"],
            "fusion": spec["fusion"],
            "max_length": max_length,
            "members": [dict(member.model_info) for member in members],
            "device": ",".join(str(member.model_info["device"]) for member in members),
            "residency_policy": "GPU_RESIDENT",
        }

    def rerank(self, question: str, windows: list[dict], *, source_budget: int = 100) -> list[dict]:
        _validate(question, windows, source_budget)
        if not windows:
            return []
        member_scores = []
        self.last_member_scores = {}
        for member in self.members:
            by_unit = {
                row["unit_id"]: row["reranker_score"]
                for row in member.rerank(
                    question, [dict(row) for row in windows], source_budget=source_budget
                )
            }
            if set(by_unit) != {row["unit_id"] for row in windows}:
                raise B0RerankerError("thành viên reranker gộp thiếu hoặc thêm unit")
            self.last_member_scores[member.model_info["name"]] = by_unit
            member_scores.append([by_unit[row["unit_id"]] for row in windows])
        return _ranked(windows, zscore_fuse(member_scores))


def _validate(question: str, windows: list[dict], source_budget: int) -> None:
    if type(source_budget) is not int or source_budget < 1:
        raise B0RerankerError("source_budget phải là số nguyên dương")
    if not isinstance(question, str) or not question.strip():
        raise B0RerankerError("question phải là chuỗi không rỗng")
    if not isinstance(windows, list):
        raise B0RerankerError("windows phải là list")
    required = {"unit_id", "source_entity_id", "text"}
    unit_ids, source_ids = set(), set()
    for row in windows:
        if not isinstance(row, dict) or set(row) != required:
            raise B0RerankerError("mỗi cửa sổ phải chỉ có unit_id, source_entity_id và text")
        for field in required:
            if not isinstance(row[field], str) or not row[field].strip():
                raise B0RerankerError(f"{field} phải là chuỗi không rỗng")
        if row["unit_id"] in unit_ids:
            raise B0RerankerError("windows có unit_id trùng")
        unit_ids.add(row["unit_id"])
        source_ids.add(row["source_entity_id"])
    if len(source_ids) > source_budget:
        raise B0RerankerError(f"reranker nhận tối đa {source_budget} source_entity_id duy nhất")


def _ranked(windows: list[dict], scores: list[float]) -> list[dict]:
    ranked = [
        {**row, "reranker_score": float(score)} for row, score in zip(windows, scores, strict=True)
    ]
    return sorted(
        ranked,
        key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]),
    )


def make_llm_reranker(name: str, **kwargs) -> LlmYesReranker | EnsembleReranker:
    """Dựng reranker LLM hoặc reranker gộp theo tên trong `RERANKER_SPECS`."""
    if name in ENSEMBLE_RERANKERS:
        return EnsembleReranker(name, **kwargs)
    kwargs.pop("placement", None)
    return LlmYesReranker(name, **kwargs)
