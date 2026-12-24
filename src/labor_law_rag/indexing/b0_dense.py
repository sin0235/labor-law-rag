"""Dựng và truy vấn dense index BGE-M3 cho cửa sổ retrieval."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

import numpy as np

_MODEL_NAME = "BAAI/bge-m3"
_MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_SNAPSHOT_CUTOFF = "2026-09-04"
_EMBEDDING_DIMENSION = 1024
_MAX_LENGTH = 8192
_INITIAL_BATCH_SIZE = 32


class DenseIndexError(ValueError):
    """Lỗi input, lineage hoặc artifact dense index."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DenseIndexError(f"không đọc được {label}: {path}") from error
    if not isinstance(value, dict):
        raise DenseIndexError(f"{label} phải là object JSON: {path}")
    return value


def _load_units(
    units_path: Path,
    run_path: Path,
    coverage_path: Path,
    bundle_manifest_path: Path,
    namespace: str,
) -> tuple[list[dict], dict, dict, dict]:
    if namespace != "expand":
        raise DenseIndexError("dense B0 chỉ nhận namespace expand")
    for path, label in (
        (units_path, "cửa sổ B0"),
        (run_path, "run.json"),
        (coverage_path, "coverage report"),
        (bundle_manifest_path, "input manifest"),
    ):
        if not path.is_file():
            raise DenseIndexError(f"không tìm thấy {label}: {path}")
    run = _read_json(run_path, "run.json")
    bundle = _read_json(bundle_manifest_path, "input manifest")
    if (
        bundle.get("status") != "SUCCEEDED"
        or bundle.get("namespace") != namespace
        or bundle.get("snapshot_cutoff") != _SNAPSHOT_CUTOFF
        or bundle.get("units_filename") != units_path.name
        or bundle.get("run_filename") != run_path.name
        or bundle.get("coverage_filename") != coverage_path.name
        or not isinstance(bundle.get("expected_git_sha"), str)
        or not re.fullmatch(r"[0-9a-f]{40}", bundle["expected_git_sha"])
    ):
        raise DenseIndexError("input manifest sai status, namespace, snapshot hoặc Git SHA")
    if (
        run.get("schema_version") != 2
        or run.get("status") != "SUCCEEDED"
        or run.get("snapshot_cutoff") != _SNAPSHOT_CUTOFF
    ):
        raise DenseIndexError("run B0 chưa SUCCEEDED hoặc sai namespace/snapshot")
    output_sha256 = run.get("output_sha256")
    if not isinstance(output_sha256, dict):
        raise DenseIndexError("run B0 thiếu output_sha256")
    expected_units_hash = output_sha256.get(units_path.name)
    if not isinstance(expected_units_hash, str) or _sha256(units_path) != expected_units_hash:
        raise DenseIndexError("checksum cửa sổ B0 không khớp run.json")
    expected_coverage_hash = output_sha256.get(coverage_path.name)
    if (
        not isinstance(expected_coverage_hash, str)
        or _sha256(coverage_path) != expected_coverage_hash
    ):
        raise DenseIndexError("checksum báo cáo coverage B0 không khớp run.json")
    bundle_hashes = bundle.get("input_sha256")
    if not isinstance(bundle_hashes, dict):
        raise DenseIndexError("input manifest thiếu input_sha256")
    for path in (units_path, run_path, coverage_path):
        if bundle_hashes.get(path.name) != _sha256(path):
            raise DenseIndexError(f"checksum input bundle không khớp: {path.name}")
    coverage = _read_json(coverage_path, "coverage report")
    counts = coverage.get("counts")
    if (
        coverage.get("status") != "SUCCEEDED"
        or not isinstance(counts, dict)
        or type(counts.get("blocker_count")) is not int
        or counts["blocker_count"] != 0
    ):
        raise DenseIndexError("coverage B0 còn blocker hoặc chưa PASSED")

    rows: list[dict] = []
    unit_ids: set[str] = set()
    try:
        lines = units_path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise DenseIndexError(f"không đọc được cửa sổ B0: {units_path}") from error
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise DenseIndexError(f"cửa sổ B0 dòng {line_number} không phải JSON") from error
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("unit_id"), str)
            or not row["unit_id"]
            or not isinstance(row.get("source_entity_id"), str)
            or not row["source_entity_id"]
            or not isinstance(row.get("retrieval_text"), str)
            or not row["retrieval_text"].strip()
        ):
            raise DenseIndexError(f"cửa sổ B0 dòng {line_number} sai schema")
        if row["unit_id"] in unit_ids:
            raise DenseIndexError(f"unit_id cửa sổ B0 trùng: {row['unit_id']}")
        unit_ids.add(row["unit_id"])
        rows.append(row)
    if not rows:
        raise DenseIndexError("cửa sổ B0 rỗng")
    return rows, run, coverage, bundle


