# Cải thiện truy xuất văn bản pháp luật tiếng Việt bằng dữ liệu tổng hợp

---
source_pdf: "12_Vietnamese_Legal_Retrieval_Synthetic_Data.pdf"
pages: 15
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên dataset, mô hình và số liệu."
---

## Tóm tắt

Công trình giải quyết thiếu dữ liệu truy xuất pháp luật tiếng Việt bằng cách dùng Llama 3-70B sinh query từ các đoạn văn bản luật. Từ hơn 140 nghìn passage, nhóm tạo hơn 620 nghìn query, lọc còn **507.152 cặp query–passage**. Dữ liệu được dùng để pretrain và fine-tune bi-encoder và ColBERT, kết hợp hard-negative mining và CoT-MAE. Bài báo cũng giới thiệu benchmark **TVPL** với 165.334 query train, 10.000 query test và corpus 224.006 passage.

## 1. Vấn đề dữ liệu

Dense retriever cần nhiều cặp query–document, nhưng dữ liệu pháp lý tiếng Việt có nhãn rất ít. Dịch MS MARCO hoặc SQuAD sang tiếng Việt giúp tăng quy mô nhưng không phản ánh thuật ngữ, cấu trúc và độ dài của văn bản luật. Vì vậy, nhóm tác giả sinh query trực tiếp từ corpus pháp lý.

## 2. Thu thập và chia passage

Nguồn chính là thuvienphapluat.vn, gồm luật, nghị định, thông tư, nghị quyết, pháp lệnh, quyết định và Hiến pháp. Khi tách văn bản, pipeline giữ lại cấu trúc phân cấp như chương, mục, điều và khoản. Mỗi passage kèm metadata về lĩnh vực, tiêu đề, header và nội dung.

Quá trình tạo ra **143.261 passage**. Việc giữ header rất quan trọng vì cùng một khoản có thể không rõ nghĩa nếu tách khỏi tên điều hoặc văn bản.

## 3. Sinh query tổng hợp

Llama 3-70B được chọn vì năng lực đa ngôn ngữ và tiếng Việt tốt. Prompt trực tiếp “hãy tạo câu hỏi” thường sinh query lặp hoặc không liên quan. Thiết kế tốt hơn yêu cầu mô hình:

1. xác định 1–5 khía cạnh khác nhau trong passage;
2. tạo một câu hỏi cho từng khía cạnh;
3. tránh từ chỉ xuất như “văn bản này”, “điều trên”;
4. tạo câu hỏi có thể được passage trả lời.

Kết quả ban đầu là hơn 620 nghìn query từ 140.292 passage.

## 4. Lọc dữ liệu

BGE-M3 được dùng để kiểm tra khả năng truy xuất passage gốc. Query chỉ được giữ khi passage nguồn xuất hiện trong top 40 kết quả. Cơ chế này loại nhiều query quá chung, sai hoặc không gắn chặt với passage. Sau lọc, tập tổng hợp có 507.152 query.

Đây là self-filtering dựa trên retriever, nên có nguy cơ thiên lệch theo BGE-M3: query tốt nhưng khó với mô hình này có thể bị loại. Một pipeline nâng cao nên kết hợp nhiều retriever hoặc kiểm tra bằng cross-encoder/LLM.

## 5. Hard-negative mining

Negative ngẫu nhiên thường quá dễ. Nhóm khai thác các passage được retriever xếp hạng cao nhưng không phải passage nguồn làm hard negatives. Chúng gần về từ vựng hoặc chủ đề, buộc mô hình học phân biệt tinh hơn.

Trong pháp luật, hard negative có thể là:

- điều cùng chủ đề nhưng khác đối tượng;
- điều quy định nghĩa vụ thay vì xử phạt;
- văn bản cùng thuật ngữ nhưng khác lĩnh vực;
- phiên bản cũ của cùng điều khoản.

## 6. TVPL benchmark

TVPL gồm:

- 165.334 query train;
- 10.000 query test;
- 224.006 legal passages.

Bộ dữ liệu được lấy từ bài hỏi đáp pháp lý và passage trong kho luật. Quy mô lớn hơn nhiều benchmark tiếng Việt trước, cho phép đánh giá retrieval trong không gian ứng viên thực tế.

Các dataset huấn luyện khác gồm MS MARCO, SQuAD 2.0 được dịch sang tiếng Việt và 80% train của Legal Zalo 2021. Phần còn lại của ZaloLegal và Zalo Wikipedia QA được dùng để đánh giá in-domain/out-of-domain.

## 7. Mô hình

### 7.1. Bi-encoder

Query và passage được encode riêng; similarity được tính nhanh. Bi-encoder phù hợp first-stage retrieval trên corpus lớn.

### 7.2. ColBERT

ColBERT giữ biểu diễn token-level và dùng late interaction, thường chính xác hơn bi-encoder nhưng tốn index và tính toán hơn.

### 7.3. CoT-MAE

Query-as-context CoT-MAE được dùng ở giai đoạn pretraining để cải thiện representation. Kết hợp dữ liệu tổng hợp với pretraining giúp mô hình học cả ngôn ngữ pháp lý và quan hệ query–passage.

## 8. Kết quả

Các thí nghiệm cho thấy dữ liệu tổng hợp cải thiện retrieval cho cả bi-encoder và ColBERT. CoT-MAE tiếp tục tăng hiệu quả. Kết hợp pretraining chuyên miền, synthetic query và hard-negative fine-tuning cho kết quả tốt hơn huấn luyện chỉ bằng dữ liệu dịch hoặc dữ liệu nhỏ.

Tác động không đồng đều giữa các benchmark, phản ánh domain shift. Dữ liệu pháp lý giúp mạnh trong legal retrieval nhưng cần phối hợp dữ liệu tổng quát để tránh mất khả năng ngoài miền.

## 9. Hạn chế

Nguồn dữ liệu từ trang tổng hợp tư nhân cần được kiểm tra điều kiện sử dụng và đối chiếu với nguồn chính thức. Query do LLM sinh có thể mang lỗi, quá trực tiếp hoặc lặp cấu trúc. Bộ lọc top-40 phụ thuộc vào retriever. Dữ liệu chưa được thiết kế riêng cho lịch sử hiệu lực và quan hệ liên văn bản.

## 10. Ứng dụng cho đề tài

Phương pháp có thể được chuyển sang luật lao động:

1. chia passage ở cấp khoản/điểm nhưng giữ path và metadata;
2. sinh query đời thường và query chuyên môn;
3. sinh câu hỏi theo mốc thời gian;
4. tạo temporal hard negatives từ phiên bản hết hiệu lực;
5. tạo cross-document negatives từ điều hướng dẫn hoặc điều xử phạt gần nghĩa;
6. fine-tune bi-encoder và ColBERT;
7. đánh giá trên gold temporal retrieval, không chỉ synthetic test.

Một lưu ý quan trọng: synthetic data chỉ nên hỗ trợ pretraining/fine-tuning; benchmark cuối cần được con người xác minh.

## 11. Kết luận

Bài báo chứng minh dữ liệu tổng hợp quy mô lớn là giải pháp khả thi cho retrieval pháp luật tiếng Việt. Quy trình passage preservation, aspect-based prompting, retriever filtering và hard-negative mining là nền tảng tốt để xây retriever miền lao động. Đóng góp mới của đề tài có thể nằm ở query neo thời gian và temporal negatives, thay vì lặp lại synthetic retrieval thông thường.
