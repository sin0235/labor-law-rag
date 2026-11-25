"""Nối runtime QA đã đóng băng với giao diện web B0/C1."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

_MESSAGES = {
    "RUN_FAILURE": "Chưa xử lý được câu hỏi do lỗi hệ thống. Vui lòng thử lại sau.",
    "NEED_TIME_CLARIFICATION": "Vui lòng chọn ngày áp dụng pháp luật cho câu hỏi.",
    "NEED_CASE_FACT_CLARIFICATION": (
        "Cần bổ sung dữ kiện hoặc diễn đạt rõ vấn đề cần hỏi để xác định căn cứ áp dụng."
    ),
    "INSUFFICIENT_EVIDENCE": "Các nguồn truy xuất chưa đủ để trả lời câu hỏi này.",
}
_FAILURE_MESSAGES = {
    "UNRESOLVED_LEGAL_TIME_BASIS": (
        "Câu hỏi đã có ngày sự kiện; chưa đủ căn cứ để xác định thời điểm áp dụng pháp luật."
    ),
    "UNSUPPORTED_ISSUE_DECOMPOSITION": (
        "Hệ thống chưa xác định được các vấn đề cần xử lý trong câu hỏi."
    ),
    "ISSUE_DECOMPOSITION_UNRESOLVED": (
        "Hệ thống chưa tách rõ được các vấn đề cần xử lý trong câu hỏi."
    ),
    "INVALID_GENERATOR_JSON": "Không hoàn tất được câu trả lời hợp lệ. Vui lòng thử lại.",
    "INVALID_GENERATOR_CLAIMS": "Không hoàn tất được câu trả lời hợp lệ. Vui lòng thử lại.",
    "GENERATOR_OUTPUT_TRUNCATED": "Câu trả lời bị gián đoạn. Vui lòng thử lại.",
    "GENERATOR_UNAVAILABLE": "Mô hình trả lời đang không khả dụng. Vui lòng thử lại sau.",
    "SEMANTIC_VERIFICATION_UNAVAILABLE": (
        "Bộ kiểm chứng câu trả lời đang không khả dụng. Vui lòng thử lại sau."
    ),
    "PROMPT_BUDGET_EXCEEDED": "Chưa xử lý được câu hỏi trong giới hạn dung lượng của hệ thống.",
    "INVALID_EVIDENCE_PACKET": "Dữ liệu căn cứ gặp lỗi kiểm tra. Chưa thể trả lời câu hỏi.",
    "TOKENIZER_UNAVAILABLE": "Bộ xử lý văn bản đang không khả dụng. Vui lòng thử lại sau.",
    "EVIDENCE_CONTEXT_BUDGET_EXCEEDED": (
        "Dữ liệu căn cứ vượt giới hạn dung lượng xử lý của hệ thống."
    ),
}


def _source_url(value: object) -> str | None:
    try:
        parsed = urlsplit(value) if isinstance(value, str) else None
        return (
            value
            if (
                parsed
                and parsed.scheme in {"https", "http"}
                and parsed.netloc
                and parsed.username is None
                and parsed.password is None
            )
            else None
        )
    except ValueError:
        return None


def _corpus_documents(retriever) -> list[dict]:
    """Chiếu danh mục từ index đã bind nguồn; không suy diễn nhóm hoặc hiệu lực."""
    records = {}
    metadata_rows = getattr(retriever, "metadata_rows", None)
    if metadata_rows is None:
        metadata_rows = retriever.metadata_by_row_id.values()
    for row in metadata_rows:
        document = row.get("document")
        if not isinstance(document, dict):
            continue
        unit = retriever.units_by_id[row["unit_id"]]
        provenance = unit["provenance"]
        number = document.get("number") or ""
        url = _source_url(provenance.get("official_source_url"))
        if url:
            key = (provenance["artifact_id"], number)
            records[key] = {
                "document_number": number,
                "title": document["title"],
                "source_url": url,
            }
    return sorted(records.values(), key=lambda row: (row["document_number"], row["source_url"]))


_REMOTE_GENERATOR_KEYS = {
    "backend",
    "base_url",
    "model",
    "api_key_env",
    "timeout_seconds",
    "answer_mode",
}


# Chế độ trả lời mặc định của web khi config không ghi `answer_mode`: viết câu trả lời ngắn trên đoạn
# trích (bản khóa `extract_then_answer_prompt_v2`) thay cho trích nguyên Điều. Mặc định của
# `OpenAICompatGenerator` giữ `source_selection` để không đổi file đã khóa sha.
DEFAULT_WEB_ANSWER_MODE = "extract_then_answer"


def _remote_generator(value: object, *, max_new_tokens: int):
    """Dựng generator gọi API OpenAI-compatible từ mục `generator` của config; key lấy từ biến môi trường."""
    if not isinstance(value, dict) or value.get("backend") != "openai_compat":
        raise ValueError("generator phải là object có backend 'openai_compat'")
    unknown = set(value) - _REMOTE_GENERATOR_KEYS
    if unknown:
        raise ValueError(f"generator có khóa không hỗ trợ: {sorted(unknown)}")
    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    options = {
        key: value[key] for key in ("api_key_env", "timeout_seconds", "answer_mode") if key in value
    }
    options.setdefault("answer_mode", DEFAULT_WEB_ANSWER_MODE)
    return OpenAICompatGenerator(
        base_url=value.get("base_url"),
        model=value.get("model"),
        max_new_tokens=max_new_tokens,
        **options,
    )


class QAService:
    """Giữ các pipeline đã cấu hình và generator/verifier dùng chung khi hỏi đáp."""

    def __init__(
        self, pipelines: dict, *, model_info: dict | None = None, documents=None, catalog=None
    ):
        systems = set(pipelines)
        if not systems or not systems <= {"b0", "c1"} or systems == {"b0"}:
            raise ValueError("dịch vụ cần pipeline c1; chỉ hỗ trợ c1 hoặc b0/c1")
        self.pipelines = pipelines
        self.model_info = model_info or {}
        self._documents = documents or []
        if catalog is not None:
            retrievers = {key: pipeline.retriever for key, pipeline in pipelines.items()}
            c1 = retrievers.get("c1")
            b0 = retrievers.get("b0")
            if any(
                catalog.snapshot_cutoff != retriever.snapshot_cutoff
                for retriever in retrievers.values()
            ):
                raise ValueError("Catalog và QA không khớp snapshot/lineage")
            if c1 is not None and (
                catalog.input_hashes.get("logical_units/logical_retrieval_units.jsonl")
                != c1.index_input_hashes.get("logical_retrieval_units_sha256")
            ):
                raise ValueError("Catalog và QA không khớp snapshot/lineage")
            if b0 is not None:
                catalog_hash = catalog.input_hashes.get("catalog/expanded.json")
                if not catalog_hash or catalog_hash != b0.index_input_hashes.get("catalog_sha256"):
                    raise ValueError("Catalog và QA không khớp snapshot/lineage")
            elif c1 is not None:
                catalog_hash = catalog.input_hashes.get("catalog/expanded.json")
                if not catalog_hash or catalog_hash != c1.index_input_hashes.get("catalog_sha256"):
                    raise ValueError("Catalog và QA không khớp snapshot/lineage")
            self.catalog = catalog

    @classmethod
    def from_config(cls, config_path: str | Path) -> QAService:
        """Chỉ nạp model trong runtime GPU từ gói đã xác minh checksum."""
        import torch

        from labor_law_rag.generation.qa import QAPipeline, Qwen3AWQGenerator
        from labor_law_rag.generation.verifier import TransformersNLI
        from labor_law_rag.retrieval.b0_pipeline import B0Pipeline
        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

        path = Path(config_path).resolve()
        config = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise TypeError("web QA config phải là object JSON")
        systems = config.get("systems", ["b0", "c1"])
        if not isinstance(systems, list) or not systems:
            raise ValueError("systems phải là ['c1'] hoặc danh sách gồm b0 và c1")
        if any(not isinstance(system, str) or system not in {"b0", "c1"} for system in systems):
            raise ValueError("systems phải là ['c1'] hoặc danh sách gồm b0 và c1")
        if len(set(systems)) != len(systems) or ("b0" in systems and "c1" not in systems):
            raise ValueError("systems phải là ['c1'] hoặc danh sách gồm b0 và c1")
        if not torch.cuda.is_available():
            raise RuntimeError("dịch vụ QA cần GPU Kaggle; không chạy inference trên máy local")

        def input_path(name: str) -> Path:
            value = config.get(name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"web QA config thiếu {name}")
            candidate = Path(value)
            return candidate if candidate.is_absolute() else path.parent / candidate

        budget = config.get("context_token_budget", 4096)
        tokens = config.get("max_new_tokens", 2048)
        if any(type(value) is not int or value <= 0 for value in (budget, tokens)):
            raise ValueError("token budget phải là số nguyên dương")
        device = config.get("device")
        generator_config = config.get("generator")
        if generator_config is None:
            generator = Qwen3AWQGenerator(
                max_new_tokens=tokens,
                device_map="auto",
            )
        else:
            generator = _remote_generator(generator_config, max_new_tokens=tokens)
        verifier = TransformersNLI(
            device=config.get("verifier_device", "cpu"),
            calibration_path=(
                input_path("verifier_policy_path") if "verifier_policy_path" in config else None
            ),
        )
        b0 = None
        if "b0" in systems:
            b0 = B0Pipeline(input_path("b0_index_dir"), context_token_budget=budget, device=device)
        graph_config_path = input_path("graph_config_path")
        graph_config = json.loads(graph_config_path.read_text(encoding="utf-8"))
        c1 = C1Pipeline(
            input_path("c1_index_dir"),
            device=device,
            graph_dir=input_path("graph_dir"),
            graph_config=graph_config,
            graph_config_path=graph_config_path,
            context_token_budget=budget,
            context_tokenizer=b0.context_tokenizer if b0 is not None else None,
        )
        # Chỉ tiếp tục sau khi graph khớp snapshot, logical units và checksum nguồn.
        c1._load_content_graph()
        if b0 is not None:
            # Hai hệ thống dùng cùng reranker; không nạp thêm một bản trọng số vào GPU.
            c1.reranker = b0.reranker
        else:
            from labor_law_rag.retrieval.dense import DenseRetriever

            c1.dense = DenseRetriever(c1.index_dir / "dense", c1.metadata_dir)
        pipelines = {
            key: QAPipeline(
                retriever,
                system=key.upper(),
                generator=generator,
                semantic_verifier=verifier,
                evidence_token_budget=budget,
            )
            for key, retriever in (("b0", b0), ("c1", c1))
            if key in systems
        }
        generator._load_model()
        verifier._load()
        catalog = None
        if "catalog_pointer_path" in config:
            from labor_law_rag.api.catalog import CorpusBrowser

            catalog = CorpusBrowser.from_pointer(input_path("catalog_pointer_path"))
        if b0 is not None:
            reranker_info = b0.reranker.model_info
            dense_info = b0.index_input_hashes["dense_model"]
            documents = _corpus_documents(b0)
        else:
            c1_models = c1._models()
            reranker_info = c1_models["reranker"]
            dense_info = c1_models["dense"]
            documents = _corpus_documents(c1)
        service = cls(
            pipelines,
            catalog=catalog,
            documents=documents,
            model_info={
                "generator": generator.model_info,
                "verifier": verifier.model_info,
                "reranker": reranker_info,
                "dense": dense_info,
                "context_token_budget": budget,
                "c1_retrieval": {"mode": "full", "graph_binding": c1.graph_binding},
            },
        )
        return service

    def health(self) -> dict:
        """Báo tình trạng dịch vụ; không xuất đường dẫn nội bộ ra web public."""
        retriever = next(
            (getattr(pipeline, "retriever", None) for pipeline in self.pipelines.values()), None
        )
        return {
            "status": "ready",
            "systems": list(self.pipelines),
            "snapshot_cutoff": getattr(retriever, "snapshot_cutoff", None),
            "scope": "WEB_QA",
            "models": self.model_info,
        }

    def documents(self) -> dict:
        """Danh mục nguồn có trong corpus, không phải bảng kết luận hiệu lực."""
        return {"snapshot_cutoff": "2026-09-04", "documents": self._documents}

    def ask(
        self,
        question: str,
        *,
        system: str = "c1",
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        on_event: Callable[[dict], None] | None = None,
    ) -> dict:
        """Giữ nguyên kết luận QA; chỉ bổ sung nhãn citation và thông điệp hiển thị."""
        if system not in self.pipelines:
            raise ValueError(f"system phải là {' hoặc '.join(self.pipelines)}")
        result = self.pipelines[system].run(
            question,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts or [],
            **({"on_event": on_event} if on_event is not None else {}),
        )
        response = dict(result["response"])
        status = response.get("status")
        if status not in {"ANSWERED", "PARTIAL", *_MESSAGES}:
            raise RuntimeError("QA trả status ngoài output contract")
        if status in _MESSAGES:
            logging.getLogger(__name__).warning(
                "QA %s: %s; trace=%s", system, response.get("reason_code"), result.get("trace")
            )
            response["answer"] = (
                _FAILURE_MESSAGES.get(response.get("reason_code"), _MESSAGES[status])
                if status in {"INSUFFICIENT_EVIDENCE", "RUN_FAILURE"}
                else _MESSAGES[status]
            )
        citations = []
        for row in response.get("citations", []):
            citation = dict(row)
            citation["label"] = " · ".join(
                str(row[key]) for key in ("locator", "document_number", "title") if row.get(key)
            )
            url = row.get("url")
            citation["source_url"] = _source_url(url)
            citation["url"] = citation["source_url"]
            citations.append(citation)
        response.update(system=system.upper(), citations=citations)
        return response
