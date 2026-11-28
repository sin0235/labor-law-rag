"""Pipeline truy xuất & đóng gói bằng chứng chuẩn corpus v2 `2026-11-18_r9` cho hệ thống QA.

Kết hợp đầy đủ các thành phần đã chốt trong AGENTS.md và CURRENT_STATE.md:
- Corpus `2026-11-18_r9` (191.411 unit, validity.jsonl, documents.jsonl).
- Truy xuất đa kênh: Exact-Reference + BM25 `r9` (`official.sparse`) + Dense P1 bước 360 (`mmap` fp16).
- Lọc cứng thời gian qua `labor_law_rag.official.ranking` (`live_units`, `in_force`).
- Mở rộng liên kết liên Điều từ `article_edges.jsonl` và `article_equiv.jsonl`.
- Xếp hạng lại bằng `Yuanbao-Search/Yuanbao-Reranker-4B` (revision cố định).
- Đóng gói `generator_context` + `evidence_packet` khớp chặt `validate_generator_context`
  và `validate_bound_context` của `QAPipeline`.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from labor_law_rag.cross_document.provision_references import provision_reference_spans
from labor_law_rag.generation.context import validate_generator_context
from labor_law_rag.generation.verifier import validate_bound_context
from labor_law_rag.official.combined import article_key
from labor_law_rag.official.ranking import live_units
from labor_law_rag.official.sparse import load as load_bm25_r9
from labor_law_rag.official.sparse import query_tokens as bm25_query_tokens
from labor_law_rag.official.validity import in_force
from labor_law_rag.retrieval.luna_query_planner import merge_luna_issues
from labor_law_rag.retrieval.query_compiler import (
    QueryCompilationError,
    compile_query,
    emit_progress,
)
from labor_law_rag.retrieval.query_time_context import apply_query_time_context
from labor_law_rag.temporal.eligibility import query_plan_sha256
from labor_law_rag.temporal.interval_coverage import uncovered_segments

R9_SNAPSHOT_CUTOFF = "2026-11-18"
YUANBAO_RERANKER_4B = "Yuanbao-Search/Yuanbao-Reranker-4B"
YUANBAO_RERANKER_4B_REVISION = "da0c4ab64803e04b91feaf5b472019bd2f369907"
BGE_M3_BASE = "BAAI/bge-m3"
BGE_M3_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"

_DOC_NUMBER_RE = re.compile(
    r"\b\d{1,4}/\d{4}/[A-ZĐa-zđ0-9]+(?:-[A-ZĐa-zđ0-9]+)*\b",
    re.UNICODE,
)
_ARTICLE_REF_RE = re.compile(r"\b[Đđ]iều\s+(\d+[a-zđ]?)\b", re.UNICODE)
_UNIT_ARTICLE_RE = re.compile(r"^([^:]+):article:([^#]+)")
_CONTEXT_ATTACH_RE = re.compile(r"\[NGỮ CẢNH ĐÍNH KÈM[^\]]*\](.*?)(?:\n\n|\Z)", re.DOTALL)
_TERMINATION_ISSUE = re.compile(
    r"\b(?:nghỉ\s+việc|thôi\s+việc|chấm\s+dứt|thất\s+nghiệp)\b", re.IGNORECASE
)
_MATERNITY_ISSUE = re.compile(r"\bthai\s+sản\b", re.IGNORECASE)
_NORMATIVE_ROLE = "NORMATIVE_RULE"
_CORE_LAW_PREFIXES = ("bộ luật lao động", "luật bảo hiểm xã hội", "luật việc làm")


def _scope_headings(issue_text: str, query: str) -> tuple[str, tuple[str, ...]] | None:
    """Gợi ý họ văn bản và tiêu đề cần tìm, không gắn cứng phiên bản hay số Điều."""
    subject = issue_text.casefold()
    background = query.casefold()
    if _DOC_NUMBER_RE.search(subject):
        return None
    if "thai sản" in subject and re.search(r"điều kiện|được hưởng|nghỉ việc", subject):
        return "luật bảo hiểm xã hội", (
            "điều kiện hưởng chế độ thai sản",
            "giải quyết hưởng chế độ thai sản",
        )
    if "trợ cấp thất nghiệp" in subject:
        if "mức" in subject or "bao nhiêu" in subject:
            return "luật việc làm", ("mức hưởng", "điều kiện hưởng")
        return "luật việc làm", ("điều kiện hưởng", "hưởng trợ cấp thất nghiệp")
    if "bồi thường" in subject and ("chấm dứt" in subject or "nghỉ việc" in background):
        return "bộ luật lao động", (
            "nghĩa vụ của người sử dụng lao động khi đơn phương chấm dứt hợp đồng lao động trái pháp luật",
        )
    if (
        "thủ tục" in subject
        and "bảo vệ quyền lợi" in f"{subject} {background}"
        and re.search(r"tranh chấp lao động|nghỉ việc|chấm dứt hợp đồng", background)
    ):
        return "bộ luật lao động", (
            "thời hiệu yêu cầu giải quyết tranh chấp lao động",
            "trình tự, thủ tục hòa giải tranh chấp lao động",
        )
    if "cho tôi nghỉ việc" in subject and "thay đổi cơ cấu" in background:
        return "bộ luật lao động", (
            "không được thực hiện quyền đơn phương",
            "trường hợp thay đổi cơ cấu",
        )
    return None


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _parse_locator(unit_id: str, heading: str | None = None) -> str:
    m = _UNIT_ARTICLE_RE.match(unit_id)
    if m:
        art = m.group(2).strip()
        if art:
            return f"Điều {art}"
    if heading and heading.strip():
        return heading.strip()[:80]
    parts = unit_id.split(":")
    if len(parts) >= 3:
        return f"Mục {parts[2].split('#')[0]}"
    return "Nội dung văn bản"


def _doc_id_from_unit(unit_id: str) -> str:
    return unit_id.split(":", 1)[0]


def _normalize_doc_number(value: str) -> str:
    return re.sub(r"\s+", "", value or "").upper()


def _estimate_tokens(text: str) -> int:
    # Ước lượng an toàn cho tiếng Việt (~1.8 token/từ + biên dự phòng) khi không có tokenizer riêng.
    return max(1, int(len(text.split()) * 1.9) + 16)


def _resolve_lookup_times(plan: dict, snapshot_cutoff: str) -> None:
    """Dùng mốc tra cứu riêng cho từng ý, giữ ngày thông báo tách khỏi ngày chấm dứt."""
    facts = {fact["case_fact_id"]: fact for fact in plan["case_facts"]}
    resolved = set()
    for issue in plan["issues"]:
        iid = issue["issue_id"]
        source_text = issue.get("source_question_fragment", issue["text"])
        if issue.get("legal_as_of") or issue.get("legal_interval"):
            continue
        reasons = {
            field["reason"]
            for field in plan["unresolved_fields"]
            if field.get("issue_id") == iid
            and field["field"] in {"legal_as_of", "legal_interval", "legal_time"}
        }
        issue_facts = [
            facts[fid] for fid in issue["case_fact_ids"] if facts[fid].get("source") == "question"
        ]
        notices = [f for f in issue_facts if f.get("type") == "EMPLOYER_TERMINATION_NOTICE"]
        terminations = [f for f in issue_facts if f.get("type") == "EMPLOYMENT_TERMINATED"]
        event_facts = terminations or notices
        is_termination_issue = bool(
            _TERMINATION_ISSUE.search(source_text) and not _MATERNITY_ISSUE.search(source_text)
        )
        unresolved_without_conflict = reasons <= {
            "MISSING_LEGAL_TIME",
            "UNRESOLVED_LEGAL_TIME_BASIS",
        }
        if is_termination_issue and len(event_facts) == 1 and unresolved_without_conflict:
            fact = event_facts[0]
            notice_scenario = not terminations
            issue.update(
                legal_as_of=None if fact.get("date_interval") else fact["value"],
                legal_interval=fact.get("date_interval"),
                time_basis=(
                    "NOTICE_DATE_SCENARIO (chỉ áp dụng nếu thời điểm chấm dứt phù hợp)"
                    if notice_scenario
                    else "EMPLOYMENT_TERMINATION_DATE"
                ),
                time_basis_source="question_notice_scenario"
                if notice_scenario
                else "question_event",
                time_basis_source_spans=[fact["date_source_span"]]
                if "date_source_span" in fact
                else [],
                time_basis_fact_ids=[fact["case_fact_id"]],
            )
        elif is_termination_issue and len(event_facts) > 1:
            continue
        elif reasons <= {"MISSING_LEGAL_TIME"} or (
            reasons == {"UNRESOLVED_LEGAL_TIME_BASIS"}
            and len(notices) == 1
            and _MATERNITY_ISSUE.search(source_text)
        ):
            issue.update(
                legal_as_of=snapshot_cutoff,
                time_basis="SNAPSHOT_LOOKUP (mốc tra cứu, không phải ngày sự kiện)",
                time_basis_source="snapshot_cutoff",
            )
        else:
            continue
        resolved.add(iid)
    plan["unresolved_fields"] = [
        field
        for field in plan["unresolved_fields"]
        if not (
            field.get("issue_id") in resolved
            and field["reason"]
            in {
                "MISSING_LEGAL_TIME",
                "UNRESOLVED_LEGAL_TIME_BASIS",
            }
        )
    ]
    times = {
        (
            i["legal_as_of"],
            tuple(i["legal_interval"][k] for k in ("start", "end"))
            if i["legal_interval"]
            else None,
        )
        for i in plan["issues"]
    }
    as_of, interval = next(iter(times)) if len(times) == 1 else (None, None)
    plan.update(
        legal_as_of=as_of,
        legal_interval=dict(zip(("start", "end"), interval)) if interval else None,
    )


def _unit_overlaps_interval(validity: dict, start_iso: str, end_iso: str) -> bool:
    """Kiểm tra khoảng hiệu lực [valid_from, valid_to) có giao với [start_iso, end_iso]."""
    v_from = validity.get("valid_from")
    v_to = validity.get("valid_to")
    if v_from is not None and v_from > end_iso:
        return False
    return not (v_to is not None and v_to <= start_iso)


def _build_applicable_segments(
    validity: dict, start_iso: str, end_iso: str
) -> list[dict[str, str]]:
    """Cắt khoảng hiệu lực của unit theo [start_iso, end_iso + 1 ngày) cho HISTORY query."""
    end_excl = (date.fromisoformat(end_iso) + timedelta(days=1)).isoformat()
    seg_start = max(start_iso, validity["valid_from"]) if validity.get("valid_from") else start_iso
    seg_end = min(end_excl, validity["valid_to"]) if validity.get("valid_to") else end_excl
    if seg_start >= seg_end:
        return []
    return [{"start_inclusive": seg_start, "end_exclusive": seg_end}]


class R9RetrievalPipeline:
    """Pipeline truy xuất corpus v2 `2026-11-18_r9` tương thích trực tiếp `QAPipeline`."""

    snapshot_cutoff = R9_SNAPSHOT_CUTOFF

    def __init__(
        self,
        *,
        corpus_root: str | Path,
        assets_dir: str | Path,
        p1_dense_dir: str | Path | None = None,
        p1_checkpoint_dir: str | Path | None = None,
        dense_device: str = "cuda:0",
        reranker_device: str = "cuda:1",
        reranker_model: str = YUANBAO_RERANKER_4B,
        reranker_revision: str = YUANBAO_RERANKER_4B_REVISION,
        context_token_budget: int = 6144,
        max_evidence_items: int = 14,
        rerank_candidates: int = 28,
        query_encoder: Callable[[str], np.ndarray] | None = None,
        rerank_scorer: Callable[[list[tuple[str, str]]], list[float]] | None = None,
        query_planner: Callable[[str], str] | None = None,
        bm25_weight: float = 1.0,
    ) -> None:
        self.corpus_root = Path(corpus_root).resolve()
        self.assets_dir = Path(assets_dir).resolve()
        self.p1_dense_dir = Path(p1_dense_dir).resolve() if p1_dense_dir else None
        self.p1_checkpoint_dir = Path(p1_checkpoint_dir).resolve() if p1_checkpoint_dir else None
        self.dense_device = dense_device
        self.reranker_device = reranker_device
        self.reranker_model = reranker_model
        self.reranker_revision = reranker_revision
        self.context_token_budget = int(context_token_budget)
        self.max_evidence_items = int(max_evidence_items)
        self.rerank_candidates = int(rerank_candidates)
        self.query_planner = query_planner
        self.bm25_weight = float(bm25_weight)
        if not math.isfinite(self.bm25_weight) or self.bm25_weight < 0:
            raise ValueError("bm25_weight phải là số hữu hạn không âm")
        self._custom_query_encoder = query_encoder
        self._custom_rerank_scorer = rerank_scorer

        self.units_path = self.corpus_root / "corpus" / "logical_retrieval_units.jsonl"
        self.validity_path = self.corpus_root / "corpus" / "validity.jsonl"
        if not self.units_path.is_file():
            raise FileNotFoundError(f"Thiếu corpus r9 units: {self.units_path}")
        if not self.validity_path.is_file():
            raise FileNotFoundError(f"Thiếu corpus r9 validity: {self.validity_path}")

        self.units_sha256 = self._resolve_units_sha256()

        # 1. Đánh chỉ mục byte-offset 191.411 unit (tốn ~1.5 MB RAM thay vì giữ 600 MB text)
        self.unit_ids: list[str] = []
        self.unit_row_of: dict[str, int] = {}
        self.unit_offsets: list[int] = []
        self.article_of: dict[str, str] = {}
        self.doc_article_units: dict[tuple[str, str], list[str]] = defaultdict(list)
        self.doc_units: dict[str, list[str]] = defaultdict(list)
        self._index_units_file()

        # 2. Nạp hiệu lực validity.jsonl
        self.validity_of: dict[str, dict] = {}
        with self.validity_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                row = json.loads(line)
                self.validity_of[row["unit_id"]] = {
                    "valid_from": row.get("valid_from"),
                    "valid_to": row.get("valid_to"),
                }

        # 3. Nạp metadata văn bản r9 (documents.jsonl) + tra cứu theo số hiệu
        self.docs_by_id: dict[str, dict] = {}
        self.doc_number_to_ids: dict[str, list[str]] = defaultdict(list)
        self.core_law_docs: dict[str, list[str]] = defaultdict(list)
        docs_file = self.assets_dir / "documents.jsonl"
        if docs_file.is_file():
            with docs_file.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    doc = json.loads(line)
                    did = str(doc.get("id") or doc.get("doc_id") or "").strip()
                    if not did:
                        continue
                    num = str(doc.get("number") or doc.get("doc_number") or "").strip()
                    title = str(doc.get("title") or "").strip()
                    self.docs_by_id[did] = {
                        "id": did,
                        "number": num or None,
                        "title": title or num or f"Văn bản {did}",
                        "type": doc.get("type"),
                        "eff_status": doc.get("eff_status") or doc.get("status"),
                        "url": doc.get("url")
                        or f"https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID={did}",
                    }
                    if num:
                        self.doc_number_to_ids[_normalize_doc_number(num)].append(did)
                    for prefix in _CORE_LAW_PREFIXES:
                        if title.casefold().startswith(prefix + " số "):
                            self.core_law_docs[prefix].append(did)

        # 4. Nạp đồ thị liên Điều (article_edges.jsonl & article_equiv.jsonl)
        self.article_neighbors: dict[tuple[str, str], list[tuple[tuple[str, str], str]]] = (
            defaultdict(list)
        )
        self._load_article_graph()

        # 5. Nạp BM25 r9 (official.sparse)
        self.bm25_retriever = None
        self.bm25_unit_ids: list[str] = []
        if self.bm25_weight and (self.assets_dir / "index" / "bm25").is_dir():
            self.bm25_retriever, self.bm25_unit_ids = load_bm25_r9(self.assets_dir)

        # 6. Nạp chỉ mục Dense P1 bước 360 đóng băng (mmap fp16 -> <0.1s)
        self.dense_embeddings: np.ndarray | None = None
        self.dense_window_unit_ids: np.ndarray | None = None
        self.dense_unit_ids: list[str] = []
        self.p1_manifest: dict[str, Any] = {}
        self._load_dense_index()

        # 7. Lazy-load P1 query encoder (cuda:0) và Yuanbao-Reranker-4B (cuda:1)
        self._query_model = None
        self._query_tokenizer = None
        self._rerank_fn = self._custom_rerank_scorer

    def _resolve_units_sha256(self) -> str:
        freeze = self.corpus_root / "FREEZE.json"
        if freeze.is_file():
            try:
                data = json.loads(freeze.read_text(encoding="utf-8"))
                sha = (
                    (data.get("files") or {})
                    .get("corpus/logical_retrieval_units.jsonl", {})
                    .get("sha256")
                )
                if isinstance(sha, str) and len(sha) == 64:
                    return sha
            except (OSError, ValueError):
                pass
        return _sha256_file(self.units_path)

    def _index_units_file(self) -> None:
        with self.units_path.open("rb") as handle:
            while True:
                offset = handle.tell()
                raw = handle.readline()
                if not raw:
                    break
                if not raw.strip():
                    continue
                # Trích nhanh unit_id mà không tốn công decode toàn bộ chuỗi lớn nếu không cần
                row = json.loads(raw.decode("utf-8"))
                uid = str(row["unit_id"])
                idx = len(self.unit_ids)
                self.unit_ids.append(uid)
                self.unit_row_of[uid] = idx
                self.unit_offsets.append(offset)
                self.article_of[uid] = article_key(uid)
                did = _doc_id_from_unit(uid)
                self.doc_units[did].append(uid)
                m = _UNIT_ARTICLE_RE.match(uid)
                if m:
                    self.doc_article_units[(m.group(1), m.group(2).strip().casefold())].append(uid)

    def _read_unit(self, unit_id: str) -> dict | None:
        idx = self.unit_row_of.get(unit_id)
        if idx is None:
            return None
        with self.units_path.open("rb") as handle:
            handle.seek(self.unit_offsets[idx])
            raw = handle.readline()
        return json.loads(raw.decode("utf-8")) if raw else None

    def _load_article_graph(self) -> None:
        edges_file = self.assets_dir / "article_edges.jsonl"
        if edges_file.is_file():
            with edges_file.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    s_doc = str(row.get("source_doc_id") or "").strip()
                    s_lbl = str(row.get("source_label") or "").strip().casefold()
                    t_doc = str(row.get("target_doc_id") or "").strip()
                    t_lbl = str(row.get("target_label") or "").strip().casefold()
                    action = str(row.get("action") or "RELATED").strip().upper()
                    if s_doc and s_lbl and t_doc and t_lbl:
                        src = (s_doc, s_lbl)
                        dst = (t_doc, t_lbl)
                        self.article_neighbors[src].append((dst, action))
                        self.article_neighbors[dst].append((src, f"INVERSE_{action}"))
        equiv_file = self.assets_dir / "article_equiv.jsonl"
        if equiv_file.is_file():
            with equiv_file.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    a = str(row.get("a") or "")
                    b = str(row.get("b") or "")
                    if ":" in a and ":" in b:
                        ad, al = a.split(":", 1)
                        bd, bl = b.split(":", 1)
                        na = (ad.strip(), al.strip().casefold())
                        nb = (bd.strip(), bl.strip().casefold())
                        self.article_neighbors[na].append((nb, "EQUIVALENT_ARTICLE"))
                        self.article_neighbors[nb].append((na, "EQUIVALENT_ARTICLE"))

    def _load_dense_index(self) -> None:
        if self.p1_dense_dir is None:
            return
        emb_path = self.p1_dense_dir / "embeddings.npy"
        w_unit_path = self.p1_dense_dir / "window_unit_ids.npy"
        uids_path = self.p1_dense_dir / "unit_ids.json"
        manifest_path = self.p1_dense_dir / "p1_r9_manifest.json"
        if not (emb_path.is_file() and w_unit_path.is_file() and uids_path.is_file()):
            raise FileNotFoundError(f"Thiếu tệp chỉ mục dense P1 r9 trong {self.p1_dense_dir}")
        if manifest_path.is_file():
            self.p1_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_units_sha = self.p1_manifest.get("units_sha256")
            if manifest_units_sha and manifest_units_sha != self.units_sha256:
                raise ValueError(
                    f"Chỉ mục P1 r9 lệch units_sha256: {manifest_units_sha} != {self.units_sha256}"
                )
        self.dense_embeddings = np.load(emb_path, mmap_mode="r", allow_pickle=False)
        self.dense_window_unit_ids = np.load(w_unit_path, allow_pickle=False)
        self.dense_unit_ids = json.loads(uids_path.read_text(encoding="utf-8"))

    def warm_up(self) -> None:
        """Nạp sẵn P1 encoder (cuda:0) và Yuanbao-Reranker-4B (cuda:1) lúc khởi động server."""
        self._ensure_query_encoder()
        self._ensure_reranker()

    def _ensure_query_encoder(self) -> None:
        if self._custom_query_encoder is not None or self._query_model is not None:
            return
        if self.p1_checkpoint_dir is None:
            return
        from labor_law_rag.training import dense as D
        from labor_law_rag.training.config import ModelSpec

        spec = ModelSpec(
            name=BGE_M3_BASE,
            revision=BGE_M3_REVISION,
            pooling="cls",
            max_seq_length=8192,
            attn_implementation="sdpa",
        )
        model = D._load_model(spec, self.dense_device, path=str(self.p1_checkpoint_dir))
        model.max_seq_length = spec.max_seq_length
        model.eval()
        self._query_model = model
        self._query_tokenizer = model.tokenizer

    def _ensure_reranker(self) -> None:
        if self._rerank_fn is not None:
            return
        if not self.reranker_model:
            return
        from labor_law_rag.training.mine_rerank import yuanbao_scorer

        self._rerank_fn = yuanbao_scorer(
            self.reranker_model,
            self.reranker_revision,
            self.reranker_device,
            token_budget=16384,
        )

    def _encode_query(self, text: str) -> np.ndarray | None:
        if self._custom_query_encoder is not None:
            vec = np.asarray(self._custom_query_encoder(text), dtype=np.float32).reshape(-1)
            norm = float(np.linalg.norm(vec))
            return vec / max(norm, 1e-12)
        if self.p1_checkpoint_dir is None or self.dense_embeddings is None:
            return None
        self._ensure_query_encoder()
        import torch

        from labor_law_rag.training import dense as D

        device = torch.device(self.dense_device)
        amp = torch.float16 if device.type == "cuda" else None
        length = D._token_count(self._query_tokenizer, text)
        emb = D.encode_texts(self._query_model, [text], [length], device, amp, 16384)
        vec = emb[0].detach().to(device="cpu", dtype=torch.float32).numpy()
        norm = float(np.linalg.norm(vec))
        return vec / max(norm, 1e-12)

    def _dense_search(self, query: str, depth: int = 400) -> list[str]:
        if self.dense_embeddings is None or self.dense_window_unit_ids is None:
            return []
        q_vec = self._encode_query(query)
        if q_vec is None:
            return []
        n_windows = self.dense_embeddings.shape[0]
        n_units = len(self.dense_unit_ids)
        unit_scores = np.full(n_units, -1e9, dtype=np.float32)

        # Nhân ma trận theo từng lát 65.536 vector trên GPU (nếu có) hoặc CPU -> ~0.08s cho 191k unit
        chunk_size = 65536
        use_cuda = False
        try:
            import torch

            use_cuda = self.dense_device.startswith("cuda") and torch.cuda.is_available()
        except ImportError:
            torch = None  # type: ignore[assignment]

        if use_cuda and torch is not None:
            dev = torch.device(self.dense_device)
            q_t = torch.from_numpy(q_vec).to(device=dev, dtype=torch.float16)
            for start in range(0, n_windows, chunk_size):
                end = min(start + chunk_size, n_windows)
                mat = torch.from_numpy(np.array(self.dense_embeddings[start:end], copy=False)).to(
                    device=dev, dtype=torch.float16
                )
                scores = torch.mv(mat, q_t).float().cpu().numpy()
                w_uids = self.dense_window_unit_ids[start:end]
                np.maximum.at(unit_scores, w_uids, scores)
        else:
            for start in range(0, n_windows, chunk_size):
                end = min(start + chunk_size, n_windows)
                mat = np.asarray(self.dense_embeddings[start:end], dtype=np.float32)
                scores = mat @ q_vec
                w_uids = self.dense_window_unit_ids[start:end]
                np.maximum.at(unit_scores, w_uids, scores)

        k = min(depth, n_units)
        top_idx = np.argpartition(-unit_scores, k - 1)[:k]
        top_idx = top_idx[np.argsort(-unit_scores[top_idx])]
        return [self.dense_unit_ids[int(i)] for i in top_idx if unit_scores[int(i)] > -1e8]

    def _bm25_search(self, query: str, depth: int = 400) -> list[str]:
        if self.bm25_retriever is None or not self.bm25_unit_ids:
            return []
        res, _ = self.bm25_retriever.retrieve(
            bm25_query_tokens(self.bm25_retriever, [query]),
            k=min(depth, len(self.bm25_unit_ids)),
            show_progress=False,
        )
        return [self.bm25_unit_ids[int(i)] for i in res[0]]

    def _exact_reference_search(self, query: str) -> list[str]:
        """Nhận diện số hiệu văn bản và số Điều trực tiếp trong câu hỏi hoặc ngữ cảnh đính kèm."""
        doc_nums = list(dict.fromkeys(_DOC_NUMBER_RE.findall(query)))
        art_nums = list(dict.fromkeys(m.strip().casefold() for m in _ARTICLE_REF_RE.findall(query)))
        if not doc_nums:
            return []
        matched_doc_ids: list[str] = []
        for num in doc_nums:
            for did in self.doc_number_to_ids.get(_normalize_doc_number(num), ()):
                if did not in matched_doc_ids:
                    matched_doc_ids.append(did)
        hits: list[str] = []
        seen: set[str] = set()
        for did in matched_doc_ids:
            if art_nums:
                for art in art_nums:
                    for uid in self.doc_article_units.get((did, art), ()):
                        if uid not in seen:
                            seen.add(uid)
                            hits.append(uid)
            # Nếu câu hỏi chỉ nêu số hiệu văn bản mà không nêu số Điều cụ thể, lấy vài Điều đầu làm hạt giống
            if not art_nums:
                for uid in self.doc_units.get(did, ())[:6]:
                    if uid not in seen:
                        seen.add(uid)
                        hits.append(uid)
        return hits

    def _is_eligible(
        self,
        unit_id: str,
        *,
        as_of: str | None,
        legal_interval: dict | None,
    ) -> bool:
        val = self.validity_of.get(unit_id)
        if val is None:
            return False
        if legal_interval is not None:
            return _unit_overlaps_interval(val, legal_interval["start"], legal_interval["end"])
        if as_of is not None:
            return in_force(val, as_of)
        return True

    def _expand_graph(
        self,
        seed_units: list[str],
        *,
        as_of: str | None,
        legal_interval: dict | None,
        max_extra: int = 8,
    ) -> tuple[list[str], list[dict]]:
        """Mở rộng liên kết liên Điều từ top seed qua article_edges & article_equiv."""
        seen_units = set(seed_units)
        extra_units: list[str] = []
        edges_used: list[dict] = []
        for seed_uid in seed_units[:8]:
            m = _UNIT_ARTICLE_RE.match(seed_uid)
            if not m:
                continue
            src_key = (m.group(1), m.group(2).strip().casefold())
            for dst_key, rel_type in self.article_neighbors.get(src_key, ())[:4]:
                for cand_uid in self.doc_article_units.get(dst_key, ())[:1]:
                    if cand_uid in seen_units:
                        continue
                    if not self._is_eligible(cand_uid, as_of=as_of, legal_interval=legal_interval):
                        continue
                    seen_units.add(cand_uid)
                    extra_units.append(cand_uid)
                    edges_used.append(
                        {
                            "from_unit_id": seed_uid,
                            "to_unit_id": cand_uid,
                            "relation_type": rel_type,
                        }
                    )
                    if len(extra_units) >= max_extra:
                        return extra_units, edges_used
        return extra_units, edges_used

    def _models_info(self) -> dict[str, Any]:
        return {
            "corpus": "2026-11-18_r9",
            "units": len(self.unit_ids),
            "query_planner": "luna" if self.query_planner else "rules",
            "rrf": {"k": 60, "exact": 3, "dense": 8, "bm25": self.bm25_weight},
            "dense": {
                "name": self.p1_manifest.get("model_name", "P1-BGE-M3-finetuned-r9-step360"),
                "mode": "P1_FINETUNED" if self.dense_embeddings is not None else "DISABLED",
                "base_model": BGE_M3_BASE,
                "best_step": self.p1_manifest.get("best_step", 360),
                "vectors": self.p1_manifest.get("vectors"),
                "units_sha256": self.units_sha256,
            },
            "reranker": {
                "name": self.reranker_model,
                "revision": self.reranker_revision,
                "device": self.reranker_device,
            },
        }

    def _rank_issue(
        self,
        issue: dict,
        query: str,
        *,
        pre_rerank_budget: int,
        candidate_limit: int,
        exact_query: str | None = None,
    ) -> tuple[list[str], dict[str, dict], list[dict]]:
        as_of = issue["legal_as_of"]
        interval_obj = issue["legal_interval"]
        anchors, siblings = self._scope_candidates(issue, exact_query or query)

        # Tìm kiếm đa kênh: Exact + BM25 r9 + Dense P1 r9
        emit_progress(
            {
                "stage": "RETRIEVAL",
                "substage": "MULTI_CHANNEL_SEARCH",
                "detail": "Đang truy xuất đa kênh (Exact + BM25 r9 + Dense P1 bước 360)…",
            }
        )
        exact_raw = self._exact_reference_search(exact_query if exact_query is not None else query)
        bm25_raw = self._bm25_search(query, depth=400) if self.bm25_weight else []
        dense_raw = self._dense_search(query, depth=400)

        # Áp dụng luật lọc hiệu lực chuẩn official/ranking.py (`live_units`)
        if interval_obj is not None:
            exact_live = [
                u
                for u in exact_raw
                if self._is_eligible(u, as_of=None, legal_interval=interval_obj)
            ]
            bm25_live = [
                u for u in bm25_raw if self._is_eligible(u, as_of=None, legal_interval=interval_obj)
            ][:pre_rerank_budget]
            dense_live = [
                u
                for u in dense_raw
                if self._is_eligible(u, as_of=None, legal_interval=interval_obj)
            ][:pre_rerank_budget]
        else:
            exact_live = live_units(
                exact_raw,
                self.article_of,
                self.validity_of,
                as_of,
                k_articles=20,
                filter_validity=True,
            )
            bm25_live = live_units(
                bm25_raw,
                self.article_of,
                self.validity_of,
                as_of,
                k_articles=pre_rerank_budget,
                filter_validity=True,
            )
            dense_live = live_units(
                dense_raw,
                self.article_of,
                self.validity_of,
                as_of,
                k_articles=pre_rerank_budget,
                filter_validity=True,
            )

        # RRF fusion cấp unit (ưu tiên exact reference & dense P1 r9)
        rrf_scores: dict[str, float] = defaultdict(float)
        rrf_k = 60.0
        for rank, uid in enumerate(exact_live, start=1):
            rrf_scores[uid] += 3.0 / (rrf_k + rank)
        for rank, uid in enumerate(dense_live, start=1):
            rrf_scores[uid] += 8.0 / (rrf_k + rank)
        for rank, uid in enumerate(bm25_live, start=1):
            rrf_scores[uid] += self.bm25_weight / (rrf_k + rank)

        fused = list(
            dict.fromkeys([*anchors, *sorted(rrf_scores, key=lambda u: (-rrf_scores[u], u))])
        )
        if not fused:
            return [], {}, []

        # Mở rộng liên kết liên Điều từ article_edges & article_equiv
        emit_progress(
            {
                "stage": "RETRIEVAL",
                "substage": "GRAPH_EXPANSION",
                "detail": "Đang mở rộng các điều khoản sửa đổi, hướng dẫn và liên quan trên đồ thị r9…",
            }
        )
        graph_extra, graph_edges = self._expand_graph(
            fused[:16], as_of=as_of, legal_interval=interval_obj, max_extra=8
        )

        # Gộp ứng viên đưa vào reranker (giữ nguyên thứ tự ưu tiên, bỏ trùng)
        cand_pool: list[str] = []
        seen_pool: set[str] = set()
        for uid in [*exact_live[:6], *fused[:candidate_limit], *siblings, *graph_extra]:
            if uid not in seen_pool:
                seen_pool.add(uid)
                cand_pool.append(uid)
            if len(cand_pool) >= candidate_limit + 6:
                break

        loaded_units: dict[str, dict] = {}
        for uid in cand_pool:
            u = self._read_unit(uid)
            if u and isinstance(u.get("text_raw"), str) and u["text_raw"].strip():
                loaded_units[uid] = u
        cand_pool = [uid for uid in cand_pool if uid in loaded_units]
        if not cand_pool:
            return [], {}, []

        # Xếp hạng lại bằng Yuanbao-Reranker-4B (cuda:1)
        emit_progress(
            {
                "stage": "RETRIEVAL",
                "substage": "RERANKING",
                "detail": f"Đang xếp hạng lại {len(cand_pool)} ứng viên cho {issue['issue_id']}…",
            }
        )
        self._ensure_reranker()
        if self._rerank_fn is not None:
            pairs = [
                (
                    query,
                    str(loaded_units[uid].get("retrieval_text") or loaded_units[uid]["text_raw"]),
                )
                for uid in cand_pool
            ]
            rerank_scores = self._rerank_fn(pairs)
            scored = sorted(
                zip(cand_pool, rerank_scores, strict=True),
                key=lambda item: (-float(item[1]), -rrf_scores.get(item[0], 0.0), item[0]),
            )
            ranked_units = [uid for uid, _ in scored]
        else:
            ranked_units = cand_pool

        preferred = [
            uid
            for anchor in anchors
            for uid in [
                anchor,
                *(s for s in siblings if self.article_of[s] == self.article_of[anchor]),
            ]
        ]
        ranked_units = list(
            dict.fromkeys(
                [
                    *(uid for uid in exact_live[:1] if uid in loaded_units),
                    *(uid for uid in preferred if uid in loaded_units),
                    *ranked_units,
                ]
            )
        )
        return ranked_units, loaded_units, graph_edges

    def _scope_candidates(self, issue: dict, query: str) -> tuple[list[str], list[str]]:
        hints = _scope_headings(issue["text"], query)
        if hints is None:
            return [], []
        family, headings = hints
        rule = "trợ cấp thất nghiệp" if family == "luật việc làm" else ""
        matches: dict[str, tuple[str, list[str]]] = {}
        for doc_id in sorted(
            self.core_law_docs[family], key=lambda item: (not item.isdecimal(), item)
        ):
            for uid in self.doc_units[doc_id]:
                if not uid.endswith("#0") or not self._is_eligible(
                    uid, as_of=issue["legal_as_of"], legal_interval=issue["legal_interval"]
                ):
                    continue
                unit = self._read_unit(uid)
                if not unit or not unit.get("text_raw"):
                    continue
                body = unit["text_raw"].casefold()
                heading = body.split("\n", 1)[0]
                for cue in headings:
                    if cue not in matches and cue in heading and (not rule or rule in body):
                        article = _UNIT_ARTICLE_RE.match(uid)
                        siblings = (
                            []
                            if article is None
                            else self.doc_article_units[(doc_id, article[2])][1:2]
                        )
                        matches[cue] = (
                            uid,
                            [
                                sibling
                                for sibling in siblings
                                if self._is_eligible(
                                    sibling,
                                    as_of=issue["legal_as_of"],
                                    legal_interval=issue["legal_interval"],
                                )
                            ],
                        )
                if len(matches) == len(headings):
                    break
            if len(matches) == len(headings):
                break
        return (
            [matches[key][0] for key in headings if key in matches],
            [uid for key in headings if key in matches for uid in matches[key][1]],
        )

    def _same_document_targets(self, uid: str, body: str, issue: dict) -> list[str]:
        """Mở rộng ứng viên từ đoạn dẫn chiếu nội bộ ngay trong văn bản nguồn."""
        doc_id = _doc_id_from_unit(uid)
        title = str(self.docs_by_id.get(doc_id, {}).get("title", "")).casefold()
        if "sửa đổi" in title or "bổ sung" in title or any(c in body for c in '"“”'):
            return []
        targets = []
        for reference in provision_reference_spans(body):
            if (
                not reference["self_reference"]
                or not reference["reference_scope_complete"]
                or not title.startswith(reference["target_document_type"] + " ")
            ):
                continue
            for parsed in reference["parsed_references"]:
                if len(parsed["structure_key"]) != 1:
                    continue
                article = next(
                    (
                        key.split(":", 1)[1]
                        for key in parsed["structure_key"]
                        if key.startswith("ARTICLE:")
                    ),
                    None,
                )
                if article is None:
                    continue
                for candidate in self.doc_article_units.get((doc_id, article.casefold()), ()):
                    if self.article_of.get(candidate) == self.article_of.get(uid):
                        continue
                    if self._is_eligible(
                        candidate,
                        as_of=issue["legal_as_of"],
                        legal_interval=issue["legal_interval"],
                    ):
                        targets.append(candidate)
                        break
        return list(dict.fromkeys(targets))

    def retrieve(
        self,
        question: str,
        *,
        mode: str = "full",
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        pre_rerank_budget: int = 100,
        query_time_context: dict | None = None,
        **_extra: Any,
    ) -> dict:
        """Truy xuất theo từng ý, chọn căn cứ trong một ngân sách chung."""
        clean_q = question.strip()
        try:
            plan = compile_query(
                clean_q,
                legal_as_of=legal_as_of,
                legal_interval=legal_interval,
                case_facts=case_facts,
            )
            if query_time_context is not None:
                plan = apply_query_time_context(plan, query_time_context)
        except (QueryCompilationError, ValueError):
            return {
                "system": "C1",
                "status": "INSUFFICIENT_EVIDENCE",
                "reason_code": "UNRESOLVED_LEGAL_TIME_BASIS",
            }
        plan["snapshot_cutoff"] = self.snapshot_cutoff
        plan["planner"] = "rules"
        if self.query_planner is not None:
            emit_progress(
                {
                    "stage": "RETRIEVAL",
                    "substage": "QUERY_PLAN",
                    "detail": "Đang tách các ý hỏi bằng Luna…",
                }
            )
            try:
                plan = merge_luna_issues(
                    plan, self.query_planner(clean_q), max_issues=self.max_evidence_items
                )
            except ValueError:
                plan["planner"] = "rules_fallback"

        def terminal(reason_code: str) -> dict:
            return {
                "system": "C1",
                "status": "INSUFFICIENT_EVIDENCE",
                "reason_code": reason_code,
                "query_plan": plan,
            }

        if not plan["issues"]:
            # Câu tra chủ đề ngắn vẫn có đường tìm kiếm như bản r9 trước.
            if any(u["reason"] != "MISSING_LEGAL_TIME" for u in plan["unresolved_fields"]):
                return terminal("UNRESOLVED_LEGAL_TIME_BASIS")
            plan["issues"] = [
                {
                    "issue_id": "issue-1",
                    "text": clean_q,
                    "time_basis": "REQUEST_LOOKUP",
                    "legal_as_of": plan["legal_as_of"],
                    "legal_interval": plan["legal_interval"],
                    "case_fact_ids": [f["case_fact_id"] for f in plan["case_facts"]],
                }
            ]
        _resolve_lookup_times(plan, self.snapshot_cutoff)
        for issue in plan["issues"]:
            # r9 chỉ dùng provision làm căn cứ, chưa có nguồn gán role chi tiết như C1 v1.
            issue.update(evidence_role=_NORMATIVE_ROLE, required_evidence_roles=[_NORMATIVE_ROLE])
        issues = [
            {
                key: issue.get(key)
                for key in (
                    "issue_id",
                    "text",
                    "evidence_role",
                    "required_evidence_roles",
                    "time_basis",
                    "legal_as_of",
                    "legal_interval",
                    "case_fact_ids",
                )
            }
            for issue in plan["issues"]
        ]
        issue_plan_by_id = {i["issue_id"]: i for i in plan["issues"]}
        for issue in issues:
            if issue["legal_interval"]:
                issue["legal_interval"] = {
                    key: issue["legal_interval"][key] for key in ("start", "end")
                }
        if len(issues) > self.max_evidence_items:
            return terminal("EVIDENCE_CONTEXT_BUDGET_EXCEEDED")

        facts = {fact["case_fact_id"]: fact for fact in plan["case_facts"]}
        issue_pools = {}
        issue_references = {}
        loaded_units: dict[str, dict] = {}
        issue_edges = {}
        for issue in issues:
            iid = issue["issue_id"]
            if not (issue["legal_as_of"] or issue["legal_interval"]):
                continue
            issue_plan = issue_plan_by_id[iid]
            source_fragment = issue_plan.get("source_question_fragment", issue["text"])
            query = source_fragment
            if len(issues) == 1:
                query = clean_q
            elif re.search(r"trường hợp này|bảo vệ quyền lợi", query, re.IGNORECASE):
                context = [
                    str(facts[fid]["value"])
                    for fid in issue["case_fact_ids"]
                    if facts[fid].get("type") == "USER_CONTEXT"
                ]
                if context:
                    query = "\n".join([query, *context])
                    if "bảo vệ quyền lợi" in query.casefold():
                        query += "\nThủ tục giải quyết tranh chấp lao động, thời hiệu khởi kiện."
            ranked, units, edges = self._rank_issue(
                {**issue, "text": source_fragment},
                issue_plan.get("search_query") or query,
                pre_rerank_budget=pre_rerank_budget,
                candidate_limit=max(6, self.rerank_candidates // len(issues)),
                exact_query=query,
            )
            loaded_units.update(units)
            issue_edges[iid] = edges
            supporting = [
                target
                for uid in ranked[:2]
                for target in self._same_document_targets(uid, units[uid]["text_raw"], issue)
            ]
            for target in dict.fromkeys(supporting):
                if target not in loaded_units:
                    unit = self._read_unit(target)
                    if unit and unit.get("text_raw", "").strip():
                        loaded_units[target] = unit
            issue_pools[iid] = ranked
            issue_references[iid] = [
                uid for uid in dict.fromkeys(supporting) if uid in loaded_units
            ]

        # Lượt đầu giữ ít nhất một căn cứ cho mỗi ý có kết quả, sau đó mới dùng phần ngân sách còn lại.
        selected: dict[str, list[str]] = defaultdict(list)
        selected_ids: set[str] = set()
        used_tokens = 0
        article_counts: dict[tuple[str, str], int] = defaultdict(int)
        rounds = [
            [(iid, pool[slot]) for iid, pool in issue_pools.items() if slot < len(pool)]
            for slot in range(max(map(len, issue_pools.values()), default=0))
        ]
        references = [(iid, uid) for iid, uids in issue_references.items() for uid in uids]
        for round_items in [*rounds[:2], references, *rounds[2:]]:
            for iid, uid in round_items:
                art_key = (iid, self.article_of.get(uid, uid))
                if uid in selected[iid] or article_counts[art_key] >= 2:
                    continue
                cost = _estimate_tokens(loaded_units[uid]["text_raw"])
                if uid not in selected_ids and (
                    len(selected_ids) >= self.max_evidence_items
                    or selected_ids
                    and used_tokens + cost > int(self.context_token_budget * 0.9)
                ):
                    continue
                selected[iid].append(uid)
                article_counts[art_key] += 1
                if uid not in selected_ids:
                    selected_ids.add(uid)
                    used_tokens += cost
        if not selected:
            return terminal(
                "NO_RETRIEVAL_CANDIDATES" if issue_pools else "UNRESOLVED_LEGAL_TIME_BASIS"
            )

        return self._build_packet(plan, issues, selected, loaded_units, issue_edges)

    def _build_packet(
        self,
        plan: dict,
        issues: list[dict],
        selected: dict[str, list[str]],
        loaded_units: dict[str, dict],
        issue_edges: dict[str, list[dict]],
    ) -> dict:
        evidence: dict[str, dict] = {}
        audit_nodes = []
        decisions = []
        paths = []
        missing = []
        for issue in issues:
            iid = issue["issue_id"]
            uids = selected.get(iid, [])
            interval = issue["legal_interval"]
            segments = (
                {
                    uid: _build_applicable_segments(
                        self.validity_of[uid], interval["start"], interval["end"]
                    )
                    for uid in uids
                }
                if interval
                else {}
            )
            if not uids or (
                interval
                and uncovered_segments(
                    (
                        date.fromisoformat(interval["start"]),
                        date.fromisoformat(interval["end"]) + timedelta(days=1),
                    ),
                    [
                        (
                            date.fromisoformat(s["start_inclusive"]),
                            date.fromisoformat(s["end_exclusive"]),
                        )
                        for rows in segments.values()
                        for s in rows
                    ],
                )
            ):
                missing.append(iid)
                continue

            for uid in uids:
                unit = loaded_units[uid]
                body = unit["text_raw"].strip()
                retrieval_text = str(unit.get("retrieval_text") or body)
                if uid not in evidence:
                    did = _doc_id_from_unit(uid)
                    doc = self.docs_by_id.get(did, {})
                    number = doc.get("number")
                    evidence[uid] = {
                        "evidence_id": f"E{len(evidence) + 1}",
                        "text": body,
                        "citation": {
                            "document_number": number,
                            "title": doc.get("title") or f"Văn bản {number or did}",
                            "locator": _parse_locator(uid, unit.get("heading")),
                            "version_id": uid,
                            "url": doc.get("url")
                            or f"https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID={did}",
                        },
                        "roles": [_NORMATIVE_ROLE],
                        "issue_ids": [],
                    }
                row = evidence[uid]
                row["issue_ids"].append(iid)
                citation = row["citation"]
                eid = row["evidence_id"]
                node = {
                    "generator_evidence_id": eid,
                    "evidence_id": eid,
                    "unit_id": uid,
                    "source_entity_id": uid,
                    "source_entity_type": "PROVISION_VERSION",
                    "issue_id": iid,
                    "roles": [_NORMATIVE_ROLE],
                    "text_raw": body,
                    "retrieval_text": retrieval_text,
                    "content_hash": _sha256_text(retrieval_text),
                    "citation": citation,
                    "provenance": {
                        "official_source_url": citation["url"],
                        "artifact_id": f"official_v2:2026-11-18_r9:{_doc_id_from_unit(uid)}",
                        "artifact_sha256": self.units_sha256,
                        "source_locator": f"{_doc_id_from_unit(uid)}/{citation['locator']}",
                    },
                }
                if interval:
                    node["applicable_segments"] = segments[uid]
                    row.setdefault("applicable_segments", []).extend(
                        {"issue_id": iid, **seg} for seg in segments[uid]
                    )
                audit_nodes.append(node)
                decisions.append(
                    {
                        "issue_id": iid,
                        "source_entity_id": uid,
                        "status": "TRUE",
                        "basis": "R9_VALIDITY_IN_FORCE",
                    }
                )

            by_article = {}
            for uid in uids:
                article = _UNIT_ARTICLE_RE.match(uid)
                if article:
                    by_article.setdefault((article[1], article[2].casefold()), uid)
            edges = [
                (edge["from_unit_id"], edge["to_unit_id"], edge["relation_type"])
                for edge in issue_edges.get(iid, [])
            ]
            edges.extend(
                (uid, by_article[neighbor], relation)
                for key, uid in by_article.items()
                for neighbor, relation in self.article_neighbors.get(key, ())
                if neighbor in by_article
            )
            scoped = set(uids)
            seen = set()
            for source, target, relation in edges:
                if source == target or source not in scoped or target not in scoped:
                    continue
                pair = frozenset((source, target))
                if pair in seen:
                    continue
                seen.add(pair)
                index = len(paths) + 1
                paths.append(
                    {
                        "path_id": f"P{index}",
                        "issue_ids": [iid],
                        "evidence_ids": [
                            evidence[source]["evidence_id"],
                            evidence[target]["evidence_id"],
                        ],
                        "edge_ids": [f"r9-edge-{index}"],
                        "relation_types": [relation],
                    }
                )

        if not evidence:
            return {
                "system": "C1",
                "status": "INSUFFICIENT_EVIDENCE",
                "reason_code": "NO_EVIDENCE_FOR_ISSUES",
                "query_plan": plan,
            }

        used_facts = {fid for issue in issues for fid in issue["case_fact_ids"]}
        interval = plan["legal_interval"]
        context = {
            "schema_version": 1,
            "system": "C1",
            "question": plan["question"],
            "legal_as_of": plan["legal_as_of"],
            "legal_interval": {key: interval[key] for key in ("start", "end")}
            if interval
            else None,
            "case_facts": [
                {
                    "fact_id": f["case_fact_id"],
                    "text": f"{f['type']}: {f['value']}" if f.get("type") else str(f["value"]),
                }
                for f in plan["case_facts"]
                if f["case_fact_id"] in used_facts
            ],
            "issues": issues,
            "evidence": list(evidence.values()),
            "evidence_path": paths,
        }
        packet = {
            "schema_version": 1,
            "system": "C1",
            "status": "READY",
            "corpus": "2026-11-18_r9",
            "query_plan": plan,
            "generator_context": context,
            "evidence_nodes": audit_nodes,
            "missing_issue_ids": missing,
            "eligibility_receipt": {
                "query_plan_sha256": query_plan_sha256(plan),
                "logical_units_sha256": self.units_sha256,
                "decisions": decisions,
            },
        }
        validate_bound_context(validate_generator_context(context), packet)
        return {
            "system": "C1",
            "status": "READY",
            "corpus": "2026-11-18_r9",
            "query_plan": plan,
            "generator_context": context,
            "evidence_packet": packet,
            "diagnostics": {
                "query_planner": plan["planner"],
                "selected": {iid: ids for iid, ids in selected.items() if iid not in missing},
                "missing_issue_ids": missing,
            },
        }
