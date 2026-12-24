"""Đóng gói runtime WEB_QA B0/C1 cho Kaggle và Cloudflare Tunnel."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import stat
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
RUN_ROOT = ROOT / "artifacts/runs/expand/web_qa_current"
DEFAULT_B0 = None
GRAPH_CONFIG = ROOT / "configs/retrieval/c1_full.json"
CONTENT_POINTER = ROOT / "data/manifests/expand/content_indexes_current.json"
RUNTIME_POINTER = ROOT / "data/manifests/expand/runtime_current.json"
OVERLAYS = (
    "src/labor_law_rag/api/auth.py",
    "src/labor_law_rag/api/source_document.py",
    "src/labor_law_rag/api/catalog.py",
    "src/labor_law_rag/api/server.py",
    "src/labor_law_rag/api/service.py",
    "src/labor_law_rag/generation/context.py",
    "src/labor_law_rag/generation/qa.py",
    "src/labor_law_rag/generation/verifier.py",
    "src/labor_law_rag/generation/calibration.py",
    "src/labor_law_rag/generation/excerpts.py",
    "src/labor_law_rag/generation/answer_layer.py",
    "src/labor_law_rag/generation/claim_prompt.py",
    "src/labor_law_rag/generation/local_helper.py",
    "src/labor_law_rag/generation/openai_compat.py",
    "src/labor_law_rag/retrieval/c1_evidence.py",
    "src/labor_law_rag/retrieval/c1_pipeline.py",
    "src/labor_law_rag/retrieval/evidence.py",
    "src/labor_law_rag/retrieval/graph.py",
    "src/labor_law_rag/retrieval/dense.py",
    "src/labor_law_rag/indexing/provision.py",
    "src/labor_law_rag/temporal/applicability.py",
    "src/labor_law_rag/temporal/eligibility.py",
    "src/labor_law_rag/temporal/support_evidence.py",
    "src/labor_law_rag/temporal/interval_coverage.py",
    "src/labor_law_rag/retrieval/query_compiler.py",
)
LEGAL_AS_OF = "2026-09-04"
CLOUDFLARED_VERSION = "2026.9.3"
CLOUDFLARED_SHA256 = "77e26d8d900e0b8469f416239d14b5f296525fdf79fee6f511ef55609e3fbac2"
DATASET_ID = "phctontrn/tlcn-web-qa-input-2026-10-03"
KERNEL_ID = "phctontrn/tlcn-web-qa-b0-c1"
KAGGLE_PROJECT_ROOT = "/kaggle/working/tlcn"
DENIED_PARTS = {
    ".history",
    "baseline",
    "benchmark",
    "manual_review",
    "reviewer_a.csv",
    "reviewer_b.csv",
    "tmp",
}


class PackageError(ValueError):
    """Lỗi xác minh hoặc đóng gói runtime WEB_QA."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(value))


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PackageError(f"Không đọc được {label}: {path}") from error
    if not isinstance(value, dict):
        raise PackageError(f"{label} phải là object JSON")
    return value


def _relative_path(path_value: str | Path, *, label: str) -> Path:
    path = Path(path_value)
    if not path.is_absolute():
        path = ROOT / path
    try:
        relative = path.relative_to(ROOT)
    except ValueError as error:
        raise PackageError(f"{label} nằm ngoài project root") from error
    if not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise PackageError(f"Đường dẫn {label} không an toàn")
    cursor = ROOT
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise PackageError(f"Không chấp nhận symlink trong {label}: {relative}")
    return relative


def _allowed_input_path(relative: Path) -> bool:
    parts = tuple(part.casefold() for part in relative.parts)
    if any(part in DENIED_PARTS for part in parts):
        return False
    allowed = (
        ("data", "processed", "expand"),
        ("data", "interim", "expand"),
        ("data", "manifests", "expand"),
        ("artifacts", "indexes", "expand"),
        ("artifacts", "models", "expand"),
        ("artifacts", "reports", "expand"),
    )
    return any(parts[: len(prefix)] == prefix for prefix in allowed)


def _pointer_path(pointer: dict, key: str, *, label: str, allowed_root: str) -> Path:
    value = pointer.get(key)
    if not isinstance(value, str) or "\\" in value:
        raise PackageError(f"Pointer thiếu đường dẫn project-relative hợp lệ cho {label}")
    member = PurePosixPath(value)
    if (
        member.is_absolute()
        or member.as_posix() != value
        or not member.parts
        or any(part in {"", ".", ".."} for part in member.parts)
    ):
        raise PackageError(f"Đường dẫn pointer không canonical cho {label}: {value}")
    relative = Path(*member.parts)
    prefix = Path(allowed_root)
    if prefix not in relative.parents or not _allowed_input_path(relative):
        raise PackageError(f"Đường dẫn pointer ngoài allowlist cho {label}: {value}")
    return _relative_path(relative, label=label)


def _add_file(
    files: dict[str, dict],
    path_value: str | Path,
    *,
    origin: str,
    expected_sha256: str | None = None,
    require_expand_input: bool = False,
    archive_path: str | Path | None = None,
    replace_existing: bool = False,
) -> None:
    relative = _relative_path(path_value, label=origin)
    member = relative if archive_path is None else Path(archive_path)
    if member.is_absolute() or any(part in {"", ".", ".."} for part in member.parts):
        raise PackageError(f"Đường dẫn archive không an toàn: {member}")
    if require_expand_input and not _allowed_input_path(relative):
        raise PackageError(f"Input ngoài allowlist expand: {relative}")
    path = ROOT / relative
    if not path.is_file():
        raise PackageError(f"Thiếu file nguồn {relative}")
    digest = _sha256(path)
    size = path.stat().st_size
    if expected_sha256 is not None and digest != expected_sha256:
        raise PackageError(f"Sai SHA-256 tại {relative}")
    key = member.as_posix()
    record = {
        "path": key,
        "source_path": relative.as_posix(),
        "sha256": digest,
        "bytes": size,
        "origin": origin,
        "origins": [origin],
    }
    previous = files.get(key)
    if previous and previous["sha256"] != digest:
        if not replace_existing:
            raise PackageError(f"Trùng đường dẫn nhưng khác bytes: {key}")
        files[key] = record
        return
    if previous:
        previous["origins"] = sorted(set(previous["origins"] + [origin]))
    else:
        files[key] = record


