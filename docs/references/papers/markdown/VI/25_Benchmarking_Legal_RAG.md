# Đánh Giá Benchmark Legal RAG: Triển Vọng và Giới Hạn Của Khảo Sát Luật Thành Văn Bằng AI

---
source_pdf: "25_Benchmarking_Legal_RAG.pdf"
pages: 25
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích chi tiết benchmark LaborBench trên luật bảo hiểm thất nghiệp và các sai lầm cốt lõi của RAG pháp lý từ Đại học Stanford."
---

## Thông tin công trình

**Tên gốc:** *Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys*  
**Tác giả:** Mohamed Afane, Emaan Hariri, Derek Ouyang, Daniel E. Ho (Trường Luật Đại học Stanford - Stanford Law School).  
**Nơi công bố:** Công trình nghiên cứu Stanford RegLab, 2026 (25 trang).  
**Lĩnh vực nghiên cứu:** Khảo sát luật thành văn (Statutory Surveys), **Luật Lao động & Bảo hiểm Thất nghiệp (Unemployment Insurance - UI)**.  
**Bộ benchmark sử dụng:** LaborBench (xây dựng dựa trên kết quả khảo sát thủ công kéo dài nhiều tháng của các luật sư thuộc Bộ Lao động Hoa Kỳ - US Department of Labor).

## Tóm tắt

Retrieval-Augmented Generation (RAG) mang lại tiềm năng to lớn cho trí tuệ nhân tạo trong ngành luật, nhưng các bộ benchmark đánh giá có hệ thống vẫn còn rất khan hiếm. Nghiên cứu trước đây đã giới thiệu **LaborBench** nhằm đánh giá các mô hình RAG dựa trên "sự thật nền" (ground truth) thu thập từ cuộc khảo sát thủ công, toàn diện kéo dài nhiều tháng của các luật sư thuộc Bộ Lao động Hoa Kỳ (DOL) đối với toàn bộ các đạo luật về bảo hiểm thất nghiệp tại tất cả các bang của Mỹ. Kết quả trước đây cho thấy các hệ thống RAG tiêu chuẩn hoạt động rất kém (chỉ đạt 70% độ chính xác trên các nhiệm vụ Boolean).

Trong nghiên cứu này, nhóm tác giả Stanford đánh giá ba công cụ mới nổi:
1. **STARA (Statutory Research Assistant):** Công cụ nghiên cứu luật thành văn chuyên biệt do nhóm phát triển;
2. **Westlaw AI:** Nền tảng pháp lý thương mại hàng đầu của Thomson Reuters;
3. **Lexis+ AI:** Nền tảng pháp lý thương mại hàng đầu của LexisNexis.

Nghiên cứu mang lại 5 đóng góp chính:
1. Chứng minh STARA đạt bước nhảy vọt về hiệu năng, nâng độ chính xác lên **83%**;
2. Phát hiện các nền tảng thương mại lớn hoạt động rất đáng thất vọng: **Westlaw AI chỉ đạt 58%**, **Lexis+ AI chỉ đạt 64%**, thậm chí kém hơn cả một pipeline RAG tiêu chuẩn mã nguồn mở;
3. Thực hiện phân tích lỗi toàn diện, đối chiếu chi tiết đầu ra với kết quả của luật sư DOL, chỉ ra hai nhóm lỗi lớn: **Lỗi lập luận (reasoning errors)** — như nhầm lẫn giữa các khái niệm pháp lý lân cận, hiểu sai các trường hợp ngoại lệ quy định trong luật; và **Lỗi truy xuất (retrieval failures)** — bỏ sót các điều khoản luật liên quan cốt lõi;
4. Phát hiện bất ngờ: Rất nhiều "lỗi" của AI thực chất lại là do **các luật sư con người của Bộ Lao động bỏ sót trong quá trình khảo sát thủ công**. Sau khi hiệu đính lại ground truth, độ chính xác thực tế của STARA đạt tới **92%**;
5. Đề xuất các nguyên tắc thiết kế cụ thể làm kim chỉ nam để xây dựng các hệ thống Legal RAG có khả năng nghiên cứu luật đa thẩm quyền chính xác và tin cậy.

**Từ khóa:** Legal RAG, Statutory Surveys, LaborBench, Unemployment Insurance, Legal Reasoning, Westlaw AI, Lexis+ AI, Stanford RegLab.

## 1. Bối cảnh và Thách thức trong Khảo Sát Luật Thành Văn (Statutory Survey)

