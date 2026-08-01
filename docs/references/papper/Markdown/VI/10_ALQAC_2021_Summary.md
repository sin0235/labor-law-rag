# ALQAC 2021: Tổng kết cuộc thi

---
source_pdf: "10_ALQAC_2021_Summary.pdf"
pages: 5
language: "Tiếng Việt"
translation: "Bản dịch hỗ trợ nghiên cứu từ nội dung PDF đã trích xuất tự động; công thức, mã JSON, tên mô hình và tài liệu tham khảo được giữ nguyên khi cần để bảo toàn tính chính xác."
---

<!-- page 1 -->
## Trang 1

# Tổng kết Cuộc thi ALQAC 2021

Nguyen Ha Thanh1,*, Bui Minh Quan1, Chau Nguyen1, Tung Le1, Nguyen Minh Phuong1,
Dang Tran Binh1, Vuong Thi Hai Yen2, Teeradaj Racharak1, Nguyen Le Minh1, Tran Duc Vu3,
Phan Viet Anh4, Nguyen Truong Son5, Huy Tien Nguyen5, Bhumindr Butr-indr6,
Peerapon Vateekul7, Prachya Boonkwan8

1 Viện Khoa học và Công nghệ Tiên tiến Nhật Bản, Ishikawa, Nhật Bản  
2 Trường Đại học Công nghệ, Đại học Quốc gia Hà Nội, Hà Nội, Việt Nam  
3 Viện Toán Thống kê (ISM), Tokyo, Nhật Bản  
4 Trường Đại học Kỹ thuật Lê Quý Đôn, Hà Nội, Việt Nam  
5 Trường Đại học Khoa học Tự nhiên, Đại học Quốc gia TP. Hồ Chí Minh, TP. Hồ Chí Minh, Việt Nam  
6 Khoa Luật, Đại học Thammasat, Bangkok, Thái Lan  
7 Đại học Chulalongkorn, Bangkok, Thái Lan  
8 Trung tâm Công nghệ Điện tử và Máy tính Quốc gia (NECTEC), Pathumthani, Thái Lan

## Tóm tắt

Bài báo tổng kết việc đánh giá Cuộc thi Hỏi đáp Pháp luật Tự động lần thứ nhất (ALQAC 2021). Cuộc thi gồm ba nhiệm vụ xử lý văn bản luật thành văn: Truy xuất thông tin văn bản pháp luật (Nhiệm vụ 1), Dự đoán suy diễn văn bản pháp luật (Nhiệm vụ 2) và Hỏi đáp văn bản pháp luật (Nhiệm vụ 3). Mục tiêu cuối cùng của các nhiệm vụ là xây dựng hệ thống có thể tự động xác định một phát biểu cụ thể có phù hợp pháp luật hay không. Ban tổ chức không giới hạn phương pháp của các đội tham dự. Có 5 đội tham gia Nhiệm vụ 1, 6 đội tham gia Nhiệm vụ 2 và 5 đội tham gia Nhiệm vụ 3; tổng cộng 36 lượt chạy được nộp. Bài báo trình bày tóm tắt phương pháp của từng đội, kết quả chính thức và một số thảo luận về cuộc thi. Chỉ kết quả của các đội nộp thành công bài mô tả phương pháp mới được báo cáo.

**Từ khóa:** ALQAC 2021, tổng kết, xử lý pháp luật, cuộc thi.

arXiv:2204.10717v2 [cs.CL], ngày 25 tháng 4 năm 2022.

## I. Giới thiệu

