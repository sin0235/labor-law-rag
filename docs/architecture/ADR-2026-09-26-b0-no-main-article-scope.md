# ADR-2026-09-26: Loại văn bản không có ARTICLE chính khỏi universe so sánh

## Trạng thái

Đã chấp nhận ngày 26/09/2026 theo quyết định tường minh của Trần Phúc Toàn.

## Bối cảnh

Snapshot `expand/2026-09-04` có 908 provision versions dạng Khoản/Điểm trong 54 văn bản không có ARTICLE chính: 51 văn bản không có ARTICLE node và 3 văn bản chỉ có ARTICLE node dưới `APPENDIX`. Các nguồn này không thể ánh xạ vào Điều-version mà không tự dựng cấu trúc không có trong nguồn. Trong đó có 399 POINT và 509 CLAUSE.

Plan ban đầu chỉ cho phép loại container không phải Điều và hậu duệ phụ lục; vì vậy các provision này bị ghi nhầm `OUTSIDE_ARTICLE_SCOPE` và không làm quality gate thất bại. Đổi classification sang blocker đã phát hiện chính xác 908 trường hợp.

## Quyết định

- Với snapshot này, mọi source version thuộc văn bản không có ARTICLE chính được ghi `OUTSIDE_ARTICLE_SCOPE`, reason `DOCUMENT_HAS_NO_MAIN_ARTICLE_STRUCTURE`, trong coverage ledger B0.
- Các source version đó bị loại khỏi comparison universe chính của cả B0, C1 và P1. Bộ logical units C1/P1 vẫn được giữ để truy xuất và kiểm toán; benchmark metrics chính phải áp dụng chung exclusion từ ledger.
- Không dựng ARTICLE giả hoặc gán nội dung theo cross-reference.
- Khoản/Điểm không có ARTICLE ancestor trong một văn bản có ARTICLE chính vẫn là blocker; hậu duệ `APPENDIX` tiếp tục là ngoài phạm vi.
- Các exclusion được lưu theo từng source version cùng `document_id`, `structure_path` và provenance trong `source_coverage.jsonl`/`coverage_report.json`.

## Hệ quả

54 văn bản trong đợt rà soát ban đầu tạo 908 blocker (399 POINT, 509 CLAUSE). Đối chiếu toàn bộ active coverage cho thấy 1.043 source versions mang reason `DOCUMENT_HAS_NO_MAIN_ARTICLE_STRUCTURE` trước lần sửa cuối; các version này trải trên 62 identity `document_id` và 61 số hiệu văn bản, nên con số 54 là tập văn bản gây blocker chứ không phải tổng identity ID trong coverage. Review cuối phát hiện thêm 22 source versions từ ba văn bản chỉ có ARTICLE dưới `APPENDIX` trước đó bị map nhầm; coverage cuối ghi 1.065 version theo reason trên và thêm 66 version với reason `APPENDIX_DESCENDANT`.

B0 cuối có 24.312 source versions mapped, 2.426 ngoài phạm vi, 0 blocker, 5.276 Điều-version và 6.509 windows. Trong đó 2.975 source versions vẫn có trạng thái thời gian chưa xác định; chúng không chặn B0 và phải được xử lý riêng ở C1/P1. Index cũ dùng windows SHA `864984...` không được dùng cho corpus mới.
