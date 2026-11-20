"""Reranker dạng LLM chấm token "yes" với cùng hợp đồng `rerank` như `B0Reranker`.

Hai khuôn prompt, mỗi model ghim revision:
- `zerank` (zerank-2, theo model card): câu hỏi ở vai `system`, văn bản ở vai `user`; điểm là logit của token
  "Yes" (id 9454, `1_LogitScore/config.json`) tại vị trí cuối.
- `qwen3_yesno` (Yuanbao-Reranker): khuôn Qwen3-Reranker, đúng như bộ chấm Toàn dùng ngày 19/11/2026
  (`training/mine_rerank.py` nhánh `sang/recover-toan-2026-11-19`, kernel thi `n2min43/tlcn-reranker-bakeoff*`):
  system "Judge whether…", user `<Instruct>/<Query>/<Document>`, assistant mở sẵn khối `<think>` rỗng. Điểm là
  logit("yes") - logit("no"), cùng thứ tự với xác suất softmax trên hai token đó mà bộ chấm của Toàn trả về.
Văn bản dài chia cửa sổ như `B0Reranker` (budget = max_length - phần cố định của prompt, overlap
min(64, budget // 4)) và lấy điểm lớn nhất; bộ chấm của Toàn cắt văn bản ở 1024 token thay vì chia cửa sổ.
Mô hình chạy fp16 nhưng phép chiếu cuối (hidden x hàng lm_head) tính ở fp32 để giảm điểm trùng. Cặp được sắp
theo độ dài và gom batch theo tổng token, không cố định số cặp.
"""

from __future__ import annotations

from math import isfinite

from labor_law_rag.retrieval.reranker import B0RerankerError

ZERANK2 = {
    "name": "zeroentropy/zerank-2-reranker",
    "revision": "5eae30d5ee3c6b2df2ef6d723bde45172d761c4c",
    "template": "zerank",
    "yes_token": "Yes",
    "yes_token_id": 9454,
}
# Revision lấy từ receipt kernel thi reranker của Toàn (19/11/2026).
YUANBAO_4B = {
    "name": "Yuanbao-Search/Yuanbao-Reranker-4B",
    "revision": "da0c4ab64803e04b91feaf5b472019bd2f369907",
    "template": "qwen3_yesno",
    "yes_token": "yes",
    "no_token": "no",
}
YUANBAO_0P6B = {
    "name": "Yuanbao-Search/Yuanbao-Reranker-0.6B",
    "revision": "0101299a7937a016848d8d55b092f6e31cfa312d",
    "template": "qwen3_yesno",
    "yes_token": "yes",
    "no_token": "no",
}
LLM_RERANKERS = {spec["name"]: spec for spec in (ZERANK2, YUANBAO_4B, YUANBAO_0P6B)}
# Prompt cố định có thể gộp token ở chỗ nối khác với khi tính phần cố định; giữ thêm chỗ dư như bản rà.
_FIXED_SLACK = 8
_LENGTH_SLACK = 16

