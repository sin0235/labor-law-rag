# AQuAECHR: Hỏi đáp có dẫn nguồn cho án lệ của Tòa án Nhân quyền châu Âu

---
source_pdf: "05_AQuAECHR_Attributed_Legal_QA.pdf"
pages: 30
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, tập dữ liệu, chỉ số và trích dẫn học thuật."
---

## Thông tin công trình

**Tên gốc:** *AQuAECHR: Attributed Question Answering for European Court of Human Rights*  
**Tác giả:** Korbinian Q. Weidinger, Santosh T.Y.S.S., Oana Ichim và Matthias Grabmair.  
**Nơi công bố:** Findings of ACL 2025.

## Tóm tắt

Các mô hình ngôn ngữ lớn ngày càng được dùng để tìm kiếm thông tin pháp lý, nhưng câu trả lời của chúng có thể chứa thông tin bịa đặt hoặc diễn giải không phù hợp với án lệ hiện hành. Trong pháp luật, một câu trả lời nghe hợp lý nhưng không có căn cứ kiểm chứng có thể dẫn đến tư vấn hoặc quyết định sai. Một hướng khắc phục là yêu cầu mô hình gắn từng nhận định với nguồn thực tế, để người dùng có thể kiểm tra tính đúng đắn và phạm vi hỗ trợ của bằng chứng.

Công trình giới thiệu **AQuAECHR**, một benchmark hỏi đáp pháp lý có dẫn nguồn dựa trên án lệ của Tòa án Nhân quyền châu Âu (ECHR). Mỗi câu hỏi thông tin đi kèm câu trả lời và các đoạn cụ thể trong phán quyết có liên quan. Dữ liệu được xây dựng tự động từ các *case-law guides* của ECHR, sau đó được lọc bằng mô hình ngôn ngữ và kiểm chứng chất lượng bởi chuyên gia pháp lý. Nhóm tác giả cũng đánh giá nhiều LLM tổng quát và LLM được huấn luyện trên dữ liệu pháp luật, qua đó cho thấy hỏi đáp có dẫn nguồn vẫn là một bài toán khó: một câu trả lời có thể đúng về nội dung nhưng trích dẫn không đủ, không chính xác hoặc không thực sự hỗ trợ mệnh đề tương ứng.

## 1. Bối cảnh và vấn đề nghiên cứu

Các hệ thống pháp lý dựa trên LLM có thể hỗ trợ đọc hồ sơ, tra cứu án lệ, phân tích hợp đồng hoặc phác thảo lập luận. Tuy nhiên, khả năng sinh văn bản trôi chảy không đồng nghĩa với khả năng cung cấp căn cứ pháp lý đáng tin cậy. Trong miền rủi ro cao, yêu cầu quan trọng không chỉ là “trả lời đúng”, mà còn là:

1. chỉ ra nguồn nào hỗ trợ từng nội dung;
2. dẫn đến đúng đoạn hoặc phần có thể kiểm chứng;
3. tránh đưa ra nguồn có liên quan chung nhưng không chứng minh được mệnh đề;
4. bảo đảm câu trả lời không vượt quá phạm vi của bằng chứng.

AQuAECHR tập trung vào **attributed question answering**: hệ thống phải sinh câu trả lời đồng thời liên kết câu trả lời với các đoạn phán quyết làm bằng chứng. Đây là thiết kế gần với yêu cầu thực tế của một hệ thống RAG pháp luật, vì người dùng cần truy ngược từ kết luận đến nguồn pháp lý.

## 2. Nguồn dữ liệu và quy trình xây dựng benchmark

### 2.1. Nguồn gốc dữ liệu

Benchmark được tạo từ các hướng dẫn án lệ của ECHR. Các tài liệu này tổng hợp khái niệm pháp lý theo từng điều của Công ước châu Âu về Nhân quyền và trích dẫn các đoạn cụ thể trong những phán quyết liên quan. Phần diễn giải trong hướng dẫn có thể đóng vai trò câu trả lời, còn các đoạn phán quyết được trích dẫn đóng vai trò bằng chứng.

Nguồn này có ba ưu điểm:

- nội dung đã được tổ chức theo vấn đề pháp lý;
- có liên kết từ diễn giải tổng hợp đến phán quyết gốc;
- chứa thông tin đủ chuyên sâu để kiểm tra khả năng tổng hợp nhiều nguồn và lập luận pháp lý.

### 2.2. Sinh câu hỏi

Nhóm tác giả sử dụng LLM để biến các đoạn diễn giải thành câu hỏi thông tin. Nhiều chiến lược sinh dữ liệu được thử nghiệm. Một kết quả đáng chú ý là khi cung cấp cho LLM **đường suy luận pháp lý do chuyên gia xác định**, câu hỏi–câu trả lời sinh ra có chất lượng tốt hơn so với việc chỉ yêu cầu mô hình tạo câu hỏi từ văn bản thô.

Điều này cho thấy dữ liệu pháp lý tổng hợp không nên chỉ dựa vào paraphrase bề mặt. Cấu trúc lập luận, điều kiện áp dụng, ngoại lệ và quan hệ giữa các án lệ cần được đưa vào prompt hoặc quy trình sinh dữ liệu.

