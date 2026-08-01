# Fine-tune mô hình ngôn ngữ để cải thiện tính factual trong hỏi đáp pháp lý

---
source_pdf: "06_Legal_QA_Factuality_Fine_tuning.pdf"
pages: 18
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, benchmark, công thức và chỉ số."
---

## Thông tin công trình

**Tên gốc:** *Fine-tuning Large Language Models for Improving Factuality in Legal Question Answering*  
**Tác giả:** Yinghao Hu, Leilei Gan, Wenyi Xiao, Kun Kuang và Fei Wu.  
**Nơi công bố:** COLING 2025.

## Tóm tắt

Các LLM có thể tạo câu trả lời pháp lý thuyết phục nhưng bịa tên văn bản, số điều, nội dung quy định hoặc suy luận pháp lý. Công trình này xây dựng **LegalHalBench**, benchmark chuyên đánh giá hallucination trong hỏi đáp pháp lý, đồng thời đề xuất một quy trình fine-tune hai giai đoạn gồm supervised fine-tuning và **HIPO – Hard Sample-aware Iterative Direct Preference Optimization**.

Phương pháp đạt Non-Hallucinated Statute Rate 38,353%, vượt các mô hình pháp lý chuyên biệt như WisdomInterrogatory và LexiLaw cũng như các mô hình lớn như Llama 3.1-405B và GPT-4o trong thiết lập của bài báo. So với phiên bản cơ sở chưa fine-tune, phương pháp cải thiện 37,13% về Statute Relevance Rate và 6,56% về Legal Claim Truthfulness. Kết quả cho thấy đánh giá hallucination pháp lý cần tách riêng độ chính xác của văn bản được viện dẫn, mức độ liên quan của quy định và tính đúng của mệnh đề pháp lý.

## 1. Các dạng hallucination trong Legal QA

Hallucination pháp lý không chỉ là một câu hoàn toàn sai. Nó có thể xuất hiện ở nhiều tầng:

- bịa hoặc ghi sai tên văn bản;
- viện dẫn sai số điều, khoản hoặc phiên bản;
- trích nội dung không tồn tại trong quy định;
- nêu một văn bản có thật nhưng không liên quan đến câu hỏi;
- tạo mệnh đề pháp lý không được nguồn hỗ trợ;
- kết hợp các quy định đúng thành kết luận sai.

Vì vậy, các metric chung như ROUGE hoặc BERTScore không đủ để phát hiện lỗi. Một câu trả lời có thể gần với đáp án tham chiếu về câu chữ nhưng vẫn chứa số hiệu văn bản giả; ngược lại, một câu trả lời dùng cách diễn đạt khác có thể hoàn toàn đúng về luật.

## 2. LegalHalBench

LegalHalBench gồm **1.988 câu hỏi**, bao phủ hơn **800 quy định pháp luật** khác nhau. Mỗi mẫu được tổ chức theo bộ ba:

- câu hỏi;
- quy định tham chiếu;
- câu trả lời tham chiếu.

Benchmark được thiết kế để đánh giá trực tiếp factuality của câu trả lời pháp lý thay vì chỉ đo khả năng bắt chước văn bản gold. Ngoài LegalHalBench, nhóm tác giả còn kiểm tra một số nhiệm vụ trong LawBench để xem phương pháp có làm suy giảm năng lực pháp lý tổng quát hay không.

## 3. Các chỉ số hallucination pháp lý

### 3.1. Non-Hallucinated Statute Rate – NHSR

NHSR là tỷ lệ các quy định được mô hình nêu ra mà không bị hallucination. Một quy định chỉ được xem là không bịa đặt khi **tên, số hiệu và nội dung** đều chính xác so với nguồn tham chiếu.

Chỉ số này đặc biệt quan trọng vì một hệ thống có thể trả lời đúng ý nhưng gắn sai căn cứ. Trong hệ thống pháp luật lao động Việt Nam, NHSR có thể được mở rộng để kiểm tra thêm:

- văn bản có tồn tại;
- điều/khoản/điểm có tồn tại trong đúng phiên bản;
- nội dung được trích khớp với bản có hiệu lực tại thời điểm hỏi.

### 3.2. Statute Relevance Rate – SRR

