# ViLegalNLI: Suy diễn ngôn ngữ tự nhiên cho văn bản pháp luật tiếng Việt

---
source_pdf: "14_ViLegalNLI.pdf"
pages: 33
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, nhãn và metric."
---

## Tóm tắt

ViLegalNLI là dataset Natural Language Inference chuyên cho pháp luật tiếng Việt, gồm **42.012 cặp premise–hypothesis** với hai nhãn Entailment và Non-entailment. Dữ liệu được tạo từ văn bản quy phạm pháp luật chính thức qua pipeline bán tự động, có kiểm tra đa mô hình, giảm artifact và bảo đảm tính nhất quán pháp lý. Corpus ban đầu có 514 văn bản; sau khi loại văn bản hết hiệu lực, còn **168 văn bản đang hiệu lực** tại thời điểm tháng 2/2025, trải trên 27 lĩnh vực.

Công trình đánh giá các mô hình đa ngôn ngữ, mô hình tiếng Việt, DeBERTa và LLM. Few-shot LLM nhìn chung đạt kết quả mạnh và ổn định hơn khi lexical overlap thấp, trong khi nhiều encoder dễ bị ảnh hưởng bởi dấu hiệu bề mặt. Dataset có giá trị trực tiếp cho kiểm tra việc một mệnh đề trong câu trả lời có được điều luật dẫn nguồn hỗ trợ hay không.

## 1. Nhiệm vụ NLI pháp lý

Một mẫu NLI gồm:

- **premise:** nội dung quy định pháp luật;
- **hypothesis:** một nhận định cần kiểm tra;
- **label:** Entailment hoặc Non-entailment.

Trong Legal QA, premise có thể là khoản luật được truy xuất, còn hypothesis là claim do LLM sinh. Nếu claim được premise hỗ trợ, nhãn là Entailment. Non-entailment bao gồm mệnh đề trái, không đủ căn cứ hoặc thêm điều kiện không có trong nguồn.

## 2. Xây dựng corpus

Dữ liệu được thu thập từ cổng Luật Việt Nam bằng Selenium. Corpus thô gồm 514 văn bản được ban hành đến tháng 2/2025, không tính các văn bản sửa đổi/bổ sung riêng. Nhóm tác giả loại thủ công các văn bản hết hiệu lực để tạo corpus 168 văn bản active.

Bước này tăng độ nhất quán tại một snapshot thời gian, nhưng cũng làm mất dữ liệu lịch sử. Đối với temporal RAG, thay vì loại bỏ, nên giữ cả phiên bản cũ kèm interval hiệu lực.

## 3. Trích xuất premise

Premise được lấy từ điều, khoản và điểm. Quy tắc tách cố gắng bảo đảm mỗi premise hoàn chỉnh về ngữ nghĩa. Khi một khoản phụ thuộc tiêu đề điều hoặc danh sách điểm, pipeline thêm ngữ cảnh cấp trên. Metadata vị trí điều/khoản/điểm và thông tin văn bản được lưu để truy vết.

Quy trình tạo ra **20.860 premise pháp lý** trước khi sinh hypothesis.

## 4. Pipeline bảy bước

Dataset được xây dựng qua:

1. thu thập dữ liệu;
2. tiền xử lý;
3. chọn premise;
4. tối ưu prompt và gán nhãn;
5. sinh hypothesis;
6. kiểm định dữ liệu;
7. đánh giá độ khó.

LLM tạo cả hypothesis entailment và non-entailment. Các bước kiểm định đa mô hình giảm trường hợp nhãn không rõ hoặc hypothesis chứa artifact. Dữ liệu được cân bằng để tránh mô hình chỉ học phân bố nhãn.

## 5. Các dạng suy luận

ViLegalNLI bao gồm:

- paraphrase;
- thay đổi thuật ngữ đồng nghĩa;
- phủ định;
- thay đổi số lượng hoặc điều kiện;
- thêm/bớt đối tượng áp dụng;
- suy luận từ liệt kê;
- thay đổi quan hệ nghĩa vụ, quyền và cấm;
- mệnh đề gần nghĩa nhưng không được premise bảo đảm.

Các mẫu khó đặc biệt hữu ích cho citation verification vì chúng phân biệt “có liên quan” với “thực sự entail”.

## 6. Mô hình đánh giá

Các nhóm gồm:

- multilingual encoders: mBERT, XLM-R Base/Large, InfoXLM Base/Large;
- Vietnamese encoders: PhoBERT Base/Large, viBERT, CafeBERT;
- improved transformers: DeBERTa V3 Base/Large;
- LLM: Gemma-2 fine-tuned, Gemma-3 và Qwen2.5 zero-shot/few-shot.

Các encoder được fine-tune năm epoch với Adam, learning rate `1e-5`, batch size 16 cho train và 32 cho evaluation, gradient accumulation 2, weight decay 0,01 và FP16. Metric là Accuracy và macro-F1.

## 7. Phân tích kết quả

Few-shot LLM thường mạnh hơn các thiết lập zero-shot và encoder nhỏ. Kết quả thay đổi theo độ dài hypothesis:

- hypothesis rất ngắn thiếu ngữ cảnh, gây khó cho PLM;
- độ dài trung bình 21–60 token thường tốt nhất;
- hypothesis quá dài có thể thêm nhiễu.

Lexical overlap không có quan hệ đơn điệu với accuracy. Hiệu quả thường tốt ở mức overlap vừa phải. Khi overlap quá cao, mô hình nhỏ có thể dự đoán entailment chỉ vì câu chữ giống nhau. Khi LCS hoặc Jaccard thấp, nhiều encoder giảm mạnh, còn instruction-tuned LLM ổn định hơn.

Các mô hình thường dự đoán Non-entailment tốt hơn Entailment, cho thấy khác biệt giữa nhận ra mâu thuẫn/khác biệt và xác nhận đầy đủ một quy tắc pháp lý. Kết quả cũng biến thiên giữa 27 lĩnh vực.

## 8. Hạn chế

Corpus chỉ giữ văn bản đang hiệu lực tại một snapshot, chưa đánh giá NLI giữa nhiều phiên bản. Dữ liệu tổng hợp có thể chứa mẫu câu hoặc artifact do LLM. Nhãn nhị phân gộp contradiction với neutral, trong khi citation verification có thể cần ba nhãn Entailment/Contradiction/Insufficient Evidence.

NLI ở cấp câu chưa xử lý đầy đủ suy luận đa điều, ngoại lệ hoặc quy định chuyển tiếp.

## 9. Ứng dụng cho đề tài

ViLegalNLI có thể dùng để:

- fine-tune citation verifier;
- rerank evidence theo khả năng entail claim;
- phát hiện claim không được nguồn hỗ trợ;
- tạo hard negatives gần nghĩa;
- đánh giá faithfulness ở cấp mệnh đề.

Đề tài nên mở rộng thêm metadata thời gian và nhãn:

- Entailed by active version;
- Entailed only by obsolete version;
- Contradicted by active version;
- Insufficient evidence.

Một verifier như vậy có thể phát hiện câu trả lời đúng với luật cũ nhưng sai tại thời điểm hỏi.

## 10. Kết luận

ViLegalNLI là tài nguyên lớn cho suy diễn pháp lý tiếng Việt và là nền trực tiếp cho citation correctness. Pipeline giữ cấu trúc điều khoản, kiểm định đa mô hình và phân tích lexical artifact rất hữu ích. Đối với temporal legal RAG, đóng góp tiếp theo là giữ lịch sử phiên bản và biến NLI thành temporal entailment.
