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
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}")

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
    r"hợp đồng lao động|quan hệ lao động|đơn phương chấm dứt hợp đồng lao động|kỷ luật lao động|"
    r"mất việc|tranh chấp lao động|thời giờ làm việc|thời giờ nghỉ ngơi|"
    r"đối thoại tại nơi làm việc|thương lượng tập thể|thỏa ước lao động tập thể|đình công",
    re.IGNORECASE,
)
_HDLD_REGISTRY = re.compile(
    r"hợp đồng lao động|quan hệ lao động|tiền lương|thời giờ làm việc|"
    r"thời giờ nghỉ ngơi|kỷ luật lao động|tranh chấp lao động|"
    r"thương lượng tập thể|thỏa ước lao động tập thể|đình công|chấm dứt hợp đồng",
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
    r"đối tượng|tham gia|đóng|căn cứ đóng|thời gian đóng|xác nhận|chốt|bảo lưu",
    re.IGNORECASE,
)
_BHXH_LABOR_LINK = re.compile(
    r"hợp đồng lao động|người lao động|quan hệ lao động|người sử dụng lao động",
    re.IGNORECASE,
)
_BHXH_WAGE_CONTRIBUTION = re.compile(
    r"\d+(?:[.,]\d+)?\s*%\s+tiền lương làm căn cứ đóng bảo hiểm xã hội"
    r"(?:\s+bắt buộc)?\s+vào quỹ",
    re.IGNORECASE,
)
_HEALTH_CARE = re.compile(
    r"bảo hiểm y tế|BHYT|khám bệnh|chữa bệnh|bệnh viện|thuốc|vật tư y tế|"
    r"dịch vụ kỹ thuật|chi phí KCB",
    re.IGNORECASE,
)
_OUT = re.compile(
    r"hưu trí|lương hưu|nghỉ hưu|thai sản|ốm đau|tử tuất|tai nạn lao động|bệnh nghề nghiệp|"
    r"an toàn,? vệ sinh lao động|công đoàn|đi làm việc ở nước ngoài|dịch vụ việc làm|"
    r"thị trường lao động|tạo việc làm",
    re.IGNORECASE,
)
_NON_LABOR_DOCUMENT_TITLE = re.compile(
    r"hiến pháp|bộ luật tố tụng|bộ luật dân sự|bộ luật hàng hải|"
    r"luật (?:doanh nghiệp|đầu tư|giáo dục|ngân sách|giao thông|đường sắt|"
    r"an ninh mạng|lưu trữ|dữ liệu|cư trú|phí và lệ phí|hộ tịch|"
    r"tài nguyên nước|trọng tài thương mại|tiếp cận thông tin|tiếp công dân|"
    r"ban hành văn bản|xử lý vi phạm hành chính|trách nhiệm bồi thường|"
    r"hôn nhân và gia đình|bảo vệ quyền lợi người tiêu dùng|"
    r"bảo vệ và phát triển rừng|các tổ chức tín dụng|quản lý, sử dụng vốn nhà nước|"
    r"khám bệnh, chữa bệnh|bảo hiểm y tế|giao dịch điện tử|đầu tư từ quỹ bảo hiểm|"
    r"cơ chế tài chính về bảo hiểm|quản lý tài chính về bảo hiểm|"
    r"cấp, quản lý sổ bảo hiểm|lĩnh vực y tế)",
    re.IGNORECASE,
)
_DIRECT_LABOR_SCOPE = re.compile(
    r"hợp đồng lao động|quan hệ lao động|người lao động|người sử dụng lao động|"
    r"bảo hiểm xã hội|bảo hiểm thất nghiệp|trợ cấp thất nghiệp|tiền lương|"
    r"việc làm|thỏa ước lao động|kỷ luật lao động|thời giờ làm việc|"
    r"thời giờ nghỉ ngơi|đình công|chấm dứt hợp đồng lao động|cho thuê lại lao động|"
    r"bộ luật lao động|học nghề|dạy nghề|an toàn,? vệ sinh lao động|"
    r"pháp luật lao động|BLĐTBXH|Bộ Lao động",
    re.IGNORECASE,
)
_METADATA_LABOR_CONTEXT = re.compile(
    r"lao động|việc làm|tiền lương|phụ cấp|bảo hiểm xã hội|bảo hiểm thất nghiệp|"
    r"trợ cấp thất nghiệp|học nghề|dạy nghề|giáo dục nghề nghiệp|"
    r"an toàn,? vệ sinh lao động|công đoàn|hợp đồng lao động|người lao động|"
    r"người sử dụng lao động|quan hệ lao động|thời giờ|đình công|tranh chấp lao động|"
    r"pháp luật lao động|BLĐTBXH|Bộ Lao động|người nước ngoài làm việc|"
    r"làm việc tại Việt Nam|tuyển dụng lao động",
    re.IGNORECASE,
)
_FULL_LABOR_DOCUMENT_TITLE = re.compile(
    r"bộ luật lao động\s+số|bộ luật lao động\s+(?:về|và)|"
    r"điều kiện lao động và quan hệ lao động|pháp luật lao động|"
    r"bảo hiểm xã hội|bảo hiểm thất nghiệp|luật việc làm|"
    r"an toàn,? vệ sinh lao động|giáo dục nghề nghiệp|dạy nghề|"
    r"xử phạt .* lĩnh vực lao động|hợp đồng lao động(?: điện tử)?|"
    r"tranh chấp lao động|lao động nước ngoài|lao động nữ|lao động chưa thành niên|"
    r"thời giờ làm việc|thời giờ nghỉ ngơi|tiền lương|"
    r"cho thuê lại lao động|thỏa ước lao động tập thể|kỷ luật lao động|"
    r"quy chế dân chủ ở cơ sở tại nơi làm việc|người lao động Việt Nam đi làm việc",
    re.IGNORECASE,
)
_METADATA_NON_LABOR_TITLE = re.compile(
    r"bảo hiểm y tế|lĩnh vực y tế|khám bệnh|chữa bệnh|đầu tư từ quỹ|"
    r"cơ chế tài chính|quản lý tài chính|giao dịch điện tử|mức chi|chi phí quản lý|"
    r"quy trình kiểm tra lĩnh vực",
    re.IGNORECASE,
)
_LEGAL_INSTRUMENT_TITLE = re.compile(
    r"^(?:hiến pháp|văn bản hợp nhất|bộ luật|luật|pháp lệnh|nghị định|quyết định|"
    r"thông tư|chỉ thị|nghị quyết|thông tư liên tịch|quyết định liên tịch)",
    re.IGNORECASE,
)
_LABOR_ISSUER = re.compile(r"Bộ Lao động|BLĐTBXH", re.IGNORECASE)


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


