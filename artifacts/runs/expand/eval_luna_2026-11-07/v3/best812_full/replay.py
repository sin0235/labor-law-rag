"""Lưu đúng biên reranker và chạy lại selector từ trace, không gọi retrieval."""

import copy
import dataclasses
import gzip
import hashlib
import inspect
import json
import math
import os
from collections.abc import Mapping
from pathlib import Path


def pack(value):
    """Giữ tuple key và frozenset trong eligibility, không dùng pickle."""
    if dataclasses.is_dataclass(value):
        return {"$context": {f.name: pack(getattr(value, f.name))
                             for f in dataclasses.fields(value)}}
    if isinstance(value, Mapping):
        return {"$mapping": [[pack(k), pack(v)] for k, v in value.items()]}
    if isinstance(value, (set, frozenset)):
        return {"$set": [pack(v) for v in sorted(value)]}
    if isinstance(value, tuple):
        return {"$tuple": [pack(v) for v in value]}
    if isinstance(value, list):
        return [pack(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Trace chưa hỗ trợ kiểu {type(value).__name__}")


def unpack(value):
    if isinstance(value, list):
        return [unpack(v) for v in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"$context"}:
        from labor_law_rag.retrieval.graph import QueryEligibilityContext

        return QueryEligibilityContext(**{k: unpack(v) for k, v in value["$context"].items()})
    if set(value) == {"$mapping"}:
        return {unpack(k): unpack(v) for k, v in value["$mapping"]}
    if set(value) == {"$set"}:
        return frozenset(unpack(v) for v in value["$set"])
    if set(value) == {"$tuple"}:
        return tuple(unpack(v) for v in value["$tuple"])
    raise ValueError("Trace có cấu trúc chưa hỗ trợ")


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_gzip(path, value):
    """Một file hoàn chỉnh mỗi câu; receipt chỉ ghi sau khi đóng và fsync."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=1, mtime=0) as stream:
            stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False).encode())
        raw.flush()
        os.fsync(raw.fileno())
    temporary.replace(path)
    return {"path": path.name, "sha256": sha(path), "bytes": path.stat().st_size}


def read_gzip(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


class Capture:
    """Quan sát đúng hai biên có sẵn, giữ nguyên việc chọn và chấm candidate."""

    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.original_rerank = pipeline.reranker.rerank
        self.original_selection = pipeline._full_result
        self.clear()
        pipeline.reranker.rerank = self.rerank
        pipeline._full_result = self.selection

    def clear(self):
        self.inputs = None
        self.outputs = None
        self.selection_inputs = None

    def rerank(self, question, windows):
        self.inputs = {"question": question, "windows": copy.deepcopy(windows),
                       "model": dict(self.pipeline.reranker.model_info)}
        output = self.original_rerank(question, windows)
        self.outputs = copy.deepcopy(output)
        return output

    def selection(self, *args, **kwargs):
        bound = inspect.signature(self.original_selection).bind(*args, **kwargs)
        bound.apply_defaults()
        self.selection_inputs = pack(bound.arguments)
        return self.original_selection(*args, **kwargs)

    def record(self, result):
        return {"schema_version": 1, "reranker_input": self.inputs,
                "reranker_output": self.outputs, "selection_inputs": self.selection_inputs,
                "result": result,
                "replay_status": "READY" if self.selection_inputs is not None
                else "NO_SELECTION_STAGE"}


ASSET_FIELDS = (
    "metadata_by_unit_id", "units_by_id", "snapshot_cutoff", "context_token_budget",
    "dense_model", "dense_manifest", "dense_enabled", "index_input_hashes", "graph_binding",
    "reranker_max_length", "reranker_batch_size", "device",
)


def save_assets(pipeline, path, lineage):
    return write_gzip(path, {"schema_version": 1, "lineage": lineage,
                            "attributes": pack({k: getattr(pipeline, k) for k in ASSET_FIELDS})})


def load_pipeline(assets, reranker):
    """Chỉ dựng phần selector/context, không nạp index, graph hay dense encoder."""
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    pipeline = C1Pipeline.__new__(C1Pipeline)
    for key, value in unpack(assets["attributes"]).items():
        if key not in ASSET_FIELDS:
            raise ValueError("Replay assets có thuộc tính ngoài schema")
        setattr(pipeline, key, value)
    pipeline.context_tokenizer = None
    pipeline._context_tokenizer_supplied = False
    pipeline.reranker = reranker
    return pipeline


def replay(pipeline, trace, reranker):
    """Chấm lại đúng pool đã admission; selector dựng lại evidence và context."""
    inputs = trace["reranker_input"]
    if inputs is None or trace["selection_inputs"] is None:
        raise ValueError("Câu này không tới biên reranker/selector; không được giả lập pool")
    kwargs = unpack(trace["selection_inputs"])
    output = reranker.rerank(inputs["question"], copy.deepcopy(inputs["windows"]))
    expected = {row["unit_id"]: row for row in inputs["windows"]}
    templates = {row["unit_id"]: row for row in kwargs["ranked"]}
    if len(output) != len(expected) or set(templates) != set(expected):
        raise ValueError("Reranker hoặc selector thiếu/thừa candidate")
    ranked, seen = [], set()
    for row in output:
        uid = row.get("unit_id")
        score = row.get("reranker_score")
        if (uid not in expected or uid in seen
                or row.get("source_entity_id") != expected[uid]["source_entity_id"]
                or row.get("text") != expected[uid]["text"]
                or isinstance(score, bool) or not isinstance(score, (int, float))
                or not math.isfinite(score)):
            raise ValueError("Reranker đổi candidate/text hoặc trả score không hữu hạn")
        seen.add(uid)
        ranked.append({**templates[uid], "reranker_score": float(score)})
    ranked.sort(key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]))
    kwargs["ranked"] = [{**row, "rank": i} for i, row in enumerate(ranked, 1)]
    # Thời gian retrieval của lần cũ không phải latency của thí nghiệm reranker mới.
    kwargs["stage_timings"] = {}
    pipeline.reranker = reranker
    return pipeline._full_result(**kwargs)


def verify_roundtrip(assets, trace):
    """Dùng score đã lưu để chứng minh selector replay khớp inference gốc."""
    class Recorded:
        model_info = trace["reranker_input"]["model"]

        def rerank(self, question, windows):
            if question != trace["reranker_input"]["question"] or windows != trace["reranker_input"]["windows"]:
                raise ValueError("Input replay khác input gốc")
            return trace["reranker_output"]

    reranker = Recorded()
    result = replay(load_pipeline(assets, reranker), trace, reranker)

    def canon(value):
        # Trace đã qua JSON nên tuple thành list; chuẩn hóa hai phía, không bỏ qua khác biệt nội dung.
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))

    for key in ("reranked_candidates", "selection", "generator_context"):
        if canon(result[key]) != canon(trace["result"][key]):
            raise ValueError(f"Replay khác inference gốc: {key}")
    for key in ("selected_evidence", "selected_paths"):
        if canon(result["evidence_packet"][key]) != canon(trace["result"]["evidence_packet"][key]):
            raise ValueError(f"Replay khác inference gốc: {key}")
    return True
