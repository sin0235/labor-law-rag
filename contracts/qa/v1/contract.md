# QA contract `qa.v1` (DRAFT)

Đây là giao diện dữ liệu cho câu hỏi **quy định áp dụng tại một ngày**. Fixture hoàn toàn mô phỏng; PASS của validator không xác nhận sự đúng đắn của pháp luật hay ngữ nghĩa. `qa_response` có đúng năm trường cấp cao nhất:

| Trường | Kiểu | Quy tắc |
| --- | --- | --- |
| `answer` | `string \| null` | Với `ANSWERED` là chuỗi không rỗng, mỗi claim được dẫn bằng marker; với status khác là `null`. |
| `evidence` | `array<object>` | Mỗi phần tử có `evidence_id`, `unit_id`, `unit_type`, `source_entity_id`, `excerpt`, `verification_status`, `normative_retrieval_eligible`, `provenance`, `temporal`. |
| `citations` | `array<object>` | Mỗi phần tử có `citation_id`, `marker`, `evidence_ids`, `label`, `source_locator`, `official_source_url`. |
| `evidence_path` | `array<object>` | Mỗi path có `claim_id`, `claim_text`, `steps`, `citation_ids`; step có `order`, `role`, `evidence_id`. |
| `status` | enum | `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `TEMPORAL_UNCERTAIN`, `CONFLICTING_EVIDENCE`, `OUT_OF_SCOPE`. |

Request/fixture chứa `question`, `legal_as_of`, `snapshot_cutoff`; không thêm vào response. Fixture có `contract_version`, `case_id`, `description`, `request`, `retrieved_units`, `support_links`, `expected`, và tùy chọn `candidate_response`. `expected.qa_response` là reference; `expected.qa_response_verifier` là verdict của reference. Input sai dùng `expected.input_validation` và không có QA response. `expected.semantic_assertions` là các kiểm tra fixture viết tay, tách khỏi verdict cấu trúc.

## Bất biến được mã hóa

- Input phải có ngày ISO chính xác hoặc `legal_as_of=null`, snapshot thống nhất, ID unit riêng biệt, link chỉ nối unit có thật. `AMENDS` nối action đến provision; `REFERENCES`/`DETAILS_OR_GUIDES` nối relation đến provision. `support_links` là phần mở rộng giả lập, chưa phải trường của logical unit upstream.
- Evidence phải tham chiếu unit đầu vào. Các trường metadata sao chép đúng unit, kể cả provenance và temporal; `excerpt` là chuỗi con khác rỗng của `text_raw`. Validator không được tin metadata response tự khai.
- Với `ANSWERED`, có answer/evidence/citation/path; mọi evidence và citation được path dùng. Mỗi path có provision, thứ tự step từ 1, role đúng unit type, các step liền nhau có cạnh support link. Mỗi citation chỉ gộp evidence cùng `(artifact_id, source_locator, official_source_url)`; marker có duy nhất một chỗ trong answer và nằm ngay sau claim. Mỗi claim_text xuất hiện đúng một lần. Sau khi bỏ claim và marker, không được còn câu không có path. Đây là kiểm tra hình thức bảo thủ, không phải phân đoạn câu tổng quát.
- Evidence cho `ANSWERED` phải `normative_retrieval_eligible=true`, trạng thái nguồn thuộc allow-list trong `validate.py`, có artifact và locator, ngày hỏi không vượt snapshot. Provision/relation dùng `[valid_from,valid_to)` với bound đã xác minh; `valid_to=null` chỉ khi `OPEN_ENDED_VERIFIED`, và tôn trọng `closure_verified_through` nếu có. Action có `legal_interval=null`, `effective_date_bound_state=KNOWN`, `effective_date <= legal_as_of`.
- Với status khác, `answer=null`, `citations=[]`, `evidence_path=[]`; evidence được giữ để chẩn đoán; `OUT_OF_SCOPE` dùng `evidence=[]`. Không suy ra `normative_gold_eligible=true`.

Validator không quyết định câu hỏi có nằm trong scope, các unit có thật sự mâu thuẫn, một claim có được nội dung nguồn hỗ trợ, hoặc status từ chối có đúng về mặt ngữ nghĩa. Việc đó cần bộ phân loại/verifier và dữ liệu được người rà soát. `check_semantics` hiện chỉ chạy chuỗi `contains`/`not_contains` do fixture định nghĩa và chỉ là phép thử hồi quy có giới hạn.

## Mã lỗi ổn định

### Hình dạng và trường bổ sung

- Response, evidence, citation, path, step, request và support link dùng đúng bộ trường đã liệt kê; không nhận trường bổ sung. `legal_as_of` và citation `official_source_url` bắt buộc hiện diện dù giá trị là null.
- ID/loại/trạng thái/excerpt/label là chuỗi không rỗng. Eligibility là boolean; order là integer, không nhận boolean hoặc float. Ngày phải đúng ISO.
- Unit đầu vào cho phép metadata upstream bổ sung. Provenance/temporal/interval giữ trường mở rộng và phải được sao chép nguyên vào evidence. Provenance cho phép thiếu/null artifact/locator để chẩn đoán; các trường chuỗi đã biết phải là string hoặc null. Metadata như `source_span` là JSON opaque, không được diễn giải thành chứng cứ mới.
- Temporal bắt buộc có `legal_interval`. Interval provision/relation là object đủ `valid_from`, `valid_to`, `start_bound_state`, `end_bound_state`, `verification_status`: ngày có thể null, bound/status là chuỗi không rỗng. Action giữ thêm `event_date`, `effective_date`, `effective_date_bound_state`; interval null được chấp nhận. Giá trị chưa ánh xạ được giữ để chẩn đoán nhưng không hỗ trợ ANSWERED.
- Fixture chỉ có envelope đã liệt kê và tùy chọn candidate. Expected của input sai chỉ có `input_validation`, không có response/candidate. Expected input đúng phải có reference/verdict và assertion không rỗng; candidate có structural verdict và `candidate_semantic_verdict` riêng. `scenario` tùy chọn là object chú thích do người soạn, không truyền vào consumer.
- Assertion có đúng `kind`, `text`: `contains`/`not_contains` kiểm cụm từ; `status` kiểm nhãn trả lời, không kiểm chứng ngữ nghĩa pháp lý. Cách diễn đạt khác được chấp nhận nếu vẫn đáp ứng các assertion, không yêu cầu khớp nguyên văn answer.
- Shape được kiểm tra trước tham chiếu. `FIXTURE_SHAPE` báo lỗi envelope/expected/assertion. Loader từ chối thư mục rỗng hoặc ID trùng và sao chép input để consumer không sửa oracle.

### Interval theo loại unit

Provision dùng allow-list interval đã ghi trong mapping. Relation bounded dùng `VERIFIED` hoặc `VERIFIED_ACTION_BACKED_RELATION`, đúng giá trị upstream giữ trong interval. Relation open-ended vẫn bị từ chối vì chưa đáp ứng chứng nhận `OPEN_ENDED_VERIFIED` của profile v1. Không tự đổi trạng thái trong adapter; owner cần thống nhất trước FROZEN.

### Danh mục

| Mã | Điều kiện |
| --- | --- |
| `INPUT_SHAPE` | Thiếu/sai trường input, ID trùng, link không hợp lệ. |
| `SNAPSHOT_MISMATCH` | Unit và request khác cutoff. |
| `RESPONSE_SHAPE` | Response không đúng năm trường hoặc kiểu cơ bản sai. |
| `STATUS_SHAPE` | Null/mảng không đúng trạng thái. |
| `REFERENCE_MISMATCH` | Evidence ID/unit ID/claim ID trùng hoặc tham chiếu unit sai. |
| `EVIDENCE_METADATA_MISMATCH` | Metadata evidence khác unit gốc. |
| `EXCERPT_MISMATCH` | Excerpt không nằm trong `text_raw`. |
| `SOURCE_MISMATCH` | Thiếu nguồn, nguồn không đủ trạng thái/eligibility, citation bịa/gộp nguồn. |
| `TEMPORAL_MISMATCH` | Unit dùng để trả lời không bao phủ ngày hỏi. |
| `CITATION_MISMATCH` | Marker, label, evidence IDs hoặc path citation sai. |
| `PATH_MISMATCH` | Thiếu/sai step, role, provision hoặc coverage evidence. |
| `SUPPORT_LINK_MISMATCH` | Path nhiều step không có cạnh minh thị tương ứng. |
| `UNSUPPORTED_CLAIM` | Claim không xuất hiện đúng một lần hoặc answer có phần chưa gắn path. |

Lỗi input được trả trước khi kiểm response. Các lỗi response được gom theo thứ tự kiểm tra trong `validate.py`, không lặp mã. `FIXTURE_EXPECTATION_MISMATCH` và `FIXTURE_REFERENCE_INVALID` chỉ dành cho kiểm tra file fixture.

## Quy tắc status dành cho consumer

Theo `QA_CONTRACT_FIXTURES.md` mục 3: ngoài scope → `OUT_OF_SCOPE`; thiếu ngày/ngày sau snapshot → `TEMPORAL_UNCERTAIN`; thiếu ứng viên có nội dung và nguồn → `INSUFFICIENT_EVIDENCE`; mâu thuẫn chưa giải quyết giữa đường đủ điều kiện → `CONFLICTING_EVIDENCE`; có đường đủ cho toàn bộ câu trả lời → `ANSWERED`; không có đường vì khoảng chưa biết/ngoài khoảng → `TEMPORAL_UNCERTAIN`; còn lại → `INSUFFICIENT_EVIDENCE`. Đây là chính sách thiết kế; validator chỉ kiểm tra phần có thể suy ra từ input và response. Các fixture ghi status mong đợi do người soạn, không dùng nó làm luật chứng minh cho dữ liệu thực.