def _official_metadata_out_of_scope(title: str, text: str, issuer: str = "") -> bool:
    """Đóng ngoài scope khi metadata chính thức và nội dung đều không chạm labor."""

    return bool(
        not _FULL_LABOR_DOCUMENT_TITLE.search(title)
        and (
            _NON_LABOR_DOCUMENT_TITLE.search(title)
            or (
                _LEGAL_INSTRUMENT_TITLE.search(title)
                and not _METADATA_LABOR_CONTEXT.search(title)
                and not _LABOR_ISSUER.search(issuer)
            )
        )
        and not _DIRECT_LABOR_SCOPE.search(text)
    )


def _official_metadata_domain(title: str) -> str | None:
    """Suy ra domain mặc định khi tiêu đề chính thức chỉ rõ một cụm duy nhất."""

    value = title.casefold()
    if _METADATA_NON_LABOR_TITLE.search(value) and not re.search(
        r"bộ luật lao động|hợp đồng lao động|quan hệ lao động|người lao động",
        value,
        re.IGNORECASE,
    ):
        return None
    has_bhtn = bool(re.search(r"bảo hiểm thất nghiệp|luật việc làm|\bviệc làm\b", value))
    has_bhxh = bool(re.search(r"bảo hiểm xã hội|\bbhxh\b", value))
    if has_bhtn and has_bhxh:
        return None
    if has_bhtn:
        return "BHTN_TERMINATION"
    if has_bhxh:
        return "BHXH_HDLD"
    if _FULL_LABOR_DOCUMENT_TITLE.search(title):
        return "HDLD_LIFECYCLE"
    return None


