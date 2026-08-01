# DRILL Shared Task 2025: Truy xuất sâu trong không gian pháp luật quy mô lớn

---
source_pdf: "09_DRILL_Shared_Task_2025_Overview.pdf"
pages: 14
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên hệ thống, metric và bảng số liệu chính."
---

## Tóm tắt

DRILL là shared task về truy xuất điều luật tiếng Việt trong khuôn khổ VLSP. Trong hai tháng, hơn **50 đội** tham gia và gửi **1.255 lượt submission**. Phần lớn hệ thống dùng pipeline retrieve–rerank, sau đó có bước xử lý tinh. Các đội đứng đầu xây dựng learning-to-rank với nhiều feature, kể cả tín hiệu từ LLM. Dù kết quả vượt baseline, phân tích lỗi cho thấy hệ thống vẫn yếu với commonsense, ngữ cảnh rất dài và quan hệ thời gian.

## 1. Bài toán

Đầu vào là một câu hỏi pháp lý bằng tiếng Việt. Hệ thống phải trả về tất cả điều luật cần thiết để trả lời. Đây không chỉ là tìm đoạn giống câu hỏi: một vấn đề có thể cần điều quy định nội dung, điều xác định mức phạt, điều quy định đối tượng hoặc một điều ở văn bản khác.

DRILL nhấn mạnh “deep retrieval” vì mô hình phải nhận biết:

- diễn đạt pháp lý và diễn đạt đời thường;
- quan hệ giữa nhiều điều;
- cấu trúc văn bản;
- suy luận logic;
- phụ thuộc thời gian;
- yêu cầu recall cao.

## 2. Dữ liệu

Các lĩnh vực được chia thành năm nhóm lớn. Số lượng mẫu toàn bộ gồm:

- State Management & Law: 1.052;
- Economics & Finance: 1.048;
- Infrastructure & Development: 431;
- Society, Culture & Education: 379;
- Science & Technology: 219.

Nhóm Society, Culture & Education bao gồm lao động và tiền lương, nên DRILL có giá trị trực tiếp cho đề tài.

Các câu hỏi có nhiều loại suy luận, và một câu có thể mang nhiều nhãn:

- lexical matching: 41%;
- semantic interpretation: 59%;
- logical inference: 22%;
- multi-article reading: 25%.

Tỷ lệ cộng vượt 100% vì các năng lực có thể đồng thời xuất hiện.

## 3. Metric

DRILL dùng **F2-score**, trong đó recall được đặt trọng số cao hơn precision. Lý do là trong nghiên cứu pháp lý, bỏ sót điều luật liên quan thường nghiêm trọng hơn lấy thêm một số ứng viên nhiễu. Tuy nhiên, precision vẫn quan trọng vì quá nhiều điều không liên quan làm tăng chi phí reranking và gây nhiễu cho LLM.

F2 phù hợp làm metric chính ở tầng retrieval, nhưng nên báo cáo kèm Recall@k, Precision@k, MAP, MRR và nDCG để phân tích đầy đủ.

## 4. Kiến trúc phổ biến của các đội

### 4.1. Retrieve–rerank

Hầu hết đội dùng first-stage retriever để lấy tập ứng viên lớn, sau đó reranker xếp hạng lại. First stage thường kết hợp BM25 và dense embeddings. Reranker có thể là cross-encoder hoặc LLM-based scoring.

### 4.2. Learning-to-rank

Các đội tốt nhất kết hợp nhiều feature:

- điểm BM25;
- cosine similarity từ embedding;
- cross-encoder score;
- đặc trưng tiêu đề và cấu trúc;
- tín hiệu từ LLM;
- quy tắc hậu xử lý.

Learning-to-rank có lợi khi từng mô hình bắt được một loại tương đồng khác nhau.

### 4.3. Fine-grained processing

Bước cuối thường xử lý số hiệu điều luật, loại bỏ trùng, điều chỉnh thứ hạng hoặc mở rộng sang điều liên quan. Đây là dấu hiệu rằng retrieval pháp lý cần các quy tắc cấu trúc chứ không thể chỉ dựa trên vector similarity.

## 5. Phân tích lỗi

Ba nhóm khó được nhấn mạnh:

- **commonsense knowledge:** câu hỏi giả định kiến thức đời sống không xuất hiện nguyên văn;
- **extremely long context:** thông tin cần thiết trải dài hoặc nằm trong điều dài;
- **temporal relations:** cần biết văn bản nào có hiệu lực, bị thay thế hoặc áp dụng ở thời điểm nào.

Ngoài ra, câu hỏi multi-article đòi hỏi hệ thống tìm đủ bộ căn cứ. Một retriever tìm đúng một điều nổi bật nhưng bỏ các điều bổ trợ vẫn có thể tạo câu trả lời sai.

## 6. Bài học phương pháp

DRILL củng cố một số lựa chọn thiết kế:

1. BM25 vẫn cần thiết cho số hiệu, cụm từ pháp lý và tên văn bản;
2. dense retrieval cần cho paraphrase và ngôn ngữ phổ thông;
3. reranker là thành phần gần như bắt buộc;
4. feature cấu trúc và graph expansion có thể cải thiện multi-article recall;
5. temporal relation cần được xử lý như một tín hiệu riêng;
6. đánh giá phải ưu tiên recall nhưng không bỏ qua độ nhiễu.

## 7. Ứng dụng cho đề tài

Có thể dùng DRILL để thiết lập baseline:

- BM25;
- dense retriever;
- hybrid retrieval;
- hybrid + cross-encoder;
- hybrid + graph expansion;
- hybrid + temporal hard filtering;
- learning-to-rank với feature cấu trúc và hiệu lực.

Ablation nên đo riêng tác động của temporal filtering, relation expansion và reranker. Với luật lao động, cần tạo nhóm câu hỏi tương tự ví dụ về sử dụng lao động chưa thành niên, trong đó câu trả lời cần cả quy định nghĩa vụ và quy định xử phạt.

## 8. Hạn chế

DRILL là retrieval benchmark chứ không đánh giá end-to-end answer faithfulness. Dữ liệu có đề cập khó khăn temporal nhưng chưa nhất thiết cung cấp gold phiên bản theo mốc thời gian cho mọi câu. Kết quả leaderboard cũng có thể phụ thuộc nhiều vào engineering và tài nguyên tính toán.

## 9. Kết luận

DRILL là tham chiếu thực nghiệm quan trọng nhất cho retrieval pháp luật tiếng Việt quy mô lớn. Shared task cho thấy pipeline retrieve–rerank nhiều tầng và learning-to-rank là baseline mạnh, đồng thời xác nhận temporal relations và multi-article reasoning vẫn là khoảng khó. Đề tài có thể kế thừa kiến trúc retrieval, nhưng đóng góp nên nằm ở biểu diễn phiên bản, hard temporal constraints và graph expansion có kiểm soát.
