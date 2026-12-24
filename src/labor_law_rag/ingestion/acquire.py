"""Thu thập các tệp nguồn chính thức bất biến từ danh mục JSON có phiên bản."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import mimetypes
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import UTC, date, datetime
from email.message import Message
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from labor_law_rag.parsing.source_text import visible_html_text

_ID_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_CHUNK_SIZE = 1024 * 1024
_MANIFEST_CHECKPOINT_EVERY = 100
_MANIFEST_SCHEMA_VERSION = 3
_MANIFEST_STATUSES = frozenset({"SUCCEEDED", "PARTIAL", "INTERRUPTED"})
_CATALOG_STAGES = frozenset({"SEED", "EXPANDED"})
_TIMEZONE = "Asia/Ho_Chi_Minh"
_USER_AGENT = "vietnamese-labor-law-rag-acquisition/1"
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_DOCUMENT_KEY_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:bộ\s+luật|luật|nghị\s+quyết|nghị\s+định|thông\s+tư|quyết\s+định|chỉ\s+thị|pháp\s+lệnh|văn\s+bản(?:\s+hợp\s+nhất)?)"
    r"(?:\s+(?:số|kèm\s+theo\s+quyết\s+định\s+số))?"
    r"|"
    r"số"
    r")"
    r"[:.\s-]*",
    re.IGNORECASE,
)


class AcquisitionValidationError(ValueError):
    """Một tệp nguồn hoặc danh mục vi phạm hợp đồng thu thập đã khai báo."""


class _AttemptFailure(Exception):
    def __init__(self, error: BaseException, quarantine_path: Path | None):
        super().__init__(str(error))
        self.error = error
        self.quarantine_path = quarantine_path


class _EntryFailure(Exception):
    def __init__(self, error: BaseException, run: dict):
        super().__init__(str(error))
        self.error = error
        self.run = run


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


urlopen = build_opener(_NoRedirectHandler()).open


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _validate_cutoff(snapshot_cutoff: str) -> None:
    try:
        cutoff = date.fromisoformat(snapshot_cutoff)
    except ValueError as error:
        raise AcquisitionValidationError("snapshot_cutoff must use YYYY-MM-DD") from error
    # snapshot_cutoff là ngày lịch dùng để khóa corpus; retrieved_at vẫn ghi UTC.
    if cutoff > datetime.now().astimezone().date():
        raise AcquisitionValidationError("snapshot_cutoff must not be in the future")


def _host_allowed(host: str, allowed_hosts: list[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(
        host == pattern.lower() or (pattern.startswith("*.") and host.endswith(pattern[1:].lower()))
        for pattern in allowed_hosts
    )


def _validate_url(url: str, allowed_hosts: list[str]) -> None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AcquisitionValidationError("url must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password:
        raise AcquisitionValidationError("credentials must not be embedded in the URL")
    if not _host_allowed(parsed.hostname, allowed_hosts):
        raise AcquisitionValidationError(f"host is not allowed: {parsed.hostname}")


def _positive_number(value: object, field: str, *, allow_zero: bool = False) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise AcquisitionValidationError(f"{field} must be numeric")
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise AcquisitionValidationError(f"{field} must be positive")


def _positive_integer(value: object, field: str, *, allow_zero: bool = False) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise AcquisitionValidationError(f"{field} must be an integer")
    if value < 0 or (value == 0 and not allow_zero):
        raise AcquisitionValidationError(f"{field} must be positive")


def validate_catalog(catalog: dict) -> dict:
    """Xác thực và trả về danh mục mà không thực hiện thao tác ghi mạng hoặc ghi đĩa."""

    if not isinstance(catalog, dict) or catalog.get("schema_version") != 2:
        raise AcquisitionValidationError("catalog schema_version must be 2")
    catalog_stage = catalog.get("catalog_stage")
    if catalog_stage not in _CATALOG_STAGES:
        raise AcquisitionValidationError("catalog_stage must be SEED or EXPANDED")
    snapshot_cutoff = catalog.get("snapshot_cutoff")
    if not isinstance(snapshot_cutoff, str):
        raise AcquisitionValidationError("catalog snapshot_cutoff is required")
    _validate_cutoff(snapshot_cutoff)

    lineage = catalog.get("catalog_lineage")
    if not isinstance(lineage, dict):
        raise AcquisitionValidationError("catalog_lineage is required")
    if not isinstance(lineage.get("scope_config_sha256"), str):
        raise AcquisitionValidationError("scope_config_sha256 is required")
    if catalog_stage == "EXPANDED":
        for field in ("parent_catalog_sha256", "verified_relation_queue_sha256"):
            if not isinstance(lineage.get(field), str):
                raise AcquisitionValidationError(f"{field} is required")
    sources = catalog.get("sources")
    artifacts = catalog.get("artifacts")
    if not isinstance(sources, dict) or not sources:
        raise AcquisitionValidationError("catalog sources must be a non-empty object")
    if not isinstance(artifacts, list) or not artifacts:
        raise AcquisitionValidationError("catalog artifacts must be a non-empty array")

    for source, policy in sources.items():
        if not isinstance(source, str) or not _ID_RE.fullmatch(source):
            raise AcquisitionValidationError(f"invalid source ID: {source!r}")
        if not isinstance(policy, dict):
            raise AcquisitionValidationError(f"source policy must be an object: {source}")
        for field in ("source_url", "access", "license"):
            if not isinstance(policy.get(field), str) or not policy[field]:
                raise AcquisitionValidationError(f"{field} is required for source: {source}")
        allowed_hosts = policy.get("allowed_hosts")
        if (
            not isinstance(allowed_hosts, list)
            or not allowed_hosts
            or not all(isinstance(host, str) and host for host in allowed_hosts)
        ):
            raise AcquisitionValidationError(f"allowed_hosts is required for source: {source}")
        _validate_url(policy["source_url"], allowed_hosts)
        if (
            "revision" in policy
            and policy["revision"] is not None
            and not isinstance(policy["revision"], str)
        ):
            raise AcquisitionValidationError(f"revision must be a string or null: {source}")
        limitations = policy.get("limitations")
        if not isinstance(limitations, list) or not all(
            isinstance(item, str) and item for item in limitations
        ):
            raise AcquisitionValidationError(f"limitations must be a string array: {source}")
        if "max_bytes" in policy:
            _positive_integer(policy["max_bytes"], f"sources.{source}.max_bytes")
        if "timeout" in policy:
            _positive_number(policy["timeout"], f"sources.{source}.timeout")
        if "request_delay_seconds" in policy:
            _positive_number(
                policy["request_delay_seconds"],
                f"sources.{source}.request_delay_seconds",
                allow_zero=True,
            )

    artifacts_by_key: dict[str, dict] = {}
    for index, artifact in enumerate(artifacts):
        prefix = f"artifacts[{index}]"
        if not isinstance(artifact, dict):
            raise AcquisitionValidationError(f"{prefix} must be an object")
        artifact_key = artifact.get("artifact_key")
        source = artifact.get("source")
        url = artifact.get("url")
        if not isinstance(artifact_key, str) or not _ID_RE.fullmatch(artifact_key):
            raise AcquisitionValidationError(f"{prefix}.artifact_key is invalid")
        if artifact_key in artifacts_by_key:
            raise AcquisitionValidationError(f"duplicate artifact_key: {artifact_key}")
        artifacts_by_key[artifact_key] = artifact
        if source not in sources:
            raise AcquisitionValidationError(f"unknown source for {artifact_key}: {source}")
        if not isinstance(url, str):
            raise AcquisitionValidationError(f"url is required for {artifact_key}")
        _validate_url(url, sources[source]["allowed_hosts"])

        for field in ("source_id", "document_key"):
            if not isinstance(artifact.get(field), str) or not artifact[field].strip():
                raise AcquisitionValidationError(f"{prefix}.{field} is required")
        if artifact.get("catalog_stage") != catalog_stage:
            raise AcquisitionValidationError(f"{prefix}.catalog_stage mismatch")
        allowed_statuses = {"CANDIDATE"} if catalog_stage == "SEED" else {"CANDIDATE", "VERIFIED"}
        if artifact.get("selection_verification_status") not in allowed_statuses:
            raise AcquisitionValidationError(
                f"{prefix}.catalog_stage and selection_verification_status mismatch"
            )
        for field in (
            "catalog_stage",
            "selection_verification_status",
            "role",
            "locator",
            "selection_reason",
            "related_via",
            "required_companion_artifact_key",
        ):
            if field in artifact and not isinstance(artifact[field], str):
                raise AcquisitionValidationError(f"{prefix}.{field} must be a string")
        for field in ("expected_media_types", "required_json_paths", "required_text"):
            if field in artifact and (
                not isinstance(artifact[field], list)
                or not all(isinstance(item, str) and item for item in artifact[field])
            ):
                raise AcquisitionValidationError(f"{prefix}.{field} must be a string array")
        for field in ("min_bytes", "max_bytes"):
            if field in artifact:
                _positive_integer(artifact[field], f"{prefix}.{field}")
        if "timeout" in artifact:
            _positive_number(artifact["timeout"], f"{prefix}.timeout")
        if artifact.get("min_bytes", 1) > artifact.get(
            "max_bytes", sources[source].get("max_bytes", 100 * 1024 * 1024)
        ):
            raise AcquisitionValidationError(f"min_bytes exceeds max_bytes for {artifact_key}")
        expected_sha256 = artifact.get("expected_sha256")
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str) or not _SHA256_RE.fullmatch(expected_sha256)
        ):
            raise AcquisitionValidationError(f"invalid expected_sha256 for {artifact_key}")
        expected_magic_hex = artifact.get("expected_magic_hex")
        if expected_magic_hex is not None and (
            not isinstance(expected_magic_hex, str)
            or not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", expected_magic_hex)
        ):
            raise AcquisitionValidationError(f"invalid expected_magic_hex for {artifact_key}")

    for artifact_key, artifact in artifacts_by_key.items():
        companion_key = artifact.get("required_companion_artifact_key")
        if companion_key is None:
            continue
        companion = artifacts_by_key.get(companion_key)
        if companion is None:
            raise AcquisitionValidationError(
                f"required companion artifact is missing for {artifact_key}: {companion_key}"
            )
        if companion["document_key"] != artifact["document_key"]:
            raise AcquisitionValidationError(
                f"required companion artifact has another document_key: {companion_key}"
            )
    return catalog


def load_catalog(path: str | Path) -> tuple[dict, str]:
    data = Path(path).read_bytes()
    try:
        catalog = json.loads(data)
    except json.JSONDecodeError as error:
        raise AcquisitionValidationError(f"invalid JSON catalog: {path}") from error
    return validate_catalog(catalog), hashlib.sha256(data).hexdigest()


def _suffix(url: str, media_type: str, content_disposition: str | None) -> str:
    candidates: list[str] = []
    if content_disposition:
        message = Message()
        message["content-disposition"] = content_disposition
        if filename := message.get_filename():
            candidates.append(Path(filename).suffix.lower())
    candidates.append(Path(urlsplit(url).path).suffix.lower())
    for suffix in candidates:
        if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
            return suffix
    return mimetypes.guess_extension(media_type) or ".bin"


def _load_manifest(
    path: Path,
    snapshot_cutoff: str,
    *,
    catalog_sha256: str | None = None,
    timezone: str = _TIMEZONE,
) -> dict:
    if not path.exists():
        return {
            "schema_version": _MANIFEST_SCHEMA_VERSION,
            "snapshot_cutoff": snapshot_cutoff,
            "timezone": timezone,
            "active_catalog_sha256": catalog_sha256,
            "catalog_sha256": catalog_sha256,
            "status": "INTERRUPTED",
            "processing_runs": [],
            "fetch_runs": [],
            "artifacts": [],
        }

    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise AcquisitionValidationError(f"invalid acquisition manifest: {path}") from error
    if manifest.get("schema_version") != _MANIFEST_SCHEMA_VERSION:
        raise AcquisitionValidationError(f"unsupported manifest schema in {path}")
    if manifest.get("snapshot_cutoff") != snapshot_cutoff:
        raise AcquisitionValidationError(f"snapshot_cutoff mismatch in {path}")
    if manifest.get("status") not in _MANIFEST_STATUSES:
        raise AcquisitionValidationError(f"invalid status in {path}")
    if manifest.get("timezone") != timezone:
        raise AcquisitionValidationError(f"timezone mismatch in {path}")
    requested_catalog_sha256 = catalog_sha256
    active_catalog_sha256 = manifest.get("active_catalog_sha256")
    recorded_catalog_sha256 = manifest.get("catalog_sha256")
    if (
        not isinstance(active_catalog_sha256, str)
        or not _SHA256_RE.fullmatch(active_catalog_sha256)
        or not isinstance(recorded_catalog_sha256, str)
        or not _SHA256_RE.fullmatch(recorded_catalog_sha256)
        or active_catalog_sha256 != recorded_catalog_sha256
    ):
        raise AcquisitionValidationError(f"active catalog hash is invalid in {path}")
    if requested_catalog_sha256 is not None:
        if not _SHA256_RE.fullmatch(requested_catalog_sha256):
            raise AcquisitionValidationError("requested catalog hash is invalid")
        manifest["active_catalog_sha256"] = requested_catalog_sha256
        manifest["catalog_sha256"] = requested_catalog_sha256
    for field in ("processing_runs", "fetch_runs", "artifacts"):
        if not isinstance(manifest.get(field), list):
            raise AcquisitionValidationError(f"invalid {field} in {path}")
    return manifest


def _reconcile_manifest_artifacts(manifest: dict, catalog: dict) -> int:
    """Giữ mỗi artifact hiện hành một lần và loại record không còn trong catalog."""
    catalog_identities = {
        (artifact["artifact_key"], artifact["url"]) for artifact in catalog["artifacts"]
    }
    latest_by_identity: dict[tuple[object, object], dict] = {}
    original = manifest["artifacts"]
    for record in original:
        if not isinstance(record, dict):
            continue
        identity = (record.get("artifact_key"), record.get("source_url"))
        if identity in catalog_identities:
            latest_by_identity[identity] = record

    current = list(latest_by_identity.values())
    raw_hashes = {
        record["artifact_id"]: record.get("sha256")
        for record in current
        if isinstance(record.get("artifact_id"), str)
    }
    for record in original:
        derivation = record.get("derivation") if isinstance(record, dict) else None
        if (
            isinstance(derivation, dict)
            and (record.get("artifact_key"), record.get("source_url")) not in catalog_identities
            and derivation.get("source_artifact_id") in raw_hashes
            and derivation.get("source_sha256") is not None
            and derivation["source_sha256"] == raw_hashes[derivation["source_artifact_id"]]
        ):
            current.append(record)
    manifest["artifacts"] = current
    return len(original) - len(manifest["artifacts"])


def _write_manifest(path: Path, manifest: dict) -> None:
    """Cập nhật checkpoint; chỉ lưu bản cũ khi provenance nguồn bị thay thế."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not path.is_file():
        raise AcquisitionValidationError(f"manifest path is not a regular file: {path}")
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        current_records = {
            json.dumps(record, sort_keys=True) for record in manifest.get("artifacts", [])
        }
        if any(
            json.dumps(record, sort_keys=True) not in current_records
            for record in previous.get("artifacts", [])
        ):
            history = path.parent / ".history"
            history.mkdir(exist_ok=True)
            backup = history / f"{path.name}.{_file_sha256(path)}.bak"
            if not backup.exists():
                shutil.copyfile(path, backup)
    # Chỉ cập nhật trong một tiến trình; chỉ thêm khóa khi đưa vào các tác vụ chạy đồng thời.
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", dir=path.parent, encoding="utf-8", delete=False
        ) as file:
            temporary_path = Path(file.name)
            json.dump(manifest, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _media_type_matches(actual: str, expected: list[str]) -> bool:
    return not expected or any(
        actual == item or (item.endswith("/*") and actual.startswith(item[:-1]))
        for item in expected
    )


def _slug(value: str, *, limit: int) -> str:
    value = value.replace("đ", "d").replace("Đ", "D")
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    return slug[:limit].rstrip("-") or "unknown"


def _normalize_document_key(value: object) -> str:
    """Chuẩn hóa khóa văn bản để so khớp đối soát (loại bỏ tiền tố loại văn bản và khoảng trắng)."""
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKC", value).strip()
    stripped = _DOCUMENT_KEY_PREFIX_RE.sub("", normalized).strip()
    target = stripped if stripped else normalized
    return re.sub(r"\s+", "", target).upper()


def _artifact_spec_sha256(artifact: dict) -> str:
    canonical = json.dumps(
        artifact, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _json_path_exists(value: object, path: str) -> bool:
    current = value
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return False
    return current is not None


def _validate_payload(path: Path, artifact: dict, media_type: str, sha256: str) -> None:
    expected_media_types = artifact.get("expected_media_types", [])
    if not _media_type_matches(media_type, expected_media_types):
        raise AcquisitionValidationError(
            f"unexpected media type {media_type!r}; expected {expected_media_types}"
        )
    if (expected_sha256 := artifact.get("expected_sha256")) and sha256 != expected_sha256:
        raise AcquisitionValidationError(
            f"sha256 mismatch: expected {expected_sha256}, received {sha256}"
        )
    if expected_magic_hex := artifact.get("expected_magic_hex"):
        expected_magic = bytes.fromhex(expected_magic_hex)
        with path.open("rb") as file:
            actual_magic = file.read(len(expected_magic))
        if actual_magic != expected_magic:
            raise AcquisitionValidationError("artifact magic bytes do not match the catalog")

    required_json_paths = artifact.get("required_json_paths", [])
    required_text = artifact.get("required_text", [])
    if required_json_paths or artifact.get("source") == "vbpl":
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AcquisitionValidationError("artifact is not valid UTF-8 JSON") from error
        missing = [item for item in required_json_paths if not _json_path_exists(payload, item)]
        if missing:
            raise AcquisitionValidationError(f"missing required JSON paths: {missing}")
        if artifact.get("source") == "vbpl":
            if payload.get("success") is not True:
                raise AcquisitionValidationError("VBPL response success must be true")
            status_code = payload.get("statusCode")
            if not isinstance(status_code, int) or not 200 <= status_code < 300:
                raise AcquisitionValidationError("VBPL response statusCode is not successful")
            data = payload.get("data")
            if (
                not isinstance(data, dict)
                or str(data.get("id", "")).strip() != str(artifact["source_id"]).strip()
            ):
                raise AcquisitionValidationError("VBPL response source ID mismatch")
            if _normalize_document_key(data.get("docNum")) != _normalize_document_key(
                artifact["document_key"]
            ):
                raise AcquisitionValidationError("VBPL response document key mismatch")
    if required_text:
        text = path.read_text(encoding="utf-8", errors="replace")
        html = media_type in {"text/html", "application/xhtml+xml"}
        if html:
            text = visible_html_text(text)
        missing = []
        for item in required_text:
            if html and _normalize_document_key(item) == _normalize_document_key(
                artifact.get("document_key")
            ):
                pattern = (
                    r"(?<![\w/])"
                    + r"\s*".join(re.escape(char) for char in _normalize_document_key(item))
                    + r"(?![\w/-])"
                )
                present = re.search(pattern, text, re.IGNORECASE) is not None
            else:
                present = item in text
            if not present:
                missing.append(item)
        if missing:
            raise AcquisitionValidationError(f"missing required text markers: {missing}")


def _quarantine(
    temporary_path: Path | None,
    raw_root: Path,
    source: str,
    snapshot_cutoff: str,
    run_id: str,
    attempt: int,
) -> Path | None:
    if not temporary_path or not temporary_path.exists():
        return None
    quarantine_dir = raw_root / "quarantine" / source / snapshot_cutoff
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    quarantine_path = quarantine_dir / f"{run_id}-{attempt}.part"
    temporary_path.replace(quarantine_path)
    return quarantine_path


def _open_checked(request: Request, *, timeout: float, allowed_hosts: list[str]):
    """Mở URL và kiểm tra allowlist trước từng lần chuyển hướng."""

    current = request
    for _ in range(10):
        _validate_url(current.full_url, allowed_hosts)
        try:
            response = urlopen(current, timeout=timeout)
        except HTTPError as error:
            if error.code not in _REDIRECT_CODES:
                raise
            location = error.headers.get("Location")
            if not location:
                raise AcquisitionValidationError("redirect response has no Location") from error
            next_url = urljoin(current.full_url, location)
            _validate_url(next_url, allowed_hosts)
            error.close()
            current = Request(next_url, headers={"User-Agent": _USER_AGENT, "Accept": "*/*"})
            continue
        _validate_url(response.geturl(), allowed_hosts)
        return response
    raise AcquisitionValidationError("too many redirects")


def _download_once(
    artifact: dict,
    policy: dict,
    snapshot_cutoff: str,
    raw_root: Path,
    run_id: str,
    attempt: int,
    default_timeout: float,
    default_max_bytes: int,
) -> dict:
    source = artifact["source"]
    url = artifact["url"]
    allowed_hosts = policy["allowed_hosts"]
    timeout = artifact.get("timeout", policy.get("timeout", default_timeout))
    max_bytes = artifact.get("max_bytes", policy.get("max_bytes", default_max_bytes))
    min_bytes = artifact.get("min_bytes", 1)
    snapshot_dir = raw_root / source / snapshot_cutoff
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None

    try:
        request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "*/*"})
        with _open_checked(request, timeout=timeout, allowed_hosts=allowed_hosts) as response:
            resolved_url = response.geturl()
            _validate_url(resolved_url, allowed_hosts)
            media_type = response.headers.get_content_type()
            content_length = response.headers.get("Content-Length")
            declared_size: int | None = None
            if content_length is not None:
                try:
                    declared_size = int(content_length)
                except ValueError as error:
                    raise AcquisitionValidationError("invalid Content-Length header") from error
                if declared_size > max_bytes:
                    raise AcquisitionValidationError(f"response exceeds max_bytes={max_bytes}")

            digest = hashlib.sha256()
            byte_size = 0
            with tempfile.NamedTemporaryFile("wb", dir=snapshot_dir, delete=False) as file:
                temporary_path = Path(file.name)
                while chunk := response.read(min(_CHUNK_SIZE, max_bytes - byte_size + 1)):
                    if byte_size + len(chunk) > max_bytes:
                        file.write(chunk[: max_bytes - byte_size])
                        raise AcquisitionValidationError(f"response exceeds max_bytes={max_bytes}")
                    byte_size += len(chunk)
                    digest.update(chunk)
                    file.write(chunk)
                file.flush()
                os.fsync(file.fileno())

            if byte_size < min_bytes:
                raise AcquisitionValidationError(
                    f"response has {byte_size} bytes; expected at least {min_bytes}"
                )
            if declared_size is not None and byte_size != declared_size:
                raise AcquisitionValidationError(
                    f"Content-Length mismatch: expected {declared_size}, received {byte_size}"
                )
            sha256 = digest.hexdigest()
            _validate_payload(temporary_path, artifact, media_type, sha256)
            content_disposition = response.headers.get("Content-Disposition")
            suffix = _suffix(resolved_url, media_type, content_disposition)
            final_path = snapshot_dir / (
                f"{_slug(source, limit=80)}__"
                f"{_slug(artifact['document_key'], limit=80)}__"
                f"{_slug(artifact['source_id'], limit=64)}__{sha256[:12]}{suffix}"
            )
            if final_path.exists():
                with final_path.open("rb") as existing_file:
                    existing_sha256 = hashlib.file_digest(existing_file, "sha256").hexdigest()
                if existing_sha256 != sha256:
                    raise OSError(f"existing content-addressed artifact is invalid: {final_path}")
                temporary_path.unlink()
            else:
                temporary_path.replace(final_path)
            temporary_path = None

            retrieved_at = _utc_now()
            return {
                "artifact_id": str(uuid.uuid4()),
                "artifact_key": artifact["artifact_key"],
                "run_id": run_id,
                "source": source,
                "source_catalog_url": policy["source_url"],
                "source_access": policy["access"],
                "source_license": policy["license"],
                "source_revision": policy.get("revision"),
                "source_limitations": policy["limitations"],
                "source_id": artifact["source_id"],
                "document_key": artifact["document_key"],
                "catalog_stage": artifact["catalog_stage"],
                "selection_verification_status": artifact["selection_verification_status"],
                "role": artifact.get("role"),
                "selection_reason": artifact.get("selection_reason"),
                "related_via": artifact.get("related_via"),
                "locator": artifact.get("locator", url),
                "source_url": url,
                "resolved_url": resolved_url,
                "retrieved_at": retrieved_at,
                "http_status": response.status,
                "media_type": media_type,
                "byte_size": byte_size,
                "sha256": sha256,
                "catalog_sha256": artifact.get("catalog_sha256"),
                "artifact_spec_sha256": _artifact_spec_sha256(artifact),
                "storage_path": final_path.as_posix(),
                "validation": {"status": "PASSED"},
                "quality_status": "PASSED",
                "http_metadata": {
                    "date": response.headers.get("Date"),
                    "etag": response.headers.get("ETag"),
                    "last_modified": response.headers.get("Last-Modified"),
                    "content_length": content_length,
                    "content_encoding": response.headers.get("Content-Encoding"),
                    "content_disposition": content_disposition,
                    "cache_control": response.headers.get("Cache-Control"),
                },
            }
    except BaseException as error:
        quarantine_path = _quarantine(
            temporary_path, raw_root, source, snapshot_cutoff, run_id, attempt
        )
        raise _AttemptFailure(error, quarantine_path) from error


