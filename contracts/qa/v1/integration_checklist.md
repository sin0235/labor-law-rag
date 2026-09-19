# Checklist tích hợp sau fixture độc lập

- [x] Sửa shape/type validation và test hồi quy cho dữ liệu JSON sai kiểu.
- [x] Thêm bounded relation, sau valid_to, sau closure; sửa fixture status/relevance.
- [x] Evaluator đối chiếu reference/candidate/input lỗi và trả exit code lỗi khi không khớp.
- [ ] Owner temporal quyết định chứng nhận relation open-ended; hiện tiếp tục từ chối do trạng thái interval upstream chưa đáp ứng profile v1.

- [ ] Owner retrieval xác nhận envelope trả về `retrieved_units`, thứ tự và bảo toàn metadata/`snapshot_cutoff`; không áp dụng mặc định về rank/score.
- [ ] Owner upstream xác nhận chính xác allow-list trạng thái version/action/relation và bằng chứng cho `support_links` với direction/loại cạnh. Hiện logical unit không mang cạnh này.
- [ ] Owner temporal xác nhận `[valid_from,valid_to)`, quy tắc open end và `closure_verified_through` với dữ liệu thật; giữ fail closed khi khác biệt.
- [ ] Trong `generation/`, truyền **chỉ** `consumer_input` (request, units, links) đến generator; tạo response năm trường và kiểm tra trước khi phát ra. Stub trong `examples/` chỉ chứng minh giao diện.
- [ ] Trong `evaluation/`, đọc `expected` riêng; chạy structural verdict và semantic labels do người rà soát cho benchmark thật. Không dùng fixture synthetic làm gold pháp lý.
- [ ] Trong `api/`, kiểm input/snapshot và serialize đúng năm trường response khi endpoint QA được triển khai. Không chuyển candidate/expected qua API.
- [ ] Chạy test consumer thật tại từng package trước khi đánh dấu tích hợp. Hiện ba package mới có `__init__.py`; không đánh dấu đã tích hợp.

Các quyết định chưa xác nhận giữ `qa.v1` ở DRAFT. Nếu mapping upstream cần đổi field/status hoặc chiều cạnh, sửa contract/fixture và tăng phiên bản khi thay đổi không tương thích.
