"""Gate provision-level cho ba cụm domain pháp luật đã khóa."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.action_targets import _DOCUMENT_NUMBER, _normalized_number
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _stable_id
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    is_fail_closed_decision,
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
    "b0_legislative_actions.jsonl",
    "b0_provision_versions.jsonl",
    "source_dependency_candidates.jsonl",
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
# Số năm đã đóng nêu như điều kiện hưởng chế độ, không phải nghĩa vụ tham gia/đóng.
_BHXH_DURATION_CONDITION = re.compile(
    r"(?:có\s+)?(?:đủ|từ đủ|trên)\s+\d+\s+năm\s+đóng\s+bảo\s+hiểm\s+xã\s+hội", re.IGNORECASE
)
_BHXH_WAGE_CONTRIBUTION = re.compile(
    r"(?:\d+(?:[.,]\d+)?\s*%\s+tiền lương làm căn cứ đóng bảo hiểm xã hội"
    r"(?:\s+bắt buộc)?\s+vào quỹ|tiền lương tháng đóng bảo hiểm xã hội)",
    re.IGNORECASE,
)
_BHXH_COVERAGE_EXCEPTION = re.compile(
    r"không\s+thuộc\s+đối\s+tượng\s+tham\s+gia\s+bảo\s+hiểm\s+xã\s+hội\s+bắt\s+buộc",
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
_NON_LABOR_CONTRACT = re.compile(
    r"hợp đồng (?:mua bán|tín dụng|vay|thuê(?! lại lao động)|dịch vụ|khám bệnh|chữa bệnh)",
    re.IGNORECASE,
)
_NON_HDLD_INSURANCE_SUBJECT = re.compile(
    r"cán bộ,? công chức|cán bộ, công chức, viên chức|sĩ quan|quân nhân|hạ sĩ quan|"
    r"bảo hiểm xã hội tự nguyện",
    re.IGNORECASE,
)
_INDEPENDENT_DOCUMENT_TOPIC = re.compile(
    r"giáo dục nghề nghiệp|chứng chỉ kỹ năng nghề|kỹ năng nghề quốc gia|"
    r"giám định tư pháp|tiêu chuẩn thương tật|tiêu chuẩn bệnh tật|"
    r"miễn,? giảm thuế|kiểm toán độc lập|phòng,? chống tệ nạn xã hội|cai nghiện ma túy|"
    r"bảo trợ xã hội|cơ sở trợ giúp xã hội|khám giám định|"
    r"bảo hiểm xã hội một lần|chính sách việc làm công|"
    r"phụ cấp khu vực|phụ cấp thâm niên (?:đối với )?nhà giáo|phụ cấp chống dịch|"
    r"phụ cấp đặc thù.*(?:công chức|viên chức|y tế)|thi nâng ngạch|"
    r"tiêu chuẩn viên chức|bảng lương.*(?:công chức|lực lượng vũ trang|cán bộ lãnh đạo)|"
    r"chế độ tiền lương.*công chức|"
    r"giáo dục quốc dân|học phí|vận động viên|huấn luyện viên thể thao|"
    r"sinh hoạt phí.*cán bộ|trợ cấp mất sức lao động|"
    r"(?:lao động|chuyên gia) Việt Nam đi làm việc.*ở n[uư]ớc ngoài|"
    r"chuyển doanh nghiệp nhà nước thành.*cổ phần|thành lập tập đoàn kinh doanh|"
    r"quản lý các hoạt động văn hoá|\bconstitution\b",
    re.IGNORECASE,
)
_ADMINISTRATIVE_DOCUMENT_TOPIC = re.compile(
    r"chức năng,? nhiệm vụ,? quyền hạn.*(?:cơ cấu tổ chức|tổ chức bộ máy)|"
    r"phân định thẩm quyền.*quản lý nhà nước|"
    r"thẩm quyền (?:xử phạt|lập biên bản)|thẩm quyền,? thủ tục xử phạt|"
    r"thủ tục xử phạt vi phạm hành chính|thời hiệu xử phạt vi phạm hành chính|"
    r"kinh phí.*(?:ngân sách|hoạt động của tổ chức|bảo vệ môi trường)",
    re.IGNORECASE,
)
_EMPLOYMENT_DOCUMENT_TOPIC = re.compile(
    r"quy chế lao động|tuyển (?:dụng|chọn).*?(?:lao động|người nước ngoài)|"
    r"tuyển lao động|quản lý người nước ngoài làm việc|giấy phép lao động|lao động là người tàn tật|"
    r"(?:sử dụng|chấm dứt sử dụng) lao động|lao động dôi dư|"
    r"hòa giải (?:viên )?lao động|trọng tài lao động|lao động chưa thành niên|"
    r"người dưới 15 tuổi làm việc|dân chủ ở doanh nghiệp|"
    r"lĩnh vực lao động|vi phạm quy định về tiền lương|"
    r"(?:thang lương|bảng lương|xếp lương|phụ cấp).*?(?:công ty|doanh nghiệp)|"
    r"thỏa [uư][ớở]c lao động",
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
        re.search(r"cán bộ|công chức|giáo dục nghề nghiệp|phạm nhân", title, re.IGNORECASE)
        or (
            re.search(r"ở n[uư]ớc ngoài", title, re.IGNORECASE)
            and (re.search(r"lĩnh vực lao động", title, re.IGNORECASE) or _BHXH_CORE.search(title))
        )
        or (
            re.search(r"viên chức", title, re.IGNORECASE)
            and not re.search(r"công ty|doanh nghiệp", title, re.IGNORECASE)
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
    """Chặn chủ đề riêng trái ngữ cảnh, không bắt phần con lặp lại từ khóa."""

    value = " ".join(text.split())
    bhtn_local = _BHTN_CORE.search(value) and _BHTN_LINK.search(value)
    bhxh_local = _BHXH_CORE.search(value) and _BHXH_LABOR_LINK.search(value)
    if _OUT.search(value) and not (bhtn_local or _BHXH_WAGE_CONTRIBUTION.search(value)):
        return False
    if _NON_LABOR_CONTRACT.search(value):
        return False
    if (
        _HEALTH_CARE.search(value)
        and not (bhtn_local or bhxh_local)
        and (
            inherited_domain != "HDLD_LIFECYCLE"
            or re.search(r"khám bệnh|chữa bệnh|bệnh viện|thuốc|chi phí", value, re.IGNORECASE)
        )
    ):
        return False
    if inherited_domain == "BHXH_HDLD" and _NON_HDLD_INSURANCE_SUBJECT.search(value):
        return bool(_HDLD.search(value))
    return inherited_domain in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}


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


def _iter_jsonl(path: Path):
    """Đọc từng record, giữ hành vi file tùy chọn của consumer cũ."""
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"invalid JSON at {path}:{number}") from error
            if not isinstance(value, dict):
                raise TypeError(f"invalid record at {path}:{number}")
            yield value


def _load_jsonl(path: Path) -> list[dict]:
    return list(_iter_jsonl(path))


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
    # Ngoại lệ tham gia BHXH của người lao động vẫn là quy tắc xác định đối tượng đóng.
    if _BHXH_LABOR_LINK.search(value) and _BHXH_COVERAGE_EXCEPTION.search(value):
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


def _source_topic_domain(text: str, *, document_metadata: bool = False) -> str:
    """Nhận chủ đề từ tiêu đề/câu dẫn nguồn, kể cả chủ đề ngoài domain."""
    text = " ".join(text.split())
    if (
        document_metadata
        and re.search(r"ở n[uư]ớc ngoài", text, re.IGNORECASE)
        and (re.search(r"lĩnh vực lao động", text, re.IGNORECASE) or _BHXH_CORE.search(text))
    ):
        return "UNKNOWN"
    if _ADMINISTRATIVE_DOCUMENT_TOPIC.search(text):
        return "OUT_OF_SCOPE"
    decision = classify_provision(text)
    if decision != "UNKNOWN":
        return decision
    if (
        _HEALTH_CARE.search(text)
        and _BHXH_CORE.search(text)
        and _BHXH_LINK.search(text)
        and _BHTN_CORE.search(text)
        and not _OUT.search(text)
        and not _INDEPENDENT_DOCUMENT_TOPIC.search(text)
    ):
        return "UNKNOWN"
    if (
        _NON_LABOR_CONTRACT.search(text)
        or _HEALTH_CARE.search(text)
        or _METADATA_NON_LABOR_TITLE.search(text)
        or _NON_HDLD_INSURANCE_SUBJECT.search(text)
        or _INDEPENDENT_DOCUMENT_TOPIC.search(text)
    ):
        return "OUT_OF_SCOPE"
    if _BHTN_CORE.search(text) and (
        not _BHXH_CORE.search(text)
        or re.search(r"bảo hiểm xã hội\s+về\s+bảo hiểm thất nghiệp", text, re.IGNORECASE)
    ):
        return "BHTN_TERMINATION"
    if re.search(r"đóng bảo hiểm xã hội bắt buộc", text, re.IGNORECASE):
        return "BHXH_HDLD"
    if re.search(r"bộ luật lao động", text, re.IGNORECASE):
        return "HDLD_LIFECYCLE"
    if _EMPLOYMENT_DOCUMENT_TOPIC.search(text):
        return "HDLD_LIFECYCLE"
    return (_official_metadata_domain(text) or "UNKNOWN") if document_metadata else "UNKNOWN"


def _classify_source_domain(
    text: str,
    *,
    heading_text: str = "",
    node_type: str = "",
    ancestors: list[dict] | None = None,
    document_title: str = "",
    issuer: str = "",
    configured_domains: list[str] | None = None,
    blocked_reason: str | None = None,
) -> dict:
    """Phân loại trong đơn vị ngữ nghĩa; không lấy nội dung của sibling làm căn cứ."""
    context, context_id, inherited, parent_type = document_title, None, "UNKNOWN", ""
    ancestor_blocked = False
    for ancestor in reversed(ancestors or []):
        if (
            ancestor.get("domain_decision_reason", "").startswith("SOURCE_")
            and ancestor.get("domain_decision") == "UNKNOWN"
        ):
            context = ""
            ancestor_blocked = True
            break
        parent_text = "\n".join(
            value
            for value in (ancestor.get("heading_text"), ancestor.get("direct_content"))
            if value
        )
        inherited = ancestor.get("domain_decision") or _source_topic_domain(parent_text)
        if inherited == "UNKNOWN":
            continue
        context = parent_text
        if _source_topic_domain(parent_text) == "UNKNOWN":
            context = "\n".join(
                value
                for value in (ancestor.get("domain_context") or document_title, parent_text)
                if value
            )
        context_id = ancestor.get("provision_id")
        parent_type = ancestor.get("node_type", "")
        break

    def result(decision: str, basis: str, reason: str) -> dict:
        return {
            "domain_decision": decision,
            "domain_cluster": decision,
            "labor_domain_eligible": decision
            in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"},
            "domain_decision_basis": basis,
            "domain_decision_reason": reason,
            "domain_context": context,
            "domain_context_source_provision_id": context_id,
        }

    if blocked_reason:
        return result("UNKNOWN", "SOURCE_BLOCKER", blocked_reason)
    local = "\n".join(value for value in (heading_text, text) if value)
    decision = classify_provision(local)
    if (
        node_type == "POINT"
        and parent_type == "CLAUSE"
        and inherited == "BHXH_HDLD"
        and _BHXH_COVERAGE_EXCEPTION.search(context)
        and re.match(r"^(?:[a-zđ]\)\s*)?(?:Người|Các\s+đối\s+tượng)\b", local, re.IGNORECASE)
    ):
        return result(inherited, "STRUCTURAL_ANCESTOR_CONTEXT", "ANCESTOR_TOPIC")
    # Điểm con bị loại vẫn kế thừa exclusion nếu không có tín hiệu BHXH trực tiếp.
    if (
        inherited == "OUT_OF_SCOPE"
        and node_type == "POINT"
        and parent_type == "CLAUSE"
        and (decision != "BHXH_HDLD" or _BHXH_DURATION_CONDITION.search(local))
    ):
        return result("OUT_OF_SCOPE", "STRUCTURAL_ANCESTOR_CONTEXT", "ANCESTOR_EXCLUDED_TOPIC")
    if decision != "UNKNOWN":
        basis = (
            "DIRECT_SOURCE_CONTENT" if classify_provision(text) == decision else "SOURCE_HEADING"
        )
        context = heading_text or text
        context_id = None
        return result(decision, basis, "SOURCE_CONTENT_TOPIC")
    if (
        node_type not in {"CLAUSE", "POINT"}
        and _BHXH_CORE.search(local)
        and re.search(r"bắt buộc", local, re.IGNORECASE)
        and re.search(r"tự nguyện", local, re.IGNORECASE)
        and _source_topic_domain(document_title, document_metadata=True) != "OUT_OF_SCOPE"
    ):
        context, context_id = local, None
        return result("UNKNOWN", "UNRESOLVED_DOMAIN_CONTEXT", "MIXED_DOCUMENT_REQUIRES_LOCAL_SCOPE")
    heading_domain = (
        _source_topic_domain(local) if node_type not in {"CLAUSE", "POINT"} else "UNKNOWN"
    )
    if heading_domain != "UNKNOWN":
        context = local
        context_id = None
        basis = (
            "SOURCE_HEADING"
            if _source_topic_domain(heading_text) == heading_domain
            else "DIRECT_SOURCE_CONTENT"
        )
        return result(heading_domain, basis, "SOURCE_HEADING_TOPIC")
    if ancestor_blocked:
        return result("UNKNOWN", "SOURCE_BLOCKER", "SOURCE_ANCESTOR_CONTEXT_UNRESOLVED")
    if (
        _NON_LABOR_CONTRACT.search(local)
        or (_INDEPENDENT_DOCUMENT_TOPIC.search(local) and inherited in {"UNKNOWN", "OUT_OF_SCOPE"})
        or (
            _METADATA_NON_LABOR_TITLE.search(local)
            and _source_topic_domain(local) == "OUT_OF_SCOPE"
            and not (inherited == "HDLD_LIFECYCLE" and _ancestor_child_compatible(local, inherited))
        )
    ):
        return result("OUT_OF_SCOPE", "DIRECT_SOURCE_CONTENT", "INDEPENDENT_NON_LABOR_TOPIC")
    if inherited == "OUT_OF_SCOPE":
        return result(inherited, "STRUCTURAL_ANCESTOR_CONTEXT", "ANCESTOR_EXCLUDED_TOPIC")
    if inherited != "UNKNOWN":
        if _ancestor_child_compatible(local, inherited):
            return result(inherited, "STRUCTURAL_ANCESTOR_CONTEXT", "ANCESTOR_TOPIC")
        return result("OUT_OF_SCOPE", "DIRECT_SOURCE_CONTENT", "INDEPENDENT_NON_LABOR_TOPIC")
    registry_domain = _registry_local_domain(local, configured_domains or [])
    if registry_domain:
        return result(registry_domain, "DOCUMENT_REGISTRY_LOCAL_CONTENT", "REGISTRY_CONTENT_TOPIC")
    metadata_domain = _source_topic_domain(document_title, document_metadata=True)
    if metadata_domain != "UNKNOWN" and (
        metadata_domain == "OUT_OF_SCOPE" or not _requires_provision_scope(document_title)
    ):
        if metadata_domain == "OUT_OF_SCOPE" or _ancestor_child_compatible(local, metadata_domain):
            return result(metadata_domain, "OFFICIAL_METADATA_TOPIC", "OFFICIAL_DOCUMENT_TOPIC")
        return result("OUT_OF_SCOPE", "DIRECT_SOURCE_CONTENT", "INDEPENDENT_NON_LABOR_TOPIC")
    if _official_metadata_out_of_scope(document_title, local, issuer):
        return result(
            "OUT_OF_SCOPE", "OFFICIAL_METADATA_OUT_OF_SCOPE", "OFFICIAL_NON_LABOR_DOCUMENT"
        )
    reason = (
        "MIXED_DOCUMENT_REQUIRES_LOCAL_SCOPE"
        if _requires_provision_scope(document_title)
        else "NO_RESOLVED_DOMAIN_CONTEXT"
    )
    return result("UNKNOWN", "UNRESOLVED_DOMAIN_CONTEXT", reason)


def _action_target_domain(
    action: dict,
    versions_by_id: dict[str, dict],
    contexts: dict[str, str] | None = None,
    *,
    domain_decisions: dict[str, str] | None = None,
) -> str:
    """Giữ tác động tới lõi ở cả hai đầu, không bỏ version bị kết thúc."""
    ids = [action[key] for key in ("creates_version_id", "ends_version_id") if action.get(key)]
    if not ids or any(version_id not in versions_by_id for version_id in ids):
        return "UNKNOWN"
    decisions = []
    for version_id in ids:
        version = versions_by_id[version_id]
        provision_id = version.get("provision_id")
        if domain_decisions is not None and version.get("version_kind") in {
            "SOURCE_SNAPSHOT_CANDIDATE",
            "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE",
        }:
            decisions.append(
                domain_decisions.get(provision_id, "UNKNOWN")
                if isinstance(provision_id, str)
                else "UNKNOWN"
            )
            continue
        decision = _classify_source_domain(
            version.get("text_normalized") or version.get("text") or "",
            ancestors=[
                {
                    "direct_content": (
                        (contexts or {}).get(provision_id, "")
                        if isinstance(provision_id, str)
                        else ""
                    ),
                    "node_type": "CLAUSE",
                }
            ],
            node_type="POINT",
            blocked_reason=(
                "SOURCE_VERIFICATION_UNRESOLVED"
                if version.get("verification_status") in {"UNKNOWN", "CONFLICT"}
                else None
            ),
        )["domain_decision"]
        inherited = (
            (domain_decisions or {}).get(provision_id) if isinstance(provision_id, str) else None
        )
        if (
            decision == "UNKNOWN"
            and version.get("verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
            and inherited in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}
        ):
            # Version đã xác minh vẫn thuộc identity lõi đã phân loại từ nguồn.
            decision = inherited
        decisions.append(decision)
    return next(
        (decision for decision in decisions if decision not in {"OUT_OF_SCOPE", "UNKNOWN"}),
        "OUT_OF_SCOPE" if all(decision == "OUT_OF_SCOPE" for decision in decisions) else "UNKNOWN",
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


def build_provision_domain_scope(
    scope_path: str | Path,
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Phân domain từ nguồn trước temporal; candidate chỉ giữ phụ thuộc để xử lý."""
    from labor_law_rag.cross_document.adjudication import (
        _atomic_json,
        _atomic_jsonl,
        _disk_jsonl_index,
        _json_lines,
        _load_run,
        _verified_output,
    )

    scope, scope_hash = _scope_hash(scope_path)
    catalog, catalog_hash = load_catalog(catalog_path)
    if catalog["catalog_lineage"]["scope_config_sha256"] != scope_hash:
        raise ValueError("catalog scope_config_sha256 mismatch")
    inputs = {
        "catalog": {"path": str(Path(catalog_path).resolve()), "sha256": catalog_hash},
        "scope_config": {"path": str(Path(scope_path).resolve()), "sha256": scope_hash},
    }
    paths = {}
    for key, directory, name in (
        ("identity_documents", identity_dir, "documents.jsonl"),
        ("structure_candidates", structure_dir, "structure_candidates.jsonl"),
        ("document_relation_candidates", relations_dir, "document_relation_candidates.jsonl"),
    ):
        directory = Path(directory)
        run = _load_run(directory, key)
        path = _verified_output(run, directory, name, catalog_hash, key)
        recorded_scope = run.get("scope_config_sha256", scope_hash)
        if recorded_scope != scope_hash or run.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
            raise ValueError(f"source scope input snapshot mismatch: {key}")
        paths[key] = path
        inputs[key] = {"path": str(path.resolve()), "sha256": _sha256(path)}
        inputs[f"{key}_run"] = {
            "path": str((directory / "run.json").resolve()),
            "sha256": _sha256(directory / "run.json"),
        }
    identity_hash = inputs["identity_documents"]["sha256"]
    structure_run = _load_run(Path(structure_dir), "structure")
    if structure_run.get("input_identity_documents_sha256") != identity_hash:
        raise ValueError("source scope identity lineage mismatch")
    aliases = _verified_output(
        _load_run(Path(identity_dir), "identity"),
        Path(identity_dir),
        "external_aliases.jsonl",
        catalog_hash,
        "identity aliases",
    )
    inputs["identity_external_aliases"] = {
        "path": str(aliases.resolve()),
        "sha256": _sha256(aliases),
    }
    relation_run = _load_run(Path(relations_dir), "relations")
    if relation_run.get("input_external_aliases_sha256") != _sha256(aliases):
        raise ValueError("source scope relation identity lineage mismatch")
    documents = {}
    for row in _json_lines(paths["identity_documents"], "identity"):
        document_id = row["document_id"]
        if document_id not in documents or row.get("is_canonical") is True:
            documents[document_id] = row
    registry = {
        row["document_key"]: row.get("domain_clusters", [])
        for row in scope.get("document_registry", [])
    }
    summaries = {
        key: {"document_id": key, "counts": Counter(), "processing_required": False}
        for key in documents
    }
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    basis_counts, unknown_reasons = Counter(), Counter()

    def decisions():
        stack = []
        for node in _json_lines(paths["structure_candidates"], "structure"):
            document = documents.get(node.get("document_id"))
            if document is None:
                raise ValueError("source scope node document is missing")
            parent_id = node.get("parent_node_candidate_id")
            while stack and stack[-1]["node_candidate_id"] != parent_id:
                stack.pop()
            if parent_id is not None and (
                not stack
                or any(
                    node.get(key) != stack[-1].get(key)
                    for key in ("document_id", "artifact_id", "source_content_sha256")
                )
                or node["structure_path"][:-1] != stack[-1]["structure_path"]
            ):
                raise ValueError("source scope parent/source mismatch")
            text = node.get("direct_content") or ""
            if text and hashlib.sha256(text.encode()).hexdigest() != node.get(
                "direct_content_sha256"
            ):
                raise ValueError("source scope direct content checksum mismatch")
            if not node.get("source_locator") or not _SHA256_RE.fullmatch(
                str(node.get("source_content_sha256", ""))
            ):
                raise ValueError("source scope provenance is missing")
            blocked_reason = None
            if node.get("structure_issues"):
                blocked_reason = "SOURCE_STRUCTURE_ISSUES"
            elif node.get("verification_status") in {"UNKNOWN", "CONFLICT"}:
                blocked_reason = "SOURCE_VERIFICATION_UNRESOLVED"
            elif document.get("identity_status") not in {
                "UNIQUE_NUMBER",
                "UNIQUE_COMPOSITE_KEY",
                "EXACT_DUPLICATE",
                "COMPOSITE_KEY_MATCH",
            }:
                blocked_reason = "SOURCE_IDENTITY_UNRESOLVED"
            domain = _classify_source_domain(
                text,
                heading_text=node.get("heading_text") or "",
                node_type=node["node_type"],
                ancestors=stack,
                document_title=document.get("title", ""),
                issuer=document.get("issuer_name_raw", ""),
                configured_domains=registry.get(document.get("number_normalized"), []),
                blocked_reason=blocked_reason,
            )
            decision = domain["domain_decision"]
            basis_counts[domain["domain_decision_basis"]] += 1
            if decision == "UNKNOWN":
                unknown_reasons[domain["domain_decision_reason"]] += 1
            provision_id = _stable_id("provision", node["node_candidate_id"])
            summary = summaries[node["document_id"]]
            summary["counts"][decision] += 1
            summary["processing_required"] |= decision != "OUT_OF_SCOPE"
            counts[decision] += 1
            yield {
                "provision_id": provision_id,
                "document_id": node["document_id"],
                "parent_id": _stable_id("provision", parent_id) if parent_id else None,
                "node_type": node["node_type"],
                "heading_text": node.get("heading_text"),
                "label_raw": node.get("label_raw"),
                "display_order": node["node_order"],
                "path_raw": node["structure_path"],
                "source_node_candidate_id": node["node_candidate_id"],
                "identity_status": "CANDIDATE_SOURCE_STRUCTURE",
                "artifact_id": node["artifact_id"],
                "artifact_locator": node["source_locator"],
                "source_content_hash": node["source_content_sha256"],
                "direct_content_hash": node.get("direct_content_sha256"),
            } | domain
            stack.append(node | domain | {"provision_id": provision_id})

    # Index sẵn có phát hiện ID trùng mà không giữ một set toàn corpus trong RAM.
    with _disk_jsonl_index(paths["structure_candidates"], "structure", "node_candidate_id"):
        _atomic_jsonl(output / "provision_domain_decisions.jsonl", decisions())

    numbers: dict[str, set[str]] = defaultdict(set)
    for document_id, document in documents.items():
        number = _normalized_number(document.get("number_normalized") or document.get("number"))
        if number:
            numbers[number].add(document_id)

    def dependencies():
        for node in _json_lines(paths["structure_candidates"], "structure"):
            source = documents[node["document_id"]]
            text = node.get("direct_content") or ""
            for match in _DOCUMENT_NUMBER.finditer(text):
                number = _normalized_number(match.group())
                targets = sorted(numbers.get(number, set())) if number is not None else []
                target_id = targets[0] if len(targets) == 1 else None
                target = documents.get(target_id, {}) if target_id is not None else {}
                yield {
                    "relation_candidate_id": _stable_id(
                        "source-dependency", node["node_candidate_id"], match.start(), number
                    ),
                    "source_document_id": node["document_id"],
                    "source_external_id": source.get("external_id"),
                    "target_document_id": target_id,
                    "candidate_target_document_ids": targets,
                    "target_external_id": target.get("external_id"),
                    "target_number_raw": number,
                    "target_title_raw": target.get("title"),
                    "relation_type_raw": None,
                    "artifact_id": node["artifact_id"],
                    "artifact_locator": node["source_locator"],
                    "source_node_candidate_id": node["node_candidate_id"],
                    "source_content_hash": node["source_content_sha256"],
                    "direct_content_hash": node.get("direct_content_sha256"),
                    "source_span_start": match.start(),
                    "source_span_end": match.end(),
                    "source_span_text": match.group(),
                    "endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS"
                    if target_id
                    else "UNRESOLVED_SOURCE_REFERENCE",
                    "verification_status": "CANDIDATE",
                }

    _atomic_jsonl(output / "source_dependency_candidates.jsonl", dependencies())
    anchors = {
        key
        for key, summary in summaries.items()
        if summary["processing_required"] or not summary["counts"]
    }
    for key in anchors:
        summaries[key]["processing_required"] = True
    for summary in summaries.values():
        summary["content_processing_required"] = summary["processing_required"]
    for relation_path in (
        paths["document_relation_candidates"],
        output / "source_dependency_candidates.jsonl",
    ):
        for relation in _json_lines(relation_path, "relations"):
            source, target = relation.get("source_document_id"), relation.get("target_document_id")
            targets = relation.get("candidate_target_document_ids") or ([target] if target else [])
            if source in anchors or any(key in anchors for key in targets):
                for endpoint in (source, *targets):
                    if endpoint in summaries:
                        summaries[endpoint]["processing_required"] = True
                        summaries[endpoint]["dependency_basis"] = "DIRECT_RELATION_CANDIDATE"
    _atomic_jsonl(
        output / "document_scope_decisions.jsonl", (summaries[key] for key in sorted(summaries))
    )
    run = {
        "schema_version": 1,
        "stage": "PROVISION_DOMAIN_SCOPE",
        "status": "SUCCEEDED",
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_sha256": catalog_hash,
        "scope_config_sha256": scope_hash,
        "code_sha256": _sha256(Path(__file__)),
        "inputs": inputs,
        "counts": dict(counts),
        "domain_basis_counts": dict(basis_counts),
        "unknown_reason_counts": dict(unknown_reasons),
        "output_sha256": {
            name: _sha256(output / name)
            for name in (
                "provision_domain_decisions.jsonl",
                "document_scope_decisions.jsonl",
                "source_dependency_candidates.jsonl",
            )
        },
    }
    _atomic_json(output / "run.json", run)
    return run


