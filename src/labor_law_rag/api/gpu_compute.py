"""API tính toán P1, Yuanbao và NLI dành cho BE Lexi."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import threading
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from labor_law_rag.generation.verifier import NLIUnavailable, NLIVerdict, TransformersNLI

PROTOCOL = "lexi-gpu-compute-v1"


class GPUComputeClient:
    """Gọi worker qua API nội bộ, giữ orchestration và dữ liệu phiên ở BE."""

    def __init__(self, url: str, token: str, dataset_id: str):
        if not token or not dataset_id:
            raise ValueError("Thiếu GPU_WORKER_TOKEN hoặc mã gói GPU đã khóa")
        self.dataset_id = dataset_id
        self._http = httpx.Client(
            base_url=url.rstrip("/"),
            headers={"X-Worker-Token": token, "X-Worker-Dataset": dataset_id},
            timeout=httpx.Timeout(120, connect=8),
        )
        self._nli = TransformersNLI()
        self.threshold_policy = self._nli.threshold_policy

    @property
    def model_info(self) -> dict:
        return {**self._nli.model_info, "runtime": PROTOCOL, "dataset_id": self.dataset_id}

    def health(self) -> bool:
        try:
            r = self._http.get("/api/compute/health", timeout=3)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError):
            return False
        return (
            isinstance(data, dict)
            and data.get("protocol") == PROTOCOL
            and data.get("dataset_id") == self.dataset_id
        )

    def _request(self, path: str, payload: dict) -> dict:
        try:
            response = self._http.post(f"/api/compute/{path}", json=payload)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError(f"Worker GPU không thực hiện được bước {path}") from exc
        if not isinstance(body, dict):
            raise TypeError(f"Worker GPU trả sai định dạng ở bước {path}")
        return body

    def dense_search(self, query: str, depth: int) -> list[str]:
        return self._request("dense", {"query": query, "depth": depth})["unit_ids"]

    def rerank(self, pairs: list[tuple[str, str]]) -> list[float]:
        return self._request("rerank", {"pairs": pairs})["scores"]

    def score(self, premise: str, hypothesis: str, *, context: str = "") -> NLIVerdict:
        try:
            verdict = self._request(
                "nli", {"premise": premise, "hypothesis": hypothesis, "context": context}
            )
            return NLIVerdict(**verdict)
        except (RuntimeError, TypeError) as exc:
            raise NLIUnavailable("Worker GPU không chấm được NLI") from exc


class DenseRequest(BaseModel):
    query: str
    depth: int = 400


class RerankRequest(BaseModel):
    pairs: list[tuple[str, str]]


class NLIRequest(BaseModel):
    premise: str
    hypothesis: str
    context: str = ""


def create_compute_app(dense_search, rerank, nli_score, *, token: str, dataset_id: str) -> FastAPI:
    """Chỉ phục vụ các phép tính model. Token và mã dữ liệu do BE truyền."""
    if not token:
        raise ValueError("Thiếu GPU_WORKER_TOKEN")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    gpu_lock = threading.Lock()

    def authorize(
        x_worker_token: Annotated[str | None, Header()] = None,
        x_worker_dataset: Annotated[str | None, Header()] = None,
    ) -> None:
        if not hmac.compare_digest((x_worker_token or "").encode(), token.encode()):
            raise HTTPException(status_code=401, detail="Token worker không hợp lệ.")
        if x_worker_dataset != dataset_id:
            raise HTTPException(status_code=409, detail="Gói dữ liệu GPU không khớp với BE.")

    auth = [Depends(authorize)]

    @app.get("/api/compute/health", dependencies=auth)
    def health() -> dict:
        return {"status": "ready", "protocol": PROTOCOL, "dataset_id": dataset_id}

    @app.post("/api/compute/dense", dependencies=auth)
    def dense(request: DenseRequest) -> dict:
        with gpu_lock:
            return {"unit_ids": dense_search(request.query, request.depth)}

    @app.post("/api/compute/rerank", dependencies=auth)
    def score_pairs(request: RerankRequest) -> dict:
        with gpu_lock:
            return {"scores": rerank(request.pairs)}

    @app.post("/api/compute/nli", dependencies=auth)
    def verify(request: NLIRequest) -> NLIVerdict:
        with gpu_lock:
            return nli_score(request.premise, request.hypothesis, context=request.context)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy worker tính toán cho Lexi")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    token = os.environ.get("GPU_WORKER_TOKEN", "").strip()
    if not token:
        raise SystemExit("Thiếu GPU_WORKER_TOKEN")

    import numpy as np
    import torch
    import uvicorn

    from labor_law_rag.retrieval.r9_pipeline import (
        YUANBAO_RERANKER_4B,
        YUANBAO_RERANKER_4B_REVISION,
        encode_p1_query,
        load_p1_query_encoder,
        rank_p1_dense,
    )
    from labor_law_rag.training.mine_rerank import yuanbao_scorer

    if not torch.cuda.is_available():
        raise SystemExit("Worker Lexi cần một GPU CUDA")
    device = "cuda:0"
    index = args.data / "p1_index"
    manifest = json.loads((index / "p1_r9_manifest.json").read_text(encoding="utf-8"))
    if manifest["best_step"] != 360:
        raise SystemExit("Chỉ mục demo cần đúng checkpoint P1 bước 360")
    embeddings = np.load(index / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    window_ids = np.load(index / "window_unit_ids.npy", allow_pickle=False)
    unit_ids = json.loads((index / "unit_ids.json").read_text(encoding="utf-8"))
    print("Đang nạp ma trận dense FP16 lên GPU", flush=True)
    gpu_embeddings = torch.from_numpy(np.array(embeddings)).to(device=device, dtype=torch.float16)
    print("Đang nạp encoder P1 bước 360", flush=True)
    encoder = load_p1_query_encoder(args.data / "p1_checkpoint", device)
    print("Đang nạp Yuanbao Reranker 4B", flush=True)
    rerank = yuanbao_scorer(
        YUANBAO_RERANKER_4B, YUANBAO_RERANKER_4B_REVISION, device, token_budget=16384
    )
    print("Đang nạp NLI", flush=True)
    nli = TransformersNLI(device=device)
    nli._load()

    def dense_search(query: str, depth: int) -> list[str]:
        vector = encode_p1_query(encoder, query, device)
        return rank_p1_dense(
            vector,
            embeddings,
            window_ids,
            unit_ids,
            device=device,
            depth=depth,
            gpu_embeddings=gpu_embeddings,
        )

    app = create_compute_app(
        dense_search,
        rerank,
        nli.score,
        token=token,
        dataset_id=f"{manifest['unit_set_sha256']}:{manifest['model_sha256']}",
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
