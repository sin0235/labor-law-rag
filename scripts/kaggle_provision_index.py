"""Chuẩn bị input và notebook Kaggle cho provision index."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

REPO_URL = "https://github.com/sin0235/labor-law-rag.git"
INPUT_DATASET_ID = "phctontrn/tlcn-c1-provision-input-2026-09-04-2026-10-01"
KERNEL_ID = "phctontrn/tlcn-c1-provision-dense-index-2026-10-01"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
BASE_GIT_SHA = "529b68d3e5f79229ebcb2d8855164e193a25ce7c"
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_SOURCE_PATHS = (
    Path(
        "data/interim/expand/logical_units/2026-09-04/"
        "remediation_2026-09-26_v4/logical_retrieval_units.jsonl"
    ),
    Path("data/interim/expand/logical_units/2026-09-04/remediation_2026-09-26_v4/run.json"),
    Path("data/interim/expand/catalog/2026-09-04/augmented/expanded.json"),
)


class TransferError(ValueError):
    """Lỗi checksum, ZIP hoặc lineage trong gói chạy Kaggle."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _zip_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Kiểm tra toàn bộ tên và loại entry trước khi ghi file nào ra đĩa."""
    members = archive.infolist()
    names: set[str] = set()
    total_size = 0
    max_archive_bytes = 2 * 1024**3
    for info in members:
        name = info.filename
        path = PurePosixPath(name)
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if (
            not name
            or "\\" in name
            or "\x00" in name
            or path.is_absolute()
            or any(part in {"", ".", ".."} for part in path.parts)
            or path.as_posix() != name
            or info.is_dir()
            or (file_type not in {0, stat.S_IFREG})
            or name in names
        ):
            raise TransferError(f"ZIP có entry không an toàn: {name!r}")
        names.add(name)
        total_size += info.file_size
        if total_size > max_archive_bytes:
            raise TransferError("ZIP vượt giới hạn kích thước giải nén")
    for name in names:
        parts = PurePosixPath(name).parts
        if any(PurePosixPath(*parts[:index]).as_posix() in names for index in range(1, len(parts))):
            raise TransferError("ZIP có xung đột file/thư mục")
    return members


