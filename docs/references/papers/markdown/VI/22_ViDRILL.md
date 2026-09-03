# ViDRILL: Khung Truy Xuất Đa Giai Đoạn Cho Tìm Kiếm Văn Bản Pháp Luật Việt Nam

---
source_pdf: "22_ViDRILL.pdf"
pages: 7
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích chi tiết pipeline truy xuất hai tầng (sparse + dense + cross-encoder rerank) trên benchmark VLSP 2025 DRiLL."
---

## Thông tin công trình

**Tên gốc:** *ViDRILL: A Multi-Stage Retrieval Framework for Vietnamese Legal Document Search*  
**Tác giả:** Dien X. Tran, Tai D. Truong, Kien C. Nguyen (Trường Đại học Công nghiệp TP. Hồ Chí Minh - IUH).  
**Nơi công bố:** VLSP 2025 Workshop (Vietnamese Language and Speech Processing), DRiLL Shared Task.  
**Thành tích:** Top-5 hệ thống xuất sắc nhất tại cuộc thi chính thức VLSP 2025 DRiLL.

## Tóm tắt

Truy xuất thông tin pháp lý (Legal Information Retrieval - LIR) trong tiếng Việt vẫn còn ít được khai phá dù nhu cầu về các hệ thống xử lý ngôn ngữ tự nhiên pháp luật thông minh ngày càng gia tăng. Bài báo giới thiệu **ViDRILL**, một khung truy xuất đa giai đoạn (multi-stage retrieval framework) được thiết kế đặc thù cho bài toán truy xuất điều luật tiếng Việt tại cuộc thi **VLSP 2025 DRiLL**.

Giải pháp tích hợp truy xuất thưa (sparse) và truy xuất dày (dense) cùng với giai đoạn tái xếp hạng ngữ nghĩa (semantic re-ranking):
- **BM25:** Cung cấp baseline từ vựng mạnh mẽ để bắt chính xác các thuật ngữ pháp lý.
- **Multilingual Embeddings (E5-Instruct, GTE):** Nắm bắt sự tương đồng ngữ nghĩa sâu sắc giữa câu hỏi tự nhiên và điều khoản luật.
- **Cross-Encoder Re-ranker (BGE-rerank):** Tinh chỉnh và tái sắp xếp danh sách ứng viên đạt độ chuẩn xác cao.

Nhằm tăng cường hiệu quả huấn luyện, nhóm tác giả đưa vào **chiến lược phân đoạn hai cấp (dual-level chunking)** và **cơ chế lấy mẫu negative khó (hard negative sampling)** được dẫn dắt bởi các mô hình tiền huấn luyện. Kết quả thực nghiệm chính thức trên bảng xếp hạng khẳng định ViDRILL lọt vào Top-5 hệ thống hàng đầu, chứng minh tính hiệu quả vượt trội của việc kết hợp độ chính xác từ vựng, truy xuất ngữ nghĩa và cross-encoder reranker cho văn bản pháp lý tiếng Việt phức tạp.

**Từ khóa:** Legal Information Retrieval, Multi-Stage Retrieval, BM25, Cross-Encoder, BGE-reranker, Hard Negative Sampling, VLSP 2025 DRiLL.

## 1. Thách thức trong Truy xuất Văn bản Pháp luật Tiếng Việt

Truy xuất điều luật từ ngôn ngữ tự nhiên tại Việt Nam đối mặt với ba rào cản lớn:
1. **Độ lệch từ vựng (Vocabulary mismatch):** Người dân dùng từ ngữ đời thường (ví dụ: "bị đuổi việc không lý do"), trong khi luật quy định bằng thuật ngữ chuẩn tắc (ví dụ: "đơn phương chấm dứt hợp đồng lao động trái pháp luật"). BM25 đơn thuần thường thất bại khi không có từ khóa trùng khớp.
2. **Cấu trúc điều khoản dài và quan hệ chéo:** Một điều luật thường gồm nhiều khoản quy định các trường hợp loại trừ hoặc điều kiện tiên quyết khác nhau.
3. **Chi phí tính toán:** Không thể chạy cross-encoder trên toàn bộ kho dữ liệu hàng chục nghìn điều luật vì tốc độ quá chậm.