def _is_cuda_oom(error: Exception, torch_module) -> bool:
    oom_type = getattr(torch_module.cuda, "OutOfMemoryError", ())
    return (bool(oom_type) and isinstance(error, oom_type)) or "out of memory" in str(error).lower()


def _build_dense_index(
    units_path: str | Path,
    run_path: str | Path,
    coverage_path: str | Path,
    bundle_manifest_path: str | Path,
    output_dir: str | Path,
    *,
    namespace: str,
    encoder,
    tokenizer,
    torch_module,
    git_sha: str,
) -> dict:
    """Dựng artifact dense index; encoder được truyền vào để tách inference khỏi I/O."""
    units_path = Path(units_path)
    run_path = Path(run_path)
    coverage_path = Path(coverage_path)
    bundle_manifest_path = Path(bundle_manifest_path)
    output_dir = Path(output_dir)
    rows, run, coverage, bundle = _load_units(
        units_path, run_path, coverage_path, bundle_manifest_path, namespace
    )
    if git_sha != bundle["expected_git_sha"]:
        raise DenseIndexError("Git commit đang chạy khác commit trong input bundle")
    if output_dir.exists():
        raise DenseIndexError(f"thư mục output đã tồn tại: {output_dir}")

    texts = [row["retrieval_text"] for row in rows]
    for row_id, text in enumerate(texts):
        token_ids = tokenizer.encode(text, add_special_tokens=True, truncation=False)
        if len(token_ids) > _MAX_LENGTH:
            raise DenseIndexError(
                f"cửa sổ row_id={row_id} vượt giới hạn {_MAX_LENGTH} token của BGE-M3"
            )

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}-", dir=output_dir.parent))
    batch_size = _INITIAL_BATCH_SIZE
    used_batch_sizes: set[int] = set()
    embeddings = np.empty((len(rows), _EMBEDDING_DIMENSION), dtype=np.float32)
    try:
        start = 0
        while start < len(rows):
            batch_texts = texts[start : start + batch_size]
            try:
                encoded = encoder.encode(
                    batch_texts,
                    batch_size=batch_size,
                    max_length=_MAX_LENGTH,
                    return_dense=True,
                    return_sparse=False,
                    return_colbert_vecs=False,
                )
            except Exception as error:
                if not _is_cuda_oom(error, torch_module) or batch_size == 1:
                    raise DenseIndexError(f"BGE-M3 encode thất bại tại row_id={start}") from error
                batch_size = max(1, batch_size // 2)
                torch_module.cuda.empty_cache()
                continue

            vectors = encoded.get("dense_vecs") if isinstance(encoded, dict) else None
            if vectors is not None and hasattr(vectors, "detach"):
                vectors = vectors.detach().cpu().numpy()
            vectors = np.asarray(vectors, dtype=np.float32)
            if vectors.shape != (len(batch_texts), _EMBEDDING_DIMENSION):
                raise DenseIndexError("BGE-M3 trả ma trận embedding sai shape")
            if not np.isfinite(vectors).all():
                raise DenseIndexError("BGE-M3 trả embedding có NaN hoặc vô cực")
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            if np.any(norms == 0):
                raise DenseIndexError("BGE-M3 trả embedding zero-vector")
            embeddings[start : start + len(batch_texts)] = vectors / norms
            used_batch_sizes.add(batch_size)
            start += len(batch_texts)
            if start == len(rows) or start % 1000 < batch_size:
                print(f"Encoded {start}/{len(rows)} windows; batch_size={batch_size}")

        embeddings_path = stage / "embeddings.npy"
        np.save(embeddings_path, embeddings, allow_pickle=False)
        mapping_path = stage / "row_id_to_unit_id.jsonl"
        with mapping_path.open("w", encoding="utf-8", newline="\n") as handle:
            for row_id, row in enumerate(rows):
                handle.write(
                    json.dumps(
                        {
                            "row_id": row_id,
                            "unit_id": row["unit_id"],
                            "source_entity_id": row["source_entity_id"],
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
        output_sha256 = {path.name: _sha256(path) for path in (embeddings_path, mapping_path)}
        manifest = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "index_type": "DENSE_BGE_M3",
            "namespace": namespace,
            "snapshot_cutoff": run["snapshot_cutoff"],
            "model": {
                "name": _MODEL_NAME,
                "revision": _MODEL_REVISION,
                "embedding_dimension": _EMBEDDING_DIMENSION,
                "max_length": _MAX_LENGTH,
                "use_fp16": True,
                "normalization": "L2",
            },
            "runtime": {
                "git_sha": git_sha,
                "torch_version": str(getattr(torch_module, "__version__", "UNKNOWN")),
                "numpy_version": np.__version__,
                "batch_sizes_used": sorted(used_batch_sizes),
            },
            "inputs": {
                units_path.name: {
                    "path": units_path.resolve().as_posix(),
                    "sha256": _sha256(units_path),
                },
                run_path.name: {
                    "path": run_path.resolve().as_posix(),
                    "sha256": _sha256(run_path),
                },
                coverage_path.name: {
                    "path": coverage_path.resolve().as_posix(),
                    "sha256": _sha256(coverage_path),
                },
                bundle_manifest_path.name: {
                    "path": bundle_manifest_path.resolve().as_posix(),
                    "sha256": _sha256(bundle_manifest_path),
                },
            },
            "coverage": {
                "status": coverage["status"],
                "blocker_count": coverage["counts"]["blocker_count"],
            },
            "counts": {
                "windows": len(rows),
                "article_versions": len({row["source_entity_id"] for row in rows}),
            },
            "output_sha256": output_sha256,
        }
        manifest_path = stage / "dense_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        stage.rename(output_dir)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return manifest


def _load_model():
    """Tải đúng revision của BGE-M3 và yêu cầu có CUDA."""
    try:
        import torch
        from FlagEmbedding import BGEM3FlagModel
        from huggingface_hub import snapshot_download
    except ImportError as error:
        raise DenseIndexError("cài optional extra dense để dùng BGE-M3") from error
    if not torch.cuda.is_available():
        raise DenseIndexError("dense BGE-M3 yêu cầu CUDA; không tự chuyển sang CPU")
    model_path = snapshot_download(
        repo_id=_MODEL_NAME,
        revision=_MODEL_REVISION,
    )
    model = BGEM3FlagModel(model_path, use_fp16=True, devices="cuda:0")
    return model, model.tokenizer, torch


def build_dense_index(
    units_path: str | Path,
    run_path: str | Path,
    coverage_path: str | Path,
    bundle_manifest_path: str | Path,
    output_dir: str | Path,
    *,
    namespace: str,
) -> dict:
    """Dựng dense B0 index sau khi xác minh lineage và coverage."""
    _, _, _, bundle = _load_units(
        Path(units_path), Path(run_path), Path(coverage_path), Path(bundle_manifest_path), namespace
    )
    try:
        git_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise DenseIndexError("không xác định được Git commit đang chạy") from error
    if git_sha != bundle["expected_git_sha"]:
        raise DenseIndexError("Git commit đang chạy khác commit trong input bundle")
    model, tokenizer, torch = _load_model()
    return _build_dense_index(
        units_path,
        run_path,
        coverage_path,
        bundle_manifest_path,
        output_dir,
        namespace=namespace,
        encoder=model,
        tokenizer=tokenizer,
        torch_module=torch,
        git_sha=git_sha,
    )


def search_dense(
    embeddings: np.ndarray,
    rows: Sequence[dict],
    query_vector: np.ndarray,
    *,
    top_k: int = 100,
) -> list[dict]:
    """Xếp hạng Điều-version bằng điểm cao nhất trong các cửa sổ của Điều đó."""
    embeddings = np.asarray(embeddings, dtype=np.float32)
    query_vector = np.asarray(query_vector, dtype=np.float32).reshape(-1)
    if top_k < 1:
        raise DenseIndexError("top_k phải lớn hơn 0")
    if embeddings.ndim != 2 or embeddings.shape[1] != _EMBEDDING_DIMENSION:
        raise DenseIndexError("ma trận dense index phải có 1024 chiều")
    if embeddings.shape[0] != len(rows) or query_vector.shape != (_EMBEDDING_DIMENSION,):
        raise DenseIndexError("số hàng hoặc chiều query không khớp dense index")
    if not np.isfinite(embeddings).all() or not np.isfinite(query_vector).all():
        raise DenseIndexError("dense index hoặc query có NaN/vô cực")
    query_norm = np.linalg.norm(query_vector)
    if query_norm == 0:
        raise DenseIndexError("query embedding là zero-vector")
    scores = embeddings @ (query_vector / query_norm)
    best_by_article: dict[str, dict] = {}
    for row_id, (row, score) in enumerate(zip(rows, scores, strict=True)):
        article_id = row.get("source_entity_id")
        if not isinstance(article_id, str) or not article_id:
            raise DenseIndexError(f"row_id={row_id} thiếu source_entity_id")
        result = {
            "source_entity_id": article_id,
            "unit_id": row.get("unit_id"),
            "row_id": row_id,
            "score": float(score),
        }
        current = best_by_article.get(article_id)
        if current is None or (result["score"], -row_id) > (
            current["score"],
            -current["row_id"],
        ):
            best_by_article[article_id] = result
    return sorted(
        best_by_article.values(),
        key=lambda result: (-result["score"], result["source_entity_id"]),
    )[:top_k]


def verify_dense_index(
    index_dir: str | Path,
    *,
    expected_git_sha: str | None = None,
    namespace: str = "expand",
) -> dict:
    """Kiểm tra checksum, kích thước và ánh xạ của dense artifact đã tải về."""
    index_dir = Path(index_dir)
    manifest = _read_json(index_dir / "dense_manifest.json", "dense manifest")
    model = manifest.get("model")
    runtime = manifest.get("runtime")
    counts = manifest.get("counts")
    if (
        manifest.get("status") != "SUCCEEDED"
        or manifest.get("index_type") != "DENSE_BGE_M3"
        or manifest.get("namespace") != namespace
        or manifest.get("snapshot_cutoff") != _SNAPSHOT_CUTOFF
        or not isinstance(model, dict)
        or model.get("name") != _MODEL_NAME
        or model.get("revision") != _MODEL_REVISION
        or model.get("embedding_dimension") != _EMBEDDING_DIMENSION
        or not isinstance(runtime, dict)
        or not isinstance(counts, dict)
    ):
        raise DenseIndexError("dense manifest chưa đạt trạng thái hoặc sai cấu hình")
    git_sha = runtime.get("git_sha")
    if not isinstance(git_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", git_sha):
        raise DenseIndexError("dense manifest thiếu Git commit SHA đầy đủ")
    if expected_git_sha is not None and git_sha != expected_git_sha:
        raise DenseIndexError("dense artifact được tạo từ Git commit khác bundle")
    expected_files = manifest.get("output_sha256")
    names = ("embeddings.npy", "row_id_to_unit_id.jsonl")
    if not isinstance(expected_files, dict):
        raise DenseIndexError("dense manifest thiếu output_sha256")
    for name in names:
        path = index_dir / name
        if not path.is_file() or _sha256(path) != expected_files.get(name):
            raise DenseIndexError(f"checksum dense artifact không khớp: {name}")
    try:
        embeddings = np.load(index_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    except (OSError, ValueError) as error:
        raise DenseIndexError("không mở được embeddings.npy") from error
    windows = counts.get("windows")
    if (
        type(windows) is not int
        or windows < 1
        or embeddings.shape != (windows, _EMBEDDING_DIMENSION)
        or embeddings.dtype != np.float32
    ):
        raise DenseIndexError("shape hoặc dtype embeddings.npy không khớp manifest")
    if not np.isfinite(embeddings).all() or not np.allclose(
        np.linalg.norm(embeddings, axis=1), 1.0, atol=1e-3
    ):
        raise DenseIndexError("dense artifact có vector lỗi hoặc chưa L2-normalized")
    mapping = []
    unit_ids: set[str] = set()
    try:
        lines = (index_dir / "row_id_to_unit_id.jsonl").read_text(encoding="utf-8").splitlines()
        for line_number, line in enumerate(lines, start=1):
            row = json.loads(line)
            if (
                not isinstance(row, dict)
                or row.get("row_id") != line_number - 1
                or not isinstance(row.get("unit_id"), str)
                or not row["unit_id"]
                or not isinstance(row.get("source_entity_id"), str)
                or not row["source_entity_id"]
                or row["unit_id"] in unit_ids
            ):
                raise DenseIndexError(f"row mapping dòng {line_number} sai schema hoặc thứ tự")
            unit_ids.add(row["unit_id"])
            mapping.append(row)
    except (OSError, json.JSONDecodeError) as error:
        raise DenseIndexError("không đọc được row_id_to_unit_id.jsonl") from error
    if len(mapping) != windows:
        raise DenseIndexError("số dòng row mapping không khớp số embedding")
    article_versions = len({row["source_entity_id"] for row in mapping})
    if counts.get("article_versions") != article_versions:
        raise DenseIndexError("số Điều-version trong manifest không khớp row mapping")
    return {
        "status": "VERIFIED",
        "windows": windows,
        "article_versions": article_versions,
        "git_sha": git_sha,
        "snapshot_cutoff": manifest["snapshot_cutoff"],
        "index_bytes": sum((index_dir / name).stat().st_size for name in names),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units_path")
    parser.add_argument("run_path")
    parser.add_argument("coverage_path")
    parser.add_argument("bundle_manifest_path")
    parser.add_argument("output_dir")
    parser.add_argument("--namespace", required=True, choices=("expand",))
    args = parser.parse_args(argv)
    try:
        build_dense_index(
            args.units_path,
            args.run_path,
            args.coverage_path,
            args.bundle_manifest_path,
            args.output_dir,
            namespace=args.namespace,
        )
    except DenseIndexError as error:
        parser.error(str(error))


def verify_main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Kiểm tra artifact dense BGE-M3 đã tải về")
    parser.add_argument("index_dir")
    parser.add_argument("--expected-git-sha", required=True)
    parser.add_argument("--namespace", required=True, choices=("expand",))
    parser.add_argument("--smoke-query")
    args = parser.parse_args(argv)
    try:
        result = verify_dense_index(
            args.index_dir,
            expected_git_sha=args.expected_git_sha,
            namespace=args.namespace,
        )
        if args.smoke_query is not None:
            model, tokenizer, _ = _load_model()
            if len(tokenizer.encode(args.smoke_query, add_special_tokens=True)) > 512:
                raise DenseIndexError("smoke query vượt giới hạn 512 token")
            encoded = model.encode(
                [args.smoke_query],
                batch_size=1,
                max_length=512,
                return_dense=True,
                return_sparse=False,
                return_colbert_vecs=False,
            )
            query_vectors = encoded.get("dense_vecs") if isinstance(encoded, dict) else None
            if query_vectors is not None and hasattr(query_vectors, "detach"):
                query_vectors = query_vectors.detach().cpu().numpy()
            if query_vectors is None:
                raise DenseIndexError("BGE-M3 không trả dense vector cho smoke query")
            rows = [
                json.loads(line)
                for line in (Path(args.index_dir) / "row_id_to_unit_id.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            embeddings = np.load(
                Path(args.index_dir) / "embeddings.npy", mmap_mode="r", allow_pickle=False
            )
            results = search_dense(embeddings, rows, query_vectors[0], top_k=5)
            if not results:
                raise DenseIndexError("smoke query không trả kết quả")
            result["smoke_query"] = {"query": args.smoke_query, "results": results}
    except DenseIndexError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
