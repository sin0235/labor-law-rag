# LegalGraphRAG: Khung Graph RAG Đa Tác tử phục vụ Suy luận Pháp lý Đáng tin cậy

---
source_pdf: "27_LegalGraphRAG.pdf"
pages: 30
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, giữ các thông tin thực nghiệm, kiến trúc đồ thị phân cấp và cơ chế đa tác tử phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation for Reliable Legal Reasoning*  
**Tác giả:** Zerui Chen, Qinggang Zhang, Zhishang Xiang, Zhimin Wei, Linfeng Gao, Xiao Huang, Zhihong Zhang, Jinsong Su (Đại học Hạ Môn, Đại học Cát Lâm, Đại học Bách khoa Hồng Kông).  
**Nơi công bố:** ACL 2026 (Association for Computational Linguistics).  
**Hệ thống đề xuất:** LegalGraphRAG.

## Tóm tắt

Các hệ thống Graph-based Retrieval-Augmented Generation (GraphRAG) đã khắc phục hạn chế của truy xuất văn bản phẳng nhờ cấu trúc tri thức thành đồ thị quan hệ, cho phép suy luận nhất quán và hiệu quả hơn. Tuy nhiên, việc áp dụng GraphRAG vào các miền chuyên biệt như suy luận pháp lý đối mặt với hai thách thức cốt tử:
1. **Dữ liệu pháp lý có tính dị thể và đa mức hạt (heterogeneous & multi-granular):** Bao gồm từ tình tiết vụ án thực tế, điều khoản luật thành văn đến các giải thích, hướng dẫn áp dụng và nguyên tắc pháp lý trừu tượng. Một đồ thị phẳng không thể phân biệt ranh giới giữa tình tiết cụ thể, quy tắc được áp dụng và nguyên lý nền tảng, gây nhiễu và hạn chế độ chính xác khi truy xuất.
2. **Yêu cầu suy luận dựa trên chứng cứ minh bạch, có thể kiểm chứng:** RAG truyền thống thường đưa trực tiếp ngữ cảnh truy xuất vào LLM mà không qua cơ chế thẩm định, dẫn đến suy luận mờ đục và dễ mắc sai lầm logic.

Để giải quyết vấn đề này, bài báo đề xuất **LegalGraphRAG**, một khung làm việc gồm hai thành phần trọng tâm:
- **Đồ thị pháp lý phân cấp (Hierarchical Legal Graph):** Tổ chức các nguồn tri thức pháp lý theo các tầng trừu tượng khác nhau, cho phép truy xuất đúng mức độ chi tiết cần thiết.
- **Hệ thống đa tác tử (Multi-Agent System) phục vụ suy luận tin cậy:** Gồm ba vai trò phân định rõ ràng:
  - *Researcher (Nhà nghiên cứu):* Truy xuất các ứng viên chứng cứ từ đồ thị phân cấp.
  - *Auditor (Kiểm toán viên):* Thẩm định nghiêm ngặt tính hợp lệ và căn cứ của chứng cứ so với văn bản nguồn.
  - *Adjudicator (Thẩm phán / Người phán quyết):* Tổng hợp tập chứng cứ đã được xác minh để đưa ra phán quyết và giải thích cuối cùng.

Thực nghiệm sâu rộng trên các bộ dữ liệu phán quyết pháp lý cho thấy LegalGraphRAG vượt trội đáng kể so với các mô hình RAG phẳng, GraphRAG truyền thống và các phương pháp baseline chuyên miền về cả độ chính xác phán quyết lẫn độ trung thực của chuỗi lập luận.

**Từ khóa:** GraphRAG, Multi-Agent System, Legal Reasoning, Hierarchical Graph, Auditor-Adjudicator, ACL 2026.

## 1. Bối cảnh và Thách thức trong Suy luận Pháp lý bằng RAG

Suy luận pháp lý đòi hỏi sự kết hợp chặt chẽ giữa:
- **Tình tiết thực tế (Factual circumstances):** Ai làm gì, ở đâu, khi nào, thỏa thuận ra sao.
- **Quy phạm điều chỉnh (Normative provisions):** Điều khoản nào trong luật áp dụng cho hành vi đó.
- **Văn bản giải thích, hướng dẫn (Interpretations & Guidance):** Nghị định, thông tư hoặc án lệ hướng dẫn cụ thể cách hiểu điều khoản.

