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