Những thành tựu của xử lý ngôn ngữ tự nhiên trong các năm gần đây rất đáng kể và đã được ứng dụng trong hầu như mọi ngành. Cuộc thi Hỏi đáp Pháp luật Tự động (ALQAC 2021) được tổ chức nhằm xây dựng cộng đồng nghiên cứu xử lý văn bản pháp luật và tập hợp các ý tưởng ứng dụng kỹ thuật tiên tiến để giải quyết các bài toán liên quan đến pháp luật. Đây là lần đầu ALQAC được tổ chức, đồng địa điểm với Hội nghị quốc tế về Kỹ thuật Tri thức và Hệ thống (KSE). Tri thức và kỹ thuật hệ thống là hai yếu tố có ảnh hưởng lớn đến hiệu năng của hệ thống xử lý văn bản pháp luật. ALQAC được lấy cảm hứng từ Cuộc thi Truy xuất thông tin/Suy diễn pháp luật (COLIEE) [1] dành cho tiếng Anh và tiếng Nhật, nhưng được thiết kế cho các ngôn ngữ ít tài nguyên với những thách thức ngôn ngữ riêng.

ALQAC 2021 gồm ba nhiệm vụ xử lý luật thành văn: truy xuất thông tin, suy diễn và hỏi đáp. Dữ liệu cuộc thi được chuẩn bị bằng tiếng Việt và tiếng Thái; tuy nhiên, trong năm đầu tiên, tất cả các đội chỉ lựa chọn bộ dữ liệu tiếng Việt. Nhiệm vụ 1 là truy xuất luật thành văn: với một truy vấn pháp lý, hệ thống phải truy xuất các điều luật liên quan nhất. Hệ thống được đánh giá bằng F2 để cân bằng độ chính xác và độ bao phủ, trong đó độ bao phủ được nhấn mạnh hơn. Ở Nhiệm vụ 2, hệ thống có thể sử dụng kết quả truy xuất của Nhiệm vụ 1 để dự đoán các điều luật có suy ra truy vấn hay không, từ đó trả lời phát biểu trong truy vấn là hợp pháp hay không hợp pháp. Ở Nhiệm vụ 3, hệ thống phải dự đoán trực tiếp tính hợp pháp của truy vấn mà không được cung cấp các điều luật liên quan. Chỉ số đánh giá Nhiệm vụ 2 và Nhiệm vụ 3 là accuracy.

Phần còn lại của bài báo được tổ chức như sau: Mục II mô tả bộ dữ liệu và các chỉ số đánh giá; Mục III, IV và V lần lượt mô tả từng nhiệm vụ, định nghĩa, phương pháp do các đội nộp và kết quả đạt được; Mục VI trình bày nhận xét cuối cùng.

## II. Bộ dữ liệu

Dữ liệu pháp lý của ALQAC 2021 gồm các văn bản pháp luật Việt Nam và Thái Lan. Dựa trên văn bản luật, ban tổ chức xây dựng các câu hỏi có thể được trả lời chỉ bằng những điều luật liên quan, không cần nguồn bổ sung như lý luận pháp lý hoặc chứng cứ hỗ trợ. Câu hỏi và các điều luật liên quan được chuyên gia pháp lý xác minh. Cuối cùng, dữ liệu được định dạng để thuận tiện cho xử lý và đánh giá kết quả.

*Liên hệ: nguyenhathanh@jaist.ac.jp.*

<!-- page 2 -->
## Trang 2

Định dạng tệp dữ liệu được minh họa như sau.

### 1. Điều luật

Thông tin mỗi điều luật có cấu trúc JSON:

```json
[
  {
    "id": "45/2019/QH14",
    "articles": [
      {
        "text": "The content of legal article",
        "id": "1"
      }
    ]
  }
]
```

### 2. Câu hỏi

```json
[
  {
    "question_id": "q-1",
    "text": "The content of question or statement"
  }
]
```

Hệ thống phải truy xuất toàn bộ điều luật liên quan theo cấu trúc:

```json
[
  {
    "question_id": "q-193",
    "relevant_articles": [
      {
        "law_id": "100/2015/QH13",
        "article_id": "177"
      }
    ]
  }
]
```

Trong đó, `relevant_articles` là danh sách tất cả điều luật liên quan đến câu hỏi hoặc phát biểu.

### 3. Mẫu gán nhãn

```json
[
  {
    "question_id": "q-1",
    "text": "The content of question or statement",
    "label": true,
    "relevant_articles": [
      {
        "law_id": "45/2019/QH14",
        "article_id": "1"
      }
    ]
  }
]
```