Nếu dùng đồ thị phẳng thông thường (Flat Knowledge Graph), các nút tình tiết và nút nguyên tắc pháp lý bị đánh đồng mức độ ưu tiên, dẫn đến hiện tượng mô hình truy xuất lan man, lấy các khái niệm quá trừu tượng hoặc các chi tiết vụn vặt không liên quan trực tiếp đến quan hệ pháp luật tranh chấp. Hơn nữa, việc giao toàn quyền cho một LLM duy nhất vừa truy xuất, vừa lập luận, vừa kết luận thường dẫn đến hiện tượng "tự biên tự diễn" (hallucination) mà không có khâu kiểm soát chéo.

## 2. Kiến trúc của LegalGraphRAG

### 2.1. Đồ thị pháp lý phân cấp (Hierarchical Legal Graph)
Đồ thị được xây dựng với ba tầng tri thức:
1. **Tầng tình tiết (Instance / Case Level):** Chứa các thực thể, hành vi và quan hệ cụ thể của các vụ việc tiền lệ hoặc hồ sơ thực tế.
2. **Tầng điều khoản quy phạm (Statutory Provision Level):** Mô hình hóa cấu trúc văn bản luật (Bộ luật → Chương → Điều → Khoản/Điểm) cùng các mối quan hệ dẫn chiếu, sửa đổi, hướng dẫn giữa các văn bản.
3. **Tầng nguyên lý / Khái niệm pháp lý (Legal Principle / Concept Level):** Các định nghĩa pháp lý trừu tượng (ví dụ: "quan hệ lao động", "người sử dụng lao động", "lỗi cố ý"), đóng vai trò cầu nối định hướng tìm kiếm khi câu hỏi chưa chỉ định rõ điều khoản cụ thể.

### 2.2. Cơ chế Đa tác tử cho Suy luận Đáng tin cậy
Khung suy luận vận hành theo quy trình phối hợp 3 tác tử:
- **Tác tử Researcher:** Tiếp nhận câu hỏi và dữ kiện vụ việc, thực hiện duyệt đồ thị phân cấp để thu thập đường dẫn chứng cứ (evidence paths) và các ứng viên điều luật liên quan.
- **Tác tử Auditor:** Đóng vai trò cổng kiểm soát chất lượng (quality gate). Auditor kiểm tra chéo từng điều luật ứng viên với văn bản pháp luật gốc: Điều luật có thực sự áp dụng cho đối tượng này không? Có mâu thuẫn hoặc thiếu điều kiện tiên quyết không? Chỉ những chứng cứ vượt qua thẩm định mới được gắn nhãn `VERIFIED`.
- **Tác tử Adjudicator:** Nhận tập chứng cứ đã xác minh từ Auditor, thực hiện lập luận tổng hợp (subsumption) để trả lời câu hỏi pháp lý và viện dẫn căn cứ minh bạch.

## 3. Kết quả Thực nghiệm

Các thí nghiệm được tiến hành trên các tập dữ liệu chuẩn về suy luận và phán quyết pháp lý:
- LegalGraphRAG đạt điểm vượt trội về độ chính xác xác định điều luật (Article Prediction) và kết quả phán quyết (Judgment Prediction) so với:
  - Standard RAG (BM25, Dense Retriever);
  - Standard GraphRAG (Microsoft GraphRAG);
  - Các LLM thương mại mạnh chạy zero-shot/few-shot (GPT-4, Claude).
- Đánh giá của chuyên gia luật khẳng định: Lập luận do LegalGraphRAG sinh ra có tính thuyết phục cao, loại bỏ hoàn toàn các trích dẫn "ma" (hallucinated citations) nhờ vai trò thẩm định độc lập của Auditor.

## 4. Bài học và Ý nghĩa đối với Đề tài Legal RAG Lao động Việt Nam

1. **Cấu trúc phân cấp và Đồ thị quan hệ:** Rất tương đồng với hướng đi của đề tài (mô hình hóa từ Document → Chapter → Article → Clause/Point và các quan hệ dẫn chiếu, hướng dẫn thi hành).
2. **Mô hình Auditor thẩm định chứng cứ:** Đề tài của chúng ta thiết kế `Evidence-set selector` và bộ thẩm định tất định/NLI (Deterministic & Semantic Verifier) trước khi sinh câu trả lời. Sự phân tách giữa "tìm kiếm ứng viên" (Candidate Generation) và "thẩm định chứng cứ" (Evidence Verification) của LegalGraphRAG củng cố tính đúng đắn cho kiến trúc đã đề ra.
