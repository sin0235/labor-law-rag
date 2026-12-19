# Vietnamese Labor-Law RAG

Kho mã TLCN về hỏi đáp pháp luật lao động Việt Nam. Lexi phục vụ tra cứu văn bản, hỏi đáp kèm căn cứ và hiển thị nguồn trích dẫn. Phạm vi nghiên cứu gồm vòng đời hợp đồng lao động, bảo hiểm thất nghiệp và bảo hiểm xã hội gắn với quan hệ lao động.

| Việc cần làm | Điểm vào |
| --- | --- |
| Chạy Lexi | [Notebook GPU và backend](web/lexi/) · [Frontend](frontend/) · [Trang quản trị](admin_dashboard/) |
| Chuẩn bị dữ liệu, train, eval và kiểm thử | [Quy trình corpus v2 r9](notebooks/) |
| Đối chiếu bảng trong báo cáo | [Nguồn kết quả, scorer và đầu vào từ Drive](docs/final/) |
| Tìm artifact | [Vị trí index, checkpoint, kết quả và receipt](artifacts/) |
| Xem thiết kế nghiên cứu | [Đề cương](docs/proposal/Research_Proposal.md) · [Tài liệu tham khảo](docs/references/papers/) |

## Cài đặt và kiểm tra

```bash
uv sync --extra dev --extra acquisition --extra web
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
```

Các test train và dense dùng thêm PyTorch bản CPU, `sentence-transformers` và các phụ thuộc được ghi trong [cấu hình CI](.github/workflows/python-app.yml). Sau khi cài các gói đó, chạy `uv run --no-sync pytest -q`.

Mã pipeline nằm trong [`src/labor_law_rag/`](src/labor_law_rag/), CLI ở [`scripts/`](scripts/) và tham số ở [`configs/`](configs/). Tra corpus, đầu vào và phiên bản theo [manifest `expand`](data/manifests/expand/) cùng receipt của lượt chạy.

Kiến trúc đời đầu, cấu hình trước r9 và mã thử nghiệm cũ có trong [gói lưu tài liệu và mã](https://drive.google.com/file/d/1qhUIZbrGUuf935dwIRnqjt-5UvMcwhay/view). Các notebook Lexi đời trước, hướng dẫn dựng v49/v51 và log smoke train có trong [gói lưu notebook và quy trình](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view).
