# Vietnamese Labor-Law RAG

Kho mã TLCN về hỏi đáp pháp luật lao động Việt Nam. Lexi phục vụ tra cứu văn bản, hỏi đáp kèm căn cứ và hiển thị nguồn trích dẫn. Phạm vi nghiên cứu gồm vòng đời hợp đồng lao động, bảo hiểm thất nghiệp và bảo hiểm xã hội gắn với quan hệ lao động.

| Việc cần làm | Điểm vào |
| --- | --- |
| Chạy Lexi | [Notebook GPU và backend](notebooks/serving/) · [Frontend](frontend/) · [Trang quản trị](admin_dashboard/) |
| Chuẩn bị dữ liệu, train, eval và kiểm thử | [Quy trình corpus v2 r9](notebooks/) |
| Đối chiếu bảng trong báo cáo | [Nguồn kết quả, scorer và đầu vào từ Drive](result/) |
| Tra trạng thái hiện tại | [CURRENT_STATE](docs/ai/CURRENT_STATE.md) |
| Tìm artifact | [Vị trí index, checkpoint, kết quả và receipt](artifacts/) |
| Xem thiết kế nghiên cứu | [Đề cương](docs/proposal/Research_Proposal.md) · [Tài liệu tham khảo](docs/references/papers/) |

## Cài đặt và kiểm tra

```bash
uv sync --extra dev --extra acquisition --extra web
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
```

Các test train và dense dùng thêm PyTorch bản CPU, `sentence-transformers` và các phụ thuộc được ghi trong [cấu hình CI](.github/workflows/python-app.yml). Sau khi cài các gói đó, chạy `uv run --no-sync pytest -q`.

Mã pipeline nằm trong [`src/labor_law_rag/`](src/labor_law_rag/), CLI ở [danh mục `scripts/`](scripts/README.md) và tham số ở [danh mục cấu hình](configs/README.md). Tra corpus, đầu vào và phiên bản theo [manifest dữ liệu lưu trên Drive](https://drive.google.com/drive/folders/1O-xBE7P01phETWpSSZPq1wce_fp26CfV) cùng receipt của lượt chạy.

Kiến trúc đời đầu, cấu hình trước r9 và mã thử nghiệm cũ có trong [gói lưu tài liệu và mã](https://drive.google.com/file/d/1qhUIZbrGUuf935dwIRnqjt-5UvMcwhay/view). Các notebook Lexi đời trước, hướng dẫn dựng v49/v51 và log smoke train có trong [gói lưu notebook và quy trình](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view).

Các bản nháp, kế hoạch và tài liệu lịch sử đã dọn khỏi workspace nằm trong [kho tài liệu lịch sử](https://drive.google.com/drive/folders/1haC-ZORpdF-BiXF8_Xg2UUhhIhzKbkfq). [Manifest](https://drive.google.com/file/d/18rbIVo6nLFMsZbOftY1C5Ef9_bSBh4wO/view) ghi đường dẫn gốc và checksum của từng tệp.

[Kho trạng thái trợ lý và dữ liệu expand của worktree cũ](https://drive.google.com/file/d/1pYeDkN8vPbeQBzBFGGI6lnHNMfXawXRa/view) giữ bản sao theo đường dẫn ban đầu.