Các chỉ số đánh giá:

- `Precision_i = số điều truy xuất đúng của truy vấn i / tổng số điều được truy xuất của truy vấn i`.
- `Recall_i = số điều truy xuất đúng của truy vấn i / tổng số điều liên quan của truy vấn i`.
- `F2_i = (5 × Precision_i × Recall_i) / (4 × Precision_i + Recall_i)`.
- `Macro-F2 = trung bình của F2_i`.
- `Accuracy = số truy vấn được xác nhận đúng là true hoặc false / tổng số truy vấn`.

Nhiệm vụ 1 được đánh giá bằng precision, recall và Macro-F2 theo các Công thức 1–4. Nhiệm vụ 2 và 3 được đánh giá bằng accuracy theo Công thức 5.

ALQAC 2021 tính F2 cuối cùng bằng macro-average, tức chỉ số được tính riêng cho từng truy vấn rồi lấy trung bình, thay vì micro-average trên kết quả gộp của tất cả truy vấn.

## III. Nhiệm vụ 1 - Truy xuất thông tin pháp luật

### A. Mô tả nhiệm vụ

Mục tiêu của Nhiệm vụ 1 là trả về các điều luật liên quan đến một phát biểu cho trước. Một điều luật được xem là “liên quan” khi tính đúng hoặc sai của phát biểu có thể được suy ra từ điều luật đó. Hệ thống phải truy xuất toàn bộ các điều có liên quan đến truy vấn.

Đầu vào gồm tập điều luật có định dạng như Mục II và các câu hỏi/phát biểu. Đầu ra là danh sách `relevant_articles` của từng truy vấn.

<!-- page 3 -->
## Trang 3

## Bảng I. Kết quả Nhiệm vụ 1

Kết quả in đậm là giải nhất; kết quả gạch chân là giải nhì.

| Đội | Run ID | F2 |
|---|---|---:|
| AimeLaw | run1 bm25 | 0.7842 |
| AimeLaw | run2 bm25 bert cnn 09 threshold | 0.8061 |
| AimeLaw | run3 bm25 bert domain 09 threshold | 0.8061 |
| Aleph | result task 1 | 0.8807 |
| Kodiak | Task 1 run 1 | 0.7855 |
| Kodiak | Task 1 run 2 | 0.7919 |
| Kodiak | Task 1 run 3 | 0.7955 |
| Dline | result task 1 ver1 | 0.7766 |
| Dline | result task 1 ver2 | 0.7776 |
| Dline | result task 1 ver3 | 0.7936 |

### B. Các phương pháp

Có tổng cộng 10 lượt chạy hợp lệ được nộp cho Nhiệm vụ 1.

1. **AimeLaw** (3 lượt) [2] kết hợp điểm BM25 với Domain Invariant Supporting Model và Deep CNN Supporting Model bằng hàm tổng có trọng số.
2. **Aleph** (1 lượt) [3] xây dựng mô hình xếp hạng điều luật bằng cách tinh chỉnh mô hình VNLawBERT [4] do nhóm tự tiền huấn luyện trên bài toán phân loại nhị phân. Nhóm tạo mẫu âm bằng cách chọn ứng viên gần nhất với mẫu chuẩn.
3. **Kodiak** (3 lượt) [5] kết hợp phương pháp khớp từ vựng và mô hình tìm kiếm ngữ nghĩa nhằm cân bằng đặc trưng từ vựng với đặc trưng ngữ nghĩa.
4. **Dline** (3 lượt) [6] tiền xử lý dữ liệu để trích xuất đặc trưng từ vựng và embedding từ, sau đó đưa vào bộ phân loại XGBoost để dự đoán cặp truy vấn–điều luật có liên quan hay không.

### C. Kết quả

Kết quả cuối cùng được trình bày ở Bảng I. Hiệu năng giữa các đội nhìn chung không chênh lệch quá lớn. Tất cả đều vượt baseline TF-IDF là 0.6392 F2. Chỉ với một lượt chạy, Aleph đạt kết quả tốt nhất 0.8807 F2, tiếp theo là hai lượt của AimeLaw với 0.8061.

