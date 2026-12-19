# Quy tắc review thủ công double-review

Tài liệu này là quy tắc vận hành cho `reviewer_A.csv` và `reviewer_B.csv` của
packet `expand` ngày `2026-09-04`. Khi người dùng có yêu cầu mới cụ thể, yêu
cầu đó được ưu tiên, nhưng không được tự ý nới các điều kiện provenance hoặc
fail-closed.

## Điều chỉnh QC từ 01/10/2026

Áp dụng [chính sách QC có giới hạn](QC_BOUNDED_REVIEW_POLICY.md) theo chỉ đạo mới
của Trần Phúc Toàn. Điều chỉnh này thay câu yêu cầu tự động review 100% stratum
trong `REVIEW_PROTOCOL.md` của packet đã khóa. Phải đọc và ghi revision chính
sách trong ledger; không sửa packet cũ để thay lịch sử provenance.

Finding QC được gom theo nguyên nhân đã tái hiện, khoanh ảnh hưởng ở producer
và consumer, sửa tại owner rồi kiểm tra có giới hạn. Một lỗi mới không tự giao
toàn bộ stratum hoặc giao lại record đã có receipt hợp lệ. Thiếu timestamp
đơn thuần được xử lý như thiếu metadata; không bịa thời điểm hoặc chạy lại
source review để tạo timestamp. Trần công việc không miễn điều kiện căn cứ,
fail-closed, double review hoặc reconciliation.