## 2. Kiến trúc Pipeline ViDRILL

ViDRILL giải quyết bài toán thông qua quy trình 3 bước chặt chẽ:

```text
Truy vấn người dùng (User Query)
        │
        ├──► BM25 (Sparse Retrieval) ────────────┐
        │                                         ▼
        └──► E5-Instruct / GTE (Dense Retrieval) ─► Hợp nhất ứng viên (Top-K)
                                                           │
                                                           ▼
                                                BGE Cross-Encoder Reranker
                                                           │
                                                           ▼
                                                Danh sách điều luật xếp hạng cuối
```

### 2.1. Chiến lược Phân đoạn Hai Cấp (Dual-Level Chunking)
- Để tránh mất ngữ cảnh khi cắt nhỏ văn bản, ViDRILL xây dựng chunking ở cả hai cấp:
  - Cấp Điều (Article level): Giữ nguyên toàn bộ nội dung điều luật kèm tiêu đề.
  - Cấp Đoạn/Khoản có gắn tiêu đề văn bản cha: Mỗi đoạn con luôn được gắn thêm tên văn bản và tên chương nhằm giúp mô hình embedding hiểu rõ phạm vi điều chỉnh.

### 2.2. Khai Phá Hard Negatives (Hard Negative Mining)
Khi huấn luyện bộ xếp hạng (reranker), ViDRILL không dùng negative ngẫu nhiên (random negatives) mà khai thác các **hard negatives**:
- Lấy các điều luật có điểm BM25 hoặc điểm dense embedding cao (rất giống câu hỏi về mặt từ vựng hoặc ngữ nghĩa) nhưng không phải là điều luật áp dụng cho tình huống.
- Việc học cách phân biệt giữa positive thật và hard negative giúp cross-encoder đạt độ nhạy bén rất cao trước các trường hợp nhập nhằng.

### 2.3. Tái Xếp Hạng bằng Cross-Encoder
Sử dụng `BAAI/bge-reranker-large` và các biến thể tinh chỉnh. Cross-encoder nhận đầu vào là cặp `(Query, Document)` và cho các token chú ý chéo (cross-attention) toàn diện, khắc phục hoàn toàn hiện tượng mất mát thông tin của bi-encoder.

## 3. Kết quả Thực nghiệm trên VLSP 2025 DRiLL

- Thử nghiệm cho thấy:
  - BM25 đơn lẻ đạt F2 khoảng 0.58–0.62.
  - Dense Retriever (E5/GTE) đơn lẻ đạt F2 khoảng 0.65–0.68.
  - Kết hợp Hybrid (BM25 + Dense) đẩy F2 lên trên 0.72.
  - Sau khi áp dụng BGE Cross-Encoder Reranker với hard negative mining, điểm số nhảy vọt lên top đầu cuộc thi (F2 > 0.78), đưa ViDRILL vào **Top-5** của toàn bộ giải đấu.

## 4. Giá trị Kế thừa và Ứng dụng cho Đề tài Nghiên cứu

1. **Khẳng định vai trò của BGE Reranker:** Đề cương nghiên cứu của chúng ta lựa chọn cố định `BAAI/bge-reranker-v2-m3` làm mô-đun reranker (Mục 4.5.4 Proposal). Kết quả thực nghiệm của ViDRILL minh chứng đây là lựa chọn tối ưu hàng đầu hiện nay cho tiếng Việt.
2. **Kỹ thuật Dual-level chunking và Hard Negative Mining:** Khẳng định tầm quan trọng của việc chuẩn bị dữ liệu huấn luyện contrastive fine-tuning cho retriever $P1$ bằng hard negatives (semantic, structural, relational).