## IV. Nhiệm vụ 2 - Suy diễn văn bản pháp luật

### A. Mô tả nhiệm vụ

Mục tiêu của Nhiệm vụ 2 là xây dựng hệ thống hỏi đáp Yes/No cho truy vấn pháp lý bằng cách suy diễn từ các điều luật liên quan. Dựa trên nội dung điều luật, hệ thống phải trả lời phát biểu là đúng hay sai.

Đầu vào gồm cặp câu hỏi/phát biểu và ít nhất một điều luật liên quan. Hệ thống trả về trường `label` dạng JSON:

```json
[
  {
    "question_id": "q-193",
    "label": false
  }
]
```

Chỉ số đánh giá là accuracy.

### B. Các phương pháp

Có 11 lượt chạy hợp lệ cho Nhiệm vụ 2.

1. **AimeLaw** (3 lượt) [2] tinh chỉnh BERT trên dữ liệu cặp câu được tạo bằng tăng cường dữ liệu và kỹ thuật khớp văn bản áp dụng lên dữ liệu gán nhãn.
2. **Aleph** (2 lượt) [3] cũng tinh chỉnh BERT trên dữ liệu cặp câu, nhưng thay vì tăng cường từ dữ liệu gán nhãn, nhóm thu thập dữ liệu ngoài từ các trang web pháp luật.
3. **Kodiak** (3 lượt) [5] tinh chỉnh Multilingual-BERT và PhoBERT [7] trên dữ liệu gán nhãn, có hoặc không dùng kỹ thuật cắt bất đối xứng để xử lý giới hạn của BERT với câu dài.
4. **Dline** (3 lượt) [6] đề xuất hai hướng: sử dụng Random Forest và SVM trên đặc trưng TF-IDF; hoặc tinh chỉnh BERT cho phân loại chuỗi.

### C. Kết quả

Baseline là tỷ lệ của lớp chiếm đa số, accuracy 0.5455. Bảng II cho thấy phần lớn hệ thống vượt baseline với khoảng cách đáng kể. Accuracy cao nhất là 0.6989, do AimeLaw và Aleph cùng đạt; kết quả cao thứ hai là Kodiak với 0.6818. Tất cả đội đều sử dụng mô hình BERT tiền huấn luyện, cho thấy năng lực hiểu ngôn ngữ mạnh và khả năng thích nghi với miền pháp luật của các mô hình tiền huấn luyện quy mô lớn.

<!-- page 4 -->
## Trang 4

## Bảng II. Kết quả Nhiệm vụ 2

| Đội | Run ID | Accuracy |
|---|---|---:|
| AimeLaw | aimelaw predictions 1 | 0.6989 |
| AimeLaw | aimelaw predictions 2 | 0.6761 |
| AimeLaw | aimelaw predictions 3 | 0.4318 |
| Aleph | aleph single | 0.5398 |
| Aleph | aleph pair | 0.6989 |
| Kodiak | Task 2 run 1 | 0.6364 |
| Kodiak | Task 2 run 2 | 0.6818 |
| Kodiak | Task 2 run 3 | 0.5568 |
| Dline | result task 2 ver1 | 0.4034 |
| Dline | result task 2 ver2 | 0.4148 |
| Dline | result task 2 ver3 | 0.4148 |

## V. Nhiệm vụ 3 - Hỏi đáp pháp luật

### A. Mô tả nhiệm vụ

Mục tiêu của Nhiệm vụ 3 là xây dựng hệ thống hỏi đáp Yes/No cho truy vấn pháp lý. Với một phát biểu hoặc câu hỏi pháp lý, hệ thống phải trả lời “Yes” hoặc “No”, tức xác định đúng hay sai. Nhiệm vụ có thể được triển khai bằng cách nối Nhiệm vụ 1 và 2, nhưng không bắt buộc; hệ thống có thể sử dụng nguồn tri thức khác ngoài kết quả Nhiệm vụ 2.

