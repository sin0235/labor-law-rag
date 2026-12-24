"""Lọc N_DENSE bằng reranker yes/no (Yuanbao-Reranker) trên GPU riêng, chạy nền (Toàn duyệt 19/11/2026).

Đo 19/11: N_DENSE mà P1 tự đào (đã bỏ ứng viên có điểm >= 0,95 x positive) vẫn có 16% false negative ở câu ngoài theo LLM.
Mỗi lần eval, trainer đào tới `pool` ứng viên mỗi câu; `MineReranker.filter` bỏ ứng viên reranker chấm >= ngưỡng rồi giữ
`keep` ứng viên đầu theo thứ tự đào. Điểm tính đúng như kernel chấm ngoại tuyến (`neg_denoise_2026-11-19/score_kernel`:
cùng instruction, cùng prompt, cắt 1024 token văn bản), nên điểm ngoại tuyến dùng làm cache được. `AsyncFilter` chạy lọc
trong một luồng để GPU train không phải chờ; kết quả lấy ra bằng `poll` ở đầu bước train.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping
from typing import Any

INSTRUCTION = (
    "Given a Vietnamese legal question, retrieve the legal provision that answers the question"
)
SYSTEM = (
    "Judge whether the Document meets the requirements based on the Query and the Instruct provided. "
    'Note that the answer can only be "yes" or "no".'
)
PREFIX = f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n"
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
MAX_DOC = 1024


def yuanbao_scorer(name: str, revision: str, device: str, token_budget: int = 32768) -> Callable:
    """Hàm chấm danh sách (câu hỏi, văn bản) -> xác suất "yes", nạp model một lần trên `device`."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(name, revision=revision, padding_side="left")
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    use_cuda = device.startswith("cuda") and torch.cuda.is_available()
    if use_cuda:
        major, _ = torch.cuda.get_device_capability(device)
        if major >= 8:
            torch.set_float32_matmul_precision("high")
        dtype = torch.bfloat16 if major >= 8 and torch.cuda.is_bf16_supported() else torch.float16
    else:
        dtype = torch.float32
    load_kwargs: dict[str, Any] = {"revision": revision, "torch_dtype": dtype}
    if use_cuda:
        load_kwargs["attn_implementation"] = "sdpa"
    try:
        model: Any = AutoModelForCausalLM.from_pretrained(name, **load_kwargs)
    except (TypeError, ValueError):
        load_kwargs.pop("attn_implementation", None)
        model = AutoModelForCausalLM.from_pretrained(name, **load_kwargs)
    model = model.to(device).eval()
    yes, no = tok.convert_tokens_to_ids("yes"), tok.convert_tokens_to_ids("no")
    suffix = tok(SUFFIX, add_special_tokens=False)["input_ids"]

    def encode(query: str, doc: str) -> list[int]:
        ids = tok(doc, add_special_tokens=False)["input_ids"]
        if len(ids) > MAX_DOC:
            doc = tok.decode(ids[:MAX_DOC], skip_special_tokens=True)
        body = f"<Instruct>: {INSTRUCTION}\n\n<Query>: {query}\n\n<Document>: {doc}"
        return tok(PREFIX + body, add_special_tokens=False)["input_ids"] + suffix

    @torch.inference_mode()
    def score(pairs: list[tuple[str, str]]) -> list[float]:
        enc = [encode(q, d) for q, d in pairs]
        out = [0.0] * len(enc)
        order = sorted(range(len(enc)), key=lambda i: len(enc[i]))
        batch: list[int] = []
        longest = 0

        def flush(items: list[int]) -> None:
            padded = tok.pad(
                {"input_ids": [enc[i] for i in items]}, padding=True, return_tensors="pt"
            )
            ids, mask = padded["input_ids"].to(device), padded["attention_mask"].to(device)
            pos = (mask.long().cumsum(-1) - 1).masked_fill(mask == 0, 0)
            logits = model(
                input_ids=ids, attention_mask=mask, position_ids=pos, logits_to_keep=1
            ).logits[:, -1, :]
            probs = torch.softmax(torch.stack([logits[:, no], logits[:, yes]], 1).float(), 1)[:, 1]
            for i, v in zip(items, probs.tolist(), strict=True):
                out[i] = v

        for i in order:
            grown = max(longest, len(enc[i]))
            if batch and grown * (len(batch) + 1) > token_budget:
                flush(batch)
                batch, grown = [], len(enc[i])
            batch.append(i)
            longest = grown
        if batch:
            flush(batch)
        return out

    return score


