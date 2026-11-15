# Gói bàn giao: kết quả dense-only và rerank, tập 143

Dùng `dense_pre_post_143.json` cho bảng 143 câu; `summary.json` giữ cả ba panel, metric và paired comparisons. Danh sách query ID cùng câu bị loại ở cổng temporal nằm trong JSON.

## Định nghĩa cần giữ

- `dense_only` là thứ hạng thô từ `dense_top`, trước temporal filter và fusion; đây là phép chấm riêng, không phải một pha rerank.
- `pre_rerank` và `post_rerank` là hai danh sách retrieval của từng hệ thống. Chỉ so trong cùng hệ thống và cùng panel.
- Metric là cấp Điều. Ngày đăng Q&A được dùng làm proxy thời gian cho panel publication; có một ngày tạm dùng theo dữ liệu replay và một câu bị loại tại cổng eligibility.
- Đây là retrieval/evidence metrics, không đo chất lượng câu trả lời sinh.

## Trạng thái và giới hạn

Receipt các lượt đầu vào đều FINISHED, 0 failed; scorer tái chạy khớp chính xác `multi_v13.json`. Scorer vẫn tự ghi `PRELIMINARY_UNFROZEN_SCORER`; gói này đóng băng artifact để viết báo cáo, chưa xác nhận phê duyệt scorer/kết quả cuối.

Cohort publication có 143 query nhưng chỉ 9 split families; panel A chứa câu DEVELOPMENT_EXPOSED và được chọn qua cổng C1. Không diễn giải các giới hạn này thành test độc lập. Xem `summary.json` và `source_manifest.json` trước khi trích số.