### 2.3. Tạo câu trả lời và bằng chứng

Công trình so sánh các cách hình thành câu trả lời, trong đó có:

- **semantic search**, nhằm lấy các đoạn liên quan để tạo câu trả lời tương đối đầy đủ;
- **sentence-level answer extraction**, nhằm chọn các câu trọng tâm để tạo câu trả lời ngắn gọn;
- khai thác các trích dẫn đoạn cụ thể trong phán quyết làm gold attribution.

Semantic search thường cho câu trả lời toàn diện hơn, trong khi trích xuất ở cấp câu tạo kết quả súc tích hơn. Đây là một đánh đổi quan trọng cho hệ thống pháp lý: câu trả lời quá ngắn có thể bỏ điều kiện và ngoại lệ; câu trả lời quá dài lại làm suy giảm khả năng kiểm chứng.

### 2.4. Lọc chất lượng

Dữ liệu tự động được lọc bằng LLM theo các tiêu chí như tính lưu loát, mức độ phù hợp của câu hỏi với câu trả lời và tính đầy đủ. Nhóm tác giả loại các trường hợp không thể tạo attribution đáng tin cậy, chẳng hạn:

- phán quyết được dẫn không có bản tiếng Anh phù hợp;
- trích dẫn không chỉ rõ đoạn cụ thể;
- câu hỏi gần như trùng lặp với mẫu khác; ngưỡng cosine similarity 0,8 được dùng để phát hiện trùng lặp ngữ nghĩa.

Chuyên gia ECHR đánh giá một phần dữ liệu và xác nhận rằng pipeline lọc tự động giúp cải thiện chất lượng đáng kể.

## 3. Các chiến lược hỏi đáp có dẫn nguồn

Công trình đánh giá bốn họ chiến lược chính.

### 3.1. Retrieve-then-generate

Đây là RAG truyền thống: hệ thống truy xuất các đoạn án lệ trước, sau đó đưa chúng vào LLM để tạo câu trả lời cùng trích dẫn. Ưu điểm là bằng chứng hiện diện trong ngữ cảnh tại thời điểm sinh, nên mô hình có cơ hội dựa trực tiếp vào nguồn.

### 3.2. LLatrieval

LLatrieval là chiến lược truy xuất lặp có phản hồi từ LLM. Mô hình xem xét kết quả ban đầu, đánh giá bằng chứng còn thiếu và yêu cầu truy xuất bổ sung. Cách này hữu ích khi một câu hỏi pháp lý cần nhiều đoạn hoặc nhiều phán quyết để trả lời đầy đủ.

### 3.3. Post-hoc retrieval

Mô hình sinh câu trả lời trước bằng tri thức tham số, sau đó mới truy tìm tài liệu có vẻ hỗ trợ câu trả lời. Cách này có nguy cơ “hợp thức hóa sau”: nguồn được tìm để khớp với kết luận có sẵn, không phải là căn cứ thực sự dùng để hình thành kết luận.

### 3.4. RARR – Research and Revise

RARR tìm nguồn sau khi có bản trả lời ban đầu, rồi sửa câu trả lời dựa trên bằng chứng. Trong thực nghiệm, cơ chế sửa đổi hoạt động hạn chế: nhiều câu được giữ nguyên vì mô hình có xu hướng xác nhận câu trả lời ban đầu. Ví dụ, với một cấu hình Llama-8B, chỉ 727 trên 22.447 câu được sửa, tương đương khoảng 3,23%.

## 4. Mô hình truy xuất và mô hình sinh

Công trình sử dụng bộ truy xuất dense **GTR**, dựa trên T5-XXL, để tìm các đoạn án lệ phù hợp. Nhiều LLM được đánh giá, gồm mô hình tổng quát và mô hình pháp lý như SaulLM. Việc so sánh này nhằm trả lời hai câu hỏi:

- mô hình pháp lý có thực sự tạo câu trả lời tốt hơn không;
- năng lực ngôn ngữ hoặc kiến thức pháp lý có kéo theo năng lực attribution hay không.

Kết quả cho thấy mô hình chuyên miền không mặc nhiên tốt hơn ở mọi tiêu chí. Một mô hình có thể tạo văn phong pháp lý và đạt độ tương đồng từ vựng cao nhưng vẫn bỏ sót nội dung thiết yếu hoặc dùng trích dẫn chưa đủ chặt chẽ.

## 5. Hệ thống chỉ số đánh giá

### 5.1. Độ lưu loát

**MAUVE** được dùng để đánh giá mức độ tự nhiên và phân bố ngôn ngữ của câu trả lời so với dữ liệu tham chiếu.

### 5.2. Độ đúng của câu trả lời

Các chỉ số gồm:

- **ROUGE-L**, đo độ trùng khớp chuỗi;
- **BERTScore**, đo tương đồng ngữ nghĩa;
- **NLI claim recall**, dùng mô hình suy diễn ngôn ngữ tự nhiên như TrueTeacher để xác định các mệnh đề trong câu trả lời tham chiếu có được câu trả lời sinh ra bao phủ hay không.