def _retryable(error: BaseException) -> bool:
    if isinstance(error, HTTPError):
        return error.code in {408, 425, 429, 500, 502, 503, 504}
    return isinstance(error, (TimeoutError, URLError, ConnectionError))


def _finalize_fetch_failure(run: dict, attempts: list[dict], error: BaseException) -> None:
    run.update(
        {
            "ended_at": _utc_now(),
            "status": "FAILED",
            "attempts": attempts,
            "error_type": type(error).__name__,
            "error": str(error),
        }
    )


def _record_fetch_failure(
    manifest: dict, manifest_path: Path, run: dict, persist_manifest: bool
) -> None:
    manifest["fetch_runs"].append(run)
    if persist_manifest:
        _write_manifest(manifest_path, manifest)


def _record_fetch_success(
    manifest: dict,
    manifest_path: Path,
    result: dict,
    run: dict,
    persist_manifest: bool,
) -> None:
    identity = (result["artifact_key"], result["source_url"])
    manifest["artifacts"] = [
        record
        for record in manifest["artifacts"]
        if not isinstance(record, dict)
        or (record.get("artifact_key"), record.get("source_url")) != identity
    ]
    manifest["artifacts"].append(result)
    manifest["fetch_runs"].append(run)
    if persist_manifest:
        _write_manifest(manifest_path, manifest)