def safe_extract_zip(
    archive_path: Path,
    target_dir: Path,
    expected_files: dict[str, dict] | None = None,
) -> dict[str, str]:
    """Giải nén ZIP mới sau khi chặn traversal, symlink và entry lạ."""
    archive_path = Path(archive_path)
    target_dir = Path(target_dir)
    if target_dir.exists() or target_dir.is_symlink():
        raise TransferError("thư mục giải nén phải mới và chưa tồn tại")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = _zip_members(archive)
            names = {info.filename for info in members}
            if expected_files is not None and names != set(expected_files):
                raise TransferError("ZIP không khớp allowlist file")
            target_dir.mkdir(parents=True)
            actual_hashes: dict[str, str] = {}
            for info in members:
                expected = (expected_files or {}).get(info.filename, {})
                expected_size = expected.get("bytes")
                if expected_size is not None and info.file_size != expected_size:
                    raise TransferError(f"kích thước ZIP sai: {info.filename}")
                destination = target_dir.joinpath(*PurePosixPath(info.filename).parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                with archive.open(info) as source, destination.open("xb") as output:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(block)
                        output.write(block)
                actual = digest.hexdigest()
                expected_sha = expected.get("sha256")
                if expected_sha is not None and actual != expected_sha:
                    raise TransferError(f"checksum ZIP sai: {info.filename}")
                actual_hashes[info.filename] = actual
            return actual_hashes
    except (OSError, zipfile.BadZipFile) as error:
        if target_dir.exists():
            shutil.rmtree(target_dir)
        raise TransferError("không đọc hoặc giải nén được ZIP") from error
    except Exception:
        if target_dir.exists():
            shutil.rmtree(target_dir)
        raise


def _copy_verified_tree(
    source_dir: Path,
    target_dir: Path,
    expected_files: dict[str, dict],
) -> dict[str, str]:
    """Sao chép cây Kaggle đã bung sau khi xác minh allowlist và từng checksum."""
    source_dir = Path(source_dir)
    target_dir = Path(target_dir)
    if source_dir.is_symlink() or not source_dir.is_dir():
        raise TransferError("thư mục payload đã bung không hợp lệ")
    for parent in source_dir.parents:
        if parent.is_symlink():
            raise TransferError("đường dẫn payload có thư mục cha là symlink")
        if parent == Path("/kaggle/input"):
            break
    if target_dir.exists() or target_dir.is_symlink():
        raise TransferError("thư mục staging phải mới và chưa tồn tại")

    expected_dirs: set[str] = set()
    for name, record in expected_files.items():
        relative = PurePosixPath(name)
        if (
            not name
            or "\\" in name
            or "\x00" in name
            or relative.is_absolute()
            or any(part in {"", ".", ".."} for part in relative.parts)
            or relative.as_posix() != name
            or not isinstance(record, dict)
            or not isinstance(record.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])
            or type(record.get("bytes")) is not int
            or record["bytes"] < 0
        ):
            raise TransferError(f"allowlist payload không hợp lệ: {name!r}")
        expected_dirs.update(
            PurePosixPath(*relative.parts[:index]).as_posix()
            for index in range(1, len(relative.parts))
        )

    actual_files: set[str] = set()
    actual_dirs: set[str] = set()
    actual_hashes: dict[str, str] = {}
    for current, directory_names, filenames in os.walk(source_dir, followlinks=False):
        current_path = Path(current)
        if current_path.is_symlink() or not stat.S_ISDIR(current_path.lstat().st_mode):
            raise TransferError("payload có thư mục symlink hoặc không phải thư mục")
        relative_current = current_path.relative_to(source_dir).as_posix()
        if relative_current != ".":
            actual_dirs.add(relative_current)
            if relative_current not in expected_dirs:
                raise TransferError(f"payload có thư mục ngoài allowlist: {relative_current}")
        for directory_name in directory_names:
            directory_path = current_path / directory_name
            relative = directory_path.relative_to(source_dir).as_posix()
            mode = directory_path.lstat().st_mode
            if not stat.S_ISDIR(mode) or relative not in expected_dirs:
                raise TransferError(f"payload có thư mục symlink hoặc ngoài allowlist: {relative}")
        for filename in filenames:
            file_path = current_path / filename
            relative = file_path.relative_to(source_dir).as_posix()
            if not stat.S_ISREG(file_path.lstat().st_mode) or relative not in expected_files:
                raise TransferError(
                    f"payload có file không hợp lệ hoặc ngoài allowlist: {relative}"
                )
            record = expected_files[relative]
            if file_path.stat().st_size != record["bytes"]:
                raise TransferError(f"kích thước payload sai: {relative}")
            digest = _sha256_file(file_path)
            if digest != record["sha256"]:
                raise TransferError(f"checksum payload sai: {relative}")
            actual_files.add(relative)
            actual_hashes[relative] = digest

    if actual_files != set(expected_files) or actual_dirs != expected_dirs:
        raise TransferError("payload thiếu file hoặc thư mục trong allowlist")

    try:
        target_dir.mkdir(parents=True)
        for relative in sorted(expected_files):
            source = source_dir.joinpath(*PurePosixPath(relative).parts)
            destination = target_dir.joinpath(*PurePosixPath(relative).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with source.open("rb") as input_stream, destination.open("xb") as output_stream:
                for block in iter(lambda: input_stream.read(1024 * 1024), b""):
                    digest.update(block)
                    output_stream.write(block)
            if digest.hexdigest() != expected_files[relative]["sha256"]:
                raise TransferError(f"payload đổi trong lúc sao chép: {relative}")
        return actual_hashes
    except Exception:
        if target_dir.exists():
            shutil.rmtree(target_dir)
        raise


def _import_verified_provision_module(repo_dir: Path):
    """Nạp provision builder từ đúng src tree đã xác minh của snapshot."""
    import importlib

    repo_dir = Path(repo_dir).resolve()
    src_dir = repo_dir / "src"
    package_init = src_dir / "labor_law_rag" / "__init__.py"
    indexing_init = src_dir / "labor_law_rag" / "indexing" / "__init__.py"
    provision_path = src_dir / "labor_law_rag" / "indexing" / "provision.py"
    if any(
        path.is_symlink() or not path.is_file()
        for path in (
            package_init,
            indexing_init,
            provision_path,
        )
    ):
        raise TransferError("verified code snapshot thiếu package provision")

    sys.path.insert(0, str(src_dir))
    importlib.invalidate_caches()
    module = importlib.import_module("labor_law_rag.indexing.provision")
    if Path(module.__file__).resolve() != provision_path.resolve():
        raise TransferError("provision module được nạp từ ngoài verified code snapshot")
    return module


def _clone_exact_commit(
    repo_dir: Path,
    base_git_sha: str,
    token: str,
    *,
    run=subprocess.run,
) -> None:
    """Clone đúng commit bằng askpass tạm; không đưa token vào argv hay output."""
    repo_dir = Path(repo_dir)
    if not _SHA40.fullmatch(base_git_sha) or not token:
        raise TransferError("thiếu commit hoặc Kaggle secret hợp lệ")
    if repo_dir.exists() or repo_dir.is_symlink():
        raise TransferError("thư mục clone phải mới")
    helper_dir = Path(tempfile.mkdtemp(prefix="tlcn-askpass-"))
    helper = helper_dir / "askpass.sh"
    helper.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        "  *Username*) printf '%s\\n' 'x-access-token' ;;\n"
        "  *) printf '%s\\n' \"$TLCN_GH_TOKEN\" ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    helper.chmod(0o700)
    environment = os.environ.copy()
    environment.update(
        {
            "GIT_ASKPASS": str(helper),
            "GIT_ASKPASS_REQUIRE": "force",
            "GIT_TERMINAL_PROMPT": "0",
            "TLCN_GH_TOKEN": token,
        }
    )
    commands = (
        ["git", "-c", "credential.helper=", "clone", "--no-checkout", REPO_URL, str(repo_dir)],
        [
            "git",
            "-C",
            str(repo_dir),
            "-c",
            "credential.helper=",
            "fetch",
            "--depth=1",
            "origin",
            base_git_sha,
        ],
        [
            "git",
            "-C",
            str(repo_dir),
            "-c",
            "credential.helper=",
            "checkout",
            "--detach",
            base_git_sha,
        ],
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
    )
    try:
        for command in commands:
            try:
                result = run(
                    command,
                    env=environment,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            except (subprocess.CalledProcessError, OSError):
                raise TransferError("clone/fetch/checkout GitHub thất bại") from None
        if result.stdout.strip() != base_git_sha:
            raise TransferError("HEAD sau clone không khớp commit đã khóa")
    finally:
        environment.pop("TLCN_GH_TOKEN", None)
        environment.pop("GIT_ASKPASS", None)
        helper.unlink(missing_ok=True)
        shutil.rmtree(helper_dir, ignore_errors=True)
        token = ""


def _write_zip(path: Path, files: dict[str, Path]) -> None:
    """Tạo ZIP ổn định chỉ từ danh sách file đã chốt."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, source in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 10, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, source.read_bytes())


def _validate_source_names(source_names: set[str]) -> tuple[str, str, str]:
    """Chỉ nhận ba file input trong đúng snapshot `expand`."""
    if len(source_names) != 3 or any(not isinstance(name, str) for name in source_names):
        raise TransferError("source allowlist phải có đúng ba file")

    units_names = [name for name in source_names if name.endswith("/logical_retrieval_units.jsonl")]
    run_names = [name for name in source_names if name.endswith("/run.json")]
    catalog_names = [name for name in source_names if name.endswith("/expanded.json")]
    if len(units_names) != 1 or len(run_names) != 1 or len(catalog_names) != 1:
        raise TransferError("source allowlist sai tên file")

    units_name, run_name, catalog_name = units_names[0], run_names[0], catalog_names[0]
    units = PurePosixPath(units_name)
    run = PurePosixPath(run_name)
    catalog = PurePosixPath(catalog_name)
    units_prefix = ("data", "interim", "expand", "logical_units", "2026-09-04")
    catalog_prefix = ("data", "interim", "expand", "catalog", "2026-09-04")
    stage_pattern = r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}"
    safe_names = all(
        path.as_posix() == name
        and not path.is_absolute()
        and all(part not in {"", ".", ".."} for part in path.parts)
        and "\\" not in name
        and "\x00" not in name
        for name, path in ((units_name, units), (run_name, run), (catalog_name, catalog))
    )
    if (
        not safe_names
        or len(units.parts) != 7
        or units.parts[:5] != units_prefix
        or units.parts[6] != "logical_retrieval_units.jsonl"
        or not re.fullmatch(stage_pattern, units.parts[5])
        or run != units.parent / "run.json"
        or len(catalog.parts) != 7
        or catalog.parts[:5] != catalog_prefix
        or catalog.parts[6] != "expanded.json"
        or not re.fullmatch(stage_pattern, catalog.parts[5])
    ):
        raise TransferError("source allowlist nằm ngoài snapshot expand cho phép")
    return units_name, run_name, catalog_name


def _resolve_source_path(
    repo_root: Path,
    requested_path: Path | None,
    default_path: Path,
    *,
    source_name: str,
) -> Path:
    repo_root = Path(repo_root).resolve()
    path = Path(default_path if requested_path is None else requested_path)
    if ".." in path.parts:
        raise TransferError(f"{source_name} có thành phần đường dẫn không an toàn")
    candidate = path if path.is_absolute() else repo_root / path
    try:
        relative = candidate.relative_to(repo_root)
    except ValueError as error:
        raise TransferError(f"{source_name} phải nằm trong repository") from error

    current = repo_root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise TransferError(f"{source_name} có symbolic link: {current}")
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise TransferError(f"không tìm thấy {source_name}") from error
    if resolved != candidate or not candidate.is_file():
        raise TransferError(f"{source_name} không phải file an toàn trong repository")

    relative_name = relative.as_posix()
    if source_name == "logical units":
        _validate_source_names(
            {
                relative_name,
                (relative.parent / "run.json").as_posix(),
                _SOURCE_PATHS[2].as_posix(),
            }
        )
    else:
        _validate_source_names(
            {
                _SOURCE_PATHS[0].as_posix(),
                _SOURCE_PATHS[1].as_posix(),
                relative_name,
            }
        )
    return relative


def _collect_source_state(
    repo_root: Path,
    units_path: Path | None = None,
    catalog_path: Path | None = None,
) -> tuple[dict, list[dict], dict[str, Path]]:
    from labor_law_rag.indexing.provision import _input_state

    repo_root = Path(repo_root).resolve()
    units_relative = _resolve_source_path(
        repo_root, units_path, _SOURCE_PATHS[0], source_name="logical units"
    )
    catalog_relative = _resolve_source_path(
        repo_root, catalog_path, _SOURCE_PATHS[2], source_name="catalog"
    )
    run_relative = units_relative.parent / "run.json"
    paths = {
        units_relative.as_posix(): repo_root / units_relative,
        run_relative.as_posix(): repo_root / run_relative,
        catalog_relative.as_posix(): repo_root / catalog_relative,
    }
    _validate_source_names(set(paths))
    for path in paths.values():
        if path.is_symlink() or not path.is_file():
            raise TransferError(f"thiếu source input hoặc có symbolic link: {path}")
    units_source, run_source, catalog_source = paths.values()
    run, units, state = _input_state(units_source, catalog_source)
    if run_source.resolve() != state["run_path"].resolve():
        raise TransferError("run.json không nằm cạnh logical units")
    return run, units, paths


def _collect_code_files(repo_root: Path) -> dict[str, Path]:
    files = {"README.md": repo_root / "README.md", "pyproject.toml": repo_root / "pyproject.toml"}
    source_dir = repo_root / "src"
    if source_dir.is_symlink() or not source_dir.is_dir():
        raise TransferError("không tìm thấy src/ an toàn để đóng gói")
    for path in sorted(source_dir.rglob("*.py")):
        if path.is_symlink() or not path.is_file():
            raise TransferError(f"code snapshot có symbolic link: {path}")
        files[path.relative_to(repo_root).as_posix()] = path
    if any(not path.is_file() or path.is_symlink() for path in files.values()):
        raise TransferError("code snapshot thiếu README.md hoặc pyproject.toml")
    return files


def _records(files: dict[str, Path]) -> dict[str, dict]:
    return {
        name: {"sha256": _sha256_file(path), "bytes": path.stat().st_size}
        for name, path in sorted(files.items())
    }


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise TransferError(f"không đọc được {label}") from error
    if not isinstance(value, dict):
        raise TransferError(f"{label} phải là object JSON")
    return value


def _write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def build_input_bundle(
    repo_root: Path,
    input_dir: Path,
    *,
    source_local_git_sha: str,
    units_path: Path | None = None,
    catalog_path: Path | None = None,
) -> dict:
    """Tạo hai ZIP allowlist và manifest input cạnh Kaggle metadata template."""
    repo_root = Path(repo_root).resolve()
    input_dir = Path(input_dir).resolve()
    if not _SHA40.fullmatch(source_local_git_sha):
        raise TransferError("Git SHA trong manifest phải đủ 40 ký tự hex")
    manifest_path = input_dir / "input_manifest.json"
    source_zip = input_dir / "source_bundle.zip"
    code_zip = input_dir / "code_snapshot.zip"
    if any(path.exists() or path.is_symlink() for path in (manifest_path, source_zip, code_zip)):
        raise TransferError("input folder đã có payload; không ghi đè")
    template_path = input_dir / "dataset-metadata.json"
    if not template_path.is_file() or template_path.is_symlink():
        raise TransferError("input folder thiếu Kaggle dataset-metadata.json template")

    run, units, source_paths = _collect_source_state(repo_root, units_path, catalog_path)
    code_paths = _collect_code_files(repo_root)
    source_files = _records(source_paths)
    code_files = _records(code_paths)
    _write_zip(source_zip, source_paths)
    _write_zip(code_zip, code_paths)
    type_counts = Counter(unit["unit_type"] for unit in units)
    units_name, run_name, catalog_name = _validate_source_names(set(source_files))
    source_sha256 = {
        "logical_retrieval_units.jsonl": source_files[units_name]["sha256"],
        "run.json": source_files[run_name]["sha256"],
        "catalog.json": source_files[catalog_name]["sha256"],
    }
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "scope": "CONTENT_INDEX",
        "normative_snapshot_status": "NOT_CERTIFIED",
        "base_git_sha": BASE_GIT_SHA,
        "source_local_git_sha": source_local_git_sha,
        "model_revision": MODEL_REVISION,
        "model": {"name": "BAAI/bge-m3", "revision": MODEL_REVISION},
        "source_bundle": {"file": source_zip.name, "sha256": _sha256_file(source_zip)},
        "source_bundle_sha256": _sha256_file(source_zip),
        "source_sha256": source_sha256,
        "code_snapshot": {"file": code_zip.name, "sha256": _sha256_file(code_zip)},
        "code_snapshot_sha256": _sha256_file(code_zip),
        "source_files": source_files,
        "code_files": code_files,
        "counts": {
            "units": len(units),
            "unit_types": dict(sorted(type_counts.items())),
        },
        "source_uuids": sorted(
            {
                value
                for unit in units
                for value in (
                    (unit.get("provenance") or {}).get("artifact_ids")
                    or [(unit.get("provenance") or {}).get("artifact_id")]
                )
                if isinstance(value, str) and _is_uuid(value)
            }
        ),
        "source_run_uuid": run.get("logical_units_run_id"),
    }
    _write_json(manifest_path, manifest)
    _update_metadata_templates(input_dir)
    _assert_input_directory(input_dir)
    return manifest


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


def _update_metadata_templates(input_dir: Path) -> None:
    dataset_path = input_dir / "dataset-metadata.json"
    dataset = _read_json(dataset_path, "dataset metadata template")
    if dataset.get("id") not in {"phctontrn/INSERT_SLUG_HERE", INPUT_DATASET_ID}:
        raise TransferError("dataset metadata template đã thay đổi ngoài placeholder")
    dataset.update(
        {
            "id": INPUT_DATASET_ID,
            "title": "TLCN C1 provision input 2026-10-01",
            "licenses": [{"name": "other"}],
            "description": (
                "Input nội bộ riêng tư cho content index; không cấp quyền tái phân phối. "
                "Snapshot expand 2026-09-04, trạng thái NOT_CERTIFIED."
            ),
        }
    )
    _write_json(dataset_path, dataset)
    if not 6 <= len(dataset["title"]) <= 50:
        raise TransferError("dataset title phải dài 6–50 ký tự")


def _assert_input_directory(input_dir: Path) -> None:
    expected = {
        "dataset-metadata.json",
        "source_bundle.zip",
        "code_snapshot.zip",
        "input_manifest.json",
    }
    actual = {path.name for path in input_dir.iterdir()}
    if actual != expected or any(path.is_symlink() for path in input_dir.iterdir()):
        raise TransferError("input folder có file ngoài allowlist")


def verify_input_bundle(
    input_dir: Path,
    repo_root: Path,
    units_path: Path | None = None,
    catalog_path: Path | None = None,
) -> tuple[dict, str]:
    """Kiểm tra payload local trước upload/import, kể cả từng member ZIP."""
    input_dir = Path(input_dir).resolve()
    repo_root = Path(repo_root).resolve()
    _assert_input_directory(input_dir)
    manifest_path = input_dir / "input_manifest.json"
    manifest = _read_json(manifest_path, "input manifest")
    manifest_sha = _sha256_file(manifest_path)
    if (
        manifest.get("schema_version") != 1
        or manifest.get("namespace") != "expand"
        or manifest.get("scope") != "CONTENT_INDEX"
        or manifest.get("normative_snapshot_status") != "NOT_CERTIFIED"
        or manifest.get("snapshot_cutoff") != "2026-09-04"
        or manifest.get("model") != {"name": "BAAI/bge-m3", "revision": MODEL_REVISION}
        or manifest.get("model_revision") != MODEL_REVISION
        or manifest.get("base_git_sha") != BASE_GIT_SHA
        or not _SHA40.fullmatch(str(manifest.get("source_local_git_sha")))
    ):
        raise TransferError("input manifest sai schema, scope, model hoặc snapshot")
    _, units, source_paths = _collect_source_state(repo_root, units_path, catalog_path)
    source_records = _records(source_paths)
    units_name, run_name, catalog_name = _validate_source_names(set(source_records))
    code_records_expected = manifest.get("code_files")
    code_member_names = (
        set(code_records_expected) if isinstance(code_records_expected, dict) else set()
    )
    if any(
        name not in {"README.md", "pyproject.toml"}
        and not (name.startswith("src/") and name.endswith(".py"))
        for name in code_member_names
    ):
        raise TransferError("code snapshot có file ngoài allowlist")
    if manifest.get("source_files") != source_records:
        raise TransferError("source input local đã đổi checksum/kích thước")
    expected_source_sha = {
        "logical_retrieval_units.jsonl": source_records[units_name]["sha256"],
        "run.json": source_records[run_name]["sha256"],
        "catalog.json": source_records[catalog_name]["sha256"],
    }
    if manifest.get("source_sha256") != expected_source_sha:
        raise TransferError("source_sha256 manifest không khớp")
    if not isinstance(code_records_expected, dict) or not code_records_expected:
        raise TransferError("input manifest thiếu code file checksums")
    source_zip = input_dir / "source_bundle.zip"
    code_zip = input_dir / "code_snapshot.zip"
    for archive_path, record, expected_files in (
        (source_zip, manifest.get("source_bundle"), source_records),
        (code_zip, manifest.get("code_snapshot"), code_records_expected),
    ):
        if (
            not isinstance(record, dict)
            or record.get("file") != archive_path.name
            or record.get("sha256") != _sha256_file(archive_path)
        ):
            raise TransferError(f"archive checksum không khớp: {archive_path.name}")
        with tempfile.TemporaryDirectory(prefix="tlcn-verify-") as temporary:
            extracted = Path(temporary) / "payload"
            hashes = safe_extract_zip(archive_path, extracted, expected_files)
            if hashes != {name: item["sha256"] for name, item in expected_files.items()}:
                raise TransferError(f"archive member checksums không khớp: {archive_path.name}")
    run = _read_json(source_paths[run_name], "run.json")
    type_counts = dict(sorted(Counter(unit["unit_type"] for unit in units).items()))
    if (
        manifest.get("counts") != {"units": len(units), "unit_types": type_counts}
        or manifest.get("source_uuids")
        != sorted(
            {
                value
                for unit in units
                for value in (
                    (unit.get("provenance") or {}).get("artifact_ids")
                    or [(unit.get("provenance") or {}).get("artifact_id")]
                )
                if isinstance(value, str) and _is_uuid(value)
            }
        )
        or manifest.get("source_run_uuid") != run.get("logical_units_run_id")
        or manifest.get("code_snapshot_sha256") != manifest["code_snapshot"].get("sha256")
        or manifest.get("source_bundle_sha256") != manifest["source_bundle"].get("sha256")
    ):
        raise TransferError("unit counts/source UUIDs/run ID sai input manifest")
    return manifest, manifest_sha


def _runtime_cell(input_manifest_sha: str, source_names: set[str] | None = None) -> str:
    """Sinh code cell tự chứa từ snapshot có checksum đã xác minh."""
    if source_names is None:
        source_names = {path.as_posix() for path in _SOURCE_PATHS}
    imports = """import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

MODEL_REVISION = \"5617a9f61b028005a4858fdac845db406aefb181\"
BASE_GIT_SHA = \"529b68d3e5f79229ebcb2d8855164e193a25ce7c\"
_SHA40 = re.compile(r\"^[0-9a-f]{40}$\")
"""
    _validate_source_names(source_names)
    imports += f"EXPECTED_INPUT_MANIFEST_SHA256 = {input_manifest_sha!r}\n"
    imports += f"EXPECTED_SOURCE_NAMES = set({tuple(sorted(source_names))!r})\n\n"
    helpers = "\n\n".join(
        inspect.getsource(function)
        for function in (
            TransferError,
            _sha256_file,
            _zip_members,
            safe_extract_zip,
            _copy_verified_tree,
            _import_verified_provision_module,
            _validate_source_names,
        )
    )
    body = r"""start = time.monotonic()
input_candidates = [
    path.parent
    for path in Path("/kaggle/input").rglob("input_manifest.json")
    if path.is_file() and not path.is_symlink()
    and _sha256_file(path) == EXPECTED_INPUT_MANIFEST_SHA256
]
if len(input_candidates) != 1:
    raise RuntimeError("Pinned Kaggle input manifest not found uniquely")
INPUT_DATASET_DIR = input_candidates[0]
manifest_path = INPUT_DATASET_DIR / "input_manifest.json"
if _sha256_file(manifest_path) != EXPECTED_INPUT_MANIFEST_SHA256:
    raise RuntimeError("Input manifest checksum mismatch")
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
if (manifest.get("scope") != "CONTENT_INDEX"
        or manifest.get("normative_snapshot_status") != "NOT_CERTIFIED"
        or manifest.get("namespace") != "expand"
        or manifest.get("snapshot_cutoff") != "2026-09-04"
        or manifest.get("base_git_sha") != BASE_GIT_SHA
        or manifest.get("model_revision") != MODEL_REVISION
        or (manifest.get("model") or {}).get("revision") != MODEL_REVISION):
    raise RuntimeError("Input lineage or pinned configuration mismatch")
source_file_records = manifest["source_files"]
code_file_records = manifest["code_files"]
if set(source_file_records) != EXPECTED_SOURCE_NAMES:
    raise RuntimeError("Source file allowlist mismatch")
units_name, run_name, catalog_name = _validate_source_names(set(source_file_records))
if any(name not in {"README.md", "pyproject.toml"}
       and not (name.startswith("src/") and name.endswith(".py"))
       for name in code_file_records):
    raise RuntimeError("Code snapshot allowlist mismatch")
expected_source_sha = {
    "logical_retrieval_units.jsonl": source_file_records[units_name]["sha256"],
    "run.json": source_file_records[run_name]["sha256"],
    "catalog.json": source_file_records[catalog_name]["sha256"],
}
if manifest.get("source_sha256") != expected_source_sha:
    raise RuntimeError("Pinned source checksums mismatch")
for archive_key in ("source_bundle", "code_snapshot"):
    archive_record = manifest[archive_key]
    if archive_record["file"] != f"{archive_key}.zip":
        raise RuntimeError(f"{archive_key} filename mismatch")
    if not isinstance(archive_record.get("sha256"), str):
        raise RuntimeError(f"{archive_key} checksum missing")
if manifest.get("source_bundle_sha256") != manifest["source_bundle"]["sha256"]:
    raise RuntimeError("Source bundle SHA mismatch")
if manifest.get("code_snapshot_sha256") != manifest["code_snapshot"]["sha256"]:
    raise RuntimeError("Code snapshot SHA mismatch")
source_zip = INPUT_DATASET_DIR / manifest["source_bundle"]["file"]
code_zip = INPUT_DATASET_DIR / manifest["code_snapshot"]["file"]
source_tree = INPUT_DATASET_DIR / "source_bundle"
code_tree = INPUT_DATASET_DIR / "code_snapshot"
zip_layout = (source_zip.exists() or source_zip.is_symlink()) and (code_zip.exists() or code_zip.is_symlink())
tree_layout = (source_tree.exists() or source_tree.is_symlink()) and (code_tree.exists() or code_tree.is_symlink())
if zip_layout and not tree_layout:
    input_layout = "zip_archive"
elif tree_layout and not zip_layout:
    input_layout = "native_extracted"
else:
    raise RuntimeError("Kaggle input layout is missing, mixed, or ambiguous")

with tempfile.TemporaryDirectory(prefix="tlcn-input-", dir="/kaggle/working") as temp_name:
    temp_root = Path(temp_name)
    source_stage = temp_root / "source"
    code_stage = temp_root / "code"
    if input_layout == "zip_archive":
        for archive_path, record in (
            (source_zip, manifest["source_bundle"]),
            (code_zip, manifest["code_snapshot"]),
        ):
            if archive_path.is_symlink() or not archive_path.is_file():
                raise RuntimeError("Kaggle ZIP input is not a regular file")
            if _sha256_file(archive_path) != record["sha256"]:
                raise RuntimeError("Kaggle ZIP checksum mismatch")
        source_hashes = safe_extract_zip(source_zip, source_stage, source_file_records)
        code_hashes = safe_extract_zip(code_zip, code_stage, code_file_records)
        member_validation = "zip_sha256_and_member_sha256"
    else:
        source_hashes = _copy_verified_tree(source_tree, source_stage, source_file_records)
        code_hashes = _copy_verified_tree(code_tree, code_stage, code_file_records)
        member_validation = "extracted_tree_allowlist_size_and_sha256"
    if source_hashes != {name: value["sha256"] for name, value in source_file_records.items()}:
        raise RuntimeError("Source members checksum mismatch")
    if code_hashes != {name: value["sha256"] for name, value in code_file_records.items()}:
        raise RuntimeError("Code members checksum mismatch")
    repo_dir = Path("/kaggle/working/repo")
    if repo_dir.exists() or repo_dir.is_symlink():
        raise RuntimeError("Verified source directory must be fresh")
    repo_dir.mkdir()
    for source_name in source_file_records:
        destination = repo_dir / source_name
        if destination.exists() or destination.is_symlink():
            raise RuntimeError("Verified source destination unexpectedly exists")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_stage / source_name, destination)
    shutil.copytree(code_stage / "src", repo_dir / "src")
    for name in ("pyproject.toml", "README.md"):
        shutil.copyfile(code_stage / name, repo_dir / name)

def run_quiet(command, *, cwd):
    try:
        subprocess.run(command, cwd=cwd, check=True, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True)
    except Exception:
        raise RuntimeError("Pinned runtime dependency setup failed") from None

import torch
if not torch.cuda.is_available():
    raise RuntimeError("Kaggle runtime has no CUDA GPU")
torch_version = torch.__version__
torch_distribution_version = importlib.metadata.version("torch")
gpu_name = torch.cuda.get_device_name(0)
run_quiet([sys.executable, "-m", "pip", "install", "--upgrade-strategy",
           "only-if-needed", "-e", ".[dense]", "bm25s",
           f"torch=={torch_distribution_version}"], cwd=repo_dir)
from sentence_transformers import SentenceTransformer
if torch.__version__ != torch_version or not torch.cuda.is_available():
    raise RuntimeError("Dependency setup changed the Kaggle CUDA PyTorch runtime")
print(json.dumps({"status": "GPU_READY", "gpu": gpu_name,
                  "base_git_sha_provenance": manifest["base_git_sha"],
                  "model_revision": MODEL_REVISION},
                 sort_keys=True))

provision_module = _import_verified_provision_module(repo_dir)
build_provision_indexes = provision_module.build_provision_indexes
units_path = repo_dir / units_name
catalog_path = repo_dir / catalog_name
output_dir = repo_dir / "artifacts/indexes/expand/2026-09-04/c1/gpu-2026-10-01"
bundle = build_provision_indexes(units_path, catalog_path, output_dir,
                                 model_revision=MODEL_REVISION)
if bundle.get("status") != "SUCCEEDED" or bundle.get("scope") != "CONTENT_INDEX":
    raise RuntimeError("Provision index did not complete")
if bundle.get("source", {}).get("run.json", {}).get("run_id") != manifest["source_run_uuid"]:
    raise RuntimeError("Provision index source run UUID mismatch")

output_dir_path = Path("/kaggle/working/provision-output")
if output_dir_path.exists():
    raise RuntimeError("Output folder must be fresh")
output_dir_path.mkdir()
archive_path = output_dir_path / "provision_c1_bundle.zip"
with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for path in sorted(output_dir.rglob("*")):
        if path.is_file():
            archive.write(path, path.relative_to(output_dir).as_posix())
archive_sha = _sha256_file(archive_path)
dense_manifest_path = output_dir / "dense/dense_manifest.json"
receipt = {
    "schema_version": 1,
    "status": "SUCCEEDED",
    "scope": "CONTENT_INDEX",
    "normative_snapshot_status": "NOT_CERTIFIED",
    "input_manifest_sha256": EXPECTED_INPUT_MANIFEST_SHA256,
    "source_bundle_sha256": manifest["source_bundle_sha256"],
    "code_snapshot_sha256": manifest["code_snapshot_sha256"],
    "input_layout": input_layout,
    "archive_sha256_verified": input_layout == "zip_archive",
    "member_validation": member_validation,
    "verified_source_files": manifest["source_sha256"],
    "verified_code_file_count": len(code_file_records),
    "base_git_sha": BASE_GIT_SHA,
    "source_local_git_sha": manifest["source_local_git_sha"],
    "source_units_sha256": manifest["source_sha256"]["logical_retrieval_units.jsonl"],
    "source_run_uuid": manifest["source_run_uuid"],
    "model_revision": MODEL_REVISION,
    "gpu": gpu_name,
    "archive_sha256": archive_sha,
    "provision_manifest_sha256": _sha256_file(output_dir / "provision_manifest.json"),
    "dense_manifest_sha256": _sha256_file(dense_manifest_path),
    "dense_vector_sha256": _sha256_file(output_dir / "dense/embeddings.npy"),
    "dense_mapping_sha256": _sha256_file(output_dir / "dense/row_id_to_unit_id.json"),
    "unit_count": bundle["counts"]["units"],
    "vector_count": bundle["counts"]["dense_vectors"],
    "elapsed_seconds": round(time.monotonic() - start, 3),
}
(output_dir_path / "kaggle_run_receipt.json").write_text(
    json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    encoding="utf-8")
print(json.dumps({"status": "SUCCEEDED", "units": receipt["unit_count"],
                  "vectors": receipt["vector_count"], "archive_sha256": archive_sha,
                  "model_revision": MODEL_REVISION}, sort_keys=True))
"""
    return imports + helpers + "\n\n" + body


def build_notebook(kernel_dir: Path, input_manifest_path: Path) -> tuple[Path, Path]:
    kernel_dir = Path(kernel_dir)
    kernel_metadata_path = kernel_dir / "kernel-metadata.json"
    metadata = _read_json(kernel_metadata_path, "kernel metadata template")
    if metadata.get("id") not in {"phctontrn/INSERT_KERNEL_SLUG_HERE", KERNEL_ID}:
        raise TransferError("kernel metadata template đã thay đổi ngoài placeholder")
    if metadata.get("id") == KERNEL_ID and (
        metadata.get("dataset_sources") != [INPUT_DATASET_ID]
        or metadata.get("code_file") != "tlcn-c1-provision-dense-2026-10-01.ipynb"
        or metadata.get("enable_gpu") is not True
        or metadata.get("is_private") is not True
    ):
        raise TransferError("kernel metadata đã có giá trị không khớp artifact này")
    notebook_name = "tlcn-c1-provision-dense-2026-10-01.ipynb"
    notebook_path = kernel_dir / notebook_name
    if notebook_path.exists() or notebook_path.is_symlink():
        raise TransferError("notebook đã tồn tại; không ghi đè")
    manifest_sha = _sha256_file(input_manifest_path)
    input_manifest = _read_json(input_manifest_path, "input manifest")
    source_files = input_manifest.get("source_files")
    if not isinstance(source_files, dict):
        raise TransferError("input manifest thiếu source_files")
    _validate_source_names(set(source_files))
    cell = _runtime_cell(manifest_sha, set(source_files))
    notebook = {
        "cells": [
            {
                "cell_type": "code",
                "execution_count": None,
                "id": "build-c1-provision-index",
                "metadata": {},
                "outputs": [],
                "source": cell.splitlines(keepends=True),
            }
        ],
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    compile(cell, notebook_name, "exec")
    notebook_path.write_text(json.dumps(notebook, ensure_ascii=False, indent=2) + "\n")
    metadata.update(
        {
            "id": KERNEL_ID,
            "title": "TLCN C1 Provision Dense Index | 2026-10-01",
            "code_file": notebook_name,
            "language": "python",
            "kernel_type": "notebook",
            "is_private": True,
            "enable_gpu": True,
            "enable_tpu": False,
            "enable_internet": True,
            "dataset_sources": [INPUT_DATASET_ID],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }
    )
    _write_json(kernel_metadata_path, metadata)
    return notebook_path, kernel_metadata_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser("prepare", help="tạo input, notebook và metadata Kaggle")
    prepare.add_argument("--input-dir", type=Path, required=True)
    prepare.add_argument("--kernel-dir", type=Path, required=True)
    prepare.add_argument("--repo-root", type=Path, default=Path.cwd())
    prepare.add_argument("--source-local-git-sha", required=True)
    prepare.add_argument("--units-path", type=Path)
    prepare.add_argument("--catalog-path", type=Path)
    args = parser.parse_args(argv)
    manifest = build_input_bundle(
        args.repo_root,
        args.input_dir,
        source_local_git_sha=args.source_local_git_sha,
        units_path=args.units_path,
        catalog_path=args.catalog_path,
    )
    verify_input_bundle(args.input_dir, args.repo_root, args.units_path, args.catalog_path)
    notebook, metadata = build_notebook(args.kernel_dir, args.input_dir / "input_manifest.json")
    print(
        json.dumps(
            {
                "input_manifest": (args.input_dir / "input_manifest.json").as_posix(),
                "source_bundle_sha256": manifest["source_bundle_sha256"],
                "code_snapshot_sha256": manifest["code_snapshot_sha256"],
                "unit_count": manifest["counts"]["units"],
                "source_uuid_count": len(manifest["source_uuids"]),
                "notebook": notebook.as_posix(),
                "kernel_metadata": metadata.as_posix(),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