SRR đo mức độ quy định được viện dẫn thực sự liên quan đến câu hỏi và kết luận. Một văn bản có thể tồn tại và được trích chính xác nhưng không điều chỉnh tình huống đang hỏi. Đây là lỗi phổ biến của retrieval theo từ khóa khi một số thuật ngữ xuất hiện ở nhiều lĩnh vực.

### 3.3. Legal Claim Truthfulness – LCT

LCT đánh giá tính đúng của các mệnh đề pháp lý trong câu trả lời. Chỉ số này quan tâm đến nội dung kết luận, điều kiện, ngoại lệ và quan hệ suy luận chứ không chỉ kiểm tra tên văn bản.

Ba metric tạo thành ba lớp kiểm tra:

1. nguồn có thật và được trích đúng;
2. nguồn có liên quan;
3. kết luận rút ra từ nguồn có đúng hay không.

## 4. Xây dựng dữ liệu fine-tune

Do thiếu tập Legal QA quy mô lớn có citation chính xác, nhóm tác giả đề xuất quy trình tự động hai bước để tạo dữ liệu huấn luyện. Dữ liệu ban đầu được lấy từ các benchmark pháp lý công khai, trong đó có CAIL2018. Câu trả lời và quy định được chuẩn hóa để tạo các mẫu supervised fine-tuning có căn cứ.

Mục tiêu là tạo dữ liệu đủ lớn nhưng vẫn duy trì tính chính xác của statute citation. Quy trình tự động giúp giảm chi phí annotation, song phụ thuộc vào chất lượng corpus và bộ lọc. Trong triển khai thực tế, các mẫu có nguy cơ sai số hiệu hoặc sai nội dung nên được kiểm tra bằng luật sư hoặc quy tắc đối chiếu với cơ sở dữ liệu chính thức.

## 5. Phương pháp fine-tune hai giai đoạn

### 5.1. Supervised Fine-Tuning

Giai đoạn đầu huấn luyện mô hình trên các cặp câu hỏi–câu trả lời có căn cứ. SFT giúp mô hình học định dạng trả lời, cách nêu quy định và cách diễn giải nội dung pháp lý.

Tuy nhiên, SFT không bảo đảm mô hình loại bỏ hết hallucination, đặc biệt ở các câu hỏi khó hoặc quy định chưa được học tốt.

### 5.2. HIPO

HIPO là cơ chế preference optimization lặp, ưu tiên các mẫu khó. Ở vòng lặp thứ `i`, tập huấn luyện gồm:

- `x`: câu hỏi pháp lý;
- `y_w`: câu trả lời được chọn từ dữ liệu SFT;
- `y_l`: câu trả lời bị loại do mô hình ở vòng trước sinh ra.

NHSR và BERTScore được dùng để chọn mẫu. Một câu trả lời sinh ra sẽ bị loại khỏi tập huấn luyện tiếp theo nếu nó đã không còn hallucination và đủ tương đồng với câu trả lời chuẩn. Nhờ vậy, các mẫu dễ dần được bỏ đi, còn tập huấn luyện tập trung vào các trường hợp mô hình vẫn sai.

Hàm mất mát kết hợp:

- negative log-likelihood để học mạnh từ câu trả lời tốt;
- DPO loss để phân biệt câu trả lời được chọn và câu trả lời chứa hallucination.

Ý tưởng quan trọng là không chỉ dùng tín hiệu “tốt hơn/xấu hơn” nhị phân. Vì Legal QA thường yêu cầu nhớ chính xác nội dung quy định, mô hình cần học trực tiếp câu trả lời tốt thông qua NLL đồng thời tránh mẫu sai qua preference optimization.

## 6. Thiết lập thực nghiệm

Các baseline gồm:

- Qwen2-Instruct-7B;
- GLM4-Chat-9B;
- Llama 3.1-70B và 405B;
- GPT-4o-mini và GPT-4o;
- WisdomInterrogatory và LexiLaw.

Một số mô hình được ghép với bộ truy xuất BGE. Trong thí nghiệm RAG, truy vấn được dùng để lấy ba quy định có xác suất liên quan cao nhất từ corpus pháp lý xác thực, rồi đưa vào LLM.

Ngoài ba metric chuyên LegalHalBench, bài báo còn dùng METEOR, BERTScore và ROUGE-L để so sánh với câu trả lời tham chiếu. GPT-4-turbo đóng vai trò giám khảo pairwise để đánh giá mức độ hữu ích của câu trả lời.

