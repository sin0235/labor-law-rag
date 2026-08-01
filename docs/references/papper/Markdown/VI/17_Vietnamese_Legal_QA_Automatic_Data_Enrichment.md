# Cải thiện hệ thống hỏi đáp pháp luật tiếng Việt bằng làm giàu dữ liệu tự động

---
source_pdf: "17_Vietnamese_Legal_QA_Automatic_Data_Enrichment.pdf"
pages: 14
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên metric và số liệu."
---

## Tóm tắt

Công trình xây hệ thống article-level retrieval cho hỏi đáp pháp luật dân sự tiếng Việt và đề xuất weak labeling để mở rộng dữ liệu huấn luyện. Corpus có **117.575 điều luật**. Pipeline gồm quickview retrieval để lấy ứng viên nhanh, supervised model để chấm điểm và ensemble lexical–semantic.

Weak-label data làm F2 của supervised model tăng khoảng 8%; khi dùng ensemble, F2 tăng thêm khoảng 1%. Mô hình đầy đủ với top-200 đạt Recall 0,6651, Precision 0,4331 và F2 0,6007, cao hơn Attentive CNN và Paraformer. Công trình là nền tảng sớm cho retrieve–rerank và data enrichment trong Legal QA tiếng Việt.

## 1. Thách thức

Văn bản luật dài, có cấu trúc, quan hệ dẫn chiếu, logic và thời gian. Annotation gold tốn chuyên gia, nên tập dữ liệu nhỏ khó huấn luyện neural retriever. Nhóm tác giả dùng heuristic weak labeling để tạo thêm query–article pairs.

## 2. Pipeline

### 2.1. Parsing và cleaning

Văn bản dân sự được chia thành điều. Metadata và ký tự nhiễu được loại bỏ, nhưng số và từ vựng pháp lý được giữ lại.

### 2.2. Quickview retrieval

Với 117.575 điều, không thể chạy mô hình đắt trên toàn corpus. Quickview dùng:

- BM25 cho word matching;
- FastText hoặc BERT dense indexing cho semantic matching.

Mục tiêu là lấy một tập ứng viên giới hạn.

### 2.3. Supervised scoring

Mô hình supervised học từ dữ liệu gốc và weak labels để chấm điểm query–article. Vì câu hỏi chỉ khớp một phần với điều dài, representation ở cấp câu và đoạn được kết hợp.

### 2.4. Ensemble

Điểm lexical và semantic được trộn với trọng số; trong thí nghiệm, `γ = 0,5`. Ensemble tận dụng exact matching và paraphrase.

## 3. Weak labeling

Heuristic tạo nhãn yếu từ quan hệ giữa câu hỏi, câu trả lời và điều luật. Dữ liệu không chính xác như annotation chuyên gia nhưng tăng độ phủ và giúp model học nhiều biểu đạt.

Kết quả:

- supervised original data: F2 0,3750;
- supervised full data: F2 0,4538;
- ensemble original: F2 0,5925;
- ensemble full: F2 0,6007.

Như vậy, weak labels có ảnh hưởng lớn hơn ở supervised model riêng và vẫn cải thiện ensemble.

## 4. Hiệu quả và latency

Với ensemble full data:

- top-20: F2 0,5252, 0,5 giây;
- top-50: F2 0,5491, 1 giây;
- top-100: F2 0,5771, 1,7 giây;
- top-200: F2 0,6007, 3,4 giây;
- top-500: F2 0,5967, 8,5 giây;
- top-1000: F2 0,5936, 17 giây.

Top-50 hoặc top-100 tạo trade-off tốt cho triển khai thời gian thực, chỉ giảm 2–5% F2 so với mô hình tốt nhất.

## 5. So sánh

- Attentive CNN: R 0,4660, P 0,5919, F2 0,4774;
- Paraformer: R 0,4769, P 0,5987, F2 0,4882;
- proposed top-200: R 0,6651, P 0,4331, F2 0,6007.

Hệ thống đề xuất ưu tiên recall, trong khi Paraformer trả ít điều hơn nên precision cao. Trong Legal QA, lấy thiếu căn cứ có thể nghiêm trọng, nên F2 phù hợp.

## 6. Hạn chế

Weak labels có thể thêm nhiễu và khuếch đại bias của heuristic. Article-level chunking chưa đủ hạt mịn. Corpus và gold không mô hình hóa versioning. Dense indexing cấp câu có thể mất bối cảnh của điều dài. Pipeline chưa đánh giá câu trả lời sinh hoặc citation faithfulness.

## 7. Giá trị cho đề tài

Công trình gợi ý:

- dùng BM25 làm candidate generator;
- kết hợp lexical–semantic scores;
- dùng weak/synthetic labels để thích nghi retriever;
- tối ưu top-k theo latency;
- ưu tiên F2 và recall.

Đề tài có thể thay weak label đơn giản bằng labels có provenance, hard negatives và temporal negatives. Mỗi pair nên gắn `version_id` để không học lẫn phiên bản.

## 8. Kết luận

Automatic data enrichment là hướng hiệu quả khi thiếu annotation. Kết quả chứng minh hybrid/ensemble retrieval và weak labels cải thiện Legal QA tiếng Việt. Đây là tiền đề lịch sử cho các nghiên cứu synthetic retrieval mới hơn, nhưng cần bổ sung cấu trúc, graph và thời gian để phù hợp đề tài.
