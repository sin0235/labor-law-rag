# Nghiên cứu Legal RAG — Bộ Tổng Hợp Markdown Tiếng Việt

Tập hợp 26 bản chuyển ngữ học thuật có cấu trúc phục vụ nghiên cứu đề tài Legal RAG. Đối chiếu PDF gốc khi trích dẫn nguyên văn.

---

<!-- TÀI LIỆU 01: 01_Graph_RAG_for_Legal_Norms.md -->

# Graph RAG cho quy phạm pháp luật: Cách tiếp cận nhận biết cấu trúc và thời gian

---
source_pdf: "01_Graph_RAG_for_Legal_Norms.pdf"
pages: 22
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật phục vụ nghiên cứu. Nội dung được tổ chức lại theo mục; các đoạn lặp do trích xuất PDF, danh mục tài liệu tham khảo và chi tiết trình bày hình được rút gọn hoặc giữ nguyên khi cần."
---

## Thông tin công trình

**Tên trong bản PDF:** *An Ontology-Driven Graph RAG for Legal Norms: A Structural, Temporal, and Deterministic Approach*  
**Tác giả:** Hudson de Martim, Thượng viện Liên bang Brazil  
**Phiên bản:** arXiv:2505.00039v5, ngày 11-09-2025.

## Tóm tắt

Các hệ thống Retrieval-Augmented Generation trong lĩnh vực pháp luật gặp một hạn chế căn bản: truy xuất văn bản phẳng không nhận biết được cấu trúc phân cấp, lịch sử biến đổi và quan hệ nhân quả của pháp luật. Hệ quả là hệ thống có thể truy xuất nhầm phiên bản, trộn quy định ở các thời điểm khác nhau và sinh câu trả lời lỗi thời hoặc không thể kiểm toán.

Bài báo đề xuất **Structure-Aware Temporal Graph RAG (SAT-Graph RAG)**, một khung Graph RAG dựa trên ontology, trong đó cấu trúc hình thức và quá trình phát triển theo thời gian của quy phạm được mô hình hóa tường minh. Mô hình kế thừa tư tưởng LRMoo và phân biệt:

- **Work**: thực thể pháp lý trừu tượng, giữ nguyên định danh dù nội dung thay đổi;
- **Expression theo thời gian**: trạng thái nội dung của Work tại một thời điểm;
- **Expression theo ngôn ngữ**: cách diễn đạt cụ thể của trạng thái đó bằng một ngôn ngữ;
- **Action**: sự kiện lập pháp làm phát sinh, sửa đổi, thay thế hoặc chấm dứt hiệu lực của một phiên bản.

Mô hình tái sử dụng các phiên bản thành phần không thay đổi khi tạo trạng thái mới của cấu trúc cấp trên, nhờ đó giảm trùng lặp dữ liệu. Các sự kiện lập pháp được “vật thể hóa” thành nút độc lập để có thể truy vấn trực tiếp nguyên nhân của thay đổi. Trên nền graph này, một query planner áp dụng các chính sách tường minh nhằm giải quyết có tính xác định ba lớp truy vấn chính: truy xuất tại một thời điểm, phân tích tác động theo cấu trúc phân cấp và tái dựng provenance có thể kiểm toán.

Nghiên cứu minh họa cách tiếp cận bằng Hiến pháp Liên bang Brazil và lập luận rằng SAT-Graph RAG cung cấp nền truy xuất đúng thời gian, có thể kiểm chứng và phù hợp hơn cho các hệ thống AI pháp lý có độ rủi ro cao.

**Từ khóa:** Graph RAG, legal knowledge graph, mô hình thời gian, provenance, computational law, legal ontology, deterministic retrieval, LRMoo.

## 1. Động cơ nghiên cứu

Pháp luật không phải là tập hợp các đoạn văn độc lập. Mỗi văn bản có cấu trúc chính thức như phần, tiêu đề, chương, mục, điều, khoản và điểm; đồng thời liên kết với nhiều văn bản khác qua dẫn chiếu, sửa đổi và văn bản quy định chi tiết. Quan trọng hơn, nội dung pháp luật liên tục tiến hóa qua sửa đổi, bãi bỏ, thay thế và hợp nhất.

Một hệ thống RAG “không biết thời gian” thường chỉ tìm đoạn có độ tương đồng ngữ nghĩa cao nhất. Khi người dùng hỏi quy định tại một ngày trong quá khứ, hệ thống vẫn có thể trả về văn bản hiện hành hoặc một văn bản sửa đổi được ban hành sau thời điểm đó. Trong lĩnh vực pháp luật, lỗi kiểu này là lỗi **anachronistic**: áp dụng trạng thái pháp luật của thời điểm khác vào câu hỏi hiện tại.

Tác giả cho rằng để xây dựng AI pháp lý đáng tin cậy, tầng truy xuất phải biểu diễn trực tiếp:

1. cấu trúc phân cấp chính thức của văn bản;
2. định danh ổn định của từng thành phần pháp lý;
3. các phiên bản có khoảng hiệu lực;
4. sự kiện làm phát sinh chuyển đổi phiên bản;
5. provenance của từng nội dung có thể truy xuất.

Khác với Graph RAG truyền thống thường phát hiện “community” từ quan hệ ngữ nghĩa trong corpus, SAT-Graph RAG lấy chính cấu trúc do cơ quan lập pháp công bố làm xương sống của graph. Mô hình kết hợp hai góc nhìn:

- **Structure-Aware Graph RAG**: sử dụng cấu trúc phần–chương–điều–khoản làm graph backbone;
- **Temporal Graph RAG**: biểu diễn lịch sử phiên bản của từng thành phần trong cấu trúc đó.

## 2. Khoảng trống từ nghiên cứu liên quan

Các nghiên cứu RAG cho thấy bộ truy xuất ngoài giúp mô hình ngôn ngữ xử lý nhiệm vụ tri thức và cập nhật dữ liệu tốt hơn. Graph RAG mở rộng ý tưởng này bằng graph trung gian phục vụ tổng hợp thông tin ở cấp corpus. Trong miền pháp luật, nhiều nghiên cứu đã bổ sung graph điều luật, cấu trúc văn bản hoặc mạng dẫn chiếu để cải thiện statutory retrieval và legal QA.

Song song, Temporal Knowledge Graph đã có nhiều phương pháp biểu diễn sự kiện và trạng thái theo thời gian. Các chuẩn như Akoma Ntoso cũng mô hình hóa cấu trúc, metadata và lịch sử thay đổi của văn bản pháp luật.

Tuy vậy, bài báo xác định ba khoảng trống:

1. đa số legal RAG vẫn chia văn bản thành chunk phẳng và chưa coi cấu trúc quy phạm là thành phần bắt buộc của retrieval;
2. nghiên cứu temporal KG thường tập trung representation learning hoặc link prediction, ít kết hợp versioning cấp điều/khoản với RAG và provenance ở quy mô lớn;
3. thiếu benchmark đánh giá đồng thời retrieval pháp lý, đúng phiên bản thời gian và bảo toàn cấu trúc phân cấp.

SAT-Graph RAG được thiết kế để kết hợp các hướng này trong một kiến trúc thống nhất.

## 3. Nền tảng ontology

### 3.1. Bốn loại thực thể chính

Mô hình sử dụng bốn lớp nút:

1. **Norm (Work)**  
   Đại diện cho văn bản/quy phạm như một sáng tạo pháp lý trừu tượng, ví dụ “Hiến pháp Liên bang Brazil năm 1988”. Norm giữ nguyên định danh độc lập với câu chữ ở từng thời điểm.

2. **Component (Component Work)**  
   Đại diện cho thành phần phân cấp như tiêu đề, chương, điều, khoản hoặc mục. Component duy trì định danh khái niệm khi văn bản của nó được sửa đổi.

3. **Temporal Version - TV/CTV**  
   Đại diện cho trạng thái ngữ nghĩa không phụ thuộc ngôn ngữ của Norm hoặc Component trong một khoảng thời gian. CTV là Temporal Version của một Component.

4. **Language Version - LV/CLV**  
   Đại diện cho cách thể hiện bằng văn bản của một Temporal Version trong một ngôn ngữ cụ thể. CLV là Language Version của CTV.

Nhờ phân lớp này, graph tách được ba câu hỏi: thực thể nào đang được nói đến, trạng thái nào của thực thể có hiệu lực tại thời điểm hỏi và trạng thái đó được diễn đạt bằng văn bản nào.

### 3.2. Text Unit

Nội dung dùng cho retrieval được lưu thành **Text Unit**. Text Unit không nối trực tiếp với Component trừu tượng mà nối với CLV cụ thể. Vì vậy mỗi đoạn được embedding và truy xuất đều gắn rõ:

- thành phần pháp lý;
- phiên bản thời gian;
- ngôn ngữ;
- nguồn và provenance.

Cách nối này tránh việc một đoạn văn “không thời gian” đại diện mơ hồ cho nhiều trạng thái pháp luật khác nhau.

### 3.3. Quy trình xây graph

Thay vì chunk theo số ký tự, pipeline bắt đầu bằng **semantic segmentation nhận biết cấu trúc**. Parser hoặc LLM chuyên biệt nhận dạng các phần, chương, điều, khoản, điểm và quan hệ cha–con. Sau bước kiểm tra của con người, hệ thống tạo Norm và Component nodes để hình thành graph phân cấp.

Với mỗi lần một thành phần được ban hành hoặc sửa đổi, hệ thống tạo CTV mới và CLV tương ứng. Text Unit của nội dung mới được gắn vào CLV. Khi bổ sung bản dịch chính thức, Norm, Component và CTV không cần tạo lại; chỉ cần thêm LV/CLV của ngôn ngữ mới và các Text Unit tương ứng.

### 3.4. Tổng hợp phiên bản theo cấu trúc

Nếu một khoản trong một điều được sửa đổi, toàn bộ trạng thái của điều, chương hoặc tiêu đề cấp trên về mặt logic cũng thay đổi. Tuy nhiên, sao chép lại mọi thành phần con sẽ gây nổ dữ liệu.

Bài báo đề xuất mô hình aggregation trong đó phiên bản mới của nút cấp trên tham chiếu lại các CTV của thành phần con không đổi và chỉ thay thế CTV của thành phần thực sự bị sửa đổi. Cách này:

- bảo toàn cấu trúc tại mọi thời điểm;
- tránh nhân bản văn bản không đổi;
- cho phép dựng snapshot pháp luật có tính xác định;
- hỗ trợ truy vấn toàn bộ phạm vi một chương hoặc điều.

## 4. Mô hình hóa sự kiện lập pháp và nhân quả

Một thay đổi pháp luật không chỉ là hai đoạn văn “trước” và “sau”. Nó có nguyên nhân pháp lý cụ thể như điều khoản sửa đổi trong một đạo luật hoặc amendment.

SAT-Graph RAG tạo một nút **Action** cho mỗi lệnh lập pháp. Action có thể:

- chấm dứt hiệu lực của CTV cũ;
- tạo CTV mới;
- thêm, xóa, thay thế hoặc đổi tên Component;
- nối tới văn bản nguồn chứa lệnh sửa đổi;
- chứa Text Unit mô tả bằng ngôn ngữ tự nhiên tác động của sự kiện.

Action trở thành thực thể truy xuất được. Người dùng không chỉ hỏi “văn bản hiện tại là gì” mà còn có thể hỏi “vì sao nội dung này thay đổi”, “văn bản nào đã sửa nó” và “chuỗi sửa đổi dẫn đến trạng thái hiện nay gồm những sự kiện nào”.

## 5. Retrieval đa khía cạnh

Hệ thống không embedding duy nhất nội dung quy phạm. Nó có thể tạo nhiều Text Unit cho các khía cạnh khác nhau:

- nội dung pháp lý nguyên bản;
- metadata cấu trúc;
- mô tả phiên bản và khoảng hiệu lực;
- mô tả sự kiện sửa đổi;
- quan hệ chủ đề và quan hệ giữa văn bản;
- provenance.

Nhờ đó, “ngữ cảnh của quy phạm” cũng có thể được tìm kiếm như chính câu chữ của quy phạm. Vector retrieval được dùng để tìm candidate, nhưng quyết định cuối về cấu trúc và thời gian do graph traversal cùng policy tường minh thực hiện.

## 6. Query planner và truy xuất có tính xác định

Một LLM có thể đóng vai trò query planner để chuyển câu hỏi tự nhiên thành ràng buộc có cấu trúc. Planner phải nhận diện:

- Component hoặc Norm mục tiêu;
- mốc thời gian hoặc khoảng thời gian;
- phạm vi thành viên trong cấu trúc;
- ngôn ngữ;
- mức chi tiết;
- loại kết quả: nội dung, thay đổi, provenance hay tổng hợp.

LLM không tự quyết định phiên bản nào đúng. Nó lập kế hoạch; graph engine thực hiện truy vấn xác định theo các policy đã công bố.

### 6.1. Truy xuất tại một thời điểm

Ví dụ: “Các quyền xã hội được liệt kê trong Điều 6 Hiến pháp Brazil năm 1999 là gì?”

Quy trình:

1. ánh xạ “Điều 6” tới ComponentID chuẩn;
2. phân giải “năm 1999” thành khoảng `[1999-01-01, 1999-12-31]`;
3. lấy Điều 6 và các thành phần con có nội dung;
4. chọn CTV thỏa điều kiện `valid_start ≤ t < valid_end`;
5. nếu trong năm có nhiều CTV, áp dụng policy như `SnapshotLast` và công khai policy;
6. lấy CLV/Text Unit đúng ngôn ngữ;
7. sinh câu trả lời thiên về trích xuất và gắn citation tới CTV/CLV/Action.

RAG phẳng có xu hướng lấy bản hiện hành và có thể đưa các quyền được bổ sung sau năm 1999 vào câu trả lời. SAT-Graph RAG loại lỗi này bằng temporal constraint trước bước sinh.

### 6.2. Phân tích tác động theo cấu trúc

Với câu hỏi kiểu “Những thay đổi nào đã tác động đến Chương II trong giai đoạn X–Y?”, planner:

1. xác định scope và policy membership;
2. lấy toàn bộ Component con thuộc scope;
3. tìm Action tác động lên CTV của các Component đó trong khoảng thời gian;
4. dùng Text Unit mô tả Action để tạo bản tổng hợp theo cấu trúc.

Đầu ra có thể nhóm thay đổi theo chương, điều và loại hành vi sửa đổi, đồng thời giữ liên kết tới nguồn lập pháp.

### 6.3. Tái dựng provenance

Với truy vấn yêu cầu nguồn gốc của một cụm từ hoặc quy định, hệ thống:

1. phân tích câu hỏi và ràng buộc;
2. phân giải phạm vi cấu trúc;
3. tìm text span trong tập Text Unit đã thu hẹp;
4. truy từ CLV/CTV về Action làm phát sinh phiên bản;
5. lần theo chuỗi Action trước đó;
6. tạo báo cáo provenance gồm trạng thái trước, trạng thái sau, văn bản sửa đổi và thời điểm.

## 7. Nghiên cứu tình huống: Điều 6 Hiến pháp Brazil

Bài báo dùng Hiến pháp Liên bang Brazil năm 1988 và các Constitutional Amendment đến đầu năm 2024. Điều 6, quy định các quyền xã hội, được chọn vì đã sửa đổi nhiều lần.

Ví dụ, Constitutional Amendment số 26 ngày 14-02-2000 bổ sung quyền về nhà ở. Trong graph:

- một Action đại diện cho lệnh sửa đổi được tạo;
- Action chấm dứt CTV của phần mở đầu Điều 6 có từ năm 1988;
- Action tạo CTV mới có hiệu lực ngày 14-02-2000;
- CLV mới chứa câu chữ cập nhật;
- các Temporal Version cấp chương và tiêu đề được cập nhật bằng aggregation, tái sử dụng phiên bản của thành phần anh em không đổi.

Kết quả là thay đổi có bản ghi nhân quả, đúng thời gian và truy vết đầy đủ.

## 8. Kiến trúc triển khai minh họa

Tác giả mô tả kiến trúc công nghệ có thể gồm:

1. **Kho quan hệ–vector**: lưu bảng Theme, Norm, Component, Temporal Version, Language Version, Action và Text Unit; cột vector nằm cùng nội dung Text Unit. Ví dụ được nêu là Oracle Database 23ai, nhưng framework không phụ thuộc nhà cung cấp.
2. **Embedding model**: mô hình mã nguồn mở, đa ngôn ngữ và có thể self-host như Qwen3 Embedding.
3. **Generation module**: LLM có ngữ cảnh dài như Gemini 1.5 Flash để tổng hợp từ bằng chứng đã truy xuất.

Có thể thay bằng Neo4j, Pinecone, FAISS hoặc các tổ hợp graph/vector/LLM khác.

## 9. Đánh giá và metric được đề xuất

Bài báo chủ yếu đánh giá định tính và thừa nhận cần benchmark chuyên dụng. Tác giả đề xuất xây testbed trên corpus có lịch sử sửa đổi phức tạp với query–answer được gán nhãn.

### Truy xuất thời gian