def _provision_scope_producer_signature(path: Path) -> str:
    """So sánh AST producer, loại đúng các hàm chỉ phục vụ consumer temporal."""
    import ast

    consumers = {
        "_action_target_domain",
        "build_domain_scope",
        "load_provision_domain_scope",
        "main",
        "_provision_scope_producer_signature",
    }
    tree = ast.parse(path.read_text(encoding="utf-8"))
    tree.body = [
        node
        for node in tree.body
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        or node.name not in consumers
    ]
    return hashlib.sha256(ast.dump(tree, include_attributes=False).encode()).hexdigest()


def load_provision_domain_scope(
    directory: str | Path,
    catalog_sha256: str,
    *,
    producer_code_path: str | Path | None = None,
) -> dict:
    """Xác minh input/output của quyết định sớm trước khi consumer dùng bộ lọc."""
    directory = Path(directory)
    run = _load_json(directory / "run.json", "provision scope run")
    if run.get("stage") != "PROVISION_DOMAIN_SCOPE":
        raise ValueError("provision scope code/stage mismatch")
    if producer_code_path is not None:
        producer = Path(producer_code_path)
        if _sha256(producer) != run.get("code_sha256"):
            raise ValueError("provision scope producer code checksum mismatch")
        if _provision_scope_producer_signature(producer) != _provision_scope_producer_signature(
            Path(__file__)
        ):
            raise ValueError("provision scope producer classifier mismatch")
    elif run.get("code_sha256") != _sha256(Path(__file__)):
        raise ValueError("provision scope code/stage mismatch")
    scope_config_sha256 = run.get("scope_config_sha256")
    if not isinstance(scope_config_sha256, str) or not scope_config_sha256:
        raise ValueError("provision scope scope_config_sha256 mismatch")
    _stage_check(directory, catalog_sha256, scope_config_sha256)
    if set(run.get("inputs", {})) != {
        "catalog",
        "scope_config",
        "identity_documents",
        "identity_documents_run",
        "structure_candidates",
        "structure_candidates_run",
        "document_relation_candidates",
        "document_relation_candidates_run",
        "identity_external_aliases",
    }:
        raise ValueError("provision scope inputs are incomplete")
    for key, item in run["inputs"].items():
        if not Path(item["path"]).is_file() or _sha256(Path(item["path"])) != item["sha256"]:
            raise ValueError(f"provision scope input checksum mismatch: {key}")
    catalog, actual_catalog_hash = load_catalog(run["inputs"]["catalog"]["path"])
    if (
        actual_catalog_hash != catalog_sha256
        or run.get("snapshot_cutoff") != catalog["snapshot_cutoff"]
        or (
            run["scope_config_sha256"] != run["inputs"]["scope_config"]["sha256"]
            or run["scope_config_sha256"] != catalog["catalog_lineage"]["scope_config_sha256"]
        )
    ):
        raise ValueError("provision scope catalog/snapshot lineage mismatch")
    if set(run["output_sha256"]) != {
        "provision_domain_decisions.jsonl",
        "document_scope_decisions.jsonl",
        "source_dependency_candidates.jsonl",
    }:
        raise ValueError("provision scope outputs are incomplete")
    return run


