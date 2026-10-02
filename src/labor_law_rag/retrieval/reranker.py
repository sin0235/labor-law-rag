"""Reranker cố định và bộ chọn context phẳng cho B0."""

from __future__ import annotations

from math import isfinite

_MODEL_NAME = "BAAI/bge-reranker-v2-m3"
_MODEL_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
_MAX_SOURCE_CANDIDATES = 100


class B0RerankerError(ValueError):
    """Lỗi cấu hình model hoặc input reranker/context B0."""


def _load_components():
    """Nạp thư viện và model khi caller thực sự khởi tạo reranker."""
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError as error:
        raise RuntimeError("B0 reranker cần torch và transformers") from error

    tokenizer = AutoTokenizer.from_pretrained(_MODEL_NAME, revision=_MODEL_REVISION)
    model = AutoModelForSequenceClassification.from_pretrained(
        _MODEL_NAME, revision=_MODEL_REVISION
    )
    return torch, tokenizer, model


def _native_position_bound(model, tokenizer) -> int:
    limits = []
    for value in (
        getattr(getattr(model, "config", None), "max_position_embeddings", None),
        getattr(tokenizer, "model_max_length", None),
    ):
        if type(value) is int and 0 < value < 1_000_000_000:
            limits.append(value)
    if not limits:
        raise B0RerankerError("không xác định được giới hạn vị trí native của reranker")
    return min(limits)


def _encode_ids(tokenizer, text: str, label: str) -> list[int]:
    ids = tokenizer.encode(text, add_special_tokens=False, truncation=False)
    if not isinstance(ids, (list, tuple)) or any(type(token_id) is not int for token_id in ids):
        raise B0RerankerError(f"tokenizer trả token IDs không hợp lệ cho {label}")
    return list(ids)


