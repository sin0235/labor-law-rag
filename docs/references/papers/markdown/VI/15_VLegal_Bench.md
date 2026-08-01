# VLegal-Bench/VietLegal: Benchmark năng lực pháp lý tiếng Việt của LLM

---
source_pdf: "15_VLegal_Bench.pdf"
pages: 31
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; tên benchmark được ghi theo các phiên bản xuất hiện trong công trình."
---

## Tóm tắt

VLegal-Bench, còn được gọi VietLegal trong một số phiên bản, là benchmark đánh giá kiến thức và suy luận pháp luật Việt Nam theo khung nhận thức dựa trên Bloom. Bộ dữ liệu có **10.450 mẫu được chuyên gia kiểm chứng**, đối chiếu với nguồn pháp luật có thẩm quyền. Nhiệm vụ đi từ nhớ lại điều luật đến áp dụng tình huống, suy luận nhiều bước, phát hiện xung đột và đánh giá hợp đồng không công bằng.

Kết quả trên 23 mô hình cho thấy điểm cao ở recall không chuyển thành năng lực áp dụng. Một mô hình đạt 87,91% ở Article Recall nhưng chỉ 43,83% ở nhiệm vụ khó hơn, giảm hơn 40 điểm phần trăm. Nhiều mô hình gần như thất bại trong conflict detection: 16/23 mô hình có Y-F1 bằng 0. Các mô hình chuyên pháp lý nhỏ đôi khi vượt mô hình tổng quát lớn.

## 1. Mục tiêu benchmark

Benchmark pháp lý thường đo câu hỏi trắc nghiệm hoặc recall đơn giản. VLegal-Bench xây thang năng lực sâu hơn:

- nhận biết và nhớ kiến thức;
- hiểu quy định;
- áp dụng vào tình huống;
- phân tích quan hệ;
- đánh giá xung đột hoặc tính công bằng;
- suy luận nhiều bước.

Khung này phù hợp với quy trình làm việc pháp lý, nơi biết số điều chưa đủ; người dùng phải xác định điều kiện áp dụng và kết hợp nhiều quy định.

## 2. Dữ liệu

10.450 mẫu được chuyên gia annotation và cross-validation với nguồn có thẩm quyền. Benchmark bao phủ cấu trúc pháp luật dân sự Việt Nam, có hierarchical statutory structures và scenario-based tasks. Một legal knowledge graph được dùng để biểu diễn quan hệ giữa quy định.

Metric gồm Accuracy, F1 cho câu hỏi multiple-choice/extraction và ROUGE-L cho generation. Một số tác vụ có metric riêng cho lớp dương, như Y-F1 trong conflict detection.

## 3. Các mức năng lực

### 3.1. Recognition và Recall

Mô hình xác định thuật ngữ, điều luật hoặc thông tin trực tiếp. Đây là nhóm dễ, và nhiều LLM đạt 80–90%.

### 3.2. Understanding và Application

Mô hình phải diễn giải quy tắc hoặc áp dụng vào tình huống. Điểm giảm mạnh cho thấy nhiều mô hình nhớ văn bản nhưng không ánh xạ chính xác facts vào legal conditions.

### 3.3. Analysis và Multi-step Reasoning

Nhiệm vụ yêu cầu kết hợp nhiều điều, xử lý ngoại lệ hoặc chuỗi quan hệ. Đây là nhóm gần với cross-document RAG.

### 3.4. Conflict và Ethical Judgment

Một số task yêu cầu phát hiện quy định mâu thuẫn, điều khoản hợp đồng bất công hoặc vấn đề đạo đức. Nhiều mô hình có thiên lệch dự đoán lớp âm, dẫn đến Y-F1 bằng 0 dù accuracy tổng thể có thể không quá thấp.

## 4. Kết quả nổi bật

Trong 23 mô hình, 16 mô hình không phát hiện được trường hợp conflict dương. Chỉ ba mô hình cho thấy năng lực đáng kể:

- CMC-Legal-32B: Y-F1 86,41;
- Llama-3.1-8B-Instruct: Y-F1 37,66;
- GPT-4o: Y-F1 27,21.

CMC-Legal-32B cũng đạt kết quả mạnh ở nhiều task, gồm 76,71% trên một nhóm nhiệm vụ và 73,50% cho unfair contract detection. Qwen3-4B legal-pretrain đạt kết quả hàng đầu ở article-level task dù chỉ 4B tham số.

Kết quả thách thức giả định “mô hình càng lớn càng tốt”. Domain pretraining, dữ liệu và chiến lược retrieval có thể quan trọng hơn parameter count.

## 5. Retrieval và prompting

Công trình xem xét các thiết lập:

- zero-shot;
- few-shot;
- prompting có hoặc không yêu cầu reasoning;
- agentic retrieval, cho phép mô hình tìm quy định trong Legal Corpus Database trước khi trả lời.

Retrieval giúp một số task kiến thức, nhưng không giải quyết hoàn toàn reasoning hoặc conflict detection. Nếu corpus retrieval không biểu diễn quan hệ và thời gian, mô hình vẫn có thể lấy đúng điều riêng lẻ nhưng kết hợp sai.

## 6. Phân tích lỗi

Các lỗi chính gồm:

- học thuộc hoặc khớp bề mặt;
- không phân biệt điều kiện bắt buộc với ví dụ;
- bỏ ngoại lệ;
- thiên lệch về một lựa chọn trong multi-answer;
- không phát hiện lớp dương hiếm;
- suy luận không nhất quán qua nhiều bước;
- câu trả lời sinh lưu loát nhưng thiếu nguồn.

Với task nhiều đáp án, một số mô hình chọn quá ít, số khác như CMC-Legal-32B có xu hướng chọn nhiều, làm tăng recall nhưng giảm precision.

## 7. Hạn chế

Benchmark tập trung vào luật dân sự và snapshot pháp luật nhất định. Dù có knowledge graph và theo dõi quan hệ lập pháp, bài toán temporal point-in-time chưa được kiểm tra đầy đủ. 10.450 mẫu lớn nhưng chưa đại diện mọi ngành luật. Kết quả phụ thuộc prompt và khả năng truy cập công cụ.

Human evaluation cho generation cần tài nguyên lớn và có thể khác biệt giữa chuyên gia.

## 8. Giá trị đối với đề tài

VLegal-Bench giúp đặt đề tài trong bối cảnh benchmarking rộng. Có thể kế thừa:

- taxonomy theo mức nhận thức;
- scenario-based questions;
- phân tích riêng class imbalance;
- agentic retrieval baseline;
- human evaluation cho generation.

Đề tài nên bổ sung trục thời gian độc lập:

- recall điều khoản tại thời điểm hiện tại;
- áp dụng phiên bản lịch sử;
- so sánh trước/sau sửa đổi;
- multi-hop qua luật và văn bản hướng dẫn;
- conflict giữa phiên bản;
- abstention khi thiếu mốc thời gian.

## 9. Kết luận

VLegal-Bench cho thấy LLM pháp lý tiếng Việt có thể nhớ điều luật nhưng suy giảm mạnh khi cần áp dụng, phát hiện xung đột hoặc suy luận nhiều bước. Benchmark là tham chiếu tốt cho cách thiết kế nhiệm vụ phân tầng, nhưng đề tài vẫn có không gian đóng góp ở temporal retrieval, version discrimination và citation faithfulness.
