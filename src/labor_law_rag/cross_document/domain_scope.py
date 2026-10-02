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
_SOURCE_FUNCTION_FACT_SCHEMA = "domain_scope_source_function_facts_v1"
_SOURCE_FUNCTION_DOMAINS = {
    "HDLD_EMPLOYMENT_TERMS": "HDLD_LIFECYCLE",
    "HDLD_TERMINATION_REMEDY": "HDLD_LIFECYCLE",
    "HDLD_WORKER_REMUNERATION": "HDLD_LIFECYCLE",
    "HDLD_COLLECTIVE_DISPUTE": "HDLD_LIFECYCLE",
    "FOREIGN_WORKER_PERMIT": "HDLD_LIFECYCLE",
    "BHXH_CONTRIBUTION_PARTICIPATION": "BHXH_HDLD",
    "BHXH_END_USER_TRANSACTION": "BHXH_HDLD",
    "BHTN_JOB_LOSS_TERMINATION": "BHTN_TERMINATION",
    "OUT_PUBLIC_CAREER": "OUT_OF_SCOPE",
    "OUT_BUSINESS_GOVERNANCE": "OUT_OF_SCOPE",
    "OUT_PUBLIC_ADMINISTRATION": "OUT_OF_SCOPE",
    "OUT_HEALTH_BENEFIT_REGIME": "OUT_OF_SCOPE",
    "OUT_INSURANCE_BENEFIT_REGIME": "OUT_OF_SCOPE",
    "OUT_OUTBOUND_ONLY": "OUT_OF_SCOPE",
    "OUT_EFFECTIVITY_IMPLEMENTATION": "OUT_OF_SCOPE",
    "OUT_STRUCTURAL_SUPPORT": "OUT_OF_SCOPE",
    "OUT_FUND_ADMINISTRATION": "OUT_OF_SCOPE",
    "OUT_VOCATIONAL_EDUCATION": "OUT_OF_SCOPE",
    "OUT_SOCIAL_ASSISTANCE": "OUT_OF_SCOPE",
    "OUT_JUDICIAL_MEDICAL": "OUT_OF_SCOPE",
    "OUT_POLICY_CONSULTATION": "OUT_OF_SCOPE",
    "OUT_PUBLIC_ENFORCEMENT": "OUT_OF_SCOPE",
    "OUT_FINANCIAL_ASSISTANCE": "OUT_OF_SCOPE",
    "OUT_VOLUNTEER_ALLOWANCE": "OUT_OF_SCOPE",
}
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
    r"hợp đồng lao động|lao động hợp đồng|quan hệ lao động|"
    r"đơn phương chấm dứt hợp đồng lao động|kỷ luật lao động|"
    r"mất việc|tranh chấp lao động|thời giờ làm việc|thời giờ nghỉ ngơi|"
    r"đối thoại tại nơi làm việc|thương lượng tập thể|thỏa ước lao động tập thể|đình công",
    re.IGNORECASE,
)
_HDLD_REGISTRY = re.compile(
    r"hợp đồng lao động|lao động hợp đồng|quan hệ lao động|tiền lương|thời giờ làm việc|"
    r"thời giờ nghỉ ngơi|kỷ luật lao động|tranh chấp lao động|"
    r"thương lượng tập thể|thỏa ước lao động tập thể|đình công|chấm dứt hợp đồng",
    re.IGNORECASE,
)
_NON_LABOR_CONTRACT = re.compile(r"hợp đồng (?:mua bán|tín dụng|vay|thuê|dịch vụ)", re.IGNORECASE)
_EMPLOYMENT_PARTY = re.compile(
    r"người lao động|người sử dụng lao động|\bNLĐ\b|\bNSDLĐ\b", re.IGNORECASE
)
_WAGE_OR_ALLOWANCE = re.compile(r"tiền lương|tiền công|phụ cấp", re.IGNORECASE)
_WORKER_REMUNERATION_OPERATION = re.compile(
    r"được hưởng|hưởng|trả|thanh toán|chi trả|hỗ trợ|mức lương|mức phụ cấp|xếp lương|bảng lương",
    re.IGNORECASE,
)
_INTERNAL_REWARD_ALLOCATION = re.compile(
    r"thưởng.{0,120}tập thể,? cá nhân trong và ngoài đơn vị.{0,200}"
    r"thủ trưởng đơn vị quyết định.{0,100}quy chế chi tiêu nội bộ",
    re.IGNORECASE,
)
_WORKER_RECIPIENT = re.compile(
    r"người lao động|người sử dụng lao động|\bNLĐ\b|\bNSDLĐ\b|"
    r"lao động hợp đồng|công nhân",
    re.IGNORECASE,
)
_CONTRACT_WORKER_ANCHOR = re.compile(
    r"lao động hợp đồng|hợp đồng lao động|người lao động theo hợp đồng|"
    r"người sử dụng lao động theo hợp đồng",
    re.IGNORECASE,
)
_HDLD_CONTRACT_TERM = re.compile(r"\bhợp đồng\b", re.IGNORECASE)
_HDLD_CONTRACTUAL_BASIS = re.compile(
    r"thỏa thuận|thoả thuận|có trách nhiệm.{0,40}trả|"
    r"(?:trả|thanh toán|chi trả).{0,30}(?:tiền lương|tiền công|phụ cấp)|"
    r"ghi.{0,20}trong hợp đồng",
    re.IGNORECASE,
)
_BHTN_CORE = re.compile(r"bảo hiểm thất nghiệp|BHTN|trợ cấp thất nghiệp", re.IGNORECASE)
_BHTN_LINK = re.compile(
    r"mất việc|chấm dứt hợp đồng|thôi việc|nghỉ việc|điều kiện hưởng|hồ sơ|"
    r"mức hưởng|thời gian hưởng|tạm dừng hưởng|tiếp tục hưởng|chấm dứt hưởng",
    re.IGNORECASE,
)
_BHTN_STRONG_LOCAL = re.compile(
    r"mất việc|chấm dứt hợp đồng lao động|thôi việc|nghỉ việc|trợ cấp thất nghiệp|"
    r"hưởng.{0,40}(?:bảo hiểm thất nghiệp|\bBHTN\b)|"
    r"(?:điều kiện|mức|thời gian) hưởng|tạm dừng hưởng|tiếp tục hưởng|chấm dứt hưởng",
    re.IGNORECASE,
)
_FINANCIAL_ACTIVITY = re.compile(r"đầu tư|gửi tiền|ngân hàng|trái phiếu", re.IGNORECASE)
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
_LABOR_RETIREMENT_ENDPOINT = re.compile(
    r"người lao động.{0,100}đủ tuổi nghỉ hưu.{0,100}điều 169|"
    r"tuổi nghỉ hưu của người lao động.{0,160}"
    r"(?:điều kiện lao động|lộ trình tuổi nghỉ hưu)",
    re.IGNORECASE,
)
_RETIREMENT_AGE_INSTRUMENT = re.compile(
    r"quy định (?:về )?tuổi nghỉ hưu",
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
    r"quy chế dân chủ ở cơ sở tại nơi làm việc|người lao động Việt Nam đi làm việc|"
    r"người nước ngoài.{0,80}làm việc tại Việt Nam|"
    r"người lao động Việt Nam.{0,100}làm việc cho tổ chức,? cá nhân nước ngoài tại Việt Nam",
    re.IGNORECASE,
)
_METADATA_CLEAR_NON_LABOR_TITLE = re.compile(
    r"chứng chỉ kỹ năng nghề quốc gia|"
    r"chức năng,?\s*nhiệm vụ,?\s*quyền hạn\s+và\s+cơ cấu tổ chức\s+của\s+"
    r"bộ lao động(?:\s*-\s*thương binh và xã hội)?",
    re.IGNORECASE,
)
_METADATA_NON_LABOR_TITLE = re.compile(
    r"bảo hiểm y tế|lĩnh vực y tế|khám bệnh|chữa bệnh|đầu tư từ quỹ|"
    r"cơ chế tài chính|quản lý tài chính|giao dịch điện tử|mức chi|chi phí quản lý|"
    r"quy trình kiểm tra lĩnh vực|" + _METADATA_CLEAR_NON_LABOR_TITLE.pattern,
    re.IGNORECASE,
)
_EXPLICIT_BHTN_LAW_TITLE = re.compile(
    r"\bluật\s+(?:bảo hiểm xã hội|\bbhxh\b)"
    r"(?:(?!\bvà\b)[^.;]){0,120}?\bvề\s+"
    r"(?:bảo hiểm thất nghiệp|\bbhtn\b)",
    re.IGNORECASE,
)
_LEGAL_INSTRUMENT_TITLE = re.compile(
    r"^(?:hiến pháp|văn bản hợp nhất|bộ luật|luật|pháp lệnh|nghị định|quyết định|"
    r"thông tư|chỉ thị|nghị quyết|thông tư liên tịch|quyết định liên tịch)",
    re.IGNORECASE,
)
_LABOR_ISSUER = re.compile(r"Bộ Lao động|BLĐTBXH", re.IGNORECASE)
_INBOUND_WORK_PERMIT = re.compile(
    r"(?:cấp|gia hạn|cấp lại|thu hồi|miễn)\s+(?:giấy\s+)?phép\s+lao\s+động|"
    r"(?:tuyển dụng|tuyển chọn).{0,100}(?:người nước ngoài|lao động nước ngoài)|"
    r"(?:cấp|cấp lại).{0,40}(?:thẻ làm việc|giấy phép lao động)|"
    r"người nước ngoài.{0,80}làm việc tại Việt Nam",
    re.IGNORECASE,
)
_FOREIGN_INVESTMENT_LABOR_REGIME = re.compile(
    r"quy chế lao động.{0,120}(?:xí nghiệp|doanh nghiệp).{0,120}"
    r"(?:vốn đầu tư nước ngoài|nước ngoài|FDI)",
    re.IGNORECASE,
)
_FOREIGN_EMPLOYER_SCOPE = re.compile(
    r"tổ chức,? cá nhân nước ngoài|tổ chức nước ngoài|cá nhân nước ngoài|"
    r"doanh nghiệp có vốn đầu tư nước ngoài|xí nghiệp có vốn đầu tư nước ngoài|FDI",
    re.IGNORECASE,
)
_EMPLOYMENT_HIRING = re.compile(
    r"tuyển chọn|tuyển dụng|tuyển lao động|cần tuyển",
    re.IGNORECASE,
)
_PUBLIC_LABOR_POLICY_FUNCTION = re.compile(
    r"lấy ý kiến|tham gia ý kiến|hội nghị.{0,80}(?:hội thảo|tham vấn)|"
    r"xây dựng.{0,80}(?:chính sách|pháp luật)|tổ công tác|ban chỉ đạo|ban nghiên cứu",
    re.IGNORECASE,
)
_WORKER_REPRESENTATIVE_ORGANIZATION = re.compile(
    r"tổ chức đại diện người lao động|tổ chức đại diện người sử dụng lao động|"
    r"liên đoàn lao động cấp tỉnh",
    re.IGNORECASE,
)
_PUBLIC_POLICY_AUTHORITY = re.compile(
    r"cơ quan quản lý nhà nước|hội đồng nhân dân|ủy ban nhân dân cấp tỉnh",
    re.IGNORECASE,
)
_STRUCTURAL_OUTSIDE_FUNCTION = re.compile(
    r"quản lý nhà nước|cơ cấu tổ chức|tổ chức bộ máy|chế độ công vụ|quy hoạch|đầu tư xây dựng|"
    r"hồ sơ đăng ký hoạt động giáo dục nghề nghiệp",
    re.IGNORECASE,
)
_PUBLIC_ENFORCEMENT_FUNCTION = re.compile(
    r"thanh tra lao động|cơ quan thanh tra|thanh tra,? kiểm tra|"
    r"xử phạt(?: vi phạm)? hành chính|xử lý vi phạm hành chính|"
    r"truy cứu trách nhiệm hình sự",
    re.IGNORECASE,
)
_PUBLIC_BODY_ADMIN_SUPPORT = re.compile(
    r"bố trí (?:nơi|địa điểm|phòng) làm việc|con dấu|trụ sở|"
    r"báo cáo hoạt động|báo cáo hằng năm|báo cáo định kỳ|tuyên truyền|"
    r"tập huấn|đào tạo hòa giải viên|đào tạo hoà giải viên|đào tạo trọng tài viên|"
    r"hướng dẫn tổ chức hoạt động|phản hồi kết quả hoạt động",
    re.IGNORECASE,
)
_INSURANCE_ADMIN_OR_FINANCE = re.compile(
    r"quản lý tài chính|chi phí quản lý|đầu tư từ quỹ|hạch toán quỹ|"
    r"quy trình kiểm tra lĩnh vực|quản lý quỹ",
    re.IGNORECASE,
)
_PUBLIC_BUDGET_ADMINISTRATION = re.compile(
    r"ngân sách nhà nước|bố trí kinh phí|nguồn kinh phí|"
    r"(?:bộ trưởng|ủy ban nhân dân).{0,120}(?:hướng dẫn|bố trí kinh phí)",
    re.IGNORECASE,
)
_WORKER_LOAN_SCHEME = re.compile(
    r"vay vốn|khoản vay|đối tượng vay|ngân hàng phát triển|vốn tín dụng",
    re.IGNORECASE,
)
_VOLUNTEER_ALLOWANCE_RECIPIENT = re.compile(
    r"tình nguyện viên|người tham gia tình nguyện|lực lượng tình nguyện",
    re.IGNORECASE,
)
_INBOUND_PERMIT_INSTRUMENT = re.compile(
    r"người nước ngoài.{0,100}làm việc tại Việt Nam|"
    r"lao động nước ngoài.{0,100}(?:giấy phép|làm việc)|"
    r"giấy phép lao động.{0,100}người nước ngoài",
    re.IGNORECASE,
)
_PUBLIC_OFFICIAL_PERMIT_EXEMPTION = re.compile(
    r"(?:cán bộ|công chức|viên chức|nhà ngoại giao|thành viên cơ quan đại diện ngoại giao|"
    r"người đứng đầu cơ quan nhà nước).{0,120}(?:miễn|không thuộc đối tượng|không phải cấp)|"
    r"(?:miễn|không phải cấp).{0,120}(?:cán bộ|công chức|nhà ngoại giao|"
    r"cơ quan đại diện ngoại giao)",
    re.IGNORECASE,
)
_DISABILITY_WORKER_RECIPIENT = re.compile(
    r"người lao động khuyết tật|lao động là người khuyết tật|"
    r"người lao động tàn tật|lao động là người tàn tật",
    re.IGNORECASE,
)
_DISABILITY_EMPLOYER_QUOTA_DUTY = re.compile(
    r"(không|chưa).{0,60}(?:tuyển|sử dụng).{0,80}(?:tỷ lệ|định mức|số lượng).{0,100}"
    r"(?:nộp|đóng).{0,80}(?:quỹ|kinh phí)|"
    r"(?:nộp|đóng).{0,80}(?:quỹ|kinh phí).{0,100}(?:không|chưa).{0,60}"
    r"(?:tuyển|sử dụng)",
    re.IGNORECASE,
)
_CORPORATE_CAPITAL_FINANCING = re.compile(
    r"hỗ trợ vốn|tiền bán cổ phần|xử lý các khoản nợ quá hạn|"
    r"xử lý nợ bảo hiểm xã hội",
    re.IGNORECASE,
)
_MEDICAL_CERTIFICATE_BENEFIT = re.compile(
    r"giấy (?:chứng nhận|xác nhận) nghỉ việc hưởng|"
    r"chứng nhận nghỉ việc để hưởng|nghỉ dưỡng sức",
    re.IGNORECASE,
)
_INSURANCE_BENEFIT_REGIME = re.compile(
    r"lương hưu|trợ cấp (?:tử tuất|tuất|thai sản|ốm đau)|"
    r"hưởng chế độ.{0,40}(?:hưu trí|thai sản|ốm đau|tử tuất|tai nạn lao động)|"
    r"mức hưởng.{0,80}(?:bảo hiểm xã hội|BHXH)|điều kiện hưởng.{0,80}(?:bảo hiểm xã hội|BHXH)|"
    r"tính mức hưởng.{0,80}(?:bảo hiểm xã hội|BHXH)",
    re.IGNORECASE,
)
_INSURANCE_BENEFIT_ELIGIBILITY_CRITERION = re.compile(
    r"đủ\s+\d{2}\s+tuổi|"
    r"\d{1,2}\s+năm.{0,100}(?:đóng|tham gia).{0,80}(?:bảo hiểm xã hội|\bBHXH\b)",
    re.IGNORECASE,
)
_BHXH_DIRECT_PARTICIPATION_ACTION = re.compile(
    r"(?:người sử dụng lao động|doanh nghiệp|người lao động|đơn vị).{0,80}"
    r"(?:phải )?(?:đóng|tham gia|nộp|đăng ký).{0,80}(?:bảo hiểm xã hội|\bBHXH\b)|"
    r"(?:phải )?(?:đóng|tham gia|nộp|đăng ký).{0,80}"
    r"(?:bảo hiểm xã hội|\bBHXH\b).{0,80}(?:người lao động|người sử dụng lao động|đơn vị)",
    re.IGNORECASE,
)
_EMPLOYMENT_TERMINATION = re.compile(
    r"cho thôi việc.{0,80}(?:người lao động|lao động)|"
    r"(?:chấm dứt|đơn phương chấm dứt|hết hạn).{0,80}(?:hợp đồng lao động|việc làm)|"
    r"tạm đình chỉ thi hành.{0,80}quyết định sa thải người lao động",
    re.IGNORECASE,
)
_LABOR_CONTRACT_VIOLATION_CONTEXT = re.compile(
    r"vi phạm quy định.{0,100}giao kết.{0,60}hợp đồng lao động|"
    r"không giao kết.{0,80}hợp đồng lao động|"
    r"không giao kết đúng loại.{0,60}hợp đồng lao động",
    re.IGNORECASE,
)
_INSURANCE_CONTRIBUTION_VIOLATION_CONTEXT = re.compile(
    r"vi phạm quy định.{0,100}đóng.{0,80}(?:bảo hiểm xã hội|bảo hiểm thất nghiệp|BHXH|BHTN)|"
    r"đóng.{0,80}(?:bảo hiểm xã hội|BHXH).{0,100}(?:không đúng mức|trốn đóng|chậm đóng)",
    re.IGNORECASE,
)
_SANCTION_AMOUNT = re.compile(
    r"phạt tiền|mức phạt|bị xử phạt|xử phạt vi phạm",
    re.IGNORECASE,
)
_LABOR_DISPUTE_BODY = re.compile(
    r"tranh chấp lao động|hội đồng trọng tài lao động|hội đồng hòa giải lao động|"
    r"hội đồng hoà giải lao động|hòa giải viên lao động|hoà giải viên lao động|đình công",
    re.IGNORECASE,
)
_LABOR_DISPUTE_OPERATION = re.compile(
    r"triệu tập|giấy mời|giấy triệu tập|gặp gỡ hai bên|cung cấp.{0,30}(?:tài liệu|chứng cứ)|"
    r"thu thập chứng cứ|tiến hành phiên họp|giải quyết vụ tranh chấp|"
    r"quyền và nghĩa vụ.{0,50}(?:hai bên|các bên)",
    re.IGNORECASE,
)
_LABOR_DISCIPLINE_CONTEXT = re.compile(
    r"kỷ luật sa thải|kỷ luật lao động|tự ý bỏ việc|tranh chấp lao động|"
    r"hợp đồng lao động|quan hệ lao động",
    re.IGNORECASE,
)
_LABOR_DISCIPLINARY_ABSENCE = re.compile(
    r"nghỉ việc có lý do chính đáng|tự ý bỏ việc",
    re.IGNORECASE,
)
_LABOR_DISCIPLINE_HEADING = re.compile(
    r"kỷ luật lao động|kỷ luật sa thải|trách nhiệm vật chất",
    re.IGNORECASE,
)
_LABOR_TERMINATION_HEADING = re.compile(
    r"đơn phương chấm dứt hợp đồng lao động|chấm dứt hợp đồng lao động|"
    r"thay đổi cơ cấu,? công nghệ và lý do kinh tế|cho thôi việc nhiều người lao động",
    re.IGNORECASE,
)
_LABOR_TERMINATION_GROUND = re.compile(
    r"ra nước ngoài sinh sống|khủng hoảng|suy thoái|thay đổi sản phẩm|thay đổi cơ cấu|"
    r"tái cơ cấu|sáp nhập|hợp nhất|chia,? tách|di dời|thu hẹp sản xuất",
    re.IGNORECASE,
)
_LABOR_RESTRUCTURING_TERMINATION = re.compile(
    r"thay đổi cơ cấu.{0,100}khoản\s+1\s+điều\s+44.{0,100}bộ luật lao động",
    re.IGNORECASE,
)
_WORKER_RIGHTS_PROTECTION_ON_CLOSURE = re.compile(
    r"bảo đảm quyền và lợi ích hợp pháp.{0,120}(?:nhà giáo|người lao động).{0,160}"
    r"(?:chấm dứt|buộc chấm dứt).{0,60}hoạt động trước thời hạn",
    re.IGNORECASE,
)
_WORKER_RIGHTS_ON_BRANCH_CLOSURE = re.compile(
    r"(?:tiếp tục sử dụng lao động|giải quyết đủ quyền lợi hợp pháp).{0,100}"
    r"người lao động.{0,100}(?:chi nhánh|văn phòng đại diện|địa điểm kinh doanh)",
    re.IGNORECASE,
)
_UNIVERSITY_SURPLUS_TAX_DISTRIBUTION = re.compile(
    r"phần còn lại.{0,100}phân phối cho các nhà đầu tư và người lao động.{0,100}nộp thuế",
    re.IGNORECASE,
)
_UNIVERSITY_SURPLUS_CONTEXT = re.compile(
    r"phần tài chính chênh lệch giữa thu và chi.{0,120}cơ sở giáo dục đại học tư thục",
    re.IGNORECASE,
)
_UNIVERSITY_FACILITY_OPERATION_CONDITION = re.compile(
    r"có đất đai,? cơ sở vật chất,? thiết bị.{0,100}ký túc xá sinh viên.{0,180}"
    r"an toàn cho người học,? người dạy và người lao động",
    re.IGNORECASE,
)
_UNIVERSITY_FACILITY_OPERATION_CONTEXT = re.compile(
    r"cơ sở giáo dục đại học được cho phép hoạt động đào tạo khi",
    re.IGNORECASE,
)
_PUBLIC_TEACHER_ADMINISTRATIVE_PAY_SCALE = re.compile(
    r"hệ thống thang,? bậc lương hành chính sự nghiệp của nhà nước",
    re.IGNORECASE,
)
_TEACHER_HIRING_CONTEXT = re.compile(r"tuyển dụng nhà giáo", re.IGNORECASE)
_TEACHER_HIRING_FUNCTION = re.compile(
    r"ưu tiên.{0,50}tuyển dụng|vị trí việc làm.{0,80}cần tuyển dụng|"
    r"đối tượng.{0,40}tuyển dụng",
    re.IGNORECASE,
)
_TEACHER_TRANSFER_CONTEXT = re.compile(r"điều động nhà giáo", re.IGNORECASE)
_TEACHER_TRANSFER_FUNCTION = re.compile(
    r"(?:đáp ứng|phù hợp).{0,100}vị trí việc làm|"
    r"vị trí việc làm.{0,100}(?:đáp ứng|phù hợp)|"
    r"điều động nhà giáo.{0,160}(?:công khai|minh bạch|khách quan)",
    re.IGNORECASE,
)
_PUBLIC_TEACHER_SECONDMENT = re.compile(
    r"biệt phái nhà giáo trong cơ sở giáo dục công lập.{0,140}"
    r"biệt phái viên chức",
    re.IGNORECASE,
)
_EMPLOYER_INSURANCE_ARREARS = re.compile(
    r"doanh nghiệp phải nộp đủ.{0,120}(?:bảo hiểm xã hội|\bBHXH\b).{0,120}còn nợ"
    r".{0,180}(?:hợp đồng|người lao động)",
    re.IGNORECASE,
)
_LABOR_CONTRACT_HEADING = re.compile(
    r"hợp đồng lao động|giao kết hợp đồng lao động|thực hiện hợp đồng lao động",
    re.IGNORECASE,
)
_LABOR_CONTRACT_OPERATION = re.compile(
    r"hợp đồng|giao kết|ký kết|thời hạn|người lao động|người sử dụng lao động|"
    r"trả lương|nghĩa vụ|trách nhiệm",
    re.IGNORECASE,
)
_LABOR_WAGE_HEADING = re.compile(r"tiền lương|tiền công|xếp lương", re.IGNORECASE)
_LABOR_WAGE_OPERATION = re.compile(
    r"lương|tiền công|trả|thanh toán|thang lương|bảng lương|phụ cấp",
    re.IGNORECASE,
)
_LABOR_AGREEMENT_HEADING = re.compile(
    r"thỏa ước lao động tập thể|thương lượng tập thể",
    re.IGNORECASE,
)
_LABOR_AGREEMENT_OPERATION = re.compile(
    r"điều kiện|quyền lợi|nội dung|hiệu lực|đăng ký|thời hạn|sửa đổi|đàm phán|"
    r"thương lượng|người lao động|người sử dụng lao động",
    re.IGNORECASE,
)
_LABOR_DISPUTE_SETUP = re.compile(
    r"thành lập|kiện toàn|bổ nhiệm|quyền hạn|trách nhiệm|họp|cung cấp|hòa giải|hoà giải|"
    r"trọng tài|giải quyết",
    re.IGNORECASE,
)
_LABOR_DISPUTE_COMPOSITION_OPERATION = re.compile(
    r"thành lập|kiện toàn|bổ nhiệm|thành phần|số lượng thành viên|chủ tịch|"
    r"nhiệm kỳ|miễn nhiệm|thay thế",
    re.IGNORECASE,
)
_LABOR_SCOPE_AMENDMENT = re.compile(
    r"sửa đổi|bổ sung|sửa đổi,? bổ sung|thay thế",
    re.IGNORECASE,
)
_PUBLIC_CAREER_COMPENSATION = re.compile(
    r"phụ cấp thâm niên|ngạch công chức|bậc lương|hệ số lương|"
    r"chuyển xếp lương cán bộ|mức lương của cán bộ,? công chức",
    re.IGNORECASE,
)
_DNNN_EMPLOYEE_GRADE_FUNCTION = re.compile(
    r"thi nâng ngạch|tiêu chuẩn.{0,80}ngạch|nâng ngạch viên chức chuyên môn",
    re.IGNORECASE,
)
_GENERAL_EFFECTIVITY_OR_IMPLEMENTATION = re.compile(
    r"^\s*(?:(?:điều\s+\d+\.?\s*)?(?:luật|nghị định|thông tư|quyết định|văn bản) này\s*)?"
    r"có hiệu lực thi hành\b|"
    r"^\s*kể từ ngày (?:luật|nghị định|thông tư|quyết định|văn bản) này có hiệu lực.{0,200}"
    r"(?:hết hiệu lực|bãi bỏ)|"
    r"^\s*(?:điều\s+\d+\.?\s*)?trách nhiệm thi hành\b|"
    r"^\s*(?:điều\s+\d+\.?\s*)?(?:các )?(?:bộ trưởng|thủ trưởng|chủ tịch ủy ban nhân dân).{0,240}"
    r"chịu trách nhiệm thi hành (?:nghị định|thông tư|quyết định|văn bản) này",
    re.IGNORECASE,
)
_SIGNATURE_ROLE_WORDS = frozenset(
    {
        "tm",
        "kt",
        "tl",
        "q",
        "chính",
        "phủ",
        "thủ",
        "tướng",
        "phó",
        "bộ",
        "trưởng",
        "thứ",
        "chủ",
        "tịch",
        "quốc",
        "hội",
        "nước",
        "án",
        "viện",
        "tòa",
        "nhân",
        "dân",
    }
)
_SIGNATURE_MARKER = re.compile(r"\(\s*đã\s+ký\s*\)", re.IGNORECASE)
_SIGNATURE_ONLY_IMPLEMENTATION_HEADING = re.compile(
    r"^\s*(?:các\s+)?(?:bộ trưởng|thủ trưởng|chủ tịch\s+ủy ban nhân dân).{0,240}"
    r"chịu trách nhiệm thi hành nhiệm vụ này\b",
    re.IGNORECASE,
)
_LABOR_CHILD_OPERATION = re.compile(
    r"tự ý bỏ việc|nghỉ việc|chấm dứt|sa thải|kỷ luật|giao kết|ký kết|thực hiện hợp đồng|"
    r"tiền lương|phụ cấp|người lao động|người sử dụng lao động",
    re.IGNORECASE,
)
_INSURANCE_PROCEDURE = re.compile(
    r"khiếu nại|tố cáo|thi hành quyết định|chậm đóng|trốn đóng|đóng bảo hiểm|"
    r"đối tượng tham gia|mức đóng|thời gian đóng|hưởng.{0,40}(?:bảo hiểm|trợ cấp)|"
    r"bảo lưu|xác nhận|chốt sổ",
    re.IGNORECASE,
)
_INSURANCE_MEMBERSHIP_OR_PAYMENT = re.compile(
    r"đóng|tham gia|chậm đóng|trốn đóng|căn cứ đóng|chốt sổ|xác nhận|bảo lưu",
    re.IGNORECASE,
)
_BHXH_SUBSTANTIVE_MEMBERSHIP_FUNCTION = re.compile(
    r"đóng.{0,40}(?:bảo hiểm xã hội|\bBHXH\b)|"
    r"tham gia.{0,40}(?:bảo hiểm xã hội|\bBHXH\b)|"
    r"(?:bảo hiểm xã hội|\bBHXH\b).{0,60}(?:mức đóng|thời gian đóng|chậm đóng|"
    r"trốn đóng|chốt sổ|bảo lưu|xác nhận)",
    re.IGNORECASE,
)
_INSURANCE_CLAIM_HEADING = re.compile(
    r"khiếu nại.{0,80}(?:bảo hiểm xã hội|\bBHXH\b)|"
    r"(?:bảo hiểm xã hội|\bBHXH\b).{0,80}khiếu nại",
    re.IGNORECASE,
)
_INSURANCE_CLAIM_OPERATION = re.compile(
    r"khiếu nại|tố cáo|thi hành quyết định|khôi phục quyền,? lợi ích hợp pháp",
    re.IGNORECASE,
)
_DNNN_WAGE_CONTEXT = re.compile(
    r"doanh nghiệp nhà nước|công ty nhà nước|công ty trách nhiệm hữu hạn một thành viên"
    r".{0,80}(?:nhà nước|vốn nhà nước)|trong doanh nghiệp nhà nước|"
    r"trong công ty nhà nước",
    re.IGNORECASE,
)
_DNNN_WORKER_PAY = re.compile(
    r"công nhân|lao động hợp đồng|người lao động|viên chức chuyên môn.{0,60}doanh nghiệp|"
    r"viên chức.{0,60}(?:công ty|doanh nghiệp)",
    re.IGNORECASE,
)
_PAY_SCALE_FUNCTION = re.compile(
    r"thang lương|bảng lương|xếp lương|ngạch,? bậc|phụ cấp lương|chuyển xếp lương",
    re.IGNORECASE,
)
_REGIONAL_ALLOWANCE = re.compile(r"phụ cấp khu vực|mức phụ cấp khu vực", re.IGNORECASE)
_REGIONAL_TABLE_ROW = re.compile(
    r"hệ số\s*[:=]?\s*\d|mức phụ cấp khu vực|địa phương,? đơn vị",
    re.IGNORECASE,
)
_WORKER_REMUNERATION_BASIS = re.compile(
    r"tiền lương|tiền công|thù lao|tiền thưởng|phụ cấp|tiền ăn|thường trực|chống dịch|"
    r"bảng lương|mức hỗ trợ",
    re.IGNORECASE,
)
_TABLE_AMOUNT_OR_ROW = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|đồng|nghìn|triệu)?|hệ số|mức phụ cấp|"
    r"địa phương,? đơn vị",
    re.IGNORECASE,
)
_BHXH_DIGITAL_TRANSACTION = re.compile(
    r"(?:đăng ký|thay đổi|ngừng|dừng).{0,100}(?:giao dịch điện tử|tham gia).{0,100}"
    r"(?:bảo hiểm xã hội|\bBHXH\b)|"
    r"(?:bảo hiểm xã hội|\bBHXH\b).{0,100}"
    r"(?:đăng ký|thay đổi|ngừng|dừng).{0,80}(?:giao dịch điện tử|tham gia)",
    re.IGNORECASE,
)
_PUBLIC_ZONE_ADMIN_FUNCTION = re.compile(
    r"cư trú|lưu trú|nhà ở|hạ tầng|quy hoạch|ban quản lý|đầu tư xây dựng|"
    r"hải quan|xuất nhập khẩu|thẻ tạm trú|thị thực|visa|quản lý nhà nước|cơ cấu tổ chức|"
    r"hoạt động giáo dục nghề nghiệp|đào tạo nghề|"
    r"doanh nghiệp cho thuê lại lao động.{0,120}(?:báo cáo|định kỳ|hoạt động)",
    re.IGNORECASE,
)
_ZONE_INSTRUMENT_TITLE = re.compile(
    r"khu công nghệ cao|khu công nghiệp|khu kinh tế",
    re.IGNORECASE,
)
_STRUCTURAL_SUPPORT_HEADING = re.compile(
    r"^\s*(?:chương\s+[ivxlcdm]+\.?\s*)?(?:bảo hiểm xã hội|lĩnh vực bảo hiểm xã hội|"
    r"quy định chung|điều khoản thi hành)\s*$",
    re.IGNORECASE,
)
_SOURCE_HEADING_OPERATIVE = re.compile(
    r"\b(?:quyết định|phải|có trách nhiệm|được phép|được hưởng|được cấp|trả|thanh toán|"
    r"sửa đổi|bổ sung|áp dụng|là|bao gồm|có hiệu lực|đăng ký|tuyển dụng)\b|"
    r"cần gửi văn bản yêu cầu|ban hành.{0,80}giấy phép lao động",
    re.IGNORECASE,
)
_GUIDES_LOCAL_TERMINATION_PROCEDURE = re.compile(
    r"hướng dẫn thực hiện.{0,80}khoản\s+12\s+điều\s+47",
    re.IGNORECASE,
)
_REDUNDANT_WORKER_DOCUMENT = re.compile(
    r"lao động dôi dư|sắp xếp lại doanh nghiệp nhà nước",
    re.IGNORECASE,
)
_REDUNDANCY_FUND_ADMINISTRATION = re.compile(
    r"nguồn kinh phí|quỹ hỗ trợ|quản lý quỹ|hạch toán|kho bạc|"
    r"bộ tài chính|phân bổ kinh phí|cấp kinh phí",
    re.IGNORECASE,
)
_REDUNDANCY_WORKER_RIGHT = re.compile(
    r"trợ cấp mất việc|trợ cấp thôi việc|lao động dôi dư.{0,100}(?:được hưởng|được trả)|"
    r"người lao động.{0,100}(?:được hưởng|được trả|hoàn trả|thôi việc)|"
    r"được tuyển dụng lại.{0,100}(?:hoàn trả|trả lại)",
    re.IGNORECASE,
)
_REDUNDANCY_WORKER_ENFORCEMENT = re.compile(
    r"giám sát việc thực hiện chế độ.{0,80}người lao động|"
    r"theo dõi việc thực hiện.{0,80}chế độ.{0,80}người lao động",
    re.IGNORECASE,
)
_REDUNDANCY_WORKER_POLICY_DUTY = re.compile(
    r"giải quyết chính sách,? chế độ đối với người lao động",
    re.IGNORECASE,
)
_REDUNDANCY_BHXH_PAYER = re.compile(
    r"quỹ bảo hiểm xã hội chịu trách nhiệm giải quyết chế độ bảo hiểm xã hội.{0,100}"
    r"bộ luật lao động",
    re.IGNORECASE,
)
_DOMESTIC_WORK_EMPLOYMENT_CONDITION = re.compile(
    r"người giúp việc gia đình|lao động là người giúp việc",
    re.IGNORECASE,
)
_DOMESTIC_WORK_CONDITION = re.compile(
    r"hợp đồng|tiền lương|thời giờ nghỉ|thời giờ làm việc|điều kiện làm việc|"
    r"người sử dụng lao động phải|người lao động được",
    re.IGNORECASE,
)
_DOMESTIC_WORK_ADMIN_FUNCTION = re.compile(
    r"báo cáo hằng năm|báo cáo định kỳ|ủy ban nhân dân.{0,100}(?:kiểm tra|báo cáo)|"
    r"quản lý nhà nước",
    re.IGNORECASE,
)
_OUTBOUND_EMPLOYMENT = re.compile(
    r"người lao động.{0,100}đi làm việc.{0,50}ở nước ngoài|"
    r"đi làm việc có thời hạn ở n[ưu]ớc ngoài|lao động Việt Nam.{0,80}ở n[ưu]ớc ngoài",
    re.IGNORECASE,
)
_SKILL_CERTIFICATION = re.compile(
    r"chứng chỉ kỹ năng nghề quốc gia|đánh giá.{0,60}cấp chứng chỉ kỹ năng nghề|"
    r"danh mục công việc.{0,100}chứng chỉ kỹ năng nghề",
    re.IGNORECASE,
)
_SOCIAL_ASSISTANCE = re.compile(
    r"trợ giúp xã hội|bảo trợ xã hội|cơ sở bảo trợ xã hội|chính sách ưu đãi người có công",
    re.IGNORECASE,
)
_PUBLIC_CAREER_FUNCTION = re.compile(
    r"công chức|viên chức|cán bộ|tuyển dụng.{0,60}cán bộ,? công chức|"
    r"quản lý cán bộ,? công chức|chế độ công vụ|ngạch công chức|"
    r"vị trí việc làm.{0,60}viên chức|đơn vị sự nghiệp của nhà nước",
    re.IGNORECASE,
)
_PUBLIC_CAREER_OPERATION = re.compile(
    r"tuyển dụng|bổ nhiệm|miễn nhiệm|xếp ngạch|thi nâng ngạch|vị trí việc làm|"
    r"tiêu chuẩn chức danh nghề nghiệp|đánh giá,? phân loại viên chức",
    re.IGNORECASE,
)
_JUDICIAL_OR_CRIMINAL = re.compile(
    r"giám định tư pháp theo vụ việc|người giám định tư pháp|"
    r"tội gian lận bảo hiểm xã hội|tội trốn đóng bảo hiểm xã hội|"
    r"hội đồng giám định y khoa|tiêu chuẩn thương tật|tiêu chuẩn bệnh tật",
    re.IGNORECASE,
)
_PUBLIC_ORG_FUNCTION = re.compile(
    r"chức năng,? nhiệm vụ,? quyền hạn.{0,100}cơ cấu tổ chức|"
    r"tổ chức bộ máy của bộ|kiện toàn.{0,50}cơ quan",
    re.IGNORECASE,
)
_BUSINESS_GOVERNANCE = re.compile(
    r"người đại diện phần vốn nhà nước|người quản lý doanh nghiệp nhà nước|"
    r"hội đồng quản trị|đại hội đồng cổ đông|ban kiểm soát|quyền của cổ đông|"
    r"quản trị doanh nghiệp|thù lao.{0,40}(?:giám đốc|người quản lý)|"
    r"bán hàng đa cấp|hợp đồng.{0,40}người tiêu dùng",
    re.IGNORECASE,
)
_BUSINESS_TITLE = re.compile(
    r"luật doanh nghiệp|quản lý,? sử dụng vốn nhà nước|bảo vệ quyền lợi người tiêu dùng|"
    r"doanh nghiệp nhà nước|công ty nhà nước|khu công nghiệp|khu kinh tế|"
    r"điều kiện đầu tư kinh doanh",
    re.IGNORECASE,
)
_PUBLIC_SECURITY_SERVICE_CAREER = re.compile(
    r"(?:sĩ quan|hạ sĩ quan|chiến sĩ|công nhân công an).{0,100}công an nhân dân|"
    r"công an nhân dân.{0,100}(?:sĩ quan|hạ sĩ quan|chiến sĩ|công nhân công an)",
    re.IGNORECASE,
)
_PUBLIC_SECURITY_SERVICE_BENEFIT = re.compile(
    r"thôi phục vụ|hy sinh|từ trần|trợ cấp một lần|quy đổi.{0,80}tính hưởng chế độ",
    re.IGNORECASE,
)
_DNNN_MANAGER_PAY = re.compile(
    r"tổng giám đốc|giám đốc|phó tổng giám đốc|kế toán trưởng|"
    r"người quản lý doanh nghiệp nhà nước",
    re.IGNORECASE,
)
_HAZARDOUS_OCCUPATION_LIST = re.compile(
    r"danh mục nghề.{0,100}(?:nặng nhọc|độc hại|nguy hiểm)|"
    r"danh mục công việc.{0,100}(?:nặng nhọc|độc hại|nguy hiểm)",
    re.IGNORECASE,
)
_CONSTITUTIONAL_AMENDMENT = re.compile(
    r"(?:constitution|hiến pháp).{0,120}(?:amend|sửa đổi|bổ sung)|"
    r"(?:amend|sửa đổi|bổ sung).{0,120}(?:constitution|hiến pháp)",
    re.IGNORECASE,
)
_GOVERNMENT_OFFICE = re.compile(
    r"national assembly|president of the state|government|quốc hội|chủ tịch nước|"
    r"thẩm phán|judge|cơ quan nhà nước",
    re.IGNORECASE,
)
_HEALTH_REGIME = re.compile(
    r"bảo hiểm y tế|\bBHYT\b|quỹ bảo hiểm y tế|thẻ bảo hiểm y tế|"
    r"bệnh binh|xuất ngũ|hội đồng giám định y khoa|tiêu chuẩn thương tật|"
    r"tiêu chuẩn bệnh tật|chế độ chống dịch|phụ cấp đặc thù.{0,60}y tế",
    re.IGNORECASE,
)
_MEDICAL_ASSESSMENT_FUNCTION = re.compile(
    r"khám giám định|giám định.{0,50}(?:suy giảm|thương tật|bệnh tật)|"
    r"suy giảm khả năng lao động|hội đồng giám định y khoa|"
    r"tiêu chuẩn thương tật|tiêu chuẩn bệnh tật|"
    r"giấy (?:chứng nhận|xác nhận) nghỉ việc hưởng",
    re.IGNORECASE,
)


