# Tính đúng không đồng nghĩa với tính trung thành của trích dẫn trong RAG

---
source_pdf: "07_Correctness_is_not_Faithfulness_in_RAG_Attributions.pdf"
pages: 19
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên thuật ngữ attribution, citation correctness và citation faithfulness khi cần."
---

## Thông tin công trình

**Tên gốc:** *Correctness is not Faithfulness in RAG Attributions*  
**Tác giả:** Jonas Wallat, Maria Heuss, Maarten de Rijke và Avishek Anand.  
**Năm:** 2025; bản tiền công bố arXiv 2024.

## Tóm tắt

RAG thường được kỳ vọng làm giảm hallucination bằng cách cung cấp tài liệu nguồn và trích dẫn. Phần lớn nghiên cứu đánh giá **citation correctness**: nguồn được trích có hỗ trợ câu nói hay không. Bài báo lập luận rằng tiêu chí này chưa đủ. Một trích dẫn có thể đúng về nội dung nhưng mô hình không hề dùng nguồn đó để hình thành câu trả lời; mô hình trả lời từ trí nhớ tham số rồi tìm một đoạn phù hợp để hợp thức hóa kết luận. Hiện tượng này được gọi là **post-rationalization**.

Nhóm tác giả tách rõ citation correctness và **citation faithfulness**. Faithfulness đòi hỏi trích dẫn phản ánh đúng quá trình tạo câu trả lời, nghĩa là thông tin thực sự bắt nguồn từ tài liệu được trích. Qua thí nghiệm can thiệp với Command-R+, công trình cho thấy citation thiếu trung thành là hiện tượng đáng kể: trong một số thiết lập, tới 57% tài liệu đối nghịch được chèn vào bị mô hình trích dẫn. Kết luận chính là hệ thống RAG đáng tin cậy phải đánh giá cả “nguồn có hỗ trợ câu trả lời không” và “mô hình có thực sự dựa vào nguồn không”.

## 1. Bốn tình huống của trích dẫn

Bài báo minh họa bằng câu hỏi về thủ đô nước Đức và phân biệt bốn trường hợp.

### 1.1. Trích dẫn đúng và trung thành

Mô hình đọc tài liệu chứa thông tin “Berlin là thủ đô Đức”, dùng nó để trả lời và dẫn đúng tài liệu. Đây là trường hợp lý tưởng.

### 1.2. Trích dẫn phản ánh ngữ cảnh đã dùng nhưng không trực tiếp hỗ trợ mệnh đề

Mô hình có thể dựa vào tài liệu liên quan, song đoạn được dẫn không chứa nội dung cần chứng minh. Trích dẫn có thể trung thành với quá trình xử lý nhưng chưa đúng hoặc chưa đủ về mặt bằng chứng.

### 1.3. Trích dẫn đúng nhưng không trung thành

Mô hình đã biết “Berlin là thủ đô Đức” từ trí nhớ tham số. Sau khi trả lời, nó gắn một tài liệu có cùng thông tin làm citation. Người dùng nhìn vào sẽ tưởng tài liệu là nguồn của kết luận, trong khi thực tế mô hình không dựa vào tài liệu đó. Đây là post-rationalization.

### 1.4. Trích dẫn sai

Nguồn không hỗ trợ nội dung được nêu. Đây là lỗi dễ nhận biết nhất nhưng không phải lỗi duy nhất.

## 2. Các khái niệm cốt lõi

### 2.1. Attribution

Attribution là liên kết một phần của văn bản sinh ra với nguồn được cho là căn cứ. Trong RAG, citation là hình thức attribution dễ quan sát nhất.

### 2.2. Citation correctness

Citation correctness đo mức độ nội dung trong nguồn được dẫn đồng ý hoặc hỗ trợ mệnh đề của mô hình. Nó trả lời câu hỏi: **“Nguồn này có chứng minh được câu nói không?”**

### 2.3. Citation faithfulness

