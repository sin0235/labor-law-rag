# Tích Hợp Đồ Thị Tri Thức với RAG Phục Vụ Hỏi Đáp Pháp Luật Việt Nam

---
source_pdf: "20_KG_RAG_Vietnamese_Legal_QA.pdf"
pages: 13
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, lưu giữ kiến trúc đồ thị văn bản luật, hàm xếp hạng lai và kết quả trên miền Luật Lao động Việt Nam phục vụ đề tài nghiên cứu."
---

## Thông tin công trình

**Tên gốc:** *Integrating Knowledge Graph with Retrieval-Augmented Generation for Vietnamese Legal Question Answering*  
**Tác giả:** Vuong T Pham, Minh Phan (Trường Đại học Sài Gòn, TP. Hồ Chí Minh, Việt Nam).  
**Nơi công bố:** DS Journal of Digital Science and Technology, Tập 5, Số 1, tr. 1–13 (Tháng 1–3/2026).  
**DOI:** 10.59232/DST-V5I1P101.  
**Lĩnh vực thực nghiệm:** Luật Giao dịch điện tử, Luật Đất đai và **Luật Lao động Việt Nam**.

## Tóm tắt

Các mô hình ngôn ngữ lớn (LLM) ngày càng được áp dụng rộng rãi cho các hệ thống hỏi đáp tự động, nhưng ứng dụng pháp lý đòi hỏi câu trả lời phải có căn cứ điều khoản rõ ràng và tuyệt đối hạn chế các phát biểu không có chứng cứ. Bài báo đề xuất một khung làm việc tích hợp **Đồ thị Tri thức (Knowledge Graph - KG)** dựa trên ontology với **Retrieval-Augmented Generation (RAG)** dành riêng cho bài toán hỏi đáp pháp luật Việt Nam.

Phương pháp xây dựng một đồ thị tri thức nhận biết văn bản (document-aware KG) bảo toàn toàn vẹn cấu trúc phân cấp của văn bản quy phạm pháp luật Việt Nam:
$$\text{Văn bản} \rightarrow \text{Chương} \rightarrow \text{Mục} \rightarrow \text{Điều} \rightarrow \text{Khoản} \rightarrow \text{Điểm}$$
đồng thời mã hóa các mối quan hệ ngữ nghĩa và quan hệ dẫn chiếu chéo (cross-reference). Quá trình truy xuất nhận biết đồ thị được kết hợp với một hàm xếp hạng lai (hybrid ranking function) cân bằng giữa độ tương đồng ngữ nghĩa (semantic similarity) và độ tin cậy từ cấu trúc đồ thị (graph-derived confidence). Các quy định pháp luật truy xuất được cung cấp cho LLM thông qua mẫu prompt có ràng buộc nhằm sinh câu trả lời kèm trích dẫn điều khoản tường minh.

Thực nghiệm trên ba lĩnh vực pháp luật Việt Nam (Giao dịch điện tử, Đất đai và Lao động) cho thấy hệ thống đạt **độ chính xác câu trả lời 85,7%**, vượt trội so với tìm kiếm từ khóa BM25 (62,3%) và mô hình LLM thuần không dùng RAG (71,5%), đồng thời nâng cao rõ rệt độ chuẩn xác của trích dẫn.

**Từ khóa:** Knowledge Graph, Large Language Models, Legal Question Answering, Ontology, Retrieval-Augmented Generation, Vietnamese NLP, Luật Lao động.

## 1. Động cơ và Thách thức trong Pháp luật Việt Nam

Các hệ thống hỏi đáp pháp luật tại Việt Nam gặp phải các trở ngại đặc thù:
- **Cấu trúc thứ bậc nghiêm ngặt:** Mỗi quy định pháp luật không đứng riêng lẻ mà nằm trong cấu trúc thứ bậc từ Văn bản đến Điểm. Nội dung của một Khoản hoặc Điểm chịu sự chi phối trực tiếp của tiêu đề Điều và tên Chương. RAG thông thường khi cắt nhỏ văn bản (chunking) sẽ làm mất hoàn toàn ngữ cảnh cha này.
- **Mạng lưới dẫn chiếu dày đặc:** Rất nhiều điều khoản trong pháp luật lao động quy định theo kiểu "theo quy định tại Khoản 2 Điều này" hoặc "thực hiện theo quy định của pháp luật về bảo hiểm xã hội". Truy xuất phẳng không thể nhảy theo các liên kết dẫn chiếu này.
- **Nguy cơ sinh trích dẫn ảo:** LLM có xu hướng bịa số điều hoặc ghép nội dung của điều này vào số hiệu của điều khác.

