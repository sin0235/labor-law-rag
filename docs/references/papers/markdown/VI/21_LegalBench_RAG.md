# LegalBench-RAG: Bộ Benchmark Chuyên Biệt Đánh Giá Khâu Truy Xuất Của Hệ Thống RAG Trong Miền Pháp Lý

---
source_pdf: "21_LegalBench_RAG.pdf"
pages: 12
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích chi tiết phương pháp đánh giá tầng truy xuất (retrieval step) trong Legal RAG phục vụ đề tài nghiên cứu."
---

## Thông tin công trình

**Tên gốc:** *LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain*  
**Tác giả:** Nicholas Pipitone, Ghita Houir Alami (Zero Entropy).  
**Nơi công bố:** arXiv:2408.10343 [cs.AI], Tháng 8/2024.  
**Mã nguồn và dữ liệu:** `https://github.com/zeroentropy-cc/legalbenchrag`.  
**Benchmark:** LegalBench-RAG và LegalBench-RAG-mini.

## Tóm tắt

Các hệ thống Retrieval-Augmented Generation (RAG) đang trở thành công nghệ then chốt cho các ứng dụng trí tuệ nhân tạo trong lĩnh vực pháp lý. Mặc dù các bộ benchmark hiện có (như LegalBench) tập trung đánh giá năng lực sinh ngôn ngữ (generative capabilities) của các mô hình ngôn ngữ lớn (LLM), vẫn tồn tại một khoảng trống nghiên cứu nghiêm trọng trong việc **đánh giá độc lập khâu truy xuất (retrieval step)** của pipeline RAG.

Để giải quyết vấn đề này, bài báo giới thiệu **LegalBench-RAG**, bộ benchmark đầu tiên được thiết kế chuyên biệt để đo lường hiệu năng của tầng truy xuất trong các hệ thống RAG pháp lý. LegalBench-RAG nhấn mạnh yêu cầu **truy xuất chính xác ở mức độ mịn (precise retrieval)**, tập trung trích xuất các đoạn văn bản (snippets) ngắn gọn nhưng có tính liên quan cao nhất thay vì chỉ trả về mã định danh tài liệu tổng thể (Document IDs) hoặc các khối văn bản (chunks) quá lớn, thô và không chọn lọc. Các đoạn trích thô này thường làm tràn cửa sổ ngữ cảnh, gây lãng phí chi phí tính toán, tăng độ trễ và khiến LLM dễ bị lãng quên hoặc sinh ảo giác. Quan trọng hơn, việc truy xuất trúng đoạn trích cụ thể là điều kiện bắt buộc để LLM sinh được trích dẫn chuẩn xác cho người dùng.

Bộ dữ liệu gồm **6.858 cặp câu hỏi–câu trả lời** trên kho ngữ liệu quy mô hơn **79 triệu ký tự**, được chuyên gia pháp lý gắn nhãn thủ công hoàn toàn. Tác giả cũng phát hành phiên bản rút gọn **LegalBench-RAG-mini** phục vụ thử nghiệm và lặp nhanh.

**Từ khóa:** LegalBench-RAG, Legal Information Retrieval, Snippet Retrieval, Evaluation Benchmark, Context Window Optimization.

## 1. Động cơ Nghiên cứu: Khoảng trống ở Tầng Truy Xuất Pháp lý

Phần lớn các nghiên cứu đánh giá RAG trước đây chỉ đo lường đầu ra cuối cùng của LLM (câu trả lời đúng hay sai). Cách tiếp cận này che giấu các lỗi nghiêm trọng ở tầng truy xuất:
- Một LLM mạnh có thể trả lời đúng nhờ kiến thức nền có sẵn (pre-training) dù bộ truy xuất lấy về tài liệu hoàn toàn sai.
- Ngược lại, bộ truy xuất có thể lấy đúng tài liệu nhưng LLM lại không biết cách tổng hợp.
- Trong miền pháp lý, "truy xuất đúng một tài liệu dài 50 trang" không có nhiều giá trị thực tiễn nếu hệ thống không chỉ ra được chính xác **Khoản nào, Đoạn nào** là căn cứ pháp lý trực tiếp. Nếu nhồi toàn bộ 50 trang vào context window, mô hình sẽ gặp hiện tượng "Lost in the Middle" (bị lãng quên thông tin ở giữa) và chi phí token tăng vọt.