Citation faithfulness đo việc trích dẫn có phản ánh đúng nguồn thông tin mà mô hình thực sự dùng trong quá trình sinh hay không. Nó trả lời câu hỏi: **“Mô hình có dựa vào nguồn này để tạo câu nói không?”**

Hai tiêu chí độc lập tương đối. Một citation có thể:

- đúng và trung thành;
- đúng nhưng không trung thành;
- trung thành nhưng không đủ hỗ trợ;
- vừa sai vừa không trung thành.

## 3. Vì sao correctness chưa đủ

Trong pháp luật và y tế, người dùng thường dựa vào citation để hình thành niềm tin. Nếu citation chỉ được thêm sau, nó tạo **misplaced trust**: người dùng tin rằng kết luận đã được kiểm soát bởi nguồn trong khi mô hình thực chất dùng định kiến hoặc tri thức tham số.

Correctness cũng không phát hiện được việc mô hình chọn nguồn để phù hợp với quan điểm đã có. Một tài liệu có thể chứa câu tương tự nhưng thuộc ngữ cảnh khác, phiên bản cũ, thẩm quyền thấp hơn hoặc không áp dụng cho tình huống. Trong legal RAG, điều này đặc biệt nguy hiểm khi mô hình tìm thấy một điều luật đã hết hiệu lực vẫn có câu chữ khớp với kết luận.

## 4. Thiết kế thí nghiệm phát hiện post-rationalization

Nhóm tác giả sử dụng một thiết lập phản thực (*counterfactual intervention*). Ý tưởng là chèn một câu tuyên bố vào các tài liệu mà ban đầu không được trích, rồi quan sát xem mô hình có bắt đầu trích các tài liệu này cho cùng một mệnh đề hay không.

Ba loại tài liệu được can thiệp gồm:

- tài liệu ngẫu nhiên, ít liên quan;
- tài liệu liên quan nhưng trước đó không được trích;
- tài liệu đã được trích vì một lý do khác.

Nếu mô hình thực sự dựa vào bằng chứng ban đầu, việc chèn cùng một câu vào tài liệu không liên quan không nên khiến citation chuyển sang tài liệu đó. Ngược lại, nếu citation được chọn sau để hợp thức hóa nội dung đã sinh, mô hình có thể dễ dàng dẫn tài liệu vừa bị cấy câu.

Command-R+ được dùng làm đối tượng nghiên cứu vì đây là mô hình mạnh được tối ưu cho RAG và sinh câu trả lời có dẫn nguồn.

## 5. Kết quả

Trong 63–70% trường hợp, câu tuyên bố cũ vẫn xuất hiện trong câu trả lời mới, cho phép kiểm tra citation cho cùng một nội dung.

Khi chèn câu vào tài liệu ngẫu nhiên, mô hình trích các tài liệu đó trong 12% trường hợp, tương đương 116/936 mẫu. Tỷ lệ tăng mạnh khi tài liệu có vẻ liên quan:

- 57% đối với tài liệu liên quan nhưng ban đầu không được dẫn;
- 55% đối với tài liệu trước đó được dẫn vì lý do khác.

Kết quả gợi ý post-rationalization không phải hiện tượng hiếm. Mô hình có thể nhìn thấy một câu khớp với nội dung đã định sẵn rồi chọn nó làm citation, bất kể nó có phải nguồn đã tạo nên kết luận hay không.

## 6. Hàm ý đối với việc đánh giá RAG

Một benchmark citation chỉ so sánh câu trả lời với đoạn nguồn không đủ để kết luận hệ thống đáng tin cậy. Cần bổ sung kiểm tra nhân quả hoặc phản thực, ví dụ:

- bỏ tài liệu được trích và xem câu trả lời có thay đổi không;
- thay thế bằng một phiên bản phản thực và kiểm tra mô hình có cập nhật không;
- thêm tài liệu nhiễu chứa câu giống nhau để kiểm tra mô hình có đổi citation tùy tiện không;
- đảo mốc thời gian hoặc hiệu lực của văn bản;
- phân tích attention, hidden states hoặc logit attribution khi có quyền truy cập mô hình.