QWEN3_INSTRUCTION = (
    "Given a Vietnamese legal question, retrieve the legal provision that answers the question"
)
_QWEN3_SYSTEM = (
    "Judge whether the Document meets the requirements based on the Query and the Instruct provided. "
    'Note that the answer can only be "yes" or "no".'
)
_QWEN3_PREFIX = f"<|im_start|>system\n{_QWEN3_SYSTEM}<|im_end|>\n<|im_start|>user\n"
_QWEN3_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def _prompt(question: str, passage: str) -> str:
    """Khuôn zerank-2."""
    return (
        f"<|im_start|>system\n{question}<|im_end|>\n<|im_start|>user\n{passage}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def _prompt_qwen3_yesno(question: str, passage: str) -> str:
    """Khuôn Qwen3-Reranker (Yuanbao)."""
    body = f"<Instruct>: {QWEN3_INSTRUCTION}\n\n<Query>: {question}\n\n<Document>: {passage}"
    return _QWEN3_PREFIX + body + _QWEN3_SUFFIX


PROMPTS = {"zerank": _prompt, "qwen3_yesno": _prompt_qwen3_yesno}


def _score_token_ids(tokenizer, spec: dict) -> list[int]:
    """Id token chấm điểm: [yes] hoặc [yes, no]. Kiểm đúng token, không đoán id."""
    names = [spec["yes_token"], *([spec["no_token"]] if "no_token" in spec else [])]
    if "yes_token_id" in spec:
        ids = [spec["yes_token_id"]]
    else:
        ids = [tokenizer.convert_tokens_to_ids(name) for name in names]
    if any(
        not isinstance(i, int) or tokenizer.convert_ids_to_tokens(i) != name
        for i, name in zip(ids, names, strict=True)
    ):
        raise B0RerankerError(f"token chấm điểm của reranker không phải {names}")
    if len(set(ids)) != len(ids):
        raise B0RerankerError("token yes và no trùng id")
    return ids


def _combine(logits):
    """logit của [yes] -> logit yes; của [yes, no] -> logit yes - logit no (cùng thứ tự với softmax 2 token)."""
    return logits[:, 0] if logits.shape[1] == 1 else logits[:, 0] - logits[:, 1]


class LlmYesReranker:
    """Chấm cửa sổ bằng LLM reranker đã ghim; giữ model trên GPU suốt lượt chạy."""

    def __init__(
        self,
        model_name: str,
        *,
        device: str | None = None,
        max_length: int = 1024,
        tokens_per_batch: int = 8192,
        dtype: str = "float16",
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
        self.max_length = max_length
        self.tokens_per_batch = tokens_per_batch
        self.tokenizer = AutoTokenizer.from_pretrained(spec["name"], revision=spec["revision"])
        if not getattr(self.tokenizer, "is_fast", False):
            raise B0RerankerError("reranker LLM cần fast tokenizer để chia cửa sổ theo offset")
        self.token_ids = _score_token_ids(self.tokenizer, spec)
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
            self.device = torch.device(target_device)
            load_kwargs = {"revision": spec["revision"], "torch_dtype": getattr(torch, dtype)}
            if self.device.type == "cuda":
                # Nạp thẳng lên GPU, tránh giữ thêm một bản trọng số trong RAM (cần accelerate).
                load_kwargs["device_map"] = {"": str(self.device)}
            self.model = AutoModelForCausalLM.from_pretrained(spec["name"], **load_kwargs)
            self.model.to(self.device)
            self.model.eval()
        except (RuntimeError, TypeError, ValueError) as error:
            raise B0RerankerError(
                f"không khởi tạo được reranker LLM trên {target_device}"
            ) from error
        weight = self.model.get_output_embeddings().weight
        self.head = weight[self.token_ids].detach().to(torch.float32).clone()
        self.model_info = {
            "name": spec["name"],
            "revision": spec["revision"],
            "template": spec["template"],
            "max_length": max_length,
            "tokens_per_batch": tokens_per_batch,
            "dtype": dtype,
            "score": "yes_logit_fp32_head"
            if len(self.token_ids) == 1
            else "yes_minus_no_logit_fp32_head",
            "device": str(self.device),
            "residency_policy": "GPU_RESIDENT",
        }

    def _encode(self, text: str) -> list[int]:
        return self.tokenizer(text, add_special_tokens=False)["input_ids"]

    def _prompt(self, question: str, passage: str) -> str:
        return PROMPTS[self.spec["template"]](question, passage)

    def _windows(self, question: str, passage: str) -> list[str]:
        fixed = len(self._encode(self._prompt(question, ""))) + _FIXED_SLACK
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
            hidden = self.model.model(input_ids=input_ids, attention_mask=mask).last_hidden_state
            logits = _combine(hidden[:, -1].to(torch.float32) @ self.head.to(hidden.device).T)
        if not bool(torch.isfinite(logits).all().item()):
            raise B0RerankerError("reranker LLM trả score NaN hoặc vô hạn")
        return logits.cpu().tolist()

    def rerank(self, question: str, windows: list[dict], *, source_budget: int = 100) -> list[dict]:
        """Trả cửa sổ đã xếp hạng theo điểm giảm dần; giữ nguyên text để audit và context."""
        if type(source_budget) is not int or source_budget < 1:
            raise B0RerankerError("source_budget phải là số nguyên dương")
        if not isinstance(question, str) or not question.strip():
            raise B0RerankerError("question phải là chuỗi không rỗng")
        if not isinstance(windows, list):
            raise B0RerankerError("windows phải là list")
        if not windows:
            return []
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

        items = []
        for owner, row in enumerate(windows):
            for passage in self._windows(question, row["text"]):
                ids = self._encode(self._prompt(question, passage))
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

        ranked = []
        for row, score in zip(windows, best, strict=True):
            if score is None:
                raise B0RerankerError("window không nhận được score")
            ranked.append({**row, "reranker_score": float(score)})
        return sorted(
            ranked,
            key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]),
        )