- **Temporal Precision**: tỷ lệ CTV được truy xuất thực sự có hiệu lực tại ngày/khoảng hỏi.
- **Temporal Recall**: tỷ lệ CTV đúng trong ground truth được hệ thống tìm thấy.

### Phân tích tác động

- **Action-Attribution Accuracy**: F1 khi nhận diện đúng toàn bộ Action tác động lên scope và cửa sổ thời gian.
- **Summary Completeness**: tỷ lệ thay đổi chuẩn được bao phủ trong bản tổng hợp.

### Provenance

- **Causal-Chain Completeness**: tỷ lệ chuỗi Action chuẩn được tái dựng đầy đủ và đúng thứ tự.

### Đánh giá người dùng

- thời gian giảm được khi nghiên cứu lịch sử pháp luật;
- mức độ tin cậy cảm nhận;
- khả năng kiểm toán và xác minh câu trả lời.

## 10. Thảo luận và hạn chế

### 10.1. Khả năng mở rộng

Triển khai ở quy mô quốc gia đòi hỏi pipeline ingestion tự động kết hợp human-in-the-loop, index được tính trước, materialized temporal snapshot và cập nhật gia tăng. Đây là đánh đổi: tăng chi phí quản trị dữ liệu để đạt tính xác định và hiệu năng phù hợp với ứng dụng rủi ro cao.

### 10.2. Phụ thuộc dữ liệu đầu vào

Tính xác định không tự bảo đảm tính đúng. Nếu khoảng hiệu lực hoặc metadata Action sai, hệ thống sẽ truy xuất sai một cách có hệ thống. Biện pháp giảm thiểu gồm:

- đối chiếu nhiều nguồn;
- confidence score;
- quy trình kiểm duyệt và rollback;
- audit log bất biến;
- kiểm tra bởi chuyên gia.

### 10.3. Khả năng khái quát

Ontology phù hợp nhất với luật thành văn có hierarchy và amendment rõ ràng. Khi áp dụng cho án lệ, trọng tâm phải chuyển sang citation graph, cấp xét xử và sự biến đổi của tiền lệ. Hợp đồng hoặc quy định có cấu trúc không đồng nhất cần parser chuyên biệt.

Nguyên tắc tách cấu trúc trừu tượng khỏi expression theo thời gian và mô hình hóa thay đổi bằng event cũng có thể áp dụng cho hợp đồng thương mại, tài liệu kỹ thuật, API version và tài liệu phần mềm.

### 10.4. Đạo đức và thực hành pháp lý

Hệ thống nên tạo **câu trả lời hỗ trợ có thể kiểm chứng**, không thay thế tư vấn pháp lý. Các yêu cầu chính:

- minh bạch policy phân giải thời gian và phạm vi;
- công khai provenance;
- tránh tạo khoảng cách tiếp cận do chỉ các hệ thống pháp luật giàu dữ liệu mới triển khai được;
- kiểm toán quá trình curation và cập nhật graph.

## 11. Kết luận

SAT-Graph RAG biến cấu trúc chính thức, phiên bản thời gian và sự kiện lập pháp thành các thực thể nối kết trực tiếp. Hệ thống nhờ đó chuyển một phần retrieval pháp lý từ tìm kiếm xác suất thuần túy sang quy trình có policy, có tính tái lập và có thể kiểm toán.

Các đóng góp chính gồm:

- biểu diễn nhiều lớp tách Work, Temporal Expression và Language Expression;
- aggregation phiên bản bằng tái sử dụng thành phần không đổi;
- Action node cho nguyên nhân sửa đổi;
- Text Unit đa khía cạnh cho nội dung, metadata và provenance;
- planner thống nhất cho point-in-time retrieval, impact analysis và causal-lineage reconstruction.

Nghiên cứu tương lai gồm công bố ontology OWL, xây benchmark được gán nhãn, mở rộng sang miền khác, kết hợp graph cấu trúc top-down với entity graph bottom-up và phát triển công cụ trực quan hóa provenance.

## Giá trị trực tiếp đối với đề tài pháp luật lao động Việt Nam

Công trình cung cấp bộ khái niệm phù hợp để thiết kế hệ thống hỏi đáp pháp luật lao động:

- tách **provision identity** khỏi **provision version**;
- dùng Điều/Khoản/Điểm làm đơn vị cấu trúc;
- biểu diễn `valid_from`, `valid_to` và sự kiện sửa đổi như dữ liệu bắt buộc;
- dùng temporal validity như hard constraint trước reranking/generation;
- tái dựng chuỗi luật–nghị định–thông tư và văn bản sửa đổi bằng graph;
- xây metric riêng cho temporal precision, temporal violation và provenance completeness.

Điểm cần thận trọng là bài báo mới chủ yếu chứng minh bằng case study định tính. Khi kế thừa cho đề tài, cần bổ sung benchmark thực nghiệm, baseline RAG phẳng/hybrid/GraphRAG và ablation cho temporal filtering, graph expansion và Action nodes.


---

<!-- TÀI LIỆU 03: 03_Hybrid_RAG_LLaMA_Legal_Texts.md -->

# TaxFlow: Khung Hybrid RAG-LLaMA phục vụ giải thích và hỏi đáp văn bản pháp luật quy mô lớn

---
source_pdf: "03_Hybrid_RAG_LLaMA_Legal_Texts.pdf"
pages: 14
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, giữ các thông tin thực nghiệm, metric và kiến trúc quan trọng phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts*  
**Tác giả:** Viswavardhan Reddy Karna, Rajesh R M, B Sathish Babu, Neethu S, Manasa M, Harshitha V (Department of AIML & CSE, RV College of Engineering, Bengaluru, Ấn Độ).  
**Nơi công bố:** Applied Artificial Intelligence, Tập 40, Số 1, e2626097 (2026).  
**DOI:** 10.1080/08839514.2026.2626097.  
**Hệ thống đề xuất:** TaxFlow.

## Tóm tắt

Giải thích pháp luật thuế (minh họa qua hệ thống thuế Ấn Độ) là một bài toán đầy thách thức do văn bản luật thường xuyên bị sửa đổi, bổ sung, cấu trúc quy phạm phức tạp và đòi hỏi trích dẫn điều khoản chính xác tuyệt đối. Bài báo giới thiệu **TaxFlow**, một trợ lý pháp lý chuyên miền tích hợp khung Retrieval-Augmented Generation (RAG) lai với mô hình ngôn ngữ LLaMA-3 phục vụ hỏi đáp luật thành văn.

Hệ thống được huấn luyện và đánh giá trên kho ngữ liệu gồm các đạo luật thuế, công báo chính phủ và án lệ, được xử lý qua pipeline trích xuất có cấu trúc, phân đoạn (segmentation) và lập chỉ mục kết hợp dày–thưa (dense–sparse indexing). Điểm đặc biệt của TaxFlow là tích hợp cơ chế **lọc hiệu lực thời gian (temporal validity filtering)** nhằm đảm bảo các điều khoản được truy xuất phản ánh đúng phiên bản có hiệu lực pháp luật tại thời điểm truy vấn. Kiến trúc kết hợp bộ truy xuất FAISS, adapter chuyên miền pháp lý và cơ chế sinh có phản biện (critique-driven generation) nhằm giảm ảo giác và tăng độ trung thực của trích dẫn. Kết quả thực nghiệm trên bộ benchmark luật thuế cho thấy TaxFlow đạt độ chính xác 96,5% và F1-score 95,0%, vượt trội rõ rệt so với các hệ thống baseline truyền thống và RAG thông thường.

**Từ khóa:** Legal RAG, LLaMA-3, Temporal Validity Filtering, FAISS, Legal Question Answering, Citation Fidelity, TaxFlow.

## 1. Bối cảnh và Động cơ nghiên cứu

Trong lĩnh vực pháp lý, các mô hình ngôn ngữ lớn (LLM) thông thường dễ gặp lỗi ảo giác (hallucination) và không có khả năng tự động cập nhật khi luật thay đổi. Đặc biệt với các đạo luật phức tạp như luật thuế, lao động hay doanh nghiệp:
- Văn bản luật liên tục được sửa đổi qua các kỳ họp quốc hội hoặc thông tư, nghị định hướng dẫn.
- Một câu hỏi pháp lý luôn gắn liền với một thời điểm phát sinh hành vi hoặc thời điểm tính thuế/hợp đồng; việc áp dụng phiên bản luật sai thời điểm sẽ dẫn đến kết luận pháp lý hoàn toàn sai lệch.
- Người hành nghề luật đòi hỏi trích dẫn chính xác đến từng điều khoản, khoản mục cụ thể cùng căn cứ pháp lý minh bạch.

Các giải pháp RAG thông thường chỉ tìm kiếm theo độ tương đồng ngữ nghĩa (semantic similarity) trên các đoạn văn bản (chunks) phẳng, dẫn đến hai hạn chế chí mạng:
1. **Lỗi thời gian (temporal error):** Truy xuất đoạn văn bản trùng khớp từ khóa nhưng đã hết hiệu lực hoặc chưa có hiệu lực tại mốc thời gian cần tra cứu.
2. **Trích dẫn không đáng tin cậy:** Sinh văn bản nghe có vẻ thuyết phục nhưng trích dẫn sai số hiệu văn bản hoặc suy diễn không căn cứ.

## 2. Khung kiến trúc TaxFlow

TaxFlow giải quyết các thách thức trên thông qua kiến trúc mô-đun gồm các tầng chức năng chính:

1. **Tầng xử lý dữ liệu và lập chỉ mục lai (Hybrid Indexing):**
   - Tiền xử lý văn bản quy phạm: Tách cấu trúc thứ bậc đạo luật (Statute), chương mục, điều khoản và án lệ liên quan.
   - Lập chỉ mục dày (Dense) sử dụng embedding chuyên miền kết hợp FAISS để tìm kiếm ngữ nghĩa nhanh chóng.
   - Lập chỉ mục thưa (Sparse) bằng BM25 để bắt chính xác các thuật ngữ pháp lý cố định, số hiệu điều luật.
2. **Bộ lọc hiệu lực thời gian (Temporal Validity Filter):**
   - Mỗi đơn vị điều khoản trong kho dữ liệu được gắn thẻ khoảng thời gian có hiệu lực `[effective_from, effective_to]`.
   - Khi nhận truy vấn có kèm mốc thời gian (query timestamp / tax year), hệ thống lập tức lọc bỏ các điều khoản không đủ điều kiện hiệu lực trước khi đưa vào bước xếp hạng tiếp theo.
3. **Bộ chuyển đổi chuyên miền và Tinh chỉnh LLaMA-3:**
   - Sử dụng LoRA/Adapter chuyên biệt cho miền pháp luật trên nền LLaMA-3, giúp mô hình nắm vững cấu trúc diễn đạt và phong cách lập luận pháp lý.
4. **Cơ chế sinh có phản biện (Critique-driven Generation & Verification):**
   - Mô hình không trực tiếp trả lời một lượt mà trải qua bước tự phản biện: đối chiếu từng mệnh đề trong câu trả lời với văn bản điều luật được truy xuất. Nếu mệnh đề nào thiếu căn cứ trích dẫn trực tiếp, mô hình phải loại bỏ hoặc điều chỉnh lại.

## 3. Kết quả thực nghiệm

TaxFlow được đánh giá so sánh với các baseline:
- BM25 đơn thuần: Đạt độ chính xác 81,2%, F1 79,0% (bắt tốt từ khóa chính xác nhưng kém hiểu ngữ cảnh).
- Standard Dense RAG: Đạt độ chính xác 86,7%, F1 84,0% (hiểu ngữ cảnh nhưng dễ lẫn lộn giữa các điều khoản có nội dung tương tự nhau).
- Generic Hybrid RAG: Đạt độ chính xác 89,8%, F1 87,8%.
- **TaxFlow (Đề xuất):** Đạt độ chính xác **96,5%**, Precision 95,2%, Recall 94,7% và F1-score **95,0%**. Các chỉ số BLEU và ROUGE-L cũng cho thấy độ tương đồng ngôn ngữ và cấu trúc trích dẫn vượt trội.

Phân tích ablation xác nhận rằng bộ lọc hiệu lực thời gian đóng vai trò quyết định trong việc loại bỏ các câu trả lời sai do nhầm lẫn phiên bản luật sửa đổi.

## 4. Ý nghĩa và Bài học cho Đề tài Legal RAG Lao động Việt Nam

1. **Khẳng định tính tất yếu của bộ lọc thời gian:** Kết quả của TaxFlow chứng minh rằng đối với hệ thống pháp luật có nhiều sửa đổi (như Bộ luật Lao động 2012 vs 2019, Luật BHXH 2014 vs 2024), bộ lọc hiệu lực thời gian (`temporal eligibility`) trước retrieval là yêu cầu tiên quyết, không thể phó mặc cho LLM tự suy luận.
2. **Kết hợp Dense + Sparse:** Sự kết hợp giữa BM25 (bắt đúng số hiệu Điều/Khoản) và Dense Retriever (bắt biến thể ngôn ngữ đời thường) là công thức nền tảng đã được kiểm chứng.
3. **Cơ chế phản biện / xác minh trích dẫn:** Ý tưởng critique-driven generation tương đồng chặt chẽ với bước Verifier và Citation Renderer trong đề cương nghiên cứu của đề tài.


---

<!-- TÀI LIỆU 04: 04_LegalSearch_R1_Temporal_Consistency.md -->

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


---

<!-- TÀI LIỆU 05: 05_AQuAECHR_Attributed_Legal_QA.md -->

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


---

<!-- TÀI LIỆU 06: 06_Legal_QA_Factuality_Fine_tuning.md -->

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


---

<!-- TÀI LIỆU 07: 07_Correctness_is_not_Faithfulness_in_RAG_Attributions.md -->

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


---

<!-- TÀI LIỆU 08: 08_VLQA_Vietnamese_Legal_Question_Answering_Dataset.md -->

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


---

<!-- TÀI LIỆU 09: 09_DRILL_Shared_Task_2025_Overview.md -->

# DRILL Shared Task 2025: Truy xuất sâu trong không gian pháp luật quy mô lớn

---
source_pdf: "09_DRILL_Shared_Task_2025_Overview.pdf"
pages: 14
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên hệ thống, metric và bảng số liệu chính."
---

## Tóm tắt

DRILL là shared task về truy xuất điều luật tiếng Việt trong khuôn khổ VLSP. Trong hai tháng, hơn **50 đội** tham gia và gửi **1.255 lượt submission**. Phần lớn hệ thống dùng pipeline retrieve–rerank, sau đó có bước xử lý tinh. Các đội đứng đầu xây dựng learning-to-rank với nhiều feature, kể cả tín hiệu từ LLM. Dù kết quả vượt baseline, phân tích lỗi cho thấy hệ thống vẫn yếu với commonsense, ngữ cảnh rất dài và quan hệ thời gian.

## 1. Bài toán

Đầu vào là một câu hỏi pháp lý bằng tiếng Việt. Hệ thống phải trả về tất cả điều luật cần thiết để trả lời. Đây không chỉ là tìm đoạn giống câu hỏi: một vấn đề có thể cần điều quy định nội dung, điều xác định mức phạt, điều quy định đối tượng hoặc một điều ở văn bản khác.

DRILL nhấn mạnh “deep retrieval” vì mô hình phải nhận biết:

- diễn đạt pháp lý và diễn đạt đời thường;
- quan hệ giữa nhiều điều;
- cấu trúc văn bản;
- suy luận logic;
- phụ thuộc thời gian;
- yêu cầu recall cao.

## 2. Dữ liệu

Các lĩnh vực được chia thành năm nhóm lớn. Số lượng mẫu toàn bộ gồm:

- State Management & Law: 1.052;
- Economics & Finance: 1.048;
- Infrastructure & Development: 431;
- Society, Culture & Education: 379;
- Science & Technology: 219.

Nhóm Society, Culture & Education bao gồm lao động và tiền lương, nên DRILL có giá trị trực tiếp cho đề tài.

Các câu hỏi có nhiều loại suy luận, và một câu có thể mang nhiều nhãn:

- lexical matching: 41%;
- semantic interpretation: 59%;
- logical inference: 22%;
- multi-article reading: 25%.

Tỷ lệ cộng vượt 100% vì các năng lực có thể đồng thời xuất hiện.

## 3. Metric

DRILL dùng **F2-score**, trong đó recall được đặt trọng số cao hơn precision. Lý do là trong nghiên cứu pháp lý, bỏ sót điều luật liên quan thường nghiêm trọng hơn lấy thêm một số ứng viên nhiễu. Tuy nhiên, precision vẫn quan trọng vì quá nhiều điều không liên quan làm tăng chi phí reranking và gây nhiễu cho LLM.

F2 phù hợp làm metric chính ở tầng retrieval, nhưng nên báo cáo kèm Recall@k, Precision@k, MAP, MRR và nDCG để phân tích đầy đủ.

## 4. Kiến trúc phổ biến của các đội

### 4.1. Retrieve–rerank

Hầu hết đội dùng first-stage retriever để lấy tập ứng viên lớn, sau đó reranker xếp hạng lại. First stage thường kết hợp BM25 và dense embeddings. Reranker có thể là cross-encoder hoặc LLM-based scoring.

