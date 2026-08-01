# VLQA: Bộ dữ liệu toàn diện và chất lượng cao cho hỏi đáp pháp luật tiếng Việt

---
source_pdf: "08_VLQA_Vietnamese_Legal_Question_Answering_Dataset.pdf"
pages: 26
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, dataset và metric."
---

## Thông tin công trình

**Tên gốc:** *VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering*  
**Tác giả:** Tan-Minh Nguyen, Hoang-Trung Nguyen, Trong-Khoi Dao, Xuan-Hieu Phan, Ha-Thanh Nguyen và Thi-Hai-Yen Vuong.  
**Năm:** 2025.

## Tóm tắt

VLQA là một tài nguyên quy mô lớn cho Legal Information Retrieval và Legal Question Answering tiếng Việt. Bộ dữ liệu gồm **3.129 câu hỏi pháp lý thực tế** do người dân đặt trên các nền tảng tư vấn công khai. Mỗi câu hỏi được người có chuyên môn rà soát, gắn với các điều luật liên quan trong corpus **59.636 điều luật**, đồng thời có câu trả lời dài. Dữ liệu bao phủ nhiều lĩnh vực của hệ thống pháp luật Việt Nam thay vì chỉ một nhóm câu hỏi thi hoặc một miền hẹp.

Công trình thiết lập baseline cho hai bài toán: truy xuất điều luật và sinh/trích xuất câu trả lời. Các mô hình được so sánh gồm BM25, fastText, BERT/RoBERTa, các mô hình sinh tiếng Việt như BARTPho và ViT5, cùng các LLM như Qwen2.5, Llama 3.1, DeepSeek-V3, GPT-4o và GPT-4o-mini. Kết quả cho thấy dữ liệu thực tế vẫn thách thức cả retrieval lẫn generation; đánh giá tự động cần được bổ sung bằng chuyên gia để đo factuality và completeness.

## 1. Động cơ xây dựng VLQA

Nhiều benchmark pháp lý hiện có tập trung vào câu hỏi thi, yes/no hoặc trích xuất đoạn ngắn. Những dữ liệu này khác đáng kể câu hỏi của người dân, vốn thường:

- dùng ngôn ngữ đời thường;
- thiếu thuật ngữ pháp lý chính xác;
- mô tả tình huống dài và có chi tiết nhiễu;
- cần nhiều điều luật để trả lời;
- đòi hỏi giải thích thay vì chỉ nêu đáp án.

Trong tiếng Việt, thiếu dữ liệu có nhãn là trở ngại lớn cho fine-tune, reranking và đánh giá RAG. VLQA được xây dựng để thu hẹp khoảng trống này bằng câu hỏi thực tế và corpus luật rộng.

## 2. Thành phần dữ liệu

VLQA có ba thành phần chính:

1. **Câu hỏi:** 3.129 câu hỏi của người dùng phổ thông;
2. **Gold legal articles:** các điều luật liên quan được xác minh;
3. **Long-form answers:** câu trả lời giải thích có căn cứ.

Corpus nền gồm 59.636 điều luật trên nhiều lĩnh vực. So với các benchmark nhỏ hoặc chỉ dùng câu hỏi thi, quy mô này tạo ra bài toán retrieval thực tế hơn: hệ thống phải tìm một số ít điều liên quan trong hàng chục nghìn ứng viên.

## 3. Quy trình annotation

Câu hỏi được thu thập từ nền tảng tư vấn pháp lý công khai. Sinh viên luật năm cuối hoặc người có đào tạo pháp lý thực hiện annotation dưới sự giám sát của chuyên gia giàu kinh nghiệm. Quy trình gồm:

- kiểm tra lại câu hỏi;
- xác định các điều luật liên quan;
- chỉnh sửa hoặc bổ sung gold articles;
- rà soát câu trả lời;
- bảo đảm tính chính xác và khả năng kiểm chứng.

Thiết kế này giúp dữ liệu sát nhu cầu thực tế nhưng vẫn có kiểm soát chuyên môn. Tuy nhiên, việc chọn điều luật có thể mang tính phán đoán, đặc biệt khi câu hỏi cần nhiều văn bản hoặc có nhiều cách lập luận hợp lệ.

## 4. Hai nhiệm vụ benchmark

### 4.1. Legal Article Retrieval

Đầu vào là câu hỏi, đầu ra là danh sách điều luật liên quan. Các mô hình gồm lexical retrieval và dense retrieval. Metric được báo cáo ở nhiều giá trị `k`:

- Recall@k;
- Precision@k;
- F2@k, ưu tiên recall;
- MAP@k;
- MRR@k;
- NDCG@k.

Recall được coi trọng vì bỏ sót một căn cứ quan trọng có thể làm câu trả lời thiếu hoặc sai. Tuy nhiên, chỉ tăng `k` sẽ làm recall tăng giả tạo và đưa nhiều nhiễu vào LLM, nên cần theo dõi precision, ranking quality và F2.