def _walk_path_hashes(value: object):
    if isinstance(value, dict):
        bound_hashes = value.get("input_hashes")
        if isinstance(bound_hashes, dict):
            for path, digest in bound_hashes.items():
                if (
                    isinstance(path, str)
                    and isinstance(digest, str)
                    and re.fullmatch(r"[0-9a-f]{64}", digest)
                ):
                    yield path, digest
        path = value.get("path")
        digest = value.get("sha256")
        if (
            isinstance(path, str)
            and isinstance(digest, str)
            and re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            yield path, digest
        for child in value.values():
            yield from _walk_path_hashes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_path_hashes(child)


def _add_declared_inputs(files: dict[str, dict], manifest: dict, label: str) -> list[Path]:
    added = []
    for path_text, digest in _walk_path_hashes(manifest):
        relative = _relative_path(path_text, label=label)
        if not _allowed_input_path(relative):
            raise PackageError(f"{label} tham chiếu input ngoài allowlist: {relative}")
        _add_file(
            files,
            relative,
            origin=f"{label}:declared_input",
            expected_sha256=digest,
            require_expand_input=True,
        )
        added.append(ROOT / relative)
    return added


def _verify_content_pointer(files: dict[str, dict]) -> tuple[dict, dict[str, Path]]:
    pointer = _read_json(CONTENT_POINTER, "content_indexes_current")
    if (
        pointer.get("namespace") != "expand"
        or pointer.get("snapshot_cutoff") != LEGAL_AS_OF
        or pointer.get("scope") != "OFFLINE_CONTENT_ARTIFACT_SELECTION"
        or pointer.get("runtime_activated") is not False
    ):
        raise PackageError("content_indexes_current không phải lựa chọn C1 offline expand hợp lệ")

    paths = {
        "corpus_dir": _pointer_path(
            pointer, "corpus_dir", label="corpus", allowed_root="data/processed/expand"
        ),
        "b0_index_dir": _pointer_path(
            pointer, "b0_index_dir", label="B0 index", allowed_root="artifacts/indexes/expand"
        ),
        "c1_index_dir": _pointer_path(
            pointer, "c1_index_dir", label="C1 index", allowed_root="artifacts/indexes/expand"
        ),
        "graph_dir": _pointer_path(
            pointer, "graph_dir", label="graph index", allowed_root="artifacts/indexes/expand"
        ),
        "receipt_path": _pointer_path(
            pointer, "receipt_path", label="import receipt", allowed_root="artifacts/reports/expand"
        ),
        "consumer_verification_receipt_path": _pointer_path(
            pointer,
            "consumer_verification_receipt_path",
            label="consumer verification receipt",
            allowed_root="artifacts/reports/expand",
        ),
    }
    _add_file(
        files,
        CONTENT_POINTER,
        origin="content_pointer:declared_input",
        require_expand_input=True,
    )
    for key, hash_key, label in (
        ("corpus_dir", "corpus_manifest_sha256", "corpus manifest"),
        ("receipt_path", "receipt_sha256", "import receipt"),
        (
            "consumer_verification_receipt_path",
            "consumer_verification_receipt_sha256",
            "consumer verification receipt",
        ),
    ):
        digest = pointer.get(hash_key)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise PackageError(f"Pointer thiếu SHA-256 hợp lệ cho {label}")
        path = ROOT / paths[key]
        if key == "corpus_dir":
            path = path / "manifest.json"
            paths["corpus_manifest"] = paths[key] / "manifest.json"
        _add_file(
            files,
            path,
            origin=f"content_pointer_{label.replace(' ', '_')}:declared_input",
            expected_sha256=digest,
            require_expand_input=True,
        )
        if key != "corpus_dir":
            receipt = _read_json(path, label)
            bindings = {
                "namespace": "expand",
                "snapshot_cutoff": LEGAL_AS_OF,
                "corpus_manifest_sha256": pointer["corpus_manifest_sha256"],
                "c1_index_dir": paths["c1_index_dir"].as_posix(),
                "graph_dir": paths["graph_dir"].as_posix(),
            }
            if key == "receipt_path":
                bindings["corpus_dir"] = paths["corpus_dir"].as_posix()
            if any(receipt.get(name) != value for name, value in bindings.items()):
                raise PackageError(f"{label} không khớp content pointer")
    return pointer, paths


def _verify_runtime_snapshot(
    files: dict[str, dict],
) -> tuple[dict | None, dict, Path | None]:
    if not RUNTIME_POINTER.exists() and not RUNTIME_POINTER.is_symlink():
        source_root = ROOT / "src/labor_law_rag"
        if not source_root.is_dir():
            raise PackageError(f"Thiếu source snapshot hiện hành: {source_root}")
        source_files = sorted(source_root.rglob("*.py"))
        if not source_files:
            raise PackageError("Source snapshot hiện hành không có file Python")
        manifest_files = {}
        for path in [*source_files, GRAPH_CONFIG]:
            relative = _relative_path(path, label="current source snapshot")
            _add_file(
                files,
                path,
                origin="current_source_code_snapshot",
                archive_path=relative,
            )
            record = files[relative.as_posix()]
            manifest_files[relative.as_posix()] = {
                "sha256": record["sha256"],
                "bytes": record["bytes"],
            }
        return (
            None,
            {
                "schema_version": 1,
                "scope": "OFFLINE_C1_CANDIDATE",
                "files": manifest_files,
            },
            None,
        )

    pointer = _read_json(RUNTIME_POINTER, "runtime_current")
    if pointer.get("namespace") != "expand" or pointer.get("snapshot_cutoff") != LEGAL_AS_OF:
        raise PackageError("runtime_current không bind snapshot expand 2026-09-04")
    manifest_path = Path(pointer.get("manifest_path", ""))
    snapshot_path = Path(pointer.get("code_snapshot", ""))
    manifest_rel = _relative_path(manifest_path, label="runtime manifest")
    snapshot_rel = _relative_path(snapshot_path, label="code snapshot")
    _add_file(files, manifest_rel, origin="runtime_pointer:manifest")
    _add_file(files, RUNTIME_POINTER, origin="runtime_pointer")
    manifest_file = ROOT / manifest_rel
    if _sha256(manifest_file) != pointer.get("manifest_sha256"):
        raise PackageError("runtime_current không khớp SHA-256 của code snapshot manifest")
    manifest = _read_json(manifest_file, "code snapshot manifest")
    entries = manifest.get("files")
    if not isinstance(entries, dict) or not entries:
        raise PackageError("Code snapshot manifest thiếu danh sách files")
    for name, record in entries.items():
        member = PurePosixPath(name)
        if member.is_absolute() or any(part in {"", ".", ".."} for part in member.parts):
            raise PackageError(f"Đường dẫn snapshot không an toàn: {name}")
        source = ROOT / snapshot_rel / Path(*member.parts)
        if (
            not source.is_file()
            or source.stat().st_size != record.get("bytes")
            or _sha256(source) != record.get("sha256")
        ):
            raise PackageError(f"Code snapshot sai checksum: {name}")
        _add_file(files, source, origin="verified_runtime_snapshot")
        _add_file(
            files,
            source,
            archive_path=Path(*member.parts),
            origin="snapshot_project_materialization",
            expected_sha256=record["sha256"],
        )
    return pointer, manifest, ROOT / snapshot_rel


def _verify_active_runtime_files(snapshot_manifest: dict) -> None:
    entries = snapshot_manifest.get("files")
    if not isinstance(entries, dict):
        raise PackageError("Runtime snapshot thiếu danh sách file để đối chiếu")
    required = set(OVERLAYS) | {
        GRAPH_CONFIG.relative_to(ROOT).as_posix(),
        "pyproject.toml",
        "scripts/kaggle_qa_server.py",
    }
    frontend = ROOT / "frontend"
    expected_frontend = {name for name in entries if name.startswith("frontend/")}
    actual_frontend = (
        {
            path.relative_to(ROOT).as_posix()
            for path in frontend.rglob("*")
            if path.is_file() or path.is_symlink()
        }
        if frontend.is_dir() and not frontend.is_symlink()
        else set()
    )
    if not frontend.is_dir() or frontend.is_symlink() or actual_frontend != expected_frontend:
        raise PackageError("Cây frontend hiện tại không khớp đường dẫn trong runtime snapshot")
    paths = required | expected_frontend
    if not required.issubset(entries):
        raise PackageError("Runtime snapshot thiếu OVERLAYS/config/script cần thiết")
    for name in paths:
        record = entries[name]
        current = ROOT / Path(*PurePosixPath(name).parts)
        if (
            not isinstance(record, dict)
            or current.is_symlink()
            or not current.is_file()
            or current.stat().st_size != record.get("bytes")
            or _sha256(current) != record.get("sha256")
        ):
            raise PackageError(f"File hiện tại không khớp runtime snapshot: {name}")


def _add_tree(files: dict[str, dict], directory: Path, *, origin: str) -> None:
    relative = _relative_path(directory, label=origin)
    base = ROOT / relative
    if not base.is_dir():
        raise PackageError(f"Thiếu thư mục {origin}: {relative}")
    for path in sorted(base.rglob("*")):
        if path.is_symlink():
            raise PackageError(f"Không chấp nhận symlink trong {origin}: {path}")
        if path.is_file():
            _add_file(files, path, origin=origin)


def _validate_b0_citations(index_dir: Path) -> dict:
    manifest_path = index_dir / "metadata/index_manifest.json"
    manifest = _read_json(manifest_path, "B0 metadata index manifest")
    unit_binding = (manifest.get("inputs") or {}).get("logical_retrieval_units.jsonl")
    if not isinstance(unit_binding, dict) or not isinstance(unit_binding.get("path"), str):
        raise PackageError("B0 metadata manifest thiếu logical units binding")
    units_path = Path(unit_binding["path"])
    if not units_path.is_absolute():
        units_path = ROOT / units_path
    units_path = ROOT / _relative_path(units_path, label="B0 logical units")
    metadata_path = index_dir / "metadata/metadata.jsonl"
    if not units_path.is_file() or not metadata_path.is_file():
        raise PackageError("B0 thiếu logical units hoặc metadata rows")
    metadata_by_id = {}
    with metadata_path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            unit_id = row.get("unit_id")
            if not isinstance(unit_id, str) or unit_id in metadata_by_id:
                raise PackageError("B0 metadata có unit_id thiếu hoặc trùng")
            metadata_by_id[unit_id] = row
    count = 0
    with units_path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            unit = json.loads(line)
            unit_id = unit.get("unit_id")
            metadata = metadata_by_id.get(unit_id)
            document = metadata.get("document") if isinstance(metadata, dict) else None
            structure = metadata.get("structure") if isinstance(metadata, dict) else None
            structure_path = structure.get("path") if isinstance(structure, dict) else None
            provenance = unit.get("provenance")
            raw_url = (
                provenance.get("official_source_url") if isinstance(provenance, dict) else None
            )
            parsed_url = urlsplit(raw_url) if isinstance(raw_url, str) else None
            if (
                not isinstance(metadata, dict)
                or not isinstance(unit.get("unit_id"), str)
                or metadata.get("source_entity_id") != unit.get("source_entity_id")
                or metadata.get("source_entity_id") != unit.get("version_id")
                or not isinstance(document, dict)
                or not isinstance(document.get("title"), str)
                or not document["title"].strip()
                or not isinstance(structure_path, list)
                or len(structure_path) != 1
                or not isinstance(structure_path[0], str)
                or not structure_path[0].startswith("ARTICLE:")
                or not parsed_url
                or parsed_url.scheme not in {"http", "https"}
                or not parsed_url.netloc
                or not isinstance(provenance.get("artifact_id"), str)
                or not provenance["artifact_id"].strip()
                or not isinstance(provenance.get("artifact_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", provenance["artifact_sha256"])
                or not isinstance(provenance.get("artifact_locator"), str)
                or not provenance["artifact_locator"].strip()
            ):
                raise PackageError(f"B0 chưa có citation source-grounded hợp lệ cho unit {unit_id}")
            count += 1
    if count == 0 or count != len(metadata_by_id):
        raise PackageError("B0 logical units và metadata rows không phủ khớp")
    return {
        "units": count,
        "units_sha256": _sha256(units_path),
        "metadata_sha256": _sha256(metadata_path),
    }


def load_public_demo_env(env_path: Path) -> dict[str, str]:
    """Chỉ đọc các khóa cấu hình công khai từ file .env; tuyệt đối bỏ qua mọi API key/token."""
    if not env_path.is_file():
        raise PackageError(f"Không tìm thấy file env cấu hình demo: {env_path}")
    allowed = {"9ROUTER_BASE_URL", "MODEL_DEMO", "MODEL_BALANCE", "MODEL_TEST", "DOMAIN_TUNEL"}
    values: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw = stripped.split("=", 1)
        key = key.strip()
        if key not in allowed:
            continue
        val = raw.strip().strip('"').strip("'")
        if val:
            values[key] = val
    for required in ("9ROUTER_BASE_URL", "MODEL_DEMO", "MODEL_TEST"):
        if required not in values:
            raise PackageError(f"File env thiếu khóa bắt buộc cho luồng 9router: {required}")
    return values


def build_9router_generator_config(public_env: dict[str, str]) -> dict:
    """Dựng mục `generator` 3 chế độ (Flash / Balance / Pro) cho web_qa_config.json; không chứa secret."""
    model_flash = public_env["MODEL_TEST"]
    model_balance = public_env.get("MODEL_BALANCE") or "cx/gpt-6.1-terra"
    model_pro = public_env["MODEL_DEMO"]
    return {
        "backend": "openai_compat",
        "base_url": public_env["9ROUTER_BASE_URL"],
        "base_url_env": "9ROUTER_BASE_URL",
        "api_key_env": "9ROUTER_API_KEY",
        "answer_mode": "extract_then_answer",
        "default_profile": "pro",
        "fallback_profile": "flash",
        "profiles": {
            "flash": {
                "model": model_flash,
                "model_env": "MODEL_TEST",
                "label": "Flash",
                "description": "Phản hồi nhanh, gọn nhẹ",
            },
            "balance": {
                "model": model_balance,
                "model_env": "MODEL_BALANCE",
                "label": "Balance",
                "description": "Cân bằng tốc độ và độ sâu",
            },
            "pro": {
                "model": model_pro,
                "model_env": "MODEL_DEMO",
                "label": "Pro",
                "description": "Phân tích sâu, ưu tiên chất lượng",
            },
        },
    }


def collect_bundle(
    b0_index_dir: Path | None = None,
    *,
    c1_only: bool = False,
    remote_generator: dict | None = None,
    public_domain: str | None = None,
    serve_seconds: int | None = None,
) -> tuple[dict[str, dict], dict]:
    files: dict[str, dict] = {}
    content_pointer, selected = _verify_content_pointer(files)
    pointer, snapshot_manifest, snapshot_dir = _verify_runtime_snapshot(files)
    c1_only = c1_only or (pointer is not None and pointer.get("systems") == ["c1"])
    runtime_selected = pointer is not None and pointer.get("runtime_activated") is True
    if runtime_selected and c1_only and remote_generator is None:
        _verify_active_runtime_files(snapshot_manifest)
    b0_relative = b0_dir = None
    if not c1_only:
        b0_relative = (
            selected["b0_index_dir"]
            if b0_index_dir is None
            else _relative_path(b0_index_dir, label="B0 index")
        )
        if Path("artifacts/indexes/expand") not in b0_relative.parents:
            raise PackageError(f"B0 override ngoài artifacts/indexes/expand: {b0_relative}")
        b0_dir = ROOT / b0_relative
        if not b0_dir.is_dir():
            raise PackageError(f"Không có B0 index: {b0_dir}")
        _add_tree(files, b0_dir, origin="selected_b0_index")
    c1_index = ROOT / selected["c1_index_dir"]
    graph_index = ROOT / selected["graph_dir"]
    _add_tree(files, c1_index, origin="active_c1_index")
    _add_tree(files, graph_index, origin="active_graph_index")
    _add_tree(files, ROOT / "frontend", origin="frontend")
    _add_file(files, GRAPH_CONFIG, origin="active_c1_config")
    _add_file(
        files,
        ROOT / "pyproject.toml",
        origin="project_root_marker",
        archive_path="pyproject.toml",
        replace_existing=True,
    )
    for overlay in OVERLAYS:
        _add_file(
            files,
            ROOT / overlay,
            origin="current_web_qa_overlay",
            archive_path=Path(overlay),
            replace_existing=True,
        )
    manifests = [
        *(sorted(b0_dir.rglob("*manifest.json")) if b0_dir is not None else []),
        *sorted(c1_index.rglob("*manifest.json")),
        graph_index / "manifest.json",
        graph_index / "run.json",
    ]
    visited = set()
    while manifests:
        path = manifests.pop()
        if path in visited or not path.is_file():
            continue
        visited.add(path)
        manifest = _read_json(path, "index input manifest")
        for input_path in _add_declared_inputs(files, manifest, path.name):
            if input_path.suffix == ".json" and (
                "input_manifest" in input_path.name or input_path.name.endswith("manifest.json")
            ):
                manifests.append(input_path)
    b0_relative_text = b0_relative.as_posix() if b0_relative is not None else None
    config = {
        "c1_index_dir": selected["c1_index_dir"].as_posix(),
        "graph_dir": selected["graph_dir"].as_posix(),
        "graph_config_path": "configs/retrieval/c1_full.json",
        "catalog_pointer_path": CONTENT_POINTER.relative_to(ROOT).as_posix(),
        "frontend_dir": "frontend",
        "context_token_budget": 4096,
        "max_new_tokens": 2048,
        "device": None,
        "verifier_device": "cpu",
        "debug_log_path": "/kaggle/working/web_qa_debug.jsonl",
    }
    if c1_only:
        config.update(systems=["c1"], device="cuda:1", max_new_tokens=896)
    else:
        config["b0_index_dir"] = b0_relative_text
    if remote_generator is not None:
        config["generator"] = remote_generator
        config["max_new_tokens"] = 2048
        if c1_only:
            # Không nạp Qwen3-32B-AWQ local nên cuda:0 luôn sẵn dùng cho Dense + Reranker.
            config["device"] = "cuda:0"
    if isinstance(public_domain, str) and public_domain.strip():
        config["public_domain"] = public_domain.strip()
    if serve_seconds is not None:
        if type(serve_seconds) is not int or serve_seconds <= 0:
            raise PackageError("serve_seconds phải là số nguyên dương")
        config["serve_seconds"] = serve_seconds
    if pointer is not None and pointer.get("verifier_policy_path"):
        policy = _pointer_path(
            pointer,
            "verifier_policy_path",
            label="verifier policy",
            allowed_root="artifacts/models/expand",
        )
        digest = pointer.get("verifier_policy_sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise PackageError("Runtime thiếu SHA-256 của verifier policy")
        _add_file(
            files,
            ROOT / policy,
            origin="verified_verifier_policy",
            expected_sha256=digest,
        )
        config["verifier_policy_path"] = policy.as_posix()
    if pointer is not None and runtime_selected and c1_only and remote_generator is None:
        receipt_path = _pointer_path(
            pointer,
            "verification_receipt_path",
            label="runtime verification",
            allowed_root="artifacts/reports/expand",
        )
        digest = pointer.get("verification_receipt_sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise PackageError("Runtime thiếu SHA-256 của verification receipt")
        _add_file(files, ROOT / receipt_path, origin="runtime_verification", expected_sha256=digest)
        verification = _read_json(ROOT / receipt_path, "runtime verification")
        bindings = {
            "namespace": "expand",
            "snapshot_cutoff": LEGAL_AS_OF,
            "status": "C1_RUNTIME_VERIFIED",
            "systems": ["c1"],
            "code_snapshot_manifest_sha256": pointer["manifest_sha256"],
            "c1_index_dir": selected["c1_index_dir"].as_posix(),
            "graph_dir": selected["graph_dir"].as_posix(),
            "verifier_policy_sha256": pointer.get("verifier_policy_sha256"),
            "runtime_parameters": {
                name: config[name]
                for name in (
                    "systems",
                    "context_token_budget",
                    "max_new_tokens",
                    "device",
                    "verifier_device",
                )
            },
        }
        if any(verification.get(name) != value for name, value in bindings.items()):
            raise PackageError("Runtime verification receipt không khớp code/index/graph")
    return files, {
        "scope": "C1_RUNTIME" if runtime_selected and c1_only else "OFFLINE_C1_CANDIDATE",
        "runtime_activated": runtime_selected and c1_only,
        "content_pointer": content_pointer,
        "content_pointer_sha256": _sha256(CONTENT_POINTER),
        "runtime_pointer": pointer,
        "runtime_pointer_sha256": _sha256(RUNTIME_POINTER) if pointer is not None else None,
        "code_snapshot_manifest_sha256": (
            pointer["manifest_sha256"]
            if pointer is not None
            else _sha256_bytes(_json_bytes(snapshot_manifest))
        ),
        "snapshot_manifest": snapshot_manifest,
        "snapshot_dir": snapshot_dir.as_posix() if snapshot_dir is not None else None,
        "source_project_roots": [ROOT.as_posix()],
        "b0_index_dir": b0_relative_text,
        "b0_citation_audit": {"status": "NOT_RUN", "reason": "compatibility_only"},
        "config": config,
    }


def _notebook_source(manifest_sha256: str, source_project_roots: list[str]) -> str:
    return NOTEBOOK_CELL.replace("__EXPECTED_BUNDLE_MANIFEST_SHA256__", manifest_sha256).replace(
        "__EXPECTED_SOURCE_PROJECT_ROOTS__", json.dumps(source_project_roots)
    )


NOTEBOOK_CELL = r"""import hashlib
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

EXPECTED_MANIFEST_SHA256 = "__EXPECTED_BUNDLE_MANIFEST_SHA256__"
EXPECTED_SOURCE_PROJECT_ROOTS = __EXPECTED_SOURCE_PROJECT_ROOTS__
PROJECT_ROOT = Path("/kaggle/working/tlcn")
RUNTIME_PYTHON = Path("/kaggle/temp/web_qa_env/bin/python")
DATASET_ID = "tlcn-web-qa-input-2026-10-03"
CLOUDFLARED_VERSION = "2026.9.3"
CLOUDFLARED_SHA256 = "77e26d8d900e0b8469f416239d14b5f296525fdf79fee6f511ef55609e3fbac2"
SMOKE_QUESTION_CATALOG = {
    "b0": "Theo Điều 21 Bộ luật 45/2019/QH14, hợp đồng lao động phải có những nội dung chủ yếu nào?",
    "c1": "Điểm a khoản 1 Điều 36 Bộ luật 45/2019/QH14 quy định gì?",
}
LEGAL_AS_OF = "2026-09-04"
API_LOG = Path("/kaggle/working/web_qa_api.log")
DEBUG_LOG = Path("/kaggle/working/web_qa_debug.jsonl")
RECEIPT_PATH = Path("/kaggle/working/web_qa_runtime_receipt.json")
started_at = datetime.now(timezone.utc).isoformat()
api_process = None
tunnel_process = None
public_url = None
phase = "bootstrap"
smoke_results = {}
receipt = {
    "scope": "WEB_QA",
    "started_at": started_at,
    "project_root": PROJECT_ROOT.as_posix(),
    "status": "STARTING",
    "smoke": smoke_results,
}


def configured_systems(manifest):
    systems = manifest.get("runtime_config", {}).get("systems", ["b0", "c1"])
    if (
        not isinstance(systems, list)
        or not systems
        or any(
            not isinstance(system, str) or system not in SMOKE_QUESTION_CATALOG
            for system in systems
        )
        or len(set(systems)) != len(systems)
    ):
        raise RuntimeError("Bundle có runtime systems không hợp lệ")
    return systems


def health_ready(health, systems):
    reported = health.get("systems", [])
    return (
        health.get("status") == "ready"
        and isinstance(reported, list)
        and all(isinstance(system, str) for system in reported)
        and set(reported) == set(systems)
    )


def smoke_questions_for(systems):
    return {system: SMOKE_QUESTION_CATALOG[system] for system in systems}


def validate_source_project_roots(source_roots):
    if not isinstance(source_roots, list) or source_roots != EXPECTED_SOURCE_PROJECT_ROOTS:
        raise RuntimeError("source_project_roots không khớp allowlist của notebook")
    for value in source_roots:
        path = Path(value) if isinstance(value, str) else None
        if (
            path is None
            or not path.is_absolute()
            or ".." in path.parts
            or path.as_posix() != value
        ):
            raise RuntimeError("source_project_root phải là đường dẫn tuyệt đối canonical")
    return [Path(value) for value in source_roots]


def install_source_project_aliases(source_roots):
    roots = validate_source_project_roots(source_roots)
    project_root = PROJECT_ROOT.resolve()
    for alias in roots:
        if alias.resolve() == project_root:
            continue
        if alias.exists() or alias.is_symlink():
            raise RuntimeError("source_project_root đã tồn tại và trỏ sang đường dẫn khác")
        alias.parent.mkdir(parents=True, exist_ok=True)
        alias.symlink_to(PROJECT_ROOT, target_is_directory=True)


def report(message, **details):
    print(
        json.dumps(
            {"phase": phase, "message": message, "utc": datetime.now(timezone.utc).isoformat(), **details},
            ensure_ascii=False,
        ),
        flush=True,
    )


def print_api_log_tail():
    if not API_LOG.is_file():
        return
    try:
        tail = API_LOG.read_text(encoding="utf-8", errors="replace")[-8000:]
    except OSError as error:
        print("API_LOG_READ_ERROR=" + str(error), flush=True)
        return
    print("API_LOG_TAIL_BEGIN", flush=True)
    print(tail, flush=True)
    print("API_LOG_TAIL_END", flush=True)


def sha256_stream(stream):
    digest = hashlib.sha256()
    size = 0
    while True:
        block = stream.read(1024 * 1024)
        if not block:
            break
        digest.update(block)
        size += len(block)
    return digest.hexdigest(), size


def sha256_file(path):
    with Path(path).open("rb") as stream:
        return sha256_stream(stream)[0]


def safe_member(name):
    if "\\" in name:
        raise RuntimeError("Bundle có dấu phân cách không an toàn")
    member = PurePosixPath(name)
    if member.is_absolute() or not member.parts or any(part in {"", ".", ".."} for part in member.parts):
        raise RuntimeError("Bundle có đường dẫn không an toàn")
    return member


def find_bundle():
    candidates = list(Path("/kaggle/input").rglob("bundle_manifest.json"))
    for candidate in candidates:
        if sha256_file(candidate) == EXPECTED_MANIFEST_SHA256:
            return candidate
    raise RuntimeError("Không tìm thấy bundle_manifest.json đúng SHA-256")


def validate_manifest(manifest_path):
    if sha256_file(manifest_path) != EXPECTED_MANIFEST_SHA256:
        raise RuntimeError("SHA-256 manifest không khớp notebook")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = manifest.get("files")
    if not isinstance(records, list) or not records:
        raise RuntimeError("Manifest thiếu danh sách file")
    expected = {}
    for record in records:
        name = record.get("path")
        member = safe_member(name)
        if name in expected or type(record.get("bytes")) is not int or record["bytes"] < 0:
            raise RuntimeError("Manifest có path trùng hoặc kích thước sai")
        digest = record.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise RuntimeError("Manifest có SHA-256 sai")
        expected[member.as_posix()] = record
    return manifest, expected


def native_payload_root(manifest_path, expected):
    for candidate in (manifest_path.parent / "payload", manifest_path.parent):
        if all((candidate / Path(*PurePosixPath(name).parts)).is_file() for name in expected):
            return candidate
    return None


def verify_native_tree(base, expected):
    for name, record in expected.items():
        path = base / Path(*PurePosixPath(name).parts)
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("Payload native thiếu file hoặc chứa symlink")
        if path.stat().st_size != record["bytes"] or sha256_file(path) != record["sha256"]:
            raise RuntimeError("Payload native sai checksum: " + name)


def verify_archive(archive_path, manifest, expected):
    archive_record = manifest.get("archive", {})
    if archive_path.stat().st_size != archive_record.get("bytes") or sha256_file(archive_path) != archive_record.get("sha256"):
        raise RuntimeError("payload.zip sai checksum")
    with zipfile.ZipFile(archive_path) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) != len(set(names)) or set(names) != set(expected):
            raise RuntimeError("ZIP không khớp danh sách allowlist")
        for info in infos:
            safe_member(info.filename)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode) or info.is_dir():
                raise RuntimeError("ZIP chứa symlink hoặc thư mục ngoài manifest")
            record = expected[info.filename]
            if info.file_size != record["bytes"]:
                raise RuntimeError("Kích thước ZIP member sai: " + info.filename)
            with archive.open(info) as stream:
                digest, size = sha256_stream(stream)
            if size != record["bytes"] or digest != record["sha256"]:
                raise RuntimeError("SHA-256 ZIP member sai: " + info.filename)


def install_payload(manifest_path, manifest, expected):
    native = native_payload_root(manifest_path, expected)
    archive_path = manifest_path.parent / "payload.zip"
    if native is not None:
        report("Đang xác minh payload đã được Kaggle giải nén")
        verify_native_tree(native, expected)
        source_mode = "native"
    else:
        if not archive_path.is_file():
            raise RuntimeError("Không có payload native hoặc payload.zip")
        report("Đang xác minh archive và từng file payload")
        verify_archive(archive_path, manifest, expected)
        source_mode = "zip"

    if PROJECT_ROOT.exists():
        raise RuntimeError("Project root đích đã tồn tại; dừng để tránh ghi đè")
    parent = PROJECT_ROOT.parent
    parent.mkdir(parents=True, exist_ok=True)
    temporary_root = Path(tempfile.mkdtemp(prefix=".tlcn-web-qa-", dir=parent))
    try:
        if source_mode == "native":
            for name, record in expected.items():
                relative = Path(*PurePosixPath(name).parts)
                target = temporary_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(native / relative, target)
                if target.stat().st_size != record["bytes"] or sha256_file(target) != record["sha256"]:
                    raise RuntimeError("Sai checksum khi materialize: " + name)
        else:
            with zipfile.ZipFile(archive_path) as archive:
                for name, record in expected.items():
                    relative = Path(*PurePosixPath(name).parts)
                    target = temporary_root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(name) as source, target.open("wb") as destination:
                        digest = hashlib.sha256()
                        size = 0
                        while True:
                            block = source.read(1024 * 1024)
                            if not block:
                                break
                            destination.write(block)
                            digest.update(block)
                            size += len(block)
                        if size != record["bytes"] or digest.hexdigest() != record["sha256"]:
                            raise RuntimeError("Sai checksum khi giải nén: " + name)
        os.replace(temporary_root, PROJECT_ROOT)
    except Exception:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise
    return source_mode


def run_pip(*arguments):
    subprocess.run(
        [sys.executable, "-I", "-m", "pip", "--python", str(RUNTIME_PYTHON),
         "--require-virtualenv", *arguments],
        check=True,
    )


def load_runtime_env():
    # Nạp biến môi trường từ file riêng tư demo.env/runtime.env mà không in giá trị secret.
    candidates = []
    for base in (Path("/kaggle/working"), Path("/kaggle/input")):
        if not base.is_dir():
            continue
        for name in ("demo.env", "runtime.env"):
            candidates.extend(sorted(base.rglob(name)))
    loaded_keys = []
    for env_file in candidates:
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, raw = stripped.split("=", 1)
            key = key.strip()
            value = raw.strip().strip('"').strip("'")
            if key and value and not os.environ.get(key):
                os.environ[key] = value
                loaded_keys.append(key)
    if loaded_keys:
        report("Đã nạp biến môi trường từ file cấu hình riêng tư", keys=sorted(set(loaded_keys)))


def install_dependencies(remote_generator=False):
    global phase
    phase = "install"
    report("Đang tạo môi trường Python riêng cho runtime QA")
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(RUNTIME_PYTHON.parent.parent)],
        check=True,
    )
    expected_versions = {
        "torch": "2.6.0+cu124",
        "transformers": "4.51.3",
        "llguidance": "1.3.0",
        "autoawq": "0.2.9",
        "accelerate": "1.6.0",
        "sentencepiece": "0.2.0",
        "safetensors": "0.5.3",
        "huggingface-hub": "0.30.2",
        "sentence-transformers": "5.7.0",
        "fastapi": "0.115.12",
        "uvicorn": "0.34.2",
        "pydantic": "2.11.5",
        "protobuf": "5.29.5",
        "numpy": "2.0.2",
        "scipy": "1.16.3",
        "scikit-learn": "1.6.1",
        "bm25s": "0.3.11",
        "setuptools": "75.8.0",
        "wheel": "0.45.1",
    }
    if remote_generator:
        # Dùng remote generator (9router) cần httpx và không nạp Qwen3-AWQ local, bỏ gói CUDA nặng.
        expected_versions["httpx"] = "0.28.1"
        expected_versions.pop("autoawq", None)
        expected_versions.pop("llguidance", None)
    run_pip("install", "--no-cache-dir", "setuptools==75.8.0", "wheel==0.45.1")
    run_pip(
        "install", "--no-cache-dir", "--index-url",
        "https://download.pytorch.org/whl/cu124", "torch==2.6.0"
    )
    run_pip(
        "install", "--no-cache-dir",
        *(f"{name}=={version}" for name, version in expected_versions.items() if name != "torch"),
    )
    # Kiểm tra trong chính interpreter phục vụ API, không dùng package của notebook nền.
    check_source = (
        "import json, sys, importlib.metadata as metadata\n"
        "import torch\n"
        "assert torch.cuda.is_available() and torch.version.cuda == '12.4', 'CUDA 12.4 required'\n"
        "assert torch.cuda.get_device_capability(0) >= (7, 5), 'GPU capability >= 7.5 required'\n"
        "packages = {name: metadata.version(name) for name in json.loads(sys.argv[1])}\n"
        "gpu = {'cuda': torch.version.cuda, 'devices': ["
        "{'name': torch.cuda.get_device_name(i), 'capability': list(torch.cuda.get_device_capability(i))} "
        "for i in range(torch.cuda.device_count())]}\n"
        "print(json.dumps({'packages': packages, 'gpu': gpu}))\n"
    )
    result = subprocess.run(
        [str(RUNTIME_PYTHON), "-I", "-c", check_source, json.dumps(list(expected_versions))],
        check=True, capture_output=True, text=True,
    )
    runtime = json.loads(result.stdout)
    packages = runtime["packages"]
    mismatches = {
        name: (packages.get(name), expected)
        for name, expected in expected_versions.items()
        if packages.get(name) != expected
    }
    if mismatches:
        raise RuntimeError("Dependency version không khớp stack đã pin: " + repr(mismatches))
    receipt["runtime_packages"] = packages
    receipt["gpu"] = runtime["gpu"]
    receipt["runtime_python"] = str(RUNTIME_PYTHON)
    receipt["runtime_isolation"] = "venv"
    report("Dependency và GPU đã sẵn sàng", packages=packages, gpu=receipt["gpu"])


def get_json(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read()


def ask_local(system, question):
    request_body = {
        "question": question,
        "system": system,
        "legal_as_of": LEGAL_AS_OF,
        "case_facts": [],
    }
    body = json.dumps(request_body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        "http://127.0.0.1:8000/api/ask",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=900) as response:
        result = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError(system + " smoke HTTP không thành công")
    full_response = {"request": request_body, "response": result}
    response_bytes = (
        json.dumps(full_response, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")
    response_path = Path("/kaggle/working/web_qa_smoke_" + system + ".json")
    response_path.write_bytes(response_bytes)
    response_record = {
        "file": response_path.as_posix(),
        "sha256": hashlib.sha256(response_bytes).hexdigest(),
        "response": result,
    }
    receipt.setdefault("smoke_responses", {})[system] = response_record
    if result.get("status") != "ANSWERED" and API_LOG.is_file():
        diagnostics = [line for line in API_LOG.read_text(encoding="utf-8").splitlines()
                       if "QA " + system + ":" in line]
        if diagnostics:
            print("QA_TRACE_" + system.upper() + "=" + diagnostics[-1], flush=True)
    status = result.get("status")
    if (
        status not in {
            "ANSWERED",
            "PARTIAL",
            "INSUFFICIENT_EVIDENCE",
            "NEED_TIME_CLARIFICATION",
            "NEED_CASE_FACT_CLARIFICATION",
            "RUN_FAILURE",
        }
        or result.get("system") != system.upper()
        or not isinstance(result.get("answer"), str)
        or any(not isinstance(result.get(key), list) for key in ("evidence", "citations", "evidence_path"))
        or (status in {"INSUFFICIENT_EVIDENCE", "RUN_FAILURE"} and not result.get("reason_code"))
        or (
            status == "PARTIAL"
            and (
                result.get("coverage") != "PARTIAL"
                or result.get("reason_code")
                not in {"PARTIAL_EVIDENCE", "ANSWER_NOT_VERIFIED_EXCERPTS_ONLY"}
            )
        )
    ):
        raise RuntimeError(system + " smoke sai output contract")
    if status == "RUN_FAILURE":
        raise RuntimeError(system + " smoke gặp lỗi thực thi: " + str(result["reason_code"]))
    citations = result.get("citations")
    if status in {"ANSWERED", "PARTIAL"} and (not citations or not result["answer"].strip()):
        raise RuntimeError(system + " smoke thiếu citation")
    urls = []
    for citation in citations:
        url = citation.get("source_url")
        parsed = urlsplit(url) if isinstance(url, str) else None
        if not parsed or parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RuntimeError(system + " smoke có citation URL không hợp lệ")
        urls.append(url)
    if DEBUG_LOG.is_file():
        stages = []
        with DEBUG_LOG.open(encoding="utf-8") as stream:
            for line in stream:
                event = json.loads(line)
                if event.get("system") != system.upper():
                    continue
                stages.append(event["stage"])
                if event["stage"] in {"MODEL_INPUT", "MODEL_OUTPUT", "VERIFICATION"}:
                    print("QA_DEBUG_EVENT=" + json.dumps(event, ensure_ascii=False), flush=True)
        print("QA_DEBUG_STAGES=" + json.dumps({"system": system.upper(), "stages": stages,
              "file": str(DEBUG_LOG), "sha256": sha256_file(DEBUG_LOG)}, ensure_ascii=False), flush=True)
    return {
        "status": result["status"],
        "citation_count": len(citations),
        "citation_urls": urls,
        "response_file": response_path.as_posix(),
        "response_sha256": response_record["sha256"],
        "answer_sha256": hashlib.sha256(result.get("answer", "").encode("utf-8")).hexdigest(),
    }


def wait_for_api(process, systems):
    global phase
    phase = "health"
    deadline = time.monotonic() + 1800
    last_report = 0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("API dừng trước khi health ready; xem " + str(API_LOG))
        try:
            status, body = get_json("http://127.0.0.1:8000/api/health", timeout=5)
            health = json.loads(body)
            if status == 200 and health_ready(health, systems):
                receipt["health"] = health
                return
        except Exception:
            pass
        elapsed = int(1800 - (deadline - time.monotonic()))
        if elapsed - last_report >= 30:
            last_report = elapsed
            report("API đang nạp pipeline và model", elapsed_seconds=elapsed)
        time.sleep(5)
    raise TimeoutError("API không ready trong 1800 giây")


def start_tunnel(runtime_config=None):
    global phase, public_url, tunnel_process
    phase = "cloudflare"
    report("API ready; đang tải cloudflared")
    binary = Path("/kaggle/working/cloudflared")
    url = "https://github.com/cloudflare/cloudflared/releases/download/2026.9.3/cloudflared-linux-amd64"
    with urllib.request.urlopen(url, timeout=120) as response, binary.open("wb") as output:
        shutil.copyfileobj(response, output)
    if sha256_file(binary) != CLOUDFLARED_SHA256:
        raise RuntimeError("cloudflared SHA-256 không khớp bản pin")
    binary.chmod(0o755)
    runtime_config = runtime_config if isinstance(runtime_config, dict) else {}
    tunnel_token = os.environ.get("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
    custom_domain = (
        os.environ.get("DOMAIN_TUNEL", "").strip()
        or str(runtime_config.get("public_domain") or "").strip()
    )
    if tunnel_token and custom_domain:
        report("Khởi chạy Cloudflare Named Tunnel cho domain riêng", domain=custom_domain)
        tunnel_env = os.environ.copy()
        tunnel_env["TUNNEL_TOKEN"] = tunnel_token
        tunnel_process = subprocess.Popen(
            [
                str(binary),
                "tunnel",
                "--no-autoupdate",
                "--protocol",
                "http2",
                "run",
            ],
            env=tunnel_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        lines = queue.Queue()

        def read_named_output():
            for line in tunnel_process.stdout:
                lines.put(line.rstrip())

        threading.Thread(target=read_named_output, daemon=True).start()
        deadline = time.monotonic() + 120
        registered = False
        while time.monotonic() < deadline:
            if tunnel_process.poll() is not None:
                raise RuntimeError("cloudflared Named Tunnel dừng trước khi kết nối")
            try:
                line = lines.get(timeout=1)
                if "Registered tunnel connection" in line:
                    registered = True
                    break
            except queue.Empty:
                pass
        if not registered:
            raise TimeoutError("cloudflared Named Tunnel chưa kết nối được sau 120 giây")
        public_url = (
            custom_domain
            if custom_domain.startswith(("https://", "http://"))
            else f"https://{custom_domain}"
        ).rstrip("/")
        receipt["tunnel_mode"] = "named"
    else:
        if custom_domain and not tunnel_token:
            report(
                "Thiếu CLOUDFLARE_TUNNEL_TOKEN cho domain riêng; chuyển sang Quick Tunnel",
                domain=custom_domain,
            )
        tunnel_process = subprocess.Popen(
            [
                str(binary),
                "tunnel",
                "--url",
                "http://127.0.0.1:8000",
                "--no-autoupdate",
                "--protocol",
                "http2",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        lines = queue.Queue()

        def read_output():
            for line in tunnel_process.stdout:
                lines.put(line.rstrip())

        threading.Thread(target=read_output, daemon=True).start()
        deadline = time.monotonic() + 180
        pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
        while time.monotonic() < deadline:
            if tunnel_process.poll() is not None:
                raise RuntimeError("cloudflared dừng trước khi tạo URL")
            try:
                line = lines.get(timeout=1)
                match = pattern.search(line)
                if match:
                    public_url = match.group(0)
                    break
            except queue.Empty:
                pass
        if public_url is None:
            raise TimeoutError("Không nhận được URL Cloudflare trong 180 giây")
        receipt["tunnel_mode"] = "quick"
    receipt["public_url"] = public_url
    receipt["public_url_at"] = datetime.now(timezone.utc).isoformat()
    print("PUBLIC_WEB_URL=" + public_url, flush=True)
    report("URL public đã sẵn sàng", url=public_url)
    return time.monotonic()


def verify_public_site(systems):
    global phase
    phase = "public_check"
    deadline = time.monotonic() + 120
    last_error = None
    while time.monotonic() < deadline:
        try:
            status, health_body = get_json(public_url + "/api/health", timeout=20)
            health = json.loads(health_body)
            page_status, page = get_json(public_url + "/", timeout=20)
            if (
                status == 200
                and health_ready(health, systems)
                and page_status == 200
                and b"<!doctype html" in page.lower()
            ):
                receipt["public_health"] = health
                receipt["public_page_status"] = page_status
                return
        except Exception as error:
            last_error = str(error)
        time.sleep(5)
    raise TimeoutError("Public site chưa xác minh được: " + str(last_error))


def save_receipt(status, error=None):
    receipt["status"] = status
    receipt["finished_at"] = datetime.now(timezone.utc).isoformat()
    if error:
        receipt["error"] = str(error)
    if DEBUG_LOG.is_file():
        receipt["debug_log"] = {"path": str(DEBUG_LOG), "sha256": sha256_file(DEBUG_LOG)}
    RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_PATH.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("RUNTIME_RECEIPT=" + str(RECEIPT_PATH), flush=True)


try:
    report("Đang xác minh bundle trước mọi import ứng dụng")
    manifest_path = find_bundle()
    manifest, expected_files = validate_manifest(manifest_path)
    source_mode = install_payload(manifest_path, manifest, expected_files)
    install_source_project_aliases(manifest.get("lineage", {}).get("source_project_roots"))
    runtime_systems = configured_systems(manifest)
    smoke_questions = smoke_questions_for(runtime_systems)
    receipt["bundle_manifest_sha256"] = EXPECTED_MANIFEST_SHA256
    receipt["bundle_archive_sha256"] = manifest["archive"]["sha256"]
    receipt["bundle_source_mode"] = source_mode
    receipt["code_snapshot_manifest_sha256"] = manifest["lineage"]["code_snapshot_manifest_sha256"]
    receipt["input_hashes"] = manifest["lineage"]["input_hashes"]
    receipt["file_count"] = len(expected_files)
    phase = "install"
    report("Bundle đã xác minh và materialize", files=len(expected_files), source_mode=source_mode)
    load_runtime_env()
    runtime_config = manifest.get("runtime_config") or {}
    generator_cfg = runtime_config.get("generator") if isinstance(runtime_config, dict) else None
    is_remote_generator = isinstance(generator_cfg, dict) and generator_cfg.get("backend") == "openai_compat"
    if is_remote_generator:
        key_env = generator_cfg.get("api_key_env") or "LLM_API_KEY"
        if not (os.environ.get(key_env) or os.environ.get("LLM_API_KEY")):
            raise RuntimeError(
                f"Thiếu biến môi trường {key_env} (hoặc LLM_API_KEY); hãy gắn dataset private chứa demo.env"
            )
    install_dependencies(remote_generator=is_remote_generator)
    os.environ["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    os.environ["HF_HOME"] = "/kaggle/temp/web_qa_models"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["PYTHONUNBUFFERED"] = "1"
    config_path = PROJECT_ROOT / "web_qa_config.json"
    if not config_path.is_file():
        raise RuntimeError("Bundle thiếu web_qa_config.json")
    phase = "api_start"
    api_log = API_LOG.open("w", encoding="utf-8")
    api_process = subprocess.Popen(
        [
            str(RUNTIME_PYTHON),
            "-m",
            "labor_law_rag.api.server",
            "--config",
            str(config_path),
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        cwd=PROJECT_ROOT,
        env=os.environ.copy(),
        stdout=api_log,
        stderr=subprocess.STDOUT,
    )
    report("API đã khởi chạy; chờ health ready tối đa 1800 giây")
    print("QA_DEBUG_LOG=" + str(DEBUG_LOG), flush=True)
    wait_for_api(api_process, runtime_systems)
    public_started = start_tunnel(runtime_config)
    verify_public_site(runtime_systems)
    receipt["public_check"] = "HEALTH_AND_FRONTEND_OK"
    phase = "smoke"
    smoke_errors = []
    for system, question in smoke_questions.items():
        report("Đang smoke " + system.upper() + " bằng request thật")
        try:
            smoke_results[system] = ask_local(system, question)
            report(system.upper() + " phản hồi đúng contract", result=smoke_results[system])
        except RuntimeError as error:
            smoke_errors.append(str(error))
            report("Smoke thất bại", system=system, error=str(error))
    if smoke_errors:
        raise RuntimeError("; ".join(smoke_errors))
    receipt["smoke_questions"] = smoke_questions
    receipt["smoke_legal_as_of"] = LEGAL_AS_OF
    receipt["smoke_case_facts"] = []
    receipt["runtime_code_hashes"] = {
        item["path"]: item["sha256"]
        for item in manifest["files"]
        if item["path"].startswith("src/") or item["path"] == "pyproject.toml"
    }
    receipt["model_info"] = receipt.get("health", {}).get("models", {})
    phase = "serving"
    save_receipt("SERVING")
    serve_seconds = int(runtime_config.get("serve_seconds", 3600))
    report(f"WEB_QA đang phục vụ trong {serve_seconds} giây")
    deadline = public_started + serve_seconds
    last_report = 0
    while time.monotonic() < deadline:
        if api_process.poll() is not None or tunnel_process.poll() is not None:
            raise RuntimeError("API hoặc cloudflared dừng trong thời gian phục vụ")
        elapsed = int(time.monotonic() - public_started)
        if elapsed - last_report >= 60:
            last_report = elapsed
            report("WEB_QA vẫn đang phục vụ", elapsed_seconds=elapsed, url=public_url)
        time.sleep(5)
    save_receipt("COMPLETED")
except Exception as error:
    if api_process is not None:
        print_api_log_tail()
    save_receipt("FAILED", error)
    raise
finally:
    for process in (tunnel_process, api_process):
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    if "api_log" in locals():
        api_log.close()
"""


def _write_notebook(path: Path, manifest_sha256: str, source_project_roots: list[str]) -> None:
    cell_source = _notebook_source(manifest_sha256, source_project_roots)
    notebook = {
        "cells": [
            {
                "cell_type": "code",
                "execution_count": None,
                "id": "web-qa-kaggle-runtime",
                "metadata": {},
                "outputs": [],
                "source": cell_source.splitlines(keepends=True),
            }
        ],
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python", "version": "3.11"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    _write_json(path, notebook)
    compile(cell_source, path.name, "exec")


def _zip_payload(path: Path, files: dict[str, dict], generated: dict[str, bytes]) -> dict:
    entries = dict(files)
    for name, content in generated.items():
        entries[name] = {
            "path": name,
            "sha256": _sha256_bytes(content),
            "bytes": len(content),
            "origin": "generated_web_qa_config",
        }
    with zipfile.ZipFile(path, "w", allowZip64=True) as archive:
        for name in sorted(entries):
            record = entries[name]
            if name in generated:
                with archive.open(name, "w") as destination:
                    destination.write(generated[name])
                continue
            source = ROOT / record.get("source_path", name)
            compression = (
                zipfile.ZIP_STORED
                if source.suffix in {".npy", ".index.npy", ".bin", ".safetensors"}
                else zipfile.ZIP_DEFLATED
            )
            info = zipfile.ZipInfo(name)
            info.compress_type = compression
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            with (
                source.open("rb") as input_stream,
                archive.open(info, "w", force_zip64=True) as output,
            ):
                digest = hashlib.sha256()
                size = 0
                while True:
                    block = input_stream.read(1024 * 1024)
                    if not block:
                        break
                    output.write(block)
                    digest.update(block)
                    size += len(block)
                if size != record["bytes"] or digest.hexdigest() != record["sha256"]:
                    raise PackageError(f"File nguồn thay đổi trong lúc đóng gói: {name}")
    return entries


def _build_dataset_metadata(dataset_id: str = DATASET_ID) -> dict:
    return {
        "title": "TLCN WEB_QA B0 C1 private input",
        "id": dataset_id,
        "licenses": [{"name": "other"}],
    }


def _build_kernel_metadata(
    dataset_id: str = DATASET_ID,
    kernel_id: str = KERNEL_ID,
    extra_datasets: list[str] | None = None,
) -> dict:
    sources = [dataset_id, *(item for item in (extra_datasets or []) if item != dataset_id)]
    return {
        "id": kernel_id,
        "title": "TLCN WEB_QA B0 C1",
        "code_file": "tlcn-web-qa-2026-10-03.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": True,
        "machine_shape": "",
        "dataset_sources": sources,
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }


def _package_output_path(output_dir: Path | None) -> Path:
    output = RUN_ROOT / "package" if output_dir is None else output_dir
    relative = _relative_path(output, label="package output")
    if (
        relative.parts[:3] != ("artifacts", "runs", "expand")
        or len(relative.parts) < 5
        or relative.name != "package"
    ):
        raise PackageError("package output phải là artifacts/runs/expand/<run>/package")
    return ROOT / relative


def build_package(
    b0_index_dir: Path | None,
    output_dir: Path | None = None,
    *,
    c1_only: bool = False,
    remote_generator: dict | None = None,
    public_domain: str | None = None,
    serve_seconds: int | None = None,
    secrets_dataset: str | None = None,
) -> Path:
    bundle_options: dict[str, Any] = {
        key: value
        for key, value in (
            ("remote_generator", remote_generator),
            ("public_domain", public_domain),
            ("serve_seconds", serve_seconds),
        )
        if value is not None
    }
    files, lineage = (
        collect_bundle(b0_index_dir, c1_only=True, **bundle_options)
        if c1_only
        else collect_bundle(b0_index_dir, **bundle_options)
    )
    output = _package_output_path(output_dir)
    if output.exists():
        raise PackageError(f"Không ghi đè package đã có: {output}")
    config_bytes = _json_bytes(lineage["config"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".web-qa-package-", dir=output.parent) as temp_name:
        staging = Path(temp_name)
        dataset_dir = staging / "dataset"
        kernel_dir = staging / "kernel"
        dataset_dir.mkdir(parents=True)
        kernel_dir.mkdir(parents=True)
        generated = {"web_qa_config.json": config_bytes}
        if lineage["runtime_pointer"] is None:
            generated["code_snapshot_manifest.json"] = _json_bytes(lineage["snapshot_manifest"])
        entries = _zip_payload(dataset_dir / "payload.zip", files, generated)
        input_hashes = {
            name: record["sha256"]
            for name, record in sorted(entries.items())
            if any(origin.endswith("declared_input") for origin in record.get("origins", []))
            or "active_graph_index" in record["origin"]
            or "active_c1_index" in record["origin"]
            or "selected_b0_index" in record["origin"]
        }
        manifest = {
            "schema_version": 1,
            "scope": "WEB_QA",
            "project_root": KAGGLE_PROJECT_ROOT,
            "snapshot_cutoff": LEGAL_AS_OF,
            "created_at": datetime.now(UTC).isoformat(),
            "files": [
                {key: record[key] for key in ("path", "sha256", "bytes")}
                for _, record in sorted(entries.items())
            ],
            "archive": {
                "path": "payload.zip",
                "sha256": _sha256(dataset_dir / "payload.zip"),
                "bytes": (dataset_dir / "payload.zip").stat().st_size,
            },
            "lineage": {
                "scope": lineage["scope"],
                "runtime_activated": lineage["runtime_activated"],
                "content_pointer_sha256": lineage["content_pointer_sha256"],
                "runtime_pointer_sha256": lineage["runtime_pointer_sha256"],
                "code_snapshot_manifest_sha256": lineage["code_snapshot_manifest_sha256"],
                "source_project_roots": lineage["source_project_roots"],
                "code_snapshot_file_count": len(lineage["snapshot_manifest"]["files"]),
                "b0_index_dir": lineage["b0_index_dir"],
                "b0_citation_audit": lineage["b0_citation_audit"],
                "input_hashes": input_hashes,
                "runtime_files": {
                    name: record["sha256"]
                    for name, record in sorted(entries.items())
                    if name.startswith("src/") or name == "pyproject.toml"
                },
            },
            "runtime_config": lineage["config"],
        }
        _write_json(dataset_dir / "bundle_manifest.json", manifest)
        manifest_sha = _sha256(dataset_dir / "bundle_manifest.json")
        c1_only = lineage["config"].get("systems") == ["c1"]
        dataset_id = "phctontrn/tlcn-c1-runtime-20261016-input" if c1_only else DATASET_ID
        kernel_id = "phctontrn/tlcn-c1-runtime-20261016" if c1_only else KERNEL_ID
        dataset_metadata = _build_dataset_metadata(dataset_id)
        extra_datasets = [secrets_dataset] if secrets_dataset else None
        kernel_metadata = _build_kernel_metadata(
            dataset_id, kernel_id, extra_datasets=extra_datasets
        )
        if c1_only:
            dataset_metadata["title"] = "TLCN C1 runtime private input"
            kernel_metadata["title"] = "TLCN C1 runtime"
        _write_json(dataset_dir / "dataset-metadata.json", dataset_metadata)
        _write_notebook(
            kernel_dir / "tlcn-web-qa-2026-10-03.ipynb",
            manifest_sha,
            lineage["source_project_roots"],
        )
        _write_json(
            kernel_dir / "kernel-metadata.json",
            kernel_metadata,
        )
        output.mkdir()
        try:
            dataset_dir.rename(output / "dataset")
            kernel_dir.rename(output / "kernel")
            receipt = {
                "scope": "WEB_QA",
                "created_at": manifest["created_at"],
                "bundle_manifest_sha256": manifest_sha,
                "bundle_archive_sha256": manifest["archive"]["sha256"],
                "file_count": len(entries),
                "bundle_bytes": manifest["archive"]["bytes"],
                "project_root": KAGGLE_PROJECT_ROOT,
                "b0_index_dir": lineage["b0_index_dir"],
                "b0_citation_audit": lineage["b0_citation_audit"],
                "lineage_scope": lineage["scope"],
                "runtime_activated": lineage["runtime_activated"],
                "runtime_pointer_sha256": lineage["runtime_pointer_sha256"],
                "code_snapshot_manifest_sha256": lineage["code_snapshot_manifest_sha256"],
                "input_hashes": input_hashes,
                "runtime_files": manifest["lineage"]["runtime_files"],
            }
            _write_json(output / "package_receipt.json", receipt)
        except Exception:
            shutil.rmtree(output, ignore_errors=True)
            raise
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Đóng gói runtime WEB_QA B0/C1 cho Kaggle")
    parser.add_argument("--c1-only", action="store_true", help="Chỉ đóng gói runtime C1")
    parser.add_argument(
        "--remote-9router",
        action="store_true",
        help="Dùng generator 9router 2 model (Demo/Test) từ --env-file và tối ưu tốc độ khởi động Kaggle",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=ROOT / ".env",
        help="File .env cục bộ để đọc 9ROUTER_BASE_URL, MODEL_DEMO, MODEL_TEST, DOMAIN_TUNEL (không đọc/ghi key)",
    )
    parser.add_argument(
        "--secrets-dataset",
        help="Slug dataset private trên Kaggle chứa demo.env (ví dụ phctontrn/tlcn-web-demo-env)",
    )
    parser.add_argument(
        "--serve-seconds",
        type=int,
        help="Thời gian phục vụ web trên Kaggle (mặc định 41400 giây = 11,5 giờ khi bật --remote-9router)",
    )
    parser.add_argument(
        "--b0-index-dir",
        type=Path,
        default=DEFAULT_B0,
        help="B0 index compatibility trong artifacts/indexes/expand; mặc định theo content pointer",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help=(
            "thư mục package mới dưới artifacts/runs/expand/<run>/package; "
            "mặc định dùng thư mục WEB_QA hiện tại và từ chối ghi đè"
        ),
    )
    args = parser.parse_args()
    try:
        if args.c1_only and args.b0_index_dir is not None:
            parser.error("--c1-only không nhận --b0-index-dir")
        remote_generator = None
        public_domain = None
        serve_seconds = args.serve_seconds
        if args.remote_9router:
            public_env = load_public_demo_env(args.env_file)
            remote_generator = build_9router_generator_config(public_env)
            public_domain = public_env.get("DOMAIN_TUNEL")
            if serve_seconds is None:
                serve_seconds = 41400
        output = build_package(
            args.b0_index_dir,
            args.output_dir,
            c1_only=args.c1_only,
            remote_generator=remote_generator,
            public_domain=public_domain,
            serve_seconds=serve_seconds,
            secrets_dataset=args.secrets_dataset,
        )
    except PackageError as error:
        parser.error(str(error))
    print(output)


if __name__ == "__main__":
    main()
