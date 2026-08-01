# ViLegalLM: Các mô hình ngôn ngữ cho văn bản pháp luật tiếng Việt

---
source_pdf: "11_ViLegalLM.pdf"
pages: 15
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, benchmark và thuật ngữ huấn luyện."
---

## Tóm tắt

ViLegalLM là bộ mô hình tiền huấn luyện chuyên miền pháp luật tiếng Việt gồm một encoder và hai decoder:

- **ViLegalBERT:** 135 triệu tham số;
- **ViLegalQwen2.5-1.5B-Base:** 1,54 tỷ tham số;
- **ViLegalQwen3-1.7B-Base:** 1,72 tỷ tham số.

Tất cả được continual pretraining trên corpus pháp luật tiếng Việt **16 GB**. Nhóm tác giả còn xây ba tập dữ liệu tổng hợp cho True/False QA, Multiple Choice QA và Natural Language Inference bằng LLM generation và hard negative mining. ViLegalLM đạt kết quả state-of-the-art trong nhóm mô hình mã nguồn mở trên bốn nhóm nhiệm vụ, mười benchmark. Một phát hiện quan trọng là continual pretraining từ **base checkpoint** ổn định và hiệu quả hơn việc tiếp tục pretrain từ mô hình đã instruction-tuned.

## 1. Động cơ

Văn bản pháp luật có câu dài, thuật ngữ chuyên môn và cấu trúc cú pháp phức tạp. Mô hình tổng quát thường không biểu diễn tốt số hiệu, quan hệ điều khoản và cách dùng từ pháp lý. Trước ViLegalLM, tài nguyên tiếng Việt còn hạn chế:

- VNLawBERT dùng khoảng 0,32 GB dữ liệu;
- một số Qwen pháp lý dùng khoảng 2,52 GB;
- thiếu một bộ thống nhất có cả encoder và decoder;
- một số phương pháp bắt đầu từ instruction-tuned checkpoint, có nguy cơ làm suy giảm năng lực do catastrophic forgetting hoặc lệch mục tiêu.

ViLegalLM mở rộng corpus lên 16 GB và cung cấp cả mô hình biểu diễn lẫn mô hình sinh.

## 2. Kiến trúc

### 2.1. ViLegalBERT

ViLegalBERT là encoder-only model, phù hợp với:

- classification;
- NLI;
- retrieval embedding hoặc reranking;
- legal text representation;
- feature extraction.

Mô hình có 135M tham số và context length 256 trong thiết lập báo cáo.

### 2.2. ViLegalQwen

Hai decoder-only model dựa trên Qwen base checkpoint. Chúng phù hợp với:

- sinh câu trả lời;
- giải thích pháp lý;
- QA dạng lựa chọn hoặc đúng/sai;
- tạo dữ liệu tổng hợp;
- instruction tuning tiếp theo.

ViLegalQwen2.5-1.5B có context 2.048; ViLegalQwen3-1.7B có context 4.096.

## 3. Corpus 16 GB

Corpus được thu thập và chuẩn hóa từ văn bản pháp luật tiếng Việt. So với các mô hình pháp lý trước, quy mô lớn hơn đáng kể. Continual pretraining sử dụng:

- Masked Language Modeling cho encoder;
- Causal Language Modeling cho decoder.

Mục tiêu là giúp mô hình học thuật ngữ, cấu trúc câu và phân bố của văn bản pháp lý mà không cần nhãn cho toàn bộ corpus.

## 4. Dữ liệu tổng hợp

Ba dataset tổng hợp được xây dựng cho:

- True/False QA;
- Multiple Choice QA;
- Natural Language Inference.

LLM tạo các câu hỏi và đáp án dựa trên văn bản luật. Hard negative mining tạo phương án sai khó, thay vì negative ngẫu nhiên quá dễ. Cách này giúp benchmark và fine-tune đo được khả năng phân biệt các quy định gần nghĩa.