### 4.2. Learning-to-rank

Các đội tốt nhất kết hợp nhiều feature:

- điểm BM25;
- cosine similarity từ embedding;
- cross-encoder score;
- đặc trưng tiêu đề và cấu trúc;
- tín hiệu từ LLM;
- quy tắc hậu xử lý.

Learning-to-rank có lợi khi từng mô hình bắt được một loại tương đồng khác nhau.

### 4.3. Fine-grained processing

Bước cuối thường xử lý số hiệu điều luật, loại bỏ trùng, điều chỉnh thứ hạng hoặc mở rộng sang điều liên quan. Đây là dấu hiệu rằng retrieval pháp lý cần các quy tắc cấu trúc chứ không thể chỉ dựa trên vector similarity.

## 5. Phân tích lỗi

Ba nhóm khó được nhấn mạnh:

- **commonsense knowledge:** câu hỏi giả định kiến thức đời sống không xuất hiện nguyên văn;
- **extremely long context:** thông tin cần thiết trải dài hoặc nằm trong điều dài;
- **temporal relations:** cần biết văn bản nào có hiệu lực, bị thay thế hoặc áp dụng ở thời điểm nào.

Ngoài ra, câu hỏi multi-article đòi hỏi hệ thống tìm đủ bộ căn cứ. Một retriever tìm đúng một điều nổi bật nhưng bỏ các điều bổ trợ vẫn có thể tạo câu trả lời sai.

## 6. Bài học phương pháp

DRILL củng cố một số lựa chọn thiết kế:

1. BM25 vẫn cần thiết cho số hiệu, cụm từ pháp lý và tên văn bản;
2. dense retrieval cần cho paraphrase và ngôn ngữ phổ thông;
3. reranker là thành phần gần như bắt buộc;
4. feature cấu trúc và graph expansion có thể cải thiện multi-article recall;
5. temporal relation cần được xử lý như một tín hiệu riêng;
6. đánh giá phải ưu tiên recall nhưng không bỏ qua độ nhiễu.

## 7. Ứng dụng cho đề tài

Có thể dùng DRILL để thiết lập baseline:

- BM25;
- dense retriever;
- hybrid retrieval;
- hybrid + cross-encoder;
- hybrid + graph expansion;
- hybrid + temporal hard filtering;
- learning-to-rank với feature cấu trúc và hiệu lực.

Ablation nên đo riêng tác động của temporal filtering, relation expansion và reranker. Với luật lao động, cần tạo nhóm câu hỏi tương tự ví dụ về sử dụng lao động chưa thành niên, trong đó câu trả lời cần cả quy định nghĩa vụ và quy định xử phạt.

## 8. Hạn chế

DRILL là retrieval benchmark chứ không đánh giá end-to-end answer faithfulness. Dữ liệu có đề cập khó khăn temporal nhưng chưa nhất thiết cung cấp gold phiên bản theo mốc thời gian cho mọi câu. Kết quả leaderboard cũng có thể phụ thuộc nhiều vào engineering và tài nguyên tính toán.

## 9. Kết luận

DRILL là tham chiếu thực nghiệm quan trọng nhất cho retrieval pháp luật tiếng Việt quy mô lớn. Shared task cho thấy pipeline retrieve–rerank nhiều tầng và learning-to-rank là baseline mạnh, đồng thời xác nhận temporal relations và multi-article reasoning vẫn là khoảng khó. Đề tài có thể kế thừa kiến trúc retrieval, nhưng đóng góp nên nằm ở biểu diễn phiên bản, hard temporal constraints và graph expansion có kiểm soát.


---

<!-- TÀI LIỆU 10: 10_ALQAC_2021_Summary.md -->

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


---

<!-- TÀI LIỆU 11: 11_ViLegalLM.md -->

# ViLegalLM: Các mô hình ngôn ngữ cho văn bản pháp luật tiếng Việt

---
source_pdf: "11_ViLegalLM.pdf"
pages: 15
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, benchmark và thuật ngữ huấn luyện."
---

## Tóm tắt

ViLegalLM là bộ mô hình tiền huấn luyện chuyên miền pháp luật tiếng Việt gồm một encoder và hai decoder:

- **ViLegalBERT:** 135 triệu tham số;
- **ViLegalQwen2.5-1.5B-Base:** 1,54 tỷ tham số;
- **ViLegalQwen3-1.7B-Base:** 1,72 tỷ tham số.

Tất cả được continual pretraining trên corpus pháp luật tiếng Việt **16 GB**. Nhóm tác giả còn xây ba tập dữ liệu tổng hợp cho True/False QA, Multiple Choice QA và Natural Language Inference bằng LLM generation và hard negative mining. ViLegalLM đạt kết quả state-of-the-art trong nhóm mô hình mã nguồn mở trên bốn nhóm nhiệm vụ, mười benchmark. Một phát hiện quan trọng là continual pretraining từ **base checkpoint** ổn định và hiệu quả hơn việc tiếp tục pretrain từ mô hình đã instruction-tuned.

## 1. Động cơ

Văn bản pháp luật có câu dài, thuật ngữ chuyên môn và cấu trúc cú pháp phức tạp. Mô hình tổng quát thường không biểu diễn tốt số hiệu, quan hệ điều khoản và cách dùng từ pháp lý. Trước ViLegalLM, tài nguyên tiếng Việt còn hạn chế:

- VNLawBERT dùng khoảng 0,32 GB dữ liệu;
- một số Qwen pháp lý dùng khoảng 2,52 GB;
- thiếu một bộ thống nhất có cả encoder và decoder;
- một số phương pháp bắt đầu từ instruction-tuned checkpoint, có nguy cơ làm suy giảm năng lực do catastrophic forgetting hoặc lệch mục tiêu.

ViLegalLM mở rộng corpus lên 16 GB và cung cấp cả mô hình biểu diễn lẫn mô hình sinh.

## 2. Kiến trúc

### 2.1. ViLegalBERT

ViLegalBERT là encoder-only model, phù hợp với:

- classification;
- NLI;
- retrieval embedding hoặc reranking;
- legal text representation;
- feature extraction.

Mô hình có 135M tham số và context length 256 trong thiết lập báo cáo.

### 2.2. ViLegalQwen

Hai decoder-only model dựa trên Qwen base checkpoint. Chúng phù hợp với:

- sinh câu trả lời;
- giải thích pháp lý;
- QA dạng lựa chọn hoặc đúng/sai;
- tạo dữ liệu tổng hợp;
- instruction tuning tiếp theo.

ViLegalQwen2.5-1.5B có context 2.048; ViLegalQwen3-1.7B có context 4.096.

## 3. Corpus 16 GB

Corpus được thu thập và chuẩn hóa từ văn bản pháp luật tiếng Việt. So với các mô hình pháp lý trước, quy mô lớn hơn đáng kể. Continual pretraining sử dụng:

- Masked Language Modeling cho encoder;
- Causal Language Modeling cho decoder.

Mục tiêu là giúp mô hình học thuật ngữ, cấu trúc câu và phân bố của văn bản pháp lý mà không cần nhãn cho toàn bộ corpus.

## 4. Dữ liệu tổng hợp

Ba dataset tổng hợp được xây dựng cho:

- True/False QA;
- Multiple Choice QA;
- Natural Language Inference.

LLM tạo các câu hỏi và đáp án dựa trên văn bản luật. Hard negative mining tạo phương án sai khó, thay vì negative ngẫu nhiên quá dễ. Cách này giúp benchmark và fine-tune đo được khả năng phân biệt các quy định gần nghĩa.

Đối với đề tài temporal RAG, ý tưởng có thể mở rộng thành temporal negatives: phiên bản cũ và mới của cùng điều khoản, trong đó câu chữ gần nhau nhưng hiệu lực khác nhau.

## 5. Đánh giá

Công trình đánh giá bốn nhóm nhiệm vụ pháp lý trên mười benchmark. Mục tiêu không chỉ chứng minh một mô hình tốt ở một dataset, mà kiểm tra năng lực biểu diễn và sinh trên nhiều dạng bài.

Các so sánh cho thấy:

- continual pretraining trên corpus chuyên miền cải thiện so với mô hình tổng quát;
- base checkpoints thường thích hợp hơn instruction-tuned checkpoints cho domain-adaptive pretraining;
- encoder chuyên miền mạnh trong các bài understanding;
- decoder nhỏ chuyên miền có thể cạnh tranh tốt với mô hình tổng quát lớn hơn ở nhiệm vụ pháp lý tiếng Việt.

## 6. Ý nghĩa của base model so với instruction-tuned model

Instruction-tuned model đã được tối ưu để làm theo chỉ dẫn. Khi tiếp tục pretrain bằng CLM trên dữ liệu thô, mô hình có thể mất một phần hành vi instruction following. Bắt đầu từ base model giúp mục tiêu continual pretraining nhất quán hơn; sau đó mới instruction-tune bằng dữ liệu pháp lý.

Quy trình khuyến nghị là:

1. chọn base checkpoint;
2. continual pretraining trên corpus pháp lý;
3. supervised/instruction fine-tuning;
4. preference tuning nếu cần;
5. đánh giá trên benchmark pháp lý và benchmark tổng quát.

## 7. Giá trị cho hệ thống RAG

ViLegalLM có thể được dùng ở nhiều tầng:

- ViLegalBERT làm encoder cho dense retrieval;
- encoder hoặc cross-encoder biến thể làm reranker;
- ViLegalQwen làm generator nhẹ;
- mô hình NLI kiểm tra entailment giữa citation và claim;
- tạo query tổng hợp và hard negatives;
- domain adaptation cho embedding.

Tuy nhiên, một language model chuyên miền không tự động nhận biết hiệu lực. Metadata version, graph relations và temporal filtering vẫn phải được thiết kế bên ngoài hoặc đưa vào quá trình huấn luyện.

## 8. Hạn chế

Corpus pháp lý lớn hơn trước nhưng vẫn nhỏ so với corpora tổng quát hàng trăm GB. Mô hình decoder 1,5–1,7B phù hợp chi phí nghiên cứu nhưng hạn chế với multi-hop reasoning dài. Synthetic datasets có thể mang lỗi của LLM sinh dữ liệu. Kết quả benchmark không bảo đảm factuality hoặc citation faithfulness trong hệ thống end-to-end.

## 9. Khuyến nghị thực nghiệm cho đề tài

Một thiết kế hợp lý gồm:

- baseline multilingual embedding như BGE-M3 hoặc E5;
- ViLegalBERT hoặc representation từ ViLegalLM;
- fine-tune contrastive bằng query–provision pairs;
- hard negatives từ BM25/dense retrieval;
- temporal negatives từ provision versions;
- đánh giá zero-shot, domain-adapted và temporality-aware.

Generator có thể dùng ViLegalQwen cho baseline local, sau đó so với một LLM lớn hơn. Cần giữ retriever và generator tách biệt để đo contribution rõ ràng.

## 10. Kết luận

ViLegalLM cung cấp corpus, encoder, decoder và dữ liệu tổng hợp cho NLP pháp luật tiếng Việt. Đây là nền tảng trực tiếp cho retrieval, reranking, NLI verification và generation trong đề tài. Giá trị lớn nhất không chỉ ở điểm benchmark mà ở việc công khai toàn bộ pipeline và checkpoint, giúp xây baseline tái lập được.


---

<!-- TÀI LIỆU 12: 12_Vietnamese_Legal_Retrieval_Synthetic_Data.md -->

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


---

<!-- TÀI LIỆU 13: 13_Vietnamese_English_Cross_Lingual_Legal_Retrieval.md -->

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


---

<!-- TÀI LIỆU 14: 14_ViLegalNLI.md -->

# ViLegalNLI: Suy diễn ngôn ngữ tự nhiên cho văn bản pháp luật tiếng Việt

---
source_pdf: "14_ViLegalNLI.pdf"
pages: 33
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, nhãn và metric."
---

## Tóm tắt

ViLegalNLI là dataset Natural Language Inference chuyên cho pháp luật tiếng Việt, gồm **42.012 cặp premise–hypothesis** với hai nhãn Entailment và Non-entailment. Dữ liệu được tạo từ văn bản quy phạm pháp luật chính thức qua pipeline bán tự động, có kiểm tra đa mô hình, giảm artifact và bảo đảm tính nhất quán pháp lý. Corpus ban đầu có 514 văn bản; sau khi loại văn bản hết hiệu lực, còn **168 văn bản đang hiệu lực** tại thời điểm tháng 2/2025, trải trên 27 lĩnh vực.

Công trình đánh giá các mô hình đa ngôn ngữ, mô hình tiếng Việt, DeBERTa và LLM. Few-shot LLM nhìn chung đạt kết quả mạnh và ổn định hơn khi lexical overlap thấp, trong khi nhiều encoder dễ bị ảnh hưởng bởi dấu hiệu bề mặt. Dataset có giá trị trực tiếp cho kiểm tra việc một mệnh đề trong câu trả lời có được điều luật dẫn nguồn hỗ trợ hay không.

## 1. Nhiệm vụ NLI pháp lý

Một mẫu NLI gồm:

- **premise:** nội dung quy định pháp luật;
- **hypothesis:** một nhận định cần kiểm tra;
- **label:** Entailment hoặc Non-entailment.

Trong Legal QA, premise có thể là khoản luật được truy xuất, còn hypothesis là claim do LLM sinh. Nếu claim được premise hỗ trợ, nhãn là Entailment. Non-entailment bao gồm mệnh đề trái, không đủ căn cứ hoặc thêm điều kiện không có trong nguồn.

## 2. Xây dựng corpus

Dữ liệu được thu thập từ cổng Luật Việt Nam bằng Selenium. Corpus thô gồm 514 văn bản được ban hành đến tháng 2/2025, không tính các văn bản sửa đổi/bổ sung riêng. Nhóm tác giả loại thủ công các văn bản hết hiệu lực để tạo corpus 168 văn bản active.

Bước này tăng độ nhất quán tại một snapshot thời gian, nhưng cũng làm mất dữ liệu lịch sử. Đối với temporal RAG, thay vì loại bỏ, nên giữ cả phiên bản cũ kèm interval hiệu lực.

## 3. Trích xuất premise

Premise được lấy từ điều, khoản và điểm. Quy tắc tách cố gắng bảo đảm mỗi premise hoàn chỉnh về ngữ nghĩa. Khi một khoản phụ thuộc tiêu đề điều hoặc danh sách điểm, pipeline thêm ngữ cảnh cấp trên. Metadata vị trí điều/khoản/điểm và thông tin văn bản được lưu để truy vết.

Quy trình tạo ra **20.860 premise pháp lý** trước khi sinh hypothesis.

## 4. Pipeline bảy bước

Dataset được xây dựng qua:

1. thu thập dữ liệu;
2. tiền xử lý;
3. chọn premise;
4. tối ưu prompt và gán nhãn;
5. sinh hypothesis;
6. kiểm định dữ liệu;
7. đánh giá độ khó.

LLM tạo cả hypothesis entailment và non-entailment. Các bước kiểm định đa mô hình giảm trường hợp nhãn không rõ hoặc hypothesis chứa artifact. Dữ liệu được cân bằng để tránh mô hình chỉ học phân bố nhãn.

## 5. Các dạng suy luận

ViLegalNLI bao gồm:

- paraphrase;
- thay đổi thuật ngữ đồng nghĩa;
- phủ định;
- thay đổi số lượng hoặc điều kiện;
- thêm/bớt đối tượng áp dụng;
- suy luận từ liệt kê;
- thay đổi quan hệ nghĩa vụ, quyền và cấm;
- mệnh đề gần nghĩa nhưng không được premise bảo đảm.

Các mẫu khó đặc biệt hữu ích cho citation verification vì chúng phân biệt “có liên quan” với “thực sự entail”.

## 6. Mô hình đánh giá

Các nhóm gồm:

- multilingual encoders: mBERT, XLM-R Base/Large, InfoXLM Base/Large;
- Vietnamese encoders: PhoBERT Base/Large, viBERT, CafeBERT;
- improved transformers: DeBERTa V3 Base/Large;
- LLM: Gemma-2 fine-tuned, Gemma-3 và Qwen2.5 zero-shot/few-shot.

Các encoder được fine-tune năm epoch với Adam, learning rate `1e-5`, batch size 16 cho train và 32 cho evaluation, gradient accumulation 2, weight decay 0,01 và FP16. Metric là Accuracy và macro-F1.

## 7. Phân tích kết quả

Few-shot LLM thường mạnh hơn các thiết lập zero-shot và encoder nhỏ. Kết quả thay đổi theo độ dài hypothesis:

- hypothesis rất ngắn thiếu ngữ cảnh, gây khó cho PLM;
- độ dài trung bình 21–60 token thường tốt nhất;
- hypothesis quá dài có thể thêm nhiễu.

Lexical overlap không có quan hệ đơn điệu với accuracy. Hiệu quả thường tốt ở mức overlap vừa phải. Khi overlap quá cao, mô hình nhỏ có thể dự đoán entailment chỉ vì câu chữ giống nhau. Khi LCS hoặc Jaccard thấp, nhiều encoder giảm mạnh, còn instruction-tuned LLM ổn định hơn.

