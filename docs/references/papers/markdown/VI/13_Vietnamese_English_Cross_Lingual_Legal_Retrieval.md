# Cải thiện truy xuất chéo ngôn ngữ Việt–Anh cho miền pháp luật và miền tổng quát

---
source_pdf: "13_Vietnamese_English_Cross_Lingual_Legal_Retrieval.pdf"
pages: 12
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên dataset, mô hình và kết quả."
---

## Tóm tắt

Công trình xây dựng tài nguyên truy xuất Việt–Anh cho cả miền tổng quát và pháp luật. Nhóm giới thiệu **VNLAWQC**, **VNSYNLAWQC** và các phiên bản cross-lingual được tạo bằng dịch máy và lọc dữ liệu. Phương pháp đề xuất gồm auxiliary loss và symmetrical training, giúp BGE-M3 fine-tuned cải thiện hơn 10% ở legal retrieval và hơn 3% ở miền tổng quát trong các thiết lập báo cáo.

## 1. Bối cảnh

Trong cross-lingual information retrieval, query và tài liệu nằm ở hai ngôn ngữ khác nhau. Điều này hữu ích khi người dùng hỏi bằng tiếng Việt nhưng nguồn nghiên cứu, án lệ hoặc tài liệu giải thích bằng tiếng Anh. Tiếng Việt chiếm tỷ lệ nhỏ trong dữ liệu pretraining của nhiều embedding model, nên zero-shot CLIR còn hạn chế.

Miền pháp luật khó hơn miền tổng quát vì tài liệu dài, thuật ngữ chuyên biệt và các passage gần nghĩa. Các dataset Wikipedia hoặc web QA không đại diện đầy đủ cho thách thức này.

## 2. Dữ liệu

### 2.1. VNLAWQC

VNLAWQC gồm các cặp query–passage pháp luật tiếng Việt được khai thác từ Vietnamese Law Library. Văn bản được làm sạch HTML, chuẩn hóa Unicode, dấu tiếng Việt và cách viết các thuật ngữ như “Điều”, “Khoản”. Một query có thể liên kết nhiều passage khi câu trả lời dẫn nhiều điều.

### 2.2. VNSYNLAWQC

VNSYNLAWQC là tập query tổng hợp do LLM sinh để tăng dữ liệu. Pipeline lọc các query không đủ chất lượng, chẳng hạn passage nguồn không xuất hiện trong top 40 hoặc câu hỏi có từ chỉ xuất như “thông tư này”.

### 2.3. Dataset cross-lingual

Dữ liệu Việt–Anh được tạo bằng mô hình dịch. Các hướng gồm:

- query Việt, passage Anh;
- query Anh, passage Việt;
- dữ liệu đơn ngữ dùng hỗ trợ training.

MinHash được dùng để khử trùng và giảm data leakage giữa train/evaluation.

Các nguồn nền gồm MS MARCO, SQuADv2, ZaloLegal2021 và ZaloWikipediaQA.

## 3. Phương pháp

### 3.1. Symmetrical training

Thay vì chỉ huấn luyện một chiều, mô hình học đồng thời cả query Việt → passage Anh và query Anh → passage Việt. Tính đối xứng giúp không gian embedding cân bằng hơn và giảm việc một ngôn ngữ trở thành “nguồn” còn ngôn ngữ kia chỉ là “đích”.

### 3.2. Auxiliary loss

Auxiliary loss bổ sung tín hiệu để các biểu diễn song ngữ của cùng nội dung gần nhau, đồng thời tách negative passages. Mục tiêu phụ hỗ trợ objective retrieval chính và cải thiện alignment giữa hai ngôn ngữ.

### 3.3. Fine-tune BGE-M3

BGE-M3 là backbone đa ngôn ngữ. Việc fine-tune bằng dữ liệu pháp lý và cross-lingual giúp mô hình thích nghi với thuật ngữ Việt–Anh và tài liệu dài.

## 4. Kết quả

Theo bài báo, mô hình fine-tuned với dữ liệu cross-lingual và phương pháp đề xuất cải thiện:

- hơn 10% trong truy xuất tài liệu pháp luật;
- hơn 3% trong miền tổng quát.

Trong ZaloLegal2021 cho thiết lập Việt–Anh, cải thiện gần 3% và đạt kết quả cao nhất trong so sánh tương ứng. Dữ liệu tổng hợp có tác dụng nhưng mức tăng phụ thuộc miền và thiết lập.

Kết quả cho thấy dữ liệu đơn ngữ lớn không đủ để bảo đảm CLIR tốt; cần cặp song ngữ, training đối xứng và loss alignment.

## 5. Hạn chế

Dataset phụ thuộc vào dịch máy nên có thể sai thuật ngữ pháp lý hoặc làm mất sắc thái. Dịch một điều luật không đồng nghĩa có giá trị pháp lý tương đương với bản gốc. Synthetic queries có thể thiên lệch. Việc đánh giá chủ yếu đo retrieval, chưa kiểm tra end-to-end legal answer correctness.

## 6. Giá trị đối với đề tài

Cross-lingual retrieval không phải trục bắt buộc nếu hệ thống chỉ trả lời luật Việt Nam, nhưng có ba ứng dụng:

- truy xuất paper và tài liệu nghiên cứu tiếng Anh cho module hỗ trợ chuyên gia;
- liên kết bản dịch tiếng Anh chính thức hoặc bán chính thức của văn bản Việt Nam;
- domain adaptation embedding bằng dữ liệu song ngữ.

Cần phân biệt rõ nguồn có hiệu lực pháp lý bằng tiếng Việt và bản dịch tham khảo. Citation cuối cùng nên trỏ về văn bản tiếng Việt chính thức, còn tài liệu tiếng Anh chỉ hỗ trợ giải thích hoặc nghiên cứu.

## 7. Kết luận

Công trình cung cấp dataset và phương pháp cho CLIR Việt–Anh trong miền pháp luật. Symmetrical training và auxiliary loss cải thiện alignment đa ngôn ngữ, đặc biệt khi kết hợp dữ liệu pháp lý. Với đề tài, đây là nguồn tham khảo cho embedding adaptation, nhưng không thay thế structure-aware và temporality-aware retrieval trên corpus pháp luật Việt Nam.
