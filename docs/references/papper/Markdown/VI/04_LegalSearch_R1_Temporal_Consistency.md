# LegalSearch-R1: Tăng tính nhất quán thời gian trong tìm kiếm pháp lý tác tử bằng học tăng cường

---
source_pdf: "04_LegalSearch_R1_Temporal_Consistency.pdf"
pages: 18
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, giữ các thông tin thực nghiệm, metric và hạn chế quan trọng; ví dụ, công thức và tài liệu tham khảo được rút gọn khi không ảnh hưởng nội dung nghiên cứu."
---

## Thông tin công trình

**Tên gốc:** *Can LLMs Time Travel? Enhancing Temporal Consistency in Legal Agentic Search through Reinforcement Learning*  
**Tác giả:** Wei Fan và cộng sự, HKUST, Tsinghua University và University of Waterloo.  
**Phiên bản:** arXiv:2605.25920v1, ngày 25-05-2026.  
**Mã nguồn/dữ liệu:** LegalSearch-R1.

## Tóm tắt

Các LLM có khả năng tìm kiếm nhiều bước đã cho thấy tiềm năng trong suy luận pháp lý, nhưng thường bỏ qua một ràng buộc nền tảng: luật áp dụng phải phù hợp với thời điểm của sự kiện. Áp dụng hồi tố một phiên bản luật ban hành sau thời điểm xảy ra vụ việc có thể đảo ngược hoàn toàn kết luận pháp lý.

Nghiên cứu chỉ ra ba vấn đề. Thứ nhất, LLM pháp lý có **temporal bias** gắn với dữ liệu và thời điểm cắt tri thức. Thứ hai, search agent hiếm khi chủ động đưa mốc thời gian vào truy vấn. Thứ ba, web search không đủ để truy xuất chính xác điều luật và phiên bản cần viện dẫn.

Nhóm tác giả đề xuất **LegalSearch-R1**, một framework học tăng cường end-to-end kết hợp:

- local statute RAG để truy xuất chính xác điều luật theo phiên bản;
- web search để tìm giải thích, án lệ và kiến thức ngoài corpus luật;
- dữ liệu huấn luyện được lập chỉ mục theo nhiều thời kỳ sửa đổi;
- entropy-based advantage shaping để thúc đẩy agent học cách lập truy vấn có điều kiện thời gian.

Benchmark gồm 13 nhiệm vụ pháp lý. Agent 7B vượt các deep-research framework và legal LLM mạnh từ 12,9% đến 29,8%, cải thiện 57,7%–80,3% về temporal consistency và tổng quát hóa tốt sang các nhiệm vụ ngoài miền.

## 1. Lỗi không nhất quán thời gian

Bài báo minh họa bằng vụ việc năm 2010 liên quan đến điều kiện hưởng án treo theo Điều 74 Bộ luật Hình sự Trung Quốc. Phiên bản năm 2009 chỉ loại trừ người tái phạm, trong khi phiên bản sửa đổi năm 2023 còn loại trừ người cầm đầu nhóm tội phạm. Nếu agent truy xuất bản 2023 cho vụ việc năm 2010, kết luận bị đảo ngược.

Từ ví dụ này, nhóm tác giả đặt vấn đề **lex retro non agit**: luật về nguyên tắc không hồi tố, nên hệ thống phải đồng bộ ba loại thời gian:

1. thời điểm sự kiện pháp lý xảy ra;
2. khoảng hiệu lực của điều luật;
3. thời điểm của nguồn giải thích hoặc tiền lệ được viện dẫn.

Một agent chỉ biết “tìm thêm thông tin” nhưng không học cách ràng buộc thời gian vẫn có thể tạo câu trả lời giàu nguồn nhưng sai chế độ pháp luật.

## 2. Phát hiện về temporal bias

Các thử nghiệm ban đầu cho thấy:

- mô hình có xu hướng trả lời theo luật gần thời điểm cắt dữ liệu huấn luyện;
- khi câu hỏi chứa mốc lịch sử, agent vẫn thường dùng truy vấn chung chung như “criminal law probation article” thay vì “2010 criminal law probation article”;
- kết quả web hiện hành có độ nổi bật cao và lấn át nguồn lịch sử;
- statute recitation bằng web search thường thiếu câu chữ chính xác, số điều hoặc provenance phiên bản.