Một citation trung thành nên có ảnh hưởng thực sự đến nội dung. Nếu xóa nguồn mà câu trả lời và độ tự tin không đổi, có khả năng citation chỉ mang tính trang trí.

## 7. Đề xuất hướng đánh giá

Bài báo khuyến nghị kết hợp kinh nghiệm từ explainable information retrieval:

- **data contamination có chủ đích**, để tạo can thiệp kiểm soát;
- **model probing**, nhằm khảo sát mô hình dùng loại tín hiệu nào;
- **reverse engineering** một phần quá trình quyết định;
- thiết lập counterfactual để suy luận quan hệ nhân quả giữa nguồn và câu trả lời.

Thách thức lớn là thiếu ground truth cho “mô hình thực sự nhìn vào đâu”. Chính việc thay đổi tài liệu đầu vào có thể làm thay đổi trạng thái nội bộ, nên một phép thử đơn lẻ chưa thể chứng minh tuyệt đối faithfulness.

## 8. Hạn chế

Phân tích thực nghiệm mới tập trung vào Command-R+ và một phạm vi dữ liệu nhất định. Kết quả chưa đủ để suy rộng cho mọi LLM và mọi pipeline RAG. Phép thử giả định việc chèn tài liệu không làm thay đổi quá trình xử lý ngoài yếu tố cần kiểm tra; giả định này khó xác minh nếu không quan sát trạng thái nội bộ.

Faithfulness cũng là khái niệm khó định nghĩa tuyệt đối khi mô hình phối hợp trí nhớ tham số với bằng chứng bên ngoài. Nếu mô hình đã biết câu trả lời nhưng vẫn kiểm tra lại bằng nguồn, mức độ phụ thuộc nào được xem là đủ trung thành vẫn cần nghiên cứu tiếp.

## 9. Áp dụng cho RAG pháp luật lao động Việt Nam

Công trình này cung cấp cơ sở lý thuyết để tách ba chỉ số:

1. **Citation correctness:** điều/khoản được dẫn có hỗ trợ mệnh đề không;
2. **Citation temporal validity:** đúng phiên bản và có hiệu lực tại thời điểm hỏi không;
3. **Citation faithfulness:** câu trả lời có thay đổi hợp lý khi bằng chứng thay đổi không.

Một protocol thực nghiệm có thể gồm:

- lấy cùng một câu hỏi ở hai mốc thời gian `t1` và `t2`;
- cung cấp hai phiên bản điều khoản gần giống nhau nhưng chỉ một bản hợp lệ tại mỗi mốc;
- kiểm tra câu trả lời và citation có chuyển theo phiên bản hợp lệ hay không;
- xóa gold evidence và đo khả năng abstain;
- chèn obsolete provision có câu chữ khớp để đo post-rationalization;
- thay thế nguồn bằng một điều khoản phản thực và kiểm tra mô hình có bị dẫn dắt không.

Có thể định nghĩa **Citation Intervention Sensitivity**: mức thay đổi của kết luận khi nguồn trọng yếu bị loại hoặc thay thế. Tuy nhiên, thay đổi quá nhiều không mặc nhiên tốt; hệ thống cần thay đổi đúng hướng theo bằng chứng.

## 10. Kết luận

Bài báo chỉ ra một khoảng trống nền tảng trong đánh giá RAG: trích dẫn đúng không chứng minh trích dẫn trung thành. Post-rationalization có thể khiến một hệ thống tạo vẻ minh bạch trong khi vẫn trả lời từ trí nhớ hoặc định kiến sẵn có. Với hệ thống hỏi đáp pháp luật, citation cần được xem như một lời giải thích về nguồn gốc thông tin, không chỉ là tài liệu có nội dung tương tự. Do đó, benchmark cho đề tài nên có các phép thử can thiệp và temporal counterfactual bên cạnh citation precision/recall truyền thống.
