# Áp dụng metadata chính thức cho eligibility thông thường

- Ngày: 2026-10-01
- Trạng thái: đã triển khai trong revision `official_metadata_2026-10-01`.
- Phạm vi: namespace `expand`, snapshot truy vấn `2026-09-04`, C1.

## Quyết định

Metadata trạng thái chính thức có thể hỗ trợ eligibility thông thường khi version và
assertion cùng vượt qua kiểm tra identity, checksum, thời điểm truy vấn, scope tài liệu
và source role. Assertion gắn với đúng document; trạng thái “Còn hiệu lực” có thể cho
`TRUE`, còn “Hết hiệu lực toàn bộ” có thể cho `FALSE`. Metadata cấp document “Hết hiệu
lực một phần” không xác định hiệu lực của từng provision; từng version vẫn theo interval
đã xác minh hoặc giữ `UNKNOWN` khi thiếu căn cứ.

Thiếu `ApplicabilityPolicy` không chặn một truy vấn ordinary không cần transition hay
case-fact predicate. Policy vẫn cần cho quyết định chuyển tiếp hoặc điều kiện phụ thuộc
facts. Xung đột interval, identity, checksum, thời điểm hoặc nguồn chỉ chặn các version
bị ảnh hưởng; không mở rộng thành veto cho mọi reconstruction path hay source role.

`source_updated_at` lấy từ metadata `updatedDate` được diễn giải như mốc revision dựa
trên field nguồn. Đây là suy luận về revision, không phải `valid_from`, `valid_to` hay
ngày hiệu lực pháp lý. `observed_at`
ghi thời điểm hệ thống thu thập assertion; quan sát sau snapshot không tự chứng minh
trạng thái đã tồn tại tại snapshot. Eligibility chỉ dùng metadata khi các binding và
điều kiện thời gian của assertion đều đạt.

Metadata không tạo ngày kết thúc, open-ended interval, Action coverage certificate,
manual review hay normative certificate. Trạng thái `UNKNOWN`/`CONFLICT` vẫn được giữ.
Bundle C1 mới là content index; việc replay không nâng snapshot lên normative-certified.

## Bằng chứng và tác động

Revision reconstruction `48d23916-6aab-40f3-90e4-f44888d08ea7` giữ parity source-content
110,702/110,702. Logical revision `302cd17f-7ed2-4c3c-abcb-6e320026c8a1` có 26,814
units; semantic endpoint comparison ảnh hưởng 0 relation. Ordered retrieval projection
khớp hoàn toàn với closure revision nên C1 tái sử dụng dense vectors hiện có; bundle mới
có 26,823 vectors và SHA của `embeddings.npy` giống bundle closure.

Smoke ordinary trên 26,814 units không có policy cho kết quả: 6,591
`TRUE|ELIGIBLE_OFFICIAL_METADATA`, 3,397 `TRUE|ELIGIBLE_ORDINARY`, 387
`FALSE|OFFICIAL_METADATA_NOT_IN_FORCE`, 11,588 `FALSE|OUTSIDE_EFFECTIVITY`; không có
`MISSING_APPLICABILITY_POLICY`. Trong 9,539 reviewed-window candidates, 6,591 status
“Còn hiệu lực” được ràng buộc metadata; 2,526 status “Hết hiệu lực một phần” vẫn UNKNOWN
(2,052 chưa xác định được hiệu lực provision từ trạng thái một phần, 474 bị chặn cục bộ); 387 status “Hết hiệu lực toàn bộ”
được đánh giá FALSE. Mười status “Không còn phù hợp” và 25 “Ngưng hiệu lực” vẫn UNKNOWN.

Toàn bộ 11,975 version mang status “Hết hiệu lực toàn bộ” là FALSE: 387 nhờ assertion
metadata đã kiểm tra và 11,588 nhờ interval bounded. Cả 13 version của `88/2018/NĐ-CP`
đều có status assertion “Hết hiệu lực toàn bộ” và trả
`FALSE|OFFICIAL_METADATA_NOT_IN_FORCE`. Có 15 version status “Còn hiệu lực” còn UNKNOWN
do interval start conflict; 1,987 consolidated-text rows không bị phân loại nhầm thành
normative documents. 61 legacy source-content proof absence tiếp tục được giữ riêng.

Receipt và hashes đầy đủ nằm trong [applicability smoke](../../tmp/official_metadata_fix_2026-10-01/applicability_smoke.json);
run, index và protected-SHA proof nằm trong [rebuild report](../../tmp/official_metadata_fix_2026-10-01/rebuild_report.json).
Diagnostic [C1 pipeline](../../tmp/official_metadata_fix_2026-10-01/c1_pipeline_smoke.json)
trước lần sửa guard cuối chạy 195.5 giây, tạo 3 channels × 100,
fused 100 và reranked 100; mask khi đó có 9,966 eligible, thiếu 22 candidate CHL mà
smoke cuối đã xác minh. Đây là diagnostic retrieval, không phải bằng chứng generation,
evidence-set hay normative readiness. Bản kiểm tra sau sửa: 913 pytest pass, Ruff và
format pass; protected SHA không đổi.
