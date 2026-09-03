"""Gate provision-level cho ba cụm domain pháp luật đã khóa."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog

DOMAIN_SCOPE_VALUES = frozenset(
    {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY", "OUT_OF_SCOPE", "UNKNOWN"}
)
_OUTPUTS = (
    "domain_documents.jsonl",
    "verified_action_domain_decisions.jsonl",
    "promoted_transition_domain_decisions.jsonl",
    "provision_domain_decisions.jsonl",
    "domain_normative_provision_versions.jsonl",
    "domain_normative_effectivity_intervals.jsonl",
    "domain_normative_legislative_actions.jsonl",
)
_HDLD = re.compile(
    r"hợp đồng lao động|quan hệ lao động|giao kết|thực hiện hợp đồng|sửa đổi hợp đồng|"
    r"tạm hoãn hợp đồng|chấm dứt hợp đồng|đơn phương chấm dứt|kỷ luật lao động|"
    r"mất việc|tranh chấp lao động|thời giờ làm việc|thời giờ nghỉ ngơi|"
    r"thỏa ước lao động tập thể",
    re.IGNORECASE,
)
_BHTN_CORE = re.compile(r"bảo hiểm thất nghiệp|BHTN|trợ cấp thất nghiệp", re.IGNORECASE)
_BHTN_LINK = re.compile(
    r"mất việc|chấm dứt hợp đồng|thôi việc|nghỉ việc|điều kiện hưởng|hồ sơ|"
    r"mức hưởng|thời gian hưởng|tạm dừng hưởng|tiếp tục hưởng|chấm dứt hưởng",
    re.IGNORECASE,
)
_BHXH_CORE = re.compile(r"bảo hiểm xã hội|BHXH", re.IGNORECASE)
_BHXH_LINK = re.compile(
    r"hợp đồng lao động|đối tượng|tham gia|đóng|căn cứ đóng|thời gian đóng|"
    r"xác nhận|chốt|bảo lưu",
    re.IGNORECASE,
)
_OUT = re.compile(
    r"hưu trí|thai sản|ốm đau|tử tuất|tai nạn lao động|bệnh nghề nghiệp|"
    r"an toàn,? vệ sinh lao động|công đoàn|đi làm việc ở nước ngoài|dịch vụ việc làm|"
    r"thị trường lao động|tạo việc làm",
    re.IGNORECASE,
)


def _strong_title_terms(title: str) -> list[str]:
    """Trả về các tín hiệu domain trực tiếp trong tiêu đề."""

    value = title.casefold()
    terms = {
        "hợp đồng lao động": "hợp đồng lao động",
        "quan hệ lao động": "quan hệ lao động",
        "bảo hiểm thất nghiệp": "bảo hiểm thất nghiệp",
        "bảo hiểm xã hội": "bảo hiểm xã hội",
        "tranh chấp lao động": "tranh chấp lao động",
        "thỏa ước lao động tập thể": "thỏa ước lao động tập thể",
        "thời giờ làm việc": "thời giờ làm việc",
        "thời giờ nghỉ ngơi": "thời giờ nghỉ ngơi",
        "kỷ luật lao động": "kỷ luật lao động",
    }
    return sorted(term for needle, term in terms.items() if needle in value)


def _requires_provision_scope(title: str) -> bool:
    """Đánh dấu tiêu đề cần xét ở cấp provision thay vì cấp văn bản."""

    return bool(
        re.search(
            r"cán bộ|công chức|viên chức|giáo dục nghề nghiệp|phạm nhân", title, re.IGNORECASE
        )
    )


def _provision_content_terms(text: str, document_title: str = "") -> list[str]:
    """Trả về tín hiệu nội dung dùng cho compatibility của pipeline cũ."""

    value = f"{document_title}\n{text}"
    if _OUT.search(value) and not (_BHTN_CORE.search(value) and _BHTN_LINK.search(value)):
        return []
    return _strong_title_terms(value)


def _structural_context_source(
    provision: dict, decisions_by_id: dict[str, dict], document_title: str = ""
) -> str | None:
    """Tìm ancestor đã được nhận diện trực tiếp trong cùng cây cấu trúc."""

    parent_id = provision.get("parent_id")
    seen: set[str] = set()
    while isinstance(parent_id, str) and parent_id not in seen:
        seen.add(parent_id)
        parent = decisions_by_id.get(parent_id)
        if parent is None:
            return None
        if parent.get("labor_domain_eligible") is True:
            return parent_id
        parent_id = parent.get("parent_id")
    return None


def _transition_domain_decision(
    source_backed: bool, target_anchor: bool, matched_terms: list[str]
) -> tuple[str, bool]:
    """Quyết định transition bằng source path hoặc trả UNKNOWN fail-closed."""

    if source_backed:
        return "BOUNDARY", True
    if target_anchor and matched_terms:
        decision = classify_provision(" ".join(matched_terms))
        return decision, decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}
    return "UNKNOWN", False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: str | Path, label: str) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid {label}: {path}") from error
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    return value


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON at {path}:{number}") from error
        if not isinstance(value, dict):
            raise TypeError(f"invalid record at {path}:{number}")
        rows.append(value)
    return rows


def _scope_hash(path: str | Path) -> tuple[dict, str]:
    scope_path = Path(path)
    scope = _load_json(scope_path, "scope config")
    if scope.get("schema_version") != 2 or scope.get("timezone") != "Asia/Ho_Chi_Minh":
        raise ValueError("scope config must be schema v2 with Asia/Ho_Chi_Minh timezone")
    return scope, _sha256(scope_path)


def classify_provision(
    text: str,
    document_title: str = "",
    *,
    verification_status: str | None = None,
    relation_status: str | None = None,
) -> str:
    """Phân loại một provision; thiếu căn cứ hoặc trạng thái xung đột thì UNKNOWN."""

    if verification_status in {"UNKNOWN", "CONFLICT"} or relation_status in {"UNKNOWN", "CONFLICT"}:
        return "UNKNOWN"
    value = f"{document_title}\n{text}"
    if _OUT.search(value):
        return "OUT_OF_SCOPE"
    if _BHTN_CORE.search(value) and _BHTN_LINK.search(value):
        return "BHTN_TERMINATION"
    if _BHXH_CORE.search(value) and _BHXH_LINK.search(value):
        return "BHXH_HDLD"
    if _HDLD.search(value):
        return "HDLD_LIFECYCLE"
    return "UNKNOWN"


def _verified_boundary_gate(relation: dict) -> bool:
    """Chỉ mở boundary khi relation đã xác minh và truy được source span."""

    span = relation.get("source_span")
    clusters = relation.get("domain_clusters", relation.get("domain_cluster"))
    if isinstance(clusters, str):
        clusters = [clusters]
    return (
        relation.get("verification_status") == "VERIFIED"
        and relation.get("required_for_domain") is True
        and isinstance(clusters, list)
        and "BOUNDARY" in clusters
        and isinstance(relation.get("source_document_key"), str)
        and isinstance(relation.get("target_document_key"), str)
        and isinstance(span, dict)
        and all(
            isinstance(span.get(field), str) and span[field].strip()
            for field in ("artifact_id", "locator", "text")
        )
    )


def _provision_domain_decision(
    text_or_whole_document: str | bool,
    action_ids: list[str] | None = None,
    matched_terms: list[str] | None = None,
    document_title: str = "",
) -> tuple[str, bool]:
    """Giữ helper nhỏ cho caller cũ nhưng trả enum domain mới."""

    if isinstance(text_or_whole_document, str):
        decision = classify_provision(text_or_whole_document, document_title)
        return decision, decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY"}
    terms = " ".join(matched_terms or [])
    decision = classify_provision(terms) if terms else "UNKNOWN"
    if action_ids and decision == "UNKNOWN":
        return "BOUNDARY", True
    return decision, decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY"}


def _source_backed_closure(
    anchors: dict[str, dict], actions: list[dict]
) -> tuple[dict[str, dict], set[str]]:
    """Chỉ mở rộng một hop từ endpoint domain đã xác minh."""

    documents = {key: value | {"hop": 0} for key, value in anchors.items()}
    included = set()
    for action in actions:
        if action.get("target_document_id") not in anchors:
            continue
        if action.get("verification_status", "VERIFIED") != "VERIFIED":
            continue
        source = action.get("source_document_id")
        action_id = action.get("action_id")
        if isinstance(source, str) and isinstance(action_id, str):
            documents.setdefault(
                source, {"hop": 1, "parent_document_id": action["target_document_id"]}
            )
            included.add(action_id)
    return documents, included


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return _sha256(path)


def _stage_check(directory: Path, catalog_sha256: str, scope_hash: str) -> None:
    run_path = directory / "run.json"
    if not run_path.is_file():
        raise ValueError(f"missing stage run: {directory}")
    run = _load_json(run_path, "stage run")
    if run.get("status") != "SUCCEEDED" or run.get("catalog_sha256") != catalog_sha256:
        raise ValueError(f"stage is not compatible with catalog: {directory}")
    recorded_scope = run.get("scope_config_sha256")
    if recorded_scope is not None and recorded_scope != scope_hash:
        raise ValueError(f"stage scope_config_sha256 mismatch: {directory}")


def build_domain_scope(
    scope_path: str | Path,
    catalog_path: str | Path,
    identity_dir: str | Path,
    adjudication_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Dựng quyết định domain theo provision, không dùng whole-document anchor."""

    _scope, scope_hash = _scope_hash(scope_path)
    catalog, catalog_sha256 = load_catalog(catalog_path)
    if catalog["catalog_lineage"]["scope_config_sha256"] != scope_hash:
        raise ValueError("catalog scope_config_sha256 mismatch")
    directories = [
        Path(identity_dir),
        Path(adjudication_dir),
        Path(reconstruction_dir),
        Path(promotion_dir),
    ]
    for directory in directories:
        _stage_check(directory, catalog_sha256, scope_hash)
    identity_rows = _load_jsonl(Path(identity_dir) / "documents.jsonl")
    identity_by_id = {
        row.get("document_id"): row
        for row in identity_rows
        if isinstance(row.get("document_id"), str)
    }
    reconstruction = Path(reconstruction_dir)
    provisions = _load_jsonl(reconstruction / "provision_identities.jsonl")
    versions = _load_jsonl(reconstruction / "provision_versions.jsonl")
    text_by_provision: dict[str, list[str]] = defaultdict(list)
    status_by_provision: dict[str, set[str]] = defaultdict(set)
    for version in versions:
        if isinstance(version.get("provision_id"), str):
            text_by_provision[version["provision_id"]].append(
                version.get("text_normalized") or version.get("text") or ""
            )
            status = version.get("verification_status")
            if isinstance(status, str):
                status_by_provision[version["provision_id"]].add(status)
    provision_rows = []
    eligible_provisions: set[str] = set()
    documents: dict[str, dict] = {}
    for provision in sorted(provisions, key=lambda row: str(row.get("provision_id"))):
        provision_id = provision.get("provision_id")
        document_id = provision.get("document_id")
        if not isinstance(provision_id, str) or not isinstance(document_id, str):
            continue
        title = identity_by_id.get(document_id, {}).get("title", "")
        text = "\n".join(text_by_provision.get(provision_id, []))
        statuses = status_by_provision.get(provision_id, set())
        blocked = statuses & {"UNKNOWN", "CONFLICT"}
        decision = classify_provision(
            text,
            title,
            verification_status=("UNKNOWN" if blocked else provision.get("verification_status")),
        )
        eligible = decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY"}
        if eligible:
            eligible_provisions.add(provision_id)
            document = documents.setdefault(
                document_id, {"document_id": document_id, "domain_clusters": []}
            )
            document["domain_clusters"] = sorted(set(document["domain_clusters"]) | {decision})
        provision_rows.append(
            provision
            | {
                "domain_decision": decision,
                "domain_cluster": decision if decision in DOMAIN_SCOPE_VALUES else "UNKNOWN",
                "labor_domain_eligible": eligible,
                "normative_gold_eligible": False,
            }
        )
    action_rows = []
    for action in _load_jsonl(Path(promotion_dir) / "normative_legislative_actions.jsonl"):
        decision = "UNKNOWN"
        asserted = action.get("asserted_by_provision_id")
        if (
            action.get("verification_status") not in {"UNKNOWN", "CONFLICT"}
            and asserted in eligible_provisions
        ):
            decision = next(
                row["domain_decision"]
                for row in provision_rows
                if row.get("provision_id") == asserted
            )
        action_rows.append(
            action
            | {
                "domain_decision": decision,
                "labor_domain_eligible": decision
                in DOMAIN_SCOPE_VALUES - {"UNKNOWN", "OUT_OF_SCOPE"},
                "normative_gold_eligible": False,
            }
        )
    promotion = Path(promotion_dir)
    selected_versions = [
        row
        for row in _load_jsonl(promotion / "normative_provision_versions.jsonl")
        if row.get("provision_id") in eligible_provisions
    ]
    selected_intervals = [
        row
        for row in _load_jsonl(promotion / "normative_effectivity_intervals.jsonl")
        if row.get("version_id") in {item.get("version_id") for item in selected_versions}
    ]
    selected_actions = [row for row in action_rows if row["labor_domain_eligible"]]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows_by_name = {
        "domain_documents.jsonl": sorted(documents.values(), key=lambda row: row["document_id"]),
        "verified_action_domain_decisions.jsonl": selected_actions,
        "promoted_transition_domain_decisions.jsonl": [],
        "provision_domain_decisions.jsonl": provision_rows,
        "domain_normative_provision_versions.jsonl": selected_versions,
        "domain_normative_effectivity_intervals.jsonl": selected_intervals,
        "domain_normative_legislative_actions.jsonl": selected_actions,
    }
    output_sha256 = {name: _write_jsonl(output / name, rows) for name, rows in rows_by_name.items()}
    counts = Counter(row["domain_decision"] for row in provision_rows)
    run = {
        "schema_version": 2,
        "status": "SUCCEEDED",
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": scope_hash,
        "counts": dict(sorted(counts.items())),
        "output_sha256": output_sha256,
        "generated_at": datetime.now(UTC).isoformat(),
        "normative_gold_eligible": False,
    }
    (output / "run.json").write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope")
    parser.add_argument("catalog")
    parser.add_argument("identity_dir")
    parser.add_argument("adjudication_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("promotion_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    print(json.dumps(build_domain_scope(*vars(args).values()), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