## 2. Kiến trúc Đồ thị Tri thức và Quy trình Xử lý

### 2.1. Bản thể học (Ontology) và Đồ thị Tri thức Pháp luật
Đồ thị biểu diễn hai nhóm nút và quan hệ chính:
1. **Quan hệ cấu trúc thứ bậc:**
   - Các nút đại diện cho: `Document`, `Chapter`, `Section`, `Article`, `Clause`, `Point`.
   - Các cạnh biểu diễn quan hệ chứa đựng: `has_chapter`, `has_article`, `has_clause`, `has_point`. Nhờ đó, mỗi `Clause` hay `Point` luôn truy vết ngược được về `Article` và `Document` chứa nó.
2. **Quan hệ liên văn bản và dẫn chiếu:**
   - Cạnh `refers_to`: Biểu diễn việc một điều khoản dẫn chiếu tới một điều khoản khác cùng văn bản hoặc khác văn bản.
   - Cạnh `defines`: Định nghĩa các thuật ngữ pháp lý.

### 2.2. Hàm Xếp Hạng Lai (Hybrid Ranking)
Khi có câu hỏi, hệ thống tính toán điểm ứng viên kết hợp:
$$S(q, v) = \alpha \cdot S_{\text{semantic}}(q, v) + (1 - \alpha) \cdot S_{\text{graph}}(q, v)$$
Trong đó:
- $S_{\text{semantic}}(q, v)$ là độ tương đồng cosine giữa vector câu hỏi và vector embedding của quy định.
- $S_{\text{graph}}(q, v)$ là điểm số lan truyền trên đồ thị dựa trên mức độ kết nối và độ tin cậy của các nút lân cận.
- $\alpha$ là hệ số cân bằng (thực nghiệm chọn $\alpha \approx 0.6$).

### 2.3. Sinh Câu trả lời có Ràng buộc Trích dẫn
Ngữ cảnh đưa vào LLM được định dạng kèm mã định danh cấu trúc (ví dụ: `[Điều 36, Khoản 1, Điểm b - Bộ luật Lao động 2019]`). Prompt ép buộc mô hình chỉ được trả lời dựa trên các đoạn văn bản được cấp và phải trích dẫn đúng định danh đó sau mỗi luận điểm.

## 3. Kết quả Thực nghiệm

Thử nghiệm trên 3 bộ dữ liệu luật Việt Nam:
- **BM25 baseline:** Độ chính xác 62,3%, thường xuyên bỏ sót các câu hỏi dùng ngôn ngữ đời thường không trùng từ khóa luật.
- **Pure LLM (Zero-shot GPT-3.5/4):** Độ chính xác 71,5%, mắc nhiều lỗi ảo giác và trích dẫn số điều không tồn tại trong luật Việt Nam.
- **Standard Flat RAG:** Độ chính xác 76,8%.
- **KG-RAG (Đề xuất):** Đạt độ chính xác **85,7%**. Đặc biệt trên miền **Luật Lao động**, hệ thống giải quyết xuất sắc các câu hỏi liên quan đến điều kiện đơn phương chấm dứt hợp đồng lao động và chế độ thai sản nhờ truy vết tốt cấu trúc Điều–Khoản.

## 4. Giá trị Tham khảo Trực tiếp cho Đề tài

1. **Khẳng định tính đúng đắn của việc giữ nguyên cấu trúc phân cấp:** Việc mã hóa cấu trúc `Điều → Khoản → Điểm` và truy vết ngược văn bản cha là hoàn toàn tương thích với module `parsing/structure.py` và `chunking/logical_units.py` trong repo của chúng ta.
2. **Bộ dữ liệu đối chiếu:** Nghiên cứu này công bố kết quả trực tiếp trên Luật Lao động Việt Nam năm 2026, cung cấp một cột mốc thực nghiệm giá trị để so sánh đối chứng với các hệ thống B0, C1 và P1 của đề tài.