### 4.2. Legal Question Answering

Bài toán LQA sử dụng các điều luật và câu hỏi để tạo câu trả lời. Công trình đánh giá:

- extractive QA dựa trên encoder;
- generative QA bằng BARTPho, ViT5;
- LLM mã nguồn mở và thương mại;
- thiết lập có hoặc không có ngữ cảnh truy xuất.

ROUGE và các metric tương đồng được dùng cho đánh giá tự động. Ngoài ra, chuyên gia đánh giá factual accuracy và answer completeness vì một câu trả lời pháp lý có thể diễn đạt khác gold nhưng vẫn đúng, hoặc đạt ROUGE cao nhưng chứa một mệnh đề sai.

## 5. Baseline retrieval

BM25 cung cấp baseline mạnh nhờ khả năng khớp từ khóa, số điều và thuật ngữ pháp lý. Dense retriever có lợi thế với câu hỏi đời thường hoặc paraphrase, nhưng cần dữ liệu huấn luyện và hard negatives phù hợp. Một pipeline thực dụng là:

1. BM25 lấy tập ứng viên lớn;
2. dense model hoặc cross-encoder rerank;
3. giữ top-k đủ recall cho generation.

Trong thí nghiệm supervised, tập ứng viên có thể được thu hẹp từ toàn corpus xuống top 200 kết quả BM25. Mô hình được huấn luyện với positive articles và nhiều negative articles cho mỗi câu hỏi.

## 6. Baseline hỏi đáp

Các encoder như BERT và RoBERTa phù hợp với trích xuất span khi đáp án xuất hiện trực tiếp trong nguồn. BARTPho và ViT5 có thể tổng hợp câu trả lời tự nhiên hơn. LLM như Qwen2.5, Llama 3.1, DeepSeek-V3 và GPT-4o có năng lực diễn giải cao nhưng vẫn có nguy cơ:

- thêm nội dung không được điều luật hỗ trợ;
- bỏ điều kiện hoặc ngoại lệ;
- viện dẫn sai điều;
- trả lời dựa vào tri thức tham số thay vì corpus.

Do đó, hiệu quả RAG phụ thuộc mạnh vào chất lượng retrieval và cơ chế yêu cầu mô hình bám nguồn.

## 7. Những phát hiện quan trọng

VLQA cho thấy Legal QA tiếng Việt không thể được đánh giá chỉ bằng khả năng sinh văn bản lưu loát. Các mô hình hiện đại vẫn gặp khó khi:

- câu hỏi không dùng thuật ngữ trong điều luật;
- gold evidence gồm nhiều điều;
- corpus có nhiều điều gần nghĩa;
- cần kết hợp điều kiện từ nhiều nguồn;
- câu trả lời dài phải giữ factuality trên nhiều mệnh đề.

Dense retrieval và supervised training cải thiện kết quả, nhưng lexical matching vẫn hữu ích. Không có một mô hình duy nhất giải quyết tối ưu mọi dạng câu hỏi, củng cố nhu cầu hybrid retrieval và reranking.

## 8. Hạn chế

VLQA gắn câu hỏi với điều luật, nhưng chưa được thiết kế chuyên cho versioning hoặc point-in-time QA. Một điều luật trong corpus có thể không đủ biểu diễn lịch sử sửa đổi. Benchmark cũng không nhất thiết bao phủ đầy đủ quan hệ điều luật–nghị định–thông tư hoặc các quy định chuyển tiếp.

Nguồn câu hỏi công khai có thể lệch về các vấn đề thường được hỏi và không đại diện đồng đều cho mọi lĩnh vực. Annotation dài hạn cần theo dõi thay đổi pháp luật để gold answer không trở nên lỗi thời.

## 9. Giá trị đối với đề tài luật lao động Việt Nam

VLQA là nguồn nền trực tiếp cho đề tài. Có thể sử dụng theo ba cách:

- làm benchmark ngoài miền hoặc benchmark tổng quát cho retriever;
- lấy nhóm câu hỏi “Labor and Wages” để tạo seed data;
- dùng cấu trúc question–articles–answer làm mẫu annotation.

Đề tài cần mở rộng VLQA bằng các trường:

- `query_time`;
- `gold_version_ids`;
- `effective_from`, `effective_to`;
- loại quan hệ liên văn bản;
- độ sâu multi-hop;
- `requires_abstention`;
- nhãn temporal contrast.

Như vậy, VLQA là baseline mạnh nhưng không thay thế benchmark temporal chuyên biệt.

## 10. Kết luận

VLQA cung cấp tập câu hỏi thực tế, corpus lớn, gold articles và câu trả lời dài có kiểm chứng. Đây là một trong các tài nguyên quan trọng nhất để phát triển Legal IR và Legal QA tiếng Việt. Đối với hệ thống RAG luật lao động, công trình cung cấp quy trình annotation, baseline và metric; phần đóng góp mới nên tập trung vào cấu trúc hạt mịn, liên văn bản và hiệu lực thời gian.