def scope_processing_documents(directory: str | Path) -> dict[str, dict]:
    """Đọc quyết định xử lý ở cấp document; thiếu/UNKNOWN luôn được giữ."""
    documents = {}
    for row in _iter_jsonl(Path(directory) / "document_scope_decisions.jsonl"):
        key = row.get("document_id")
        if (
            not isinstance(key, str)
            or key in documents
            or type(row.get("processing_required")) is not bool
        ):
            raise ValueError("invalid source document scope")
        counts = row.get("counts")
        if not isinstance(counts, dict) or any(
            decision not in DOMAIN_SCOPE_VALUES or type(count) is not int or count <= 0
            for decision, count in counts.items()
        ):
            raise ValueError("invalid source document scope counts")
        if not row["processing_required"] and (not counts or set(counts) != {"OUT_OF_SCOPE"}):
            raise ValueError("unsafe source document exclusion")
        if "content_processing_required" in row and (
            type(row["content_processing_required"]) is not bool
            or (
                not row["content_processing_required"]
                and (not counts or set(counts) != {"OUT_OF_SCOPE"})
            )
            or (row["content_processing_required"] and not row["processing_required"])
        ):
            raise ValueError("unsafe source content exclusion")
        documents[key] = row
    articles = set()
    nodes = []
    for row in _iter_jsonl(Path(directory) / "provision_domain_decisions.jsonl"):
        document = documents.get(row.get("document_id"))
        if document is None:
            raise ValueError("source provision document is missing")
        path = row["path_raw"]
        article = next(
            (tuple(path[: i + 1]) for i, part in enumerate(path) if part.startswith("ARTICLE:")),
            None,
        )
        required = row["domain_decision"] != "OUT_OF_SCOPE"
        if required and article is not None:
            articles.add((row["document_id"], article))
        nodes.append((row["document_id"], row["source_node_candidate_id"], article, required))
    for document_id, node_id, article, required in nodes:
        processing = documents[document_id].setdefault("source_node_processing", {})
        if node_id in processing:
            raise ValueError("duplicate source provision scope")
        processing[node_id] = required or (document_id, article) in articles
    return documents