Cách đánh giá theo mệnh đề phù hợp hơn độ trùng khớp từ vựng, vì cùng một kết luận pháp lý có thể được diễn đạt bằng nhiều cách.

### 5.3. Citation faithfulness

Nhóm tác giả dùng NLI để kiểm tra xem đoạn được trích có thực sự suy ra hoặc hỗ trợ mệnh đề tương ứng hay không. Chỉ số citation recall phản ánh mức độ các nhận định trong câu trả lời được căn cứ bởi nguồn.

### 5.4. Chất lượng attribution

Chất lượng bằng chứng được đo bằng:

- exact-match/F1 giữa đoạn được hệ thống chọn và gold evidence;
- so khớp ngữ nghĩa bằng NLI để chấp nhận các đoạn khác câu chữ nhưng vẫn hỗ trợ cùng nội dung.

Việc kết hợp exact match và semantic matching tránh đánh phạt quá mức một hệ thống lấy đúng bằng chứng nhưng khác ranh giới đoạn so với annotation.

## 6. Kết quả chính

Các kết quả nổi bật gồm:

- mô hình đóng, không truy xuất, đôi khi vẫn trả lời đúng nhờ tri thức tham số, nhưng khó cung cấp attribution đáng tin cậy;
- truy xuất sau khi sinh không cải thiện đáng kể chất lượng hoặc tính trung thành của trích dẫn;
- RARR có xu hướng sửa quá ít vì cơ chế đánh giá dễ xác nhận câu trả lời ban đầu;
- retrieve-then-generate tạo trích dẫn trung thành hơn do nguồn được đưa vào trước khi sinh;
- **LLatrieval** đạt kết quả mạnh về cả độ đúng của câu trả lời và citation faithfulness;
- hệ thống post-hoc đôi khi đưa ra nhiều trích dẫn hơn, nhưng nhiều nguồn không đủ chính xác hoặc không phải căn cứ có giá trị nhất;
- chuyên gia pháp lý ưu tiên độ chính xác, thẩm quyền và tính trực tiếp của nguồn hơn số lượng trích dẫn.

## 7. Hạn chế

Benchmark tập trung vào án lệ ECHR, nên không đại diện đầy đủ cho luật thành văn hoặc hệ thống pháp luật quốc gia. Bộ truy xuất chủ yếu dựa trên tương đồng ngữ nghĩa, trong khi legal retrieval còn phụ thuộc vào:

- giá trị tiền lệ hoặc thẩm quyền của nguồn;
- thời điểm và hiệu lực của phán quyết;
- bối cảnh tố tụng;
- quan hệ giữa nguyên tắc chung, ngoại lệ và sự phát triển của án lệ.

Đánh giá dựa trên LLM/NLI cũng có thể mang sai lệch của chính mô hình đánh giá. Việc attribution đúng về mặt ngữ nghĩa chưa chứng minh rằng mô hình thực sự dựa vào nguồn trong quá trình sinh.

## 8. Giá trị đối với đề tài RAG pháp luật lao động Việt Nam

AQuAECHR là mẫu thiết kế quan trọng cho benchmark có dẫn nguồn. Có thể chuyển hóa sang luật lao động Việt Nam như sau:

1. thay đoạn phán quyết bằng đơn vị **điều–khoản–điểm–phiên bản**;
2. yêu cầu mỗi mệnh đề pháp lý gắn với ít nhất một provision version hợp lệ;
3. dùng NLI để kiểm tra trích dẫn có hỗ trợ mệnh đề hay không;
4. bổ sung hard constraint về `valid_from`, `valid_to` và trạng thái văn bản;
5. đánh giá riêng citation correctness, citation completeness và temporal validity;
6. tạo câu hỏi cần nhiều văn bản, chẳng hạn Bộ luật Lao động kết hợp nghị định hoặc thông tư hướng dẫn;
7. thêm trường hợp abstention khi corpus không đủ căn cứ hoặc câu hỏi thiếu mốc thời gian.

Bài học cốt lõi là citation không nên chỉ là một URL hoặc danh sách văn bản ở cuối câu trả lời. Hệ thống cần liên kết từng mệnh đề với bằng chứng hạt mịn và đánh giá chất lượng liên kết đó độc lập với độ đúng tổng thể của câu trả lời.

## 9. Kết luận

AQuAECHR cung cấp một benchmark và quy trình tương đối hoàn chỉnh cho hỏi đáp pháp lý có dẫn nguồn: tạo dữ liệu từ tài liệu chuyên gia, sinh câu hỏi theo đường suy luận pháp lý, lọc tự động, kiểm chứng bởi chuyên gia và đánh giá đồng thời answer correctness với citation quality. Kết quả thực nghiệm cho thấy truy xuất trước khi sinh và truy xuất lặp có lợi thế rõ rệt so với việc tìm nguồn sau khi đã tạo kết luận. Đối với hệ thống hỏi đáp luật lao động Việt Nam, công trình này là nền tảng trực tiếp để thiết kế attribution ở cấp điều khoản và xây dựng bộ chỉ số kiểm chứng câu trả lời.
