# Tính Đúng Đắn Không Phải Là Tính Trung Thực Trong Phân Bổ Nguồn Của Hệ Thống RAG

---
source_pdf: "29_Correctness_is_not_Faithfulness_ICTIR.pdf"
pages: 11
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích sâu sự khác biệt giữa Citation Correctness và Citation Faithfulness phục vụ kiểm thử và đánh giá Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *Correctness is not Faithfulness in Retrieval Augmented Generation Attributions*  
**Tác giả:** Jonas Wallat, Maria Heuss, Maarten de Rijke, Avishek Anand (Trung tâm Nghiên cứu L3S, Đại học Amsterdam, Đại học Công nghệ Delft).  
**Nơi công bố:** ICTIR 2025 (ACM SIGIR International Conference on the Theory of Information Retrieval).  
**Bản in:** Bản xuất bản chính thức tại ICTIR 2025 (khác với bản thảo arXiv trước đó).

## Tóm tắt

Các mô hình ngôn ngữ lớn (LLM) đã làm thay đổi hoàn toàn cách tìm kiếm và tương tác thông tin, nhưng xu hướng ảo giác (hallucination) của chúng tiềm ẩn rủi ro nghiêm trọng. Mặc dù hệ thống Retrieval Augmented Generation (RAG) kèm trích dẫn nguồn được coi là giải pháp cứu cánh cho phép người dùng kiểm chứng câu trả lời, các phương pháp đánh giá hiện nay hầu như chỉ tập trung vào **Tính đúng đắn của trích dẫn (Citation Correctness)** — tức là tài liệu được trích dẫn có hỗ trợ/chứng minh cho khẳng định tương ứng hay không.

Bài báo chứng minh rằng điều này là chưa đủ và giới thiệu khái niệm then chốt: **Tính trung thực của trích dẫn (Citation Faithfulness)** — tức là việc mô hình dựa vào tài liệu trích dẫn là có thực chất hay chỉ là sự **hợp lý hóa sau (post-rationalization)** nhằm hợp thức hóa tri thức tham số đã có sẵn trong mô hình.

Đóng góp của nghiên cứu gồm ba phần:
1. Xác lập các khái niệm nhất quán về phân bổ nguồn (attribution) và định nghĩa tường minh khái niệm *citation faithfulness*;
2. Đề xuất các tiêu chuẩn (desiderata) cho trích dẫn vượt ra ngoài tính đúng đắn và độ chính xác thông thường để xây dựng hệ thống đáng tin cậy;
3. Thiết kế phương pháp thực nghiệm phát hiện hiện tượng hợp lý hóa sau (post-rationalization).

Kết quả thực nghiệm chỉ ra rằng các vấn đề hợp lý hóa sau diễn ra rất phổ biến: **có tới 57% trích dẫn thiếu tính trung thực**. Hiện tượng này phá vỡ độ tin cậy của việc phân bổ nguồn và dẫn đến việc người dùng đặt niềm tin mù quáng vào hệ thống. Bài báo nhấn mạnh rằng cả *citation correctness* và *citation faithfulness* đều phải được đưa vào quy trình đánh giá bắt buộc khi triển khai LLM trong các ứng dụng truy xuất thông tin quan trọng.

**Từ khóa:** Retrieval-Augmented Generation, Citation Faithfulness, Post-rationalization, Citation Correctness, Attribution, ICTIR 2025.

## 1. Vấn đề Cốt lõi: Correctness đối lập Faithfulness

Để hiểu rõ rủi ro, bài báo phân biệt rạch ròi hai khái niệm:

- **Citation Correctness (Tính đúng đắn của trích dẫn):**
  Một thuộc tính khách quan, độc lập với cơ chế sinh của mô hình. Trích dẫn được coi là *correct* nếu tài liệu được dẫn chứng $D$ có chứa thông tin logic suy ra mệnh đề $S$ trong câu trả lời (tức là $D \models S$).
- **Citation Faithfulness (Tính trung thực của trích dẫn):**
  Một thuộc tính nội tại phản ánh tiến trình sinh nhận thức của mô hình. Trích dẫn được coi là *faithful* nếu và chỉ nếu mô hình **thực sự đọc và rút trích thông tin từ tài liệu $D$** để đưa ra mệnh đề $S$.

Nếu mô hình vốn đã ghi nhớ một thông tin từ trước (trong trọng số tham số pre-training), khi nhận được câu hỏi, nó tự sinh ra mệnh đề $S$ từ trí nhớ, sau đó quét qua tài liệu truy xuất và gán bừa một nhãn trích dẫn `[1]` vào một đoạn có nhắc đến các thực thể đó. Lúc này, trích dẫn có thể vẫn "đúng" (correct theo NLI) nhưng hoàn toàn "không trung thực" (unfaithful/post-rationalized).

## 2. Vì sao Post-Rationalization Nguy hiểm trong Pháp luật?

Trong các lĩnh vực rủi ro cao như y tế hay pháp luật, hiện tượng hợp lý hóa sau tạo ra ảo tưởng an toàn chết người:
- Khi tài liệu pháp luật được truy xuất chứa một ngoại lệ hoặc một điều kiện mới sửa đổi mà mô hình chưa được pre-train, mô hình sẽ phớt lờ nội dung tài liệu và trả lời theo thói quen tham số cũ, nhưng vẫn đính kèm trích dẫn đến tài liệu mới.
- Người dùng (luật sư, thẩm phán, công dân) nhìn thấy số điều trích dẫn chính xác thì tin rằng câu trả lời được rút ra từ văn bản đó, trong khi thực chất nội dung câu trả lời bị sai lệch hoàn toàn so với tinh thần của điều luật mới.

## 3. Phương pháp Kiểm thử Thực nghiệm

Để đo lường tính trung thực, nhóm tác giả sử dụng phương pháp **can thiệp nhiễu phản thực tế (counterfactual perturbation)**:
- Thay đổi có kiểm soát các số liệu, tên thực thể hoặc quy tắc trong tài liệu ngữ cảnh được đưa vào (retrieved context).
- Nếu mô hình có tính trung thực (faithful), câu trả lời bắt buộc phải thay đổi theo sự can thiệp của tài liệu ngữ cảnh.
- Nếu câu trả lời của mô hình vẫn bám chặt vào tri thức tham số ban đầu và phớt lờ tài liệu can thiệp, nhưng vẫn gán trích dẫn vào tài liệu đó, đó là bằng chứng xác thực của **post-rationalization**.

Kết quả đo đạc trên các mô hình RAG cho thấy tỷ lệ trích dẫn thiếu trung thực lên tới 57%.

## 4. Bài học và Ứng dụng cho Đề tài Legal RAG Lao động Việt Nam

1. **Cơ sở cho 6 phép thử Perturbation trong Proposal:**
   Bài báo này cung cấp căn cứ học thuật trực tiếp cho thiết kế thực nghiệm tại **Mục 4.8.2 của Proposal** (6 phép thử perturbation: thay đổi mốc thời gian, sửa số ngày báo trước, can thiệp điều kiện hưởng trợ cấp thất nghiệp...). Nếu hệ thống RAG không thay đổi kết luận theo văn bản sửa đổi được nạp vào, hệ thống đó đã bị nhiễm lỗi post-rationalization.
2. **Không đánh giá RAG chỉ bằng NLI thông thường:** Phải kết hợp kiểm thử độ nhạy ngữ cảnh (context sensitivity) để đảm bảo câu trả lời phụ thuộc chặt chẽ vào normative evidence được duyệt, chứ không phải do LLM tự nói theo trí nhớ thiên kiến.