Các mô hình thường dự đoán Non-entailment tốt hơn Entailment, cho thấy khác biệt giữa nhận ra mâu thuẫn/khác biệt và xác nhận đầy đủ một quy tắc pháp lý. Kết quả cũng biến thiên giữa 27 lĩnh vực.

## 8. Hạn chế

Corpus chỉ giữ văn bản đang hiệu lực tại một snapshot, chưa đánh giá NLI giữa nhiều phiên bản. Dữ liệu tổng hợp có thể chứa mẫu câu hoặc artifact do LLM. Nhãn nhị phân gộp contradiction với neutral, trong khi citation verification có thể cần ba nhãn Entailment/Contradiction/Insufficient Evidence.

NLI ở cấp câu chưa xử lý đầy đủ suy luận đa điều, ngoại lệ hoặc quy định chuyển tiếp.

## 9. Ứng dụng cho đề tài

ViLegalNLI có thể dùng để:

- fine-tune citation verifier;
- rerank evidence theo khả năng entail claim;
- phát hiện claim không được nguồn hỗ trợ;
- tạo hard negatives gần nghĩa;
- đánh giá faithfulness ở cấp mệnh đề.

Đề tài nên mở rộng thêm metadata thời gian và nhãn:

- Entailed by active version;
- Entailed only by obsolete version;
- Contradicted by active version;
- Insufficient evidence.

Một verifier như vậy có thể phát hiện câu trả lời đúng với luật cũ nhưng sai tại thời điểm hỏi.

## 10. Kết luận

ViLegalNLI là tài nguyên lớn cho suy diễn pháp lý tiếng Việt và là nền trực tiếp cho citation correctness. Pipeline giữ cấu trúc điều khoản, kiểm định đa mô hình và phân tích lexical artifact rất hữu ích. Đối với temporal legal RAG, đóng góp tiếp theo là giữ lịch sử phiên bản và biến NLI thành temporal entailment.


---

<!-- TÀI LIỆU 15: 15_VLegal_Bench.md -->

# VLegal-Bench/VietLegal: Benchmark năng lực pháp lý tiếng Việt của LLM

---
source_pdf: "15_VLegal_Bench.pdf"
pages: 31
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; tên benchmark được ghi theo các phiên bản xuất hiện trong công trình."
---

## Tóm tắt

VLegal-Bench, còn được gọi VietLegal trong một số phiên bản, là benchmark đánh giá kiến thức và suy luận pháp luật Việt Nam theo khung nhận thức dựa trên Bloom. Bộ dữ liệu có **10.450 mẫu được chuyên gia kiểm chứng**, đối chiếu với nguồn pháp luật có thẩm quyền. Nhiệm vụ đi từ nhớ lại điều luật đến áp dụng tình huống, suy luận nhiều bước, phát hiện xung đột và đánh giá hợp đồng không công bằng.

Kết quả trên 23 mô hình cho thấy điểm cao ở recall không chuyển thành năng lực áp dụng. Một mô hình đạt 87,91% ở Article Recall nhưng chỉ 43,83% ở nhiệm vụ khó hơn, giảm hơn 40 điểm phần trăm. Nhiều mô hình gần như thất bại trong conflict detection: 16/23 mô hình có Y-F1 bằng 0. Các mô hình chuyên pháp lý nhỏ đôi khi vượt mô hình tổng quát lớn.

## 1. Mục tiêu benchmark

Benchmark pháp lý thường đo câu hỏi trắc nghiệm hoặc recall đơn giản. VLegal-Bench xây thang năng lực sâu hơn:

- nhận biết và nhớ kiến thức;
- hiểu quy định;
- áp dụng vào tình huống;
- phân tích quan hệ;
- đánh giá xung đột hoặc tính công bằng;
- suy luận nhiều bước.

Khung này phù hợp với quy trình làm việc pháp lý, nơi biết số điều chưa đủ; người dùng phải xác định điều kiện áp dụng và kết hợp nhiều quy định.

## 2. Dữ liệu

10.450 mẫu được chuyên gia annotation và cross-validation với nguồn có thẩm quyền. Benchmark bao phủ cấu trúc pháp luật dân sự Việt Nam, có hierarchical statutory structures và scenario-based tasks. Một legal knowledge graph được dùng để biểu diễn quan hệ giữa quy định.

Metric gồm Accuracy, F1 cho câu hỏi multiple-choice/extraction và ROUGE-L cho generation. Một số tác vụ có metric riêng cho lớp dương, như Y-F1 trong conflict detection.

## 3. Các mức năng lực

### 3.1. Recognition và Recall

Mô hình xác định thuật ngữ, điều luật hoặc thông tin trực tiếp. Đây là nhóm dễ, và nhiều LLM đạt 80–90%.

### 3.2. Understanding và Application

Mô hình phải diễn giải quy tắc hoặc áp dụng vào tình huống. Điểm giảm mạnh cho thấy nhiều mô hình nhớ văn bản nhưng không ánh xạ chính xác facts vào legal conditions.

### 3.3. Analysis và Multi-step Reasoning

Nhiệm vụ yêu cầu kết hợp nhiều điều, xử lý ngoại lệ hoặc chuỗi quan hệ. Đây là nhóm gần với cross-document RAG.

### 3.4. Conflict và Ethical Judgment

Một số task yêu cầu phát hiện quy định mâu thuẫn, điều khoản hợp đồng bất công hoặc vấn đề đạo đức. Nhiều mô hình có thiên lệch dự đoán lớp âm, dẫn đến Y-F1 bằng 0 dù accuracy tổng thể có thể không quá thấp.

## 4. Kết quả nổi bật

Trong 23 mô hình, 16 mô hình không phát hiện được trường hợp conflict dương. Chỉ ba mô hình cho thấy năng lực đáng kể:

- CMC-Legal-32B: Y-F1 86,41;
- Llama-3.1-8B-Instruct: Y-F1 37,66;
- GPT-4o: Y-F1 27,21.

CMC-Legal-32B cũng đạt kết quả mạnh ở nhiều task, gồm 76,71% trên một nhóm nhiệm vụ và 73,50% cho unfair contract detection. Qwen3-4B legal-pretrain đạt kết quả hàng đầu ở article-level task dù chỉ 4B tham số.

Kết quả thách thức giả định “mô hình càng lớn càng tốt”. Domain pretraining, dữ liệu và chiến lược retrieval có thể quan trọng hơn parameter count.

## 5. Retrieval và prompting

Công trình xem xét các thiết lập:

- zero-shot;
- few-shot;
- prompting có hoặc không yêu cầu reasoning;
- agentic retrieval, cho phép mô hình tìm quy định trong Legal Corpus Database trước khi trả lời.

Retrieval giúp một số task kiến thức, nhưng không giải quyết hoàn toàn reasoning hoặc conflict detection. Nếu corpus retrieval không biểu diễn quan hệ và thời gian, mô hình vẫn có thể lấy đúng điều riêng lẻ nhưng kết hợp sai.

## 6. Phân tích lỗi

Các lỗi chính gồm:

- học thuộc hoặc khớp bề mặt;
- không phân biệt điều kiện bắt buộc với ví dụ;
- bỏ ngoại lệ;
- thiên lệch về một lựa chọn trong multi-answer;
- không phát hiện lớp dương hiếm;
- suy luận không nhất quán qua nhiều bước;
- câu trả lời sinh lưu loát nhưng thiếu nguồn.

Với task nhiều đáp án, một số mô hình chọn quá ít, số khác như CMC-Legal-32B có xu hướng chọn nhiều, làm tăng recall nhưng giảm precision.

## 7. Hạn chế

Benchmark tập trung vào luật dân sự và snapshot pháp luật nhất định. Dù có knowledge graph và theo dõi quan hệ lập pháp, bài toán temporal point-in-time chưa được kiểm tra đầy đủ. 10.450 mẫu lớn nhưng chưa đại diện mọi ngành luật. Kết quả phụ thuộc prompt và khả năng truy cập công cụ.

Human evaluation cho generation cần tài nguyên lớn và có thể khác biệt giữa chuyên gia.

## 8. Giá trị đối với đề tài

VLegal-Bench giúp đặt đề tài trong bối cảnh benchmarking rộng. Có thể kế thừa:

- taxonomy theo mức nhận thức;
- scenario-based questions;
- phân tích riêng class imbalance;
- agentic retrieval baseline;
- human evaluation cho generation.

Đề tài nên bổ sung trục thời gian độc lập:

- recall điều khoản tại thời điểm hiện tại;
- áp dụng phiên bản lịch sử;
- so sánh trước/sau sửa đổi;
- multi-hop qua luật và văn bản hướng dẫn;
- conflict giữa phiên bản;
- abstention khi thiếu mốc thời gian.

## 9. Kết luận

VLegal-Bench cho thấy LLM pháp lý tiếng Việt có thể nhớ điều luật nhưng suy giảm mạnh khi cần áp dụng, phát hiện xung đột hoặc suy luận nhiều bước. Benchmark là tham chiếu tốt cho cách thiết kế nhiệm vụ phân tầng, nhưng đề tài vẫn có không gian đóng góp ở temporal retrieval, version discrimination và citation faithfulness.


---

<!-- TÀI LIỆU 16: 16_SBV_LawGraph.md -->

# SBV-LawGraph: Hybrid RAG tích hợp knowledge graph cho văn bản pháp luật Ngân hàng Nhà nước

---
source_pdf: "16_SBV_LawGraph.pdf"
pages: 15
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên module, dataset và metric."
---

## Tóm tắt

SBV-LawGraph là framework dual-retrieval cho hỏi đáp pháp luật Việt Nam. Hệ thống kết hợp:

- **SBV-LR:** legal retrieval dùng semantic chunking, sparse–dense hybrid search và reranking;
- **SBV-RR:** relationship retrieval duyệt Legal Knowledge Graph chứa quan hệ sửa đổi, bãi bỏ, dẫn chiếu và định nghĩa.

Thông tin ngữ nghĩa và quan hệ được hợp nhất thành prompt cho LLM. Trên ALQAC2025 và bộ câu hỏi pháp lý Ngân hàng Nhà nước, hệ thống vượt BM25, AdvancedRAG và các baseline LLM. Trên ALQAC2025, recall tăng tới 12% so với BM25 và 8% so với AdvancedRAG; MRR@2 đạt 0,71, F2@2 đạt 0,61. Trên SBV Legal Questions, Recall@10 tăng từ 0,67 lên 0,76 và P@2 tăng 39%.

## 1. Vấn đề của RAG phẳng

Legal text có cấu trúc và liên kết dày đặc. Chunking thông thường có thể làm mất tiêu đề điều, phạm vi áp dụng hoặc quan hệ với văn bản khác. Dense retrieval tìm đoạn tương đồng nhưng không nhất thiết lấy điều sửa đổi, định nghĩa hoặc văn bản được dẫn.

AdvancedRAG mạnh về semantic retrieval nhưng yếu ở relational reasoning. GraphRAG giữ quan hệ nhưng có thể bỏ tín hiệu lexical/legal semantics. SBV-LawGraph kết hợp hai hướng.

## 2. SBV-LR: Legal Retrieval

SBV-LR gồm:

1. semantic chunking;
2. sparse retrieval như BM25;
3. dense retrieval;
4. hợp nhất kết quả;
5. reranking.

BM25 hỗ trợ số hiệu và cụm từ chính xác. Dense retrieval bắt paraphrase. Reranker đánh giá query–chunk trong cùng ngữ cảnh. Module tạo tập evidence trực tiếp có độ liên quan cao.

## 3. SBV-RR: Relationship Retrieval

SBV-RR xây Legal Knowledge Graph bằng zero-shot và few-shot prompting với reasoning LLM. Graph mô hình hóa liên kết giữa các quy định, gồm:

- amendment;
- repeal/replacement;
- citation/reference;
- definition/interpretation;
- introduction of new rules.

Từ các node được SBV-LR tìm thấy, hệ thống duyệt graph để lấy điều liên quan. Cơ chế này tăng khả năng trả lời câu hỏi cần nhiều văn bản và giúp giải thích chuỗi căn cứ.

## 4. Dual retrieval và generation

Hai module chạy song song hoặc bổ trợ. Kết quả được hợp nhất, loại trùng và đóng gói thành prompt có ngữ cảnh. Generator nhận cả evidence trực tiếp và evidence quan hệ.

Thiết kế phân tách giúp thực hiện ablation:

- chỉ SBV-LR;
- chỉ graph expansion;
- dual retrieval;
- bỏ reranker;
- bỏ một loại edge.

## 5. Dataset và đánh giá

Hệ thống được đánh giá trên:

- ALQAC2025/AI-LegalQA 2025;
- internal SBV Legal Questions.

Metric retrieval gồm Recall@k, Precision@k, MRR và F2. End-to-end còn so sánh chất lượng câu trả lời với các LLM mạnh.

## 6. Kết quả

Trên ALQAC2025, SBV-LawGraph đạt recall cao nhất ở các cutoff R@1–R@20, tăng tối đa 12% so với BM25 và 8% so với AdvancedRAG. MRR@2 0,71 cho thấy gold evidence thường được xếp rất cao; F2@2 0,61 phản ánh cân bằng nghiêng về recall.

Trên SBV Legal Questions:

- Recall@10: 0,67 → 0,76 so với AdvancedRAG;
- P@2 tăng 39%.

Kết quả được giải thích bởi việc hybrid retrieval lấy evidence trực tiếp, trong khi graph bổ sung điều liên quan mà similarity search bỏ sót.

## 7. Điểm mạnh

- phù hợp cấu trúc pháp luật Việt Nam;
- kết hợp lexical, semantic và relational signals;
- graph hỗ trợ explainability;
- đánh giá trên benchmark công khai và dữ liệu miền;
- kiến trúc module hóa, dễ ablation.

## 8. Hạn chế

Graph được xây bằng LLM prompting nên edge có thể sai và cần provenance/validation. Công trình có quan hệ amendment/repeal nhưng chưa biểu diễn đầy đủ identity–version và interval hiệu lực. Một edge “sửa đổi” không tự động cho biết phần nào còn hiệu lực tại ngày cụ thể.

Đơn vị retrieval chủ yếu article/chunk; luật lao động có thể cần khoản/điểm. Dataset SBV thuộc miền ngân hàng, khác cấu trúc câu hỏi lao động. Chi phí xây graph và cập nhật văn bản mới chưa được phân tích đầy đủ.

## 9. Quan hệ với đề tài

Đây là **closest prior Vietnamese work** về kiến trúc. Đề tài không nên claim novelty cho hybrid retrieval hoặc legal graph nói chung. Khác biệt có thể phát biểu ở ba điểm:

1. đơn vị hạt mịn điều–khoản–điểm và tách provision identity khỏi provision version;
2. hiệu lực thời gian là hard constraint trước/sau graph expansion;
3. benchmark có `query_time`, temporal contrast và metric temporal violation/citation faithfulness.

Graph đề xuất nên thêm:

- `valid_from`, `valid_to` cho node/edge;
- provenance span;
- relation asserted-in-document;
- transition rules;
- version-to-version amendment edges.

## 10. Kết luận

SBV-LawGraph chứng minh dual retrieval kết hợp hybrid search và legal knowledge graph cải thiện Legal QA tiếng Việt. Đây là nền kiến trúc cần kế thừa và đối chiếu trực tiếp. Đóng góp của đề tài phải vượt ở versioned representation, temporal hard filtering và benchmark neo thời gian, không chỉ đổi miền từ ngân hàng sang lao động.


---

<!-- TÀI LIỆU 17: 17_Vietnamese_Legal_QA_Automatic_Data_Enrichment.md -->

# Cải thiện hệ thống hỏi đáp pháp luật tiếng Việt bằng làm giàu dữ liệu tự động

---
source_pdf: "17_Vietnamese_Legal_QA_Automatic_Data_Enrichment.pdf"
pages: 14
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên metric và số liệu."
---

## Tóm tắt

Công trình xây hệ thống article-level retrieval cho hỏi đáp pháp luật dân sự tiếng Việt và đề xuất weak labeling để mở rộng dữ liệu huấn luyện. Corpus có **117.575 điều luật**. Pipeline gồm quickview retrieval để lấy ứng viên nhanh, supervised model để chấm điểm và ensemble lexical–semantic.

Weak-label data làm F2 của supervised model tăng khoảng 8%; khi dùng ensemble, F2 tăng thêm khoảng 1%. Mô hình đầy đủ với top-200 đạt Recall 0,6651, Precision 0,4331 và F2 0,6007, cao hơn Attentive CNN và Paraformer. Công trình là nền tảng sớm cho retrieve–rerank và data enrichment trong Legal QA tiếng Việt.

## 1. Thách thức

Văn bản luật dài, có cấu trúc, quan hệ dẫn chiếu, logic và thời gian. Annotation gold tốn chuyên gia, nên tập dữ liệu nhỏ khó huấn luyện neural retriever. Nhóm tác giả dùng heuristic weak labeling để tạo thêm query–article pairs.

## 2. Pipeline