Khảo sát luật thành văn là nhiệm vụ pháp lý điển hình: Trả lời một câu hỏi pháp lý thống nhất trên toàn bộ các bộ luật (ví dụ: *"Điều kiện về thời gian đóng bảo hiểm tối thiểu để được hưởng trợ cấp thất nghiệp tại từng bang là gì?"*).
Nhiệm vụ này cực kỳ khó đối với AI vì:
- **Tính đa tầng và phân tán:** Câu trả lời không nằm trọn vẹn trong một điều luật duy nhất mà chia thành điều kiện chung, các trường hợp ngoại lệ (exceptions), quy định tính toán và các định nghĩa chuyên biệt.
- **Dẫn chiếu phức tạp:** Điều khoản này loại trừ điều khoản khác hoặc dẫn chiếu sang một đạo luật riêng biệt.
- **Rủi ro ảo giác pháp lý:** Các công cụ thương mại thường có xu hướng "tự tin khẳng định" ngay cả khi câu trả lời thiếu cơ sở văn bản.

## 2. Kết quả Thực nghiệm So sánh

| Hệ thống | Độ chính xác (Accuracy) | Ghi chú đánh giá |
| :--- | :---: | :--- |
| **Westlaw AI** | 58% | Thất bại nặng ở việc nắm bắt các điều khoản ngoại lệ, hallucination cao |
| **Lexis+ AI** | 64% | Thường xuyên bỏ sót các sửa đổi luật gần nhất |
| **Standard Baseline RAG** | 70% | RAG phẳng dùng embedding thông thường |
| **STARA (Đề xuất)** | **83%** | Pipeline chuyên miền với retrieval nhận biết cấu trúc |
| **STARA (Sau khi hiệu đính lỗi con người)** | **92%** | Phát hiện nhiều điểm luật sư DOL bỏ sót |

Kết quả này là một hồi chuông cảnh báo: Các giải pháp thương mại đắt đỏ (Westlaw, Lexis) chưa hề giải quyết được bài toán căn bản của RAG pháp lý do vẫn phụ thuộc vào truy xuất văn bản phẳng và thiếu cơ chế kiểm soát cấu trúc quy phạm.

## 3. Phân tích Các Chế Độ Lỗi Điển Hình trong Legal RAG

Nhóm tác giả phân loại các lỗi của RAG thành:
1. **Lỗi Truy xuất (Retrieval Failures):**
   - Không tìm được điều khoản liên quan do từ vựng câu hỏi không trùng với ngôn ngữ lập pháp cổ điển.
   - Bỏ sót các điều khoản quy định về định nghĩa hoặc ngoại lệ nằm ở các chương khác trong cùng đạo luật.
2. **Lỗi Lập luận (Reasoning Errors):**
   - Nhầm lẫn khái niệm: Ví dụ nhầm giữa "disqualification" (mất quyền hưởng) và "ineligibility" (chưa đủ điều kiện hưởng).
   - Đảo ngược ngoại lệ: Không nhận ra một mệnh đề "Trừ trường hợp..." phủ định lại quy tắc chung ở đầu điều luật.

## 4. Giá trị Đóng góp Trực tiếp cho Đề tài Legal RAG Lao động Việt Nam

1. **Minh chứng trên đúng lĩnh vực Bảo hiểm Thất nghiệp (BHTN):**
   Đề tài của chúng ta chọn 3 cụm trọng tâm gồm Hợp đồng lao động, Bảo hiểm xã hội và **Bảo hiểm thất nghiệp**. Việc bài báo của Stanford phân tích sâu sắc cấu trúc luật bảo hiểm thất nghiệp (với các điều kiện hưởng, thời gian đóng, trường hợp loại trừ) khẳng định tầm quan trọng chiến lược và tính thời sự quốc tế của đề tài.
2. **Bài học về cấu trúc ngoại lệ và liên văn bản:** Hệ thống RAG bắt buộc phải duyệt được đồ thị dẫn chiếu (`cross_document`) và không được cắt đứt các điều khoản ngoại lệ ra khỏi điều khoản nguyên tắc chung.
3. **Cảnh báo về Ground Truth thủ công:** Ngay cả chuyên gia luật cũng có thể bỏ sót điều khoản khi làm benchmark; do đó việc đối soát đa nguồn (tam giác nguồn: VBPL, Công báo, Pháp điển) trong pipeline của chúng ta là cực kỳ xác đáng.