def domain_processing_required(item: dict, documents: dict[str, dict]) -> bool:
    """Chỉ loại việc đã rõ ngoài domain; không xác minh Action hay hiệu lực."""
    source_id = item.get("asserting_document_id")
    source = documents.get(source_id, {}) if isinstance(source_id, str) else {}
    source_required = source.get("processing_required") is not False
    if item.get("subject_type") == "LEGISLATIVE_ACTION_CANDIDATE":
        # Giữ toàn Điều B0; dependency của tài liệu ngoài core vẫn cần xử lý riêng.
        if source.get("content_processing_required") is True:
            source_required = source.get("source_node_processing", {}).get(
                item.get("asserting_node_candidate_id"), True
            )
        if source_required:
            return True
        if item.get("action_type") not in {
            "AMEND",
            "REPLACE",
            "REPEAL",
            "SUSPEND",
            "RESUME",
            "CORRECT",
        }:
            return True
        targets = item.get("candidate_target_document_ids")
        if not targets or item.get("target_resolution_status") not in {
            "CANDIDATE_UNIQUE_EXACT_NUMBER",
            "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
            "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS",
        }:
            return True
        return any(
            documents.get(key, {}).get("processing_required") is not False for key in targets
        )
    return (
        source_required
        or item.get("effectivity_subject_scope") != "ASSERTING_DOCUMENT"
        or (item.get("effectivity_subject_kind") != "DOCUMENT")
    )