def _official_metadata_labor_scope(title: str) -> bool:
    """Nhận diện văn bản mà tiêu đề chính thức đã khóa trong phạm vi lao động."""

    return _official_metadata_domain(title) is not None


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
    if classify_provision(text, document_title) == "OUT_OF_SCOPE":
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


def _inherit_ancestor_domain(
    provision_id: str,
    provisions_by_id: dict[str, dict],
    decisions_by_id: dict[str, str],
    *,
    allow_ancestor_context: bool = True,
) -> str | None:
    """Lấy nhãn domain từ ancestor gần nhất đã được phân loại trực tiếp."""

    if not allow_ancestor_context:
        return None
    parent_id = provisions_by_id.get(provision_id, {}).get("parent_id")
    seen: set[str] = set()
    while isinstance(parent_id, str) and parent_id not in seen:
        seen.add(parent_id)
        decision = decisions_by_id.get(parent_id)
        if decision == "OUT_OF_SCOPE":
            return None
        if decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
            return decision
        parent_id = provisions_by_id.get(parent_id, {}).get("parent_id")
    return None


def _document_allows_ancestor_context(title: str) -> bool:
    """Chỉ cho lan nhãn trong văn bản có tiêu đề domain mạnh."""

    return bool(
        re.search(
            r"bộ luật lao động|điều kiện lao động|quan hệ lao động|"
            r"bảo hiểm thất nghiệp|bảo hiểm xã hội|luật việc làm",
            title,
            re.IGNORECASE,
        )
    )


def _ancestor_child_compatible(text: str, inherited_domain: str) -> bool:
    """Kiểm tra tín hiệu cục bộ trước khi nhận nhãn từ ancestor."""

    value = " ".join(text.split())
    bhtn_local = _BHTN_CORE.search(value) and _BHTN_LINK.search(value)
    bhxh_local = _BHXH_CORE.search(value) and _BHXH_LABOR_LINK.search(value)
    if _OUT.search(value) and not (bhtn_local or _BHXH_WAGE_CONTRIBUTION.search(value)):
        return False
    if _HEALTH_CARE.search(value) and not (bhtn_local or bhxh_local):
        return False
    if inherited_domain == "HDLD_LIFECYCLE":
        return bool(
            _HDLD.search(value)
            or re.search(
                r"người lao động|người sử dụng lao động|hợp đồng|tiền lương|thời giờ|"
                r"nghỉ|việc làm|đối thoại|tranh chấp|thương lượng|kỷ luật",
                value,
                re.IGNORECASE,
            )
        )
    if inherited_domain == "BHTN_TERMINATION":
        return bool(bhtn_local or re.search(r"trợ cấp|hưởng|hồ sơ|thời gian", value, re.IGNORECASE))
    if inherited_domain == "BHXH_HDLD":
        return bool(
            bhxh_local or re.search(r"đóng|tham gia|bảo lưu|xác nhận|chốt", value, re.IGNORECASE)
        )
    return False


