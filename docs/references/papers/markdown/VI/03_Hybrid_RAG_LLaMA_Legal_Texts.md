# TaxFlow: Khung Hybrid RAG-LLaMA phục vụ giải thích và hỏi đáp văn bản pháp luật quy mô lớn

---
source_pdf: "03_Hybrid_RAG_LLaMA_Legal_Texts.pdf"
pages: 14
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, giữ các thông tin thực nghiệm, metric và kiến trúc quan trọng phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts*  
**Tác giả:** Viswavardhan Reddy Karna, Rajesh R M, B Sathish Babu, Neethu S, Manasa M, Harshitha V (Department of AIML & CSE, RV College of Engineering, Bengaluru, Ấn Độ).  
**Nơi công bố:** Applied Artificial Intelligence, Tập 40, Số 1, e2626097 (2026).  
**DOI:** 10.1080/08839514.2026.2626097.  
**Hệ thống đề xuất:** TaxFlow.

## Tóm tắt

Giải thích pháp luật thuế (minh họa qua hệ thống thuế Ấn Độ) là một bài toán đầy thách thức do văn bản luật thường xuyên bị sửa đổi, bổ sung, cấu trúc quy phạm phức tạp và đòi hỏi trích dẫn điều khoản chính xác tuyệt đối. Bài báo giới thiệu **TaxFlow**, một trợ lý pháp lý chuyên miền tích hợp khung Retrieval-Augmented Generation (RAG) lai với mô hình ngôn ngữ LLaMA-3 phục vụ hỏi đáp luật thành văn.

Hệ thống được huấn luyện và đánh giá trên kho ngữ liệu gồm các đạo luật thuế, công báo chính phủ và án lệ, được xử lý qua pipeline trích xuất có cấu trúc, phân đoạn (segmentation) và lập chỉ mục kết hợp dày–thưa (dense–sparse indexing). Điểm đặc biệt của TaxFlow là tích hợp cơ chế **lọc hiệu lực thời gian (temporal validity filtering)** nhằm đảm bảo các điều khoản được truy xuất phản ánh đúng phiên bản có hiệu lực pháp luật tại thời điểm truy vấn. Kiến trúc kết hợp bộ truy xuất FAISS, adapter chuyên miền pháp lý và cơ chế sinh có phản biện (critique-driven generation) nhằm giảm ảo giác và tăng độ trung thực của trích dẫn. Kết quả thực nghiệm trên bộ benchmark luật thuế cho thấy TaxFlow đạt độ chính xác 96,5% và F1-score 95,0%, vượt trội rõ rệt so với các hệ thống baseline truyền thống và RAG thông thường.

**Từ khóa:** Legal RAG, LLaMA-3, Temporal Validity Filtering, FAISS, Legal Question Answering, Citation Fidelity, TaxFlow.

## 1. Bối cảnh và Động cơ nghiên cứu

Trong lĩnh vực pháp lý, các mô hình ngôn ngữ lớn (LLM) thông thường dễ gặp lỗi ảo giác (hallucination) và không có khả năng tự động cập nhật khi luật thay đổi. Đặc biệt với các đạo luật phức tạp như luật thuế, lao động hay doanh nghiệp:
- Văn bản luật liên tục được sửa đổi qua các kỳ họp quốc hội hoặc thông tư, nghị định hướng dẫn.
- Một câu hỏi pháp lý luôn gắn liền với một thời điểm phát sinh hành vi hoặc thời điểm tính thuế/hợp đồng; việc áp dụng phiên bản luật sai thời điểm sẽ dẫn đến kết luận pháp lý hoàn toàn sai lệch.
- Người hành nghề luật đòi hỏi trích dẫn chính xác đến từng điều khoản, khoản mục cụ thể cùng căn cứ pháp lý minh bạch.

Các giải pháp RAG thông thường chỉ tìm kiếm theo độ tương đồng ngữ nghĩa (semantic similarity) trên các đoạn văn bản (chunks) phẳng, dẫn đến hai hạn chế chí mạng:
1. **Lỗi thời gian (temporal error):** Truy xuất đoạn văn bản trùng khớp từ khóa nhưng đã hết hiệu lực hoặc chưa có hiệu lực tại mốc thời gian cần tra cứu.
2. **Trích dẫn không đáng tin cậy:** Sinh văn bản nghe có vẻ thuyết phục nhưng trích dẫn sai số hiệu văn bản hoặc suy diễn không căn cứ.