def provision_scope_main(argv: list[str] | None = None) -> int:
    """CLI dựng domain nguồn cho một snapshot mới."""
    parser = argparse.ArgumentParser(description=build_provision_domain_scope.__doc__)
    for name in (
        "scope",
        "catalog",
        "identity_dir",
        "structure_dir",
        "relations_dir",
        "output_dir",
    ):
        parser.add_argument(name)
    args = parser.parse_args(argv)
    result = build_provision_domain_scope(
        args.scope,
        args.catalog,
        args.identity_dir,
        args.structure_dir,
        args.relations_dir,
        args.output_dir,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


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
    provision_scope_dir: str | Path | None = None,
    provision_scope_producer_code_path: str | Path | None = None,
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
    queue_run = _load_json(Path(adjudication_dir) / "run.json", "adjudication run")
    if provision_scope_dir is None:
        provision_scope_dir = queue_run.get("provision_scope_dir")
    if "provision_scope_run_sha256" in queue_run.get("inputs", {}) and provision_scope_dir is None:
        raise ValueError("adjudication early domain scope path is missing")
    identity_rows = _load_jsonl(Path(identity_dir) / "documents.jsonl")
    identity_by_id: dict[str, dict] = {}
    for row in identity_rows:
        document_id = row.get("document_id")
        if isinstance(document_id, str) and (
            document_id not in identity_by_id or row.get("is_canonical") is True
        ):
            identity_by_id[document_id] = row
    reconstruction = Path(reconstruction_dir)
    from labor_law_rag.temporal.promotion import _require_inputs

    reconstruction_run = _load_json(reconstruction / "run.json", "reconstruction run")
    _require_inputs(
        _load_json(Path(promotion_dir) / "run.json", "promotion run"),
        {
            f"reconstruction_{name}": _sha256(reconstruction / name)
            for name in (
                "provision_identities.jsonl",
                "provision_versions.jsonl",
                "legislative_actions.jsonl",
            )
        },
        "domain promotion",
    )
    processing_binding = reconstruction_run.get("inputs", {}).get("temporal_processing_scope")
    provision_scope_run = None
    locked_decisions = None
    if provision_scope_dir is not None:
        provision_scope_run = load_provision_domain_scope(
            provision_scope_dir,
            catalog_sha256,
            producer_code_path=provision_scope_producer_code_path,
        )
        if provision_scope_run["inputs"]["identity_documents"]["sha256"] != _sha256(
            Path(identity_dir) / "documents.jsonl"
        ):
            raise ValueError("domain scope source identity mismatch")
        if queue_run.get("inputs", {}).get("provision_scope_run_sha256") != _sha256(
            Path(provision_scope_dir) / "run.json"
        ):
            raise ValueError("domain scope does not match the early adjudication scope")
        provision_rows = _load_jsonl(Path(provision_scope_dir) / "provision_domain_decisions.jsonl")
        provisions = _load_jsonl(reconstruction / "provision_identities.jsonl")
        if processing_binding is not None:
            from labor_law_rag.temporal.processing_scope import load_processing_scope

            processing_dir = Path(processing_binding["path"])
            if _sha256(processing_dir / "run.json") != processing_binding["sha256"]:
                raise ValueError("temporal processing binding checksum mismatch")
            processing = load_processing_scope(
                processing_dir,
                catalog_sha256,
                reconstruction_run["inputs"],
                provision_scope_producer_code_path=provision_scope_producer_code_path,
            )
            provision_rows = [
                row
                for row in provision_rows
                if row["source_node_candidate_id"] in processing["node_ids"]
            ]
        if {row["provision_id"] for row in provisions} != {
            row["provision_id"] for row in provision_rows
        }:
            raise ValueError("source domain identities do not match reconstruction")
        locked_by_id = {row["provision_id"]: row for row in provision_rows}
        if len(locked_by_id) != len(provision_rows) or len(provisions) != len(locked_by_id):
            raise ValueError("duplicate source domain identities")
        for provision in provisions:
            label = locked_by_id[provision["provision_id"]]
            if any(
                provision.get(key) != label.get(key)
                for key in ("document_id", "source_node_candidate_id", "parent_id", "path_raw")
            ):
                raise ValueError("source domain identity endpoint mismatch")
        locked_decisions = {row["provision_id"]: row["domain_decision"] for row in provision_rows}
        contexts = {row["provision_id"]: row["domain_context"] for row in provision_rows}
        documents = {}
        for row in provision_rows:
            if row["labor_domain_eligible"]:
                document = documents.setdefault(
                    row["document_id"], {"document_id": row["document_id"], "domain_clusters": []}
                )
                document["domain_clusters"] = sorted(
                    set(document["domain_clusters"]) | {row["domain_decision"]}
                )
        needed_versions = {
            action.get(key)
            for action in _iter_jsonl(Path(promotion_dir) / "normative_legislative_actions.jsonl")
            for key in ("creates_version_id", "ends_version_id")
            if action.get(key)
        }
        versions = [
            row
            for row in _iter_jsonl(reconstruction / "provision_versions.jsonl")
            if row["version_id"] in needed_versions
        ]
    else:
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
            row.get("document_key"): list(row.get("domain_clusters") or [])
            for row in _scope.get("document_registry", [])
            if isinstance(row.get("document_key"), str)
        }
        provision_rows = []
        classified_by_id = {}
        contexts = {}
        documents: dict[str, dict] = {}
        for provision in sorted(provisions, key=lambda row: len(row.get("path_raw") or [])):
            provision_id = provision.get("provision_id")
            document_id = provision.get("document_id")
            if not isinstance(provision_id, str) or not isinstance(document_id, str):
                continue
            document = identity_by_id.get(document_id, {})
            ancestors = []
            parent_id = provision.get("parent_id")
            seen = {provision_id}
            while isinstance(parent_id, str) and parent_id in provision_by_id:
                if parent_id in seen:
                    raise ValueError("domain scope source ancestry cycle")
                seen.add(parent_id)
                parent = provision_by_id[parent_id]
                if parent["document_id"] != document_id:
                    raise ValueError("domain scope parent/document mismatch")
                ancestors.append(
                    parent
                    | classified_by_id.get(parent_id, {})
                    | {"direct_content": "\n".join(direct_text.get(parent_id, []))}
                )
                parent_id = parent.get("parent_id")
            blocked = status_by_provision.get(provision_id, set()) & {"UNKNOWN", "CONFLICT"}
            if provision.get("verification_status") in {"UNKNOWN", "CONFLICT"}:
                blocked = True
            doc_number = document.get("number_normalized")
            domain = _classify_source_domain(
                "\n".join(text_by_provision.get(provision_id, [])),
                heading_text=provision.get("heading_text") or "",
                node_type=provision.get("node_type", ""),
                ancestors=list(reversed(ancestors)),
                document_title=document.get("title", ""),
                issuer=document.get("issuer_name_raw", ""),
                configured_domains=(
                    registry_domains.get(doc_number, []) if isinstance(doc_number, str) else []
                ),
                blocked_reason="SOURCE_VERIFICATION_UNRESOLVED" if blocked else None,
            )
            row = provision | domain
            provision_rows.append(row)
            classified_by_id[provision_id] = domain
            contexts[provision_id] = domain["domain_context"]
            if row["labor_domain_eligible"]:
                document_row = documents.setdefault(
                    document_id, {"document_id": document_id, "domain_clusters": []}
                )
                document_row["domain_clusters"] = sorted(
                    set(document_row["domain_clusters"]) | {row["domain_decision"]}
                )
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
    provision_by_id = {row["provision_id"]: row for row in provisions}
    domain_provision_ids = {
        row["provision_id"] for row in provision_rows if row["labor_domain_eligible"]
    }
    action_rows = []
    boundary_ids = {row.get("relation_id") or row.get("action_id") for row in boundary_rows}
    for action in _load_jsonl(Path(promotion_dir) / "normative_legislative_actions.jsonl"):
        action_id = action.get("relation_id") or action.get("action_id")
        provision_decision = _action_target_domain(
            action, versions_by_id, contexts, domain_decisions=locked_decisions
        )
        if action_id in boundary_ids and _verified_boundary_gate(action):
            decision = "IN_SCOPE_SOURCE_BACKED"
        elif provision_decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
            decision = "IN_SCOPE_TARGET_PROVISION_SOURCE"
        elif provision_decision == "OUT_OF_SCOPE":
            decision = "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED"
        elif action.get("action_type") in {"AMEND", "REPEAL", "REPLACE", "CORRECT"} and any(
            versions_by_id.get(action.get(key), {}).get("provision_id") in domain_provision_ids
            for key in ("creates_version_id", "ends_version_id")
        ):
            decision = "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION"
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
    document_by_provision = {row["provision_id"]: row["document_id"] for row in provisions}
    target_by_version = {
        row["creates_version_id"]: row["target_entity_id"]
        for row in action_rows
        if row.get("creates_version_id") and row.get("target_entity_type") == "DOCUMENT"
    }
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
        for row in provision_rows + action_rows:
            if row.get("case_type") not in {"DOMAIN_SCOPE", "DOMAIN_TRANSITION"}:
                continue
            row["source_domain_decision"] = row["domain_decision"]
            final_decision = row["final_decision"]
            row["domain_decision"] = (
                "UNKNOWN"
                if final_decision == "KEEP_UNKNOWN" and row["case_type"] == "DOMAIN_SCOPE"
                else "UNRESOLVED_NO_SOURCE_PATH"
                if final_decision == "KEEP_UNKNOWN"
                else final_decision
            )
            if row["case_type"] == "DOMAIN_SCOPE":
                row["domain_cluster"] = row["domain_decision"]

    excluded_provisions = {
        row["provision_id"]
        for row in provision_rows
        if row.get("case_type") == "DOMAIN_SCOPE"
        and is_fail_closed_decision(row.get("final_decision"))
    }
    excluded_versions = {
        row[key]
        for row in action_rows
        if row.get("case_type") == "DOMAIN_TRANSITION"
        and is_fail_closed_decision(row.get("final_decision"))
        for key in ("creates_version_id", "ends_version_id")
        if row.get(key)
    }
    for action in action_rows:
        endpoints = [
            versions_by_id[key]
            for field in ("creates_version_id", "ends_version_id")
            if (key := action.get(field)) in versions_by_id
        ]
        if endpoints and all(row["provision_id"] in excluded_provisions for row in endpoints):
            action["labor_domain_eligible"] = False
            action["domain_decision"] = "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED"
    selected_actions = [row for row in action_rows if row["labor_domain_eligible"]]
    required_version_ids = {
        action[key]
        for action in selected_actions
        for key in ("creates_version_id", "ends_version_id")
        if action.get(key)
    }
    if required_version_ids - set(versions_by_id):
        raise ValueError("domain action version endpoint is missing")
    selected_versions = [
        row
        for row in versions_by_id.values()
        if row["version_id"] in required_version_ids
        if row["provision_id"] not in excluded_provisions
        and row["version_id"] not in excluded_versions
    ]
    selected_version_ids = {row["version_id"] for row in selected_versions}
    selected_intervals = [
        row
        for row in _load_jsonl(promotion / "normative_effectivity_intervals.jsonl")
        if row.get("version_id") in selected_version_ids
    ]
    if (
        selected_version_ids != required_version_ids
        or {row["version_id"] for row in selected_intervals} != required_version_ids
        or len(selected_intervals) != len(required_version_ids)
    ):
        raise ValueError("domain action version/interval endpoint mismatch")

    # Dựng lại membership sau resolution; nhãn nguồn vẫn ở ledger.
    documents = {}
    for row in [
        row for row in provision_rows if row.get("labor_domain_eligible") is True
    ] + selected_versions:
        document_id = (
            row.get("document_id")
            or document_by_provision.get(row["provision_id"])
            or target_by_version.get(row.get("version_id"))
        )
        if document_id not in identity_by_id:
            raise ValueError(f"missing selected provision document: {row['provision_id']}")
        decision = row.get("domain_decision") or _action_target_domain(
            {"creates_version_id": row["version_id"]},
            versions_by_id,
            contexts,
            domain_decisions=locked_decisions,
        )
        if decision not in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY"}:
            continue
        document = documents.setdefault(
            document_id, {"document_id": document_id, "domain_clusters": []}
        )
        document["domain_clusters"] = sorted(set(document["domain_clusters"]) | {decision})
        if row.get("domain_decision") == "BOUNDARY":
            for endpoint in (row["source_document_id"], row["target_document_id"]):
                boundary_document = documents.setdefault(
                    endpoint, {"document_id": endpoint, "domain_clusters": []}
                )
                boundary_document["domain_clusters"] = sorted(
                    set(boundary_document["domain_clusters"]) | {"BOUNDARY"}
                )

    def article_key(provision: dict, document_id: str | None = None):
        path = provision.get("path_raw") or provision.get("structure_key") or []
        for index, part in enumerate(path):
            if part.startswith("ARTICLE:"):
                return provision.get("document_id", document_id), tuple(path[: index + 1])
        return None

    retained_articles = {
        article_key(provision_by_id.get(row["provision_id"], row), row.get("document_id"))
        for row in provision_rows
        if row.get("labor_domain_eligible") is True
    }
    retained_articles.update(
        article_key(
            provision_by_id.get(row["provision_id"], row), target_by_version.get(row["version_id"])
        )
        for row in selected_versions
    )
    retained_articles.discard(None)
    b0_actions = []
    for action in action_rows:
        endpoint_keys = [
            article_key(
                provision_by_id.get(version["provision_id"], version),
                action.get("target_entity_id"),
            )
            for field in ("creates_version_id", "ends_version_id")
            if (version := versions_by_id.get(action.get(field))) is not None
        ]
        action["b0_content_required"] = (
            action.get("verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
            and action.get("normative_transition_eligible") is True
            and any(key in retained_articles for key in endpoint_keys)
        )
        if action["b0_content_required"]:
            b0_actions.append(action)
    b0_version_ids = {
        action[key]
        for action in b0_actions
        for key in ("creates_version_id", "ends_version_id")
        if action.get(key)
    }
    b0_versions = [versions_by_id[key] for key in sorted(b0_version_ids) if key in versions_by_id]
    dependency_candidates = (
        _load_jsonl(Path(provision_scope_dir) / "source_dependency_candidates.jsonl")
        if provision_scope_dir is not None
        else []
    )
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
        "b0_legislative_actions.jsonl": b0_actions,
        "b0_provision_versions.jsonl": b0_versions,
        "source_dependency_candidates.jsonl": dependency_candidates,
    }
    output_sha256 = {name: _write_jsonl(output / name, rows) for name, rows in rows_by_name.items()}
    counts = Counter(row["domain_decision"] for row in provision_rows)
    counts.update(
        {
            name.removesuffix(".jsonl"): len(rows_by_name[name])
            for name in (
                "b0_legislative_actions.jsonl",
                "b0_provision_versions.jsonl",
                "source_dependency_candidates.jsonl",
            )
        }
    )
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
        "schema_version": 3,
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
    if provision_scope_run is not None and provision_scope_dir is not None:
        run["provision_scope_dir"] = str(Path(provision_scope_dir).resolve())
        run["inputs"]["provision_scope_run_sha256"] = _sha256(
            Path(provision_scope_dir) / "run.json"
        )
    if processing_binding is not None:
        run["inputs"]["temporal_processing_scope"] = processing_binding
    if provision_scope_producer_code_path is not None:
        run["inputs"]["provision_scope_producer_code"] = {
            "path": str(provision_scope_producer_code_path),
            "sha256": _sha256(Path(provision_scope_producer_code_path)),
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
    parser.add_argument("--provision-scope-dir")
    parser.add_argument("--provision-scope-producer-code")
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
        provision_scope_dir=args.provision_scope_dir,
        provision_scope_producer_code_path=args.provision_scope_producer_code,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