class MineReranker:
    """Lọc ứng viên N_DENSE theo điểm reranker, có cache điểm theo (query_id, unit_id)."""

    def __init__(
        self,
        score: Callable[[list[tuple[str, str]]], list[float]],
        query_text: dict[str, str],
        unit_text: dict[str, str],
        threshold: float,
        cache: dict[tuple[str, str], float] | None = None,
    ):
        self.score = score
        self.query_text = query_text
        self.unit_text = unit_text
        self.threshold = threshold
        self.cache = dict(cache or {})
        self._lock = threading.Lock()

    def filter(
        self, pools: Mapping[str, Iterable[dict]], keep: int | None
    ) -> tuple[dict, dict[str, float]]:
        """Khóa model: lọc negative tĩnh và lọc N_DENSE có thể chạy ở hai luồng, dùng chung một model."""
        with self._lock:
            return self._filter(pools, keep)

    def _filter(
        self, pools: Mapping[str, Iterable[dict]], keep: int | None
    ) -> tuple[dict, dict[str, float]]:
        """`pools[qid]`: ứng viên theo thứ tự đào ({"unit_id", "type"}). Trả N_DENSE đã lọc và thống kê."""
        pools = {q: list(items) for q, items in pools.items()}
        need = sorted(
            {(q, x["unit_id"]) for q, items in pools.items() for x in items} - set(self.cache)
        )
        if need:
            values = self.score([(self.query_text[q], self.unit_text[u]) for q, u in need])
            self.cache.update(zip(need, values, strict=True))
        kept, dropped, short = {}, 0, 0
        for q, items in pools.items():
            ok = []
            for x in items:
                if self.cache[(q, x["unit_id"])] >= self.threshold:
                    dropped += 1
                    continue
                ok.append(x)
                if keep is not None and len(ok) == keep:
                    break
            short += keep is not None and len(ok) < keep
            kept[q] = tuple(ok)
        n = max(len(pools), 1)
        stats = {
            "rerank/scored_new": float(len(need)),
            "rerank/cache_size": float(len(self.cache)),
            "rerank/dropped_per_query": dropped / n,
            "rerank/kept_per_query": sum(len(v) for v in kept.values()) / n,
            "rerank/short_frac": short / n,
        }
        return kept, stats


class AsyncFilter:
    """Chạy `MineReranker.filter` trong một luồng. Gửi việc mới khi việc cũ chưa xong thì chỉ giữ việc mới nhất."""

    def __init__(self, reranker: MineReranker):
        self.reranker = reranker
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = False
        self._pending: tuple | None = None
        self._result: tuple | None = None
        self._error: BaseException | None = None

    def submit(self, step: int, pools: dict, keep: int) -> None:
        with self._lock:
            self._pending = (step, pools, keep)
            if not self._running:  # cờ đổi trong cùng khóa với lúc luồng nền thoát, không sót việc
                self._running = True
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()

    def _run(self) -> None:
        while True:
            with self._lock:
                job, self._pending = self._pending, None
                if job is None:
                    self._running = False
                    return
            step, pools, keep = job
            try:
                kept, stats = self.reranker.filter(pools, keep)
            except BaseException as error:  # noqa: BLE001 - chuyển lỗi về luồng train qua poll()
                with self._lock:
                    self._error = error
                    self._running = False
                return
            with self._lock:
                self._result = (step, kept, stats)

    def submit_static(self, pools: dict) -> None:
        """Lọc negative tĩnh một lần (giữ mọi negative dưới ngưỡng), luồng riêng; lấy kết quả bằng `poll_static`."""

        def run() -> None:
            try:
                result = self.reranker.filter(pools, None)
            except BaseException as error:  # noqa: BLE001 - chuyển lỗi về luồng train qua poll_static()
                with self._lock:
                    self._error = error
                return
            with self._lock:
                self._static = result

        self._static: tuple[dict, dict[str, float]] | None = None
        self._static_thread = threading.Thread(target=run, daemon=True)
        self._static_thread.start()

    def poll_static(self) -> tuple[dict, dict[str, float]] | None:
        """(negative tĩnh đã lọc theo query_id, thống kê) nếu đã xong, rồi xóa."""
        with self._lock:
            if self._error is not None:
                raise RuntimeError("lọc negative tĩnh bằng reranker lỗi") from self._error
            result, self._static = getattr(self, "_static", None), None
        return result

    def poll(self) -> tuple | None:
        """Kết quả mới nhất (bước đào, N_DENSE, thống kê) nếu đã xong, rồi xóa; lỗi của luồng nền được ném lại."""
        with self._lock:
            if self._error is not None:
                raise RuntimeError("lọc N_DENSE bằng reranker lỗi") from self._error
            result, self._result = self._result, None
        return result

    def wait(self) -> tuple | None:
        thread = self._thread
        if thread is not None:
            thread.join()
        return self.poll()