## 2. Khung kiến trúc TaxFlow

TaxFlow giải quyết các thách thức trên thông qua kiến trúc mô-đun gồm các tầng chức năng chính:

1. **Tầng xử lý dữ liệu và lập chỉ mục lai (Hybrid Indexing):**
   - Tiền xử lý văn bản quy phạm: Tách cấu trúc thứ bậc đạo luật (Statute), chương mục, điều khoản và án lệ liên quan.
   - Lập chỉ mục dày (Dense) sử dụng embedding chuyên miền kết hợp FAISS để tìm kiếm ngữ nghĩa nhanh chóng.
   - Lập chỉ mục thưa (Sparse) bằng BM25 để bắt chính xác các thuật ngữ pháp lý cố định, số hiệu điều luật.
2. **Bộ lọc hiệu lực thời gian (Temporal Validity Filter):**
   - Mỗi đơn vị điều khoản trong kho dữ liệu được gắn thẻ khoảng thời gian có hiệu lực `[effective_from, effective_to]`.
   - Khi nhận truy vấn có kèm mốc thời gian (query timestamp / tax year), hệ thống lập tức lọc bỏ các điều khoản không đủ điều kiện hiệu lực trước khi đưa vào bước xếp hạng tiếp theo.
3. **Bộ chuyển đổi chuyên miền và Tinh chỉnh LLaMA-3:**
   - Sử dụng LoRA/Adapter chuyên biệt cho miền pháp luật trên nền LLaMA-3, giúp mô hình nắm vững cấu trúc diễn đạt và phong cách lập luận pháp lý.
4. **Cơ chế sinh có phản biện (Critique-driven Generation & Verification):**
   - Mô hình không trực tiếp trả lời một lượt mà trải qua bước tự phản biện: đối chiếu từng mệnh đề trong câu trả lời với văn bản điều luật được truy xuất. Nếu mệnh đề nào thiếu căn cứ trích dẫn trực tiếp, mô hình phải loại bỏ hoặc điều chỉnh lại.

## 3. Kết quả thực nghiệm

TaxFlow được đánh giá so sánh với các baseline:
- BM25 đơn thuần: Đạt độ chính xác 81,2%, F1 79,0% (bắt tốt từ khóa chính xác nhưng kém hiểu ngữ cảnh).
- Standard Dense RAG: Đạt độ chính xác 86,7%, F1 84,0% (hiểu ngữ cảnh nhưng dễ lẫn lộn giữa các điều khoản có nội dung tương tự nhau).
- Generic Hybrid RAG: Đạt độ chính xác 89,8%, F1 87,8%.
- **TaxFlow (Đề xuất):** Đạt độ chính xác **96,5%**, Precision 95,2%, Recall 94,7% và F1-score **95,0%**. Các chỉ số BLEU và ROUGE-L cũng cho thấy độ tương đồng ngôn ngữ và cấu trúc trích dẫn vượt trội.

Phân tích ablation xác nhận rằng bộ lọc hiệu lực thời gian đóng vai trò quyết định trong việc loại bỏ các câu trả lời sai do nhầm lẫn phiên bản luật sửa đổi.

## 4. Ý nghĩa và Bài học cho Đề tài Legal RAG Lao động Việt Nam

1. **Khẳng định tính tất yếu của bộ lọc thời gian:** Kết quả của TaxFlow chứng minh rằng đối với hệ thống pháp luật có nhiều sửa đổi (như Bộ luật Lao động 2012 vs 2019, Luật BHXH 2014 vs 2024), bộ lọc hiệu lực thời gian (`temporal eligibility`) trước retrieval là yêu cầu tiên quyết, không thể phó mặc cho LLM tự suy luận.
2. **Kết hợp Dense + Sparse:** Sự kết hợp giữa BM25 (bắt đúng số hiệu Điều/Khoản) và Dense Retriever (bắt biến thể ngôn ngữ đời thường) là công thức nền tảng đã được kiểm chứng.
3. **Cơ chế phản biện / xác minh trích dẫn:** Ý tưởng critique-driven generation tương đồng chặt chẽ với bước Verifier và Citation Renderer trong đề cương nghiên cứu của đề tài.