## 7. Kết quả

Phương pháp hai giai đoạn đạt NHSR 38,353%. Theo báo cáo của bài, con số này vượt các baseline pháp lý và nhiều mô hình tổng quát quy mô lớn trong cùng thiết lập. So với base model chưa fine-tune:

- Statute Relevance Rate tăng 37,13%;
- Legal Claim Truthfulness tăng 6,56%.

Trong đánh giá pairwise về helpfulness, mô hình đề xuất đạt tỷ lệ thắng nổi trội trước nhiều mô hình so sánh. Các ablation cho thấy cả SFT, cơ chế chọn hard sample, NLL và DPO đều đóng góp vào kết quả.

Một điểm đáng chú ý là chỉ bổ sung RAG không tự động loại bỏ hallucination. Nếu bộ truy xuất trả về văn bản không liên quan hoặc mô hình không tuân thủ nguồn, câu trả lời vẫn có thể sai. Do đó, factuality cần được tối ưu và đánh giá cả ở tầng retrieval lẫn generation.

## 8. Kiểm chứng metric bằng con người

Để kiểm tra NHSR, nhóm tác giả lấy ngẫu nhiên 100 cặp hỏi đáp từ đầu ra của nhiều mô hình. Ba luật sư độc lập gán nhãn mỗi mẫu theo việc quy định được nêu có bị hallucination hay không. Nhãn đa số được dùng làm gold để tính độ phù hợp giữa metric tự động và đánh giá con người.

Với SRR và LCT, nhóm dùng Spearman và Pearson để đo tương quan giữa điểm do LLM đánh giá và điểm của con người. Thí nghiệm này củng cố tính hữu dụng của metric, nhưng không loại bỏ hoàn toàn sai lệch của LLM-as-a-judge.

## 9. Hạn chế

Hiệu quả HIPO tăng chậm dần theo số vòng và có xu hướng đạt trần. Tiếp tục lặp có thể không cải thiện, thậm chí làm suy giảm một số năng lực. Việc dùng câu trả lời sai ở vòng trước để kết luận “kiến thức chưa được học” cũng là một giả định đơn giản hóa: mô hình có thể biết thông tin nhưng thất bại do prompt, decoding hoặc nhiễu ngữ cảnh.

Benchmark tập trung vào một hệ thống pháp luật và ngôn ngữ cụ thể, nên khả năng chuyển sang luật Việt Nam cần được kiểm chứng. Các metric tự động phụ thuộc vào chất lượng gold statute và mô hình đánh giá.

## 10. Giá trị đối với đề tài luật lao động Việt Nam

Công trình cung cấp một bộ khung đánh giá rất phù hợp. Có thể xây các metric tương ứng:

- **Non-Hallucinated Provision Rate:** tỷ lệ điều/khoản/điểm được nêu tồn tại trong corpus;
- **Temporally Valid Provision Rate:** tỷ lệ căn cứ có hiệu lực tại `query_time`;
- **Provision Relevance Rate:** mức liên quan trực tiếp của căn cứ;
- **Legal Claim Truthfulness:** độ đúng từng mệnh đề;
- **Citation Completeness:** tỷ lệ mệnh đề cần căn cứ đã được dẫn nguồn;
- **Obsolete Citation Rate:** tỷ lệ trích bản đã hết hiệu lực hoặc bị thay thế.

HIPO cũng gợi ý cách tạo **temporal hard negatives**: cùng một điều luật nhưng lấy phiên bản gần giống về ngữ nghĩa và không còn hiệu lực. Các mẫu này có giá trị cao hơn negative ngẫu nhiên vì buộc mô hình học phân biệt phiên bản pháp lý.

## 11. Kết luận

Bài báo chuyển trọng tâm đánh giá từ độ tương đồng câu chữ sang factuality có cấu trúc. LegalHalBench, NHSR, SRR và LCT cho phép phân tích lỗi ở ba tầng: căn cứ có thật, căn cứ liên quan và kết luận đúng. Phương pháp SFT + HIPO chứng minh rằng fine-tune theo hard samples có thể giảm hallucination, nhưng vẫn cần retrieval đáng tin cậy, kiểm chứng citation và đánh giá con người. Đây là nguồn tham khảo trực tiếp để thiết kế benchmark factuality và temporal validity cho hệ thống hỏi đáp luật lao động Việt Nam.
