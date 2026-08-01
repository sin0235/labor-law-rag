# LegalRAG: Hệ thống hybrid RAG cho truy xuất pháp lý đa ngôn ngữ

---
source_pdf: "19_LegalRAG_Multilingual_Legal_IR.pdf"
pages: 8
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, metric và số liệu."
---

## Tóm tắt

LegalRAG xây hệ thống hỏi đáp song ngữ Bangla–Anh cho Bangladesh Police Gazettes. Bài báo so sánh vanilla RAG với advanced RAG có thêm LLM kiểm tra relevance và refinement query. Dữ liệu gồm 13 gazette giai đoạn 2016–2023 và bộ đánh giá 168 cặp hỏi–đáp. Advanced RAG cải thiện semantic similarity và đánh giá con người với Mixtral 8×7B, Llama 3.1-8B và Gemma 2-9B, nhưng vẫn yếu với out-of-context questions.

## 1. Dữ liệu pháp lý đa ngôn ngữ

Bangladesh Police Gazettes chứa cả Bangla và tiếng Anh, có cấu trúc không đồng nhất và được phát hành dưới dạng PDF. Nội dung gồm quy định nghiệp vụ, đơn vị cảnh sát, đào tạo, điều tra, bắt giữ và phối hợp liên cơ quan.

Nhóm dùng toàn bộ 13 gazette khả dụng từ 2016 đến 2023. Độ dài tài liệu thay đổi từ một trang đến 36 trang.

## 2. OCR và tiền xử lý

PDF loader thông thường xử lý Bangla kém. Pipeline:

1. chuyển từng trang PDF thành JPEG bằng pypdfium2;
2. lọc trung vị, tăng tương phản và chuyển đen trắng;
3. dùng Tesseract OCR với Bangla và English;
4. ghép văn bản từng trang thành tài liệu có cấu trúc.

Đây là minh họa quan trọng cho ingestion: lỗi OCR có thể truyền sang embedding, retrieval và generation.

## 3. Dataset đánh giá

GPT-4o tạo câu hỏi–đáp bằng Bangla từ tài liệu. Hai tác giả kiểm tra và loại mẫu sai. Tập cuối gồm **168 cặp**, bao phủ:

- factual questions;
- temporal changes;
- gazette search;
- Bangla dialect;
- statistical questions;
- grammar/spelling errors;
- out-of-context;
- nhóm khác.

Ba evaluator bản ngữ, có nền tảng luật, đánh giá câu trả lời từ 1 đến 5 theo correctness và quality.

## 4. Vanilla RAG

Tài liệu được chia bằng RecursiveCharacterTextSplitter. **BAAI/bge-m3** tạo embedding đa ngôn ngữ; vector lưu trong ChromaDB. Retriever dùng Maximum Marginal Relevance để cân bằng liên quan và đa dạng. Top-k chunks được nối với query và prompt rồi đưa vào generator.

Vanilla RAG đạt semantic similarity tốt trong finance và scientific data nhưng thấp hơn ở legal gazettes: 0,760 so với 0,895 cho SEC 10-Q và 0,905 cho Llama-2 paper.

## 5. Advanced RAG

Advanced RAG thêm **Llama 3.2-3B** để:

- kiểm tra retrieved chunks có liên quan không;
- refinement query nếu kết quả chưa đủ;
- loại context nhiễu;
- truy xuất lại trước khi generation.

Generators được thử:

- Mixtral 8×7B;
- Llama 3.1-8B;
- Gemma 2-9B.

Temperature đặt 0,1 để ưu tiên tính chính xác.

## 6. Kết quả theo nhóm câu hỏi

Advanced RAG hầu hết cải thiện cosine similarity. Ví dụ:

### Mixtral 8×7B

- temporal: 0,68 → 0,76;
- statistical: 0,69 → 0,77;
- grammar/spelling: 0,72 → 0,79.

### Llama 3.1-8B

- factual: 0,80 → 0,87;
- gazette search: 0,80 → 0,84;
- statistical: 0,68 → 0,80.

### Gemma 2-9B

- factual: 0,79 → 0,81;
- gazette search: 0,75 → 0,79;
- statistical: 0,66 → 0,73.

Out-of-context vẫn thấp và cải thiện ít, cho thấy relevance checking chưa đủ để quyết định abstention.

## 7. Prompt language

Mean cosine similarity gần tương đương khi prompt bằng Bangla hoặc English. BGE-M3 và các LLM đa ngôn ngữ giúp hệ thống ít nhạy với ngôn ngữ hướng dẫn.

## 8. Hạn chế

Dataset chỉ 168 câu và ba evaluator. Câu hỏi ban đầu do GPT-4o sinh nên không hoàn toàn đại diện người dùng. OCR có thể gây lỗi. Advanced RAG dùng thêm LLM, làm tăng latency và chi phí. Hệ thống vẫn trả lời kém khi query ngoài phạm vi và chưa có abstention mạnh.

Temporal questions chỉ là một category đánh giá, chưa có versioned legal representation hoặc hard validity filtering.

## 9. Giá trị cho đề tài

LegalRAG gợi ý query refinement và relevance check như lớp hỗ trợ retrieval. Với luật lao động Việt Nam, có thể dùng:

- query classifier xác định domain và mốc thời gian;
- relevance verifier trước generation;
- query rewriting từ ngôn ngữ đời thường sang thuật ngữ pháp lý;
- abstention nếu evidence không đủ;
- low temperature và structured answer format.

Tuy nhiên, refinement LLM không được phép tự quyết định hiệu lực. Temporal validity phải do metadata và rule engine kiểm tra.

## 10. Kết luận

Advanced RAG có relevance checking và query refinement cải thiện QA trên gazette song ngữ tài nguyên thấp. Công trình bổ sung góc nhìn ingestion/OCR, multilingual retrieval và query refinement. Đối với đề tài, đây là module phụ hữu ích, còn novelty chính vẫn là cấu trúc, liên văn bản và temporal hard constraints.