def _manifest_is_complete(
    manifest: dict, catalog: dict, default_max_bytes: int = 100 * 1024 * 1024
) -> bool:
    """Chỉ coi manifest hoàn tất khi mọi artifact hiện hành có file đã kiểm tra."""

    records = {
        record.get("artifact_key"): record
        for record in manifest.get("artifacts", [])
        if isinstance(record, dict)
    }
    for artifact in catalog["artifacts"]:
        record = records.get(artifact["artifact_key"])
        if not _valid_source_record(
            record, artifact, catalog["sources"][artifact["source"]], default_max_bytes
        ):
            return False
    return True


def _fetch_entry(
    artifact: dict,
    policy: dict,
    snapshot_cutoff: str,
    *,
    raw_root: Path,
    processing_run_id: str | None,
    retries: int,
    retry_backoff: float,
    timeout: float,
    max_bytes: int,
    before_attempt: Callable[[], None] | None = None,
) -> tuple[dict, dict]:
    run_id = str(uuid.uuid4())
    run = {
        "run_id": run_id,
        "processing_run_id": processing_run_id,
        "artifact_key": artifact["artifact_key"],
        "source": artifact["source"],
        "source_url": artifact["url"],
        "started_at": _utc_now(),
    }
    attempts: list[dict] = []

    for attempt in range(1, retries + 2):
        attempt_started_at = _utc_now()
        try:
            if before_attempt:
                before_attempt()
            result = _download_once(
                artifact,
                policy,
                snapshot_cutoff,
                raw_root,
                run_id,
                attempt,
                timeout,
                max_bytes,
            )
        except _AttemptFailure as failure:
            can_retry = attempt <= retries and _retryable(failure.error)
            attempts.append(
                {
                    "attempt": attempt,
                    "started_at": attempt_started_at,
                    "ended_at": _utc_now(),
                    "status": "FAILED",
                    "retryable": can_retry,
                    "error_type": type(failure.error).__name__,
                    "error": str(failure.error),
                    "quarantine_path": (
                        failure.quarantine_path.as_posix() if failure.quarantine_path else None
                    ),
                }
            )
            if can_retry:
                time.sleep(retry_backoff * 2 ** (attempt - 1))
                continue
            _finalize_fetch_failure(run, attempts, failure.error)
            raise _EntryFailure(failure.error, run) from failure.error

        attempts.append(
            {
                "attempt": attempt,
                "started_at": attempt_started_at,
                "ended_at": result["retrieved_at"],
                "status": "SUCCEEDED",
            }
        )
        run.update(
            {
                "ended_at": result["retrieved_at"],
                "status": "SUCCEEDED",
                "attempts": attempts,
                "artifact_id": result["artifact_id"],
            }
        )
        return result, run
    raise AssertionError("unreachable")