Phân luồng trước khi giao record theo
[Mục 3.4 của đề cương tại thời điểm chốt quy trình](https://github.com/sin0235/labor-law-rag/blob/9fb8cf97bd4aad77672af85336ff57a0dbc612e2/docs/proposal/Research_Proposal.md#34-tầng-dữ-liệu-và-normative-closure).
chỉ review bắt buộc ca có phụ thuộc cần thiết tới danh mục sử dụng hoặc mẫu QC
có mục tiêu. Dữ liệu đã có căn cứ loại trừ/gap không phụ thuộc giữ audit hoặc
deferred, không giao lại chỉ để làm sạch master. Tiêu chí này không cho phép
xóa raw, đổi nhãn chưa biết hoặc sửa cột input của worksheet đã khóa.

## Phạm vi và nguồn bắt buộc

- Chỉ dùng namespace `expand`, đặc biệt là
  `data/interim/expand/double_review/2026-09-04/` và raw artifact dưới
  `data/raw/**/2026-09-04/`.
- Đọc file chính thức hiện tại, không review từ dòng người dùng paste nếu file
  live có thể đọc được.
- Trước khi review, đọc `REVIEW_PROTOCOL.md` trong packet hiện hành và kiểm tra
  code hiện tại. Các điểm liên quan trực tiếp gồm:
  `src/labor_law_rag/temporal/manual_double_review.py`,
  `src/labor_law_rag/temporal/pre_review.py`,
  `src/labor_law_rag/temporal/base_rule_review.py` và
  `src/labor_law_rag/cross_document/adjudication.py`.
- Không dùng `tmp/**`, `.history/**`, namespace `baseline`, bản recheck cũ,
  memory hoặc tri thức từ `tokensave` làm bằng chứng.

## Ranh giới được phép sửa

Trong worksheet review, chỉ điền hoặc sửa các cột review sau:

`reviewer_name`, `identity_check`, `artifact_checksum_check`,
`locator_and_span_check`, `temporal_scope_check`, `independent_decision`,
`independent_basis`, `additional_official_source_urls`, `reviewed_at`.

Không sửa các cột đầu vào trước `reviewer_name`, đặc biệt là `case_checksum`,
`artifact_sha256`, `storage_path`, locator, span, `allowed_decisions` và các
trường eligibility. Không tự sửa record khác hoặc dòng malformed nếu người dùng
chưa yêu cầu.

- `reviewer_name` phải là tên người thực tế đã hoàn tất worksheet; reviewer A và
  B phải là hai người độc lập với tên khác nhau, không ghi tên model, agent hay
  công cụ. Provenance của bước tất định chưa có người xác nhận dùng
  `Trần Phúc Toàn` theo quy tắc repository.
- `reviewed_at` phải là thời điểm thực tế hoàn tất dòng đó, chuẩn ISO 8601 UTC,
  ví dụ `2026-09-21T05:14:59Z`.
- `additional_official_source_urls` chỉ chứa URL nguồn chính thức đã thực sự
  dùng ngoài artifact chính. Nếu có nhiều URL, ngăn cách bằng `; `; mỗi mục phải
  là một URL riêng, không ghép bằng `|` hoặc ghi thành JSON. Nếu chỉ dùng artifact
  chính thì để trống.

## Thứ tự kiểm tra cho từng dòng

1. Mở `storage_path` trong file live. Tính SHA-256 và so với
   `artifact_sha256`. Đồng thời kiểm tra `official_source_url` là URL chính
   thức hợp lệ.
2. Xác minh identity bằng số hiệu, cơ quan ban hành và ngày ban hành. Chỉ chọn
   target candidate khi nguồn trực tiếp phân biệt được identity.
3. Kiểm tra `artifact_locator` và `source_span_text`. Nếu span trống, phải đọc
   toàn bộ vùng nguồn liên quan; không được suy rằng quan hệ không tồn tại chỉ
   vì upstream thiếu span.
4. Điền bốn cột check trước khi điền decision:
   `PASS`, `FAIL`, `INSUFFICIENT` hoặc `NOT_APPLICABLE`.
5. Chọn đúng một `independent_decision` trong `allowed_decisions`, ghi basis
   ngắn gọn có evidence và timestamp.

## Quy tắc temporal và fail-closed

- Code hiện tại chỉ audit temporal riêng cho `_END_BOUND_TYPES`:
  `BOUNDARY_END_BOUND` và `DOMAIN_SCOPE_END_BOUND`.
- `BASE_RULE_AUDIT`, `EFFECTIVITY_CANDIDATE`, và
  `DOMAIN_TRANSITION` loại `ADD` không phải end-bound trong protocol hiện tại,
  nên `temporal_scope_check` là `NOT_APPLICABLE`. Ngày hiệu lực được xác nhận
  bằng source span và decision, không biến check này thành `PASS`.
- `FAIL` hoặc `INSUFFICIENT` phải fail-closed và chuyển đối soát chung. Điều đó
  không tự động buộc `independent_decision` thành `KEEP_UNKNOWN`: nếu vùng nguồn
  rộng đã đủ cho một phân loại độc lập thì vẫn ghi decision có căn cứ, nhưng
  không được coi là normative promotion. Nếu vẫn thiếu căn cứ để phân loại thì
  chọn `KEEP_UNKNOWN` khi decision đó nằm trong allowed list.

## Base-rule audit và effectivity candidate

Với `BASE_RULE_AUDIT` có `legal_object_type=EFFECTIVITY_CANDIDATE`:

- Chọn `VERIFIED` khi source trực tiếp xác nhận ngày hiệu lực và không có xung
  đột identity hoặc ngày giữa các nguồn chính thức.
- Chọn `NEEDS_SOURCE` khi thiếu direct source span hoặc chỉ suy ngày từ metadata
  mà chưa có căn cứ theo protocol.
- Chọn `CONFLICT` khi các nguồn chính thức mâu thuẫn về identity hoặc ngày hiệu
  lực.
- Chọn `REJECTED` chỉ khi code/protocol xác định candidate sai subject scope hoặc
  sai loại effectivity, không dùng chỉ vì span nằm trong Điều khác.

Ví dụ record `review_order=2`: artifact có SHA khớp, metadata ghi hiệu lực
`2015-06-06`, `html_elements[31]` chứa source span xác nhận cùng ngày và không có
counter-evidence. Kết quả đúng là `PASS`, `PASS`, `PASS`,
`NOT_APPLICABLE`, decision `VERIFIED`; không cần additional official URL.

## Kiểm tra trước khi kết thúc

- Parse lại CSV và kiểm tra số cột, số dòng, decision có trong
  `allowed_decisions`.
- Kiểm tra `case_checksum` của dòng vừa review không đổi.
- Tính lại SHA-256 raw artifact và kiểm tra locator/span bằng code hiện tại.
- Parse `reviewed_at` như ISO 8601 UTC.
- Kiểm tra các dòng khác không bị thay đổi ngoài phạm vi người dùng yêu cầu.