Vì vậy, tính nhất quán thời gian không thể giao hoàn toàn cho generation. Nó phải được đưa vào lập kế hoạch truy vấn và retrieval.

## 3. Benchmark theo thời gian

### 3.1. Nhiệm vụ trong miền

Benchmark có 7 nhiệm vụ pháp lý trong miền:

- **KQA – Knowledge Question Answering:** câu hỏi kiến thức pháp lý;
- **CCP – Criminal Charge Prediction:** dự đoán tội danh;
- **PTP – Prison Term Prediction:** dự đoán thời hạn tù;
- **LAR – Legal Article Recitation:** đọc đúng toàn văn điều luật đang có hiệu lực tại thời điểm hỏi;
- **LAP – Legal Article Prediction:** chọn điều luật áp dụng;
- **LCA – Legal Case Analysis:** phân tích tình huống pháp lý;
- **LCS – Legal Consultation:** tư vấn pháp lý có căn cứ.

Dữ liệu huấn luyện gồm 3.584 mẫu, tương ứng 512 mẫu cho mỗi nhiệm vụ. Tập kiểm thử trong miền có 896 mẫu, 128 mẫu cho mỗi nhiệm vụ.

### 3.2. Nhiệm vụ ngoài miền

Sáu nhiệm vụ ngoài miền được lấy từ các kỳ thi nghề nghiệp/pháp lý có năm công bố rõ ràng:

- CPA;
- Patent Agent Examination;
- National Judicial Examination;
- Unified National Graduate Entrance Examination;
- Legal Basic Knowledge;
- Professional Fundamentals Examination.

Tập ngoài miền gồm 768 mẫu, trong đó 571 mẫu, khoảng 74%, chứa temporal reference tường minh.

### 3.3. Corpus điều luật

Local RAG được xây trên 16 đạo luật lớn của Trung Quốc với toàn bộ phiên bản sửa đổi lịch sử. Mỗi chunk điều luật được gán:

- `t_from`: ngày bắt đầu hiệu lực;
- `t_to`: ngày kết thúc hiệu lực;
- số điều/chương;
- luật nguồn;
- toàn văn điều khoản;
- provenance của phiên bản.

## 4. Bộ công cụ của agent

LegalSearch-R1 có ba công cụ:

1. **`web_search`** – tìm nguồn pháp lý rộng như giải thích, phân tích vụ việc và bài bình luận;
2. **`browse_webpage`** – mở nguồn được tìm thấy và trích nội dung liên quan;
3. **`rag_retrieve`** – truy xuất điều luật từ corpus cục bộ đã lập chỉ mục theo thời gian.

Thiết kế này tách hai yêu cầu thường xung đột:

- web search có độ bao phủ tốt nhưng không ổn định ở cấp điều luật;
- local RAG chính xác ở cấp điều và phiên bản nhưng không chứa toàn bộ bình luận pháp lý.

Agent được học cách phối hợp cả hai thay vì buộc một công cụ xử lý mọi loại tri thức.

## 5. Temporal-Enhanced Statute RAG

Pipeline truy xuất gồm bốn giai đoạn.

### 5.1. Phân tích truy vấn

LLM query analyzer trích xuất:

- mốc thời gian và chuẩn hóa thành ngày;
- số điều, số chương;
- tên luật;
- legal keywords;
- loại nhiệm vụ.

### 5.2. Lọc thời gian

Chỉ các điều khoản có validity window giao với thời gian truy vấn mới được giữ lại. Đây là bước hard filtering trước tính điểm ngữ nghĩa.

### 5.3. Ba kênh retrieval

Các candidate hợp lệ theo thời gian được chấm song song:

- exact keyword matching, trọng số 3,0;
- dense retrieval bằng FAISS và embedding pháp lý tiếng Trung, trọng số 2,0;
- BM25, trọng số 1,0.

### 5.4. Hợp nhất xếp hạng

