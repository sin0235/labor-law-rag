# Hướng dẫn điền nhãn double-review

## Bốn cột check

Các cột `identity_check`, `artifact_checksum_check`, `locator_and_span_check` và `temporal_scope_check` nhận một giá trị viết hoa: `PASS`, `FAIL`, `INSUFFICIENT` hoặc `NOT_APPLICABLE`.

| Cột | `PASS` | `FAIL` | `INSUFFICIENT` | `NOT_APPLICABLE` |
|---|---|---|---|---|
| `identity_check` | Số hiệu, cơ quan ban hành và ngày ban hành khớp nguồn chính thức. Nếu có nhiều target, nguồn xác định được target cần chọn. | Nguồn chỉ ra khác số hiệu, cơ quan hoặc ngày; hoặc có mâu thuẫn rõ về văn bản. | Thiếu thông tin hoặc nhiều văn bản vẫn có thể khớp nên chưa thể chọn identity. | Chỉ dùng khi identity thật sự không áp dụng; trường hợp thường gặp vẫn phải kiểm tra. |
| `artifact_checksum_check` | SHA-256 của file tại `storage_path` khớp `artifact_sha256` và URL nguồn hợp lệ. | Hash lệch, file không đọc được hoặc URL không phải nguồn chính thức hợp lệ. | Chưa thể kiểm tra vì thiếu dữ liệu cần thiết, nhưng chưa chứng minh được hash lệch. | Chỉ khi artifact không áp dụng theo protocol; đa số case có artifact nên cần kiểm tra. |
| `locator_and_span_check` | Locator trỏ đúng vùng của artifact và span khớp nội dung tại đó. | Locator sai/không tồn tại hoặc nội dung nguồn mâu thuẫn với span. | Span trống, thiếu đặc hiệu hoặc chưa thể xác định chắc chắn. Đọc rộng vùng liên quan trước khi quyết định. | Chỉ khi locator/span không áp dụng cho loại case theo protocol. |
| `temporal_scope_check` | Với end-bound, nguồn trực tiếp xác nhận ngày và phạm vi provision; counter-evidence không mâu thuẫn. | Nguồn hoặc counter-evidence trực tiếp bác bỏ ngày/phạm vi đang xét. | Thiếu hoặc mơ hồ về ngày, phạm vi hay counter-evidence. Không suy `OPEN_ENDED` từ thiếu dữ liệu. | Case không phải kiểm tra end-bound. Theo packet này, `BASE_RULE_AUDIT`, `EFFECTIVITY_CANDIDATE` và `DOMAIN_TRANSITION` loại `ADD` dùng `NOT_APPLICABLE` ở cột này. |

`NOT_APPLICABLE` chỉ nói check đó không áp dụng. Nó không xác nhận sự kiện hoặc ngày. Ví dụ, `EFFECTIVITY_CANDIDATE` có thể có `temporal_scope_check = NOT_APPLICABLE` nhưng vẫn có `independent_decision = NEEDS_SOURCE` vì chưa xác minh được ngày hiệu lực.

## Chọn `independent_decision`

Chọn **đúng một nhãn nguyên văn trong `allowed_decisions` của chính dòng đó**. Danh sách dưới đây là các nhãn trong packet `expand` hiện hành; không tự thêm nhãn và không dùng danh sách này cho packet khác nếu chưa kiểm tra.

| `case_type` | Nhãn và cách dùng |
|---|---|
| `BASE_RULE_AUDIT` | `VERIFIED`: nguồn chính thức đủ xác nhận phân loại được audit. `REJECTED`: có căn cứ cho thấy candidate sai loại hoặc sai phạm vi. `NEEDS_SOURCE`: thiếu căn cứ trực tiếp để phân loại. `CONFLICT`: nguồn chính thức mâu thuẫn về identity/ngày. Với `EFFECTIVITY_CANDIDATE`, chỉ chọn `VERIFIED` khi nguồn xác nhận trực tiếp ngày hiệu lực và không có xung đột. |
| `PROVISION_TARGET` | `EXACT_UNIQUE`: tham chiếu nguồn xác định duy nhất provision. `EXACT_ANCHOR_MATCH`: anchor trong nguồn khớp trực tiếp với target. `REVIEWED_OUT`: có căn cứ loại case khỏi scope. `KEEP_UNKNOWN`: chưa đủ căn cứ xác định target. |
| `ADJUDICATION_SOURCE_GAP`, `ADJUDICATION_CONFLICT` | `ACQUIRE_DIRECT_OFFICIAL_EVIDENCE`: cần thu thập bằng chứng chính thức trực tiếp để giải quyết. `REVIEWED_OUT`: có căn cứ cho thấy case không thuộc phạm vi cần xử lý. |
| `TRANSITION_CHAIN`, `TRANSITION_PROMOTION` | `VERIFIED`: nguồn xác nhận transition/chain. `REVIEWED_OUT`: bằng chứng cho thấy candidate không thuộc chain cần xử lý. `KEEP_UNKNOWN`: chain hoặc promotion chưa đủ căn cứ. |
| `DOMAIN_TRANSITION` | `IN_SCOPE_TARGET_PROVISION_SOURCE`: target provision và source path đã được xác nhận thuộc domain. `OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED`: đã review và có căn cứ target ngoài scope. `KEEP_UNKNOWN`: chưa xác định được source path hoặc scope. |
| `DOMAIN_SCOPE_END_BOUND` | `VERIFIED_END_BOUND`: nguồn trực tiếp xác nhận end-bound và phạm vi. `REVIEWED_NO_DIRECT_END_BOUND_FOUND`: đã kiểm tra vùng nguồn liên quan nhưng không tìm được căn cứ trực tiếp; giữ trạng thái chưa biết. |
| `RELATION_TEMPORAL` | `VERIFIED_INTERVAL_OR_ACTION`: nguồn xác nhận interval hoặc action. `REVIEWED_NO_DIRECT_INTERVAL_FOUND`: đã rà nguồn nhưng không tìm thấy căn cứ trực tiếp về interval. `PARSER_OR_BINDING_BUG`: căn cứ có trong nguồn nhưng parser hoặc binding làm mất/gắn sai căn cứ. |
| `DOMAIN_RELATION_SOURCE` | `VERIFIED_DIRECT_OFFICIAL_SOURCE`: nguồn chính thức trực tiếp xác nhận quan hệ. `REVIEWED_OUT`: có căn cứ loại case khỏi phạm vi. `REVIEWED_NO_DIRECT_SOURCE_FOUND`: đã rà nguồn liên quan nhưng không tìm được nguồn trực tiếp xác nhận. |