def _strong_title_terms(title: str) -> list[str]:
    """Trả về các tín hiệu domain trực tiếp trong tiêu đề."""

    value = title.casefold()
    terms = {
        "hợp đồng lao động": "hợp đồng lao động",
        "lao động hợp đồng": "hợp đồng lao động",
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


def _source_context_title(title: str, structure_chain: list[dict]) -> str:
    """Lấy ngữ cảnh gần nhất từ cây nguồn đã xác minh, không dùng version gộp con."""

    for node in structure_chain[1:]:
        source_text = "\n".join(
            part
            for part in (node.get("heading_text"), node.get("direct_content"))
            if isinstance(part, str) and part.strip()
        )
        if not source_text:
            continue
        outside = _local_functional_outside_guard("", source_text, [node])
        if (
            outside is not None
            and outside[0] == "OUT_OF_SCOPE"
            and outside[1] != "FUNCTIONAL_STRUCTURAL_SUPPORT_ONLY"
        ):
            return ""
        if _strong_title_terms(source_text):
            return source_text
    return title


def _has_direct_labor_scope_function(text: str, title: str = "") -> bool:
    """Chỉ coi ngoại lệ metadata là IN khi nội dung thực hiện chức năng thuộc ba cụm."""

    classified = classify_provision(text, title)
    if classified in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
        return True
    return bool(
        _INBOUND_WORK_PERMIT.search(text)
        or _EMPLOYMENT_TERMINATION.search(text)
        or (
            _WORKER_RECIPIENT.search(text)
            and _WORKER_REMUNERATION_BASIS.search(text)
            and _WORKER_REMUNERATION_OPERATION.search(text)
            and not _WORKER_LOAN_SCHEME.search(text)
            and not _VOLUNTEER_ALLOWANCE_RECIPIENT.search(text)
        )
        or (
            _LABOR_DISPUTE_BODY.search(f"{title}\n{text}")
            and (_LABOR_DISPUTE_OPERATION.search(text) or _LABOR_DISPUTE_SETUP.search(text))
        )
        or (
            _BHXH_SUBSTANTIVE_MEMBERSHIP_FUNCTION.search(text)
            and (
                _BHXH_LABOR_LINK.search(text)
                or re.search(r"người tham gia|đối tượng tham gia", text, re.IGNORECASE)
            )
        )
        or (_BHTN_CORE.search(text) and _BHTN_STRONG_LOCAL.search(text))
    )


def _official_metadata_out_of_scope(
    title: str, text: str, issuer: str = "", *, allow_specific_topic: bool = False
) -> bool:
    """Đóng ngoài scope từ metadata; nhánh chủ đề cụ thể chỉ dùng ở lượt cuối."""

    general_non_labor_title = _NON_LABOR_DOCUMENT_TITLE.search(title)
    if allow_specific_topic and (
        _METADATA_NON_LABOR_TITLE.search(title) or general_non_labor_title
    ):
        if not text.strip() or _has_direct_labor_scope_function(text, title):
            return False
        if _METADATA_CLEAR_NON_LABOR_TITLE.search(title):
            return True
        if general_non_labor_title and not _METADATA_NON_LABOR_TITLE.search(title):
            return True
        return not re.search(
            r"bộ luật lao động|hợp đồng lao động|quan hệ lao động|người lao động",
            title,
            re.IGNORECASE,
        )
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
    if _EXPLICIT_BHTN_LAW_TITLE.search(value):
        return "BHTN_TERMINATION"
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
    require_direct_source_context: bool = False,
    direct_source_domains: dict[str, str] | None = None,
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
            if (
                require_direct_source_context
                and (direct_source_domains or {}).get(parent_id) != decision
            ):
                return None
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
    if (_METADATA_NON_LABOR_TITLE.search(value) or _FINANCIAL_ACTIVITY.search(value)) and not (
        bhxh_local or _BHTN_STRONG_LOCAL.search(value)
    ):
        return False
    if inherited_domain == "HDLD_LIFECYCLE":
        if _NON_LABOR_CONTRACT.search(value) and not re.search(
            r"hợp đồng lao động|quan hệ lao động", value, re.IGNORECASE
        ):
            return False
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


def _verified_structure_contexts(
    structure_dir: str | Path | None,
    identity_dir: str | Path,
    identity_by_id: dict[str, dict],
    provisions: list[dict],
    catalog: dict,
    catalog_sha256: str,
) -> tuple[dict[str, list[dict]], str | None, dict[str, list[dict]], dict | None]:
    """Nối cấu trúc nguồn đã khóa lineage vào provision identity."""

    if structure_dir is None:
        return {}, None, {}, None
    directory = Path(structure_dir)
    structure_path = directory / "structure_candidates.jsonl"
    identity_path = Path(identity_dir) / "documents.jsonl"
    identity_run = _load_json(Path(identity_dir) / "run.json", "identity run")
    structure_run = _load_json(directory / "run.json", "structure run")
    identity_sha = _sha256(identity_path)
    identity_outputs = identity_run.get("output_sha256")
    structure_outputs = structure_run.get("output_sha256")
    expected_identity_sha = (
        identity_outputs.get("documents.jsonl") if isinstance(identity_outputs, dict) else None
    )
    expected_structure_sha = (
        structure_outputs.get("structure_candidates.jsonl")
        if isinstance(structure_outputs, dict)
        else None
    )
    identity_run_id = identity_run.get("identity_run_id")
    if (
        identity_run.get("status") != "SUCCEEDED"
        or identity_run.get("catalog_sha256") != catalog_sha256
        or not isinstance(identity_run_id, str)
        or not _SHA256_RE.fullmatch(str(expected_identity_sha or ""))
        or identity_sha != expected_identity_sha
    ):
        raise ValueError("identity documents are not a verified structure input")
    if (
        structure_run.get("status") != "SUCCEEDED"
        or structure_run.get("catalog_sha256") != catalog_sha256
        or structure_run.get("snapshot_cutoff") != catalog.get("snapshot_cutoff")
        or structure_run.get("input_identity_run_id") != identity_run_id
        or structure_run.get("input_identity_documents_sha256") != identity_sha
        or not _SHA256_RE.fullmatch(str(expected_structure_sha or ""))
        or not structure_path.is_file()
        or _sha256(structure_path) != expected_structure_sha
    ):
        raise ValueError("structure output is not bound to the current identity and catalog")

    nodes_by_id: dict[str, dict] = {}
    nodes_by_document: dict[str, list[dict]] = defaultdict(list)
    for row in _load_jsonl(structure_path):
        node_id = row.get("node_candidate_id")
        document_id = row.get("document_id")
        if not isinstance(node_id, str) or not isinstance(document_id, str):
            raise TypeError("structure node identity fields are required")
        if node_id in nodes_by_id:
            raise ValueError(f"duplicate structure node: {node_id}")
        direct_content = row.get("direct_content")
        if direct_content not in (None, ""):
            if not isinstance(direct_content, str):
                raise ValueError(f"structure direct content must be text: {node_id}")
            content_sha = hashlib.sha256(str(direct_content).encode()).hexdigest()
            if row.get("direct_content_sha256") != content_sha:
                raise ValueError(f"structure direct content checksum mismatch: {node_id}")
        nodes_by_id[node_id] = row
        if document_id in identity_by_id:
            nodes_by_document[document_id].append(row)

    contexts: dict[str, list[dict]] = {}
    for provision in provisions:
        provision_id = provision.get("provision_id")
        document_id = provision.get("document_id")
        source_node_id = provision.get("source_node_candidate_id")
        node = nodes_by_id.get(source_node_id) if isinstance(source_node_id, str) else None
        if (
            not isinstance(provision_id, str)
            or node is None
            or node.get("document_id") != document_id
        ):
            continue
        chain = [node]
        parent_id = node.get("parent_node_candidate_id")
        seen = {source_node_id}
        while isinstance(parent_id, str) and parent_id not in seen:
            seen.add(parent_id)
            parent = nodes_by_id.get(parent_id)
            if (
                parent is None
                or parent.get("document_id") != document_id
                or parent.get("artifact_id") != node.get("artifact_id")
                or parent.get("source_content_sha256") != node.get("source_content_sha256")
            ):
                break
            chain.append(parent)
            parent_id = parent.get("parent_node_candidate_id")
        contexts[provision_id] = chain
    return contexts, str(expected_structure_sha), dict(nodes_by_document), structure_run


def _verified_source_manifest_artifacts(
    manifest_path: str | Path,
    *,
    structure_run: dict | None,
    catalog: dict,
    catalog_sha256: str,
) -> tuple[dict[str, dict], str]:
    """Lấy artifact đã xác minh từ manifest gắn với run cấu trúc hiện hành."""

    if structure_run is None:
        raise ValueError("source-function facts require a verified structure run")
    path = Path(manifest_path)
    manifest_sha256 = _sha256(path)
    expected_path = structure_run.get("manifest_path")
    expected_sha256 = structure_run.get("manifest_sha256")
    if (
        not isinstance(expected_path, str)
        or not isinstance(expected_sha256, str)
        or not _SHA256_RE.fullmatch(expected_sha256)
        or manifest_sha256 != expected_sha256
    ):
        raise ValueError("source manifest is not bound to the verified structure run")
    manifest = _load_json(path, "official source manifest")
    if (
        manifest.get("schema_version") != 3
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("snapshot_cutoff") != catalog.get("snapshot_cutoff")
        or manifest.get("catalog_sha256") != catalog_sha256
        or manifest.get("active_catalog_sha256") != catalog_sha256
    ):
        raise ValueError("source manifest is not bound to the active catalog and snapshot")

    catalog_rows = catalog.get("artifacts")
    manifest_rows = manifest.get("artifacts")
    if (
        not isinstance(catalog_rows, list)
        or not isinstance(manifest_rows, list)
        or any(not isinstance(row, dict) for row in catalog_rows + manifest_rows)
    ):
        raise ValueError("catalog or source manifest artifact records are malformed")
    catalog_by_key: dict[str, dict] = {}
    for row in catalog_rows:
        key = row.get("artifact_key")
        if not isinstance(key, str) or key in catalog_by_key:
            raise ValueError("catalog artifact keys are missing or duplicated")
        catalog_by_key[key] = row

    artifacts_by_id: dict[str, dict] = {}
    for row in manifest_rows:
        artifact_id = row.get("artifact_id")
        if not isinstance(artifact_id, str):
            raise TypeError("source manifest artifact ID must be text")
        if artifact_id in artifacts_by_id:
            raise ValueError(f"duplicate source manifest artifact: {artifact_id}")
        spec = catalog_by_key.get(row.get("artifact_key"))
        if (
            spec is None
            or row.get("source_id") != spec.get("source_id")
            or row.get("document_key") != spec.get("document_key")
            or row.get("catalog_stage") != spec.get("catalog_stage")
            or row.get("selection_verification_status") != "VERIFIED"
            or spec.get("selection_verification_status") != "VERIFIED"
            or row.get("quality_status") != "PASSED"
            or not isinstance(row.get("validation"), dict)
            or row["validation"].get("status") != "PASSED"
            or not _SHA256_RE.fullmatch(str(row.get("sha256") or ""))
        ):
            raise ValueError(f"source manifest artifact is not verified: {artifact_id}")
        artifacts_by_id[artifact_id] = row
    return artifacts_by_id, manifest_sha256


def _verified_source_function_facts(
    facts_path: str | Path | None,
    *,
    verified_artifacts_by_id: dict[str, dict],
    catalog_sha256: str,
    structure_sha256: str | None,
    provisions: list[dict],
    versions: list[dict],
    blocked_provision_ids: set[str],
    structure_nodes_by_document: dict[str, list[dict]],
) -> tuple[dict[str, dict], str | None]:
    """Xác minh facts chức năng theo catalog và đúng cây cấu trúc nguồn."""

    if facts_path is None:
        return {}, None
    if structure_sha256 is None:
        raise ValueError("source-function facts require a verified structure input")
    path = Path(facts_path)
    facts_sha256 = _sha256(path)
    payload = _load_json(path, "source-function facts")
    if _sha256(path) != facts_sha256:
        raise ValueError("source-function facts changed while being read")
    if set(payload) != {
        "schema_version",
        "catalog_sha256",
        "structure_output_sha256",
        "facts",
    }:
        raise ValueError("source-function facts contain unsupported envelope fields")
    if (
        payload.get("schema_version") != _SOURCE_FUNCTION_FACT_SCHEMA
        or payload.get("catalog_sha256") != catalog_sha256
        or payload.get("structure_output_sha256") != structure_sha256
    ):
        raise ValueError("source-function facts are not bound to the active catalog and structure")
    facts = payload.get("facts")
    if not isinstance(facts, list):
        raise TypeError("source-function facts must be a list")

    provision_by_id = {
        row.get("provision_id"): row
        for row in provisions
        if isinstance(row.get("provision_id"), str)
    }
    versions_by_provision: dict[str, list[dict]] = defaultdict(list)
    for row in versions:
        provision_id = row.get("provision_id")
        if isinstance(provision_id, str):
            versions_by_provision[provision_id].append(row)
    nodes_by_id = {
        node.get("node_candidate_id"): node
        for rows in structure_nodes_by_document.values()
        for node in rows
        if isinstance(node.get("node_candidate_id"), str)
    }
    resolved: dict[str, dict] = {}

    def ancestor_ids(node: dict) -> set[str]:
        result: set[str] = set()
        parent_id = node.get("parent_node_candidate_id")
        seen = {node.get("node_candidate_id")}
        while isinstance(parent_id, str):
            if parent_id in seen:
                raise ValueError("cycle in source-function fact context")
            seen.add(parent_id)
            parent = nodes_by_id.get(parent_id)
            if (
                parent is None
                or parent.get("document_id") != node.get("document_id")
                or parent.get("artifact_id") != node.get("artifact_id")
                or parent.get("source_content_sha256") != node.get("source_content_sha256")
            ):
                raise ValueError("source-function fact context crosses a source tree")
            result.add(parent_id)
            parent_id = parent.get("parent_node_candidate_id")
        return result

    def descends_from(node: dict, target_node_id: str) -> bool:
        current = node
        seen: set[str] = set()
        while isinstance(current.get("parent_node_candidate_id"), str):
            parent_id = current["parent_node_candidate_id"]
            if parent_id == target_node_id:
                return True
            if parent_id in seen:
                raise ValueError("cycle in source-function fact context")
            seen.add(parent_id)
            parent = nodes_by_id.get(parent_id)
            if (
                parent is None
                or parent.get("document_id") != node.get("document_id")
                or parent.get("artifact_id") != node.get("artifact_id")
                or parent.get("source_content_sha256") != node.get("source_content_sha256")
            ):
                raise ValueError("source-function fact context crosses a source tree")
            current = parent
        return False

    for fact in facts:
        if not isinstance(fact, dict):
            raise TypeError("each source-function fact must be an object")
        provision_id = fact.get("provision_id")
        function_code = fact.get("function_code")
        if not isinstance(provision_id, str) or provision_id not in provision_by_id:
            raise ValueError("source-function fact references an unknown provision")
        if provision_id in resolved:
            raise ValueError(f"duplicate source-function fact: {provision_id}")
        if provision_id in blocked_provision_ids:
            raise ValueError(f"source-function fact targets UNKNOWN or CONFLICT: {provision_id}")
        if not isinstance(function_code, str):
            raise TypeError(f"source-function code must be text: {provision_id}")
        decision = _SOURCE_FUNCTION_DOMAINS.get(function_code)
        if decision is None:
            raise ValueError(f"unsupported source-function code: {function_code}")

        provision = provision_by_id[provision_id]
        target_node_id = provision.get("source_node_candidate_id")
        target_node = nodes_by_id.get(target_node_id)
        artifact_id = fact.get("source_artifact_id")
        source_sha256 = fact.get("source_content_sha256")
        if (
            target_node is None
            or not isinstance(artifact_id, str)
            or not isinstance(source_sha256, str)
            or not _SHA256_RE.fullmatch(source_sha256)
            or target_node.get("document_id") != provision.get("document_id")
            or target_node.get("artifact_id") != artifact_id
            or target_node.get("source_content_sha256") != source_sha256
        ):
            raise ValueError(f"source-function fact has stale target binding: {provision_id}")
        artifact = verified_artifacts_by_id.get(artifact_id)
        if (
            artifact is None
            or artifact.get("selection_verification_status") != "VERIFIED"
            or artifact.get("quality_status") != "PASSED"
            or not isinstance(artifact.get("validation"), dict)
            or artifact["validation"].get("status") != "PASSED"
            or not _SHA256_RE.fullmatch(str(artifact.get("sha256") or ""))
        ):
            raise ValueError(
                f"source-function fact lacks an active verified artifact: {provision_id}"
            )

        for version in versions_by_provision.get(provision_id, []):
            if version.get("verification_status") in {"UNKNOWN", "CONFLICT"}:
                raise ValueError(
                    f"source-function fact targets UNKNOWN or CONFLICT: {provision_id}"
                )
            proof = version.get("source_content_verification")
            if not isinstance(proof, dict):
                raise TypeError(
                    f"source-function fact targets version without source content proof: "
                    f"{provision_id}"
                )
            if (
                proof.get("artifact_id") != artifact_id
                or proof.get("source_content_sha256") != source_sha256
            ):
                raise ValueError(
                    f"source-function fact crosses reconstructed source versions: {provision_id}"
                )
            if proof.get("status") != "SOURCE_CONTENT_VERIFIED" or proof.get(
                "artifact_sha256"
            ) != artifact.get("sha256"):
                raise ValueError(
                    f"source-function fact has unverified source content: {provision_id}"
                )

        supports = fact.get("support_nodes")
        if not isinstance(supports, list) or not supports:
            raise ValueError(f"source-function fact has no supporting source nodes: {provision_id}")
        if set(fact) != {
            "provision_id",
            "source_artifact_id",
            "source_content_sha256",
            "function_code",
            "support_nodes",
        }:
            raise ValueError(f"source-function fact contains unsupported fields: {provision_id}")
        own_supports = 0
        seen_support_ids: set[str] = set()
        context_node_id = target_node_id
        has_quote = False
        for support in supports:
            if not isinstance(support, dict):
                raise TypeError("source-function support node must be an object")
            if set(support) != {
                "role",
                "node_candidate_id",
                "quote_field",
                "exact_quote",
                "quote_sha256",
                "source_locator",
            }:
                raise ValueError(
                    f"source-function support contains unsupported fields: {provision_id}"
                )
            node_id = support.get("node_candidate_id")
            role = support.get("role")
            if not isinstance(node_id, str) or node_id in seen_support_ids:
                raise ValueError(f"duplicate or missing support node: {provision_id}")
            seen_support_ids.add(node_id)
            node = nodes_by_id.get(node_id)
            if (
                node is None
                or node.get("document_id") != provision.get("document_id")
                or node.get("artifact_id") != artifact_id
                or node.get("source_content_sha256") != source_sha256
            ):
                raise ValueError(f"source-function support is not source-bound: {provision_id}")
            if role == "OWN":
                own_supports += 1
                related = node_id == target_node_id
            elif role == "ANCESTOR":
                related = node_id in ancestor_ids(target_node)
            elif role == "DESCENDANT":
                related = descends_from(node, target_node_id)
            else:
                raise ValueError(f"unsupported source-function support role: {role}")
            if not related:
                raise ValueError(f"source-function support is outside target tree: {provision_id}")

            quote_field = support.get("quote_field")
            quote = support.get("exact_quote")
            locator = support.get("source_locator")
            if quote_field not in {"heading_text", "direct_content"} or not isinstance(quote, str):
                raise ValueError(f"source-function support quote is malformed: {provision_id}")
            source_field = node.get(quote_field)
            if not isinstance(source_field, str) or quote != source_field:
                raise ValueError(f"source-function support quote mismatch: {provision_id}")
            if hashlib.sha256(quote.encode("utf-8")).hexdigest() != support.get("quote_sha256"):
                raise ValueError(f"source-function support quote checksum mismatch: {provision_id}")
            if not isinstance(locator, str) or locator != node.get("source_locator"):
                raise ValueError(f"source-function support locator mismatch: {provision_id}")
            has_quote = has_quote or bool(quote.strip())
            if role != "OWN" and quote.strip() and context_node_id == target_node_id:
                context_node_id = node_id

        if own_supports != 1 or not has_quote:
            raise ValueError(
                f"source-function fact must bind exactly one target node: {provision_id}"
            )
        resolved[provision_id] = {
            "domain_decision": decision,
            "function_code": function_code,
            "basis": f"SOURCE_FUNCTION_FACT_{function_code}",
            "context_node_id": context_node_id,
        }
    return resolved, facts_sha256


def _signature_name(value: str) -> bool:
    """Nhận diện tên người ký mà không coi đoạn nội dung kèm chữ ký là chữ ký thuần."""

    words = re.findall(r"[^\W\d_]+", value, re.UNICODE)
    return (
        2 <= len(words) <= 5
        and all(word[0].isupper() for word in words)
        and all(char.isalpha() or char in " .-'’" for char in value)
    )


def _strip_article_prefix(value: str) -> str:
    """Bỏ số Điều và dấu câu biến thể trước khi xét heading chức năng."""

    return re.sub(
        r"^\s*điều\s+\d+(?:\s*[.\-–:])*\s*",
        "",
        value,
        flags=re.IGNORECASE,
    )


def _signature_only_direct_content(value: str) -> bool:
    """Chỉ nhận toàn field là chức danh/người ký và dấu xác nhận ký."""

    signature_parts = _SIGNATURE_MARKER.split(value.strip(), maxsplit=1)
    if len(signature_parts) != 2:
        return False
    prefix = signature_parts[0].strip(" .,:;/-")
    signer = signature_parts[1].strip(" .,:;/-")
    if signer and not _signature_name(signer):
        return False
    if not prefix:
        return bool(signer)
    tokens = re.findall(r"[^\W\d_]+", prefix, re.UNICODE)
    is_official_role = (
        bool(tokens)
        and all(token.casefold() in _SIGNATURE_ROLE_WORDS for token in tokens)
        and all(char.isalpha() or char.isspace() or char in "." for char in prefix)
    )
    return is_official_role or (not signer and _signature_name(prefix))


def _signature_only_heading(value: str) -> bool:
    """Nhận heading chỉ chứa chức danh ký, không nhận heading có chức năng pháp lý."""

    heading = _strip_article_prefix(value)
    tokens = re.findall(r"[^\W\d_]+", heading, re.UNICODE)
    return (
        bool(tokens)
        and all(token.casefold() in _SIGNATURE_ROLE_WORDS for token in tokens)
        and all(char.isalpha() or char.isspace() or char in "." for char in heading)
    )


def _bare_article_heading(value: str) -> bool:
    """Nhận heading Điều chỉ có số hiệu, không gồm câu quy phạm."""

    heading = _strip_article_prefix(value)
    return not heading.strip() or bool(re.fullmatch(r"\s*\d+\s*[.:–-]*\s*", heading, re.IGNORECASE))


def _local_functional_outside_guard(
    document_title: str,
    text: str,
    structure_chain: list[dict],
    *,
    source_node_has_children: bool | None = None,
) -> tuple[str, str, str | None] | None:
    """Chặn ngoài-scope theo nội dung trực tiếp trước khi kế thừa ngữ cảnh."""

    own = structure_chain[0] if structure_chain else {}
    own_heading = own.get("heading_text") if isinstance(own.get("heading_text"), str) else ""
    own_content = own.get("direct_content") if isinstance(own.get("direct_content"), str) else ""
    source_own_text = "\n".join(part for part in (own_heading, own_content) if part.strip())
    own_text = source_own_text or text
    direct_worker_remuneration = bool(
        _WORKER_RECIPIENT.search(own_text)
        and _WORKER_REMUNERATION_BASIS.search(own_text)
        and _WORKER_REMUNERATION_OPERATION.search(own_text)
        and not _VOLUNTEER_ALLOWANCE_RECIPIENT.search(own_text)
    )
    direct_bhxh_membership = bool(_BHXH_SUBSTANTIVE_MEMBERSHIP_FUNCTION.search(own_text))
    context = "\n".join(
        part
        for node in structure_chain
        for part in (node.get("heading_text"), node.get("direct_content"))
        if isinstance(part, str) and part.strip()
    )
    independent_insurance_benefit = bool(
        (
            _INSURANCE_BENEFIT_REGIME.search(own_text)
            or (
                _INSURANCE_BENEFIT_REGIME.search(context)
                and _INSURANCE_BENEFIT_ELIGIBILITY_CRITERION.search(own_text)
            )
        )
        and not _BHXH_DIRECT_PARTICIPATION_ACTION.search(own_text)
        and not _LABOR_RETIREMENT_ENDPOINT.search(own_text)
    )
    title_context = f"{document_title}\n{context}"
    reference = (
        own.get("node_candidate_id") if isinstance(own.get("node_candidate_id"), str) else None
    )
    own_outside = f"{own_heading}\n{own_text}"
    labor_restructuring_termination = bool(
        _LABOR_RESTRUCTURING_TERMINATION.search(own_text)
        and (
            _LABOR_TERMINATION_HEADING.search(context)
            or (
                _LABOR_CONTRACT_HEADING.search(context)
                and _LABOR_TERMINATION_GROUND.search(own_text)
            )
        )
    )
    agreement_operation = _LABOR_AGREEMENT_OPERATION.search(own_text)
    agreement_context = _LABOR_AGREEMENT_HEADING.search(context)
    contract_operation = re.search(
        r"giao kết|ký kết|sửa đổi|tạm hoãn|chấm dứt|hết hạn|thời hạn|"
        r"điều kiện làm việc|quyền và nghĩa vụ",
        own_text,
        re.IGNORECASE,
    )
    contract_context = _LABOR_CONTRACT_HEADING.search(context)
    retirement_endpoint = _LABOR_RETIREMENT_ENDPOINT.search(own_text) and (
        _RETIREMENT_AGE_INSTRUMENT.search(document_title)
        or _FULL_LABOR_DOCUMENT_TITLE.search(document_title)
        or re.search(r"điều 169.{0,80}bộ luật lao động", own_text, re.IGNORECASE)
    )
    labor_termination_ground = bool(
        _LABOR_TERMINATION_GROUND.search(own_text)
        and (_LABOR_TERMINATION_HEADING.search(context) or _LABOR_CONTRACT_HEADING.search(context))
    )
    contract_sanction = bool(
        _LABOR_CONTRACT_VIOLATION_CONTEXT.search(context) and _SANCTION_AMOUNT.search(own_text)
    )
    insurance_contribution_sanction = bool(
        _SANCTION_AMOUNT.search(own_text)
        and _INSURANCE_CONTRIBUTION_VIOLATION_CONTEXT.search(context)
    )
    disciplinary_absence = bool(
        _LABOR_DISCIPLINE_HEADING.search(context)
        and _LABOR_DISCIPLINARY_ABSENCE.search(context)
        and (_HEALTH_CARE.search(own_text) or _MEDICAL_CERTIFICATE_BENEFIT.search(own_text))
    )
    direct_labor_function = bool(
        labor_restructuring_termination
        or labor_termination_ground
        or contract_sanction
        or insurance_contribution_sanction
        or disciplinary_absence
        or retirement_endpoint
        or _EMPLOYMENT_TERMINATION.search(own_text)
        or (agreement_context and agreement_operation)
        or (contract_context and contract_operation)
        or (
            _LABOR_DISPUTE_BODY.search(context)
            and not _PUBLIC_BODY_ADMIN_SUPPORT.search(own_text)
            and (
                _LABOR_DISPUTE_OPERATION.search(own_text)
                or _LABOR_DISPUTE_COMPOSITION_OPERATION.search(own_text)
            )
        )
    )
    direct_scope_operation = bool(
        direct_labor_function
        or direct_worker_remuneration
        or direct_bhxh_membership
        or insurance_contribution_sanction
        or _BHXH_WAGE_CONTRIBUTION.search(own_text)
        or _EMPLOYER_INSURANCE_ARREARS.search(own_text)
        or _REDUNDANCY_WORKER_RIGHT.search(own_text)
        or _REDUNDANCY_BHXH_PAYER.search(own_text)
        or (_BHXH_DIGITAL_TRANSACTION.search(own_text) and _WORKER_RECIPIENT.search(own_text))
        or (_BHTN_CORE.search(own_text) and _BHTN_STRONG_LOCAL.search(own_text))
    )
    explicit_work_scope_operation = bool(
        direct_labor_function
        or direct_worker_remuneration
        or _BHXH_DIRECT_PARTICIPATION_ACTION.search(own_text)
        or _BHXH_WAGE_CONTRIBUTION.search(own_text)
        or _EMPLOYER_INSURANCE_ARREARS.search(own_text)
        or _REDUNDANCY_WORKER_RIGHT.search(own_text)
        or _REDUNDANCY_BHXH_PAYER.search(own_text)
        or _BHXH_DIGITAL_TRANSACTION.search(own_text)
        or (_BHTN_CORE.search(own_text) and _BHTN_STRONG_LOCAL.search(own_text))
    )

    if _signature_only_direct_content(own_content) and source_node_has_children is False:
        implementation_heading = _strip_article_prefix(own_heading)
        if not direct_scope_operation and (
            _GENERAL_EFFECTIVITY_OR_IMPLEMENTATION.search(implementation_heading)
            or _SIGNATURE_ONLY_IMPLEMENTATION_HEADING.search(implementation_heading)
        ):
            return "OUT_OF_SCOPE", "FUNCTIONAL_EFFECTIVITY_OR_IMPLEMENTATION_ONLY", reference
        if not direct_scope_operation and (
            not own_heading.strip()
            or (own.get("node_type") == "ARTICLE" and _bare_article_heading(own_heading))
            or _signature_only_heading(own_heading)
        ):
            return "OUT_OF_SCOPE", "FUNCTIONAL_STRUCTURAL_SUPPORT_ONLY", reference

    if _STRUCTURAL_SUPPORT_HEADING.fullmatch(
        own_content.strip()
    ) or _STRUCTURAL_SUPPORT_HEADING.fullmatch(own_heading.strip()):
        return "OUT_OF_SCOPE", "FUNCTIONAL_STRUCTURAL_SUPPORT_ONLY", reference
    if _WORKER_RIGHTS_PROTECTION_ON_CLOSURE.search(own_text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_WORKER_PROTECTION_ON_CLOSURE", reference
    if _WORKER_RIGHTS_ON_BRANCH_CLOSURE.search(own_text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_WORKER_RIGHTS_ON_BRANCH_CLOSURE", reference
    if _EMPLOYER_INSURANCE_ARREARS.search(own_text):
        return "BHXH_HDLD", "FUNCTIONAL_EMPLOYER_INSURANCE_ARREARS", reference
    if _TEACHER_HIRING_CONTEXT.search(context) and _TEACHER_HIRING_FUNCTION.search(own_text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_TEACHER_RECRUITMENT_ENTRY", reference
    if _PUBLIC_TEACHER_SECONDMENT.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_TEACHER_SECONDMENT", reference
    if _TEACHER_TRANSFER_CONTEXT.search(context) and _TEACHER_TRANSFER_FUNCTION.search(own_text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_TEACHER_WORK_ASSIGNMENT", reference
    if _UNIVERSITY_SURPLUS_TAX_DISTRIBUTION.search(own_text) and _UNIVERSITY_SURPLUS_CONTEXT.search(
        context
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_UNIVERSITY_SURPLUS_DISTRIBUTION", reference
    if _UNIVERSITY_FACILITY_OPERATION_CONDITION.search(
        own_text
    ) and _UNIVERSITY_FACILITY_OPERATION_CONTEXT.search(context):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_EDUCATION_FACILITY_LICENSING", reference
    if _PUBLIC_TEACHER_ADMINISTRATIVE_PAY_SCALE.search(own_text) and re.search(
        r"thang,? bậc lương của nhà giáo", own_text, re.IGNORECASE
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_TEACHER_PAY_SCALE", reference
    if (
        _VOLUNTEER_ALLOWANCE_RECIPIENT.search(own_text)
        and _WORKER_REMUNERATION_BASIS.search(own_text)
        and _WORKER_REMUNERATION_OPERATION.search(own_text)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_VOLUNTEER_ALLOWANCE", reference
    if _INTERNAL_REWARD_ALLOCATION.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_INTERNAL_REWARD_ALLOCATION", reference
    if _WORKER_LOAN_SCHEME.search(own_text) and _WORKER_RECIPIENT.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_WORKER_LOAN_SCHEME", reference
    if _PUBLIC_OFFICIAL_PERMIT_EXEMPTION.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_OFFICIAL_PERMIT_EXEMPTION", reference
    if (
        _BUSINESS_TITLE.search(document_title)
        and _BUSINESS_GOVERNANCE.search(context)
        and _WORKER_REMUNERATION_BASIS.search(own_text)
        and _WORKER_REMUNERATION_OPERATION.search(own_text)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_BUSINESS_STATUTORY_ROLE_COMPENSATION", reference
    if (
        _PUBLIC_SECURITY_SERVICE_CAREER.search(title_context)
        and _PUBLIC_SECURITY_SERVICE_BENEFIT.search(f"{own_text}\n{context}")
        and not _CONTRACT_WORKER_ANCHOR.search(own_text)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_SECURITY_SERVICE_BENEFIT", reference
    if (
        _MEDICAL_ASSESSMENT_FUNCTION.search(f"{own_text}\n{context}")
        or _JUDICIAL_OR_CRIMINAL.search(own_text)
        or _HEALTH_REGIME.search(own_text)
    ) and not explicit_work_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_HEALTH_OR_MEDICAL_REGIME", reference
    if independent_insurance_benefit:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_INSURANCE_BENEFIT_REGIME", reference
    if retirement_endpoint:
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_RETIREMENT_ENDPOINT", reference
    if contract_sanction:
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_CONTRACT_SANCTION", reference
    if insurance_contribution_sanction:
        return "BHXH_HDLD", "FUNCTIONAL_INSURANCE_CONTRIBUTION_SANCTION", reference
    if disciplinary_absence:
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_DISCIPLINARY_ABSENCE", reference
    if labor_termination_ground:
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_TERMINATION_GROUND", reference
    if direct_bhxh_membership:
        return "BHXH_HDLD", "FUNCTIONAL_BHXH_RIGHT_OR_OBLIGATION", reference
    if (
        _LABOR_DISPUTE_BODY.search(context)
        and _PUBLIC_BODY_ADMIN_SUPPORT.search(own_text)
        and not direct_scope_operation
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_DISPUTE_BODY_ADMIN_SUPPORT", reference
    if (
        _WORKER_REPRESENTATIVE_ORGANIZATION.search(document_title + "\n" + context)
        and _PUBLIC_LABOR_POLICY_FUNCTION.search(own_text)
        and _PUBLIC_POLICY_AUTHORITY.search(own_text + "\n" + context)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_LABOR_POLICY_CONSULTATION", reference
    if _HEALTH_CARE.search(own_outside) and not (
        direct_scope_operation
        or _BHXH_WAGE_CONTRIBUTION.search(own_text)
        or _BHXH_DIGITAL_TRANSACTION.search(own_text)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_HEALTH_CARE_OR_FINANCE", reference
    if _MEDICAL_CERTIFICATE_BENEFIT.search(own_text) and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_MEDICAL_BENEFIT_CERTIFICATION", reference
    if _INSURANCE_ADMIN_OR_FINANCE.search(own_text) and not (
        direct_scope_operation
        or _REDUNDANCY_WORKER_RIGHT.search(own_text)
        or _REDUNDANCY_BHXH_PAYER.search(own_text)
        or _BHXH_WAGE_CONTRIBUTION.search(own_text)
        or direct_bhxh_membership
        or _BHXH_DIGITAL_TRANSACTION.search(own_text)
        or (
            _INSURANCE_CLAIM_HEADING.search(context) and _INSURANCE_CLAIM_OPERATION.search(own_text)
        )
        or (_BHTN_CORE.search(own_text) and _BHTN_STRONG_LOCAL.search(own_text))
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_INSURANCE_ADMINISTRATION", reference
    if _PUBLIC_BUDGET_ADMINISTRATION.search(own_text) and not (
        direct_scope_operation
        or _REDUNDANCY_WORKER_RIGHT.search(own_text)
        or _REDUNDANCY_BHXH_PAYER.search(own_text)
        or _BHXH_WAGE_CONTRIBUTION.search(own_text)
        or direct_bhxh_membership
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_BUDGET_ADMINISTRATION", reference
    if (
        _CORPORATE_CAPITAL_FINANCING.search(own_text)
        and re.search(
            r"cổ phần hóa|sắp xếp lại doanh nghiệp nhà nước",
            title_context,
            re.IGNORECASE,
        )
        and not (
            direct_scope_operation
            or _REDUNDANCY_WORKER_RIGHT.search(own_text)
            or _REDUNDANCY_BHXH_PAYER.search(own_text)
            or _BHXH_WAGE_CONTRIBUTION.search(own_text)
        )
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_CORPORATE_CAPITAL_FINANCING", reference
    if _PUBLIC_ENFORCEMENT_FUNCTION.search(own_text) and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_ENFORCEMENT", reference
    if _LABOR_DISPUTE_BODY.search(
        f"{document_title}\n{context}"
    ) and _PUBLIC_BODY_ADMIN_SUPPORT.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_DISPUTE_BODY_ADMIN_SUPPORT", reference
    if _STRUCTURAL_OUTSIDE_FUNCTION.search(own_outside) and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_ADMINISTRATION_OR_IMPLEMENTATION", reference
    if _OUT.search(own_text) and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_EXCLUDED_BENEFIT_OR_REGIME", reference
    if _OUTBOUND_EMPLOYMENT.search(f"{document_title}\n{own_text}") and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTBOUND_EMPLOYMENT", reference
    if (
        _SKILL_CERTIFICATION.search(f"{document_title}\n{own_text}")
        and classify_provision(text) == "OUT_OF_SCOPE"
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_SKILL_CERTIFICATION", reference
    if _SOCIAL_ASSISTANCE.search(f"{document_title}\n{own_text}") and not (
        _EMPLOYMENT_PARTY.search(text) and _HDLD.search(text)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_SOCIAL_ASSISTANCE", reference
    if _JUDICIAL_OR_CRIMINAL.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_JUDICIAL_OR_MEDICAL_REVIEW", reference
    if _HEALTH_REGIME.search(own_text) and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_HEALTH_REGIME", reference
    if (
        not _DNNN_WAGE_CONTEXT.search(f"{document_title}\n{context}")
        and _PUBLIC_CAREER_FUNCTION.search(f"{document_title}\n{context}")
        and (
            _PUBLIC_CAREER_OPERATION.search(own_text)
            or _PUBLIC_CAREER_COMPENSATION.search(own_text)
        )
        and not direct_scope_operation
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_CAREER", reference
    if _CONSTITUTIONAL_AMENDMENT.search(own_text) and _GOVERNMENT_OFFICE.search(own_text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_CONSTITUTIONAL_GOVERNANCE", reference
    if (
        _BUSINESS_TITLE.search(document_title)
        and _BUSINESS_GOVERNANCE.search(own_text)
        and not direct_scope_operation
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_BUSINESS_OR_CONSUMER_GOVERNANCE", reference
    if _ZONE_INSTRUMENT_TITLE.search(document_title) and _PUBLIC_ZONE_ADMIN_FUNCTION.search(
        own_text
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_ZONE_ADMINISTRATION", reference
    if _GENERAL_EFFECTIVITY_OR_IMPLEMENTATION.search(own_text) and not direct_scope_operation:
        return "OUT_OF_SCOPE", "FUNCTIONAL_EFFECTIVITY_OR_IMPLEMENTATION_ONLY", reference
    return None


def _functional_scope_closure(
    document_title: str,
    text: str,
    structure_chain: list[dict],
    document_structure_nodes: list[dict],
    *,
    source_node_has_children: bool | None = None,
) -> tuple[str, str, str | None] | None:
    """Khép domain bằng chức năng cục bộ và tiêu đề cây nguồn cùng văn bản."""

    own = structure_chain[0] if structure_chain else {}
    own_heading = own.get("heading_text") if isinstance(own.get("heading_text"), str) else ""
    own_content = own.get("direct_content") if isinstance(own.get("direct_content"), str) else ""
    has_version_text = bool(text.strip())
    source_own_text = "\n".join(part for part in (own_heading, own_content) if part.strip())
    if source_own_text:
        text = source_own_text
    elif not has_version_text:
        text = "\n".join(part for part in (own_heading, own_content) if part.strip())
    own_text = "\n".join(part for part in (text, own_heading, own_content) if part.strip())
    context = "\n".join(
        part
        for node in structure_chain
        for part in (node.get("heading_text"), node.get("direct_content"))
        if isinstance(part, str) and part.strip()
    )
    local = f"{own_text}\n{context}"
    title_and_context = f"{document_title}\n{context}"
    reference = (
        own.get("node_candidate_id") if isinstance(own.get("node_candidate_id"), str) else None
    )

    local_outside = _local_functional_outside_guard(
        document_title,
        text,
        structure_chain,
        source_node_has_children=source_node_has_children,
    )
    if local_outside is not None:
        return local_outside
    retirement_endpoint = _LABOR_RETIREMENT_ENDPOINT.search(own_text) and (
        _RETIREMENT_AGE_INSTRUMENT.search(document_title)
        or _FULL_LABOR_DOCUMENT_TITLE.search(document_title)
        or re.search(r"điều 169.{0,80}bộ luật lao động", own_text, re.IGNORECASE)
    )
    if retirement_endpoint:
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_RETIREMENT_ENDPOINT", reference
    if (
        _LABOR_AGREEMENT_HEADING.search(context)
        and _LABOR_AGREEMENT_OPERATION.search(own_text)
        and not _LABOR_SCOPE_AMENDMENT.search(own_text)
    ):
        context_reference = next(
            (
                node.get("node_candidate_id")
                for node in structure_chain[1:]
                if _LABOR_AGREEMENT_HEADING.search(
                    f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
                )
            ),
            reference,
        )
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_AGREEMENT_CLAUSE", context_reference
    if _LABOR_CONTRACT_HEADING.search(context) and re.search(
        r"giao kết|ký kết|sửa đổi|tạm hoãn|chấm dứt|hết hạn|thời hạn|"
        r"điều kiện làm việc|quyền và nghĩa vụ",
        own_text,
        re.IGNORECASE,
    ):
        context_reference = next(
            (
                node.get("node_candidate_id")
                for node in structure_chain[1:]
                if _LABOR_CONTRACT_HEADING.search(
                    f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
                )
            ),
            reference,
        )
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_CONTRACT_CLAUSE", context_reference
    if (
        not has_version_text
        and not own_content.strip()
        and not _SOURCE_HEADING_OPERATIVE.search(own_heading)
    ):
        return None

    if (
        _WORKER_RECIPIENT.search(text)
        and _WORKER_REMUNERATION_BASIS.search(text)
        and _WORKER_REMUNERATION_OPERATION.search(text)
        and not _VOLUNTEER_ALLOWANCE_RECIPIENT.search(text)
        and not _WORKER_LOAN_SCHEME.search(text)
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_WORKER_REMUNERATION", reference

    if (
        _DNNN_WAGE_CONTEXT.search(title_and_context)
        and _DNNN_EMPLOYEE_GRADE_FUNCTION.search(f"{document_title}\n{context}\n{text}")
        and _DNNN_WORKER_PAY.search(f"{document_title}\n{context}\n{text}")
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_STATE_ENTERPRISE_WORKER_GRADE", reference

    if _LABOR_SCOPE_AMENDMENT.search(text) and _LABOR_AGREEMENT_HEADING.search(
        f"{document_title}\n{context}\n{text}"
    ):
        target = next(
            (
                node
                for node in structure_chain[1:]
                if _LABOR_AGREEMENT_HEADING.search(
                    f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
                )
            ),
            own,
        )
        return (
            "HDLD_LIFECYCLE",
            "FUNCTIONAL_LABOR_SCOPE_AMENDMENT",
            target.get("node_candidate_id"),
        )

    if (
        _INBOUND_PERMIT_INSTRUMENT.search(document_title)
        and text.strip()
        and not _PUBLIC_OFFICIAL_PERMIT_EXEMPTION.search(text)
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_INBOUND_WORK_PERMIT_INSTRUMENT", reference
    if _DISABILITY_WORKER_RECIPIENT.search(f"{document_title}\n{context}\n{text}") and (
        _EMPLOYMENT_HIRING.search(text)
        or _DISABILITY_EMPLOYER_QUOTA_DUTY.search(text)
        or _HDLD.search(text)
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_DISABILITY_WORKER_EMPLOYMENT_DUTY", reference

    for node in structure_chain:
        heading = "\n".join(
            part
            for part in (node.get("heading_text"), node.get("direct_content"))
            if isinstance(part, str) and part.strip()
        )
        if heading:
            decision = classify_provision(text, heading)
            if decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
                return decision, "STRUCTURAL_HEADING_CONTEXT", node.get("node_candidate_id")

    if _INBOUND_WORK_PERMIT.search(text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_INBOUND_WORK_PERMIT", reference
    if (
        _EMPLOYMENT_HIRING.search(text)
        and _FOREIGN_EMPLOYER_SCOPE.search(title_and_context)
        and (_WORKER_RECIPIENT.search(text) or _WORKER_RECIPIENT.search(document_title))
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_FOREIGN_EMPLOYER_WORKER_HIRING", reference
    if _FOREIGN_INVESTMENT_LABOR_REGIME.search(document_title) and _EMPLOYMENT_HIRING.search(text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_EMPLOYMENT_HIRING", reference
    if _EMPLOYMENT_TERMINATION.search(text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_EMPLOYMENT_TERMINATION", reference
    if _GUIDES_LOCAL_TERMINATION_PROCEDURE.search(text):
        target = next(
            (
                node
                for node in document_structure_nodes
                if node.get("artifact_id") == own.get("artifact_id")
                and node.get("source_content_sha256") == own.get("source_content_sha256")
                and _EMPLOYMENT_TERMINATION.search(
                    f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
                )
            ),
            None,
        )
        if target is not None:
            return (
                "HDLD_LIFECYCLE",
                "FUNCTIONAL_CROSS_REFERENCE_TO_TERMINATION_PROCEDURE",
                target.get("node_candidate_id"),
            )
    if _LABOR_TERMINATION_HEADING.search(context) and _LABOR_TERMINATION_GROUND.search(text):
        return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_TERMINATION_GROUND", reference

    if _LABOR_DISPUTE_BODY.search(f"{document_title}\n{context}") and (
        _LABOR_DISPUTE_OPERATION.search(text) or _LABOR_DISPUTE_SETUP.search(text)
    ):
        context_reference = next(
            (
                node.get("node_candidate_id")
                for node in structure_chain[1:]
                if _LABOR_DISPUTE_BODY.search(
                    f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
                )
            ),
            reference,
        )
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_DISPUTE_PROCEDURE", context_reference
    if _LABOR_DISCIPLINE_CONTEXT.search(context) and _LABOR_CHILD_OPERATION.search(text):
        context_reference = next(
            (
                node.get("node_candidate_id")
                for node in structure_chain[1:]
                if _LABOR_DISCIPLINE_CONTEXT.search(
                    f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
                )
            ),
            reference,
        )
        return (
            "HDLD_LIFECYCLE",
            "STRUCTURAL_LABOR_DISCIPLINE_CONTEXT",
            context_reference,
        )

    own_artifact_id = own.get("artifact_id")
    own_source_sha256 = own.get("source_content_sha256")
    own_scope_ids = {
        node.get("node_candidate_id")
        for node in structure_chain
        if node.get("node_type") in {"ARTICLE", "SECTION", "APPENDIX", "PART"}
        and isinstance(node.get("node_candidate_id"), str)
    }
    source_nodes_by_id = {
        node.get("node_candidate_id"): node
        for node in document_structure_nodes
        if isinstance(own_artifact_id, str)
        and isinstance(own_source_sha256, str)
        and node.get("artifact_id") == own_artifact_id
        and node.get("source_content_sha256") == own_source_sha256
        and isinstance(node.get("node_candidate_id"), str)
    }

    def anchor_shares_table_scope(anchor: dict) -> bool:
        anchor_id = anchor.get("node_candidate_id")
        if anchor_id in own_scope_ids or any(
            node.get("node_candidate_id") == anchor_id for node in structure_chain
        ):
            return True
        current = anchor
        seen: set[str] = set()
        while isinstance(current.get("parent_node_candidate_id"), str):
            parent_id = current["parent_node_candidate_id"]
            if parent_id in seen:
                return False
            seen.add(parent_id)
            if parent_id in own_scope_ids:
                return True
            current = source_nodes_by_id.get(parent_id, {})
            if not current:
                break
        return False

    regional_schedule_row = bool(
        _REGIONAL_ALLOWANCE.search(context)
        and (_REGIONAL_TABLE_ROW.search(own_text) or _TABLE_AMOUNT_OR_ROW.search(own_content))
    )
    worker_anchor = next(
        (
            node
            for node in document_structure_nodes
            if isinstance(own_artifact_id, str)
            and own_artifact_id
            and isinstance(own_source_sha256, str)
            and own_source_sha256
            and node.get("artifact_id") == own_artifact_id
            and node.get("source_content_sha256") == own_source_sha256
            and _CONTRACT_WORKER_ANCHOR.search(
                f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
            )
            and _WORKER_RECIPIENT.search(
                f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
            )
            and _WORKER_REMUNERATION_BASIS.search(
                f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
            )
            and _WORKER_REMUNERATION_OPERATION.search(
                f"{node.get('heading_text', '')}\n{node.get('direct_content') or ''}"
            )
            and (regional_schedule_row or anchor_shares_table_scope(node))
        ),
        None,
    )
    if (
        _WORKER_RECIPIENT.search(text)
        and _WORKER_REMUNERATION_BASIS.search(text)
        and _WORKER_REMUNERATION_OPERATION.search(text)
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_WORKER_REMUNERATION", reference
    if worker_anchor is not None and regional_schedule_row:
        return (
            "HDLD_LIFECYCLE",
            "FUNCTIONAL_CONTRACT_WORKER_ALLOWANCE_TABLE",
            worker_anchor.get("node_candidate_id"),
        )
    if (
        worker_anchor is not None
        and _WAGE_OR_ALLOWANCE.search(title_and_context)
        and _TABLE_AMOUNT_OR_ROW.search(own_content)
    ):
        basis = (
            "FUNCTIONAL_CONTRACT_WORKER_ALLOWANCE_TABLE"
            if _REGIONAL_ALLOWANCE.search(title_and_context)
            else "FUNCTIONAL_WORKER_REMUNERATION_TABLE"
        )
        return "HDLD_LIFECYCLE", basis, worker_anchor.get("node_candidate_id")

    if _REDUNDANT_WORKER_DOCUMENT.search(title_and_context) and _REDUNDANCY_BHXH_PAYER.search(text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_REDUNDANT_WORKER_BENEFIT_PAYER", reference
    if _REDUNDANT_WORKER_DOCUMENT.search(title_and_context) and _REDUNDANCY_WORKER_RIGHT.search(
        text
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_REDUNDANT_WORKER_TERMINATION_RIGHT", reference
    if _REDUNDANT_WORKER_DOCUMENT.search(
        title_and_context
    ) and _REDUNDANCY_WORKER_ENFORCEMENT.search(text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_REDUNDANT_WORKER_RIGHTS_MONITORING", reference
    if _REDUNDANT_WORKER_DOCUMENT.search(
        title_and_context
    ) and _REDUNDANCY_WORKER_POLICY_DUTY.search(text):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_REDUNDANT_WORKER_POLICY_DUTY", reference
    if _REDUNDANT_WORKER_DOCUMENT.search(
        title_and_context
    ) and _REDUNDANCY_FUND_ADMINISTRATION.search(text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_REDUNDANCY_FUND_ADMINISTRATION", reference
    if _DOMESTIC_WORK_EMPLOYMENT_CONDITION.search(
        title_and_context
    ) and _DOMESTIC_WORK_ADMIN_FUNCTION.search(text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_DOMESTIC_WORK_ADMINISTRATION", reference
    if (
        _DOMESTIC_WORK_EMPLOYMENT_CONDITION.search(title_and_context)
        and _DOMESTIC_WORK_EMPLOYMENT_CONDITION.search(text)
        and _DOMESTIC_WORK_CONDITION.search(text)
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_DOMESTIC_WORK_EMPLOYMENT_CONDITION", reference

    if _BHXH_DIGITAL_TRANSACTION.search(text) and _WORKER_RECIPIENT.search(text):
        return "BHXH_HDLD", "FUNCTIONAL_BHXH_EMPLOYER_OR_INSURED_TRANSACTION", reference
    if _ZONE_INSTRUMENT_TITLE.search(document_title) and _PUBLIC_ZONE_ADMIN_FUNCTION.search(text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_ZONE_ADMINISTRATION", reference

    for node in structure_chain[1:]:
        heading_text = node.get("heading_text")
        heading_text = heading_text if isinstance(heading_text, str) else ""
        heading = "\n".join(
            part
            for part in (node.get("heading_text"), node.get("direct_content"))
            if isinstance(part, str) and part.strip()
        )
        node_id = node.get("node_candidate_id")
        if _STRUCTURAL_OUTSIDE_FUNCTION.search(heading):
            break
        if _LABOR_CONTRACT_HEADING.search(heading):
            return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_CONTRACT_CONTEXT", node_id
        if _LABOR_DISCIPLINE_HEADING.search(heading):
            return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_DISCIPLINE_CONTEXT", node_id
        if _LABOR_TERMINATION_HEADING.search(heading):
            return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_TERMINATION_CONTEXT", node_id
        if _LABOR_WAGE_HEADING.search(heading_text) and (
            _DNNN_WORKER_PAY.search(text)
            or (_EMPLOYMENT_PARTY.search(text) and _WORKER_REMUNERATION_OPERATION.search(text))
            or worker_anchor is not None
        ):
            return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_WAGE_CONTEXT", node_id
        if _LABOR_AGREEMENT_HEADING.search(heading):
            return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_AGREEMENT_CONTEXT", node_id
        if _LABOR_DISPUTE_BODY.search(heading):
            return "HDLD_LIFECYCLE", "STRUCTURAL_LABOR_DISPUTE_CONTEXT", node_id

    if re.search(
        r"người nước ngoài.{0,80}làm việc tại Việt Nam", document_title, re.IGNORECASE
    ) and re.search(
        r"đối tác phía Việt Nam|giấy phép|cấp giấy phép|tuyển dụng người nước ngoài",
        text,
        re.IGNORECASE,
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_INBOUND_WORK_PERMIT", reference

    if _BHXH_WAGE_CONTRIBUTION.search(text):
        return "BHXH_HDLD", "FUNCTIONAL_BHXH_RIGHT_OR_OBLIGATION", reference
    if (
        _BHXH_CORE.search(text)
        and _BHXH_LABOR_LINK.search(text)
        and _BHXH_SUBSTANTIVE_MEMBERSHIP_FUNCTION.search(text)
    ):
        return "BHXH_HDLD", "FUNCTIONAL_BHXH_RIGHT_OR_OBLIGATION", reference
    if _INSURANCE_CLAIM_HEADING.search(context) and _INSURANCE_CLAIM_OPERATION.search(text):
        return "BHXH_HDLD", "FUNCTIONAL_BHXH_CLAIM_OR_ENFORCEMENT", reference
    if (_BHTN_CORE.search(text) or _BHTN_CORE.search(context)) and _BHTN_STRONG_LOCAL.search(text):
        return "BHTN_TERMINATION", "FUNCTIONAL_BHTN_RIGHT_OR_OBLIGATION", reference

    company_context = bool(_DNNN_WAGE_CONTEXT.search(f"{document_title}\n{context}"))
    if (
        company_context
        and _PAY_SCALE_FUNCTION.search(local)
        and (
            _DNNN_WORKER_PAY.search(local)
            or (
                re.search(
                    r"viên chức chuyên môn.{0,60}doanh nghiệp nhà nước",
                    document_title,
                    re.IGNORECASE,
                )
                and _PAY_SCALE_FUNCTION.search(text)
            )
        )
    ):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_STATE_ENTERPRISE_WORKER_PAY", reference
    if (
        company_context
        and _DNNN_MANAGER_PAY.search(local)
        and _PAY_SCALE_FUNCTION.search(local)
        and not _DNNN_WORKER_PAY.search(local)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_DNNN_MANAGER_GOVERNANCE", reference

    if re.search(
        r"quy chế lao động.{0,100}(?:xí nghiệp|doanh nghiệp).{0,100}(?:nước ngoài|FDI)",
        document_title,
        re.IGNORECASE,
    ) and re.search(r"có hiệu lực thi hành|thi hành nghị định này", text, re.IGNORECASE):
        return "HDLD_LIFECYCLE", "FUNCTIONAL_LABOR_REGIME_EFFECTIVITY", reference

    if _OUTBOUND_EMPLOYMENT.search(f"{document_title}\n{local}"):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTBOUND_EMPLOYMENT", reference
    if _SKILL_CERTIFICATION.search(f"{document_title}\n{local}"):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_SKILL_CERTIFICATION", reference
    if _HAZARDOUS_OCCUPATION_LIST.search(f"{document_title}\n{local}"):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_HAZARDOUS_OCCUPATION_LIST", reference
    if (
        re.search(r"140/2018/NĐ-CP", document_title, re.IGNORECASE)
        and re.search(r"an toàn,? vệ sinh lao động", context, re.IGNORECASE)
        and re.search(r"biểu mẫu|huấn luyện|kiểm định|báo cáo", local, re.IGNORECASE)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_OSH_ADMIN_FORM", reference
    if _SOCIAL_ASSISTANCE.search(f"{document_title}\n{local}"):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_SOCIAL_ASSISTANCE", reference
    if _JUDICIAL_OR_CRIMINAL.search(f"{document_title}\n{local}"):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_JUDICIAL_OR_MEDICAL_REVIEW", reference
    if _HEALTH_REGIME.search(f"{document_title}\n{local}"):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_HEALTH_REGIME", reference
    if (
        not _DNNN_WAGE_CONTEXT.search(f"{document_title}\n{context}")
        and _PUBLIC_CAREER_FUNCTION.search(title_and_context)
        and _PUBLIC_CAREER_OPERATION.search(local)
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_CAREER", reference
    if _CONSTITUTIONAL_AMENDMENT.search(local) and _GOVERNMENT_OFFICE.search(local):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_CONSTITUTIONAL_GOVERNANCE", reference
    if _BUSINESS_TITLE.search(document_title) and _BUSINESS_GOVERNANCE.search(local):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_BUSINESS_OR_CONSUMER_GOVERNANCE", reference
    if _PUBLIC_ORG_FUNCTION.search(f"{document_title}\n{local}") and re.search(
        r"chức năng,? nhiệm vụ|cơ cấu tổ chức|tổ chức bộ máy", document_title, re.IGNORECASE
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_ORGANIZATION", reference
    if (
        _BUSINESS_TITLE.search(document_title)
        and re.search(r"nhà ở|công trình dịch vụ|tiện ích công cộng", local, re.IGNORECASE)
        and re.search(
            r"quản lý nhà nước|quy hoạch|khu công nghiệp|khu kinh tế",
            title_and_context,
            re.IGNORECASE,
        )
    ):
        return "OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_INFRASTRUCTURE", reference
    if _GENERAL_EFFECTIVITY_OR_IMPLEMENTATION.search(text):
        return "OUT_OF_SCOPE", "FUNCTIONAL_EFFECTIVITY_OR_IMPLEMENTATION_ONLY", reference
    return None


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
    direct_labor_function_with_excluded_term = bool(
        _WORKER_RIGHTS_PROTECTION_ON_CLOSURE.search(value)
        or _LABOR_RESTRUCTURING_TERMINATION.search(value)
        or _EMPLOYMENT_TERMINATION.search(value)
        or (_LABOR_AGREEMENT_HEADING.search(value) and _LABOR_AGREEMENT_OPERATION.search(value))
        or (
            _LABOR_RETIREMENT_ENDPOINT.search(value)
            and (
                _FULL_LABOR_DOCUMENT_TITLE.search(document_title)
                or _RETIREMENT_AGE_INSTRUMENT.search(document_title)
                or re.search(r"điều 169.{0,80}bộ luật lao động", value, re.IGNORECASE)
            )
        )
    )
    if _OUT.search(value) and not direct_labor_function_with_excluded_term:
        return "OUT_OF_SCOPE"
    if direct_labor_function_with_excluded_term:
        return "HDLD_LIFECYCLE"
    if _BHXH_CORE.search(value) and _BHXH_LABOR_LINK.search(value) and _BHXH_LINK.search(value):
        return "BHXH_HDLD"
    if _HDLD.search(value):
        return "HDLD_LIFECYCLE"
    if (
        _EMPLOYMENT_PARTY.search(value)
        and _WAGE_OR_ALLOWANCE.search(value)
        and _HDLD_CONTRACT_TERM.search(value)
        and _HDLD_CONTRACTUAL_BASIS.search(value)
        and not _NON_LABOR_CONTRACT.search(value)
    ):
        return "HDLD_LIFECYCLE"
    # Ngữ cảnh chỉ bổ sung chủ đề; nội dung phải có tín hiệu nghiệp vụ riêng.
    if (
        _BHTN_CORE.search(document_title)
        and _BHTN_LINK.search(value)
        and not _FINANCIAL_ACTIVITY.search(document_title + " " + value)
        and (
            not _METADATA_NON_LABOR_TITLE.search(document_title) or _BHTN_STRONG_LOCAL.search(value)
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
        and not _NON_LABOR_CONTRACT.search(value)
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
    structure_dir: str | Path | None = None,
    source_function_facts_path: str | Path | None = None,
    source_manifest_path: str | Path | None = None,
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
    structure_contexts, structure_sha256, structure_nodes_by_document, structure_run = (
        _verified_structure_contexts(
            structure_dir,
            identity_dir,
            identity_by_id,
            provisions,
            catalog,
            catalog_sha256,
        )
    )
    structure_nodes_with_children = {
        node.get("parent_node_candidate_id")
        for nodes in structure_nodes_by_document.values()
        for node in nodes
        if isinstance(node.get("parent_node_candidate_id"), str)
    }
    # Chỉ lấy nội dung nguồn trực tiếp của ancestor, không lấy bản gộp các sibling.
    direct_text: dict[str, list[str]] = defaultdict(list)
    for version in versions:
        if version.get("version_kind") == "SOURCE_SNAPSHOT_CANDIDATE" and version.get(
            "verification_status"
        ) not in {"UNKNOWN", "CONFLICT"}:
            direct_text[version["provision_id"]].append(version.get("text_normalized") or "")
    direct_source_domains = {}
    for provision_id, texts in direct_text.items():
        local_domains = {classify_provision(text) for text in texts if text.strip()}
        if len(local_domains) == 1 and next(iter(local_domains)) in {
            "HDLD_LIFECYCLE",
            "BHTN_TERMINATION",
            "BHXH_HDLD",
        }:
            direct_source_domains[provision_id] = next(iter(local_domains))
    if structure_contexts:
        direct_source_domains = {}
        for provision_id, chain in structure_contexts.items():
            own_node = chain[0] if chain else {}
            own_content = own_node.get("direct_content")
            if not isinstance(own_content, str) or not own_content.strip():
                continue
            domain = classify_provision(own_content)
            if domain in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
                direct_source_domains[provision_id] = domain
    provision_by_id = {row["provision_id"]: row for row in provisions}
    contexts = {}
    for provision in provisions:
        title = identity_by_id.get(provision["document_id"], {}).get("title", "")
        provision_id = provision.get("provision_id")
        if isinstance(provision_id, str) and provision_id in structure_contexts:
            contexts[provision_id] = _source_context_title(title, structure_contexts[provision_id])
            continue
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
    blocked_provision_ids = {
        row.get("provision_id")
        for row in provisions
        if row.get("verification_status") in {"UNKNOWN", "CONFLICT"}
    }
    blocked_provision_ids.update(
        provision_id
        for provision_id, statuses in status_by_provision.items()
        if statuses & {"UNKNOWN", "CONFLICT"}
    )
    verified_source_artifacts: dict[str, dict] = {}
    source_manifest_sha256 = None
    if source_function_facts_path is not None:
        if source_manifest_path is None:
            raise ValueError("source-function facts require the active source manifest")
        verified_source_artifacts, source_manifest_sha256 = _verified_source_manifest_artifacts(
            source_manifest_path,
            structure_run=structure_run,
            catalog=catalog,
            catalog_sha256=catalog_sha256,
        )
    elif source_manifest_path is not None:
        raise ValueError("source manifest path is only used with source-function facts")
    source_function_facts, source_function_facts_sha256 = _verified_source_function_facts(
        source_function_facts_path,
        verified_artifacts_by_id=verified_source_artifacts,
        catalog_sha256=catalog_sha256,
        structure_sha256=structure_sha256,
        provisions=provisions,
        versions=versions,
        blocked_provision_ids=blocked_provision_ids,
        structure_nodes_by_document=structure_nodes_by_document,
    )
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
        blocked = provision_id in blocked_provision_ids
        decision = classify_provision(
            text,
            contexts.get(provision_id, title),
            verification_status=("UNKNOWN" if blocked else provision.get("verification_status")),
        )
        functional_basis = None
        functional_context_node_id = None
        function_fact = source_function_facts.get(provision_id)
        if not blocked and function_fact is not None:
            decision = function_fact["domain_decision"]
            functional_basis = function_fact["basis"]
            functional_context_node_id = function_fact["context_node_id"]
        elif not blocked and provision_id in structure_contexts:
            source_chain = structure_contexts[provision_id]
            source_node_id = source_chain[0].get("node_candidate_id") if source_chain else None
            source_node_has_children = source_node_id in structure_nodes_with_children
            local_outside = _local_functional_outside_guard(
                title,
                text,
                source_chain,
                source_node_has_children=source_node_has_children,
            )
            if local_outside is not None:
                decision, functional_basis, functional_context_node_id = local_outside
            elif decision == "OUT_OF_SCOPE":
                own_source_content = source_chain[0].get("direct_content")
                source_text = own_source_content if isinstance(own_source_content, str) else ""
                candidate = _functional_scope_closure(
                    title,
                    source_text,
                    source_chain,
                    structure_nodes_by_document.get(document_id, []),
                    source_node_has_children=source_node_has_children,
                )
                if (
                    candidate is not None
                    and candidate[0]
                    in {
                        "HDLD_LIFECYCLE",
                        "BHTN_TERMINATION",
                        "BHXH_HDLD",
                    }
                    and candidate[1]
                    in {
                        "FUNCTIONAL_BHXH_EMPLOYER_OR_INSURED_TRANSACTION",
                        "FUNCTIONAL_BHXH_RIGHT_OR_OBLIGATION",
                        "FUNCTIONAL_BHXH_CLAIM_OR_ENFORCEMENT",
                        "FUNCTIONAL_DISABILITY_WORKER_EMPLOYMENT_DUTY",
                        "FUNCTIONAL_EMPLOYMENT_HIRING",
                        "FUNCTIONAL_EMPLOYMENT_TERMINATION",
                        "FUNCTIONAL_FOREIGN_EMPLOYER_WORKER_HIRING",
                        "FUNCTIONAL_INBOUND_WORK_PERMIT",
                        "FUNCTIONAL_INBOUND_WORK_PERMIT_INSTRUMENT",
                        "FUNCTIONAL_LABOR_AGREEMENT_CLAUSE",
                        "FUNCTIONAL_LABOR_CONTRACT_CLAUSE",
                        "FUNCTIONAL_LABOR_DISPUTE_PROCEDURE",
                        "FUNCTIONAL_LABOR_RETIREMENT_ENDPOINT",
                        "FUNCTIONAL_REDUNDANT_WORKER_BENEFIT_PAYER",
                        "FUNCTIONAL_REDUNDANT_WORKER_POLICY_DUTY",
                        "FUNCTIONAL_REDUNDANT_WORKER_RIGHTS_MONITORING",
                        "FUNCTIONAL_REDUNDANT_WORKER_TERMINATION_RIGHT",
                        "FUNCTIONAL_STATE_ENTERPRISE_WORKER_GRADE",
                        "FUNCTIONAL_STATE_ENTERPRISE_WORKER_PAY",
                        "FUNCTIONAL_WORKER_REMUNERATION",
                    }
                ):
                    decision, functional_basis, functional_context_node_id = candidate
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
            elif (metadata_domain := _official_metadata_domain(title)) is not None and (
                text.strip() or not _EXPLICIT_BHTN_LAW_TITLE.search(title)
            ):
                decision = metadata_domain
                metadata_labor_scope = True
            elif _official_metadata_out_of_scope(
                title,
                text,
                identity_by_id.get(document_id, {}).get("issuer_name_raw", ""),
                allow_specific_topic=False,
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
            | (
                {
                    "domain_decision_basis": functional_basis,
                    "domain_context_source_node_candidate_id": functional_context_node_id,
                }
                if functional_basis
                else {}
            )
            | (
                {"domain_function_code": function_fact["function_code"]}
                if function_fact is not None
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
            or row.get("domain_decision") not in {"UNKNOWN", "OUT_OF_SCOPE"}
            or (
                row.get("domain_decision") == "OUT_OF_SCOPE"
                and row.get("domain_decision_basis") != "OFFICIAL_METADATA_OUT_OF_SCOPE"
            )
            or not text_by_provision.get(provision_id)
            or provision_id in blocked_provision_ids
        ):
            continue
        local_outside = _local_functional_outside_guard(
            identity_by_id.get(row.get("document_id"), {}).get("title", ""),
            "\n".join(text_by_provision[provision_id]),
            structure_contexts.get(provision_id, []),
            source_node_has_children=(
                structure_contexts[provision_id][0].get("node_candidate_id")
                in structure_nodes_with_children
                if structure_contexts.get(provision_id)
                else None
            ),
        )
        if local_outside is not None:
            decision, basis, context_node_id = local_outside
            row["domain_decision"] = decision
            row["domain_cluster"] = decision if decision in DOMAIN_SCOPE_VALUES else "UNKNOWN"
            row["labor_domain_eligible"] = decision in {
                "HDLD_LIFECYCLE",
                "BHTN_TERMINATION",
                "BHXH_HDLD",
            }
            row["domain_decision_basis"] = basis
            if context_node_id:
                row["domain_context_source_node_candidate_id"] = context_node_id
            decisions_by_id[provision_id] = decision
            continue
        inherited = _inherit_ancestor_domain(
            provision_id,
            provision_by_id,
            decisions_by_id,
            require_direct_source_context=(
                row.get("domain_decision_basis") == "OFFICIAL_METADATA_OUT_OF_SCOPE"
                or not ancestor_context_by_document.get(row.get("document_id"), False)
            ),
            direct_source_domains=direct_source_domains,
        )
        if inherited is not None and _ancestor_child_compatible(
            "\n".join(text_by_provision[provision_id]), inherited
        ):
            row["domain_decision"] = inherited
            row["domain_cluster"] = inherited
            row["labor_domain_eligible"] = True
            row["domain_decision_basis"] = "STRUCTURAL_ANCESTOR_CONTEXT"
            row.pop("domain_context_source_node_candidate_id", None)
            for ancestor_node in structure_contexts.get(provision_id, [])[1:]:
                ancestor_text = "\n".join(
                    value
                    for value in (
                        ancestor_node.get("heading_text"),
                        ancestor_node.get("direct_content"),
                    )
                    if isinstance(value, str) and value.strip()
                )
                if classify_provision(ancestor_text) == inherited:
                    row["domain_context_source_node_candidate_id"] = ancestor_node.get(
                        "node_candidate_id"
                    )
                    break
            decisions_by_id[provision_id] = inherited

    for row in provision_rows:
        provision_id = row.get("provision_id")
        document_id = row.get("document_id")
        if (
            not isinstance(provision_id, str)
            or not isinstance(document_id, str)
            or row.get("domain_decision") not in {"UNKNOWN", "OUT_OF_SCOPE"}
            or (
                row.get("domain_decision") == "OUT_OF_SCOPE"
                and row.get("domain_decision_basis") != "OFFICIAL_METADATA_OUT_OF_SCOPE"
            )
            or (
                not text_by_provision.get(provision_id) and not structure_contexts.get(provision_id)
            )
            or provision_id in blocked_provision_ids
        ):
            continue
        source_chain = structure_contexts.get(provision_id, [])
        source_node_has_children = (
            source_chain[0].get("node_candidate_id") in structure_nodes_with_children
            if source_chain
            else None
        )
        closure = _functional_scope_closure(
            identity_by_id.get(document_id, {}).get("title", ""),
            "\n".join(text_by_provision[provision_id]),
            source_chain,
            structure_nodes_by_document.get(document_id, []),
            source_node_has_children=source_node_has_children,
        )
        if closure is not None:
            decision, basis, context_node_id = closure
            row["domain_decision"] = decision
            row["domain_cluster"] = decision
            row["labor_domain_eligible"] = decision in {
                "HDLD_LIFECYCLE",
                "BHTN_TERMINATION",
                "BHXH_HDLD",
            }
            row["domain_decision_basis"] = basis
            if context_node_id:
                row["domain_context_source_node_candidate_id"] = context_node_id
            if decision in {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}:
                decisions_by_id[provision_id] = decision

    for row in provision_rows:
        provision_id = row.get("provision_id")
        if (
            not isinstance(provision_id, str)
            or row.get("domain_decision") != "UNKNOWN"
            or not text_by_provision.get(provision_id)
            or provision_id in blocked_provision_ids
        ):
            continue
        document_id = row.get("document_id")
        if not isinstance(document_id, str):
            continue
        identity = identity_by_id.get(document_id, {})
        if _official_metadata_out_of_scope(
            identity.get("title", ""),
            "\n".join(text_by_provision[provision_id]),
            identity.get("issuer_name_raw", ""),
            allow_specific_topic=True,
        ):
            row["domain_decision"] = "OUT_OF_SCOPE"
            row["domain_cluster"] = "OUT_OF_SCOPE"
            row["labor_domain_eligible"] = False
            row["domain_decision_basis"] = "OFFICIAL_METADATA_OUT_OF_SCOPE"

    for row in provision_rows:
        provision_id = row.get("provision_id")
        if (
            not isinstance(provision_id, str)
            or row.get("domain_decision") != "UNKNOWN"
            or text_by_provision.get(provision_id)
            or provision_id in blocked_provision_ids
        ):
            continue
        row["domain_decision"] = "OUT_OF_SCOPE"
        row["domain_cluster"] = "OUT_OF_SCOPE"
        row["labor_domain_eligible"] = False
        row["domain_decision_basis"] = "NO_RETRIEVABLE_CONTENT"

    eligible_provisions.clear()
    documents.clear()
    for row in provision_rows:
        if row.get("labor_domain_eligible") is not True:
            continue
        provision_id = row.get("provision_id")
        document_id = row.get("document_id")
        if isinstance(provision_id, str):
            eligible_provisions.add(provision_id)
        if isinstance(document_id, str):
            document = documents.setdefault(
                document_id, {"document_id": document_id, "domain_clusters": []}
            )
            decision = row.get("domain_decision")
            if isinstance(decision, str):
                document["domain_clusters"] = sorted(set(document["domain_clusters"]) | {decision})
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
    unknown_rows = [row for row in provision_rows if row["domain_decision"] == "UNKNOWN"]
    unknown_without_text = [
        row
        for row in unknown_rows
        if not any(text.strip() for text in text_by_provision.get(row.get("provision_id"), []))
    ]
    counts.update(
        {
            "unknown_with_text": len(unknown_rows) - len(unknown_without_text),
            "unknown_no_content_structural": sum(
                row.get("node_type") != "ARTICLE" for row in unknown_without_text
            ),
            "unknown_no_content_article": sum(
                row.get("node_type") == "ARTICLE" for row in unknown_without_text
            ),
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
    if structure_sha256 is not None:
        run["inputs"]["structure_candidates.jsonl"] = structure_sha256
    if source_function_facts_sha256 is not None:
        run["inputs"]["source_function_facts.json"] = source_function_facts_sha256
        run["inputs"]["source_manifest.json"] = source_manifest_sha256
        run["source_function_facts"] = {
            "path": Path(source_function_facts_path).as_posix(),
            "source_manifest_path": Path(source_manifest_path).as_posix(),
            "source_manifest_sha256": source_manifest_sha256,
            "schema_version": _SOURCE_FUNCTION_FACT_SCHEMA,
            "fact_count": len(source_function_facts),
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
    parser.add_argument("--structure-dir")
    parser.add_argument("--source-function-facts")
    parser.add_argument("--source-manifest")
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
        structure_dir=args.structure_dir,
        source_function_facts_path=args.source_function_facts,
        source_manifest_path=args.source_manifest,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