### 2.1. Parsing và cleaning

Văn bản dân sự được chia thành điều. Metadata và ký tự nhiễu được loại bỏ, nhưng số và từ vựng pháp lý được giữ lại.

### 2.2. Quickview retrieval

Với 117.575 điều, không thể chạy mô hình đắt trên toàn corpus. Quickview dùng:

- BM25 cho word matching;
- FastText hoặc BERT dense indexing cho semantic matching.

Mục tiêu là lấy một tập ứng viên giới hạn.

### 2.3. Supervised scoring

Mô hình supervised học từ dữ liệu gốc và weak labels để chấm điểm query–article. Vì câu hỏi chỉ khớp một phần với điều dài, representation ở cấp câu và đoạn được kết hợp.

### 2.4. Ensemble

Điểm lexical và semantic được trộn với trọng số; trong thí nghiệm, `γ = 0,5`. Ensemble tận dụng exact matching và paraphrase.

## 3. Weak labeling

Heuristic tạo nhãn yếu từ quan hệ giữa câu hỏi, câu trả lời và điều luật. Dữ liệu không chính xác như annotation chuyên gia nhưng tăng độ phủ và giúp model học nhiều biểu đạt.

Kết quả:

- supervised original data: F2 0,3750;
- supervised full data: F2 0,4538;
- ensemble original: F2 0,5925;
- ensemble full: F2 0,6007.

Như vậy, weak labels có ảnh hưởng lớn hơn ở supervised model riêng và vẫn cải thiện ensemble.

## 4. Hiệu quả và latency

Với ensemble full data:

- top-20: F2 0,5252, 0,5 giây;
- top-50: F2 0,5491, 1 giây;
- top-100: F2 0,5771, 1,7 giây;
- top-200: F2 0,6007, 3,4 giây;
- top-500: F2 0,5967, 8,5 giây;
- top-1000: F2 0,5936, 17 giây.

Top-50 hoặc top-100 tạo trade-off tốt cho triển khai thời gian thực, chỉ giảm 2–5% F2 so với mô hình tốt nhất.

## 5. So sánh

- Attentive CNN: R 0,4660, P 0,5919, F2 0,4774;
- Paraformer: R 0,4769, P 0,5987, F2 0,4882;
- proposed top-200: R 0,6651, P 0,4331, F2 0,6007.

Hệ thống đề xuất ưu tiên recall, trong khi Paraformer trả ít điều hơn nên precision cao. Trong Legal QA, lấy thiếu căn cứ có thể nghiêm trọng, nên F2 phù hợp.

## 6. Hạn chế

Weak labels có thể thêm nhiễu và khuếch đại bias của heuristic. Article-level chunking chưa đủ hạt mịn. Corpus và gold không mô hình hóa versioning. Dense indexing cấp câu có thể mất bối cảnh của điều dài. Pipeline chưa đánh giá câu trả lời sinh hoặc citation faithfulness.

## 7. Giá trị cho đề tài

Công trình gợi ý:

- dùng BM25 làm candidate generator;
- kết hợp lexical–semantic scores;
- dùng weak/synthetic labels để thích nghi retriever;
- tối ưu top-k theo latency;
- ưu tiên F2 và recall.

Đề tài có thể thay weak label đơn giản bằng labels có provenance, hard negatives và temporal negatives. Mỗi pair nên gắn `version_id` để không học lẫn phiên bản.

## 8. Kết luận

Automatic data enrichment là hướng hiệu quả khi thiếu annotation. Kết quả chứng minh hybrid/ensemble retrieval và weak labels cải thiện Legal QA tiếng Việt. Đây là tiền đề lịch sử cho các nghiên cứu synthetic retrieval mới hơn, nhưng cần bổ sung cấu trúc, graph và thời gian để phù hợp đề tài.


---

<!-- TÀI LIỆU 19: 19_LegalRAG_Multilingual_Legal_IR.md -->

# LegalRAG: Hệ thống hybrid RAG cho truy xuất pháp lý đa ngôn ngữ

---
source_pdf: "19_LegalRAG_Multilingual_Legal_IR.pdf"
pages: 8
language: "Vietnamese"
translation_mode: "Bản chuyển ngữ học thuật có cấu trúc; giữ nguyên tên mô hình, metric và số liệu."
---

## Tóm tắt

LegalRAG xây hệ thống hỏi đáp song ngữ Bangla–Anh cho Bangladesh Police Gazettes. Bài báo so sánh vanilla RAG với advanced RAG có thêm LLM kiểm tra relevance và refinement query. Dữ liệu gồm 13 gazette giai đoạn 2016–2023 và bộ đánh giá 168 cặp hỏi–đáp. Advanced RAG cải thiện semantic similarity và đánh giá con người với Mixtral 8×7B, Llama 3.1-8B và Gemma 2-9B, nhưng vẫn yếu với out-of-context questions.

## 1. Dữ liệu pháp lý đa ngôn ngữ

Bangladesh Police Gazettes chứa cả Bangla và tiếng Anh, có cấu trúc không đồng nhất và được phát hành dưới dạng PDF. Nội dung gồm quy định nghiệp vụ, đơn vị cảnh sát, đào tạo, điều tra, bắt giữ và phối hợp liên cơ quan.

Nhóm dùng toàn bộ 13 gazette khả dụng từ 2016 đến 2023. Độ dài tài liệu thay đổi từ một trang đến 36 trang.

## 2. OCR và tiền xử lý

PDF loader thông thường xử lý Bangla kém. Pipeline:

1. chuyển từng trang PDF thành JPEG bằng pypdfium2;
2. lọc trung vị, tăng tương phản và chuyển đen trắng;
3. dùng Tesseract OCR với Bangla và English;
4. ghép văn bản từng trang thành tài liệu có cấu trúc.

Đây là minh họa quan trọng cho ingestion: lỗi OCR có thể truyền sang embedding, retrieval và generation.

## 3. Dataset đánh giá

GPT-4o tạo câu hỏi–đáp bằng Bangla từ tài liệu. Hai tác giả kiểm tra và loại mẫu sai. Tập cuối gồm **168 cặp**, bao phủ:

- factual questions;
- temporal changes;
- gazette search;
- Bangla dialect;
- statistical questions;
- grammar/spelling errors;
- out-of-context;
- nhóm khác.

Ba evaluator bản ngữ, có nền tảng luật, đánh giá câu trả lời từ 1 đến 5 theo correctness và quality.

## 4. Vanilla RAG

Tài liệu được chia bằng RecursiveCharacterTextSplitter. **BAAI/bge-m3** tạo embedding đa ngôn ngữ; vector lưu trong ChromaDB. Retriever dùng Maximum Marginal Relevance để cân bằng liên quan và đa dạng. Top-k chunks được nối với query và prompt rồi đưa vào generator.

Vanilla RAG đạt semantic similarity tốt trong finance và scientific data nhưng thấp hơn ở legal gazettes: 0,760 so với 0,895 cho SEC 10-Q và 0,905 cho Llama-2 paper.

## 5. Advanced RAG

Advanced RAG thêm **Llama 3.2-3B** để:

- kiểm tra retrieved chunks có liên quan không;
- refinement query nếu kết quả chưa đủ;
- loại context nhiễu;
- truy xuất lại trước khi generation.

Generators được thử:

- Mixtral 8×7B;
- Llama 3.1-8B;
- Gemma 2-9B.

Temperature đặt 0,1 để ưu tiên tính chính xác.

## 6. Kết quả theo nhóm câu hỏi

Advanced RAG hầu hết cải thiện cosine similarity. Ví dụ:

### Mixtral 8×7B

- temporal: 0,68 → 0,76;
- statistical: 0,69 → 0,77;
- grammar/spelling: 0,72 → 0,79.

### Llama 3.1-8B

- factual: 0,80 → 0,87;
- gazette search: 0,80 → 0,84;
- statistical: 0,68 → 0,80.

### Gemma 2-9B

- factual: 0,79 → 0,81;
- gazette search: 0,75 → 0,79;
- statistical: 0,66 → 0,73.

Out-of-context vẫn thấp và cải thiện ít, cho thấy relevance checking chưa đủ để quyết định abstention.

## 7. Prompt language

Mean cosine similarity gần tương đương khi prompt bằng Bangla hoặc English. BGE-M3 và các LLM đa ngôn ngữ giúp hệ thống ít nhạy với ngôn ngữ hướng dẫn.

## 8. Hạn chế

Dataset chỉ 168 câu và ba evaluator. Câu hỏi ban đầu do GPT-4o sinh nên không hoàn toàn đại diện người dùng. OCR có thể gây lỗi. Advanced RAG dùng thêm LLM, làm tăng latency và chi phí. Hệ thống vẫn trả lời kém khi query ngoài phạm vi và chưa có abstention mạnh.

Temporal questions chỉ là một category đánh giá, chưa có versioned legal representation hoặc hard validity filtering.

## 9. Giá trị cho đề tài

LegalRAG gợi ý query refinement và relevance check như lớp hỗ trợ retrieval. Với luật lao động Việt Nam, có thể dùng:

- query classifier xác định domain và mốc thời gian;
- relevance verifier trước generation;
- query rewriting từ ngôn ngữ đời thường sang thuật ngữ pháp lý;
- abstention nếu evidence không đủ;
- low temperature và structured answer format.

Tuy nhiên, refinement LLM không được phép tự quyết định hiệu lực. Temporal validity phải do metadata và rule engine kiểm tra.

## 10. Kết luận

Advanced RAG có relevance checking và query refinement cải thiện QA trên gazette song ngữ tài nguyên thấp. Công trình bổ sung góc nhìn ingestion/OCR, multilingual retrieval và query refinement. Đối với đề tài, đây là module phụ hữu ích, còn novelty chính vẫn là cấu trúc, liên văn bản và temporal hard constraints.


---

<!-- TÀI LIỆU 20: 20_KG_RAG_Vietnamese_Legal_QA.md -->

# Tích Hợp Đồ Thị Tri Thức với RAG Phục Vụ Hỏi Đáp Pháp Luật Việt Nam

---
source_pdf: "20_KG_RAG_Vietnamese_Legal_QA.pdf"
pages: 13
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, lưu giữ kiến trúc đồ thị văn bản luật, hàm xếp hạng lai và kết quả trên miền Luật Lao động Việt Nam phục vụ đề tài nghiên cứu."
---

## Thông tin công trình

**Tên gốc:** *Integrating Knowledge Graph with Retrieval-Augmented Generation for Vietnamese Legal Question Answering*  
**Tác giả:** Vuong T Pham, Minh Phan (Trường Đại học Sài Gòn, TP. Hồ Chí Minh, Việt Nam).  
**Nơi công bố:** DS Journal of Digital Science and Technology, Tập 5, Số 1, tr. 1–13 (Tháng 1–3/2026).  
**DOI:** 10.59232/DST-V5I1P101.  
**Lĩnh vực thực nghiệm:** Luật Giao dịch điện tử, Luật Đất đai và **Luật Lao động Việt Nam**.

## Tóm tắt

Các mô hình ngôn ngữ lớn (LLM) ngày càng được áp dụng rộng rãi cho các hệ thống hỏi đáp tự động, nhưng ứng dụng pháp lý đòi hỏi câu trả lời phải có căn cứ điều khoản rõ ràng và tuyệt đối hạn chế các phát biểu không có chứng cứ. Bài báo đề xuất một khung làm việc tích hợp **Đồ thị Tri thức (Knowledge Graph - KG)** dựa trên ontology với **Retrieval-Augmented Generation (RAG)** dành riêng cho bài toán hỏi đáp pháp luật Việt Nam.

Phương pháp xây dựng một đồ thị tri thức nhận biết văn bản (document-aware KG) bảo toàn toàn vẹn cấu trúc phân cấp của văn bản quy phạm pháp luật Việt Nam:
$$\text{Văn bản} \rightarrow \text{Chương} \rightarrow \text{Mục} \rightarrow \text{Điều} \rightarrow \text{Khoản} \rightarrow \text{Điểm}$$
đồng thời mã hóa các mối quan hệ ngữ nghĩa và quan hệ dẫn chiếu chéo (cross-reference). Quá trình truy xuất nhận biết đồ thị được kết hợp với một hàm xếp hạng lai (hybrid ranking function) cân bằng giữa độ tương đồng ngữ nghĩa (semantic similarity) và độ tin cậy từ cấu trúc đồ thị (graph-derived confidence). Các quy định pháp luật truy xuất được cung cấp cho LLM thông qua mẫu prompt có ràng buộc nhằm sinh câu trả lời kèm trích dẫn điều khoản tường minh.

Thực nghiệm trên ba lĩnh vực pháp luật Việt Nam (Giao dịch điện tử, Đất đai và Lao động) cho thấy hệ thống đạt **độ chính xác câu trả lời 85,7%**, vượt trội so với tìm kiếm từ khóa BM25 (62,3%) và mô hình LLM thuần không dùng RAG (71,5%), đồng thời nâng cao rõ rệt độ chuẩn xác của trích dẫn.

**Từ khóa:** Knowledge Graph, Large Language Models, Legal Question Answering, Ontology, Retrieval-Augmented Generation, Vietnamese NLP, Luật Lao động.

## 1. Động cơ và Thách thức trong Pháp luật Việt Nam

Các hệ thống hỏi đáp pháp luật tại Việt Nam gặp phải các trở ngại đặc thù:
- **Cấu trúc thứ bậc nghiêm ngặt:** Mỗi quy định pháp luật không đứng riêng lẻ mà nằm trong cấu trúc thứ bậc từ Văn bản đến Điểm. Nội dung của một Khoản hoặc Điểm chịu sự chi phối trực tiếp của tiêu đề Điều và tên Chương. RAG thông thường khi cắt nhỏ văn bản (chunking) sẽ làm mất hoàn toàn ngữ cảnh cha này.
- **Mạng lưới dẫn chiếu dày đặc:** Rất nhiều điều khoản trong pháp luật lao động quy định theo kiểu "theo quy định tại Khoản 2 Điều này" hoặc "thực hiện theo quy định của pháp luật về bảo hiểm xã hội". Truy xuất phẳng không thể nhảy theo các liên kết dẫn chiếu này.
- **Nguy cơ sinh trích dẫn ảo:** LLM có xu hướng bịa số điều hoặc ghép nội dung của điều này vào số hiệu của điều khác.

## 2. Kiến trúc Đồ thị Tri thức và Quy trình Xử lý

### 2.1. Bản thể học (Ontology) và Đồ thị Tri thức Pháp luật
Đồ thị biểu diễn hai nhóm nút và quan hệ chính:
1. **Quan hệ cấu trúc thứ bậc:**
   - Các nút đại diện cho: `Document`, `Chapter`, `Section`, `Article`, `Clause`, `Point`.
   - Các cạnh biểu diễn quan hệ chứa đựng: `has_chapter`, `has_article`, `has_clause`, `has_point`. Nhờ đó, mỗi `Clause` hay `Point` luôn truy vết ngược được về `Article` và `Document` chứa nó.
2. **Quan hệ liên văn bản và dẫn chiếu:**
   - Cạnh `refers_to`: Biểu diễn việc một điều khoản dẫn chiếu tới một điều khoản khác cùng văn bản hoặc khác văn bản.
   - Cạnh `defines`: Định nghĩa các thuật ngữ pháp lý.

### 2.2. Hàm Xếp Hạng Lai (Hybrid Ranking)
Khi có câu hỏi, hệ thống tính toán điểm ứng viên kết hợp:
$$S(q, v) = \alpha \cdot S_{\text{semantic}}(q, v) + (1 - \alpha) \cdot S_{\text{graph}}(q, v)$$
Trong đó:
- $S_{\text{semantic}}(q, v)$ là độ tương đồng cosine giữa vector câu hỏi và vector embedding của quy định.
- $S_{\text{graph}}(q, v)$ là điểm số lan truyền trên đồ thị dựa trên mức độ kết nối và độ tin cậy của các nút lân cận.
- $\alpha$ là hệ số cân bằng (thực nghiệm chọn $\alpha \approx 0.6$).

### 2.3. Sinh Câu trả lời có Ràng buộc Trích dẫn
Ngữ cảnh đưa vào LLM được định dạng kèm mã định danh cấu trúc (ví dụ: `[Điều 36, Khoản 1, Điểm b - Bộ luật Lao động 2019]`). Prompt ép buộc mô hình chỉ được trả lời dựa trên các đoạn văn bản được cấp và phải trích dẫn đúng định danh đó sau mỗi luận điểm.

## 3. Kết quả Thực nghiệm

Thử nghiệm trên 3 bộ dữ liệu luật Việt Nam:
- **BM25 baseline:** Độ chính xác 62,3%, thường xuyên bỏ sót các câu hỏi dùng ngôn ngữ đời thường không trùng từ khóa luật.
- **Pure LLM (Zero-shot GPT-3.5/4):** Độ chính xác 71,5%, mắc nhiều lỗi ảo giác và trích dẫn số điều không tồn tại trong luật Việt Nam.
- **Standard Flat RAG:** Độ chính xác 76,8%.
- **KG-RAG (Đề xuất):** Đạt độ chính xác **85,7%**. Đặc biệt trên miền **Luật Lao động**, hệ thống giải quyết xuất sắc các câu hỏi liên quan đến điều kiện đơn phương chấm dứt hợp đồng lao động và chế độ thai sản nhờ truy vết tốt cấu trúc Điều–Khoản.