Do đó, việc cô lập và đánh giá riêng tầng truy xuất là bước đi tất yếu để tối ưu hóa hệ thống Legal RAG.

## 2. Thiết kế và Quy mô Bộ Dữ liệu LegalBench-RAG

- **Nguồn gốc:** Tác giả truy vết ngược các câu hỏi trong benchmark nổi tiếng LegalBench về đúng vị trí xuất xứ nguyên bản của chúng trong kho văn bản luật, hợp đồng và án lệ.
- **Quy mô:**
  - 6.858 truy vấn pháp lý;
  - Ngữ liệu chứa hơn 79 triệu ký tự văn bản pháp luật;
  - 100% ground truth được xác thực bởi chuyên gia pháp lý (human-annotated).
- **Tiêu chí Ground Truth:** Vùng chứng cứ đúng (gold evidence) được xác định là đoạn văn bản tối thiểu (minimal span) đủ để trả lời câu hỏi, không bao gồm các đoạn thừa xung quanh.

## 3. Các Chỉ Số Đo Lường Chính (Retrieval Metrics)

LegalBench-RAG chuẩn hóa các metric đo lường tầng retrieval:
- **Recall@k:** Tỷ lệ phần trăm các đoạn chứng cứ vàng xuất hiện trong top-$k$ kết quả truy xuất.
- **Precision@k:** Tỷ lệ phần trăm các đoạn truy xuất trong top-$k$ thực sự chứa thông tin liên quan.
- **Mean Reciprocal Rank (MRR):** Vị trí xếp hạng trung bình của đoạn chứng cứ vàng đầu tiên được tìm thấy.
- **Normalized Discounted Cumulative Gain (nDCG@k):** Đo lường chất lượng xếp hạng có tính đến trọng số vị trí.

## 4. Kết quả Thực nghiệm và Phát hiện Đáng chú ý

Thử nghiệm hàng loạt bộ truy xuất tiên tiến (dense bi-encoders, sparse BM25, hybrid retrievers):
1. **Các mô hình nhúng tổng quát (general embeddings) hoạt động kém trên văn bản luật:** Các mô hình như OpenAI `text-embedding-3`, Cohere hay bge thông thường bị giảm sút độ chính xác đáng kể do không phân biệt được các sắc thái ngữ nghĩa tinh vi giữa các điều khoản luật có từ vựng tương tự nhau.
2. **Hybrid Retrieval vượt trội rõ rệt:** Sự kết hợp giữa BM25 (độ chính xác từ vựng) và Dense Embeddings mang lại Recall@k cao hơn hẳn so với việc chạy đơn lẻ từng phương pháp.
3. **Kích thước Chunking có tính quyết định:** Chunk quá lớn làm giảm Precision@k; chunk quá nhỏ làm mất ngữ cảnh bổ nghĩa. Cần có chiến lược phân đoạn có cấu trúc (structure-aware chunking).

## 5. Ý nghĩa và Bài học đối với Đề tài Legal RAG Lao động Việt Nam

1. **Tách biệt đánh giá Retrieval và Generation:** Rất phù hợp với thiết kế của đề tài chúng ta, trong đó phép so sánh $B0 \rightarrow C1$ và $C1 \rightarrow P1$ nhằm cô lập chính xác đóng góp của retrieval stack và fine-tuning retriever trước khi đưa vào generator.
2. **Nguyên tắc Minimal Evidence Span:** Thay vì truy xuất toàn bộ văn bản hay toàn bộ Điều luật quá dài, hệ thống cần trích xuất chính xác đến cấp Khoản/Điểm (tương ứng với `provision_version` và `logical_units.py` trong repo).
