# DRiLL tại VLSP 2025: Khung Truy Xuất Hai Giai Đoạn Đơn Giản Cho Truy Xuất Điều Luật Việt Nam

---
source_pdf: "23_DRiLL_VLSP.pdf"
pages: 6
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, mô tả chi tiết pipeline hybrid retrieval kết hợp cross-encoder của đội FPT.AI đạt giải cao tại VLSP 2025 DRiLL."
---

## Thông tin công trình

**Tên gốc:** *DRiLL at VLSP 2025: A Simple Two-Stage Retrieval Framework for Vietnamese Legal Document Retrieval*  
**Tác giả:** Xuan-Duong Hieu, Thanh-Dat Do (FPT.AI - FPT Smart Cloud).  
**Nơi công bố:** VLSP 2025 Workshop, DRiLL Shared Task.  
**Thành tích:** Top-2 Public Test, Top-3 Private Test, Top-2 Post-challenge Evaluation tại VLSP 2025.

## Tóm tắt

Nhiệm vụ chia sẻ DRiLL tại VLSP 2025 nhằm thúc đẩy lĩnh vực Xử lý Ngôn ngữ Tự nhiên Pháp lý tiếng Việt (Vietnamese Legal NLP) thông qua bài toán truy xuất các điều luật liên quan từ một kho ngữ liệu đồ sộ để trả lời các câu hỏi pháp lý. Bài toán đòi hỏi hệ thống phải xác định chính xác những điều luật có chứa thông tin trả lời, vượt qua thách thức về hiểu ngữ nghĩa sâu sắc và yêu cầu thời gian xử lý hiệu quả.

Đội ngũ tác giả từ FPT.AI đề xuất một hệ thống truy xuất hai giai đoạn đơn giản nhưng hiệu quả cao:
1. **Giai đoạn 1 (First Stage):** Sử dụng các phương pháp truy xuất lai (hybrid retrieval), kết hợp giữa kỹ thuật thưa (sparse BM25) và kỹ thuật dày (dense bi-encoder) để thu thập nhanh chóng tập điều luật ứng viên ban đầu từ kho ngữ liệu.
2. **Giai đoạn 2 (Second Stage):** Áp dụng mô hình tái xếp hạng cross-encoder dựa trên các mô hình dạng BERT được tinh chỉnh nhằm sắp xếp lại các ứng viên với độ chính xác cao.

Bên cạnh đó, nhóm nghiên cứu tích hợp cơ chế **phân đoạn dựa trên văn bản (document-based chunking)** để bổ sung tiêu đề văn bản vào từng điều luật, giúp tăng cường độ chính xác ngữ cảnh. Đồng thời, một chiến lược tinh chỉnh reranker kết hợp **khai phá negative khó (hard-negative mining)** được áp dụng. Kết quả thực nghiệm cho thấy hệ thống đạt **Top-2 Public Test, Top-3 Private Test và Top-2 Post-challenge Evaluation**, khẳng định tính thực tế và hiệu năng vượt trội của một pipeline tinh gọn trong điều kiện tài nguyên pháp lý tiếng Việt còn hạn chế.

**Từ khóa:** Legal Document Retrieval, Two-Stage Retrieval, Hybrid Search, Cross-Encoder, Hard-Negative Mining, Document-based Chunking, VLSP 2025 DRiLL.

## 1. Bối cảnh và Bài toán DRiLL

Trong bài toán truy xuất điều luật tiếng Việt:
- Mỗi câu hỏi có thể cần tìm từ 1 đến nhiều điều luật liên quan nằm rải rác ở các văn bản pháp luật khác nhau.
- Các điều khoản luật thường rất ngắn gọn nhưng có tính phụ thuộc ngữ cảnh cao: nếu một điều luật chỉ ghi "Người lao động có quyền sau đây:..." mà không biết điều đó thuộc Bộ luật Lao động hay Luật Cán bộ công chức thì mô hình embedding sẽ dễ bị phân tán.
- Thách thức lớn nhất là sự mất cân bằng giữa tốc độ truy xuất trên toàn corpus và độ chính xác phân loại của mô hình.

## 2. Thiết kế Phương pháp Hai Giai Đoạn

### 2.1. Phân đoạn Văn bản và Giữ Ngữ Cảnh Cha (Document-based Chunking)
Nhóm tác giả nhận thấy việc để nguyên một điều luật mà không có tiêu đề văn bản sẽ làm giảm đáng kể chất lượng vector embedding. Vì vậy, trước khi lập chỉ mục, mỗi điều luật được tiền xử lý theo mẫu:
$$\text{Chunk} = \text{[Tiêu đề văn bản]} + \text{" - "} + \text{[Tiêu đề Điều]} + \text{": "} + \text{[Nội dung Điều]}$$
Kỹ thuật đơn giản này giúp embedding của điều luật luôn mang đầy đủ ngữ cảnh của đạo luật cha, giải quyết triệt để lỗi nhập nhằng giữa các điều luật có từ ngữ tương tự nhau ở các luật khác nhau.

### 2.2. Giai đoạn 1: Truy xuất Ứng viên Lai (Hybrid Retrieval)
- Kết hợp BM25 (độ khớp từ khóa) và mô hình Bi-Encoder tiếng Việt tiền huấn luyện.
- Lấy ra top-$K$ ứng viên (thường $K = 50 \div 100$) để đảm bảo độ bao phủ (Recall cao) với độ trễ thấp.

### 2.3. Giai đoạn 2: Tái Xếp Hạng Cross-Encoder với Hard-Negative Mining
- Huấn luyện mô hình Cross-Encoder (như BGE hoặc PhoBERT/multilingual BERT) bằng cách ghép trực tiếp `[CLS] Query [SEP] Document [SEP]`.
- Áp dụng kỹ thuật Hard-Negative Mining: Lấy các điều luật có điểm BM25/Bi-encoder cao trong top ứng viên nhưng không thuộc ground truth để làm mẫu negative cho bước huấn luyện. Nhờ đó, reranker học được cách nhận biết các bẫy từ vựng mà bi-encoder thường mắc phải.

## 3. Kết quả Thực nghiệm

- Đạt điểm số F2 hàng đầu giải đấu:
  - Top-2 Public Test;
  - Top-3 Private Test;
  - Top-2 Post-challenge.
- Ablation study cho thấy:
  - Bổ sung Document Title vào chunk làm tăng F2 thêm 3,2%.
  - Hard-negative mining cải thiện chất lượng reranker thêm 4,8% so với random negative.

## 4. Bài học Ứng dụng cho Đề tài Legal RAG Lao động

1. **Chuẩn hóa Chunking:** Trong module `chunking/logical_units.py` của chúng ta, việc đính kèm metadata văn bản cha (số hiệu văn bản, tên luật, tên chương) vào từng `provision_version` là hoàn toàn trùng khớp với phát hiện thực nghiệm của FPT.AI tại DRiLL.
2. **Quy trình Huấn luyện Hard Negative:** Chiến lược khai thác hard negatives từ BM25/Dense cung cấp quy trình mẫu chuẩn cho pha fine-tuning retriever $P1$ của đề tài.
