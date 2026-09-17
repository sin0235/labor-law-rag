# QA contract changelog

## qa.v1 — DRAFT

### Review 2026-09-17

- Siết required/type và bảo vệ validator trước dữ liệu sai kiểu; kiểm envelope/assertion và loader rỗng/ID trùng.
- Tách interval relation bounded theo upstream; giữ relation open-ended fail closed chờ owner.
- Sửa fixture nguồn UNKNOWN/relevance/đường amendment; thêm 3 case, tổng 28.
- Evaluation kiểm đủ expected riêng của reference/candidate/input lỗi, bao gồm output generation và semantic verdict.
- Bổ sung test hồi quy và danh mục case; kết quả nghiệm thu hiện hành nằm trong README.

- Định nghĩa response đúng năm trường, request một ngày, nguồn/citation/path và status.
- Thêm 25 fixture mô phỏng, validator offline, semantic assertions giới hạn và bốn ví dụ consumer.
- Chưa FROZEN: allow-list status upstream, support-link adapter, và tương thích dữ liệu retrieval thực còn cần owner xác nhận theo `integration_checklist.md`.