def _registry_local_domain(text: str, configured_domains: list[str]) -> str | None:
    """Lấy prior document registry khi nội dung cục bộ chỉ ra đúng một domain."""

    value = " ".join(text.split())
    matches = []
    if "HDLD_LIFECYCLE" in configured_domains and _HDLD_REGISTRY.search(value):
        matches.append("HDLD_LIFECYCLE")
    if (
        "BHTN_TERMINATION" in configured_domains
        and _BHTN_CORE.search(value)
        and _BHTN_LINK.search(value)
    ):
        matches.append("BHTN_TERMINATION")
    if (
        "BHXH_HDLD" in configured_domains
        and _BHXH_CORE.search(value)
        and _BHXH_LABOR_LINK.search(value)
        and _BHXH_LINK.search(value)
    ):
        matches.append("BHXH_HDLD")
    return matches[0] if len(matches) == 1 else None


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
    value = " ".join(text.split())
    if _BHTN_CORE.search(value) and _BHTN_LINK.search(value):
        return "BHTN_TERMINATION"
    # Tên quỹ không loại quy định tỷ lệ đóng từ tiền lương khỏi phạm vi nghĩa vụ BHXH.
    if _BHXH_WAGE_CONTRIBUTION.search(" ".join(text.split())):
        return "BHXH_HDLD"
    if _OUT.search(value):
        return "OUT_OF_SCOPE"
    if _BHXH_CORE.search(value) and _BHXH_LABOR_LINK.search(value) and _BHXH_LINK.search(value):
        return "BHXH_HDLD"
    if _HDLD.search(value):
        return "HDLD_LIFECYCLE"
    # Ngữ cảnh chỉ bổ sung chủ đề; nội dung phải có tín hiệu nghiệp vụ riêng.
    if (
        _BHTN_CORE.search(document_title)
        and _BHTN_LINK.search(value)
        and not re.search(
            r"đầu tư|gửi tiền|ngân hàng|trái phiếu", document_title + " " + value, re.IGNORECASE
        )
    ):
        return "BHTN_TERMINATION"
    if (
        _BHXH_CORE.search(document_title)
        and not _BHTN_CORE.search(value)
        and _BHXH_LABOR_LINK.search(value)
        and _BHXH_LINK.search(value)
    ):
        return "BHXH_HDLD"
    if (
        re.search(r"hợp đồng lao động|quan hệ lao động", document_title, re.IGNORECASE)
        and not re.search(r"hợp đồng (?:mua bán|tín dụng|vay|thuê|dịch vụ)", value, re.IGNORECASE)
        and re.search(r"hợp đồng|người lao động|người sử dụng lao động", value, re.IGNORECASE)
        and re.search(
            r"giao kết|ký kết|thực hiện|sửa đổi|tạm hoãn|chấm dứt|thời hạn", value, re.IGNORECASE
        )
    ):
        return "HDLD_LIFECYCLE"
    return "UNKNOWN"


def _action_target_domain(
    action: dict, versions_by_id: dict[str, dict], contexts: dict[str, str] | None = None
) -> str:
    """Xét nội dung version đích; bãi bỏ dùng version bị chấm dứt."""
    version_id = action.get("creates_version_id") or action.get("ends_version_id")
    version = versions_by_id.get(version_id, {})
    return classify_provision(
        version.get("text_normalized") or version.get("text") or "",
        (contexts or {}).get(version.get("provision_id"), ""),
        verification_status=version.get("verification_status"),
    )


def _verified_boundary_gate(relation: dict) -> bool:
    """Chỉ mở boundary khi relation đã xác minh và truy được source span."""

    clusters = relation.get("domain_clusters", relation.get("domain_cluster"))
    if isinstance(clusters, str):
        clusters = [clusters]
    return (
        _verified_relation_gate(relation) and isinstance(clusters, list) and "BOUNDARY" in clusters
    )


def _relation_endpoints_resolved(relation: dict) -> bool:
    """Xác nhận relation có định danh ổn định ở cả hai đầu."""

    return all(
        isinstance(relation.get(field), str) and relation[field].strip()
        for field in (
            "source_document_id",
            "target_document_id",
        )
    ) or all(
        isinstance(relation.get(field), str) and relation[field].strip()
        for field in (
            "source_document_key",
            "target_document_key",
        )
    )