## 4. Giá trị Tham khảo Trực tiếp cho Đề tài

1. **Khẳng định tính đúng đắn của việc giữ nguyên cấu trúc phân cấp:** Việc mã hóa cấu trúc `Điều → Khoản → Điểm` và truy vết ngược văn bản cha là hoàn toàn tương thích với module `parsing/structure.py` và `chunking/logical_units.py` trong repo của chúng ta.
2. **Bộ dữ liệu đối chiếu:** Nghiên cứu này công bố kết quả trực tiếp trên Luật Lao động Việt Nam năm 2026, cung cấp một cột mốc thực nghiệm giá trị để so sánh đối chứng với các hệ thống B0, C1 và P1 của đề tài.


---

<!-- TÀI LIỆU 21: 21_LegalBench_RAG.md -->

# LegalBench-RAG: Bộ Benchmark Chuyên Biệt Đánh Giá Khâu Truy Xuất Của Hệ Thống RAG Trong Miền Pháp Lý

---
source_pdf: "21_LegalBench_RAG.pdf"
pages: 12
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích chi tiết phương pháp đánh giá tầng truy xuất (retrieval step) trong Legal RAG phục vụ đề tài nghiên cứu."
---

## Thông tin công trình

**Tên gốc:** *LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain*  
**Tác giả:** Nicholas Pipitone, Ghita Houir Alami (Zero Entropy).  
**Nơi công bố:** arXiv:2408.10343 [cs.AI], Tháng 8/2024.  
**Mã nguồn và dữ liệu:** `https://github.com/zeroentropy-cc/legalbenchrag`.  
**Benchmark:** LegalBench-RAG và LegalBench-RAG-mini.

## Tóm tắt

Các hệ thống Retrieval-Augmented Generation (RAG) đang trở thành công nghệ then chốt cho các ứng dụng trí tuệ nhân tạo trong lĩnh vực pháp lý. Mặc dù các bộ benchmark hiện có (như LegalBench) tập trung đánh giá năng lực sinh ngôn ngữ (generative capabilities) của các mô hình ngôn ngữ lớn (LLM), vẫn tồn tại một khoảng trống nghiên cứu nghiêm trọng trong việc **đánh giá độc lập khâu truy xuất (retrieval step)** của pipeline RAG.

Để giải quyết vấn đề này, bài báo giới thiệu **LegalBench-RAG**, bộ benchmark đầu tiên được thiết kế chuyên biệt để đo lường hiệu năng của tầng truy xuất trong các hệ thống RAG pháp lý. LegalBench-RAG nhấn mạnh yêu cầu **truy xuất chính xác ở mức độ mịn (precise retrieval)**, tập trung trích xuất các đoạn văn bản (snippets) ngắn gọn nhưng có tính liên quan cao nhất thay vì chỉ trả về mã định danh tài liệu tổng thể (Document IDs) hoặc các khối văn bản (chunks) quá lớn, thô và không chọn lọc. Các đoạn trích thô này thường làm tràn cửa sổ ngữ cảnh, gây lãng phí chi phí tính toán, tăng độ trễ và khiến LLM dễ bị lãng quên hoặc sinh ảo giác. Quan trọng hơn, việc truy xuất trúng đoạn trích cụ thể là điều kiện bắt buộc để LLM sinh được trích dẫn chuẩn xác cho người dùng.

Bộ dữ liệu gồm **6.858 cặp câu hỏi–câu trả lời** trên kho ngữ liệu quy mô hơn **79 triệu ký tự**, được chuyên gia pháp lý gắn nhãn thủ công hoàn toàn. Tác giả cũng phát hành phiên bản rút gọn **LegalBench-RAG-mini** phục vụ thử nghiệm và lặp nhanh.

**Từ khóa:** LegalBench-RAG, Legal Information Retrieval, Snippet Retrieval, Evaluation Benchmark, Context Window Optimization.

## 1. Động cơ Nghiên cứu: Khoảng trống ở Tầng Truy Xuất Pháp lý

Phần lớn các nghiên cứu đánh giá RAG trước đây chỉ đo lường đầu ra cuối cùng của LLM (câu trả lời đúng hay sai). Cách tiếp cận này che giấu các lỗi nghiêm trọng ở tầng truy xuất:
- Một LLM mạnh có thể trả lời đúng nhờ kiến thức nền có sẵn (pre-training) dù bộ truy xuất lấy về tài liệu hoàn toàn sai.
- Ngược lại, bộ truy xuất có thể lấy đúng tài liệu nhưng LLM lại không biết cách tổng hợp.
- Trong miền pháp lý, "truy xuất đúng một tài liệu dài 50 trang" không có nhiều giá trị thực tiễn nếu hệ thống không chỉ ra được chính xác **Khoản nào, Đoạn nào** là căn cứ pháp lý trực tiếp. Nếu nhồi toàn bộ 50 trang vào context window, mô hình sẽ gặp hiện tượng "Lost in the Middle" (bị lãng quên thông tin ở giữa) và chi phí token tăng vọt.

Do đó, việc cô lập và đánh giá riêng tầng truy xuất là bước đi tất yếu để tối ưu hóa hệ thống Legal RAG.

## 2. Thiết kế và Quy mô Bộ Dữ liệu LegalBench-RAG

- **Nguồn gốc:** Tác giả truy vết ngược các câu hỏi trong benchmark nổi tiếng LegalBench về đúng vị trí xuất xứ nguyên bản của chúng trong kho văn bản luật, hợp đồng và án lệ.
- **Quy mô:**
  - 6.858 truy vấn pháp lý;
  - Ngữ liệu chứa hơn 79 triệu ký tự văn bản pháp luật;
  - 100% ground truth được xác thực bởi chuyên gia pháp lý (human-annotated).
- **Tiêu chí Ground Truth:** Vùng chứng cứ đúng (gold evidence) được xác định là đoạn văn bản tối thiểu (minimal span) đủ để trả lời câu hỏi, không bao gồm các đoạn thừa xung quanh.

## 3. Các Chỉ Số Đo Lường Chính (Retrieval Metrics)

LegalBench-RAG chuẩn hóa các metric đo lường tầng retrieval:
- **Recall@k:** Tỷ lệ phần trăm các đoạn chứng cứ vàng xuất hiện trong top-$k$ kết quả truy xuất.
- **Precision@k:** Tỷ lệ phần trăm các đoạn truy xuất trong top-$k$ thực sự chứa thông tin liên quan.
- **Mean Reciprocal Rank (MRR):** Vị trí xếp hạng trung bình của đoạn chứng cứ vàng đầu tiên được tìm thấy.
- **Normalized Discounted Cumulative Gain (nDCG@k):** Đo lường chất lượng xếp hạng có tính đến trọng số vị trí.

## 4. Kết quả Thực nghiệm và Phát hiện Đáng chú ý

Thử nghiệm hàng loạt bộ truy xuất tiên tiến (dense bi-encoders, sparse BM25, hybrid retrievers):
1. **Các mô hình nhúng tổng quát (general embeddings) hoạt động kém trên văn bản luật:** Các mô hình như OpenAI `text-embedding-3`, Cohere hay bge thông thường bị giảm sút độ chính xác đáng kể do không phân biệt được các sắc thái ngữ nghĩa tinh vi giữa các điều khoản luật có từ vựng tương tự nhau.
2. **Hybrid Retrieval vượt trội rõ rệt:** Sự kết hợp giữa BM25 (độ chính xác từ vựng) và Dense Embeddings mang lại Recall@k cao hơn hẳn so với việc chạy đơn lẻ từng phương pháp.
3. **Kích thước Chunking có tính quyết định:** Chunk quá lớn làm giảm Precision@k; chunk quá nhỏ làm mất ngữ cảnh bổ nghĩa. Cần có chiến lược phân đoạn có cấu trúc (structure-aware chunking).

## 5. Ý nghĩa và Bài học đối với Đề tài Legal RAG Lao động Việt Nam

1. **Tách biệt đánh giá Retrieval và Generation:** Rất phù hợp với thiết kế của đề tài chúng ta, trong đó phép so sánh $B0 \rightarrow C1$ và $C1 \rightarrow P1$ nhằm cô lập chính xác đóng góp của retrieval stack và fine-tuning retriever trước khi đưa vào generator.
2. **Nguyên tắc Minimal Evidence Span:** Thay vì truy xuất toàn bộ văn bản hay toàn bộ Điều luật quá dài, hệ thống cần trích xuất chính xác đến cấp Khoản/Điểm (tương ứng với `provision_version` và `logical_units.py` trong repo).


---

<!-- TÀI LIỆU 22: 22_ViDRILL.md -->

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


---

<!-- TÀI LIỆU 23: 23_DRiLL_VLSP.md -->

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


---

<!-- TÀI LIỆU 25: 25_Benchmarking_Legal_RAG.md -->

# Đánh Giá Benchmark Legal RAG: Triển Vọng và Giới Hạn Của Khảo Sát Luật Thành Văn Bằng AI

---
source_pdf: "25_Benchmarking_Legal_RAG.pdf"
pages: 25
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích chi tiết benchmark LaborBench trên luật bảo hiểm thất nghiệp và các sai lầm cốt lõi của RAG pháp lý từ Đại học Stanford."
---

## Thông tin công trình

**Tên gốc:** *Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys*  
**Tác giả:** Mohamed Afane, Emaan Hariri, Derek Ouyang, Daniel E. Ho (Trường Luật Đại học Stanford - Stanford Law School).  
**Nơi công bố:** Công trình nghiên cứu Stanford RegLab, 2026 (25 trang).  
**Lĩnh vực nghiên cứu:** Khảo sát luật thành văn (Statutory Surveys), **Luật Lao động & Bảo hiểm Thất nghiệp (Unemployment Insurance - UI)**.  
**Bộ benchmark sử dụng:** LaborBench (xây dựng dựa trên kết quả khảo sát thủ công kéo dài nhiều tháng của các luật sư thuộc Bộ Lao động Hoa Kỳ - US Department of Labor).

## Tóm tắt

Retrieval-Augmented Generation (RAG) mang lại tiềm năng to lớn cho trí tuệ nhân tạo trong ngành luật, nhưng các bộ benchmark đánh giá có hệ thống vẫn còn rất khan hiếm. Nghiên cứu trước đây đã giới thiệu **LaborBench** nhằm đánh giá các mô hình RAG dựa trên "sự thật nền" (ground truth) thu thập từ cuộc khảo sát thủ công, toàn diện kéo dài nhiều tháng của các luật sư thuộc Bộ Lao động Hoa Kỳ (DOL) đối với toàn bộ các đạo luật về bảo hiểm thất nghiệp tại tất cả các bang của Mỹ. Kết quả trước đây cho thấy các hệ thống RAG tiêu chuẩn hoạt động rất kém (chỉ đạt 70% độ chính xác trên các nhiệm vụ Boolean).

Trong nghiên cứu này, nhóm tác giả Stanford đánh giá ba công cụ mới nổi:
1. **STARA (Statutory Research Assistant):** Công cụ nghiên cứu luật thành văn chuyên biệt do nhóm phát triển;
2. **Westlaw AI:** Nền tảng pháp lý thương mại hàng đầu của Thomson Reuters;
3. **Lexis+ AI:** Nền tảng pháp lý thương mại hàng đầu của LexisNexis.

Nghiên cứu mang lại 5 đóng góp chính:
1. Chứng minh STARA đạt bước nhảy vọt về hiệu năng, nâng độ chính xác lên **83%**;
2. Phát hiện các nền tảng thương mại lớn hoạt động rất đáng thất vọng: **Westlaw AI chỉ đạt 58%**, **Lexis+ AI chỉ đạt 64%**, thậm chí kém hơn cả một pipeline RAG tiêu chuẩn mã nguồn mở;
3. Thực hiện phân tích lỗi toàn diện, đối chiếu chi tiết đầu ra với kết quả của luật sư DOL, chỉ ra hai nhóm lỗi lớn: **Lỗi lập luận (reasoning errors)** — như nhầm lẫn giữa các khái niệm pháp lý lân cận, hiểu sai các trường hợp ngoại lệ quy định trong luật; và **Lỗi truy xuất (retrieval failures)** — bỏ sót các điều khoản luật liên quan cốt lõi;
4. Phát hiện bất ngờ: Rất nhiều "lỗi" của AI thực chất lại là do **các luật sư con người của Bộ Lao động bỏ sót trong quá trình khảo sát thủ công**. Sau khi hiệu đính lại ground truth, độ chính xác thực tế của STARA đạt tới **92%**;
5. Đề xuất các nguyên tắc thiết kế cụ thể làm kim chỉ nam để xây dựng các hệ thống Legal RAG có khả năng nghiên cứu luật đa thẩm quyền chính xác và tin cậy.

**Từ khóa:** Legal RAG, Statutory Surveys, LaborBench, Unemployment Insurance, Legal Reasoning, Westlaw AI, Lexis+ AI, Stanford RegLab.

## 1. Bối cảnh và Thách thức trong Khảo Sát Luật Thành Văn (Statutory Survey)

Khảo sát luật thành văn là nhiệm vụ pháp lý điển hình: Trả lời một câu hỏi pháp lý thống nhất trên toàn bộ các bộ luật (ví dụ: *"Điều kiện về thời gian đóng bảo hiểm tối thiểu để được hưởng trợ cấp thất nghiệp tại từng bang là gì?"*).
Nhiệm vụ này cực kỳ khó đối với AI vì:
- **Tính đa tầng và phân tán:** Câu trả lời không nằm trọn vẹn trong một điều luật duy nhất mà chia thành điều kiện chung, các trường hợp ngoại lệ (exceptions), quy định tính toán và các định nghĩa chuyên biệt.
- **Dẫn chiếu phức tạp:** Điều khoản này loại trừ điều khoản khác hoặc dẫn chiếu sang một đạo luật riêng biệt.
- **Rủi ro ảo giác pháp lý:** Các công cụ thương mại thường có xu hướng "tự tin khẳng định" ngay cả khi câu trả lời thiếu cơ sở văn bản.

## 2. Kết quả Thực nghiệm So sánh

| Hệ thống | Độ chính xác (Accuracy) | Ghi chú đánh giá |
| :--- | :---: | :--- |
| **Westlaw AI** | 58% | Thất bại nặng ở việc nắm bắt các điều khoản ngoại lệ, hallucination cao |
| **Lexis+ AI** | 64% | Thường xuyên bỏ sót các sửa đổi luật gần nhất |
| **Standard Baseline RAG** | 70% | RAG phẳng dùng embedding thông thường |
| **STARA (Đề xuất)** | **83%** | Pipeline chuyên miền với retrieval nhận biết cấu trúc |
| **STARA (Sau khi hiệu đính lỗi con người)** | **92%** | Phát hiện nhiều điểm luật sư DOL bỏ sót |

Kết quả này là một hồi chuông cảnh báo: Các giải pháp thương mại đắt đỏ (Westlaw, Lexis) chưa hề giải quyết được bài toán căn bản của RAG pháp lý do vẫn phụ thuộc vào truy xuất văn bản phẳng và thiếu cơ chế kiểm soát cấu trúc quy phạm.

## 3. Phân tích Các Chế Độ Lỗi Điển Hình trong Legal RAG

Nhóm tác giả phân loại các lỗi của RAG thành:
1. **Lỗi Truy xuất (Retrieval Failures):**
   - Không tìm được điều khoản liên quan do từ vựng câu hỏi không trùng với ngôn ngữ lập pháp cổ điển.
   - Bỏ sót các điều khoản quy định về định nghĩa hoặc ngoại lệ nằm ở các chương khác trong cùng đạo luật.
2. **Lỗi Lập luận (Reasoning Errors):**
   - Nhầm lẫn khái niệm: Ví dụ nhầm giữa "disqualification" (mất quyền hưởng) và "ineligibility" (chưa đủ điều kiện hưởng).
   - Đảo ngược ngoại lệ: Không nhận ra một mệnh đề "Trừ trường hợp..." phủ định lại quy tắc chung ở đầu điều luật.

## 4. Giá trị Đóng góp Trực tiếp cho Đề tài Legal RAG Lao động Việt Nam

1. **Minh chứng trên đúng lĩnh vực Bảo hiểm Thất nghiệp (BHTN):**
   Đề tài của chúng ta chọn 3 cụm trọng tâm gồm Hợp đồng lao động, Bảo hiểm xã hội và **Bảo hiểm thất nghiệp**. Việc bài báo của Stanford phân tích sâu sắc cấu trúc luật bảo hiểm thất nghiệp (với các điều kiện hưởng, thời gian đóng, trường hợp loại trừ) khẳng định tầm quan trọng chiến lược và tính thời sự quốc tế của đề tài.