def _acquire_entry(
    artifact: dict,
    policy: dict,
    snapshot_cutoff: str,
    *,
    raw_root: Path,
    manifest: dict,
    manifest_path: Path,
    processing_run_id: str | None,
    retries: int,
    retry_backoff: float,
    timeout: float,
    max_bytes: int,
    persist_manifest: bool = True,
) -> dict:
    try:
        result, run = _fetch_entry(
            artifact,
            policy,
            snapshot_cutoff,
            raw_root=raw_root,
            processing_run_id=processing_run_id,
            retries=retries,
            retry_backoff=retry_backoff,
            timeout=timeout,
            max_bytes=max_bytes,
        )
    except _EntryFailure as failure:
        _record_fetch_failure(manifest, manifest_path, failure.run, persist_manifest)
        raise failure.error
    _record_fetch_success(manifest, manifest_path, result, run, persist_manifest)
    return result


def acquire(
    source: str,
    url: str,
    snapshot_cutoff: str,
    *,
    raw_root: str | Path = "data/raw",
    manifest_root: str | Path = "data/manifests",
    timeout: float = 30,
    max_bytes: int = 100 * 1024 * 1024,
    min_bytes: int = 1,
    retries: int = 0,
    retry_backoff: float = 1,
    allowed_hosts: list[str] | None = None,
    artifact_key: str | None = None,
    source_id: str | None = None,
    document_key: str | None = None,
    role: str | None = None,
    expected_media_types: list[str] | None = None,
    expected_sha256: str | None = None,
    expected_magic_hex: str | None = None,
    required_json_paths: list[str] | None = None,
    required_text: list[str] | None = None,
) -> dict:
    """Tải một tệp nguồn công khai trong khi vẫn bảo toàn các bảo đảm ở cấp danh mục."""

    _validate_cutoff(snapshot_cutoff)
    _positive_integer(retries, "retries", allow_zero=True)
    _positive_number(retry_backoff, "retry_backoff", allow_zero=True)
    parsed = urlsplit(url)
    allowed_hosts = allowed_hosts or ([parsed.hostname] if parsed.hostname else [])
    artifact_key = artifact_key or f"manual-{hashlib.sha256(url.encode()).hexdigest()[:16]}"
    artifact = {
        "artifact_key": artifact_key,
        "source": source,
        "url": url,
        "min_bytes": min_bytes,
        "max_bytes": max_bytes,
        "timeout": timeout,
        "expected_media_types": expected_media_types or [],
        "required_json_paths": required_json_paths or [],
        "required_text": required_text or [],
    }
    if source_id is None or document_key is None:
        raise AcquisitionValidationError("source_id and document_key are required")
    artifact["source_id"] = source_id
    artifact["document_key"] = document_key
    artifact["catalog_stage"] = "SEED"
    artifact["selection_verification_status"] = "CANDIDATE"
    if role is not None:
        artifact["role"] = role
    if expected_sha256:
        artifact["expected_sha256"] = expected_sha256
    if expected_magic_hex:
        artifact["expected_magic_hex"] = expected_magic_hex
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": snapshot_cutoff,
        "catalog_lineage": {
            "scope_config_sha256": "0" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {
            source: {
                "source_url": url,
                "access": "public_ungated",
                "license": "not_declared",
                "revision": None,
                "limitations": ["Single-URL acquisition; legal status is not inferred."],
                "allowed_hosts": allowed_hosts,
            }
        },
        "artifacts": [artifact],
    }
    validate_catalog(catalog)
    raw_root = Path(raw_root)
    manifest_path = Path(manifest_root) / f"official_sources_{snapshot_cutoff}.json"
    catalog_sha256 = hashlib.sha256(
        json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    manifest = _load_manifest(manifest_path, snapshot_cutoff, catalog_sha256=catalog_sha256)
    result = _acquire_entry(
        artifact,
        catalog["sources"][source],
        snapshot_cutoff,
        raw_root=raw_root,
        manifest=manifest,
        manifest_path=manifest_path,
        processing_run_id=None,
        retries=retries,
        retry_backoff=retry_backoff,
        timeout=timeout,
        max_bytes=max_bytes,
    )
    result["catalog_sha256"] = catalog_sha256
    manifest["status"] = (
        "SUCCEEDED" if _manifest_is_complete(manifest, catalog, max_bytes) else "PARTIAL"
    )
    _write_manifest(manifest_path, manifest)
    return result


def _file_sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _valid_source_record(
    existing: dict | None, artifact: dict, policy: dict, default_max_bytes: int
) -> bool:
    """Kiểm nguồn đã lưu theo catalog hiện tại, không thay đổi record."""
    if (
        not isinstance(existing, dict)
        or existing.get("quality_status") != "PASSED"
        or not isinstance(existing.get("validation"), dict)
        or existing["validation"].get("status") != "PASSED"
        or existing.get("derivation") is not None
        or existing.get("source") != artifact["source"]
        or existing.get("artifact_key") != artifact["artifact_key"]
        or existing.get("source_url") != artifact["url"]
        or any(
            not isinstance(existing.get(field), str) or not existing[field].strip()
            for field in ("storage_path", "retrieved_at", "resolved_url", "locator", "media_type")
        )
    ):
        return False
    try:
        if datetime.fromisoformat(existing["retrieved_at"]).tzinfo is None:
            return False
        _validate_url(existing["resolved_url"], policy["allowed_hosts"])
    except (ValueError, TypeError):
        return False
    path = Path(existing.get("storage_path", ""))
    if not path.is_file():
        return False
    if (
        str(existing.get("source_id", "")).strip() != str(artifact["source_id"]).strip()
        or existing.get("document_key") != artifact["document_key"]
    ):
        return False
    sha256 = _file_sha256(path)
    max_bytes = artifact.get("max_bytes", policy.get("max_bytes", default_max_bytes))
    actual_size = path.stat().st_size
    if (
        sha256 != existing.get("sha256")
        or existing.get("byte_size") != actual_size
        or actual_size < artifact.get("min_bytes", 1)
        or actual_size > max_bytes
    ):
        return False
    media_type = existing.get("media_type", "")
    if not _media_type_matches(media_type, artifact.get("expected_media_types", [])):
        return False
    try:
        _validate_payload(path, artifact, media_type, sha256)
    except AcquisitionValidationError:
        return False
    return True


def _already_acquired(
    existing: dict | None, artifact: dict, policy: dict, default_max_bytes: int
) -> bool:
    if existing is None or not _valid_source_record(existing, artifact, policy, default_max_bytes):
        return False

    # Đồng bộ metadata danh mục khi artifact được thăng cấp (ví dụ SEED -> EXPANDED).
    existing["catalog_stage"] = artifact["catalog_stage"]
    existing["selection_verification_status"] = artifact["selection_verification_status"]
    existing["artifact_spec_sha256"] = _artifact_spec_sha256(artifact)
    return True


def _git_state() -> tuple[str | None, bool | None]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    return (
        commit.stdout.strip() if commit.returncode == 0 else None,
        bool(status.stdout.strip()) if status.returncode == 0 else None,
    )


def run_catalog(
    catalog_path: str | Path,
    *,
    raw_root: str | Path = "data/raw",
    manifest_root: str | Path = "data/manifests",
    artifact_keys: set[str] | None = None,
    retries: int = 2,
    retry_backoff: float = 1,
    timeout: float = 30,
    max_bytes: int = 100 * 1024 * 1024,
    workers: int = 1,
    force: bool = False,
    fail_fast: bool = False,
    dry_run: bool = False,
) -> dict:
    """Xác thực và thu thập danh mục với trạng thái bản kê khai có thể tiếp tục."""

    _positive_integer(retries, "retries", allow_zero=True)
    _positive_integer(max_bytes, "max_bytes")
    _positive_integer(workers, "workers")
    _positive_number(retry_backoff, "retry_backoff", allow_zero=True)
    _positive_number(timeout, "timeout")

    catalog, catalog_sha256 = load_catalog(catalog_path)
    all_keys = {artifact["artifact_key"] for artifact in catalog["artifacts"]}
    if artifact_keys:
        unknown = artifact_keys - all_keys
        if unknown:
            raise AcquisitionValidationError(f"unknown artifact keys: {sorted(unknown)}")
    selected = [
        artifact
        for artifact in catalog["artifacts"]
        if not artifact_keys or artifact["artifact_key"] in artifact_keys
    ]
    if dry_run:
        return {
            "status": "VALID",
            "snapshot_cutoff": catalog["snapshot_cutoff"],
            "catalog_sha256": catalog_sha256,
            "selected": len(selected),
            "artifact_keys": [artifact["artifact_key"] for artifact in selected],
        }

    raw_root = Path(raw_root)
    manifest_path = Path(manifest_root) / f"official_sources_{catalog['snapshot_cutoff']}.json"
    manifest = _load_manifest(
        manifest_path,
        catalog["snapshot_cutoff"],
        catalog_sha256=catalog_sha256,
    )
    _reconcile_manifest_artifacts(manifest, catalog)
    manifest["active_catalog_sha256"] = catalog_sha256
    manifest["catalog_sha256"] = catalog_sha256
    manifest["status"] = "INTERRUPTED"
    processing_run_id = str(uuid.uuid4())
    code_commit, code_dirty = _git_state()
    processing_run = {
        "processing_run_id": processing_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "code_commit": code_commit,
        "code_dirty": code_dirty,
        "code_sha256": {
            "acquire.py": _file_sha256(Path(__file__)),
            "catalog.py": _file_sha256(Path(__file__).with_name("catalog.py")),
        },
        "tool_versions": {"acquisition": "1", "python": platform.python_version()},
        "started_at": _utc_now(),
        "status": "RUNNING",
        "requested": len(selected),
        "succeeded": 0,
        "failed": 0,
        "skipped": 0,
        "errors": [],
    }
    manifest["processing_runs"].append(processing_run)
    _write_manifest(manifest_path, manifest)

    latest_artifacts = {
        (item.get("artifact_key"), item.get("source_url")): item for item in manifest["artifacts"]
    }
    try:
        if workers == 1:
            for processed, artifact in enumerate(selected, start=1):
                policy = catalog["sources"][artifact["source"]]
                existing = latest_artifacts.get((artifact["artifact_key"], artifact["url"]))
                if not force and _already_acquired(existing, artifact, policy, max_bytes):
                    processing_run["skipped"] += 1
                else:
                    try:
                        result = _acquire_entry(
                            artifact,
                            policy,
                            catalog["snapshot_cutoff"],
                            raw_root=raw_root,
                            manifest=manifest,
                            manifest_path=manifest_path,
                            processing_run_id=processing_run_id,
                            retries=retries,
                            retry_backoff=retry_backoff,
                            timeout=timeout,
                            max_bytes=max_bytes,
                            persist_manifest=False,
                        )
                    except (OSError, ValueError) as error:
                        processing_run["failed"] += 1
                        processing_run["errors"].append(
                            {
                                "artifact_key": artifact["artifact_key"],
                                "error_type": type(error).__name__,
                                "error": str(error),
                            }
                        )
                        if fail_fast:
                            break
                    else:
                        result["catalog_sha256"] = catalog_sha256
                        processing_run["succeeded"] += 1
                        latest_artifacts[(artifact["artifact_key"], artifact["url"])] = result
                    delay = policy.get("request_delay_seconds", 0)
                    if delay:
                        time.sleep(delay)
                if processed % _MANIFEST_CHECKPOINT_EVERY == 0:
                    _write_manifest(manifest_path, manifest)
        else:
            source_lock = Lock()
            next_request_at: dict[str, float] = {}
            pending = {}
            selected_iterator = iter(selected)
            processed = 0
            exhausted = False
            stop = False

            def wait_for_source(source: str, delay: float) -> None:
                if not delay:
                    return
                with source_lock:
                    now = time.monotonic()
                    next_allowed = next_request_at.get(source, now)
                    next_request_at[source] = max(now, next_allowed) + delay
                if (remaining := next_allowed - now) > 0:
                    time.sleep(remaining)

            def checkpoint() -> None:
                nonlocal processed
                processed += 1
                if processed % _MANIFEST_CHECKPOINT_EVERY == 0:
                    _write_manifest(manifest_path, manifest)

            def collect(future, *, propagate_interrupt: bool) -> None:
                nonlocal stop
                artifact = pending.pop(future)
                try:
                    result, fetch_run = future.result()
                except _EntryFailure as failure:
                    _record_fetch_failure(
                        manifest, manifest_path, failure.run, persist_manifest=False
                    )
                    if not isinstance(failure.error, Exception):
                        checkpoint()
                        if propagate_interrupt:
                            raise failure.error
                        return
                    processing_run["failed"] += 1
                    processing_run["errors"].append(
                        {
                            "artifact_key": artifact["artifact_key"],
                            "error_type": type(failure.error).__name__,
                            "error": str(failure.error),
                        }
                    )
                    if fail_fast:
                        stop = True
                else:
                    _record_fetch_success(
                        manifest, manifest_path, result, fetch_run, persist_manifest=False
                    )
                    result["catalog_sha256"] = catalog_sha256
                    processing_run["succeeded"] += 1
                    latest_artifacts[(artifact["artifact_key"], artifact["url"])] = result
                checkpoint()

            executor = ThreadPoolExecutor(max_workers=workers)
            try:
                while pending or not exhausted:
                    while not exhausted and not stop and len(pending) < workers:
                        try:
                            artifact = next(selected_iterator)
                        except StopIteration:
                            exhausted = True
                            break
                        policy = catalog["sources"][artifact["source"]]
                        existing = latest_artifacts.get((artifact["artifact_key"], artifact["url"]))
                        if not force and _already_acquired(existing, artifact, policy, max_bytes):
                            processing_run["skipped"] += 1
                            checkpoint()
                            continue
                        delay = policy.get("request_delay_seconds", 0)
                        pending[
                            executor.submit(
                                _fetch_entry,
                                artifact,
                                policy,
                                catalog["snapshot_cutoff"],
                                raw_root=raw_root,
                                processing_run_id=processing_run_id,
                                retries=retries,
                                retry_backoff=retry_backoff,
                                timeout=timeout,
                                max_bytes=max_bytes,
                                before_attempt=lambda source=artifact["source"], delay=delay: (
                                    wait_for_source(source, delay)
                                ),
                            )
                        ] = artifact
                    if not pending:
                        if stop:
                            break
                        continue
                    completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for future in completed:
                        collect(future, propagate_interrupt=True)
            except BaseException:
                for future in pending:
                    future.cancel()
                completed, _ = wait(pending)
                for future in completed:
                    collect(future, propagate_interrupt=False)
                raise
            finally:
                executor.shutdown(wait=True, cancel_futures=True)
    except BaseException as error:
        processing_run.update(
            {
                "ended_at": _utc_now(),
                "status": "INTERRUPTED",
                "interruption_type": type(error).__name__,
            }
        )
        manifest["status"] = "INTERRUPTED"
        _write_manifest(manifest_path, manifest)
        raise

    processing_run["ended_at"] = _utc_now()
    _reconcile_manifest_artifacts(manifest, catalog)
    if processing_run["failed"]:
        processing_run["status"] = "PARTIAL"
    else:
        processing_run["status"] = "SUCCEEDED"
    manifest["status"] = (
        processing_run["status"]
        if processing_run["status"] != "SUCCEEDED"
        else "SUCCEEDED"
        if _manifest_is_complete(manifest, catalog, max_bytes)
        else "PARTIAL"
    )
    processing_run["collection_status"] = manifest["status"]
    _write_manifest(manifest_path, manifest)
    return dict(processing_run)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch = subparsers.add_parser("fetch", help="Fetch one public artifact")
    fetch.add_argument("source")
    fetch.add_argument("url")
    fetch.add_argument("--snapshot-cutoff", required=True)
    fetch.add_argument("--artifact-key")
    fetch.add_argument("--source-id", required=True)
    fetch.add_argument("--document-key", required=True)
    fetch.add_argument("--role")
    fetch.add_argument("--allow-host", action="append", dest="allowed_hosts")
    fetch.add_argument("--expected-media-type", action="append", dest="expected_media_types")
    fetch.add_argument("--expected-sha256")
    fetch.add_argument("--expected-magic-hex")
    fetch.add_argument("--required-json-path", action="append", dest="required_json_paths")
    fetch.add_argument("--required-text", action="append", dest="required_text")
    fetch.add_argument("--min-bytes", type=int, default=1)
    fetch.add_argument("--max-bytes", type=int, default=100 * 1024 * 1024)
    fetch.add_argument("--timeout", type=float, default=30)
    fetch.add_argument("--retries", type=int, default=2)
    fetch.add_argument("--retry-backoff", type=float, default=1)
    fetch.add_argument("--raw-root", default="data/raw")
    fetch.add_argument("--manifest-root", default="data/manifests")

    run = subparsers.add_parser("run", help="Acquire a versioned JSON catalog")
    run.add_argument("catalog")
    run.add_argument("--artifact", action="append", dest="artifact_keys")
    run.add_argument("--force", action="store_true")
    run.add_argument("--fail-fast", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--retries", type=int, default=2)
    run.add_argument("--retry-backoff", type=float, default=1)
    run.add_argument("--timeout", type=float, default=30)
    run.add_argument("--max-bytes", type=int, default=100 * 1024 * 1024)
    run.add_argument("--workers", type=int, default=1, help="Concurrent downloads; default: 1")
    run.add_argument("--raw-root", default="data/raw")
    run.add_argument("--manifest-root", default="data/manifests")

    validate = subparsers.add_parser("validate", help="Validate a catalog without writes")
    validate.add_argument("catalog")
    validate.add_argument("--artifact", action="append", dest="artifact_keys")
    return parser


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in {"fetch", "run", "validate", "-h", "--help"}:
        argv.insert(0, "fetch")
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            result = acquire(
                args.source,
                args.url,
                args.snapshot_cutoff,
                raw_root=args.raw_root,
                manifest_root=args.manifest_root,
                timeout=args.timeout,
                max_bytes=args.max_bytes,
                min_bytes=args.min_bytes,
                retries=args.retries,
                retry_backoff=args.retry_backoff,
                allowed_hosts=args.allowed_hosts,
                artifact_key=args.artifact_key,
                source_id=args.source_id,
                document_key=args.document_key,
                role=args.role,
                expected_media_types=args.expected_media_types,
                expected_sha256=args.expected_sha256,
                expected_magic_hex=args.expected_magic_hex,
                required_json_paths=args.required_json_paths,
                required_text=args.required_text,
            )
        else:
            result = run_catalog(
                args.catalog,
                artifact_keys=set(args.artifact_keys or []),
                dry_run=args.command == "validate" or getattr(args, "dry_run", False),
                force=getattr(args, "force", False),
                fail_fast=getattr(args, "fail_fast", False),
                retries=getattr(args, "retries", 2),
                retry_backoff=getattr(args, "retry_backoff", 1),
                timeout=getattr(args, "timeout", 30),
                max_bytes=getattr(args, "max_bytes", 100 * 1024 * 1024),
                workers=getattr(args, "workers", 1),
                raw_root=getattr(args, "raw_root", "data/raw"),
                manifest_root=getattr(args, "manifest_root", "data/manifests"),
            )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") in {"FAILED", "PARTIAL"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
