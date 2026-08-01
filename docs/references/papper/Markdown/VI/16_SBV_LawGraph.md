# SBV-LawGraph: Hybrid RAG tích hợp knowledge graph cho văn bản pháp luật Ngân hàng Nhà nước

---
source_pdf: "16_SBV_LawGraph.pdf"
pages: 15
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên module, dataset và metric."
---

## Tóm tắt

SBV-LawGraph là framework dual-retrieval cho hỏi đáp pháp luật Việt Nam. Hệ thống kết hợp:

- **SBV-LR:** legal retrieval dùng semantic chunking, sparse–dense hybrid search và reranking;
- **SBV-RR:** relationship retrieval duyệt Legal Knowledge Graph chứa quan hệ sửa đổi, bãi bỏ, dẫn chiếu và định nghĩa.

Thông tin ngữ nghĩa và quan hệ được hợp nhất thành prompt cho LLM. Trên ALQAC2025 và bộ câu hỏi pháp lý Ngân hàng Nhà nước, hệ thống vượt BM25, AdvancedRAG và các baseline LLM. Trên ALQAC2025, recall tăng tới 12% so với BM25 và 8% so với AdvancedRAG; MRR@2 đạt 0,71, F2@2 đạt 0,61. Trên SBV Legal Questions, Recall@10 tăng từ 0,67 lên 0,76 và P@2 tăng 39%.

## 1. Vấn đề của RAG phẳng

Legal text có cấu trúc và liên kết dày đặc. Chunking thông thường có thể làm mất tiêu đề điều, phạm vi áp dụng hoặc quan hệ với văn bản khác. Dense retrieval tìm đoạn tương đồng nhưng không nhất thiết lấy điều sửa đổi, định nghĩa hoặc văn bản được dẫn.

AdvancedRAG mạnh về semantic retrieval nhưng yếu ở relational reasoning. GraphRAG giữ quan hệ nhưng có thể bỏ tín hiệu lexical/legal semantics. SBV-LawGraph kết hợp hai hướng.

## 2. SBV-LR: Legal Retrieval

SBV-LR gồm:

1. semantic chunking;
2. sparse retrieval như BM25;
3. dense retrieval;
4. hợp nhất kết quả;
5. reranking.

BM25 hỗ trợ số hiệu và cụm từ chính xác. Dense retrieval bắt paraphrase. Reranker đánh giá query–chunk trong cùng ngữ cảnh. Module tạo tập evidence trực tiếp có độ liên quan cao.

## 3. SBV-RR: Relationship Retrieval

SBV-RR xây Legal Knowledge Graph bằng zero-shot và few-shot prompting với reasoning LLM. Graph mô hình hóa liên kết giữa các quy định, gồm:

- amendment;
- repeal/replacement;
- citation/reference;
- definition/interpretation;
- introduction of new rules.

Từ các node được SBV-LR tìm thấy, hệ thống duyệt graph để lấy điều liên quan. Cơ chế này tăng khả năng trả lời câu hỏi cần nhiều văn bản và giúp giải thích chuỗi căn cứ.

## 4. Dual retrieval và generation

Hai module chạy song song hoặc bổ trợ. Kết quả được hợp nhất, loại trùng và đóng gói thành prompt có ngữ cảnh. Generator nhận cả evidence trực tiếp và evidence quan hệ.

Thiết kế phân tách giúp thực hiện ablation:

- chỉ SBV-LR;
- chỉ graph expansion;
- dual retrieval;
- bỏ reranker;
- bỏ một loại edge.

## 5. Dataset và đánh giá

Hệ thống được đánh giá trên:

- ALQAC2025/AI-LegalQA 2025;
- internal SBV Legal Questions.

Metric retrieval gồm Recall@k, Precision@k, MRR và F2. End-to-end còn so sánh chất lượng câu trả lời với các LLM mạnh.

## 6. Kết quả

Trên ALQAC2025, SBV-LawGraph đạt recall cao nhất ở các cutoff R@1–R@20, tăng tối đa 12% so với BM25 và 8% so với AdvancedRAG. MRR@2 0,71 cho thấy gold evidence thường được xếp rất cao; F2@2 0,61 phản ánh cân bằng nghiêng về recall.

Trên SBV Legal Questions:

- Recall@10: 0,67 → 0,76 so với AdvancedRAG;
- P@2 tăng 39%.

Kết quả được giải thích bởi việc hybrid retrieval lấy evidence trực tiếp, trong khi graph bổ sung điều liên quan mà similarity search bỏ sót.

## 7. Điểm mạnh

- phù hợp cấu trúc pháp luật Việt Nam;
- kết hợp lexical, semantic và relational signals;
- graph hỗ trợ explainability;
- đánh giá trên benchmark công khai và dữ liệu miền;
- kiến trúc module hóa, dễ ablation.

## 8. Hạn chế

Graph được xây bằng LLM prompting nên edge có thể sai và cần provenance/validation. Công trình có quan hệ amendment/repeal nhưng chưa biểu diễn đầy đủ identity–version và interval hiệu lực. Một edge “sửa đổi” không tự động cho biết phần nào còn hiệu lực tại ngày cụ thể.

Đơn vị retrieval chủ yếu article/chunk; luật lao động có thể cần khoản/điểm. Dataset SBV thuộc miền ngân hàng, khác cấu trúc câu hỏi lao động. Chi phí xây graph và cập nhật văn bản mới chưa được phân tích đầy đủ.

## 9. Quan hệ với đề tài

Đây là **closest prior Vietnamese work** về kiến trúc. Đề tài không nên claim novelty cho hybrid retrieval hoặc legal graph nói chung. Khác biệt có thể phát biểu ở ba điểm:

1. đơn vị hạt mịn điều–khoản–điểm và tách provision identity khỏi provision version;
2. hiệu lực thời gian là hard constraint trước/sau graph expansion;
3. benchmark có `query_time`, temporal contrast và metric temporal violation/citation faithfulness.

Graph đề xuất nên thêm:

- `valid_from`, `valid_to` cho node/edge;
- provenance span;
- relation asserted-in-document;
- transition rules;
- version-to-version amendment edges.

## 10. Kết luận

SBV-LawGraph chứng minh dual retrieval kết hợp hybrid search và legal knowledge graph cải thiện Legal QA tiếng Việt. Đây là nền kiến trúc cần kế thừa và đối chiếu trực tiếp. Đóng góp của đề tài phải vượt ở versioned representation, temporal hard filtering và benchmark neo thời gian, không chỉ đổi miền từ ngân hàng sang lao động.
