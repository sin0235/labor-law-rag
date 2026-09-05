# Cách điền `pilot_review_annotated.csv`

Đây là worksheet dẫn xuất có thêm `review_instruction`; file canonical `pilot_review.csv` được giữ nguyên theo hash trong `adjudication/run.json`.

## 1. Cột cần điền

| Cột | Điền gì |
|---|---|
| `decision` | Kết luận cho dòng đó. Chọn một trong 4 giá trị bên dưới. |
| `legal_basis` | Căn cứ để kết luận: số hiệu văn bản, Điều/Khoản/Điểm hoặc locator nguồn. |
| `reviewer` | Tên người trực tiếp review. |
| `decided_at` | Thời điểm review, ví dụ `2026-09-05T14:30:00+07:00`. Để sau điền hàng loạt cũng được|
| `notes` | Giải thích ngắn nếu dòng đó khó, thiếu nguồn hoặc có mâu thuẫn. |
| `review_instruction` | Đã điền sẵn theo từng dòng; đọc để biết cần kiểm tra gì, không cần sửa. |

Các cột còn lại giữ nguyên, không sửa hoặc xóa. Manh động kao vả mỏ

## 2. Cách điền cột quyết định

| Giá trị | Hướng dẫn làm gì | Chọn khi nào? |
|---|---|---|
| `VERIFIED` | Điền `VERIFIED`; ghi văn bản, Điều/Khoản/Điểm và locator vào `legal_basis`. | Nguồn chính thức xác nhận nội dung, số hiệu, văn bản đích và vị trí pháp lý. |
| `REJECTED` | Điền `REJECTED`; ghi ngắn lý do loại vào `legal_basis` hoặc `notes`. | Dòng đó là false positive, không phải hành vi sửa đổi/bãi bỏ/bổ sung thật hoặc mốc hiệu lực không đúng. |
| `CONFLICT` | Điền `CONFLICT`; ghi rõ hai thông tin đang mâu thuẫn vào `legal_basis` hoặc `notes`. | Không xác định được đúng văn bản/đích hoặc các nguồn cho kết quả khác nhau. |
| `NEEDS_SOURCE` | Điền `NEEDS_SOURCE`; ghi rõ nguồn còn thiếu cần tìm trong `notes`. | Có khả năng đúng nhưng chưa đủ nguồn để kết luận. |

Để trống kao cắt quánh à

## 3. Cách review một dòng

1. Đọc cột `review_instruction`, sau đó xem `asserting_number`, `asserting_title`, `action_type` và `source_span_text`.
2. Mở `asserting_url` hoặc `target_urls` để kiểm tra văn bản chính thức.
3. Đối chiếu số hiệu, nội dung trích dẫn và Điều/Khoản/Điểm.
4. Chọn `decision`.
5. Ghi căn cứ vào `legal_basis`.
6. Ghi tên người review và thời điểm review.
7. Nếu chưa chắc, chọn `NEEDS_SOURCE` hoặc `CONFLICT`, không đoán.

Ưu tiên xử lý `P0`, rồi mới tới `P2`.