def _verified_relation_gate(relation: dict) -> bool:
    """Kiểm tra chung cho relation/action trước khi mở đường dẫn pháp lý."""

    span = relation.get("source_span")
    return (
        relation.get("verification_status") == "VERIFIED"
        and relation.get("required_for_domain") is True
        and _relation_endpoints_resolved(relation)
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
    if any(
        isinstance(action, dict) and _verified_relation_gate(action) for action in action_ids or []
    ):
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
        if not _verified_relation_gate(action):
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
    if not isinstance(recorded_scope, str) or not _SHA256_RE.fullmatch(recorded_scope):
        raise ValueError(f"stage scope_config_sha256 is invalid: {directory}")
    if recorded_scope != scope_hash:
        raise ValueError(f"stage scope_config_sha256 mismatch: {directory}")
    outputs = run.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise ValueError(f"missing stage output checksums: {directory}")
    for name, expected in outputs.items():
        path = directory / name
        if not path.is_file() or _sha256(path) != expected:
            raise ValueError(f"stage output checksum mismatch: {path}")


def _verified_boundary_rows(
    directories: list[Path], catalog: dict, identity_by_id: dict[str, dict]
) -> list[dict]:
    """Đọc relation/action và chỉ giữ boundary có endpoint thật trong snapshot."""

    ids = {str(item.get("source_id")) for item in catalog.get("artifacts", [])}
    keys = {str(item.get("document_key")) for item in catalog.get("artifacts", [])}
    ids.update(identity_by_id)
    ids.update(
        str(row.get("document_candidate_id"))
        for row in identity_by_id.values()
        if row.get("document_candidate_id")
    )
    keys.update(
        str(row.get(field))
        for row in identity_by_id.values()
        for field in ("document_key", "number_normalized")
        if row.get(field)
    )
    rows = []
    seen: set[str] = set()
    for directory in directories:
        for path in sorted(directory.glob("*.jsonl")):
            for row in _load_jsonl(path):
                if not _verified_boundary_gate(row) or not _relation_endpoints_resolved(row):
                    continue
                source_ok = (
                    row.get("source_document_id") in ids or row.get("source_document_key") in keys
                )
                target_ok = (
                    row.get("target_document_id") in ids or row.get("target_document_key") in keys
                )
                relation_id = row.get("relation_id") or row.get("action_id")
                if (
                    not source_ok
                    or not target_ok
                    or not isinstance(relation_id, str)
                    or relation_id in seen
                ):
                    continue
                seen.add(relation_id)
                rows.append(
                    row
                    | {
                        "domain_decision": "BOUNDARY",
                        "labor_domain_eligible": True,
                    }
                )
    return sorted(rows, key=lambda row: row.get("relation_id") or row.get("action_id"))


def _endpoint_document_id(
    row: dict, prefix: str, identity_by_id: dict[str, dict], catalog: dict | None = None
) -> str | None:
    value = row.get(f"{prefix}_document_id")
    if isinstance(value, str) and value in identity_by_id:
        return value
    key = row.get(f"{prefix}_document_key")
    for document_id, document in identity_by_id.items():
        if key in {document.get("document_key"), document.get("number_normalized")}:
            return document_id
    for artifact in (catalog or {}).get("artifacts", []):
        if key in {artifact.get("document_key"), artifact.get("source_id")}:
            source_id = artifact.get("source_id")
            if isinstance(source_id, str) and source_id.strip():
                return source_id
    return None


def build_domain_scope(
    scope_path: str | Path,
    catalog_path: str | Path,
    identity_dir: str | Path,
    adjudication_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    output_dir: str | Path,
    *,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Dựng quyết định domain theo provision, không dùng whole-document anchor."""

    _scope, scope_hash = _scope_hash(scope_path)
    catalog, catalog_sha256 = load_catalog(catalog_path)
    if catalog["catalog_lineage"]["scope_config_sha256"] != scope_hash:
        raise ValueError("catalog scope_config_sha256 mismatch")
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=catalog["snapshot_cutoff"],
            catalog_sha256=catalog_sha256,
        )
        if review_resolution_path is not None
        else None
    )
    directories = [
        Path(identity_dir),
        Path(adjudication_dir),
        Path(reconstruction_dir),
        Path(promotion_dir),
    ]
    for directory in directories:
        _stage_check(directory, catalog_sha256, scope_hash)
    identity_rows = _load_jsonl(Path(identity_dir) / "documents.jsonl")
    identity_by_id: dict[str, dict] = {}
    for row in identity_rows:
        document_id = row.get("document_id")
        if isinstance(document_id, str) and (
            document_id not in identity_by_id or row.get("is_canonical") is True
        ):
            identity_by_id[document_id] = row
    reconstruction = Path(reconstruction_dir)
    provisions = _load_jsonl(reconstruction / "provision_identities.jsonl")
    versions = _load_jsonl(reconstruction / "provision_versions.jsonl")
    # Chỉ lấy nội dung nguồn trực tiếp của ancestor, không lấy bản gộp các sibling.
    direct_text: dict[str, list[str]] = defaultdict(list)
    for version in versions:
        if version.get("version_kind") == "SOURCE_SNAPSHOT_CANDIDATE" and version.get(
            "verification_status"
        ) not in {"UNKNOWN", "CONFLICT"}:
            direct_text[version["provision_id"]].append(version.get("text_normalized") or "")
    provision_by_id = {row["provision_id"]: row for row in provisions}
    contexts = {}
    for provision in provisions:
        title = identity_by_id.get(provision["document_id"], {}).get("title", "")
        parent_id = provision.get("parent_id")
        seen = set()
        while parent_id in provision_by_id and parent_id not in seen:
            seen.add(parent_id)
            parent = provision_by_id[parent_id]
            if parent["document_id"] != provision["document_id"]:
                break
            parent_text = "\n".join(direct_text.get(parent_id, []))
            if classify_provision(parent_text) == "OUT_OF_SCOPE":
                title = ""
                break
            if _strong_title_terms(parent_text):
                title = parent_text
                break
            parent_id = parent.get("parent_id")
        contexts[provision["provision_id"]] = title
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
    registry_domains = {
        row.get("document_key"): tuple(row.get("domain_clusters") or [])
        for row in _scope.get("document_registry", [])
        if isinstance(row.get("document_key"), str)
    }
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
            contexts.get(provision_id, title),
            verification_status=("UNKNOWN" if blocked else provision.get("verification_status")),
        )
        metadata_out_of_scope = False
        metadata_labor_scope = False
        registry_domain = None
        if decision == "UNKNOWN" and not blocked:
            registry_domain = _registry_local_domain(
                text,
                list(
                    registry_domains.get(
                        identity_by_id.get(document_id, {}).get("number_normalized"), ()
                    )
                ),
            )
            if registry_domain is not None:
                decision = registry_domain
            elif (metadata_domain := _official_metadata_domain(title)) is not None:
                decision = metadata_domain
                metadata_labor_scope = True
            elif _official_metadata_out_of_scope(
                title,
                text,
                identity_by_id.get(document_id, {}).get("issuer_name_raw", ""),
            ):
                decision = "OUT_OF_SCOPE"
                metadata_out_of_scope = True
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
            }
            | (
                {"domain_decision_basis": "DOCUMENT_REGISTRY_LOCAL_CONTENT"}
                if registry_domain
                else {}
            )
            | (
                {"domain_decision_basis": "OFFICIAL_METADATA_LABOR_SCOPE"}
                if metadata_labor_scope
                else {}
            )
            | (
                {"domain_decision_basis": "OFFICIAL_METADATA_OUT_OF_SCOPE"}
                if metadata_out_of_scope
                else {}
            )
        )
    decisions_by_id = {
        row["provision_id"]: row["domain_decision"]
        for row in provision_rows
        if isinstance(row.get("provision_id"), str)
    }
    ancestor_context_by_document = {
        document_id: _document_allows_ancestor_context(
            identity_by_id.get(document_id, {}).get("title", "")
        )
        for document_id in identity_by_id
    }
    for row in sorted(provision_rows, key=lambda item: len(item.get("path_raw") or [])):
        provision_id = row.get("provision_id")
        if (
            not isinstance(provision_id, str)
            or row.get("domain_decision") != "UNKNOWN"
            or not text_by_provision.get(provision_id)
            or status_by_provision.get(provision_id, set()) & {"UNKNOWN", "CONFLICT"}
        ):
            continue
        inherited = _inherit_ancestor_domain(
            provision_id,
            provision_by_id,
            decisions_by_id,
            allow_ancestor_context=ancestor_context_by_document.get(row.get("document_id"), False),
        )
        if inherited is not None and _ancestor_child_compatible(
            "\n".join(text_by_provision[provision_id]), inherited
        ):
            row["domain_decision"] = inherited
            row["domain_cluster"] = inherited
            row["labor_domain_eligible"] = True
            row["domain_decision_basis"] = "STRUCTURAL_ANCESTOR_CONTEXT"
            decisions_by_id[provision_id] = inherited
    boundary_rows = _verified_boundary_rows(
        [Path(adjudication_dir), reconstruction, Path(promotion_dir)], catalog, identity_by_id
    )
    for boundary in boundary_rows:
        relation_id = boundary.get("relation_id") or boundary.get("action_id")
        source_document_id = _endpoint_document_id(boundary, "source", identity_by_id, catalog)
        target_document_id = _endpoint_document_id(boundary, "target", identity_by_id, catalog)
        if source_document_id is None or target_document_id is None:
            continue
        provision_rows.append(
            {
                "provision_id": f"boundary:{relation_id}",
                "document_id": source_document_id,
                "domain_decision": "BOUNDARY",
                "domain_cluster": "BOUNDARY",
                "relation_id": relation_id,
                "source_document_id": source_document_id,
                "target_document_id": target_document_id,
                "source_span": boundary["source_span"],
                "labor_domain_eligible": True,
            }
        )
        for document_id in (source_document_id, target_document_id):
            document = documents.setdefault(
                document_id, {"document_id": document_id, "domain_clusters": []}
            )
            document["domain_clusters"] = sorted(set(document["domain_clusters"]) | {"BOUNDARY"})
    promotion = Path(promotion_dir)
    promoted_versions = _load_jsonl(promotion / "normative_provision_versions.jsonl")
    versions_by_id = {row["version_id"]: row for row in versions}
    versions_by_id.update({row["version_id"]: row for row in promoted_versions})
    action_rows = []
    boundary_ids = {row.get("relation_id") or row.get("action_id") for row in boundary_rows}
    for action in _load_jsonl(Path(promotion_dir) / "normative_legislative_actions.jsonl"):
        action_id = action.get("relation_id") or action.get("action_id")
        provision_decision = _action_target_domain(action, versions_by_id, contexts)
        if action_id in boundary_ids and _verified_boundary_gate(action):
            decision = "IN_SCOPE_SOURCE_BACKED"
        elif provision_decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
            decision = "IN_SCOPE_TARGET_PROVISION_SOURCE"
        elif provision_decision == "OUT_OF_SCOPE":
            decision = "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED"
        else:
            decision = "UNRESOLVED_NO_SOURCE_PATH"
        action_rows.append(
            action
            | {
                "domain_decision": decision,
                "labor_domain_eligible": decision
                in {"IN_SCOPE_SOURCE_BACKED", "IN_SCOPE_TARGET_PROVISION_SOURCE"},
                "normative_transition_eligible": True,
            }
        )
    action_rows.extend(
        row
        | {
            "domain_decision": "IN_SCOPE_SOURCE_BACKED",
            "labor_domain_eligible": True,
            "normative_transition_eligible": True,
        }
        for row in boundary_rows
    )
    selected_versions = [
        row
        for row in promoted_versions
        if _action_target_domain(
            {"creates_version_id": row["version_id"]}, versions_by_id, contexts
        )
        in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}
    ]
    # Version bổ sung có thể chưa có identity trong cây reconstruction ban đầu.
    document_by_provision = {row["provision_id"]: row["document_id"] for row in provisions}
    target_by_version = {
        row["creates_version_id"]: row["target_entity_id"]
        for row in action_rows
        if row.get("creates_version_id") and row.get("target_entity_type") == "DOCUMENT"
    }
    for version in selected_versions:
        document_id = document_by_provision.get(version["provision_id"]) or target_by_version.get(
            version["version_id"]
        )
        if document_id not in identity_by_id:
            raise ValueError(f"missing selected version document: {version['version_id']}")
        decision = _action_target_domain(
            {"creates_version_id": version["version_id"]}, versions_by_id, contexts
        )
        document = documents.setdefault(
            document_id, {"document_id": document_id, "domain_clusters": []}
        )
        document["domain_clusters"] = sorted(set(document["domain_clusters"]) | {decision})
    selected_intervals = [
        row
        for row in _load_jsonl(promotion / "normative_effectivity_intervals.jsonl")
        if row.get("version_id") in {item.get("version_id") for item in selected_versions}
    ]
    selected_actions = [row for row in action_rows if row["labor_domain_eligible"]]
    if resolution is not None:
        try:
            apply_owned_resolutions(
                action_rows,
                resolution,
                "domain_scope",
                case_fields={"DOMAIN_TRANSITION": ("action_id",)},
                positive_predicates={
                    "DOMAIN_TRANSITION": lambda row: str(row.get("domain_decision", "")).startswith(
                        "IN_SCOPE"
                    )
                },
                case_types={"DOMAIN_TRANSITION"},
            )
            apply_owned_resolutions(
                provision_rows,
                resolution,
                "domain_scope",
                case_fields={"DOMAIN_SCOPE": ("provision_id",)},
                positive_predicates={
                    "DOMAIN_SCOPE": lambda row: (
                        row.get("domain_decision")
                        in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}
                    )
                },
                case_types={"DOMAIN_SCOPE"},
            )
        except ReviewResolutionError as error:
            raise ValueError(str(error)) from error
        selected_actions = [row for row in action_rows if row["labor_domain_eligible"]]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows_by_name = {
        "domain_documents.jsonl": [
            row | {"labor_domain_eligible": True}
            for row in sorted(documents.values(), key=lambda row: row["document_id"])
        ],
        "verified_action_domain_decisions.jsonl": selected_actions,
        "promoted_transition_domain_decisions.jsonl": action_rows,
        "provision_domain_decisions.jsonl": provision_rows,
        "domain_normative_provision_versions.jsonl": selected_versions,
        "domain_normative_effectivity_intervals.jsonl": selected_intervals,
        "domain_normative_legislative_actions.jsonl": selected_actions,
    }
    output_sha256 = {name: _write_jsonl(output / name, rows) for name, rows in rows_by_name.items()}
    counts = Counter(row["domain_decision"] for row in provision_rows)
    counts.update(
        {
            "domain_documents": len(rows_by_name["domain_documents.jsonl"]),
            "verified_action_domain_decisions": len(
                rows_by_name["verified_action_domain_decisions.jsonl"]
            ),
            "promoted_transition_domain_decisions": len(
                rows_by_name["promoted_transition_domain_decisions.jsonl"]
            ),
            "provision_domain_decisions": len(rows_by_name["provision_domain_decisions.jsonl"]),
            "domain_normative_provision_versions": len(
                rows_by_name["domain_normative_provision_versions.jsonl"]
            ),
            "domain_normative_effectivity_intervals": len(
                rows_by_name["domain_normative_effectivity_intervals.jsonl"]
            ),
            "domain_normative_legislative_actions": len(
                rows_by_name["domain_normative_legislative_actions.jsonl"]
            ),
        }
    )
    counts.update(
        {
            f"provision_domain:{decision}": count
            for decision, count in Counter(row["domain_decision"] for row in provision_rows).items()
        }
    )
    counts.update(
        {
            f"promoted_transition_domain:{decision}": count
            for decision, count in Counter(row["domain_decision"] for row in action_rows).items()
        }
    )
    run = {
        "schema_version": 2,
        "status": "SUCCEEDED",
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": scope_hash,
        "inputs": {
            "identity_documents": _sha256(Path(identity_dir) / "documents.jsonl"),
            "adjudication_queue": _sha256(Path(adjudication_dir) / "priority_review_queue.jsonl"),
            "reconstruction_legislative_actions.jsonl": _sha256(
                reconstruction / "legislative_actions.jsonl"
            ),
            "reconstruction_provision_identities.jsonl": _sha256(
                reconstruction / "provision_identities.jsonl"
            ),
            "reconstruction_provision_versions.jsonl": _sha256(
                reconstruction / "provision_versions.jsonl"
            ),
            "promotion_normative_legislative_actions.jsonl": _sha256(
                promotion / "normative_legislative_actions.jsonl"
            ),
            "promotion_normative_provision_versions.jsonl": _sha256(
                promotion / "normative_provision_versions.jsonl"
            ),
            "promotion_normative_effectivity_intervals.jsonl": _sha256(
                promotion / "normative_effectivity_intervals.jsonl"
            ),
            "promotion_transition_promotion_decisions.jsonl": _sha256(
                promotion / "transition_promotion_decisions.jsonl"
            ),
        },
        "counts": dict(sorted(counts.items())),
        "output_sha256": output_sha256,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if resolution is not None:
        run["inputs"]["review_resolution"] = {
            "path": resolution.path.as_posix(),
            "sha256": resolution.sha256,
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
    parser.add_argument("--review-resolution")
    args = parser.parse_args(argv)
    result = build_domain_scope(
        args.scope,
        args.catalog,
        args.identity_dir,
        args.adjudication_dir,
        args.reconstruction_dir,
        args.promotion_dir,
        args.output_dir,
        review_resolution_path=args.review_resolution,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
