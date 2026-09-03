# Bộ Markdown song ngữ cho nghiên cứu Legal RAG

## Thành phần

- `EN/`: 26 file Markdown tiếng Anh, trích xuất toàn văn theo hướng bảo toàn nội dung từ PDF.
- `VI/`: 26 file Markdown tiếng Việt, chuyển ngữ học thuật có cấu trúc.
- `ALL_PAPERS_EN.md`: một file tổng hợp toàn bộ bản tiếng Anh.
- `ALL_PAPERS_VI.md`: một file tổng hợp toàn bộ bản tiếng Việt.
- `conversion_manifest.csv`: ánh xạ file, số trang, số từ xấp xỉ và SHA-256.

## Quy mô

- Số tài liệu: 26
- Tổng số trang nguồn: 509
- Bản tiếng Anh: khoảng 261,554 từ
- Bản tiếng Việt: khoảng 36,475 từ

## Lưu ý chất lượng

Bản tiếng Anh được trích xuất tự động từ PDF. Bố cục hai cột, công thức, bảng phức tạp và hình có thể không chuyển hoàn hảo; cần đối chiếu PDF khi trích dẫn. Bản tiếng Việt ưu tiên nội dung phục vụ đọc nghiên cứu và xây dựng RAG, không phải bản dịch pháp lý từng câu.

File số 19 là tài liệu bổ sung `LegalRAG: A Hybrid RAG System for Multilingual Legal Information Retrieval`.