Đầu vào chỉ gồm câu hỏi/phát biểu, không kèm các điều luật liên quan. Các đội có thể sử dụng kết quả của Nhiệm vụ 1 hoặc nguồn tri thức riêng để trả về trường `label` giống Nhiệm vụ 2.

### B. Các phương pháp

Có 9 lượt chạy hợp lệ từ 4 đội.

1. **AimeLaw** (3 lượt) tận dụng hệ thống Nhiệm vụ 1. Nhóm dùng mô hình BERT tiền huấn luyện của Nhiệm vụ 1 để phân loại truy vấn Yes/No. Kỹ thuật Text Matching tìm mệnh đề liên quan nhất trong các điều luật, sau đó đưa mệnh đề và truy vấn vào bộ phân loại BERT.
2. **Aleph** (2 lượt) dùng mô hình tiền huấn luyện làm bộ phân loại, với dữ liệu huấn luyện được chuẩn bị theo hai cách: dùng đầu ra Nhiệm vụ 1 và 2 để sinh dữ liệu; hoặc dùng dữ liệu huấn luyện được cung cấp và sinh thêm mẫu dương bằng cách lọc các mệnh đề trong điều luật.
3. **Kodiak** (3 lượt) dùng đầu ra Nhiệm vụ 1 và 2 để huấn luyện bộ phân loại câu dựa trên BERT [8], rồi dự đoán Nhiệm vụ 3.
4. **Dline** (3 lượt) tách điều luật thành các câu có nghĩa và sử dụng cặp một câu–một truy vấn để tinh chỉnh PhoBERT.

### C. Kết quả

Baseline của Nhiệm vụ 3 cũng là 0.5455 accuracy. Trong Bảng III, 7/11 lượt chạy vượt baseline. Ý tưởng phổ biến là dùng đầu ra Nhiệm vụ 1 và 2 để huấn luyện bộ phân loại. Aleph đứng đầu với accuracy 0.7102, phù hợp với kết quả mạnh của nhóm ở Nhiệm vụ 1 (0.8807 F2) và Nhiệm vụ 2 (0.6989 accuracy).

## Bảng III. Kết quả Nhiệm vụ 3

| Đội | Run ID | Accuracy |
|---|---|---:|
| AimeLaw | run1 bm25+bert | 0.6477 |
| AimeLaw | run2 bm25 bert domain | 0.6136 |
| AimeLaw | run3 bm25 bert cnn | 0.6136 |
| Aleph | result task 3 pair | 0.7102 |
| Aleph | result task 3 single | 0.5398 |
| Kodiak | Task 3 run 1 | 0.5739 |
| Kodiak | Task 3 run 2 | 0.5682 |
| Kodiak | Task 3 run 3 | 0.6250 |
| Dline | result task 3 ver1 | 0.5114 |
| Dline | result task 3 ver2 | 0.5057 |
| Dline | result task 3 ver3 | 0.5170 |

## VI. Nhận xét cuối cùng

Bài báo đã tổng kết kết quả cuộc thi ALQAC 2021. Nhiệm vụ 1 truy xuất điều luật để kiểm chứng tính hợp pháp của câu hỏi pháp lý. Nhiệm vụ 2 và 3 xác nhận câu hỏi có hợp pháp hay không, tương ứng với trường hợp có và không có sẵn các điều luật liên quan. Ban tổ chức nhận kết quả từ 5 đội cho Nhiệm vụ 1, 6 đội cho Nhiệm vụ 2 và 5 đội cho Nhiệm vụ 3. Bốn đội nộp thành công báo cáo kỹ thuật. Giải thưởng gồm một giải nhất và một giải nhì cho Nhiệm vụ 1; hai giải nhất và một giải nhì cho Nhiệm vụ 2; một giải nhất và hai giải nhì cho Nhiệm vụ 3.

<!-- page 5 -->
## Trang 5

