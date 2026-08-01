# Bộ tài liệu tham khảo Legal RAG

Tài liệu phục vụ đề tài **Nghiên cứu và xây dựng hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG nhận biết cấu trúc, liên văn bản và hiệu lực thời gian**.

## Cấu trúc

```text
papers/
├── pdf/                  # Bản PDF nguồn
├── markdown/             # Bản trích xuất tiếng Anh và chuyển ngữ tiếng Việt
├── manifest.csv          # Inventory PDF, nguồn, dung lượng và SHA-256
└── danh_muc_nghien_cuu_RAG_phap_luat_lao_dong_VN.xlsx
```

## Trạng thái

- 17 file PDF hiện có.
- Mục 02 dùng chung PDF với mục 01 nên không nhân đôi file.
- Mục 03, **A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts**, đã tải thủ công và xác minh theo DOI `10.1080/08839514.2026.2626097`.
- Mục 18, **Vietnamese Legal Question Answering: An Experimental Study / ViBidLQA**, chưa có PDF.
- Mục 19 là tài liệu bổ sung **LegalRAG: A Hybrid RAG System for Multilingual Legal Information Retrieval**.

`manifest.csv` là inventory hiện hành. Bảng XLSX được giữ làm danh mục tham khảo gốc.

Bản Markdown được tạo tự động hoặc chuyển ngữ để hỗ trợ đọc và tìm kiếm. Khi trích dẫn, phải đối chiếu PDF nguồn vì bố cục nhiều cột, bảng, hình và công thức có thể không được chuyển đổi hoàn hảo.

Cập nhật: 02/08/2026.