Reciprocal Rank Fusion hợp nhất ba danh sách. Top-k kết quả trả về toàn văn điều luật cùng temporal provenance.

Cấu trúc này đặc biệt quan trọng cho LAR, nơi hệ thống phải đọc đúng câu chữ của phiên bản đang hiệu lực chứ không chỉ đưa câu trả lời ngữ nghĩa gần đúng.

## 6. Học tăng cường tác tử

Agent được huấn luyện bằng GRPO trên dữ liệu có chỉ mục thời gian trải qua 13 phiên bản sửa đổi.

Reward trước hết kiểm tra định dạng trajectory, bao gồm thẻ XML cân bằng và kế hoạch ở vòng đầu. Nếu định dạng sai, reward bằng 0. Nếu hợp lệ, hệ thống dùng scoring theo nhiệm vụ:

- LAR: ROUGE-L ở mức ký tự với ngưỡng nghiêm ngặt;
- CCP: unordered matching có chuẩn hóa hậu tố;
- LCS: LLM judge đánh giá cả kết luận và căn cứ pháp lý;
- các nhiệm vụ còn lại: exact match/accuracy.

### Entropy-based advantage shaping

Việc quyết định có đưa thời gian vào search query hay không là quyết định ở bước planning có entropy cao. Nhóm tác giả bổ sung shaping term dựa trên entropy vào advantage của token lập kế hoạch. Thành phần này:

- tăng tín hiệu học cho token quyết định chiến lược tìm kiếm;
- giúp temporal query xuất hiện sớm hơn trong huấn luyện;
- tránh entropy collapse;
- không cần nhãn trực tiếp cho từng search query.

Nói cách khác, agent học hành vi “thêm năm/thời kỳ vào truy vấn” từ reward của câu trả lời cuối.

## 7. Baseline

Nghiên cứu so sánh với bốn nhóm:

- **Legal LLM:** DISC-LawLLM, LegalDelta;
- **Vanilla LLM:** GPT-4o-mini, Qwen-2.5-7B, Qwen-3 8B/14B/30B-A3B;
- **Large Reasoning Model:** o4-mini, QwQ-32B, Qwen-3-30B-A3B thinking, DeepSeek-V3.2;
- **Deep Research agent:** Search-R1, DeepResearcher, DeepPlanner.

Các deep-research baseline dùng cùng backbone Qwen-2.5-7B-Instruct và được huấn luyện trên cùng dữ liệu để so sánh công bằng.

## 8. Kết quả chính

### 8.1. Trong miền

LegalSearch-R1 đạt điểm trung bình **55,90** trên 7 nhiệm vụ.

- DeepPlanner, baseline deep research mạnh nhất, đạt 39,19; LegalSearch-R1 cao hơn 42,7%.
- DeepSeek-V3.2 đạt 50,56; agent 7B cao hơn 10,6%.
- LegalDelta đạt khoảng 48,7.

Kết quả nổi bật nhất là LAR:

- LegalSearch-R1: **96,73 ROUGE-L**;
- DeepSeek-V3.2: 63,30;
- các deep-research agent còn lại thấp hơn hơn 42 điểm.

Khoảng cách này xác nhận vai trò của local statute RAG trong việc lấy đúng toàn văn điều luật. Khi loại LAR, agent vẫn vượt DeepPlanner 33,7% và cạnh tranh với mô hình suy luận lớn hơn nhiều.

Một số điểm theo nhiệm vụ của LegalSearch-R1:

| Nhiệm vụ | Điểm |
|---|---:|
| LAR | 96,73 ROUGE-L |
| LCS | 35,16 |
| KQA | 50,00 |
| LAP | 87,50 |
| CCP | 62,50 |
| PTP | 13,28 |
| LCA | 46,09 |
| Trung bình | 55,90 |

### 8.2. Ngoài miền

Agent duy trì lợi thế trên sáu kỳ thi ngoài miền dù không huấn luyện trực tiếp trên các domain này. Điều đó cho thấy chiến lược tìm kiếm theo thời gian và phối hợp công cụ có khả năng chuyển giao, thay vì chỉ ghi nhớ dạng câu hỏi trong tập huấn luyện.