def _passage_windows(tokenizer, text: str, passage_budget: int):
    if not getattr(tokenizer, "is_fast", False):
        raise B0RerankerError("reranker cần fast tokenizer để chia passage không mất nội dung")
    encoded = tokenizer(
        text,
        add_special_tokens=False,
        truncation=False,
        return_offsets_mapping=True,
    )
    token_ids = encoded.get("input_ids")
    offsets = encoded.get("offset_mapping")
    if (
        not isinstance(token_ids, list)
        or not token_ids
        or not isinstance(offsets, list)
        or len(offsets) != len(token_ids)
        or any(
            not isinstance(offset, (tuple, list))
            or len(offset) != 2
            or type(offset[0]) is not int
            or type(offset[1]) is not int
            or offset[0] < 0
            or offset[0] >= offset[1]
            or offset[1] > len(text)
            for offset in offsets
        )
    ):
        raise B0RerankerError("fast tokenizer trả passage offsets không hợp lệ")

    overlap = min(64, passage_budget // 4)
    start = 0
    while start < len(token_ids):
        end = min(start + passage_budget, len(token_ids))
        while True:
            passage_start = offsets[start][0]
            passage_end = offsets[end - 1][1]
            passage_text = text[passage_start:passage_end]
            chunk_ids = _encode_ids(tokenizer, passage_text, "passage slice")
            if chunk_ids and len(chunk_ids) <= passage_budget:
                yield passage_text, chunk_ids
                break
            end -= 1
            if end <= start:
                raise B0RerankerError(
                    "một token passage không thể vừa pair limit khi re-encode slice"
                )
        if end == len(token_ids):
            break
        start = max(start + 1, end - overlap)


def _finite_score(value, label: str) -> float:
    if isinstance(value, (bool, str, bytes)):
        raise B0RerankerError(f"{label} phải là số hữu hạn")
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise B0RerankerError(f"{label} phải là số hữu hạn") from error
    if not isfinite(score):
        raise B0RerankerError(f"{label} phải là số hữu hạn")
    return score


class B0Reranker:
    """Chấm mọi cửa sổ bằng cross-encoder cố định, không fine-tune."""

    def __init__(
        self,
        *,
        device: str | None = None,
        max_length: int = 1024,
        batch_size: int = 4,
    ):
        if type(max_length) is not int or max_length <= 0:
            raise B0RerankerError("max_length phải là số nguyên dương")
        if type(batch_size) is not int or batch_size <= 0:
            raise B0RerankerError("batch_size phải là số nguyên dương")
        if device is not None and (not isinstance(device, str) or not device.strip()):
            raise B0RerankerError("device phải là chuỗi không rỗng hoặc None")

        self.torch, self.tokenizer, self.model = _load_components()
        self.max_position_bound = _native_position_bound(self.model, self.tokenizer)
        if max_length > self.max_position_bound:
            raise B0RerankerError(
                f"max_length vượt giới hạn vị trí native {self.max_position_bound}"
            )
        self.max_length = max_length
        self.batch_size = batch_size
        target_device = device or ("cuda" if self.torch.cuda.is_available() else "cpu")
        try:
            self.device = self.torch.device(target_device)
            self.model.to(self.device)
            self.model.eval()
        except (RuntimeError, TypeError, ValueError) as error:
            raise B0RerankerError(
                f"không khởi tạo được device reranker: {target_device}"
            ) from error
        self.model_info = {
            "name": _MODEL_NAME,
            "revision": _MODEL_REVISION,
            "max_length": self.max_length,
            "batch_size": self.batch_size,
            "device": str(self.device),
        }

    def rerank(self, question: str, windows: list[dict]) -> list[dict]:
        """Trả cửa sổ đã xếp hạng; giữ nguyên text để audit và context."""
        if not isinstance(question, str) or not question.strip():
            raise B0RerankerError("question phải là chuỗi không rỗng")
        if not isinstance(windows, list):
            raise B0RerankerError("windows phải là list")
        if not windows:
            return []

        required_keys = {"unit_id", "source_entity_id", "text"}
        source_ids = set()
        unit_ids = set()
        for row in windows:
            if not isinstance(row, dict) or set(row) != required_keys:
                raise B0RerankerError("mỗi cửa sổ phải chỉ có unit_id, source_entity_id và text")
            for field in required_keys:
                value = row[field]
                if not isinstance(value, str) or not value.strip():
                    raise B0RerankerError(f"{field} phải là chuỗi không rỗng")
            if row["unit_id"] in unit_ids:
                raise B0RerankerError("windows có unit_id trùng")
            unit_ids.add(row["unit_id"])
            source_ids.add(row["source_entity_id"])
        if len(source_ids) > _MAX_SOURCE_CANDIDATES:
            raise B0RerankerError("B0 reranker nhận tối đa 100 source_entity_id duy nhất")

        query_ids = _encode_ids(self.tokenizer, question, "question")
        special_count = self.tokenizer.num_special_tokens_to_add(pair=True)
        if type(special_count) is not int or special_count < 0:
            raise B0RerankerError("tokenizer trả số pair special tokens không hợp lệ")
        passage_budget = self.max_length - len(query_ids) - special_count
        if passage_budget <= 0:
            raise B0RerankerError("question không vừa pair limit mà không bị cắt")

        features = []
        owners = []
        for owner, row in enumerate(windows):
            for passage_text, passage_ids in _passage_windows(
                self.tokenizer, row["text"], passage_budget
            ):
                feature = self.tokenizer(
                    question,
                    passage_text,
                    add_special_tokens=True,
                    truncation=False,
                    return_attention_mask=True,
                )
                input_ids = feature.get("input_ids")
                expected_length = len(query_ids) + len(passage_ids) + special_count
                if (
                    not isinstance(input_ids, list)
                    or len(input_ids) != expected_length
                    or len(input_ids) > self.max_length
                ):
                    raise B0RerankerError("tokenizer tạo pair vượt giới hạn hoặc làm mất token")
                features.append(feature)
                owners.append(owner)

        scores_by_window: list[float | None] = [None] * len(windows)
        with self.torch.inference_mode():
            for start in range(0, len(features), self.batch_size):
                feature_batch = features[start : start + self.batch_size]
                padded = self.tokenizer.pad(feature_batch, padding=True, return_tensors="pt")
                model_inputs = {
                    key: value.to(self.device) if hasattr(value, "to") else value
                    for key, value in padded.items()
                }
                output = self.model(**model_inputs)
                logits = getattr(output, "logits", None)
                if not self.torch.is_tensor(logits):
                    raise B0RerankerError("reranker không trả logits tensor")
                batch_count = len(feature_batch)
                if tuple(logits.shape) == (batch_count, 1):
                    batch_scores = logits[:, 0]
                elif tuple(logits.shape) == (batch_count,):
                    batch_scores = logits
                else:
                    raise B0RerankerError("reranker phải trả đúng một score cho mỗi pair")
                if not bool(self.torch.isfinite(batch_scores).all().item()):
                    raise B0RerankerError("reranker trả score NaN hoặc vô hạn")
                for owner, raw_score in zip(
                    owners[start : start + batch_count], batch_scores.detach().cpu().tolist()
                ):
                    score = _finite_score(raw_score, "reranker score")
                    current = scores_by_window[owner]
                    if current is None or score > current:
                        scores_by_window[owner] = score

        ranked = []
        for row, score in zip(windows, scores_by_window):
            if score is None:
                raise B0RerankerError("window không nhận được score")
            ranked.append({**row, "reranker_score": score})
        return sorted(
            ranked,
            key=lambda row: (
                -row["reranker_score"],
                row["source_entity_id"],
                row["unit_id"],
            ),
        )


def select_b0_context(ranked_windows: list[dict], tokenizer, *, token_budget: int) -> dict:
    """Chọn một cửa sổ tốt nhất mỗi Điều trong budget dành riêng cho evidence context."""
    if type(token_budget) is not int or token_budget <= 0:
        raise B0RerankerError("token_budget phải là số nguyên dương")
    if not isinstance(ranked_windows, list):
        raise B0RerankerError("ranked_windows phải là list")
    if not callable(getattr(tokenizer, "encode", None)):
        raise B0RerankerError("cần tokenizer có encode để đếm token chính xác")

    required_keys = {"unit_id", "source_entity_id", "text", "reranker_score"}
    source_ids = set()
    unit_ids = set()
    rows = []
    for row in ranked_windows:
        if not isinstance(row, dict) or set(row) != required_keys:
            raise B0RerankerError("mỗi ranked window có schema không hợp lệ")
        for field in ("unit_id", "source_entity_id", "text"):
            value = row[field]
            if not isinstance(value, str) or not value.strip():
                raise B0RerankerError(f"{field} phải là chuỗi không rỗng")
        if row["unit_id"] in unit_ids:
            raise B0RerankerError("ranked_windows có unit_id trùng")
        unit_ids.add(row["unit_id"])
        source_ids.add(row["source_entity_id"])
        rows.append({**row, "reranker_score": _finite_score(row["reranker_score"], "score")})
    if len(source_ids) > _MAX_SOURCE_CANDIDATES:
        raise B0RerankerError("B0 context nhận tối đa 100 source_entity_id duy nhất")

    best_by_source = {}
    for row in rows:
        current = best_by_source.get(row["source_entity_id"])
        if (
            current is None
            or row["reranker_score"] > current["reranker_score"]
            or (
                row["reranker_score"] == current["reranker_score"]
                and row["unit_id"] < current["unit_id"]
            )
        ):
            best_by_source[row["source_entity_id"]] = row
    winners = sorted(
        best_by_source.values(),
        key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]),
    )
    winner_ids = {row["unit_id"] for row in winners}

    selected = []
    selected_ids = set()
    selected_evidence = []
    rendered = ""
    for row in winners:
        evidence_id = f"E{len(selected_evidence) + 1}"
        candidate = {"evidence_id": evidence_id, "text": row["text"]}
        evidence = [*selected_evidence, candidate]
        candidate_text = "\n\n".join(
            f"[{item['evidence_id']}]\n{item['text']}" for item in evidence
        )
        count = len(tokenizer.encode(candidate_text, add_special_tokens=False))
        if type(count) is not int or count < 0:
            raise B0RerankerError("tokenizer trả token count không hợp lệ")
        if count > token_budget:
            continue
        selected.append(row)
        selected_ids.add(row["unit_id"])
        selected_evidence = evidence
        rendered = candidate_text

    omissions = []
    for row in sorted(
        rows,
        key=lambda item: (-item["reranker_score"], item["source_entity_id"], item["unit_id"]),
    ):
        if row["unit_id"] in selected_ids:
            continue
        reason = "DUPLICATE_SOURCE_ENTITY" if row["unit_id"] not in winner_ids else "OVER_BUDGET"
        omissions.append(
            {
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "reranker_score": row["reranker_score"],
                "reason": reason,
            }
        )

    token_count = len(tokenizer.encode(rendered, add_special_tokens=False))
    if type(token_count) is not int or token_count < 0:
        raise B0RerankerError("tokenizer trả token count không hợp lệ")
    status = "EMPTY" if not rows else "READY" if selected else "BUDGET_EXHAUSTED"
    return {
        "generator_context": {"evidence": selected_evidence, "text": rendered},
        "token_count": token_count,
        "token_budget": token_budget,
        "selected_windows": [
            {
                "evidence_id": f"E{index}",
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "reranker_score": row["reranker_score"],
            }
            for index, row in enumerate(selected, start=1)
        ],
        "omitted_windows": omissions,
        "status": status,
    }
