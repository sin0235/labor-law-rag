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

- 26 file PDF hiện có; 9 file mới được bổ sung từ `sources.tsv` ngày 03/09/2026.
- Toàn bộ các file PDF và Markdown được chuẩn hóa đặt tên theo định dạng `{STT:02d}_{Tên_tài_liệu_rút_gọn}` đồng bộ với `manifest.csv`.
- Mục 02 dùng chung PDF với mục 01 nên không nhân đôi file.
- Mục 03, **A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts**, đã tải thủ công và xác minh theo DOI `10.1080/08839514.2026.2626097`.
- Mục 18, **Vietnamese Legal Question Answering: An Experimental Study / ViBidLQA**, chưa có PDF.
- Mục 19 là tài liệu bổ sung **LegalRAG: A Hybrid RAG System for Multilingual Legal Information Retrieval**.
- Các mục `P0_01`, `CORE_06`, `CORE_12`, `CORE_43` và `CORE_45` trong `sources.tsv` trùng nội dung với PDF đã có nên không nhân đôi file.
- Mục `P1_04` đã xác minh được metadata và DOI nhưng chưa lưu PDF vì endpoint IEEE trả HTTP 418 khi tải tự động.

`manifest.csv` là inventory hiện hành. Bảng XLSX được giữ làm danh mục tham khảo gốc.

Bản Markdown được tạo tự động hoặc chuyển ngữ để hỗ trợ đọc và tìm kiếm. Khi trích dẫn, phải đối chiếu PDF nguồn vì bố cục nhiều cột, bảng, hình và công thức có thể không được chuyển đổi hoàn hảo.

Cập nhật inventory PDF: 03/09/2026. Bộ Markdown: 03/09/2026 (26/26 tài liệu PDF hiện có đã được chuyển đổi song ngữ EN và VI).