2. **Bài học về cấu trúc ngoại lệ và liên văn bản:** Hệ thống RAG bắt buộc phải duyệt được đồ thị dẫn chiếu (`cross_document`) và không được cắt đứt các điều khoản ngoại lệ ra khỏi điều khoản nguyên tắc chung.
3. **Cảnh báo về Ground Truth thủ công:** Ngay cả chuyên gia luật cũng có thể bỏ sót điều khoản khi làm benchmark; do đó việc đối soát đa nguồn (tam giác nguồn: VBPL, Công báo, Pháp điển) trong pipeline của chúng ta là cực kỳ xác đáng.


---

<!-- TÀI LIỆU 26: 26_Legal_Information_Extraction_Survey.md -->

# Tổng Quan Về Trích Xuất Thông Tin Pháp Lý: Hiện Trạng và Các Thách Thức Mở

---
source_pdf: "26_Legal_Information_Extraction_Survey.pdf"
pages: 72
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, tổng hợp toàn diện khảo sát 72 trang về Legal IE gồm Nhận dạng thực thể (LNER), Trích xuất quan hệ (LRE) và Phát hiện sự kiện (LED) phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *Survey on legal information extraction: current status and open challenges*  
**Tác giả:** Damith Premasiri, Tharindu Ranasinghe, Ruslan Mitkov, Mo El-Haj, Ingo Frommholz (Đại học Lancaster, VinUniversity Hà Nội, Đại học Modul Vienna).  
**Nơi công bố:** Knowledge and Information Systems (KAIS), Tập 67, tr. 11287–11358 (2025).  
**DOI:** 10.1007/s10115-025-02600-5.  
**Quy mô khảo sát:** Công trình tổng quan toàn diện dài 72 trang, khảo sát hàng trăm bài báo và hệ thống Legal IE toàn cầu.  
**Kho tài nguyên công khai:** `https://github.com/DamithDR/legalinformationextraction`.

## Tóm tắt

Mục tiêu của **Trích xuất thông tin (Information Extraction - IE)** là rút trích tri thức có cấu trúc (như thực thể, mối quan hệ và sự kiện) từ các văn bản phi cấu trúc hoặc bán cấu trúc. Trong những năm gần đây, trích xuất thông tin trong văn bản pháp luật (Legal Information Extraction - LIE) thu hút sự quan tâm đặc biệt lớn của cộng đồng Xử lý Ngôn ngữ Tự nhiên (NLP) do nhu cầu cấp thiết về tự động hóa quy trình pháp lý cho luật sư, tòa án và doanh nghiệp.

Vì văn bản pháp luật có tính chất độc nhất vô nhị (ngôn ngữ trang trọng, cấu trúc thứ bậc, cú pháp tầng bậc và logic chặt chẽ), việc xử lý chúng đối mặt với nhiều rào cản kỹ thuật đặc thù. Công trình này trình bày một khảo sát sâu rộng, có hệ thống về những bước tiến gần đây nhất trong trích xuất thông tin pháp lý, tập trung vào ba bài toán cốt lõi:
1. **Nhận dạng thực thể tên pháp lý (Legal Named Entity Recognition - LNER);**
2. **Trích xuất mối quan hệ pháp lý (Legal Relationship Extraction - LRE);**
3. **Phát hiện sự kiện pháp lý (Legal Event Detection - LED).**

Khảo sát tổng hợp tài nguyên ngôn ngữ, bộ dữ liệu benchmark và các kiến trúc hệ thống trên nhiều khu vực tài phán và đa ngôn ngữ cho từng bài toán. Trên cơ sở đó, nhóm tác giả đúc kết những hiểu biết sâu sắc về các kỹ thuật được áp dụng (từ tiếp cận luật/ontology truyền thống, học máy, mô hình ngôn ngữ dạng BERT đến các mô hình ngôn ngữ lớn LLM) và phác thảo các hướng nghiên cứu giàu triển vọng cho tương lai.

**Từ khóa:** Legal Information Extraction, Legal NLP, Legal Named Entity Recognition, Relationship Extraction, Event Detection, Legal Knowledge Graph.

## 1. Ba Trụ Cột của Trích Xuất Thông Tin Pháp Lý (Legal IE)

Khảo sát phân rã toàn bộ miền Legal IE thành 3 bài toán nền tảng:

### 1.1. Legal Named Entity Recognition (LNER)
- **Mục tiêu:** Xác định và phân loại các thực thể pháp lý trong văn bản.
- **Các lớp thực thể chính:**
  - `PROVISION`: Tên điều khoản, số hiệu luật (ví dụ: "Điều 20 Bộ luật Lao động 2019").
  - `COURT`: Tên cơ quan tài phán, tòa án các cấp.
  - `PERSON / PARTY`: Đương sự, nguyên đơn, bị đơn, người lao động, người sử dụng lao động.
  - `STATUTE`: Văn bản quy phạm pháp luật (Luật, Nghị định, Thông tư).
  - `LEGAL_CONCEPT`: Các khái niệm pháp lý (hợp đồng thử việc, trợ cấp mất việc làm, sa thải).

### 1.2. Legal Relationship Extraction (LRE)
- **Mục tiêu:** Nhận diện mối quan hệ có ý nghĩa pháp lý giữa các thực thể hoặc giữa các điều khoản luật.
- **Các quan hệ then chốt:**
  - `CITES / REFERS_TO`: Dẫn chiếu tới văn bản hoặc điều khoản khác.
  - `AMENDS / SUPERSEDES`: Sửa đổi, bổ sung hoặc thay thế điều khoản cũ.
  - `DETAILS / GUIDES`: Quy định chi tiết hoặc hướng dẫn thi hành.
  - `APPLIES_TO`: Quy định áp dụng cho nhóm đối tượng cụ thể.

### 1.3. Legal Event Detection (LED)
- **Mục tiêu:** Phát hiện các sự kiện pháp lý diễn ra trong vòng đời của vụ việc hoặc vòng đời của văn bản luật.
- **Sự kiện lập pháp:** Ban hành (enactment), có hiệu lực (effective), sửa đổi (amendment), đình chỉ hoặc bãi bỏ (repeal).
- **Sự kiện vụ việc:** Ký kết hợp đồng, vi phạm kỷ luật, chấm dứt hợp đồng lao động, nộp đơn khởi kiện, tuyên án.

## 2. Tiến Hóa của Các Phương Pháp Tiếp Cận trong Legal IE

Bài báo phân tích lộ trình tiến hóa công nghệ:
1. **Dựa trên Quy tắc và Bản thể học (Rule-based & Ontology-driven):** Sử dụng biểu thức chính quy (Regex) và mẫu ngữ pháp. Rất hiệu quả và đạt độ chính xác gần như tuyệt đối với các cấu trúc văn bản pháp quy có chuẩn tắc chặt chẽ (như số hiệu văn bản, định dạng trích dẫn Điều/Khoản).
2. **Mô hình Dựa trên Bi-LSTM-CRF và Transformers (BERT, RoBERTa):** Nắm bắt ngữ cảnh tốt hơn cho việc trích xuất thực thể và quan hệ trong các đoạn văn bản tự do, án lệ.
3. **Mô hình Ngôn ngữ Lớn (LLMs & In-Context Learning):** Khả năng zero-shot và few-shot ấn tượng, nhưng gặp khó khăn về độ tin cậy và chi phí nếu áp dụng trên quy mô lớn mà không có cơ chế kiểm soát biên (boundary constraints).

## 3. Các Thách Thức Mở (Open Challenges)

1. **Vấn đề Hiệu lực Thời gian và Biến đổi Động (Temporal Dynamics):** Các hệ thống IE hiện tại chủ yếu xử lý văn bản như các ảnh chụp tĩnh (static snapshots), chưa mô hình hóa được trạng thái biến đổi theo thời gian của thực thể và quan hệ.
2. **Sự Khan hiếm Ngữ liệu Gán nhãn Chất lượng cao (Annotated Data Scarcity):** Gán nhãn dữ liệu pháp luật đòi hỏi kiến thức chuyên gia luật đắt đỏ, không thể dùng crowdsourcing thông thường.
3. **Tính Đa Thẩm Quyền và Xuyên Văn Bản (Cross-jurisdiction & Cross-document):** Khả năng kết nối tri thức xuyên suốt chuỗi văn bản từ Luật xuống Nghị định, Thông tư hướng dẫn còn rất sơ khai.

## 4. Ý nghĩa và Căn cứ Phương pháp luận cho Đề tài

1. **Cơ sở khoa học cho kiến trúc Offline Pipeline:** Khảo sát của Premasiri et al. khẳng định sự kết hợp giữa **Rule-based/Structure-guided parsing** (cho các cấu trúc quy phạm chuẩn tắc) và **Machine Learning/NLP** (cho trích xuất ngữ nghĩa) là chiến lược tối ưu nhất hiện nay. Điều này củng cố tuyệt đối cho thiết kế của nhánh offline corpus trong repo chúng ta (`ingestion/`, `parsing/`, `cross_document/`, `temporal/`).
2. **Mô hình hóa quan hệ liên văn bản và thời gian:** Ba bài toán LNER, LRE và LED tương ứng một-đối-một với ba module cốt lõi của chúng ta:
   - LNER $\leftrightarrow$ `parsing/identity.py`, `parsing/structure.py`;
   - LRE $\leftrightarrow$ `cross_document/relation_candidates.py`, `action_targets.py`;
   - LED $\leftrightarrow$ `temporal/transitions.py`, `temporal/reconstruct.py`.


---

<!-- TÀI LIỆU 27: 27_LegalGraphRAG.md -->

# LegalGraphRAG: Khung Graph RAG Đa Tác tử phục vụ Suy luận Pháp lý Đáng tin cậy

---
source_pdf: "27_LegalGraphRAG.pdf"
pages: 30
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, giữ các thông tin thực nghiệm, kiến trúc đồ thị phân cấp và cơ chế đa tác tử phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation for Reliable Legal Reasoning*  
**Tác giả:** Zerui Chen, Qinggang Zhang, Zhishang Xiang, Zhimin Wei, Linfeng Gao, Xiao Huang, Zhihong Zhang, Jinsong Su (Đại học Hạ Môn, Đại học Cát Lâm, Đại học Bách khoa Hồng Kông).  
**Nơi công bố:** ACL 2026 (Association for Computational Linguistics).  
**Hệ thống đề xuất:** LegalGraphRAG.

## Tóm tắt

Các hệ thống Graph-based Retrieval-Augmented Generation (GraphRAG) đã khắc phục hạn chế của truy xuất văn bản phẳng nhờ cấu trúc tri thức thành đồ thị quan hệ, cho phép suy luận nhất quán và hiệu quả hơn. Tuy nhiên, việc áp dụng GraphRAG vào các miền chuyên biệt như suy luận pháp lý đối mặt với hai thách thức cốt tử:
1. **Dữ liệu pháp lý có tính dị thể và đa mức hạt (heterogeneous & multi-granular):** Bao gồm từ tình tiết vụ án thực tế, điều khoản luật thành văn đến các giải thích, hướng dẫn áp dụng và nguyên tắc pháp lý trừu tượng. Một đồ thị phẳng không thể phân biệt ranh giới giữa tình tiết cụ thể, quy tắc được áp dụng và nguyên lý nền tảng, gây nhiễu và hạn chế độ chính xác khi truy xuất.
2. **Yêu cầu suy luận dựa trên chứng cứ minh bạch, có thể kiểm chứng:** RAG truyền thống thường đưa trực tiếp ngữ cảnh truy xuất vào LLM mà không qua cơ chế thẩm định, dẫn đến suy luận mờ đục và dễ mắc sai lầm logic.

Để giải quyết vấn đề này, bài báo đề xuất **LegalGraphRAG**, một khung làm việc gồm hai thành phần trọng tâm:
- **Đồ thị pháp lý phân cấp (Hierarchical Legal Graph):** Tổ chức các nguồn tri thức pháp lý theo các tầng trừu tượng khác nhau, cho phép truy xuất đúng mức độ chi tiết cần thiết.
- **Hệ thống đa tác tử (Multi-Agent System) phục vụ suy luận tin cậy:** Gồm ba vai trò phân định rõ ràng:
  - *Researcher (Nhà nghiên cứu):* Truy xuất các ứng viên chứng cứ từ đồ thị phân cấp.
  - *Auditor (Kiểm toán viên):* Thẩm định nghiêm ngặt tính hợp lệ và căn cứ của chứng cứ so với văn bản nguồn.
  - *Adjudicator (Thẩm phán / Người phán quyết):* Tổng hợp tập chứng cứ đã được xác minh để đưa ra phán quyết và giải thích cuối cùng.

Thực nghiệm sâu rộng trên các bộ dữ liệu phán quyết pháp lý cho thấy LegalGraphRAG vượt trội đáng kể so với các mô hình RAG phẳng, GraphRAG truyền thống và các phương pháp baseline chuyên miền về cả độ chính xác phán quyết lẫn độ trung thực của chuỗi lập luận.

**Từ khóa:** GraphRAG, Multi-Agent System, Legal Reasoning, Hierarchical Graph, Auditor-Adjudicator, ACL 2026.

## 1. Bối cảnh và Thách thức trong Suy luận Pháp lý bằng RAG

Suy luận pháp lý đòi hỏi sự kết hợp chặt chẽ giữa:
- **Tình tiết thực tế (Factual circumstances):** Ai làm gì, ở đâu, khi nào, thỏa thuận ra sao.
- **Quy phạm điều chỉnh (Normative provisions):** Điều khoản nào trong luật áp dụng cho hành vi đó.
- **Văn bản giải thích, hướng dẫn (Interpretations & Guidance):** Nghị định, thông tư hoặc án lệ hướng dẫn cụ thể cách hiểu điều khoản.

Nếu dùng đồ thị phẳng thông thường (Flat Knowledge Graph), các nút tình tiết và nút nguyên tắc pháp lý bị đánh đồng mức độ ưu tiên, dẫn đến hiện tượng mô hình truy xuất lan man, lấy các khái niệm quá trừu tượng hoặc các chi tiết vụn vặt không liên quan trực tiếp đến quan hệ pháp luật tranh chấp. Hơn nữa, việc giao toàn quyền cho một LLM duy nhất vừa truy xuất, vừa lập luận, vừa kết luận thường dẫn đến hiện tượng "tự biên tự diễn" (hallucination) mà không có khâu kiểm soát chéo.

## 2. Kiến trúc của LegalGraphRAG

### 2.1. Đồ thị pháp lý phân cấp (Hierarchical Legal Graph)
Đồ thị được xây dựng với ba tầng tri thức:
1. **Tầng tình tiết (Instance / Case Level):** Chứa các thực thể, hành vi và quan hệ cụ thể của các vụ việc tiền lệ hoặc hồ sơ thực tế.
2. **Tầng điều khoản quy phạm (Statutory Provision Level):** Mô hình hóa cấu trúc văn bản luật (Bộ luật → Chương → Điều → Khoản/Điểm) cùng các mối quan hệ dẫn chiếu, sửa đổi, hướng dẫn giữa các văn bản.
3. **Tầng nguyên lý / Khái niệm pháp lý (Legal Principle / Concept Level):** Các định nghĩa pháp lý trừu tượng (ví dụ: "quan hệ lao động", "người sử dụng lao động", "lỗi cố ý"), đóng vai trò cầu nối định hướng tìm kiếm khi câu hỏi chưa chỉ định rõ điều khoản cụ thể.

### 2.2. Cơ chế Đa tác tử cho Suy luận Đáng tin cậy
Khung suy luận vận hành theo quy trình phối hợp 3 tác tử:
- **Tác tử Researcher:** Tiếp nhận câu hỏi và dữ kiện vụ việc, thực hiện duyệt đồ thị phân cấp để thu thập đường dẫn chứng cứ (evidence paths) và các ứng viên điều luật liên quan.
- **Tác tử Auditor:** Đóng vai trò cổng kiểm soát chất lượng (quality gate). Auditor kiểm tra chéo từng điều luật ứng viên với văn bản pháp luật gốc: Điều luật có thực sự áp dụng cho đối tượng này không? Có mâu thuẫn hoặc thiếu điều kiện tiên quyết không? Chỉ những chứng cứ vượt qua thẩm định mới được gắn nhãn `VERIFIED`.
- **Tác tử Adjudicator:** Nhận tập chứng cứ đã xác minh từ Auditor, thực hiện lập luận tổng hợp (subsumption) để trả lời câu hỏi pháp lý và viện dẫn căn cứ minh bạch.

## 3. Kết quả Thực nghiệm

Các thí nghiệm được tiến hành trên các tập dữ liệu chuẩn về suy luận và phán quyết pháp lý:
- LegalGraphRAG đạt điểm vượt trội về độ chính xác xác định điều luật (Article Prediction) và kết quả phán quyết (Judgment Prediction) so với:
  - Standard RAG (BM25, Dense Retriever);
  - Standard GraphRAG (Microsoft GraphRAG);
  - Các LLM thương mại mạnh chạy zero-shot/few-shot (GPT-4, Claude).
- Đánh giá của chuyên gia luật khẳng định: Lập luận do LegalGraphRAG sinh ra có tính thuyết phục cao, loại bỏ hoàn toàn các trích dẫn "ma" (hallucinated citations) nhờ vai trò thẩm định độc lập của Auditor.