Đối với đề tài temporal RAG, ý tưởng có thể mở rộng thành temporal negatives: phiên bản cũ và mới của cùng điều khoản, trong đó câu chữ gần nhau nhưng hiệu lực khác nhau.

## 5. Đánh giá

Công trình đánh giá bốn nhóm nhiệm vụ pháp lý trên mười benchmark. Mục tiêu không chỉ chứng minh một mô hình tốt ở một dataset, mà kiểm tra năng lực biểu diễn và sinh trên nhiều dạng bài.

Các so sánh cho thấy:

- continual pretraining trên corpus chuyên miền cải thiện so với mô hình tổng quát;
- base checkpoints thường thích hợp hơn instruction-tuned checkpoints cho domain-adaptive pretraining;
- encoder chuyên miền mạnh trong các bài understanding;
- decoder nhỏ chuyên miền có thể cạnh tranh tốt với mô hình tổng quát lớn hơn ở nhiệm vụ pháp lý tiếng Việt.

## 6. Ý nghĩa của base model so với instruction-tuned model

Instruction-tuned model đã được tối ưu để làm theo chỉ dẫn. Khi tiếp tục pretrain bằng CLM trên dữ liệu thô, mô hình có thể mất một phần hành vi instruction following. Bắt đầu từ base model giúp mục tiêu continual pretraining nhất quán hơn; sau đó mới instruction-tune bằng dữ liệu pháp lý.

Quy trình khuyến nghị là:

1. chọn base checkpoint;
2. continual pretraining trên corpus pháp lý;
3. supervised/instruction fine-tuning;
4. preference tuning nếu cần;
5. đánh giá trên benchmark pháp lý và benchmark tổng quát.

## 7. Giá trị cho hệ thống RAG

ViLegalLM có thể được dùng ở nhiều tầng:

- ViLegalBERT làm encoder cho dense retrieval;
- encoder hoặc cross-encoder biến thể làm reranker;
- ViLegalQwen làm generator nhẹ;
- mô hình NLI kiểm tra entailment giữa citation và claim;
- tạo query tổng hợp và hard negatives;
- domain adaptation cho embedding.

Tuy nhiên, một language model chuyên miền không tự động nhận biết hiệu lực. Metadata version, graph relations và temporal filtering vẫn phải được thiết kế bên ngoài hoặc đưa vào quá trình huấn luyện.

## 8. Hạn chế

Corpus pháp lý lớn hơn trước nhưng vẫn nhỏ so với corpora tổng quát hàng trăm GB. Mô hình decoder 1,5–1,7B phù hợp chi phí nghiên cứu nhưng hạn chế với multi-hop reasoning dài. Synthetic datasets có thể mang lỗi của LLM sinh dữ liệu. Kết quả benchmark không bảo đảm factuality hoặc citation faithfulness trong hệ thống end-to-end.

## 9. Khuyến nghị thực nghiệm cho đề tài

Một thiết kế hợp lý gồm:

- baseline multilingual embedding như BGE-M3 hoặc E5;
- ViLegalBERT hoặc representation từ ViLegalLM;
- fine-tune contrastive bằng query–provision pairs;
- hard negatives từ BM25/dense retrieval;
- temporal negatives từ provision versions;
- đánh giá zero-shot, domain-adapted và temporality-aware.

Generator có thể dùng ViLegalQwen cho baseline local, sau đó so với một LLM lớn hơn. Cần giữ retriever và generator tách biệt để đo contribution rõ ràng.

## 10. Kết luận

ViLegalLM cung cấp corpus, encoder, decoder và dữ liệu tổng hợp cho NLP pháp luật tiếng Việt. Đây là nền tảng trực tiếp cho retrieval, reranking, NLI verification và generation trong đề tài. Giá trị lớn nhất không chỉ ở điểm benchmark mà ở việc công khai toàn bộ pipeline và checkpoint, giúp xây baseline tái lập được.
