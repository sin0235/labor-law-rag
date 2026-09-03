# ALCE: Bộ Đánh giá Tự động Khả năng Tạo Văn bản Kèm Trích dẫn cho Mô hình Ngôn ngữ Lớn

---
source_pdf: "28_ALCE.pdf"
pages: 24
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, lưu giữ đầy đủ các chỉ số đánh giá, thiết kế benchmark và phát hiện thực nghiệm phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *Enabling Large Language Models to Generate Text with Citations*  
**Tác giả:** Tianyu Gao, Howard Yen, Jiatong Yu, Danqi Chen (Khoa Khoa học Máy tính & Viện Ngôn ngữ và Trí tuệ Princeton, Đại học Princeton).  
**Nơi công bố:** EMNLP 2023 (Conference on Empirical Methods in Natural Language Processing).  
**Mã nguồn và dữ liệu:** `https://github.com/princeton-nlp/ALCE`.  
**Benchmark:** ALCE (Automatic LLMs' Citation Evaluation).

## Tóm tắt

Các mô hình ngôn ngữ lớn (LLM) ngày càng được sử dụng rộng rãi như công cụ tìm kiếm thông tin, nhưng câu trả lời của chúng thường xuyên gặp lỗi ảo giác (hallucination). Hướng tiếp cận tự nhiên để khắc phục nhược điểm này là yêu cầu LLM sinh văn bản kèm theo các trích dẫn nguồn cụ thể (citations), giúp người dùng dễ dàng kiểm chứng tính đúng đắn của thông tin. Tuy nhiên, các nghiên cứu trước đây chủ yếu dựa vào công cụ tìm kiếm thương mại và đánh giá thủ công của con người, gây khó khăn cho việc tái lập và so sánh công bằng giữa các giải pháp.

Bài báo đề xuất **ALCE**, bộ benchmark đầu tiên phục vụ **Đánh giá Tự động Khả năng Tạo Trích dẫn của LLM (Automatic LLMs’ Citation Evaluation)**. ALCE thu thập tập câu hỏi đa dạng và kho ngữ liệu truy xuất chuẩn hóa, yêu cầu hệ thống xây dựng pipeline đầu cuối (end-to-end): truy xuất tài liệu chứng cứ và sinh câu trả lời kèm trích dẫn. Nhóm tác giả xây dựng hệ thống chỉ số tự động dựa trên ba khía cạnh:
1. **Độ trôi chảy (Fluency):** Đo bằng MAUVE và độ dài văn bản;
2. **Độ chính xác nội dung (Correctness):** Đo bằng Exact Match, ROUGE-L và QA-based correctness;
3. **Chất lượng trích dẫn (Citation Quality):** Đo bằng **Citation Precision** (trích dẫn đưa ra có thực sự chứng minh cho mệnh đề không?) và **Citation Recall** (tất cả các mệnh đề có được hỗ trợ bởi trích dẫn không?) thông qua mô hình Suy luận Ngôn ngữ Tự nhiên (NLI).

Thực nghiệm trên các LLM tiên tiến nhất và các chiến lược prompt mới cho thấy các hệ thống hiện tại còn khoảng trống rất lớn: ví dụ trên tập ELI5, ngay cả những mô hình tốt nhất cũng thiếu trích dẫn hỗ trợ đầy đủ tới 50% thời gian. Nghiên cứu chỉ ra ba hướng phát triển trọng tâm: cải thiện bộ truy xuất (retriever), tối ưu hóa LLM ngữ cảnh dài và nâng cao khả năng tổng hợp thông tin từ nhiều nguồn.

**Từ khóa:** Citation Generation, RAG Evaluation, Natural Language Inference, ALCE, Factuality, EMNLP 2023.

## 1. Động cơ và Vấn đề Nghiên cứu

Khi người dùng tìm kiếm thông tin chuyên sâu (y tế, pháp luật, lịch sử), họ không chỉ cần một câu trả lời mạch lạc mà cần biết rõ:
- Thông tin này lấy từ đâu?
- Căn cứ trích dẫn có đúng nguyên văn hay suy diễn sai lệch?

Trước ALCE, việc đánh giá trích dẫn gặp ba rào cản:
1. Thiếu kho ngữ liệu tĩnh đóng băng (frozen corpus) phục vụ benchmark tái lập được;
2. Đánh giá con người quá tốn kém và không có tính quy chuẩn;
3. Thiếu các metric tự động tách biệt giữa "câu trả lời đúng" và "trích dẫn có chứng minh cho câu trả lời hay không".

## 2. Thiết kế Benchmark ALCE

ALCE xây dựng dựa trên 3 tập dữ liệu đại diện cho các phong cách hỏi đáp khác nhau:
1. **ASQA (Ambiguous Factoid QA):** Các câu hỏi ngắn nhưng có tính nhập nhằng, đòi hỏi phải tổng hợp câu trả lời cho nhiều diễn giải khác nhau kèm trích dẫn tương ứng.
2. **QAMPARI (Multi-answer Factoid QA):** Các câu hỏi đòi hỏi liệt kê danh sách thực thể đầy đủ (ví dụ: các quốc gia thành viên, các điều kiện luật định).
3. **ELI5 (Long-form QA):** Các câu hỏi mở giải thích chuyên sâu, đòi hỏi câu trả lời dài và tổng hợp từ nhiều đoạn văn bản khác nhau.

## 3. Hệ Thống Chỉ Số Đo Lường Chất Lượng Trích Dẫn (Citation Metrics)

Đóng góp quan trọng nhất của ALCE là định nghĩa hình thức cho hai chỉ số chất lượng trích dẫn dựa trên NLI:

- **Citation Precision (Độ chuẩn xác trích dẫn):**
  Tỷ lệ giữa số mệnh đề được trích dẫn chứng minh hợp lệ trên tổng số trích dẫn được mô hình đưa ra. Một trích dẫn chỉ được tính là chuẩn xác nếu đoạn văn bản được trích dẫn suy diễn (entails) được mệnh đề đó theo mô hình NLI (TRUE NLI).
- **Citation Recall (Độ bao phủ trích dẫn):**
  Tỷ lệ giữa số mệnh đề trong câu trả lời có kèm căn cứ chứng minh hợp lệ trên tổng số toàn bộ các mệnh đề cần dẫn chứng. Nếu mô hình đưa ra một khẳng định sự thật nhưng không dẫn nguồn hoặc nguồn dẫn không suy diễn được khẳng định đó, Citation Recall sẽ bị trừ điểm.

Nhóm tác giả chứng minh bằng thực nghiệm rằng hai chỉ số tự động này có tương quan Pearson/Spearman rất cao (> 0.8) so với đánh giá thủ công của con người.

## 4. Phát hiện Thực nghiệm Chính

1. **Hiệu năng trích dẫn của các LLM hàng đầu còn thấp:** Ngay cả GPT-4 hay LLaMA-2-70B khi dùng retrieval đều gặp tình trạng "trích dẫn trang trí" — gắn mã số trích dẫn `[1]`, `[2]` vào đuôi câu nhưng nội dung đoạn `[1]` không hề chứa thông tin đó.
2. **Sự đánh đổi giữa Precision và Recall:** Khi thúc ép mô hình sinh nhiều trích dẫn bằng prompt, Citation Recall tăng nhưng Citation Precision giảm mạnh do xuất hiện nhiều trích dẫn bừa.
3. **Chất lượng bộ truy xuất quyết định trần hiệu năng:** Nếu bộ retriever không lấy được đoạn chứa thông tin then chốt, mô hình buộc phải dựa vào bộ nhớ tham số (parametric memory) và sau đó trích dẫn gượng ép vào một đoạn không liên quan.

## 5. Ý nghĩa và Bài học đối với Đề tài Legal RAG Lao động Việt Nam

1. **Chuẩn hóa metric trích dẫn trong đề tài:** Khung đánh giá Citation Precision và Citation Recall bằng NLI của ALCE chính là nền tảng lý thuyết được áp dụng trực tiếp trong Mục 4.8 của Proposal đề tài chúng ta.
2. **Cơ chế Verifier độc lập:** Cần dùng một mô hình NLI hoặc logic verifier riêng để kiểm tra tính suy diễn giữa `answer claim` và `retrieved evidence`, không để LLM tự chấm câu trả lời của chính mình.
3. **Thiết kế Citation Renderer tách rời:** Để tránh hiện tượng trích dẫn trang trí hoặc bịa số điều, văn bản luật nên được sinh citation theo cơ chế xác định (deterministic locator/number mapping) thay vì để mô hình tự gõ số điều vào văn bản.