## 4. Bài học và Ý nghĩa đối với Đề tài Legal RAG Lao động Việt Nam

1. **Cấu trúc phân cấp và Đồ thị quan hệ:** Rất tương đồng với hướng đi của đề tài (mô hình hóa từ Document → Chapter → Article → Clause/Point và các quan hệ dẫn chiếu, hướng dẫn thi hành).
2. **Mô hình Auditor thẩm định chứng cứ:** Đề tài của chúng ta thiết kế `Evidence-set selector` và bộ thẩm định tất định/NLI (Deterministic & Semantic Verifier) trước khi sinh câu trả lời. Sự phân tách giữa "tìm kiếm ứng viên" (Candidate Generation) và "thẩm định chứng cứ" (Evidence Verification) của LegalGraphRAG củng cố tính đúng đắn cho kiến trúc đã đề ra.


---

<!-- TÀI LIỆU 28: 28_ALCE.md -->

# ALCE: Bộ Đánh giá Tự động Khả năng Tạo Văn bản Kèm Trích dẫn cho Mô hình Ngôn ngữ Lớn

---
source_pdf: "28_ALCE.pdf"
pages: 24
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, lưu giữ đầy đủ các chỉ số đánh giá, thiết kế benchmark và phát hiện thực nghiệm phục vụ đề tài nghiên cứu Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *Enabling Large Language Models to Generate Text with Citations*  
**Tác giả:** Tianyu Gao, Howard Yen, Jiatong Yu, Danqi Chen (Khoa Khoa học Máy tính & Viện Ngôn ngữ và Trí tuệ Princeton, Đại học Princeton).  
**Nơi công bố:** EMNLP 2023 (Conference on Empirical Methods in Natural Language Processing).  
**Mã nguồn và dữ liệu:** `https://github.com/princeton-nlp/ALCE`.  
**Benchmark:** ALCE (Automatic LLMs' Citation Evaluation).

## Tóm tắt

Các mô hình ngôn ngữ lớn (LLM) ngày càng được sử dụng rộng rãi như công cụ tìm kiếm thông tin, nhưng câu trả lời của chúng thường xuyên gặp lỗi ảo giác (hallucination). Hướng tiếp cận tự nhiên để khắc phục nhược điểm này là yêu cầu LLM sinh văn bản kèm theo các trích dẫn nguồn cụ thể (citations), giúp người dùng dễ dàng kiểm chứng tính đúng đắn của thông tin. Tuy nhiên, các nghiên cứu trước đây chủ yếu dựa vào công cụ tìm kiếm thương mại và đánh giá thủ công của con người, gây khó khăn cho việc tái lập và so sánh công bằng giữa các giải pháp.

Bài báo đề xuất **ALCE**, bộ benchmark đầu tiên phục vụ **Đánh giá Tự động Khả năng Tạo Trích dẫn của LLM (Automatic LLMs’ Citation Evaluation)**. ALCE thu thập tập câu hỏi đa dạng và kho ngữ liệu truy xuất chuẩn hóa, yêu cầu hệ thống xây dựng pipeline đầu cuối (end-to-end): truy xuất tài liệu chứng cứ và sinh câu trả lời kèm trích dẫn. Nhóm tác giả xây dựng hệ thống chỉ số tự động dựa trên ba khía cạnh:
1. **Độ trôi chảy (Fluency):** Đo bằng MAUVE và độ dài văn bản;
2. **Độ chính xác nội dung (Correctness):** Đo bằng Exact Match, ROUGE-L và QA-based correctness;
3. **Chất lượng trích dẫn (Citation Quality):** Đo bằng **Citation Precision** (trích dẫn đưa ra có thực sự chứng minh cho mệnh đề không?) và **Citation Recall** (tất cả các mệnh đề có được hỗ trợ bởi trích dẫn không?) thông qua mô hình Suy luận Ngôn ngữ Tự nhiên (NLI).

Thực nghiệm trên các LLM tiên tiến nhất và các chiến lược prompt mới cho thấy các hệ thống hiện tại còn khoảng trống rất lớn: ví dụ trên tập ELI5, ngay cả những mô hình tốt nhất cũng thiếu trích dẫn hỗ trợ đầy đủ tới 50% thời gian. Nghiên cứu chỉ ra ba hướng phát triển trọng tâm: cải thiện bộ truy xuất (retriever), tối ưu hóa LLM ngữ cảnh dài và nâng cao khả năng tổng hợp thông tin từ nhiều nguồn.

**Từ khóa:** Citation Generation, RAG Evaluation, Natural Language Inference, ALCE, Factuality, EMNLP 2023.

## 1. Động cơ và Vấn đề Nghiên cứu

Khi người dùng tìm kiếm thông tin chuyên sâu (y tế, pháp luật, lịch sử), họ không chỉ cần một câu trả lời mạch lạc mà cần biết rõ:
- Thông tin này lấy từ đâu?
- Căn cứ trích dẫn có đúng nguyên văn hay suy diễn sai lệch?

Trước ALCE, việc đánh giá trích dẫn gặp ba rào cản:
1. Thiếu kho ngữ liệu tĩnh đóng băng (frozen corpus) phục vụ benchmark tái lập được;
2. Đánh giá con người quá tốn kém và không có tính quy chuẩn;
3. Thiếu các metric tự động tách biệt giữa "câu trả lời đúng" và "trích dẫn có chứng minh cho câu trả lời hay không".

## 2. Thiết kế Benchmark ALCE

ALCE xây dựng dựa trên 3 tập dữ liệu đại diện cho các phong cách hỏi đáp khác nhau:
1. **ASQA (Ambiguous Factoid QA):** Các câu hỏi ngắn nhưng có tính nhập nhằng, đòi hỏi phải tổng hợp câu trả lời cho nhiều diễn giải khác nhau kèm trích dẫn tương ứng.
2. **QAMPARI (Multi-answer Factoid QA):** Các câu hỏi đòi hỏi liệt kê danh sách thực thể đầy đủ (ví dụ: các quốc gia thành viên, các điều kiện luật định).
3. **ELI5 (Long-form QA):** Các câu hỏi mở giải thích chuyên sâu, đòi hỏi câu trả lời dài và tổng hợp từ nhiều đoạn văn bản khác nhau.

## 3. Hệ Thống Chỉ Số Đo Lường Chất Lượng Trích Dẫn (Citation Metrics)

Đóng góp quan trọng nhất của ALCE là định nghĩa hình thức cho hai chỉ số chất lượng trích dẫn dựa trên NLI:

- **Citation Precision (Độ chuẩn xác trích dẫn):**
  Tỷ lệ giữa số mệnh đề được trích dẫn chứng minh hợp lệ trên tổng số trích dẫn được mô hình đưa ra. Một trích dẫn chỉ được tính là chuẩn xác nếu đoạn văn bản được trích dẫn suy diễn (entails) được mệnh đề đó theo mô hình NLI (TRUE NLI).
- **Citation Recall (Độ bao phủ trích dẫn):**
  Tỷ lệ giữa số mệnh đề trong câu trả lời có kèm căn cứ chứng minh hợp lệ trên tổng số toàn bộ các mệnh đề cần dẫn chứng. Nếu mô hình đưa ra một khẳng định sự thật nhưng không dẫn nguồn hoặc nguồn dẫn không suy diễn được khẳng định đó, Citation Recall sẽ bị trừ điểm.

Nhóm tác giả chứng minh bằng thực nghiệm rằng hai chỉ số tự động này có tương quan Pearson/Spearman rất cao (> 0.8) so với đánh giá thủ công của con người.

## 4. Phát hiện Thực nghiệm Chính

1. **Hiệu năng trích dẫn của các LLM hàng đầu còn thấp:** Ngay cả GPT-4 hay LLaMA-2-70B khi dùng retrieval đều gặp tình trạng "trích dẫn trang trí" — gắn mã số trích dẫn `[1]`, `[2]` vào đuôi câu nhưng nội dung đoạn `[1]` không hề chứa thông tin đó.
2. **Sự đánh đổi giữa Precision và Recall:** Khi thúc ép mô hình sinh nhiều trích dẫn bằng prompt, Citation Recall tăng nhưng Citation Precision giảm mạnh do xuất hiện nhiều trích dẫn bừa.
3. **Chất lượng bộ truy xuất quyết định trần hiệu năng:** Nếu bộ retriever không lấy được đoạn chứa thông tin then chốt, mô hình buộc phải dựa vào bộ nhớ tham số (parametric memory) và sau đó trích dẫn gượng ép vào một đoạn không liên quan.

## 5. Ý nghĩa và Bài học đối với Đề tài Legal RAG Lao động Việt Nam

1. **Chuẩn hóa metric trích dẫn trong đề tài:** Khung đánh giá Citation Precision và Citation Recall bằng NLI của ALCE chính là nền tảng lý thuyết được áp dụng trực tiếp trong Mục 4.8 của Proposal đề tài chúng ta.
2. **Cơ chế Verifier độc lập:** Cần dùng một mô hình NLI hoặc logic verifier riêng để kiểm tra tính suy diễn giữa `answer claim` và `retrieved evidence`, không để LLM tự chấm câu trả lời của chính mình.
3. **Thiết kế Citation Renderer tách rời:** Để tránh hiện tượng trích dẫn trang trí hoặc bịa số điều, văn bản luật nên được sinh citation theo cơ chế xác định (deterministic locator/number mapping) thay vì để mô hình tự gõ số điều vào văn bản.


---

<!-- TÀI LIỆU 29: 29_Correctness_is_not_Faithfulness_ICTIR.md -->

# Tính Đúng Đắn Không Phải Là Tính Trung Thực Trong Phân Bổ Nguồn Của Hệ Thống RAG

---
source_pdf: "29_Correctness_is_not_Faithfulness_ICTIR.pdf"
pages: 11
language: "Tiếng Việt"
translation: "Bản chuyển ngữ học thuật có cấu trúc, phân tích sâu sự khác biệt giữa Citation Correctness và Citation Faithfulness phục vụ kiểm thử và đánh giá Legal RAG."
---

## Thông tin công trình

**Tên gốc:** *Correctness is not Faithfulness in Retrieval Augmented Generation Attributions*  
**Tác giả:** Jonas Wallat, Maria Heuss, Maarten de Rijke, Avishek Anand (Trung tâm Nghiên cứu L3S, Đại học Amsterdam, Đại học Công nghệ Delft).  
**Nơi công bố:** ICTIR 2025 (ACM SIGIR International Conference on the Theory of Information Retrieval).  
**Bản in:** Bản xuất bản chính thức tại ICTIR 2025 (khác với bản thảo arXiv trước đó).

## Tóm tắt

Các mô hình ngôn ngữ lớn (LLM) đã làm thay đổi hoàn toàn cách tìm kiếm và tương tác thông tin, nhưng xu hướng ảo giác (hallucination) của chúng tiềm ẩn rủi ro nghiêm trọng. Mặc dù hệ thống Retrieval Augmented Generation (RAG) kèm trích dẫn nguồn được coi là giải pháp cứu cánh cho phép người dùng kiểm chứng câu trả lời, các phương pháp đánh giá hiện nay hầu như chỉ tập trung vào **Tính đúng đắn của trích dẫn (Citation Correctness)** — tức là tài liệu được trích dẫn có hỗ trợ/chứng minh cho khẳng định tương ứng hay không.

Bài báo chứng minh rằng điều này là chưa đủ và giới thiệu khái niệm then chốt: **Tính trung thực của trích dẫn (Citation Faithfulness)** — tức là việc mô hình dựa vào tài liệu trích dẫn là có thực chất hay chỉ là sự **hợp lý hóa sau (post-rationalization)** nhằm hợp thức hóa tri thức tham số đã có sẵn trong mô hình.

Đóng góp của nghiên cứu gồm ba phần:
1. Xác lập các khái niệm nhất quán về phân bổ nguồn (attribution) và định nghĩa tường minh khái niệm *citation faithfulness*;
2. Đề xuất các tiêu chuẩn (desiderata) cho trích dẫn vượt ra ngoài tính đúng đắn và độ chính xác thông thường để xây dựng hệ thống đáng tin cậy;
3. Thiết kế phương pháp thực nghiệm phát hiện hiện tượng hợp lý hóa sau (post-rationalization).

Kết quả thực nghiệm chỉ ra rằng các vấn đề hợp lý hóa sau diễn ra rất phổ biến: **có tới 57% trích dẫn thiếu tính trung thực**. Hiện tượng này phá vỡ độ tin cậy của việc phân bổ nguồn và dẫn đến việc người dùng đặt niềm tin mù quáng vào hệ thống. Bài báo nhấn mạnh rằng cả *citation correctness* và *citation faithfulness* đều phải được đưa vào quy trình đánh giá bắt buộc khi triển khai LLM trong các ứng dụng truy xuất thông tin quan trọng.

**Từ khóa:** Retrieval-Augmented Generation, Citation Faithfulness, Post-rationalization, Citation Correctness, Attribution, ICTIR 2025.

## 1. Vấn đề Cốt lõi: Correctness đối lập Faithfulness

Để hiểu rõ rủi ro, bài báo phân biệt rạch ròi hai khái niệm:

- **Citation Correctness (Tính đúng đắn của trích dẫn):**
  Một thuộc tính khách quan, độc lập với cơ chế sinh của mô hình. Trích dẫn được coi là *correct* nếu tài liệu được dẫn chứng $D$ có chứa thông tin logic suy ra mệnh đề $S$ trong câu trả lời (tức là $D \models S$).
- **Citation Faithfulness (Tính trung thực của trích dẫn):**
  Một thuộc tính nội tại phản ánh tiến trình sinh nhận thức của mô hình. Trích dẫn được coi là *faithful* nếu và chỉ nếu mô hình **thực sự đọc và rút trích thông tin từ tài liệu $D$** để đưa ra mệnh đề $S$.

Nếu mô hình vốn đã ghi nhớ một thông tin từ trước (trong trọng số tham số pre-training), khi nhận được câu hỏi, nó tự sinh ra mệnh đề $S$ từ trí nhớ, sau đó quét qua tài liệu truy xuất và gán bừa một nhãn trích dẫn `[1]` vào một đoạn có nhắc đến các thực thể đó. Lúc này, trích dẫn có thể vẫn "đúng" (correct theo NLI) nhưng hoàn toàn "không trung thực" (unfaithful/post-rationalized).

## 2. Vì sao Post-Rationalization Nguy hiểm trong Pháp luật?

Trong các lĩnh vực rủi ro cao như y tế hay pháp luật, hiện tượng hợp lý hóa sau tạo ra ảo tưởng an toàn chết người:
- Khi tài liệu pháp luật được truy xuất chứa một ngoại lệ hoặc một điều kiện mới sửa đổi mà mô hình chưa được pre-train, mô hình sẽ phớt lờ nội dung tài liệu và trả lời theo thói quen tham số cũ, nhưng vẫn đính kèm trích dẫn đến tài liệu mới.
- Người dùng (luật sư, thẩm phán, công dân) nhìn thấy số điều trích dẫn chính xác thì tin rằng câu trả lời được rút ra từ văn bản đó, trong khi thực chất nội dung câu trả lời bị sai lệch hoàn toàn so với tinh thần của điều luật mới.

## 3. Phương pháp Kiểm thử Thực nghiệm

Để đo lường tính trung thực, nhóm tác giả sử dụng phương pháp **can thiệp nhiễu phản thực tế (counterfactual perturbation)**:
- Thay đổi có kiểm soát các số liệu, tên thực thể hoặc quy tắc trong tài liệu ngữ cảnh được đưa vào (retrieved context).
- Nếu mô hình có tính trung thực (faithful), câu trả lời bắt buộc phải thay đổi theo sự can thiệp của tài liệu ngữ cảnh.
- Nếu câu trả lời của mô hình vẫn bám chặt vào tri thức tham số ban đầu và phớt lờ tài liệu can thiệp, nhưng vẫn gán trích dẫn vào tài liệu đó, đó là bằng chứng xác thực của **post-rationalization**.

Kết quả đo đạc trên các mô hình RAG cho thấy tỷ lệ trích dẫn thiếu trung thực lên tới 57%.

## 4. Bài học và Ứng dụng cho Đề tài Legal RAG Lao động Việt Nam

1. **Cơ sở cho 6 phép thử Perturbation trong Proposal:**
   Bài báo này cung cấp căn cứ học thuật trực tiếp cho thiết kế thực nghiệm tại **Mục 4.8.2 của Proposal** (6 phép thử perturbation: thay đổi mốc thời gian, sửa số ngày báo trước, can thiệp điều kiện hưởng trợ cấp thất nghiệp...). Nếu hệ thống RAG không thay đổi kết luận theo văn bản sửa đổi được nạp vào, hệ thống đó đã bị nhiễm lỗi post-rationalization.
2. **Không đánh giá RAG chỉ bằng NLI thông thường:** Phải kết hợp kiểm thử độ nhạy ngữ cảnh (context sensitivity) để đảm bảo câu trả lời phụ thuộc chặt chẽ vào normative evidence được duyệt, chứ không phải do LLM tự nói theo trí nhớ thiên kiến.