### 8.3. Temporal awareness

Baseline tạo khoảng 97–227 search query có temporal reference. LegalSearch-R1 tạo:

- 502 truy vấn temporal trong miền;
- 537 truy vấn temporal ngoài miền.

Mức tăng là 121%–454%. Trong quá trình huấn luyện, số temporal query tăng từ khoảng 100 lên trên 250. Kết quả cho thấy agent học chủ động đưa điều kiện thời gian vào truy vấn chỉ từ RL outcome.

Nghiên cứu báo cáo cải thiện **57,7%–80,3%** về temporal consistency so với baseline.

### 8.4. Ablation của local RAG

Biến thể bỏ `rag_retrieve`, chỉ giữ web search và browse, hội tụ ở reward 0,469. Mô hình đầy đủ đạt 0,561. Tác động rõ nhất ở LAR, nơi web search không thể bảo đảm câu chữ điều luật và đúng phiên bản.

## 9. Case study về di chúc

Một vụ thừa kế giai đoạn 2001–2004 có ba di chúc xung đột: tự viết, công chứng và ghi âm. Luật Dân sự có hiệu lực từ năm 2021 quy định di chúc sau cùng được ưu tiên, nhưng Luật Thừa kế cũ quy định di chúc ghi âm không thể hủy hoặc thay đổi di chúc công chứng.

Agent thực hiện:

1. web search để nhận diện rằng pháp luật về thứ tự ưu tiên đã thay đổi năm 2021;
2. local RAG với temporal context 2001–2004;
3. truy xuất đúng Điều 20 Luật Thừa kế cũ;
4. kết luận di chúc công chứng năm 2002 được ưu tiên.

Nếu không lọc thời gian, baseline dùng Bộ luật Dân sự 2021 và trả lời ngược.

## 10. Hạn chế

- Dữ liệu chỉ thuộc hệ thống pháp luật Trung Quốc và tiếng Trung.
- Khả năng chuyển sang common law chưa được đánh giá; án lệ có vai trò khác với luật thành văn.
- Corpus RAG chỉ chứa statutory provisions, chưa chứa judicial precedent.
- Một số legal LLM không được đưa vào vì không công khai weights hoặc không tuân thủ định dạng đánh giá.
- Temporal alignment trong các tình huống có quy định chuyển tiếp, hồi tố có lợi hoặc xung đột pháp luật phức tạp hơn interval filtering đơn giản.

## 11. Kết luận

LegalSearch-R1 xem temporal consistency và precise statute matching là hai vấn đề trung tâm của legal agentic search. Hệ thống kết hợp local RAG theo phiên bản với web search, đồng thời dùng RL để học chiến lược truy vấn có thời gian.

Kết quả cho thấy một agent 7B có tool use và retrieval đúng thiết kế có thể vượt nhiều mô hình lớn hơn. Đóng góp quan trọng nhất đối với nghiên cứu legal RAG là bằng chứng rằng temporality phải được đưa vào **query planning, corpus indexing, filtering và reward**, không chỉ thêm vào prompt ở bước sinh câu trả lời.

## Giá trị đối với hệ thống hỏi đáp pháp luật lao động Việt Nam

Có thể kế thừa trực tiếp:

- lập chỉ mục từng phiên bản Điều/Khoản với `valid_from`–`valid_to`;
- query-time extraction cho ngày xảy ra quan hệ lao động;
- temporal hard filter trước BM25/dense/reranking;
- hybrid exact match + BM25 + dense + RRF;
- local statute RAG cho văn bản chính xác và web/knowledge search cho giải thích rộng;
- temporal contrast benchmark: cùng một câu hỏi nhưng thời điểm khác nhau có đáp án khác;
- đo temporal-query rate, temporal consistency và obsolete-statute retrieval rate;
- dùng temporal negatives trong fine-tuning retriever hoặc RL agent.

Do phạm vi khóa luận có hạn, thành phần RL agent có thể là hướng mở rộng. Phiên bản khả thi trước tiên là pipeline deterministic: time resolver → temporal filter → hybrid retrieval → graph expansion → reranker → generation có citation.
