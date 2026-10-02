# Fixture QA độc lập `qa.v1`

Chạy từ root repository, chỉ cần Python và pytest cho test. Fixture dùng văn bản/ID mô phỏng, không là nguồn pháp luật hoặc benchmark gold.

```powershell
python contracts/qa/v1/validate.py --fixtures contracts/qa/v1/fixtures
python contracts/qa/v1/examples/consumer_demo.py --all
python -m pytest tests/qa_contract -q -p no:cacheprovider
python -m ruff check contracts/qa/v1 tests/qa_contract
python -m ruff format --check contracts/qa/v1 tests/qa_contract
```

`build_fixtures.py` tạo lại 28 file JSON có thứ tự ổn định. `loader.consumer_input(case)` chỉ đưa `request`, `retrieved_units`, `support_links` cho generation; oracle trong `expected` chỉ dành cho evaluation. `validate_input` xử lý input lỗi, `validate_response` kiểm cấu trúc, tham chiếu, nguồn và thời gian, `check_semantics` chạy assertion chuỗi do từng fixture viết tay. PASS của hai bước sau không là xác nhận pháp lý.

| Case | Mục đích | Reference / input | Candidate / lỗi cô lập | Assertion |
| --- | --- | --- | --- | --- |
| `action_without_rule` | Action đứng một mình không chứng minh nội dung quy tắc. | INSUFFICIENT_EVIDENCE / PASS | — | status: INSUFFICIENT_EVIDENCE |
| `after_closure` | Ngày hỏi sau chứng nhận mở khoảng nhưng trước snapshot. | TEMPORAL_UNCERTAIN / PASS | FAIL: TEMPORAL_MISMATCH; assertion FAIL | status: TEMPORAL_UNCERTAIN |
| `after_interval` | Ngày hỏi sau valid_to nhưng trước snapshot. | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `after_snapshot` | Ngày hỏi sau snapshot. | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `bad_citation` | Candidate bịa locator. | ANSWERED / PASS | FAIL: SOURCE_MISMATCH; assertion PASS | contains: 10 ngày |
| `conflicting_units` | Hai quy tắc giả lập cùng thời gian trái nhau. | CONFLICTING_EVIDENCE / PASS | — | status: CONFLICTING_EVIDENCE |
| `cross_source_citation` | Candidate gộp hai artifact vào citation. | ANSWERED / PASS | FAIL: SOURCE_MISMATCH; assertion PASS | contains: 10 ngày |
| `diagnostic_evidence` | Evidence bị loại vẫn được giữ để chẩn đoán. | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `direct_answer` | Một quy tắc có nguồn và khoảng đã xác minh. | ANSWERED / PASS | — | contains: 10 ngày |
| `future_action` | Candidate dùng action chưa hiệu lực. | ANSWERED / PASS | FAIL: TEMPORAL_MISMATCH; assertion PASS | contains: 10 ngày |
| `metadata_tampering` | Candidate sửa eligibility của evidence. | ANSWERED / PASS | FAIL: EVIDENCE_METADATA_MISMATCH; assertion PASS | contains: 10 ngày |
| `missing_date` | Thiếu ngày hỏi áp dụng. | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `missing_provenance` | Text có nhưng thiếu artifact và locator. | INSUFFICIENT_EVIDENCE / PASS | FAIL: SOURCE_MISMATCH; assertion FAIL | status: INSUFFICIENT_EVIDENCE |
| `mixed_candidates` | Một đường hợp lệ và unit UNKNOWN không liên quan. | ANSWERED / PASS | — | contains: 10 ngày |
| `multiple_claims` | Hai mệnh đề có hai đường và hai nguồn riêng. | ANSWERED / PASS | — | contains: 10 ngày; contains: 5 ngày |
| `no_results` | Retrieval không trả unit. | INSUFFICIENT_EVIDENCE / PASS | — | status: INSUFFICIENT_EVIDENCE |
| `open_ended_verified` | Open end có chứng nhận đến snapshot. | ANSWERED / PASS | — | contains: 10 ngày |
| `out_of_scope` | Câu hỏi ngoài ba cụm của README. | OUT_OF_SCOPE / PASS | — | status: OUT_OF_SCOPE |
| `outside_interval` | Ngày hỏi trước valid_from. | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `relation_guidance` | Relation bounded giữ trạng thái interval đúng upstream. | ANSWERED / PASS | — | contains: 10 ngày; contains: hướng dẫn |
| `snapshot_mismatch` | Unit và request khác cutoff. | INPUT FAIL: SNAPSHOT_MISMATCH | — | input validation |
| `start_boundary` | Ngày hỏi đúng valid_from được nhận. | ANSWERED / PASS | — | contains: 10 ngày |
| `two_step_amendment` | Action nối tới version bằng cạnh giả lập minh thị. | ANSWERED / PASS | — | contains: 10 ngày; contains: sau sửa đổi |
| `unknown_end_bound` | End bound chưa biết. | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `unsupported_claim` | Candidate thêm mệnh đề không có path. | ANSWERED / PASS | FAIL: UNSUPPORTED_CLAIM; assertion PASS | contains: 10 ngày |
| `unsupported_semantics` | Path hợp hình dạng nhưng sai con số. | ANSWERED / PASS | PASS: structural; assertion FAIL | contains: 10 ngày; not_contains: 20 ngày |
| `valid_to_exclusive` | Ngày hỏi đúng valid_to bị loại theo [from,to). | TEMPORAL_UNCERTAIN / PASS | — | status: TEMPORAL_UNCERTAIN |
| `wrong_support_link` | Candidate dùng cạnh action sang sai version. | ANSWERED / PASS | FAIL: SUPPORT_LINK_MISMATCH; assertion PASS | contains: 10 ngày |

Demo bốn vai trò: generation tạo response trực tiếp từ input của `direct_answer` (stub, không nhận expected); citation render nguồn sau khi verifier PASS; verifier chạy `validate_response`; evaluation đối chiếu status, structural verdict và assertion của fixture. `unsupported_semantics` cố ý cho structural PASS nhưng fixture assertion FAIL để thể hiện ranh giới của validator.

Trạng thái hiện tại: **DRAFT**, xem `integration_checklist.md` trước khi nối dữ liệu thật. Relation bounded đã khớp shape upstream; relation open-ended vẫn từ chối chờ owner thống nhất chứng nhận.

Evaluator đối chiếu status, structural verdict/error codes và assertion verdict theo đúng đối tượng reference/candidate. Candidate FAIL đúng kỳ vọng là một kiểm thử đạt. Input lỗi được kiểm tra thật. CLI chỉ exit 0 khi mọi đối chiếu, kể cả output generation, đều đạt. Assertion `status` chỉ kiểm nhãn; assertion chuỗi không phải verifier ngữ nghĩa tổng quát. Chú thích scenario do người soạn hỗ trợ rà soát scope/relevance, không được dùng như kết quả suy luận của validator.

Kiểm tra ngày 2026-09-17: Python 3.13.0; 28/28 fixture hợp lệ; demo --all đạt 28 case; 41 test đạt; Ruff check và format --check đều PASS. Ruff 0.16.8 được cài riêng vào thư mục tạm, không đổi dependency hay workflow chung. Trên máy review, pytest cần chạy ngoài sandbox do quyền truy cập thư mục tạm Windows. Thử thêm 830 biến thể sai kiểu trên fixture trực tiếp không gây exception; đây là kiểm tra bổ sung, không bảo đảm bao phủ mọi JSON có thể có.