Nhiệm vụ 1 sử dụng nhiều phương pháp: truy xuất chỉ bằng đặc trưng từ vựng; tận dụng mô hình tiền huấn luyện; kết hợp thông tin từ vựng và ngữ nghĩa; và kỹ thuật boosting cho phân loại. Ở Nhiệm vụ 2, các mô hình dựa trên Transformer [9] chiếm ưu thế, nhưng các mô hình học máy cổ điển vẫn được áp dụng. Nhiệm vụ này còn nhiều dư địa cải thiện. Nhiệm vụ 3 cũng sử dụng mô hình tiền huấn luyện. Dù đội tham gia không được cung cấp danh sách điều luật liên quan cho mỗi truy vấn, cả kết quả cao nhất lẫn thấp nhất trong xếp hạng Nhiệm vụ 3 đều cao hơn kết quả cao nhất và thấp nhất của Nhiệm vụ 2.

Trong COLIEE 2021 trên dữ liệu luật thành văn tiếng Anh và tiếng Nhật, mô hình tiền huấn luyện có lợi thế so với phương pháp truyền thống [10]–[12]. Hiện tượng này lặp lại ở ALQAC 2021 trên dữ liệu tiếng Việt, mở ra nhiều khả năng ứng dụng mô hình tiền huấn luyện trong pháp luật. Trong các năm tiếp theo, ban tổ chức dự kiến bổ sung dữ liệu truy xuất thông tin pháp luật, hỏi đáp pháp luật và giới thiệu thêm các nhiệm vụ xử lý pháp luật tự động.

## Lời cảm ơn

Công trình được hỗ trợ bởi JSPS Kakenhi, mã tài trợ 20K20406, Nhật Bản.

## Tài liệu tham khảo

[1] Rabelo Juliano, Goebel Randy, Kano Yoshinobu, Kim Mi-Young, Yoshioka Masaharu, and Satoh Ken. Summary of the competition on legal information extraction/entailment (COLIEE) 2021. Proceedings of the COLIEE Workshop in ICAIL, 2021.

[2] Quang Huy Ngo, Manh Duc Tuan Nguyen, Anh Duong Nguyen, and Quang Nhat Minh Pham. AimeLaw at ALQAC 2021: Enriching neural network models with legal-domain knowledge. Proceedings of the 1st Automated Legal Question Answering Competition, 2021.

[3] Tieu Truong Thinh, Chieu Nguyen Chau, Bui Nguyen-Minh-Hoang, Nguyen Truong Son, and Nguyen Le Minh. Apply BERT-based models and domain knowledge for automated legal question answering tasks at ALQAC 2021. Proceedings of the 1st Automated Legal Question Answering Competition, 2021.

[4] Chieu-Nguyen Chau, Truong-Son Nguyen, and Le-Minh Nguyen. VNLawBERT: A Vietnamese legal answer selection approach using BERT language model. NICS, 2020, pp. 298–301.

[5] Dinh Truong Do. Kodiak@ALQAC2021: Deep learning for Vietnamese legal information processing. Proceedings of ALQAC 2021.

[6] Hoai Linh Luu, Hai Long Nguyen, and Hai Yen Nguyen. Vietnamese legal question answering with combined features and deep learning. Proceedings of ALQAC 2021.

[7] Dat Quoc Nguyen and Anh Tuan Nguyen. PhoBERT: Pre-trained language models for Vietnamese. Findings of EMNLP 2020, pp. 1037–1042.

[8] Jacob Devlin, Ming-Wei Chang, Kenton Lee, and Kristina Toutanova. BERT: Pre-training of deep bidirectional transformers for language understanding. arXiv:1810.04805, 2018.

[9] Ashish Vaswani et al. Attention Is All You Need. NeurIPS, 2017.

[10] Sabine Wehnert et al. Legal norm retrieval with variations of the BERT model combined with TF-IDF vectorization. ICAIL, 2021, pp. 285–294.

[11] Masaharu Yoshioka, Yasuhiro Aoki, and Youta Suzuki. BERT-based ensemble methods with data augmentation for legal textual entailment in COLIEE statute law task. ICAIL, 2021, pp. 278–284.

[12] Ha-Thanh Nguyen et al. ParaLaw Nets—Cross-lingual sentence-level pretraining for legal text processing. COLIEE Workshop at ICAIL, 2021.
