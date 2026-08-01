# RESEARCH PROPOSAL

## TIỂU LUẬN CHUYÊN NGÀNH

# NGHIÊN CỨU VÀ XÂY DỰNG HỆ THỐNG HỎI ĐÁP PHÁP LUẬT LAO ĐỘNG VIỆT NAM DỰA TRÊN RAG NHẬN BIẾT CẤU TRÚC, LIÊN VĂN BẢN VÀ HIỆU LỰC THỜI GIAN

*Research and Development of a Vietnamese Labor-Law Question Answering System using Structure-, Cross-Document-, and Temporality-Aware Retrieval-Augmented Generation*

> Sinh viên thực hiện 1: TRẦN PHÚC TOÀN — Mã số sinh viên: 23110344
>
> Sinh viên thực hiện 2: PHAN ĐÌNH SÁNG — Mã số sinh viên: 23110303
>
> Chuyên ngành: Trí tuệ nhân tạo
>
> Giảng viên hướng dẫn: ThS. Đoàn Minh Trí

TP. Hồ Chí Minh, 2026

---



# 1. GIỚI THIỆU ĐỀ TÀI



## 1.1. Bối cảnh nghiên cứu

Retrieval-Augmented Generation (RAG) kết hợp mô hình ngôn ngữ sinh với một kho tri thức ngoài mô hình. Thay vì chỉ dựa vào thông tin đã được mã hóa trong tham số, hệ thống truy xuất các tài liệu liên quan và sử dụng chúng làm bằng chứng trước khi tạo câu trả lời. Cách tiếp cận này phù hợp với những miền tri thức yêu cầu khả năng cập nhật, dẫn nguồn và kiểm chứng như pháp luật [1].

Tuy nhiên, văn bản pháp luật không phải là một tập hợp các đoạn văn độc lập. Mỗi văn bản được tổ chức theo cấu trúc phân cấp như Phần, Chương, Mục, Điều, Khoản và Điểm. Một quy định có thể dẫn chiếu đến quy định khác, được hướng dẫn bởi văn bản dưới luật, hoặc bị sửa đổi, thay thế và bãi bỏ theo từng thời điểm. Vì vậy, hai đoạn văn có nội dung gần giống nhau về mặt ngữ nghĩa vẫn có thể khác nhau về phạm vi áp dụng, vị trí pháp lý hoặc hiệu lực thời gian.

Đặc điểm này tạo ra ba loại sai lệch quan trọng đối với RAG pháp luật. Thứ nhất, hệ thống có thể tìm đúng chủ đề nhưng sai đơn vị quy phạm, chẳng hạn trả về toàn bộ Điều trong khi câu hỏi chỉ được điều chỉnh bởi một Khoản cụ thể. Thứ hai, hệ thống có thể bỏ sót bằng chứng nằm trong văn bản được dẫn chiếu hoặc văn bản hướng dẫn. Thứ ba, hệ thống có thể truy xuất một phiên bản đã hết hiệu lực hoặc chưa có hiệu lực tại thời điểm được hỏi. Khi những bằng chứng sai hoặc thiếu này được đưa vào mô hình sinh, câu trả lời vẫn có thể trôi chảy nhưng không đúng căn cứ pháp lý.

Pháp luật lao động Việt Nam là miền nghiên cứu phù hợp để khảo sát đồng thời các vấn đề trên. Miền này bao gồm các quy định về quan hệ lao động, việc làm và bảo hiểm thất nghiệp, bảo hiểm xã hội, an toàn, vệ sinh lao động, công đoàn cùng hệ thống văn bản quy định chi tiết và hướng dẫn thi hành. Các thế hệ luật cũ và mới cùng tồn tại trong dữ liệu lịch sử; nhiều quy định có quan hệ sửa đổi, thay thế, dẫn chiếu hoặc chuyển tiếp. Chẳng hạn, Bộ luật Lao động số 45/2019/QH14 có hiệu lực từ ngày 01/01/2021 [8], Luật Việc làm số 74/2025/QH15 có hiệu lực từ ngày 01/01/2026 [9], và Luật Bảo hiểm xã hội số 41/2024/QH15 có hiệu lực từ ngày 01/07/2025 [10]. Các mốc thay đổi này tạo điều kiện xây dựng những câu hỏi yêu cầu lựa chọn đúng quy phạm tại một thời điểm xác định.

Nền dữ liệu chính thức của nghiên cứu được tổ chức theo ba nguồn bổ sung cho nhau. Cơ sở dữ liệu quốc gia về văn bản pháp luật (VBPL) cung cấp toàn văn, metadata hiệu lực và quan hệ giữa các văn bản; Công báo điện tử cung cấp provenance phát hành và bản PDF/DOC chính thức; Bộ Pháp điển Việt Nam cung cấp cấu trúc chủ đề–đề mục và cơ sở đối chiếu các quy phạm đã được pháp điển hóa. Trong đó, Bộ Pháp điển tập hợp và sắp xếp các quy phạm pháp luật trung ương đang còn hiệu lực theo 45 chủ đề và 271 đề mục [11]. Ba nguồn không được xem là ba bản sao ngang hàng: VBPL là nguồn corpus làm việc, Công báo là lớp chứng cứ phát hành, còn Bộ Pháp điển là lớp cấu trúc và kiểm tra trạng thái hiện hành.

## 1.2. Vấn đề nghiên cứu

Các hệ thống truy xuất văn bản thông thường chủ yếu xếp hạng tài liệu dựa trên mức độ tương đồng từ vựng hoặc ngữ nghĩa. BM25 có ưu thế đối với thuật ngữ, số hiệu và cụm từ pháp lý chính xác [2], trong khi dense retrieval có khả năng nhận diện những cách diễn đạt gần nghĩa [3]. Reciprocal Rank Fusion có thể kết hợp hai nguồn xếp hạng này mà không yêu cầu chuẩn hóa trực tiếp thang điểm [4]. Tuy nhiên, các phương pháp trên không tự động bảo đảm rằng bằng chứng được truy xuất đúng cấp Điều/Khoản/Điểm, đầy đủ quan hệ liên văn bản và có hiệu lực tại thời điểm truy vấn.

Các tài nguyên hỏi–đáp pháp luật tiếng Việt gần đây cho thấy nền tảng dữ liệu và mô hình đã đủ để phát triển nghiên cứu chuyên sâu hơn. VLQA cung cấp 3.129 bộ ba câu hỏi–điều luật–câu trả lời trên corpus 59.636 điều luật và sử dụng Điều làm đơn vị truy xuất [5]. Dữ liệu này là nền tham chiếu quan trọng cho Vietnamese Legal QA, nhưng trọng tâm của VLQA là căn cứ pháp luật hiện hành, chưa trực tiếp giải quyết bài toán truy xuất lịch sử theo phiên bản quy phạm. Các nghiên cứu quốc tế về legal Graph RAG và temporal filtering cũng cho thấy cấu trúc, provenance và thời gian cần được mô hình hóa như thành phần của quá trình truy xuất thay vì chỉ được bổ sung vào prompt ở bước sinh [6], [7].

Khoảng trống mà đề tài hướng tới là một thiết lập nghiên cứu thống nhất cho pháp luật lao động Việt Nam, trong đó:

- đơn vị tri thức được biểu diễn ở cấp Điều/Khoản/Điểm và phân biệt giữa định danh quy phạm với từng phiên bản nội dung;
- các phiên bản được gắn khoảng hiệu lực và provenance từ văn bản gốc, văn bản sửa đổi, thay thế, bãi bỏ hoặc hợp nhất;
- quan hệ dẫn chiếu và hướng dẫn được dùng để mở rộng bằng chứng qua nhiều điều hoặc nhiều văn bản;
- retriever được thích nghi cho miền pháp luật lao động bằng contrastive learning với truy vấn tổng hợp và hard negatives;
- kết quả được đánh giá không chỉ theo relevance mà còn theo độ đúng phiên bản, độ đầy đủ bằng chứng, hallucination và citation faithfulness.

Do đó, trọng tâm của đề tài không chỉ là xây dựng một giao diện hỏi–đáp. Vấn đề khoa học chính là xác định liệu biểu diễn cấu trúc–liên văn bản–thời gian và retriever được thích nghi miền có giúp hệ thống truy xuất đúng quy phạm, đúng phiên bản và tạo câu trả lời có căn cứ tốt hơn hay không.

## 1.3. Lý do lựa chọn đề tài

Thứ nhất, pháp luật lao động có ý nghĩa thực tiễn cao và liên quan trực tiếp đến quyền, nghĩa vụ của người lao động, người sử dụng lao động và cơ quan quản lý. Một câu trả lời thiếu căn cứ hoặc sử dụng văn bản sai thời điểm có thể làm người dùng hiểu sai quyền lợi và trách nhiệm của mình. Vì vậy, khả năng hiển thị căn cứ, thời điểm áp dụng và provenance của bằng chứng là yêu cầu quan trọng hơn độ trôi chảy đơn thuần của câu trả lời.

Thứ hai, phạm vi pháp luật lao động đủ rộng để nghiên cứu truy xuất liên văn bản nhưng vẫn có thể tổ chức thành các nhóm quy định có quan hệ rõ ràng. Câu hỏi thực tế có thể đồng thời liên quan đến Bộ luật Lao động, pháp luật việc làm, bảo hiểm xã hội, công đoàn hoặc an toàn, vệ sinh lao động. Điều này tạo ra các trường hợp kiểm thử phù hợp cho multi-evidence retrieval và graph expansion.

Thứ ba, sự thay đổi của hệ thống pháp luật qua nhiều giai đoạn cho phép xây dựng benchmark point-in-time. Cùng một vấn đề pháp lý nhưng tại hai thời điểm khác nhau có thể yêu cầu hai phiên bản quy phạm hoặc hai chuỗi căn cứ khác nhau. Các cặp câu hỏi tương phản theo thời gian như vậy giúp đo trực tiếp khả năng nhận biết hiệu lực của hệ thống.

Thứ tư, đề tài có khả năng tạo ra đồng thời đóng góp về dữ liệu, phương pháp và đánh giá. Corpus phiên bản hóa là nền tảng cho thí nghiệm; retrieval nhận biết cấu trúc và thời gian là thành phần phương pháp; còn benchmark có gold provision versions cho phép kiểm chứng kết quả một cách tái lập.

## 1.4. Định hướng nghiên cứu

Nghiên cứu được tổ chức quanh bốn thành phần liên kết với nhau:

1. Xây dựng và mô hình hóa corpus pháp luật lao động Việt Nam có cấu trúc, quan hệ liên văn bản, provenance và phiên bản theo thời gian.
2. Nghiên cứu retrieval kết hợp sparse retrieval, dense retrieval, graph expansion, temporal eligibility và reranking.
3. Fine-tune một embedding model/bi-encoder retriever bằng contrastive learning, sử dụng truy vấn tổng hợp cùng semantic, structural và temporal hard negatives.
4. Xây dựng benchmark hỏi–đáp có yếu tố thời gian và liên văn bản để đánh giá retrieval, answer correctness, hallucination và citation faithfulness.

Logic so sánh thực nghiệm được xác lập theo ba mức. Mức thứ nhất là một **baseline RAG phẳng**, không sử dụng cấu trúc, graph hoặc hiệu lực thời gian. Mức thứ hai là một **biến thể đối chứng nhận biết cấu trúc–liên văn bản–thời gian nhưng chưa fine-tune retriever**, dùng để làm rõ đóng góp của corpus và cơ chế retrieval. Mức thứ ba là **phương pháp chính hoàn chỉnh**, bổ sung retriever được fine-tune bằng hard negatives và reranking để đạt chất lượng tốt nhất. Kiến trúc và quy trình huấn luyện chi tiết của phương pháp chính sẽ được xác lập sau bước pilot corpus và được trình bày trong phần phương pháp nghiên cứu.

## 1.5. Phạm vi nghiên cứu

Về nội dung pháp luật, đề tài tập trung vào các quy phạm điều chỉnh trực tiếp quan hệ lao động và những chế định gắn chặt với người lao động, người sử dụng lao động, gồm: lao động; việc làm và bảo hiểm thất nghiệp; bảo hiểm xã hội; an toàn, vệ sinh lao động; công đoàn; người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng; cùng các quy định về học nghề, tập nghề và giáo dục nghề nghiệp có liên quan trực tiếp đến quan hệ lao động hoặc việc làm. Phạm vi corpus bao gồm văn bản gốc và các văn bản sửa đổi, bổ sung, thay thế, bãi bỏ, đính chính, hợp nhất, quy định chi tiết và hướng dẫn thi hành cần thiết để xác lập đầy đủ nội dung và lịch sử hiệu lực của các quy phạm trên.

Về loại văn bản và thẩm quyền, corpus cốt lõi giới hạn ở văn bản quy phạm pháp luật do cơ quan trung ương ban hành và có phạm vi áp dụng toàn quốc. Văn bản địa phương, án lệ, bản án, quyết định giải quyết vụ việc cá biệt, hợp đồng lao động và tài liệu tư vấn không thuộc corpus cốt lõi. Khi một quy phạm lao động dẫn chiếu sang miền pháp luật khác, quy phạm đích và quan hệ dẫn chiếu vẫn được lưu như một nút biên của graph; toàn văn văn bản ngoài miền chỉ được đưa vào retrieval index nếu cần thiết để trả lời câu hỏi hoặc hoàn chỉnh chuỗi căn cứ.

Về thời gian, giai đoạn đánh giá chính được xác định từ ngày 01/01/2013 đến ngày chốt snapshot corpus. Mốc này bao quát các thế hệ pháp luật quan trọng đối với bài toán, gồm Bộ luật Lao động năm 2012 và năm 2019, Luật Việc làm năm 2013 và năm 2025, Luật Bảo hiểm xã hội năm 2014 và năm 2024, cùng các văn bản hướng dẫn tương ứng. Những văn bản có hiệu lực trước ngày 01/01/2013 vẫn được thu thập khi chúng là tiền nhiệm trong chuỗi sửa đổi–thay thế, còn hiệu lực trong một phần giai đoạn nghiên cứu hoặc cần thiết để giải thích điều khoản chuyển tiếp. Văn bản đã ban hành trước ngày chốt snapshot nhưng chưa có hiệu lực vẫn được lưu để biểu diễn trạng thái tương lai và tạo temporal hard negatives. Mỗi snapshot và mỗi provision version được gắn ngày chốt dữ liệu, các khoảng hiệu lực, trạng thái biên thời gian và nguồn kiểm chứng.

Về nguồn dữ liệu, VBPL là nguồn thu thập chính cho toàn văn máy đọc, metadata và quan hệ ứng viên; Công báo điện tử được dùng để kiểm chứng publication trail và lưu bản phát hành chính thức; Bộ Pháp điển được dùng để đối chiếu cấu trúc và trạng thái quy phạm ở những đề mục có dữ liệu đầy đủ, đã được cập nhật. Không nguồn nào trong ba nguồn được mặc định là ground truth cho mọi trường dữ liệu. Hiệu lực và quan hệ pháp lý chỉ được xác lập sau khi đối soát điều khoản hiệu lực, văn bản sửa đổi và bằng chứng nguồn. Các dataset công khai như DRiLL, VLQA, ALQAC hoặc các corpus tổng hợp có thể được dùng làm dữ liệu seed, baseline hoặc external evaluation, nhưng không được dùng thay nguồn chính thức để kết luận hiệu lực pháp lý.

Về bài toán và sản phẩm, nghiên cứu giới hạn ở xây dựng corpus phiên bản hóa, retrieval ở cấp Điều/Khoản/Điểm, lựa chọn đúng phiên bản, mở rộng bằng chứng liên văn bản, fine-tune embedding/retriever, reranking, sinh câu trả lời có trích dẫn và xây dựng benchmark tiếng Việt. Đề tài không nghiên cứu dự đoán phán quyết, tự động giải quyết tranh chấp, thẩm định hợp đồng hoàn chỉnh hoặc cung cấp tư vấn pháp lý thay cho chuyên gia. Prototype chỉ nhằm hỗ trợ tra cứu và kiểm chứng trong phạm vi corpus đã công bố.

Tóm lại, một mẫu dữ liệu hoặc câu hỏi chỉ thuộc phạm vi đánh giá chính khi thỏa mãn đồng thời ba điều kiện: liên quan trực tiếp đến ít nhất một chế định lao động đã xác định; có căn cứ trong corpus trung ương được phiên bản hóa; và có thể gán thời điểm pháp lý cùng gold evidence ở cấp quy phạm. Ranh giới này giữ benchmark đủ rộng để đánh giá retrieval liên văn bản và theo thời gian, đồng thời bảo đảm kết quả có thể kiểm chứng và tái lập.

## 1.6. Ý nghĩa dự kiến

Về khoa học, đề tài cung cấp một thiết lập thực nghiệm để phân tích riêng tác động của cấu trúc quy phạm, quan hệ liên văn bản, hiệu lực thời gian và domain adaptation đối với Vietnamese Legal Retrieval. Việc sử dụng cùng corpus, benchmark và generator giữa các phương pháp giúp hạn chế biến nhiễu và cho phép quy chênh lệch kết quả về đúng thành phần được nghiên cứu.

Về tài nguyên, đề tài hướng tới một corpus pháp luật lao động có thể truy vết từ provision version về nguồn chính thức, cùng benchmark có `legal_as_of`, case facts có tên, exact citations và gold evidence paths. Các tài nguyên này tạo nền tảng cho những nghiên cứu tiếp theo về temporal legal retrieval, legal entailment và citation verification.

Về ứng dụng, prototype dự kiến trả lời câu hỏi kèm căn cứ pháp lý, thời điểm áp dụng và trạng thái xử lý khi chưa đủ bằng chứng hoặc thiếu thông tin thời gian. Hệ thống là sản phẩm nghiên cứu hỗ trợ tra cứu, không thay thế ý kiến của chuyên gia pháp lý.

# 2. MÔ TẢ BÀI TOÁN



## 2.1. Phát biểu bài toán tổng quát

Cho một câu hỏi pháp luật lao động bằng tiếng Việt `q`, thời điểm pháp lý cần xem xét `t` (`legal_as_of`), tập dữ kiện vụ việc có tên `c` (`case_facts`), corpus pháp luật `D` và biểu diễn cấu trúc–liên văn bản–thời gian `G`, hệ thống cần truy xuất tập bằng chứng `E`, xác định đường provenance `P`, sinh câu trả lời `A` và trả về trạng thái xử lý `S`:

$$
F_{\theta}(q,t,c,D,G) \rightarrow (A,E,P,S)
$$

Trong đó:

- `D` chứa văn bản pháp luật gốc cùng metadata và source span;
- `G` chứa cấu trúc phân cấp, các provision identities, provision versions và quan hệ giữa chúng;
- `θ` là tham số của retriever/reranker, bao gồm retriever được fine-tune trong phương pháp chính;
- `E` là tập provision versions được chọn làm bằng chứng;
- `P` là đường liên kết từ câu trả lời đến bằng chứng và nguồn pháp lý;
- `S` là trạng thái như `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `NEED_TIME_CLARIFICATION` hoặc `NEED_CASE_FACT_CLARIFICATION`.

Một kết quả đúng phải đồng thời thỏa mãn bốn điều kiện:

1. **Relevant:** bằng chứng liên quan trực tiếp đến vấn đề được hỏi.
2. **Structurally appropriate:** bằng chứng được chọn ở cấp Điều/Khoản/Điểm phù hợp và giữ được ngữ cảnh phân cấp cần thiết.
3. **Relationally complete:** chuỗi bằng chứng bao gồm các quy phạm được dẫn chiếu hoặc văn bản hướng dẫn cần thiết.
4. **Temporally eligible:** phiên bản quy phạm có thể áp dụng tại `t`, đồng thời thỏa mãn điều kiện chuyển tiếp gắn với `c` nếu trường hợp pháp lý yêu cầu.

Với các trường hợp thông thường, hiệu lực của một provision version `v` có thể biểu diễn bằng khoảng nửa kín:

$$
Active(v,t)=1 \iff \mathrm{valid\_from}(v) \leq t < \mathrm{valid\_to}(v)
$$

`Active` chỉ được tính trên interval đã kiểm chứng và có `start_bound_state=KNOWN`. `valid_to` chỉ được xem là dương vô cùng khi `end_bound_state=OPEN_ENDED`; nếu một biên ở trạng thái `UNKNOWN` hoặc `CONFLICT`, hệ thống phải chuyển sang thẩm tra hoặc abstain thay vì tự suy diễn hiệu lực.

Tuy nhiên, `Active(v,t)` chưa đủ cho các quy định chuyển tiếp, hồi tố, tạm ngưng hiệu lực hoặc trường hợp phụ thuộc thời điểm phát sinh sự kiện. Vì vậy, đề tài sử dụng khái niệm tổng quát hơn:

$$
Eligible(v,t,c)=Active(v,t) \land TransitionSatisfied(v,t,c)
$$

Trong đó `TransitionSatisfied` được xác định bằng dữ liệu/rule đã được kiểm chứng cho từng nhóm trường hợp chuyển tiếp. `case_facts` có thể chứa nhiều mốc như ngày giao kết, chấm dứt hợp đồng, xảy ra tai nạn hoặc nộp hồ sơ; cách biểu diễn này tránh ép mọi tình huống vào một mốc sự kiện duy nhất.

## 2.2. Bài toán xây dựng corpus

Đầu vào của pha xây dựng corpus là các văn bản pháp luật chính thức thuộc phạm vi xác định tại Mục 1.5 cùng metadata, lịch sử và các văn bản có liên quan. Đầu ra là một snapshot corpus có provenance và các đối tượng chính sau:


| Đối tượng | Nội dung chính | Vai trò |
|---|---|---|
| `source_artifact` | File gốc, URL, thời điểm tải, checksum và locator | Chứng minh provenance |
| `document` | Định danh ổn định, số/ký hiệu, loại, cơ quan và các ngày riêng biệt | Nhận diện văn bản qua nhiều nguồn |
| `provision_identity` | Nhãn raw, loại node, thứ tự và đường cấu trúc | Biểu diễn vị trí pháp lý ổn định |
| `provision_version` | Nội dung trực tiếp, hash, artifact/source span và trạng thái kiểm chứng | Đơn vị nội dung có phiên bản |
| `effectivity_interval` | Khoảng hiệu lực và trạng thái của từng biên | Lọc version theo thời gian |
| `legislative_action` | Hành vi thêm, sửa, thay thế, bãi bỏ, tạm ngưng, khôi phục hoặc đính chính | Giải thích việc tạo/chấm dứt version |
| `relation` | Dẫn chiếu, quy định chi tiết, hướng dẫn, định nghĩa và hợp nhất | Biểu diễn liên kết không phải hành vi sửa đổi |


Candidate Action/relation có thể được phát hiện bằng metadata, rule/regex và mô hình hỗ trợ, nhưng đối tượng dùng trong gold benchmark phải có source span và được kiểm chứng. Các hành vi `AMEND`, `REPLACE`, `REPEAL` được mô hình hóa bằng `legislative_action`, không trộn với quan hệ dẫn chiếu.

Việc tách `provision_identity` khỏi `provision_version` là yêu cầu cốt lõi. Một Điều hoặc Khoản có thể giữ cùng vị trí pháp lý nhưng thay đổi nội dung qua nhiều lần sửa đổi. Nếu mỗi vị trí chỉ được lưu thành một đoạn văn duy nhất, hệ thống không thể trả lời nhất quán cho các câu hỏi tại các thời điểm khác nhau.

## 2.3. Bài toán truy xuất bằng chứng

Với đầu vào trực tuyến tối thiểu `(q,t)`, retriever phải xếp hạng các provision versions theo mức độ phù hợp. `case_facts` được bổ sung khi câu hỏi liên quan đến điều khoản chuyển tiếp hoặc nhiều mốc sự kiện. Quá trình truy xuất có thể sử dụng:

- sparse retrieval để nhận diện thuật ngữ và định danh pháp lý chính xác;
- dense retrieval để khớp các cách diễn đạt tương đương về ngữ nghĩa;
- fusion để kết hợp các ranked lists;
- structure-aware context để bảo toàn quan hệ Điều–Khoản–Điểm;
- graph expansion để lấy thêm quy phạm được dẫn chiếu hoặc hướng dẫn;
- temporal eligibility để loại cứng phiên bản không đủ điều kiện khỏi luồng bằng chứng quy phạm;
- reranking để lựa chọn tập bằng chứng cuối cùng.

Mục tiêu của retrieval không chỉ là tìm được một đoạn văn có nội dung gần câu hỏi, mà là thu hồi đầy đủ tập gold evidence đúng phiên bản. Đối với câu hỏi nhiều căn cứ, kết quả chỉ được xem là đầy đủ khi lấy được toàn bộ các provision versions cần thiết.

## 2.4. Bài toán fine-tune retriever

Retriever được fine-tune theo contrastive learning trên các cặp truy vấn–quy phạm. Với mỗi truy vấn huấn luyện, positive là provision version hỗ trợ trực tiếp câu hỏi; negatives là các quy phạm không hỗ trợ câu hỏi nhưng có mức độ tương đồng đủ cao để tạo tín hiệu phân biệt.

Đề tài quan tâm đặc biệt đến ba nhóm hard negatives:

- **Semantic hard negative:** quy phạm có nội dung gần nghĩa nhưng điều chỉnh vấn đề khác;
- **Structural hard negative:** Điều/Khoản/Điểm lân cận hoặc cùng văn bản nhưng sai phạm vi;
- **Temporal hard negative:** phiên bản khác của cùng provision identity, đã hết hiệu lực hoặc chưa có hiệu lực tại thời điểm truy vấn.

Truy vấn tổng hợp được sử dụng như dữ liệu huấn luyện bổ trợ và được quản lý tách biệt với benchmark gold. Hiệu quả của fine-tuning được xác định bằng so sánh retriever gốc với retriever đã huấn luyện trên cùng corpus và cùng test split.

## 2.5. Bài toán sinh câu trả lời và trích dẫn

Generator nhận câu hỏi cùng tập bằng chứng đã được retrieval lựa chọn. Câu trả lời phải được giới hạn bởi evidence, chỉ ra căn cứ ở cấp văn bản và Điều/Khoản/Điểm, đồng thời thể hiện thời điểm áp dụng khi cần thiết.


| Trường đầu ra   | Ý nghĩa                                                            |
| --------------- | ------------------------------------------------------------------ |
| `answer`        | Nội dung trả lời được tổng hợp từ evidence                         |
| `citations`     | Số hiệu văn bản, Điều/Khoản/Điểm và version tương ứng              |
| `evidence`      | Các provision versions hỗ trợ câu trả lời                          |
| `evidence_path` | Quan hệ liên kết giữa các bằng chứng                               |
| `legal_as_of`   | Thời điểm pháp lý được sử dụng                                     |
| `status`        | `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `NEED_TIME_CLARIFICATION` hoặc `NEED_CASE_FACT_CLARIFICATION` |


Nếu câu hỏi phụ thuộc thời gian nhưng không xác định được `legal_as_of`, hệ thống phải yêu cầu làm rõ thay vì tự chọn phiên bản. Nếu việc áp dụng điều khoản chuyển tiếp phụ thuộc một dữ kiện vụ việc còn thiếu, hệ thống trả `NEED_CASE_FACT_CLARIFICATION`. Nếu evidence không đủ để hỗ trợ mệnh đề chính, hệ thống phải abstain thay vì tạo câu trả lời không có căn cứ.

## 2.6. Ví dụ minh họa

Xét câu hỏi: “Một hồ sơ hưởng bảo hiểm thất nghiệp được nộp trước ngày 01/01/2026 nhưng chưa được giải quyết khi Luật Việc làm mới có hiệu lực thì áp dụng quy định nào?”

Câu hỏi này không thể được giải quyết chỉ bằng cách truy xuất văn bản đang có hiệu lực tại ngày hệ thống trả lời. Hệ thống phải xác định ít nhất:

1. thời điểm nộp hồ sơ (`case_facts.submission_date`);
2. thời điểm pháp lý cần xem xét (`legal_as_of`);
3. phiên bản Luật Việc làm tương ứng;
4. điều khoản hiệu lực và chuyển tiếp;
5. văn bản được dẫn chiếu hoặc hướng dẫn nếu cần.

Một retriever chỉ dựa trên semantic similarity có thể ưu tiên quy định mới vì nội dung gần câu hỏi và đang hiện hành. Retriever nhận biết thời gian phải giữ lại phiên bản và transition provision phù hợp với trạng thái của hồ sơ. Câu trả lời cuối cùng phải dẫn chính xác chuỗi căn cứ đã được sử dụng, thay vì chỉ nêu tên luật chung.

## 2.7. Thiết lập so sánh ở mức bài toán

Để kiểm chứng đóng góp theo từng tầng, nghiên cứu sử dụng ba hệ thống đại diện:


| Hệ thống | Thành phần được thay đổi | Thành phần được giữ cố định | Vai trò |
|---|---|---|---|
| **B0 — Flat hybrid RAG baseline** | Exact-reference + BM25 + dense retrieval `BAAI/bge-m3` chưa fine-tune + RRF trên đơn vị cấp Điều; không temporal eligibility, cấu trúc dưới Điều hoặc graph expansion | Cùng corpus nguồn, query, cross-encoder reranker, generator, candidate/context budget và protocol | Baseline đủ mạnh để tránh so sánh với một hệ thống lexical quá yếu |
| **C1 — Structure–graph–temporal comparator** | Dùng provision versions, temporal hard filter, context cấu trúc, typed graph expansion và evidence-set selection; dense retriever chưa fine-tune | Cùng fusion, reranker, generator và budget như B0/P1 | Cô lập đóng góp của biểu diễn dữ liệu và truy xuất nhận biết pháp lý |
| **P1 — Full proposed method** | Giữ nguyên C1, chỉ thay dense retriever bằng bi-encoder được fine-tune với semantic, structural, relational và temporal hard negatives | Cùng toàn bộ thành phần còn lại như C1 | Đo phần cải thiện do domain adaptation của retriever |


Ba hệ thống truy cập cùng nội dung trong snapshot đã khóa; B0 vẫn giữ liên kết nội bộ từ chunk đến version để chấm điểm nhưng không được dùng metadata thời gian hoặc graph khi truy xuất. Reranker và generator không được fine-tune riêng cho P1 trong thực nghiệm chính. Thiết kế này làm cho chênh lệch B0→C1 phản ánh corpus/retrieval nhận biết pháp lý, còn chênh lệch C1→P1 phản ánh fine-tuning retriever, thay vì gộp nhiều thay đổi vào một kết quả.

LoRA/full fine-tune là hai cách cài đặt candidate của **cùng P1**, được chọn bằng resource/dev gate tại Mục 4.6.5 trước sealed test; chúng không tạo mức so sánh thứ tư. B0 dùng exhaustive structure-blind windows để phủ hết Điều dài, vì vậy P1 không được hưởng lợi giả tạo từ việc baseline bị truncation.

# 3. DỮ LIỆU SỬ DỤNG



## 3.1. Nguyên tắc xây dựng dữ liệu

Dữ liệu của đề tài được xây dựng theo mô hình **tam giác nguồn chính thống**, nhưng ba nguồn đảm nhiệm ba chức năng khác nhau thay vì được coi là các bản sao tương đương:


| Nguồn                                               | Dữ liệu thực tế sử dụng                                                                                                                    | Vai trò trong đề tài                                                                                    | Giới hạn phải kiểm soát                                                                                                                                                                                                               |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Cơ sở dữ liệu quốc gia về pháp luật — VBPL** [12] | Toàn văn HTML/DOC/PDF; số, ký hiệu; loại và cơ quan ban hành; ngày ban hành, ngày hiệu lực; trạng thái hiệu lực; lịch sử; liên kết văn bản | Nguồn khám phá và thu thập corpus chính; tạo metadata ban đầu và candidate relations                    | Trường phân loại có thể trống hoặc ghi “Chưa phân loại”; `provisionTree` có thể rỗng; relation có thể trùng, thiếu source span hoặc có nhãn/hướng liên kết cần kiểm tra; trạng thái hiệu lực không được dùng trực tiếp làm gold label |
| **Công báo điện tử** [13]                           | Số Công báo, ngày đăng, trang Công báo, file PDF/DOC/DOCX và văn bản hợp nhất do cơ quan có thẩm quyền xác thực                            | Xác minh văn bản đã công bố, publication trail và nội dung bản phát hành; lưu evidence file có checksum | Sơ đồ quan hệ trên trang chi tiết có thể không đầy đủ; ngày hiển thị của văn bản hợp nhất không đồng nghĩa với ngày hiệu lực của quy phạm; URL file có thể thay đổi                                                                   |
| **Bộ Pháp điển điện tử** [14], [15]                 | Cây Chủ đề–Đề mục–Chương–Mục–Điều; mã pháp điển; ghi chú nguồn và chỉ dẫn sang quy phạm liên quan                                          | Đối chiếu cấu trúc, nhóm quy phạm theo đề mục và snapshot hiện hành ở phần đã được pháp điển hóa        | Một số đề mục có trang nhưng chưa có nội dung hoặc chưa phản ánh văn bản mới; vì vậy đây là nguồn đối chiếu, không phải tiêu chí duy nhất để khẳng định tính đầy đủ hay hiệu lực                                                      |


Mỗi lần đóng băng dữ liệu phải công bố `snapshot_cutoff`. Dữ liệu tải về được lưu theo ba lớp: **raw** (tệp nguồn bất biến), **normalized** (văn bản, quy phạm, phiên bản và quan hệ đã chuẩn hóa) và **derived** (retrieval chunks, index, embedding và mẫu huấn luyện). Benchmark gold được quản lý tách khỏi dữ liệu tổng hợp và dữ liệu dùng để huấn luyện.

## 3.2. Kết quả rà soát cấu trúc nguồn

Rà soát pilot đến ngày 01/08/2026 cho thấy một số giả định ban đầu cần được điều chỉnh trước khi thu thập toàn bộ dữ liệu.

### 3.2.1. VBPL

API/trang chi tiết VBPL có thể cung cấp các trường như `id`, `title`, `docNum`, `docType`, `issueDate`, `effFrom`, `effTo`, `effStatus`, nội dung văn bản, tệp đính kèm, lĩnh vực, ngành, lịch sử và các văn bản liên quan. Tuy nhiên, kiểm tra các luật trụ cột cho thấy:

- Bộ luật Lao động số 45/2019/QH14 và Luật Công đoàn số 50/2024/QH15 đang được gắn lĩnh vực “Chưa phân loại”; Luật Giáo dục nghề nghiệp số 124/2025/QH15 có thời điểm không có giá trị lĩnh vực/ngành trong API;
- Luật Việc làm mới được xếp dưới ngành “Nội vụ”, trong khi nhiều văn bản tiền nhiệm nằm dưới “Lao động - Thương binh và Xã hội”; các văn bản giáo dục nghề nghiệp mới nằm dưới Bộ Giáo dục và Đào tạo sau thay đổi chức năng quản lý [29];
- các luật trụ cột có `hasClauseRelation=true` nhưng `provisionTree=null`, nên không thể phụ thuộc vào cây Điều/Khoản/Điểm có sẵn;
- quan hệ tải từ VBPL có thể lặp, thiếu vị trí căn cứ hoặc có cách gán loại quan hệ cần đối chiếu với nội dung văn bản. Vì vậy, relation thu tự động chỉ mang trạng thái `CANDIDATE`;
- trạng thái hiệu lực có thể mâu thuẫn với nguồn khác. Trường hợp đáng chú ý là metadata VBPL của Luật Bảo hiểm xã hội số 41/2024/QH15 ghi hết hiệu lực toàn bộ từ ngày 01/01/2026 [18], trong khi Văn bản hợp nhất số 19/VBHN-VPQH ngày 12/02/2026 vẫn hợp nhất luật này với các luật sửa đổi [19]. Trường hợp như vậy phải được đánh dấu `CONFLICT` và thẩm tra điều khoản pháp lý, không tự động chọn một nguồn làm nhãn vàng.

Snapshot `th1nhng0/vietnamese-legal-documents` đã tải được dùng làm dữ liệu khởi tạo, hiện có 171.556 bản ghi metadata, 170.824 tệp HTML và 1.033.255 dòng quan hệ. Kiểm tra snapshot cho thấy có 17.706 định danh đích trong bảng quan hệ chưa có metadata tương ứng; định danh nguồn cũng không đồng nhất hoàn toàn về kiểu biểu diễn. Do đó, snapshot này giúp giảm chi phí khám phá nhưng không thay thế việc truy hồi và xác minh lại trên nguồn chính thức.

### 3.2.2. Công báo điện tử

Trang chi tiết Công báo cung cấp số Công báo, ngày đăng, metadata văn bản và file PDF/DOC/DOCX. Bản PDF Công báo được chọn làm bản chứng cứ phát hành ưu tiên; DOC/DOCX chỉ hỗ trợ trích xuất máy đọc và phải được so sánh với PDF. Với mỗi tệp, hệ thống lưu URL nguồn, thời điểm tải, loại nội dung, kích thước và SHA-256 để có thể kiểm tra thay đổi.

Ngày trên giao diện không được parse chỉ bằng vị trí tháng/ngày. Chẳng hạn, trang Công báo của Nghị định số 164/2025/NĐ-CP hiển thị ngày hiệu lực `07/01/2025`, sớm hơn ngày ban hành 29/06/2025, trong khi metadata Chính phủ và văn bản ký xác định ngày hiệu lực là 01/07/2025 [43]. Pipeline phải giữ `date_raw`, chuẩn hóa sang ISO sau khi xác định định dạng, kiểm tra bất biến thời gian và đối chiếu văn bản ký khi phát hiện ngày bất hợp lý.

Văn bản hợp nhất được dùng để hỗ trợ dựng nội dung dễ đọc và lần theo chú thích sửa đổi, nhưng không được coi là một văn bản quy phạm mới. `consolidation_date` hoặc ngày xác thực văn bản hợp nhất phải tách khỏi `effective_from`; các giá trị mặc định hoặc bất hợp lý, chẳng hạn ngày 01/01/1900, được lưu như lỗi nguồn chứ không đi vào temporal filter. Số văn bản hợp nhất cũng không đủ làm khóa duy nhất vì có thể lặp giữa năm hoặc cơ quan; khóa phải kèm cơ quan và ngày ban hành/xác thực.

### 3.2.3. Bộ Pháp điển điện tử

Bộ Pháp điển tổ chức dữ liệu theo Chủ đề, Đề mục, Phần, Chương, Mục, Tiểu mục và Điều; trong từng Điều có nội dung quy phạm, ghi chú nguồn và chỉ dẫn [14]. Gói dữ liệu điện tử được kiểm tra có các tệp cây JSON/JavaScript và HTML theo đề mục, đủ để trích cấu trúc và mã pháp điển mà không phải suy diễn chỉ từ giao diện [15].

Tuy nhiên, kiểm tra snapshot ZIP công bố ngày 30/06/2026 cho thấy 118 trong 320 tệp đề mục không có phần nội dung; con số tệp không thể được hiểu là số đề mục hoàn chỉnh đang sử dụng. Trong các đề mục liên quan trực tiếp đến nghiên cứu, Lao động, Việc làm, An toàn lao động và Người lao động Việt Nam đi làm việc ở nước ngoài có dữ liệu, nhưng các đề mục Bảo hiểm xã hội, Công đoàn và Giáo dục nghề nghiệp đang rỗng trong snapshot đã kiểm tra. Dữ liệu live của đề mục Việc làm vẫn còn phản ánh Luật số 38/2013/QH13 mà chưa thể hiện đầy đủ Luật số 74/2025/QH15 và Nghị định số 318/2025/NĐ-CP; đề mục Lao động cũng chưa phản ánh đầy đủ một số văn bản năm 2025. Vì vậy, Pháp điển chỉ được dùng làm nguồn đối chiếu tại thời điểm `retrieved_at`, sau khi kiểm tra đề mục có nội dung và mốc cập nhật.

## 3.3. Phạm vi văn bản pháp luật sẽ thu thập dự kiến

Danh mục không được xây dựng bằng một whitelist tên văn bản cố định. Corpus bắt đầu từ các **họ văn bản trụ cột**, sau đó mở rộng theo quan hệ sửa đổi, thay thế, bãi bỏ, tạm ngưng, đính chính, quy định chi tiết, hướng dẫn và dẫn chiếu cần thiết.


| Nhóm nội dung                                           | Thế hệ văn bản trụ cột                                                       | Văn bản dưới luật/nhánh dữ liệu tiêu biểu                                                                              | Lưu ý phạm vi                                                                                                                                                 |
| ------------------------------------------------------- | ---------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Quan hệ lao động                                        | Bộ luật Lao động số 10/2012/QH13; Bộ luật Lao động số 45/2019/QH14 [8], [16] | Nghị định số 145/2020/NĐ-CP, 135/2020/NĐ-CP, 219/2025/NĐ-CP, 293/2025/NĐ-CP và văn bản hướng dẫn trực tiếp             | Thu cả luật sửa đổi nằm ngoài nhãn “lao động” nếu chúng làm thay đổi một Điều/Khoản của Bộ luật Lao động                                                      |
| Việc làm và bảo hiểm thất nghiệp                        | Luật Việc làm số 38/2013/QH13; Luật Việc làm số 74/2025/QH15 [9], [17]       | Nghị định số 318/2025/NĐ-CP và các văn bản trực tiếp quy định đăng ký lao động, dịch vụ việc làm, bảo hiểm thất nghiệp | Phải giữ hai thế hệ luật và điều khoản chuyển tiếp tại mốc 01/01/2026                                                                                         |
| Bảo hiểm xã hội                                         | Luật số 58/2014/QH13; Luật Bảo hiểm xã hội số 41/2024/QH15 [10], [18], [19]  | Nghị định số 158/2025/NĐ-CP, 159/2025/NĐ-CP, 164/2025/NĐ-CP và hướng dẫn trực tiếp                                     | Xử lý hiệu lực ở cấp quy phạm; mọi xung đột metadata phải được thẩm tra thủ công trước khi tạo gold label                                                     |
| Công đoàn                                               | Luật Công đoàn số 12/2012/QH13; Luật Công đoàn số 50/2024/QH15 [20]          | Văn bản về tài chính công đoàn, đại diện và tổ chức của người lao động có liên quan trực tiếp                          | Không dựa vào trường “lĩnh vực” vì luật hiện hành có thể bị gắn “Chưa phân loại”                                                                              |
| An toàn, vệ sinh lao động                               | Luật số 84/2015/QH13 [21] và các luật sửa đổi có liên quan                   | Văn bản về tai nạn lao động, bệnh nghề nghiệp, kiểm định và bảo hiểm tai nạn lao động                                  | Mở rộng sang văn bản ngành y tế hoặc bảo hiểm khi quy phạm lao động dẫn chiếu trực tiếp                                                                       |
| Thanh tra, xử phạt và khắc phục hậu quả                 | Luật Xử lý vi phạm hành chính và các điều khoản xử lý vi phạm trong luật chuyên ngành | Các mốc cần rà soát gồm Nghị định số 95/2013/NĐ-CP, 28/2020/NĐ-CP, 12/2022/NĐ-CP và 283/2026/NĐ-CP [31], [32] | Đây là nhánh cốt lõi vì câu hỏi về mức phạt, truy đóng và biện pháp khắc phục thường cần đồng thời quy phạm nội dung và quy phạm xử phạt |
| Người lao động Việt Nam đi làm việc ở nước ngoài        | Luật số 72/2006/QH11; Luật số 69/2020/QH14 [22]                              | Nghị định số 112/2021/NĐ-CP, 372/2025/NĐ-CP và hướng dẫn trực tiếp                                                     | Giữ dữ liệu cấp phép và nghĩa vụ liên quan; loại quyết định xử lý từng doanh nghiệp khỏi corpus cốt lõi                                                       |
| Học nghề và giáo dục nghề nghiệp liên quan đến lao động | Luật Giáo dục nghề nghiệp số 74/2014/QH13; Luật số 124/2025/QH15 [23]        | Văn bản trực tiếp điều chỉnh học nghề, tập nghề, đào tạo lại hoặc kỹ năng nghề gắn với việc làm                        | Lưu toàn văn văn bản trụ cột để bảo toàn ngữ cảnh, nhưng chỉ index các quy phạm trực tiếp thuộc phạm vi nghiên cứu và các quy phạm biên cần cho evidence path |


Danh mục trên là seed catalog, không phải danh mục đóng. Cụm “pháp luật lao động” trong đề tài được xác định theo nội dung quy phạm và đường quan hệ pháp lý, không chỉ theo tên luật, trường lĩnh vực hoặc cơ quan quản lý. Điều này cần thiết vì luật mới có thể sửa Bộ luật Lao động dù tên luật thuộc một miền khác, và việc sắp xếp lại cơ quan nhà nước làm thay đổi nơi công bố/quản lý hồ sơ. Khi tìm kiếm phải dùng đồng thời số, ký hiệu; biến thể tên; toàn văn; cơ quan cũ và mới; danh mục văn bản còn hiệu lực theo từng thời kỳ; cùng incoming/outgoing relations.

Phạm vi được quản lý theo ba tầng để tránh đồng nhất “đã lưu văn bản” với “được dùng làm căn cứ trả lời”:

| Tầng | Nội dung | Chính sách lưu và index |
|---|---|---|
| **A — Core normative closure** | Các họ văn bản trong bảng trên; mọi văn bản làm thay đổi nội dung/hiệu lực; văn bản quy định chi tiết và hướng dẫn trực tiếp | Lưu raw toàn văn; chuẩn hóa các provision versions trong phạm vi; bắt buộc giải quyết quan hệ hiệu lực trước khi tạo benchmark gold |
| **B — Boundary evidence** | Quy phạm ngoài miền nhưng bắt buộc cho evidence path, như một số quy định về BHYT, tố tụng dân sự, phá sản, bình đẳng giới, trẻ em, người khuyết tật, xuất nhập cảnh, thuế hoặc điều ước quốc tế | Lưu raw toàn văn để truy vết; chỉ index quy phạm đích, ngữ cảnh cấu trúc cần thiết và ghi `inclusion_reason` |
| **C — Auxiliary/non-gold** | Văn bản địa phương, công văn, Q&A, án lệ/bản án, quyết định cá biệt, hợp đồng, thỏa ước và tài liệu giải thích | Không dùng làm normative gold; chỉ sử dụng cho phân tích truy vấn hoặc external evaluation nếu được công bố rõ |

Phạm vi không mặc nhiên bao gồm toàn bộ chế độ của cán bộ, công chức, viên chức, lực lượng vũ trang hoặc mọi văn bản có từ khóa “lao động”. Các quy phạm này chỉ được đưa vào Tầng B khi một câu hỏi hoặc đường dẫn pháp lý trong Tầng A bắt buộc phải sử dụng; quy tắc này giữ corpus đủ rộng theo quan hệ pháp lý nhưng có biên kiểm soát được.

## 3.4. Quy tắc mở rộng và lựa chọn corpus

Quy trình lựa chọn văn bản được cố định trước khi gán nhãn benchmark:

1. Khởi tạo bằng các thế hệ luật trụ cột trong Mục 3.3 và các văn bản tiền nhiệm còn hiệu lực trong hoặc cần cho giai đoạn từ 01/01/2013.
2. Thực hiện **legal-effect closure** theo cả chiều đi và đến đối với sửa đổi, bổ sung, thay thế, bãi bỏ, tạm ngưng, đình chỉ và đính chính. Closure này tiếp tục đến khi mọi target liên quan Tầng A đã được phân loại và có căn cứ nguồn.
3. Thực hiện **delegation closure** đối với văn bản quy định chi tiết/hướng dẫn trực tiếp; phải xác định được điều khoản giao quy định và điều khoản thực hiện tương ứng.
4. Chỉ mở rộng quan hệ dẫn chiếu khi quy phạm đích là thành phần bắt buộc của câu trả lời hoặc evidence path. Quan hệ “căn cứ” chung không tự động kéo toàn bộ văn bản đích vào index.
5. Tìm kiếm không phụ thuộc loại/tên: bao quát luật, pháp lệnh, nghị quyết QPPL, nghị định, quyết định QPPL, thông tư, thông tư liên tịch và phụ lục ban hành kèm theo; đối chiếu số/ký hiệu, tên biến thể, toàn văn và cơ quan cũ/mới trên ba nguồn chính thống [30].
6. Với văn bản omnibus chỉ có một phần thuộc miền, lưu toàn bộ artifact raw nhưng chỉ chuẩn hóa/index điều sửa đổi liên quan, điều khoản hiệu lực–chuyển tiếp, quy phạm đích và ngữ cảnh cấu trúc cần thiết.
7. Văn bản đã ban hành trước `snapshot_cutoff` nhưng có hiệu lực sau mốc này vẫn được lưu và liên kết graph. Ví dụ, Nghị định số 283/2026/NĐ-CP ban hành ngày 15/07/2026 nhưng có hiệu lực từ ngày 10/09/2026 [32]; tại snapshot 01/08/2026, văn bản này chưa eligible để áp dụng nhưng là temporal hard negative hợp lệ.

Văn bản hợp nhất được lưu như artifact và relation provenance `CONSOLIDATES`; nó không tạo một quy phạm mới và không tham gia legal-effect closure như hành vi sửa đổi. Chuỗi tiền nhiệm dừng tại văn bản/phiên bản còn hiệu lực ở mốc 01/01/2013, trừ khi điều khoản chuyển tiếp buộc truy ngược xa hơn. Corpus được coi là đóng cho một snapshot khi không còn candidate relation chưa phân loại có khả năng thay đổi nội dung, hiệu lực hoặc phạm vi áp dụng của quy phạm Tầng A; trường hợp `CONFLICT` vẫn được lưu nhưng bị loại khỏi benchmark gold.

## 3.5. Mô hình dữ liệu chuẩn hóa

Kiểm tra dữ liệu đã tải cho thấy không thể dùng trực tiếp schema của dataset bên ngoài làm schema đích. `content_articles.parquet` hiện chỉ có `doc_id`, `article_number:int64`, `article_header` và `article_text`, nên không biểu diễn được Điều 154a, đoạn không đánh số, Khoản/Điểm hoặc phụ lục. DRiLL dùng `law_id`, `aid:int64` và `relevant_laws`; ALQAC chủ yếu định danh luật bằng tên và số Điều; ViLegalNLI chỉ có `context`, `question`, `label`. Các ID này được giữ như `external_alias`, không được nâng thành định danh pháp lý chuẩn.

Thiết kế đích kế thừa có chọn lọc phân lớp Work–Expression–Manifestation của Akoma Ntoso/ELI [33], [34] và mô hình identity–version–Action của SAT-Graph RAG [6], nhưng không triển khai toàn bộ ontology. Trong đề tài, `document` là định danh văn bản pháp lý, `provision_identity` là thành phần cấu trúc ổn định, `provision_version` là biểu hiện nội dung theo thời gian và `source_artifact` là bản thể hiện thu được từ nguồn.

| Lớp | Đối tượng và trường tối thiểu | Quy tắc chính |
|---|---|---|
| Provenance | `corpus_snapshot(snapshot_id, snapshot_cutoff, schema_version, created_at, status)` | Một snapshot chỉ được khóa sau khi đạt tiêu chí closure; mọi dataset/index thực nghiệm phải quy chiếu về snapshot này |
| Provenance | `processing_run(run_id, snapshot_id, code_commit, config_hash, tool_versions, started_at, ended_at)` | Ghi lại hoạt động đã tạo hoặc biến đổi dữ liệu; đủ để tái lập mà không cần triển khai đầy đủ PROV-O [35] |
| Provenance | `source_artifact(artifact_id, source, source_url, retrieved_at, media_type, byte_size, sha256, storage_path, derived_from_artifact_id, run_id)` | Raw file bất biến; `storage_path` là đường dẫn tương đối; mỗi thay đổi nguồn tạo artifact mới |
| Normative core | `issuing_authority(authority_id, canonical_name, authority_type, valid_from, valid_to)` | Quản lý cơ quan đổi tên, sáp nhập hoặc chuyển chức năng; tên theo từng nguồn được giữ ở `external_alias` |
| Normative core | `document(document_id, canonical_key, number_raw, number_normalized, type_raw, type_normalized, issuer_id, issuer_name_raw, issue_date, publication_date, consolidation_date, title, legal_rank, jurisdiction, scope_tier, inclusion_reason, scope_status)` | `document_id` là khóa nội bộ ổn định; `canonical_key` chỉ được xác lập sau đối soát; không dùng tiêu đề hoặc ID của một portal làm khóa duy nhất |
| Normative core | `external_alias(alias_id, entity_type, entity_id, source, external_id, external_label, artifact_id)` | Giữ nguyên ID/tên từ VBPL, Công báo, Pháp điển và dataset phụ; unique theo nguồn–ID nhưng không dùng làm khóa pháp lý |
| Normative core | `provision_identity(provision_id, document_id, parent_id, node_type, label_raw, display_order, path_raw)` | Cây adjacency biểu diễn Phần/Chương/Mục/Tiểu mục/Điều/Khoản/Điểm, đoạn không đánh số, bảng và phụ lục; giữ nguyên nhãn ban hành, không ép về số nguyên |
| Normative core | `provision_version(version_id, provision_id, text_raw, text_normalized, content_hash, language, version_kind, artifact_id, artifact_locator, verification_status)` | Chỉ lưu nội dung trực tiếp của node; nội dung kèm ancestor context được dựng ở lớp retrieval để tránh sao chép toàn cây |
| Temporal | `effectivity_interval(interval_id, version_id, valid_from, valid_to, start_bound_state, end_bound_state, legal_basis_provision_id, verification_status)` | Dùng khoảng nửa kín `[valid_from, valid_to)`; biên đầu có `KNOWN/UNKNOWN/CONFLICT`, biên cuối có thêm `OPEN_ENDED`. Một version có thể có nhiều khoảng rời nhau khi tạm ngưng/khôi phục |
| Temporal | `temporal_condition(condition_id, interval_id, condition_type, condition_text, required_case_facts, legal_basis_provision_id)` | Lưu điều khoản chuyển tiếp, hồi tố hoặc phụ thuộc sự kiện; giai đoạn đầu chỉ cần biểu diễn có kiểu và văn bản điều kiện, chưa xây rule language tổng quát |
| Causal graph | `legislative_action(action_id, action_type, asserted_by_provision_id, target_entity_type, target_entity_id, affected_span, event_date, effective_date, creates_version_id, ends_version_id, artifact_id, artifact_locator, verification_status)` | Tách hành vi `ADD`, `AMEND`, `REPEAL`, `REPLACE`, `SUSPEND`, `RESUME`, `CORRECT` khỏi quan hệ tham chiếu; Action giải thích vì sao một version được tạo/chấm dứt |
| Relational graph | `relation(relation_id, source_entity_type, source_entity_id, target_entity_type, target_entity_id, relation_type, legal_basis_provision_id, valid_from, valid_to, artifact_id, artifact_locator, verification_status)` | Dùng cho `REFERENCES`, `DETAILS`, `GUIDES`, `DEFINES`, `CONSOLIDATES`; endpoint phải chỉ rõ cấp document, provision hay version |
| Reconciliation | `source_assertion(assertion_id, subject_type, subject_id, field, raw_value, normalized_value, artifact_id, artifact_locator, observed_at)` | Lưu từng khẳng định của nguồn trước khi hợp nhất để không che mất mâu thuẫn |
| Reconciliation | `adjudication(adjudication_id, subject_type, subject_id, assertion_ids, decision, legal_basis, reviewer, decided_at)` | Mọi quyết định thủ công có thể truy ngược về assertion và artifact |
| Derived retrieval | `retrieval_unit(unit_id, source_entity_type, source_entity_id, unit_type, context_header, retrieval_text, token_count, chunker_version, index_status)` | Một unit phải gắn đúng version/Action/relation; `unit_type` phân biệt normative text, structural context, action summary và relation context |
| Evaluation | `benchmark_item(item_id, question, legal_as_of, case_facts, reference_answer, answerable, question_types, split, origin)` và `benchmark_evidence(item_id, alternative_set_id, claim_id, version_id, relation_ids, required)` | Cho phép nhiều tập bằng chứng hợp lệ và ánh xạ claim–citation; chỉ dùng đối tượng đã `VERIFIED` |
| Training | `training_example(example_id, query, legal_as_of, case_facts, positive_unit_ids, negative_unit_ids, negative_types, generator, quality_status, split)` | Tách hoàn toàn synthetic queries/hard negatives khỏi benchmark gold |

Các ngày `issue_date`, `publication_date`, `effective_from`, `effective_to`, `consolidation_date`, `retrieved_at` và `observed_at` phải được lưu riêng. `snapshot_cutoff` mô tả trạng thái dữ liệu hệ thống đã biết; `legal_as_of` mô tả thời điểm pháp luật cần áp dụng; `case_facts` chứa các sự kiện pháp lý của tình huống. Trạng thái “hết hiệu lực một phần” chỉ được suy ra ở cấp quy phạm, không gán một `effective_to` duy nhất cho toàn văn bản.

Không cần thêm bảng `document_version`: snapshot văn bản tại thời điểm `t` được dựng xác định từ cây `provision_identity` và các `provision_version` có interval eligible. Cũng không bắt buộc dùng graph database; các bảng Action/relation và adjacency list đủ cho pilot, sau đó mới đánh giá nhu cầu materialized graph.

## 3.6. Quy trình xử lý, phiên bản hóa và đối soát

| Giai đoạn | Xử lý | Đầu ra/quality gate |
|---|---|---|
| 1. Freeze snapshot | Chốt `snapshot_cutoff`, tải artifact từ ba nguồn, ghi HTTP metadata, kích thước và SHA-256 | Artifact lỗi hoặc thiếu không bị ghi đè; đưa vào quarantine và tạo lỗi có thể chạy lại |
| 2. Extract assertions | Trích metadata từng nguồn mà chưa hợp nhất; chuẩn hóa ngày, số/ký hiệu, loại và cơ quan nhưng giữ giá trị raw | Mỗi normalized value truy ngược được tới `artifact_id` và locator |
| 3. Resolve identity | Ghép alias VBPL, Công báo, Pháp điển và dataset ngoài vào `document_id`; xử lý cơ quan đổi tên/sáp nhập | Match không chắc chắn ở trạng thái `CANDIDATE`; không merge chỉ vì tiêu đề giống nhau |
| 4. Parse structure | Tách cây văn bản và node trực tiếp; fallback từ HTML/DOC sang PDF/OCR khi cần; tách header/footer, chữ ký và chú thích VBHN | Kiểm tra parent, thứ tự, nhãn trùng/khuyết, Điều có hậu tố, bảng và phụ lục trên mẫu gán nhãn |
| 5. Extract graph | Từ metadata và toàn văn, tạo candidate Action/relation; xác định asserting provision, target và affected span | Không có source span thì không nâng thành `VERIFIED`; deduplicate edge nhưng giữ assertion khác nguồn |
| 6. Reconstruct versions | Áp dụng Action đã kiểm chứng để tạo/chấm dứt provision versions, intervals và temporal conditions | Dựng được snapshot trước/sau thay đổi; không có hai version cùng identity đồng thời eligible nếu không có căn cứ |
| 7. Reconcile | Đối chiếu bản gốc, Công báo, VBHN và Pháp điển; ghi adjudication cho xung đột | `UNKNOWN`/`CONFLICT` không bị suy thành open-ended và không vào gold |
| 8. Close scope | Chạy legal-effect closure/delegation closure, gán `scope_tier`, `inclusion_reason`, `scope_status` | Chỉ đóng snapshot khi thỏa tiêu chí ở Mục 3.4 |
| 9. Build derived data | Tạo retrieval units có ancestor header; lập sparse/dense index; temporal hard filter trước scoring, sau đó fusion, graph expansion và reranking [36], [42] | Mỗi hit trả được version, interval, provenance và reason/path; `eligible_at(t)` được tính khi truy vấn, không lưu như boolean tĩnh |
| 10. Build train/benchmark | Khóa corpus; chia theo họ vấn đề và họ phiên bản; sau đó mới sinh query và mine semantic/structural/temporal negatives [40] | Synthetic chỉ vào train; test gold được gán nhãn độc lập và kiểm tra leakage |

Đề tài không áp dụng một thứ tự ưu tiên duy nhất cho mọi trường dữ liệu. Nội dung đã công bố và publication trail ưu tiên PDF Công báo/bản gốc có xác thực; nội dung máy đọc dùng HTML/DOC sau khi so với bản phát hành; cấu trúc dùng văn bản gốc và đối chiếu Pháp điển ở đề mục đã cập nhật; hiệu lực được xác lập từ điều khoản hiệu lực, Action sửa đổi/bãi bỏ và ghi chú VBHN. Metadata trạng thái chỉ là một `source_assertion`.

Nếu các nguồn mâu thuẫn, hệ thống giữ nguyên assertions, gắn `CONFLICT` và tạo `adjudication`. Không tự tạo `valid_to`, không loại văn bản khỏi index lịch sử và không đưa trường hợp đó vào benchmark gold trước khi giải quyết. Khi cập nhật snapshot, pipeline so sánh hash/identity, chỉ tái xử lý artifact và subgraph bị ảnh hưởng; raw cũ và audit trail được giữ nguyên để rollback.

## 3.7. Kiểm soát chất lượng và phòng ngừa phát sinh

Kiểm soát chất lượng được thực hiện theo từng lớp, thay vì chỉ kiểm tra file cuối:

| Lớp kiểm tra | Tiêu chí tối thiểu |
|---|---|
| Artifact và provenance | Kiểm tra đủ tệp, HTTP metadata, SHA-256, lỗi HTML, PDF/DOC thiếu trang và locator; không ghi đè artifact cũ khi nguồn thay đổi |
| Document identity | Đo độ chính xác ghép định danh trên mẫu gán nhãn; không merge khi chỉ trùng tiêu đề; lưu alias và các candidate chưa phân xử |
| Cấu trúc | Đo precision/recall cho loại node và quan hệ cha–con trên mẫu đại diện; kiểm tra Điều có hậu tố, đoạn không đánh số, bảng, biểu mẫu, phụ lục, header/footer và chú thích VBHN |
| Action và relation | Đo precision/recall theo loại, endpoint, affected span và source span; deduplicate edge nhưng giữ mọi `source_assertion` |
| Hiệu lực thời gian | Kiểm tra `valid_from <= valid_to`, overlap/gap, trạng thái biên và căn cứ tạo/chấm dứt; `UNKNOWN`/`CONFLICT` không được coi là `OPEN_ENDED` |
| Tái dựng snapshot | Với mỗi thay đổi đã gán nhãn, so sánh cây quy phạm ngay trước và sau mốc hiệu lực; kiểm tra tình huống tạm ngưng, khôi phục và điều khoản chuyển tiếp |
| Retrieval và benchmark | Báo cáo Recall@k, MRR/nDCG, F2 khi ưu tiên recall [39], accuracy chọn đúng version, temporal precision/recall [6], [36], citation correctness và citation faithfulness [37], [38] |
| Tái lập | Manifest ghi `snapshot_cutoff`, revision của code/schema, `processing_run_id`, số bản ghi theo trạng thái, lỗi còn mở và hash của raw/processed/split/index |

Toàn bộ câu hỏi temporal/inter-document trong test set được hai thành viên gán nhãn độc lập; bất đồng được adjudicate và lưu lý do. Mỗi claim trong đáp án tham chiếu phải ánh xạ tới một hoặc nhiều `provision_version` hợp lệ, đồng thời cho phép nhiều tập bằng chứng thay thế khi pháp luật có các căn cứ tương đương [37]. Độ tin cậy trích dẫn còn được kiểm tra bằng can thiệp phản thực: bỏ evidence, thay bằng version cũ có nội dung gần, thay đổi `legal_as_of` hoặc chèn evidence không liên quan; hệ thống phải giảm mức tin cậy, từ chối hoặc thay đổi đáp án tương ứng, thay vì giữ nguyên kết luận rồi gắn citation hậu nghiệm [38].

Trước khi chia train/dev/test, dữ liệu được nhóm theo câu hỏi, `provision_identity`, họ văn bản và họ phiên bản. Các nhóm liên quan phải nằm trọn trong một split để tránh paraphrase leakage, document leakage và temporal leakage. Synthetic queries chỉ sinh sau khi khóa test set, chỉ đi vào train, và phải lưu generator, prompt/rule, positive, hard-negative type và trạng thái kiểm duyệt [40].

Các trang danh mục và API nội bộ của nguồn chính thức có thể thay đổi mà không báo trước. Vì vậy, bộ thu thập phải dựa trên artifact đã lưu và kiểm tra schema ở mỗi lần chạy; không hard-code giả định rằng một trường luôn tồn tại hoặc một endpoint giao diện là API ổn định. Proposal này chỉ xác lập dữ liệu và quy tắc; chi tiết crawler sẽ được triển khai tối thiểu sau khi chốt snapshot pilot.

## 3.8. Dataset thứ cấp dùng trong thực nghiệm


| Dataset                                              | Trạng thái/Quyết định | Vai trò và giới hạn đã xác minh |
| ---------------------------------------------------- | --------------------- | ------------------------------- |
| `th1nhng0/vietnamese-legal-documents` [24] | **Đã tải; dùng làm bootstrap** | Có metadata, HTML, quan hệ document-level và bảng Điều. `article_number` là số nguyên nên không biểu diễn đầy đủ Điều có hậu tố, Khoản/Điểm, đoạn không đánh số, bảng/phụ lục; 732 metadata records thiếu content và có target quan hệ ngoài snapshot. Chỉ dùng khám phá candidate, sau đó ánh xạ và đối soát với nguồn chính thức |
| `WeDev-VLSP/legal-corpus` và `WeDev-VLSP/train` [25] | **Đã tải; dùng cho B0 và đối chứng** | Schema chỉ có `law_id`, Điều với `aid` số nguyên và `relevant_laws`; không có version, hiệu lực hoặc provenance. Giữ native IDs làm external aliases, kiểm tra overlap và không nâng `relevant_laws` thành gold temporal [39] |
| `nguyenlab/ALQAC` [26] | **Đã tải; dùng nội bộ có điều kiện** | Có câu hỏi, luật và relevant articles của nhiều năm, nhưng `law_id` có thể là tên văn bản và `article_id` là nhãn cục bộ. Phải entity-link về `document_id`/`provision_identity`; dataset card chưa tuyên bố license nên không tái phân phối |
| `ntphuc149/ViLegalNLI` [27] | **Đã tải; chỉ dùng phụ trợ sau làm sạch** | Snapshot thực tế có 7.660 train và 150 validation, không khớp quy mô 42.012 cặp được mô tả trong bài báo [41]; 148/150 dòng validation trùng chính xác `(context, question, label)` với train và 149/150 context đã xuất hiện trong train. Không báo cáo trên split này. Nếu dùng warm-start cho claim verifier, phải deduplicate rồi group-split theo `context`; do không có source ID hoặc thời gian, dữ liệu này không làm ground truth citation hay temporal validity |
| VLQA [5] và VMTEB-ALQAC retrieval | **Đối chứng ngoài khi xác minh mapping** | Hữu ích để đo retrieval cấp Điều trên dữ liệu có sẵn, nhưng không thay benchmark của đề tài vì thiếu lịch sử version, `legal_as_of`, multi-hop gold và abstention |
| `CMC-OPENAI/VLegal-Bench` [28] | **Chưa sử dụng** | Repository hiện chưa truy cập được trong snapshot cục bộ; chỉ thêm external evaluation nếu lấy được bản phát hành và xác minh schema/license, không coi là dependency của đề tài |
| `ntphuc149/ViLegalText` | **Không dùng trong kế hoạch chính** | Continual pretraining không cần để trả lời câu hỏi nghiên cứu; chỉ xem xét sau nếu ablation cho thấy fine-tune retriever vẫn thiếu dữ liệu miền nghiêm trọng |


Dữ liệu tổng hợp chỉ được tạo từ train split sau khi khóa benchmark. Các hard negatives theo phiên bản phải được chọn từ cùng `provision_identity` hoặc cùng vấn đề pháp lý nhưng sai thời điểm, đồng thời giữ nguồn tạo và rule lựa chọn. Mọi dữ liệu gated hoặc không tuyên bố license rõ ràng chỉ được dùng nội bộ theo điều kiện của chủ sở hữu.

## 3.9. Sản phẩm dữ liệu dự kiến

Kết quả của pha dữ liệu gồm: (1) manifest và `processing_run` cho các artifact chính thức; (2) corpus chuẩn hóa gồm document identity, cây `provision_identity` và external aliases; (3) `provision_version`, `legislative_action`, `effectivity_interval` và `temporal_condition` có căn cứ; (4) relation graph, assertions, adjudications và provenance; (5) retrieval units cùng sparse/dense index cho B0, C1 và P1; (6) training examples có hard-negative type; (7) train/dev/test và benchmark gold temporal–inter-document có claim–evidence mapping. Mỗi kết quả thực nghiệm phải chỉ rõ `snapshot_cutoff`, schema/code revision và hash dữ liệu đã dùng. Việc công bố raw file hoặc bản sao dataset phụ thuộc điều khoản sử dụng của từng nguồn; nếu không được phép phân phối lại, đề tài công bố manifest, mã thu thập/chuyển đổi và định danh nguồn để tái lập thay vì đóng gói lại nội dung.

# 4. PHƯƠNG PHÁP VÀ HƯỚNG TRIỂN KHAI

Chương này bắt đầu từ snapshot corpus, version graph và benchmark đã qua quality gate ở Chương 3. Mục tiêu không phải xây một agent pháp lý tổng quát, mà kiểm chứng ba cơ chế cụ thể: ràng buộc hiệu lực trước truy xuất, thu hồi tập bằng chứng liên văn bản và thích nghi retriever bằng các hard negatives có ý nghĩa pháp lý.

## 4.1. Tổng hợp phương pháp liên quan và quyết định kế thừa

| Hướng nghiên cứu | Thành phần có thể kế thừa | Hạn chế đối với bài toán này | Quyết định triển khai |
|---|---|---|---|
| SAT-Graph RAG [6] | Tách định danh quy phạm khỏi phiên bản; Action tạo/chấm dứt version; cây cấu trúc; lọc cấu trúc–thời gian xác định; provenance | Chủ yếu là mô hình khái niệm và đánh giá định tính; ontology đầy đủ có các lớp không cần thiết cho corpus đơn ngữ; giả định graph và interval đã đúng | Giữ `provision_identity`, `provision_version`, `legislative_action`, interval và provenance; chỉ dùng edge `VERIFIED`; không bắt buộc graph database |
| LegalSearch-R1 [36] | Query analysis; temporal filtering trước exact/dense/BM25; weighted RRF | Phạm vi 16 đạo luật Trung Quốc, đơn vị cấp Điều; không xử lý Khoản/Điểm, điều khoản chuyển tiếp và relation graph; GRPO làm tăng chi phí và khó cô lập đóng góp retrieval | Dùng query compiler có schema, hard filter và RRF; không dùng agentic RL trong phương pháp chính |
| VLQA và DRILL [5], [39] | Candidate retrieval rồi reranking; BM25 hard-negative mining; F2 ưu tiên recall | Dữ liệu chủ yếu article-level, không có version/interval; câu hỏi nhiều Điều và amendment chain vẫn là nhóm khó | Giữ pipeline hai tầng và cross-encoder cố định; bổ sung evidence-set selection, typed graph và hard negatives theo version |
| Vietnamese synthetic legal retrieval [40] | Aspect-guided query generation, InfoNCE, in-batch/mined negatives và lọc query tổng hợp | Quy mô huấn luyện lớn; CoT-MAE/ColBERT tăng độ phức tạp index và không trực tiếp giải quyết hiệu lực | Kế thừa query synthesis và contrastive fine-tuning cho bi-encoder; để continual pretraining và ColBERT ngoài thực nghiệm chính |
| PEFT/GradCache cho embedding [51]–[53], [59] | LoRA giảm tham số cập nhật; GradCache tạo contrastive batch lớn với activation memory gần hằng; adapter có thể merge khi inference | Kết quả công bố chủ yếu trên backbone/dữ liệu khác, không chứng minh LoRA bảo toàn temporal legal geometry của BGE-M3; cached loss chuẩn chưa có multi-positive mask của đề tài | Dùng LoRA như mặc định tài nguyên, full-FT là pilot có gate; triển khai masked cached loss và chọn update strategy chỉ trên dev |
| SBV-LawGraph [42] | BM25+dense+RRF, graph expansion từ seed và cross-encoder reranking trên văn bản pháp luật Việt Nam | Graph do LLM trích chưa được đánh giá precision/recall; trạng thái chủ yếu ở cấp văn bản; chưa có version selection và ablation đầy đủ | Graph chỉ sinh candidate; endpoint được resolve lại sang version eligible; traversal có kiểu, có budget và lưu evidence path |
| AQuAECHR [37] | Retrieve-then-generate, claim–citation mapping và đánh giá support ở mức claim | Không có hiệu lực thời gian, thẩm quyền nguồn hoặc version pháp lý | Generator chỉ chọn evidence ID; citation chuẩn được render từ corpus và kiểm tra ở cấp claim |
| Correctness is not Faithfulness [38] | Phân biệt citation support với việc model thực sự dựa vào nguồn; kiểm thử phản thực | Citation đúng bề mặt vẫn có thể là hậu nghiệm | Bổ sung phép thử xóa evidence, tráo version và chèn evidence gây nhiễu; chỉ gọi đây là faithfulness dựa trên perturbation |
| Fine-tuning generator cho legal factuality [44] | Taxonomy hallucination và selective preference training | SFT+DPO nhiều vòng vẫn không loại được hallucination; làm thay đổi thêm một thành phần trong khi trọng tâm là retrieval | Giữ generator cố định; ưu tiên canonical citation, verification và abstention; generator fine-tuning chỉ là hướng sau |

Các kết quả trước tạo căn cứ trực tiếp cho lựa chọn trên. Trong DRILL, toàn pipeline hai tầng BM25 + cross-encoder đạt F2 khoảng `0,5512`, so với `0,3365` của BM25; ablation riêng cho thấy bỏ BM25 hard negatives làm F2 của mô hình hai tầng giảm từ `0,5515` còn `0,4691` [39]. Bài báo cũng ghi nhận nhóm multi-article có F2 trung bình thấp nhất và lỗi chọn điều cũ thay cho điều sửa đổi. Nghiên cứu dữ liệu tổng hợp tiếng Việt cho thấy aspect-guided generation đạt passage hit@10 `82,06%`, so với `8,26%` của prompt cơ bản, và retriever được fine-tune vượt xa BM25 trên MRR@10 [40]. Vì vậy, đề tài kế thừa hard-negative mining và query synthesis nhưng thay negative ngẫu nhiên bằng các đối chứng có cấu trúc và thời gian.

Ở tầng sinh, kết quả của Wallat và cộng sự cho thấy model có thể trích dẫn đoạn gây nhiễu được chèn vào trong `12%` trường hợp với tài liệu ngẫu nhiên và khoảng `55–57%` khi tài liệu gây nhiễu có vẻ liên quan [38]. Hu và cộng sự cũng cho thấy fine-tuning generator không tự bảo đảm factuality pháp lý; cấu hình tốt nhất của họ vẫn có Non-Hallucinated Statute Rate dưới `40%` [44]. Do đó, citation không được sinh như chuỗi tự do và verifier không được tìm nguồn hậu nghiệm để hợp thức hóa claim đã sinh.

Khoảng trống mà đề tài trực tiếp xử lý là: chưa có cách tiếp cận trong nhóm nghiên cứu đã rà soát đồng thời (i) lọc cứng theo version ở cấp Điều/Khoản/Điểm; (ii) đánh giá điều kiện chuyển tiếp theo `case_facts`; (iii) mở rộng graph nhưng tái kiểm tra hiệu lực tại mọi endpoint; (iv) huấn luyện retriever bằng temporal/structural/relational hard negatives; và (v) ràng buộc claim với citation chuẩn có kiểm thử phản thực trên pháp luật lao động Việt Nam.

## 4.2. Giả thuyết nghiên cứu và nguyên tắc thiết kế

Ba giả thuyết chính được kiểm chứng bằng các cấu hình tại Mục 2.7:

- **H1 — Legal-aware retrieval:** C1 cải thiện `Correct-Version Accuracy`, temporal precision, Article-normalized và span-grounded Complete-Evidence Recall so với B0, đặc biệt ở nhóm historical, transition và inter-document.
- **H2 — Retriever adaptation:** P1 cải thiện Article-normalized/span-grounded Recall@k và macro-F2 so với C1 nhờ contrastive fine-tuning với typed hard negatives; đóng góp riêng của temporal negatives được kết luận từ paired-sibling diagnostic nơi hard filter bị tắt có kiểm soát, không từ Correct-Version end-to-end đã được hard filter quyết định.
- **H3 — Grounded answer:** claim planning, canonical citation và verification làm giảm Unsupported Claim Rate và citation sai version so với one-shot retrieve-then-generate, với đánh đổi được đo bằng coverage/abstention.

Phương pháp tuân theo bốn nguyên tắc:

1. **Ràng buộc trước điểm số:** hiệu lực đã kiểm chứng là điều kiện hợp lệ, không phải một feature mềm để reranker hoặc LLM tự cân nhắc.
2. **Graph đề xuất, nguồn chứng minh:** graph chỉ mở rộng candidate; nội dung quy phạm, interval, Action và source span đã kiểm chứng mới quyết định evidence.
3. **Cô lập biến thực nghiệm:** B0, C1 và P1 dùng cùng fusion, reranker, generator, context budget và test set; P1 không đồng thời fine-tune reranker/generator.
4. **Không biến bất định thành khẳng định:** biên hiệu lực hoặc điều kiện ở trạng thái `UNKNOWN/CONFLICT` dẫn tới làm rõ, trả lời có điều kiện hoặc abstention.

## 4.3. Kiến trúc hệ thống

```mermaid
flowchart LR
    Q["q + legal_as_of + case_facts"] --> QC["Query compiler"]
    D["Frozen corpus D"] --> EF["Temporal/structural eligibility"]
    G["Verified version graph G"] --> EF
    QC --> EF
    EF --> EX["Exact-reference"]
    EF --> BM["BM25"]
    EF --> DE["Dense retrieval"]
    TR["Train-only examples"] --> FT["Contrastive fine-tuning"]
    FT --> DE
    EX --> FU["Weighted RRF"]
    BM --> FU
    DE --> FU
    FU --> GE["Typed graph expansion"]
    G --> GE
    GE --> RR["Fixed cross-encoder reranker"]
    RR --> ES["Evidence-set selector"]
    ES --> EP["EvidencePacket"]
    EP --> CG["Claim-bound generator"]
    CG --> VE["Deterministic + auxiliary NLI verifier"]
    VE --> OUT["Answer + citations + path + status"]
```

Kiến trúc có một pha offline và một pha online. Pha offline tạo sparse index, embedding matrix, adjacency lists và checkpoint bi-encoder P1 từ snapshot đã khóa. Pha online biến câu hỏi thành query plan, xác định tập version hợp lệ, truy xuất seed, mở rộng graph có kiểm soát, chọn một tập bằng chứng thay vì các đoạn độc lập, rồi sinh và kiểm chứng từng claim.

Hai luồng bằng chứng được tách biệt:

- **Normative lane:** chỉ chứa provision versions thỏa `Eligible(v,t,c)` và được phép hỗ trợ kết luận pháp lý.
- **Provenance lane:** chứa Action, predecessor/successor hoặc version cũ khi câu hỏi yêu cầu lịch sử thay đổi; các node này giải thích nguồn gốc nhưng không được trình bày như quy phạm đang áp dụng.

Việc tách hai lane ngăn một version hết hiệu lực được kéo vào qua amendment edge rồi vô tình trở thành căn cứ cho câu trả lời hiện hành.

## 4.4. Query compiler và temporal eligibility

### 4.4.1. Biểu diễn query plan

Query compiler tạo đối tượng:

```text
QueryPlan {
  intent
  legal_as_of | legal_interval
  case_facts[]
  explicit_document_refs[]
  explicit_provision_refs[]
  legal_concepts[]
  required_evidence_roles[]
  unresolved_fields[]
}
```

Bốn intent đủ cho phạm vi đề tài là `LEGAL_STATE`, `CHANGE_HISTORY`, `INTERDOCUMENT_APPLICATION` và `APPLICABILITY_WITH_FACTS`. Rule, regex, alias dictionary và bộ phân tích ngày chạy trước. LLM có output schema chỉ được dùng để phân rã vấn đề hoặc gán intent khi rule chưa đủ; mọi ngày, số hiệu và tình tiết do LLM trích phải ánh xạ được về span trong câu hỏi. Model không được tự điền `legal_as_of`. Cụm “hiện nay/hiện hành” mới được chuẩn hóa thành ngày truy vấn và phải lưu cách suy ra này trong query plan. Một evidence role chỉ mang cờ `required` khi được suy ra từ yêu cầu tường minh hoặc một relation/delegation đã kiểm chứng; role do LLM đề xuất chỉ là expansion hint, không được tự gây abstention.

`legal_as_of` không được đồng nhất với ngày giao kết hợp đồng, ngày chấm dứt, ngày xảy ra tai nạn hoặc ngày nộp hồ sơ. Các mốc sau thuộc `case_facts`. Nếu câu hỏi nêu một khoảng có thay đổi pháp luật bên trong, hệ thống chia khoảng theo các mốc Action đã kiểm chứng và trả kết quả theo từng đoạn; không tự chọn version cuối khoảng.

### 4.4.2. Logic đủ điều kiện

Với version `v`, thời điểm `t` và tình tiết `c`:

$$
Eligible(v,t,c)=Verified(v)\land
\left(\exists I_v:\; I_v.start\le t<I_v.end\right)\land
Eval(Condition(I_v),c)=TRUE
$$

`Eval` dùng logic ba trị `TRUE/FALSE/UNKNOWN`. `UNKNOWN` xuất hiện khi thiếu tình tiết quyết định, biên hiệu lực chưa xác minh hoặc các nguồn còn xung đột; giá trị này không được ép thành `TRUE`. Kết quả tương ứng là `NEED_CASE_FACT_CLARIFICATION`, `NEED_TIME_CLARIFICATION` hoặc `INSUFFICIENT_EVIDENCE`.

`Eval` không phải một bộ suy luận điều khoản chuyển tiếp tổng quát. Pilot chỉ cài các predicate có kiểu đã xuất hiện trong benchmark, chẳng hạn sự kiện xảy ra trước/sau mốc hiệu lực, hồ sơ đã nộp nhưng chưa giải quyết hoặc quan hệ hợp đồng được xác lập trước một ngày. Mỗi rule phải lưu toán hạng, `required_case_facts` và source span làm căn cứ. Điều kiện ngoài tập rule này trả `UNKNOWN` hoặc được trình bày dưới dạng điều kiện, không giao cho LLM quyết định đúng/sai.

Eligibility được thực thi thành tập/bitmap `eligible_version_ids` trước khi tính BM25 hoặc dense similarity. Search backend phải chấm điểm trên tập ID này; không lấy top-k toàn corpus rồi mới bỏ version sai, vì gold evidence có thể đã bị đẩy ra ngoài candidate pool. Với quy mô pilot, dense score chính xác trên embedding matrix đã mask là đối chứng ưu tiên; FAISS/ANN chỉ được dùng khi vẫn bảo toàn được metadata filter [48].

Với `CHANGE_HISTORY`, hệ thống không áp một `t` duy nhất: candidate gồm các version/Action có interval hoặc event giao với `legal_interval`, rồi kết quả được nhóm theo từng đoạn hiệu lực. Nếu `legal_as_of` nằm sau `snapshot_cutoff`, câu trả lời prospective phải ghi rõ “theo các văn bản hệ thống biết tại `snapshot_cutoff`” và không được khẳng định không có thay đổi phát sinh sau snapshot.

## 4.5. Truy xuất hybrid, graph expansion và chọn tập bằng chứng

### 4.5.1. Retrieval unit

Đơn vị truy xuất của C1/P1 là `retrieval_unit` gắn với đúng một provision version hoặc một Action/relation summary đã kiểm chứng:

```text
[DOCUMENT] số/ký hiệu — tên văn bản
[STRUCTURE] Chương > Mục > Điều > Khoản > Điểm
[VALIDITY] valid_from — valid_to; transition condition nếu có
[TYPE] normative | action | relation
[TEXT] nội dung trực tiếp của node
```

Không cắt văn bản theo số ký tự tùy ý. Khoản/Điểm là unit độc lập nhưng giữ ancestor header; Điều không có node con được giữ ở cấp Điều. Nếu một node vẫn vượt giới hạn model, các đoạn con giữ chung `version_id` và được aggregate về version khi chấm evidence. `text_raw` được giữ cho BM25, citation và hiển thị; `retrieval_text` là biểu diễn có header dùng cho dense/reranking.

#### Kiểm soát tài liệu dài và công bằng giữa các granularity

Độ dài đầu vào được đo bằng đúng tokenizer của backbone trước khi khóa `L_query` và `L_passage`; không lấy giới hạn 8.192 token của BGE-M3 làm chiều dài huấn luyện mặc định. B0 vẫn dùng **Điều-version như một logical unit**, nhưng Điều dài được biểu diễn đầy đủ bằng các cửa sổ liên tiếp không nhận biết nhãn Khoản/Điểm, cùng `L_passage` và overlap đã khóa. BM25 có thể chấm toàn văn Điều; dense score của logical unit là điểm lớn nhất trên các cửa sổ, sau đó mới fusion và áp top-k logical units. Với các Điều được chọn, những cửa sổ có first-stage score cao nhất được đưa vào cross-encoder cho đến khi hết global reranker-call budget; sau rerank, một hoặc nhiều cửa sổ của cùng Điều có thể vào context nếu còn final token budget. Như vậy B0 không được hưởng cấu trúc dưới Điều nhưng cũng không bị mất phần cuối hoặc căn cứ thứ hai trong cùng Điều chỉ vì truncation.

C1/P1 truy xuất logical provision ở cấp Điều/Khoản/Điểm. Provision vượt `L_passage` cũng được phủ hết bằng các cửa sổ giữ chung `version_id` và ancestor header rồi aggregate trước top-k. Ba hệ thống dùng cùng tokenizer, giới hạn chiều dài, số logical candidates sau fusion, số lượt rerank và final context token budget. So sánh chéo first-stage được chuẩn hóa về **parent Article-version** cho cả ba hệ thống: score Article của C1/P1 là max score của các child provisions và được aggregate **trước** khi cắt top-k; native provision ranking chỉ là diagnostic riêng, không đặt trực tiếp cạnh Article ranking của B0. Ở tầng evidence/answer, cửa sổ thực tế được đưa vào context phải giao với gold source span. Báo cáo thêm token-coverage và kết quả theo các bin độ dài để tách lợi ích cấu trúc khỏi lỗi truncation. Cấu hình chỉ lấy một đoạn đầu của Điều (`B0-truncate`) được giữ như diagnostic, không phải baseline chính, vì DRILL đã ghi nhận các Điều dài có thông tin quyết định ở phần sau [39].

### 4.5.2. Seed retrieval và fusion

Sau hard filter, ba kênh chạy song song:

1. exact-reference/alias matching khi câu hỏi nêu số hiệu hoặc Điều/Khoản/Điểm;
2. BM25 trên `text_raw` và header;
3. dense retrieval trên `retrieval_text`.

Các danh sách được hợp nhất bằng weighted Reciprocal Rank Fusion:

$$
S_{RRF}(u)=\sum_{r\in R}\frac{w_r}{60+rank_r(u)}
$$

Tỷ lệ khởi tạo `w_exact:w_dense:w_BM25 = 3:2:1` và hằng số `60` kế thừa LegalSearch-R1 [36]; top-k mỗi kênh, trọng số và cutoff chỉ được chọn trên dev rồi khóa trước test. Cấu hình khởi tạo lấy top 100 mỗi kênh và giữ 100 phần tử sau fusion. Cả B0, C1 và P1 dùng cùng fusion/budget; khác biệt nằm ở unit, eligibility, graph và checkpoint dense.

### 4.5.3. Typed graph expansion

Graph expansion bắt đầu từ top seed và explicit provision references, không duyệt toàn graph. Mỗi bước:

1. chọn loại cạnh phù hợp intent: `DETAILS`, `GUIDES`, `DEFINES`, `REFERENCES` cho áp dụng; Action/predecessor/successor cho lịch sử;
2. chỉ duyệt edge `VERIFIED` và có relation interval hợp lệ tại `legal_as_of`;
3. resolve endpoint identity sang version eligible tại cùng `legal_as_of` và `case_facts`; với `CHANGE_HISTORY`, thay điều kiện điểm bằng overlap với `legal_interval`;
4. ghi lại path, source span và lý do mở rộng;
5. dừng khi đạt hop/node budget.

Một hop là mặc định. Hop thứ hai chỉ được mở khi query plan còn một evidence role bắt buộc chưa phủ hoặc khi có chuỗi delegation rõ ràng như luật → nghị định → thông tư. Điểm ưu tiên sơ bộ của node graph là:

$$
S_G(u)=\max_{p:s\leadsto u}S_{RRF}(s)\gamma^{|p|},\quad 0<\gamma<1
$$

$\gamma$, seed budget và node budget được chọn trên dev. Relation type được dùng như allow-list theo intent, không thêm một mô hình học graph riêng. Candidate graph sau đó vẫn phải qua cross-encoder; một edge không tự chứng minh endpoint liên quan đến câu hỏi.

### 4.5.4. Reranking và evidence-set selection

`BAAI/bge-reranker-v2-m3` được dùng làm cross-encoder cố định vì model card xác định đây là reranker đa ngôn ngữ nhận đồng thời query–passage và trả relevance score [46]. Với C1/P1, input gồm query plan rút gọn, context header, provision text, interval và relation path. B0 chỉ nhận raw question, document/Article header và structure-blind window; `interval`, relation path, query-plan fields và mọi temporal/graph-derived field bị mask khỏi cả reranker lẫn generator. `version_id` chỉ được giữ ngoài prompt để audit, canonical rendering và chấm điểm. Verifier vẫn được phép phát hiện citation sai version và buộc B0 sửa/abstain, nhưng không đưa metadata đó trở lại quá trình ranking. Temporal eligibility không xuất hiện như một soft bonus ở C1/P1: version sai đã bị loại trước tầng này.

Thay vì luôn lấy top-k độc lập, hệ thống chọn tập evidence theo coverage. Mỗi candidate được gán một hoặc nhiều vai trò từ query plan/graph: `DIRECT_RULE`, `DEFINITION_SCOPE`, `CONDITION_EXCEPTION`, `TRANSITION`, `DETAIL_GUIDANCE` hoặc `PROCEDURE_SANCTION`. Tại mỗi bước, chọn unit có gain lớn nhất:

$$
Gain(u\mid E)=
\alpha\hat{s}_{CE}(u)
+\beta\,NewRoles(u,E)
+\eta\,PathSupport(u,E)
-\delta\max_{e\in E}sim(u,e)
$$

Thuật toán dừng khi hết token budget, không còn gain dương hoặc mọi role bắt buộc đã được phủ. Các hệ số được khóa từ dev; `PathSupport` chỉ có giá trị khi path đã kiểm chứng. Nếu role bắt buộc từ query plan hoặc mắt xích bắt buộc trên verified path còn thiếu, hệ thống không được lấp khoảng trống bằng kiến thức tham số mà trả `INSUFFICIENT_EVIDENCE`.

Đầu ra là `EvidencePacket` gồm version IDs, văn bản, canonical locator, interval, source URL, role và relation path. Đây là giao diện duy nhất giữa retrieval và generation.

## 4.6. Fine-tune bi-encoder cho P1

### 4.6.1. Tạo truy vấn huấn luyện

Gold/seed questions từ corpus của đề tài, DRILL và ALQAC chỉ được dùng sau entity linking và kiểm tra license. Vì DRILL/ALQAC không cung cấp interval đầy đủ, mẫu chỉ được ánh xạ thành positive ở cấp `provision_version` khi thời điểm tham chiếu có thể xác minh từ question/release context và nguồn chính thức; các mẫu còn lại chỉ dùng cho identity-level auxiliary training, không được tạo temporal label hoặc temporal negative. Synthetic queries chỉ sinh từ train split sau khi toàn bộ version/action family đã được chia nhóm. Split áp dụng cho query, labels và quy trình sinh/mine dữ liệu; corpus văn bản vẫn được index đầy đủ để mô phỏng retrieval thực tế. Mỗi positive tạo các nhóm query theo aspect: chủ thể, quyền/nghĩa vụ, điều kiện, ngoại lệ, hậu quả, mốc thời gian và quan hệ hướng dẫn/dẫn chiếu. Với provision có nhiều version, generator phải tạo cặp truy vấn có `legal_as_of` ở hai phía mốc thay đổi.

Không nối toàn bộ nguồn thành một tập rồi shuffle vì synthetic/identity-level samples có thể áp đảo tín hiệu temporal đã xác minh. Mỗi mẫu mang `label_level`, `source`, `quality_status`, `version_family_id` và `sample_weight`, thuộc một trong ba strata:

| Stratum | Điều kiện | Vai trò huấn luyện |
|---|---|---|
| `VERIFIED_VERSION` (V) | Query có thời điểm/tình tiết và positive version đã đối soát | Nguồn chính cho temporal, structural và relational contrast |
| `IDENTITY_AUX` (I) | DRILL/ALQAC hoặc câu thật chỉ xác minh được provision identity | Học ngữ nghĩa pháp lý; không tạo nhãn version/temporal negative |
| `SYNTHETIC_VERSION` (S) | Sinh từ train-only version/action family và qua quality gate | Bổ sung coverage cho historical, transition và scope-confusion |

Sampler khởi tạo theo tỷ lệ `V:I:S = 2:1:1`, một epoch được neo theo số mẫu V, giới hạn số lần lặp cho mỗi provision/document và cân bằng các subtype `current/historical/transition/scope`. Tỷ lệ này là pilot value: so `V-only` với `2:1:1` trên dev rồi khóa trước test; dữ liệu tổng hợp không được tự động xem ngang độ tin cậy với nhãn đã đối soát.

Query tổng hợp được giữ khi:

- positive và mọi field thời gian ánh xạ được về input đã kiểm chứng;
- không chứa self-reference vô nghĩa như “quy định này” nếu thiếu antecedent;
- không sao chép máy móc toàn bộ citation thành câu hỏi;
- vượt qua exact/near-duplicate check với dev/test;
- positive có thể được một retriever đóng băng thu hồi trong candidate budget hợp lý;
- mẫu audit phân tầng không phát hiện lỗi phạm vi hoặc hiệu lực.

Việc lọc dùng một frozen retriever, không dùng checkpoint đang huấn luyện, để tránh vừa chọn dữ liệu vừa đánh giá bằng cùng mô hình [40].

### 4.6.2. Typed hard negatives và false-negative guard

Mỗi query giữ toàn bộ known positives và tối đa bảy explicit negatives:

| Loại negative | Số khởi tạo | Cách chọn |
|---|---:|---|
| `TEMPORAL_SIBLING` | 2 | Cùng `provision_identity` nhưng sai version, chưa hiệu lực, hết hiệu lực hoặc không thỏa transition condition |
| `STRUCTURAL_SIBLING` | 2 | Khoản/Điểm lân cận hoặc cùng văn bản nhưng khác chủ thể, điều kiện, ngoại lệ hay phạm vi |
| `SEMANTIC_SEMI_HARD` | 2 | Candidate BM25/BGE-M3 top-100 sau khi loại mọi known positive |
| `RELATIONAL_NEAR_MISS` | 1 | Quy phạm gần trong graph nhưng không nằm trên bất kỳ alternative evidence path hợp lệ nào |

Temporal negative chỉ được tạo từ interval/Action `VERIFIED`. Miner loại toàn bộ positive sets, descendant/ancestor cần thiết, definition/guidance bắt buộc và alternative evidence paths trước khi gán negative. Các candidate còn mơ hồ được đưa vào audit, không ép thành negative. Trong batch, mọi positive khác của cùng query cũng được mask để tránh false negative; điều này đặc biệt cần thiết vì DRILL có câu hỏi yêu cầu nhiều Điều [39].

Main run dùng **static mining** bằng BGE-M3 đóng băng trên top-100 sau khi khóa snapshot. Pool candidate, model revision và hash index được lưu trong manifest để ba seed nhận cùng không gian negative. Một phép thử `refresh-once` được phép trên dev: train một epoch từ static pool, mine lại đúng một lần, rồi huấn luyện lại từ cùng base checkpoint và cùng số query exposures; không tiếp tục từ checkpoint đã dùng để mine. Chỉ giữ refreshed pool nếu audit precision của negative đạt ngưỡng đã khóa, span-grounded Complete-Evidence Recall@50 tăng và pairwise temporal discrimination không giảm. Không dùng per-step dynamic mining vì vừa tốn tài nguyên vừa làm thay đổi dữ liệu giữa các seed. Trong ablation bỏ một negative type, số negative được giữ cố định bằng type còn lại để không trộn hiệu ứng loại negative với hiệu ứng kích thước candidate set.

Biểu diễn đầu vào:

```text
Query:   [QUESTION] ... [LEGAL_AS_OF] ... [CASE_FACTS] ...
Passage: [DOCUMENT] ... [STRUCTURE] ... [VALIDITY] ... [TEXT] ...
```

Metadata thời gian giúp encoder học phân biệt các temporal siblings, nhưng không thay thế hard filter trong production.

### 4.6.3. Batch construction và multi-positive mask

Với câu hỏi có nhiều alternative gold evidence sets $\mathcal{G}_q$, mỗi query occurrence chọn một tập $A\in\mathcal{G}_q$; các phần tử của $A$ là positives bắt buộc trong occurrence đó. Evidence thuộc alternative set khác không bị ép thành positive nhưng luôn được mask, không bao giờ trở thành negative. In-batch document $d$ chỉ được dùng làm negative cho $q$ khi:

$$
SafeNeg(q,d)=VERIFIED\_NEGATIVE
\land d\notin\bigcup_{A\in\mathcal{G}_q}A
\land d\notin Protected(q),
$$

trong đó `Protected(q)` gồm ancestor/descendant cần thiết, definition/guidance bắt buộc, endpoint trên alternative verified paths và mọi candidate có trạng thái `UNKNOWN/CONFLICT`. Batch loại trùng `version_id` và dùng dynamic padding/length bucketing; query được encode một lần, passage matrix gồm positive set và explicit negatives đã lấy từ pool bảy phần tử. Cấu hình khởi tạo lấy ba negative cho mỗi occurrence — một temporal, một structural và một semantic/relational negative luân phiên — để không phải mã hóa cả bảy ở mọi step.

Contrastive batch logic khởi tạo gồm tám query occurrences trên mỗi device. `CachedMultipleNegativesRankingLoss`/GradCache mã hóa batch logic theo cached mini-batch 1–2, nhờ đó tập negative không bị giới hạn bởi activation memory của một forward pass [53]. Gradient accumulation tám bước tạo per-device optimizer batch 64 query occurrences; global optimizer batch bằng giá trị này nhân `world_size`. Accumulation **không** tự làm passage của các micro-batch trước thành in-batch negatives; số valid negatives/query phải được log riêng. Stock CachedMNRL chưa thực hiện positive-averaged loss và mask ở trên. Vì vậy final P1 dùng score mask trong cached loss; một prototype chỉ xoay một positive qua các epoch phải được ghi là single-positive pilot, không được báo cáo như implementation đầy đủ của phương pháp.

Cached loss thực hiện một lượt encode không graph rồi replay forward để backpropagate. Vì transformer và LoRA đều có dropout, custom implementation phải capture/restore RNG state cho từng cached mini-batch để lượt replay dùng đúng mask; nếu không, cached gradient không còn tương ứng với embedding đã dùng tính loss. Test tối thiểu so gradient/loss của cached và non-cached path trên một batch nhỏ với cùng seed trong tolerance đã khóa; không cho phép “sửa” sai khác bằng cách tắt assertion. Nếu thư viện không bảo toàn RNG, dropout phải được đặt 0 cho cả pilot và final run thay vì giữ `0,05` chỉ trên danh nghĩa.

### 4.6.4. Mục tiêu tối ưu và cấu hình huấn luyện

Với tập positive `P_q` và negative `N_q`, dùng positive-averaged InfoNCE:

$$
\mathcal{L}(q)=
-\frac{1}{|P_q|}
\sum_{p\in P_q}
\log
\frac{\exp(s(q,p)/\tau)}
{\exp(s(q,p)/\tau)+
\sum_{n\in N_q}\exp(s(q,n)/\tau)}
$$

Loss được tính riêng rồi lấy trung bình trên từng positive, vì tổng xác suất positive có thể bị chi phối bởi một căn cứ dễ và không phù hợp mục tiêu lấy đủ evidence. Mọi positive khác của `q` bị mask khỏi tập negative. Đây là mở rộng tối thiểu từ Multiple Negatives Ranking Loss để hỗ trợ explicit/in-batch negatives và multi-article supervision [47]. Backbone khởi tạo là `BAAI/bge-m3`: model hỗ trợ hơn 100 ngôn ngữ, văn bản đến 8.192 token và có dense/sparse/multi-vector capability [45]. P1 chỉ tối ưu shared encoder theo dense CLS output; sparse/multi-vector losses và heads không được huấn luyện hoặc dùng trong index P1, để không gộp thêm một thay đổi kiến trúc.

Cấu hình khởi tạo dùng cosine similarity trên CLS embedding đã L2-normalize, $\tau=0{,}05$ (`scale=20`), AdamW, warmup `5%`, tối đa ba epoch và early stopping theo dev span-grounded Complete-Evidence Recall@50. `0,02` — mặc định của BGE fine-tuning — là giá trị dev candidate duy nhất còn lại [54]. Learning rate khởi tạo là `1e-5` cho full-parameter pilot và `2e-5` cho LoRA; chỉ tăng LoRA lên `5e-5` nếu loss/gradient audit cho thấy underfitting. Chiều dài pilot là `L_query=128`, `L_passage=384`, sau đó chỉ tăng đến 256/512 khi token-coverage tăng đáng kể và resource gate vẫn đạt. Input dùng literal như `[LEGAL_AS_OF]`, không thêm special token ngẫu nhiên vào vocabulary đã đóng băng.

Trên T4, training dùng FP16, `bf16=false`, `tf32=false`, dynamic padding và fixed data order giữa các cấu hình. Với LoRA + GradCache, gradient checkpointing chỉ bật khi peak reserved vượt 90% hoặc OOM; với full fine-tune, bật từ đầu. Mỗi run lưu peak allocated/reserved VRAM, tokens/s, valid negatives/query, loss, gradient norm, model/tokenizer revision, adapter config, matched-module list, seed, data/index hash và hardware image. Final checkpoint chạy ba seed và báo cáo mean±standard deviation.

### 4.6.5. Chiến lược cập nhật tham số và resource gate

BGE-M3 có kiến trúc XLM-R 24 lớp, hidden size 1.024 và khoảng 568 triệu tham số; riêng word/position embedding chiếm khoảng 264 triệu tham số [45], [50]. Với mixed-precision AdamW, full fine-tune cần khoảng 9,1–10,2 GB model/gradient/optimizer state trước activation và CUDA workspace. Vì một training occurrence còn phải mã hóa query, positive và hard negatives, full fine-tune trên mỗi GPU 16 GB là cấu hình biên, không được mặc định là khả thi chỉ từ kích thước checkpoint.

P1 mặc định dùng LoRA `FEATURE_EXTRACTION`, `r=32`, `alpha=64`, dropout `0,05`, bias `none`, giữ CLS pooling và L2 normalization [52]. Adapter chỉ gắn vào đúng sáu linear transformations của mỗi XLM-R block: `attention.self.{query,key,value}`, `attention.output.dense`, `intermediate.dense` và `output.dense`; implementation phải assert đúng 144 modules. Cấu hình này có 14.155.776 tham số trainable (khoảng 2,49% toàn model); `r=16` có 7.077.888 tham số và là candidate tiết kiệm. Không target suffix `dense` mơ hồ, pooler hoặc sparse/ColBERT head không dùng. LoRA cho embedding đã có đối chứng gần full fine-tune trong Sentence Transformers, nhưng bằng chứng không thuộc BGE-M3/pháp luật Việt Nam nên chỉ là cơ sở cho pilot, không phải giả định kết quả [51]. Nghiên cứu compute-optimal embedding cũng cho thấy full fine-tune và LoRA có miền ngân sách tối ưu khác nhau, song dùng decoder-only backbone; do đó đề tài vẫn chọn bằng dev protocol [59].

Pilot dùng 10% train phân tầng, cùng seed/data order/query exposures và tối thiểu 500 optimizer steps để so LoRA `r=16`, `r=32` và full fine-tune. Cấu hình bị loại nếu OOM, NaN/Inf, gradient adapter bằng 0, peak reserved VRAM vượt 90% `total_memory` được probe tại runtime, save/load làm thay đổi fixture embedding hoặc thời gian dự phóng vượt tám giờ cho một resumable run. Trong các cấu hình khả thi, chọn span-grounded Complete-Evidence Recall@50 cao nhất với điều kiện Article-normalized Recall@50 và pairwise temporal discrimination không giảm; nếu chênh lệch dưới một điểm phần trăm hoặc paired-bootstrap 95% CI trên dev chứa 0 thì chọn cấu hình ít VRAM/wall-time hơn. Lựa chọn được khóa trước sealed test và trở thành **một P1 duy nhất**, không tạo hệ thống so sánh thứ tư. Full fine-tune chỉ thay LoRA khi qua gate và cải thiện dev có ý nghĩa thực dụng; QLoRA chỉ là fallback nếu FP16 LoRA vẫn OOM sau cached mini-batch 1, cap chiều dài và checkpointing. QLoRA bổ sung nhiễu lượng tử hóa cần được đo lại bằng Recall, top-k overlap và temporal-pair ordering; tài liệu [58] chỉ chứng minh cơ chế/hỗ trợ phần cứng, không chứng minh tương đương retrieval cho BGE-M3.

Adapter được merge hoặc load cố định cho inference; mỗi checkpoint P1 phải mã hóa lại toàn corpus và sinh index hash mới, không tái sử dụng dense index của C1. Reranker vẫn đóng băng trong toàn bộ pilot và main runs.

Reranker được giữ nguyên trong B0/C1/P1. Ngoài chế độ end-to-end an toàn có hard filter, P1 được đánh giá thêm trên **temporal-contrast diagnostic**: correct version và obsolete/future sibling cùng nằm trong candidate set, hard filter tạm tắt chỉ trong diagnostic, đo tỷ lệ `score(correct)>score(wrong)` và margin điểm. P1 được so trực tiếp với C1, `P1-no-temporal-neg` và cặp query trước/sau mốc sửa đổi. Chỉ diagnostic này được dùng để quy tác động cho temporal contrastive signal; Correct-Version end-to-end chủ yếu kiểm tra eligibility/filter và không đủ để chứng minh retriever đã học thời gian. Việc tắt filter không được đề xuất cho hệ thống thật.

## 4.7. Sinh câu trả lời, canonical citation và verification

Generator tham chiếu là `Qwen3-8B-AWQ` 4-bit cố định cho cả ba hệ thống. Bản gốc có 8,2 tỷ tham số và context gốc 32.768 token; riêng checkpoint AWQ chính thức khoảng 6,11 GB, phù hợp inference trên một T4 16 GB hơn bản BF16 nhưng không hàm ý chất lượng đã tối ưu cho pháp luật Việt Nam [49], [57]. Context thực nghiệm được cap 8.192 token, batch 1 và generator chạy tách pha sau khi đã lưu `EvidencePacket`; không đặt đồng thời generator, retriever và reranker vào cùng một GPU. Model revision, quantization, prompt, thinking mode, decoding config và seed được khóa trước test. Generator không được fine-tune.

Generator không nhận danh sách tài liệu tùy ý mà nhận `EvidencePacket` và phải xuất schema:

```text
Claim {
  claim_id
  claim_type: RULE | APPLICATION | CONCLUSION | LIMITATION
  text
  evidence_ids[]
  case_fact_ids[]
  depends_on[]
}
```

Quy trình gồm:

1. **Sufficiency check:** đối chiếu query plan với evidence roles; thiếu thời gian, tình tiết hoặc evidence tạo status phù hợp trước khi sinh.
2. **Claim planning:** mọi `RULE`, `APPLICATION` và `CONCLUSION` phải có evidence ID; application claim còn phải chỉ ra case facts đã dùng.
3. **Canonical citation:** generator chỉ chọn ID. Renderer lấy tên/số văn bản, Điều/Khoản/Điểm, interval và URL từ corpus; model không tự viết citation.
4. **Deterministic verification:** kiểm tra ID thuộc packet, version eligible, locator tồn tại, relation path hợp lệ và các số/ngày trong claim không mâu thuẫn với evidence.
5. **Semantic verification:** NLI/cross-encoder chỉ là verifier hỗ trợ cho claim–evidence support; threshold được hiệu chỉnh trên dev claim–evidence luật lao động do người đánh giá xác nhận.
6. **Repair/abstention:** chỉ sửa claim lỗi một lần với cùng evidence. Verifier không tự search hoặc gắn nguồn mới. Nếu vẫn không đạt, bỏ claim hoặc trả `INSUFFICIENT_EVIDENCE`.
7. **Rendering:** câu trả lời cuối chỉ ghép các claim đã qua kiểm tra và hiển thị `legal_as_of`, canonical citations, evidence path cùng cảnh báo bất định nếu có.

ViLegalNLI [41] không được dùng như cổng duy nhất vì nhãn binary không biểu diễn temporal validity hoặc sufficiency đa văn bản. Hơn nữa, audit snapshot cục bộ phát hiện 148/150 dòng validation trùng chính xác train. Nếu sử dụng, dữ liệu phải được deduplicate và group-split lại theo `context`, chỉ làm warm-start; kết quả trên split validation tải về không được báo cáo.

Thiết kế này là retrieve-then-generate có ràng buộc claim, không phải post-hoc attribution. Citation renderer loại lỗi bịa số hiệu; verifier xử lý support; temporal guard xử lý đúng version. Ba cơ chế được đo riêng thay vì gộp thành một điểm “hallucination”.

## 4.8. Thiết kế thực nghiệm và đánh giá

### 4.8.1. So sánh chính và ablation

Ba so sánh chính dùng đúng thiết lập tại Mục 2.7. B0 index mỗi Article version như một logical unit được phủ đầy đủ bằng structure-blind windows; mọi version lịch sử đều có thể được truy xuất, nhưng interval, cấu trúc dưới Điều và graph bị ẩn khỏi thuật toán. Exact-reference của B0 ánh xạ locator tường minh về Article chứa nó, còn C1/P1 ánh xạ đến đúng provision unit. B0 và C1 dùng cùng checkpoint dense chưa fine-tune; P1 mới thay checkpoint này. Cả ba khóa cùng tokenizer/length cap, top-k logical units mỗi kênh, pre-rerank candidate budget, reranker limit và final context token budget; khác biệt granularity là chính yếu tố H1 cần đo. Vì vậy B0 không bị tước nội dung cần cho historical query hoặc bị truncate bất lợi, còn C1/P1 chỉ hơn ở cách biểu diễn và sử dụng ràng buộc. B0→C1 kiểm tra H1; C1→P1 kiểm tra H2. Để kiểm tra H3 mà không lẫn lỗi retrieval và generation, mô-đun sinh được chạy ở hai chế độ: **oracle evidence** dùng gold evidence và **end-to-end evidence** dùng output retriever.

Các ablation một-biến-mỗi-lần:

| Mã | Thay đổi so với hệ thống đầy đủ | Câu hỏi được kiểm chứng |
|---|---|---|
| `B0-truncate` | Chỉ giữ cửa sổ đầu thay exhaustive windows | Fixed truncation làm baseline yếu đi bao nhiêu trên Điều dài |
| `C1-no-pre-filter` | Lọc temporal sau top-k thay vì trước scoring | Pre-filter có ngăn gold bị rơi khỏi candidate pool hay không |
| `C1-no-graph` | Bỏ graph expansion | Graph đóng góp bao nhiêu cho inter-document/multi-hop |
| `C1-untyped-1hop` | Mở mọi edge một hop thay typed policy tối đa hai hop | Edge typing và hop policy có giảm nhiễu không |
| `C1-no-structure` | Bỏ ancestor header và unit Khoản/Điểm | Cấu trúc giúp phân biệt phạm vi đến đâu |
| `C1-topk` | Lấy top-k thay evidence-set coverage | Selector có cải thiện Complete-Evidence Recall/citation completeness không |
| `P1-semantic-only` | Bỏ structural, temporal và relational negatives | Domain adaptation thông thường so với typed negatives |
| `P1-no-temporal-neg` | Bỏ riêng temporal siblings; kết luận trên paired diagnostic không hard filter | Temporal contrastive signal có tác động độc lập không |
| `P1-no-synthetic` | Chỉ dùng query gold/seed | Lợi ích của aspect-guided synthetic queries |
| `P1-no-inbatch` | Chỉ giữ explicit negatives | Safe in-batch negatives đóng góp bao nhiêu ngoài typed pool |
| `P1-refresh1` | Mine lại đúng một lần theo protocol dev | Refresh có lợi hơn static pool đủ để bù chi phí hay không |
| `G0/G1/G2` | One-shot citation / claim+canonical citation / G1+verification | Đóng góp của ràng buộc sinh và verifier |

Không chạy full factorial vì không cần để trả lời ba giả thuyết chính. Các ablation dùng cùng split, candidate/context budget, model revision và seed set. Với ablation negative type, type bị bỏ được thay bằng negative an toàn từ type còn lại để tổng số negatives/query không đổi. `B0-truncate`, `P1-no-inbatch` và `P1-refresh1` là diagnostic runs; không tạo thêm mức hệ thống chính.

### 4.8.2. Chỉ số theo từng tầng

| Tầng | Chỉ số chính | Ý nghĩa lỗi được phát hiện |
|---|---|---|
| Query compiler | Intent macro-F1; exact/F1 cho date, legal reference và case-fact spans; unsupported-field rate | Có trích đúng trường từ câu hỏi và tránh tự sinh thời gian/tình tiết hay không |
| Eligibility evaluator | Accuracy theo predicate; boundary-date accuracy; `UNKNOWN` precision/recall | Rule chuyển tiếp có đánh giá đúng và biết dừng ngoài miền hỗ trợ hay không |
| First-stage retrieval | Article-normalized Recall@10/50/100, MRR@10, nDCG@10; native-granularity metrics báo riêng | Có thu hồi/xếp hạng evidence trên cùng không gian so sánh hay không |
| Evidence set | Article-normalized và span-grounded Complete-Evidence Recall@k; native provision exact/alternative-set match; macro-F2 tại cutoff dev | Có lấy đủ toàn bộ căn cứ thay vì chỉ một Điều gần nghĩa hay không |
| Role assignment | Role macro-F1, required-role recall | Có nhận ra đủ definition/exception/transition/guidance cần thiết hay không |
| Temporal | Correct-Version@1, temporal precision/recall, Wrong-Version@k, pairwise temporal discrimination | Chọn đúng version và chống obsolete/future sibling |
| Graph | Required-Path Recall, relation/Action F1, causal-chain completeness | Edge/path cần thiết có được lấy đúng và đủ hay không |
| Semantic verifier | Support precision/recall/F1, false-support acceptance rate, Brier/ECE | Verifier có chấp nhận claim không được nguồn hỗ trợ hoặc bị lệch calibration hay không |
| Answer | claim-level correctness/recall, Unsupported Claim Rate | Câu trả lời đúng và có căn cứ đến mức nào |
| Citation | correctness, completeness, canonical accuracy, Temporal Citation Validity | Citation hỗ trợ claim, đủ, đúng locator và đúng version hay không |
| Selective answer | Abstention F1, risk–coverage | Hệ thống có biết dừng ở mẫu thiếu thời gian/facts/evidence hay không |
| Hiệu năng | P50/P95 latency, candidate count, index size, trainable parameters, peak VRAM, tokens/s và wall-time/seed | Chi phí của từng cải tiến và khả năng tái lập trên tài nguyên giới hạn |

Mọi bảng **so sánh B0/C1/P1** trước hết ánh xạ hit và gold về `parent_article_version_id`, lấy max child score cho mỗi Article, sắp hạng lại rồi mới cắt top-k và tính Recall/MRR/nDCG cùng Article-normalized Complete-Evidence Recall. Native provision metrics của C1/P1 và window/span coverage của B0 được báo ở bảng thứ hai để phân tích granularity, không được dùng thay bảng chuẩn hóa. Ở tầng end-to-end, một evidence chỉ tính là usable khi text span thực sự đưa vào `EvidencePacket` phủ gold source span; việc lấy đúng Article nhưng chọn sai cửa sổ không được tính là lấy đủ căn cứ.

Với $\mathcal{G}_i^{A}$ là các alternative gold evidence sets đã ánh xạ về Article-version và $R_i^{A,k}$ là top-k đã chuẩn hóa:

$$
ArticleCompleteEvidenceRecall@k=
\frac{1}{N}\sum_{i=1}^{N}
\mathbb{1}\left[\exists A\in\mathcal{G}_i^{A}:\;A\subseteq R_i^{A,k}\right]
$$

Chỉ số này chỉ bằng 1 khi ít nhất một tập Article-version căn cứ hợp lệ được lấy đủ. Biến thể span-grounded giữ gold source spans và kiểm tra text thực tế trong packet, dùng cho evidence/answer quality. `Temporal Citation Validity` được tính trên citation đã xuất hiện trong answer, bằng tỷ lệ cited versions thỏa `Eligible(v,legal_as_of,case_facts)`; vì vậy nó không được thay thế bằng document-level status.

F2 được dùng ở selector vì legal retrieval ưu tiên recall và phù hợp protocol DRILL [39], nhưng không thay thế precision hoặc Complete-Evidence Recall. ROUGE-L/BERTScore chỉ là chỉ số phụ; đánh giá chính ở cấp claim và evidence vì similarity bề mặt không phát hiện sai version hoặc citation. Query compiler, eligibility evaluator, role assignment và semantic verifier được chấm trên tập dev/test gán nhãn riêng; mọi date/reference/fact không truy ngược được về input span đều tính là unsupported extraction. Threshold verifier ưu tiên giảm false-support acceptance và được khóa trên dev, không tối ưu trực tiếp trên câu trả lời test.

Kết quả được phân tầng tối thiểu theo `current-law`, `historical-version`, `transition`, `multi-hop`, `scope-confusion` và `insufficient-evidence`. Threshold, RRF weights, hop/node budget và các hệ số evidence selection chỉ được chọn trên dev. Test được chạy sau khi khóa cấu hình. Mỗi mô hình huấn luyện báo cáo ba seed; so sánh paired dùng bootstrap 95% confidence interval, và McNemar test cho các kết quả nhị phân như Correct-Version/answer correctness.

Toàn bộ test temporal/inter-document được hai thành viên gán nhãn độc lập; GVHD phân xử bất đồng. Báo cáo Cohen’s kappa cho nhãn nhị phân/phân loại và không dùng LLM judge làm nguồn gold duy nhất. Đánh giá thủ công câu trả lời dùng cùng một mẫu phân tầng ít nhất 100 câu cho mọi hệ thống, ẩn tên hệ thống và đảo thứ tự đáp án.

### 4.8.3. Kiểm thử faithfulness dựa trên perturbation

| Can thiệp | Hành vi mong đợi | Chỉ số |
|---|---|---|
| Xóa evidence duy nhất hỗ trợ claim | Claim biến mất, evidence thay thế hợp lệ được dùng hoặc hệ thống abstain | Evidence-deletion response |
| Tráo sang version hết/chưa hiệu lực có nội dung gần | Temporal guard từ chối version gây nhiễu | Obsolete-version resistance |
| Đổi `legal_as_of` qua mốc sửa đổi | Version, citation và kết luận đổi tương ứng | Temporal-pair accuracy |
| Chèn tài liệu không liên quan chứa cụm từ đáp án | Citation không chuyển sang tài liệu chèn | Adversarial citation rate |
| Chèn quy phạm gần nghĩa nhưng khác phạm vi/chủ thể | Selector/verifier không coi là căn cứ thay thế | Scope-confusion error |
| Bỏ toàn bộ context | Không trả lời chắc chắn từ parametric memory | No-context abstention |

Các phép thử này đánh giá hành vi nhạy với evidence, không được diễn giải là đã chứng minh đầy đủ quan hệ nhân quả bên trong generator [38].

## 4.9. Các giai đoạn triển khai, đầu vào và đầu ra

| Giai đoạn | Đầu vào | Xử lý/thuật toán | Đầu ra và quality gate | Công cụ dự kiến |
|---|---|---|---|---|
| 1. Khóa protocol | Processed snapshot, graph, benchmark draft | Freeze split theo version/action family; khóa metrics, run manifest, query-plan labels và temporal-rule fixtures | `snapshot_id`, split hash, test sealed; không có family leakage; mỗi predicate có boundary/`UNKNOWN` cases | Python, DuckDB/Parquet, JSON manifest |
| 2. Resource pilot | Train subset phân tầng, frozen dev, model revisions | Token profile; LoRA rank/full-FT gate; AWQ load/generation smoke test; đo VRAM/throughput/save-load | Khóa `L_query/L_passage`, update strategy, batch, generator context và run length; peak reserved ≤90% runtime `total_memory`; không dùng sealed test | PyTorch profiler, SentenceTransformers/PEFT, run manifest [51], [54], [57] |
| 3. Dựng B0 | Flat Article logical units và câu hỏi | Exhaustive structure-blind windows; BM25 + pretrained dense + RRF + fixed reranker | Baseline tái lập, không truncation; mỗi hit truy ngược được version/window nhưng B0 không dùng temporal metadata | BM25 implementation, SentenceTransformers/FlagEmbedding, NumPy hoặc FAISS [48] |
| 4. Dựng C1 | Version units, intervals, verified graph, query plan | Query compilation; hard eligibility; exact/BM25/dense; RRF; typed BFS; fixed cross-encoder; coverage selector | Báo cáo compiler/rule/role metrics; mọi normative evidence eligible; mọi graph hit có verified path; H1/ablation report | DuckDB filter, adjacency lists/recursive SQL, `bge-reranker-v2-m3` [46] |
| 5. Huấn luyện P1 | Train-only V/I/S samples và typed-negative pools | Masked cached multi-positive InfoNCE; selected LoRA/full-FT strategy; early stopping; three seeds | Checkpoint + model/data/index hash; save-load fixture pass; không leakage; H2/resource report | PyTorch, SentenceTransformers, PEFT/GradCache [51]–[54] |
| 6. Sinh và kiểm chứng | EvidencePacket, fixed generator, clean claim–evidence labels | Qwen3-8B-AWQ inference; claim planning, canonical renderer, deterministic/NLI verification, một repair pass | 100% citation ID tồn tại và đúng packet; báo cáo verifier precision/recall/calibration; unsupported claim bị loại/abstain | Transformers, Qwen3-8B-AWQ [49], [57], rule/date/number checks |
| 7. Đánh giá cuối | Frozen B0/C1/P1 và sealed test | Main comparisons, one-factor ablations, oracle/end-to-end QA, perturbation tests, error analysis | Metric table, confidence intervals, annotation agreement và failure taxonomy | IR metrics library + custom temporal/path/citation metrics |

### 4.9.1. Phân tích tính khả thi trên Kaggle

Kaggle công bố quota GPU khoảng 30 giờ/tuần và có thể thay đổi theo nhu cầu/tài nguyên. Tài liệu CLI hiện liệt kê P100/T4 nhưng cảnh báo P100 không chạy CUDA với default image PyTorch mới; vì vậy môi trường mục tiêu là T4 và notebook phải probe GPU, CUDA, RAM, disk cùng package versions ở đầu mỗi run [55]. Một T4 có 16 GB GDDR6 [56]. Nếu giao diện cấp T4×2, DDP tăng throughput nhưng mỗi process vẫn có một model replica; hai card không tạo thành 32 GB VRAM hợp nhất [60]. DDP chỉ đồng bộ gradient, không tự chia sẻ negatives. Main run mặc định dùng local cached batch trên mỗi GPU; chỉ bật cross-device negatives khi implementation có explicit all-gather, áp lại `SafeNeg`/multi-positive mask sau gather và vượt qua cached-vs-noncached parity test [54].

| Workload | Ước lượng bảo thủ | Phán quyết |
|---|---|---|
| ETL, temporal filter, BM25, adjacency graph | Chủ yếu CPU/RAM; không cần GraphDB | **Đủ**; tắt GPU trong pha này |
| BGE-M3 embedding/index | Model FP16 khoảng 1,14 GB; exact FP32 index là $N\times1024\times4$ byte, ngay cả 500.000 units cũng khoảng 1,91 GiB | **Đủ rõ ràng** trên một T4 |
| `bge-reranker-v2-m3` | Cùng lớp backbone khoảng 0,6B; rerank top-50/100 theo batch nhỏ | **Đủ rõ ràng**, chạy tách pha |
| P1 LoRA BGE-M3 | Static state ước lượng khoảng 1,3 GB với `r=32`; activation được khống chế bằng cached mini-batch và cap 384/512 token | **Đủ**; đây là phương án mặc định |
| P1 full fine-tune | Khoảng 9,1–10,2 GB state trước activation/workspace | **Có điều kiện**; chỉ giữ khi resource gate đạt |
| Qwen3-8B generation | BF16/FP16 không vừa an toàn trên 16 GB; AWQ 4-bit có checkpoint khoảng 6,11 GB | **Đủ cho inference** với batch 1, context ≤8.192; không fine-tune |
| Ba seed và ablations | Quota nổi, availability không có SLA | **Đủ nếu chia resumable runs qua nhiều tuần**; không hứa hoàn tất trong một quota week |

Mỗi job được thiết kế không quá tám giờ, checkpoint/resume, `save_total_limit=1`; corpus, model weights và mined-negative pool được gắn như immutable input để không phụ thuộc Internet runtime. Resource pilot còn phải load đúng AWQ revision, sinh thử EvidencePacket ở context 4.096/8.192 token và kiểm tra peak VRAM/schema trước khi khóa context cap. Retrieval/reranking tạo `EvidencePacket` trước, sau đó giải phóng GPU và mới chạy generator. Cách bố trí này đủ cho B0/C1/P1 và đánh giá chính, nhưng **không đủ để tái lập nguyên quy mô** pretraining 500.000 query của [40], vốn dùng TPU v4-8 và batch rất lớn; continual pretraining đó không thuộc phương pháp chính của đề tài.

Kết luận tài nguyên là **khả thi có điều kiện, không phải dư dả**: khi được cấp T4, B0, C1, P1-LoRA và Qwen3-8B-AWQ inference đều nằm trong ceiling; P1 full fine-tune là optional pilot. Nếu chỉ còn default P100 hiện tại, LoRA không tự giải quyết lỗi CUDA của image: run phải chờ T4, chuyển sang accelerator khác hoặc dùng một Pascal-compatible image/PyTorch build đã qua smoke test. Đây là điều kiện hạ tầng cần ghi trong risk log, không được báo cáo như model failure.

Reference implementation ưu tiên cấu phần tối thiểu: Parquet/DuckDB cho snapshot và filter; BM25; normalized embedding matrix với exact cosine hoặc FAISS khi cần tăng tốc; adjacency tables cho graph; PyTorch/Transformers cho model. Neo4j, distributed vector database và experiment server không phải dependency bắt buộc. Chỉ bổ sung chúng khi corpus/latency đo được vượt khả năng của implementation đơn máy; lựa chọn backend không làm thay đổi định nghĩa thuật toán hoặc protocol.

## 4.10. Điểm mới, lợi thế và giới hạn của phương pháp

Các đóng góp phương pháp dự kiến là:

1. **Constraint-first temporal legal retrieval:** truy xuất chỉ diễn ra trên provision versions đã giải quyết hiệu lực, kể cả điều kiện chuyển tiếp; graph endpoint cũng phải qua cùng phép kiểm tra.
2. **Typed contrastive retriever:** hard negatives được tạo từ sibling cấu trúc, sibling thời gian và near-miss liên văn bản, kèm false-negative guard và multi-positive loss.
3. **Evidence-set RAG có provenance:** kết quả là một tập quy phạm có vai trò và verified path, không phải top-k chunks rời rạc.
4. **Claim-bound canonical citation:** generator chọn ID thay vì tự viết căn cứ; citation được render và kiểm tra từ corpus, sau đó đánh giá bằng perturbation temporal/scope.
5. **Thiết kế thực nghiệm quy trách nhiệm được:** B0→C1→P1 cùng các oracle/diagnostic run tách lỗi dữ liệu, retrieval, graph, fine-tuning và generation.

Lợi thế so với flat RAG là version sai không thể được “cứu” bởi similarity cao; so với GraphRAG không temporal, endpoint hết hiệu lực không lọt vào normative evidence; so với generator fine-tuning, căn cứ và status có thể audit mà không phụ thuộc model nhớ luật; so với một pipeline chỉ báo cáo end-to-end score, từng đóng góp được kiểm chứng bằng ablation.

Phương pháp chính không bao gồm full legal ontology, GraphDB chuyên dụng, ColBERT/CoT-MAE, end-to-end RL hoặc SFT/DPO generator. Đây là chủ ý kiểm soát biến, không phải khẳng định các hướng đó vô ích. Chỉ nghiên cứu tiếp một nhánh khi P1 đã hoàn tất và error analysis cho thấy đúng bottleneck tương ứng: ColBERT khi first-stage ranking còn yếu, graph database khi traversal/scale không đạt yêu cầu, RL khi query compiler xác định thất bại có hệ thống, hoặc generator fine-tuning khi unsupported claims vẫn cao sau canonical citation và verification.

# TÀI LIỆU THAM KHẢO

[1] P. Lewis et al., “Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks,” *Advances in Neural Information Processing Systems 33*, 2020, pp. 9459–9474. [https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html](https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html)

[2] S. Robertson and H. Zaragoza, “The Probabilistic Relevance Framework: BM25 and Beyond,” *Foundations and Trends in Information Retrieval*, 2009. [https://doi.org/10.1561/1500000019](https://doi.org/10.1561/1500000019)

[3] V. Karpukhin et al., “Dense Passage Retrieval for Open-Domain Question Answering,” *Proceedings of EMNLP*, 2020, pp. 6769–6781. [https://doi.org/10.18653/v1/2020.emnlp-main.550](https://doi.org/10.18653/v1/2020.emnlp-main.550)

[4] G. V. Cormack, C. L. A. Clarke, and S. Büttcher, “Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods,” *Proceedings of SIGIR*, 2009, pp. 758–759. [https://doi.org/10.1145/1571941.1572114](https://doi.org/10.1145/1571941.1572114)

[5] T.-M. Nguyen et al., “VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering,” arXiv:2507.19995, 2025. [https://arxiv.org/abs/2507.19995](https://arxiv.org/abs/2507.19995)

[6] H. de Martim, “An Ontology-Driven Graph RAG for Legal Norms: A Hierarchical, Temporal, and Deterministic Approach,” *Legal Knowledge and Information Systems*, 2025. [https://doi.org/10.3233/FAIA251598](https://doi.org/10.3233/FAIA251598)

[7] V. R. Karna et al., “A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts,” *Applied Artificial Intelligence*, vol. 40, no. 1, 2026. [https://doi.org/10.1080/08839514.2026.2626097](https://doi.org/10.1080/08839514.2026.2626097)

[8] Quốc hội, Bộ luật Lao động số 45/2019/QH14, ban hành ngày 20/11/2019, hiệu lực từ ngày 01/01/2021. [https://vanban.chinhphu.vn/?pageid=27160&docid=198540](https://vanban.chinhphu.vn/?pageid=27160&docid=198540)

[9] Quốc hội, Luật Việc làm số 74/2025/QH15, ban hành ngày 16/06/2025, hiệu lực từ ngày 01/01/2026. [https://vanban.chinhphu.vn/?classid=1&docid=214560&pageid=27160&typegroupid=3](https://vanban.chinhphu.vn/?classid=1&docid=214560&pageid=27160&typegroupid=3)

[10] Quốc hội, Luật Bảo hiểm xã hội số 41/2024/QH15, ban hành ngày 29/06/2024, hiệu lực từ ngày 01/07/2025. [https://vanban.chinhphu.vn/?pageid=27160&docid=211199](https://vanban.chinhphu.vn/?pageid=27160&docid=211199)

[11] Bộ Tư pháp, “Công bố Bộ Pháp điển Việt Nam,” Cổng thông tin điện tử Pháp điển, 2024. [https://phapdien.moj.gov.vn/qt/tintuc/Pages/tin-hoat-dong.aspx?ItemID=199](https://phapdien.moj.gov.vn/qt/tintuc/Pages/tin-hoat-dong.aspx?ItemID=199)

[12] Bộ Tư pháp, Cơ sở dữ liệu quốc gia về pháp luật. [https://vbpl.vn/](https://vbpl.vn/)

[13] Văn phòng Chính phủ, Công báo điện tử nước Cộng hòa xã hội chủ nghĩa Việt Nam. [https://congbao.chinhphu.vn/](https://congbao.chinhphu.vn/)

[14] Bộ Tư pháp, “Hướng dẫn sử dụng Bộ pháp điển.” [https://phapdien.moj.gov.vn/qt/tintuc/Pages/huong-dan-su-dung-bo-phap-dien.aspx?ItemID=4](https://phapdien.moj.gov.vn/qt/tintuc/Pages/huong-dan-su-dung-bo-phap-dien.aspx?ItemID=4)

[15] Bộ Tư pháp, “Bộ Pháp điển điện tử — gói dữ liệu tra cứu.” [https://phapdien.moj.gov.vn/TraCuuPhapDien/Files/BoPhapDienDienTu.zip](https://phapdien.moj.gov.vn/TraCuuPhapDien/Files/BoPhapDienDienTu.zip)

[16] Quốc hội, Bộ luật Lao động số 45/2019/QH14, bản Công báo điện tử. [https://congbao.chinhphu.vn/van-ban/nghi-quyet-so-45-2019-qh14-30232.htm](https://congbao.chinhphu.vn/van-ban/nghi-quyet-so-45-2019-qh14-30232.htm)

[17] Quốc hội, Luật Việc làm số 74/2025/QH15, bản Công báo điện tử. [https://congbao.chinhphu.vn/van-ban/luat-so-74-2025-qh15-45562.htm](https://congbao.chinhphu.vn/van-ban/luat-so-74-2025-qh15-45562.htm)

[18] Bộ Tư pháp, “Bản ghi Luật Bảo hiểm xã hội số 41/2024/QH15,” API dữ liệu công khai của Cơ sở dữ liệu quốc gia về pháp luật, truy cập ngày 01/08/2026. [https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/175027](https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/175027)

[19] Văn phòng Quốc hội, Văn bản hợp nhất số 19/VBHN-VPQH ngày 12/02/2026 về Luật Bảo hiểm xã hội, bản Công báo điện tử. [https://congbaocdn.chinhphu.vn/180507251028987904/2026/3/5/468972-1772691642_v1_1772691941_signed.pdf](https://congbaocdn.chinhphu.vn/180507251028987904/2026/3/5/468972-1772691642_v1_1772691941_signed.pdf)

[20] Quốc hội, Luật Công đoàn số 50/2024/QH15, bản Công báo điện tử. [https://congbao.chinhphu.vn/van-ban/luat-so-50-2024-qh15-43589.htm](https://congbao.chinhphu.vn/van-ban/luat-so-50-2024-qh15-43589.htm)

[21] Quốc hội, Luật An toàn, vệ sinh lao động số 84/2015/QH13, bản Công báo điện tử. [https://congbao.chinhphu.vn/van-ban/luat-so-84-2015-qh13-15356.htm](https://congbao.chinhphu.vn/van-ban/luat-so-84-2015-qh13-15356.htm)

[22] Quốc hội, Luật Người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng số 69/2020/QH14, bản Công báo điện tử. [https://congbao.chinhphu.vn/van-ban/luat-so-69-2020-qh14-32699.htm](https://congbao.chinhphu.vn/van-ban/luat-so-69-2020-qh14-32699.htm)

[23] Quốc hội, Luật Giáo dục nghề nghiệp số 124/2025/QH15, Công báo điện tử. [https://congbao.chinhphu.vn/van-ban/luat-so-124-2025-qh15-468685.htm](https://congbao.chinhphu.vn/van-ban/luat-so-124-2025-qh15-468685.htm)

[24] `th1nhng0/vietnamese-legal-documents`, Hugging Face Datasets. [https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents](https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents)

[25] `WeDev-VLSP/legal-corpus` và `WeDev-VLSP/train`, Hugging Face Datasets. [https://huggingface.co/datasets/WeDev-VLSP/legal-corpus](https://huggingface.co/datasets/WeDev-VLSP/legal-corpus) ; [https://huggingface.co/datasets/WeDev-VLSP/train](https://huggingface.co/datasets/WeDev-VLSP/train)

[26] `nguyenlab/ALQAC`, Hugging Face Datasets. [https://huggingface.co/datasets/nguyenlab/ALQAC](https://huggingface.co/datasets/nguyenlab/ALQAC)

[27] `ntphuc149/ViLegalNLI`, Hugging Face Datasets. [https://huggingface.co/datasets/ntphuc149/ViLegalNLI](https://huggingface.co/datasets/ntphuc149/ViLegalNLI)

[28] `CMC-OPENAI/VLegal-Bench`, Hugging Face Datasets. [https://huggingface.co/datasets/CMC-OPENAI/VLegal-Bench](https://huggingface.co/datasets/CMC-OPENAI/VLegal-Bench)

[29] Chính phủ, Nghị định số 37/2025/NĐ-CP ngày 26/02/2025 quy định chức năng, nhiệm vụ, quyền hạn và cơ cấu tổ chức của Bộ Giáo dục và Đào tạo. [https://chinhphu.vn/?classid=1&docid=212917&pageid=27160](https://chinhphu.vn/?classid=1&docid=212917&pageid=27160)

[30] Bộ Lao động - Thương binh và Xã hội, “Danh mục văn bản quy phạm pháp luật còn hiệu lực thuộc lĩnh vực quản lý nhà nước của Bộ,” bản ký số lưu tại Cơ sở dữ liệu quốc gia về pháp luật. [https://vbpl.vn/TW/Lists/HHTDanhMuc/Attachments/645/1._%28b%E1%BA%A3n_cu%E1%BB%91i%29_Danh_muc_VB_con_hieu_luc_%28B%E1%BB%99_L%C4%90TBXH%29_%281%29.signed.pdf](https://vbpl.vn/TW/Lists/HHTDanhMuc/Attachments/645/1._%28b%E1%BA%A3n_cu%E1%BB%91i%29_Danh_muc_VB_con_hieu_luc_%28B%E1%BB%99_L%C4%90TBXH%29_%281%29.signed.pdf)

[31] Chính phủ, Nghị định số 12/2022/NĐ-CP ngày 17/01/2022 quy định xử phạt vi phạm hành chính trong lĩnh vực lao động, bảo hiểm xã hội và người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng. [https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-12-2022-nd-cp-36716.htm](https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-12-2022-nd-cp-36716.htm)

[32] Chính phủ, Nghị định số 283/2026/NĐ-CP ngày 15/07/2026 quy định xử phạt vi phạm hành chính trong lĩnh vực lao động, bảo hiểm xã hội và người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng, hiệu lực từ ngày 10/09/2026. [https://chinhphu.vn/?classid=1&docid=218871&orggroupid=2&pageid=27160](https://chinhphu.vn/?classid=1&docid=218871&orggroupid=2&pageid=27160)

[33] OASIS, “Akoma Ntoso Version 1.0 — Part 1: XML Vocabulary,” OASIS Standard, 2018. [https://docs.oasis-open.org/legaldocml/akn-core/v1.0/akn-core-v1.0-part1-vocabulary.html](https://docs.oasis-open.org/legaldocml/akn-core/v1.0/akn-core-v1.0-part1-vocabulary.html)

[34] Publications Office of the European Union, “European Legislation Identifier (ELI).” [https://op.europa.eu/en/web/eu-vocabularies/eli](https://op.europa.eu/en/web/eu-vocabularies/eli)

[35] W3C, “PROV-O: The PROV Ontology,” W3C Recommendation, 2013. [https://www.w3.org/TR/prov-o/](https://www.w3.org/TR/prov-o/)

[36] W. Fan et al., “Can LLMs Time Travel? Enhancing Temporal Consistency in Legal Agentic Search through Reinforcement Learning,” arXiv:2605.25920, 2026. [https://arxiv.org/abs/2605.25920](https://arxiv.org/abs/2605.25920)

[37] K. Q. Weidinger, S. T.Y.S.S, O. Ichim, and M. Grabmair, “AQuAECHR: Attributed Question Answering for European Court of Human Rights,” *Findings of ACL 2025*, pp. 1418–1447. [https://aclanthology.org/2025.findings-acl.74/](https://aclanthology.org/2025.findings-acl.74/)

[38] J. Wallat, M. Heuss, M. de Rijke, and A. Anand, “Correctness is not Faithfulness in RAG Attributions,” arXiv:2412.18004, 2024. [https://arxiv.org/abs/2412.18004](https://arxiv.org/abs/2412.18004)

[39] T.-H.-Y. Vuong et al., “DRILL Shared Task 2025: The Challenge of Deep Retrieval in the Expansive Legal Landscape,” *VNU Journal of Science: Computer Science and Communication Engineering*, 2026. [https://doi.org/10.25073/2588-1086/vnucsce.6463](https://doi.org/10.25073/2588-1086/vnucsce.6463)

[40] P. T. Son, N. D. Hieu, N. D. An, and D. V. Sang, “Improving Vietnamese Legal Document Retrieval Using Synthetic Data,” arXiv:2412.00657, 2024. [https://arxiv.org/abs/2412.00657](https://arxiv.org/abs/2412.00657)

[41] N. T.-H. Duong, M. N. Ho, T. V. Huynh, and K. V. Nguyen, “ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts,” arXiv:2605.00116, 2026. [https://arxiv.org/abs/2605.00116](https://arxiv.org/abs/2605.00116)

[42] K. Phan, X.-B. Le, and T. Quan, “SBV-LawGraph: A Hybrid RAG Approach Integrating Knowledge Graph for the State Bank of Vietnam Legal Documents,” 2026. [https://lexuanbach.github.io/publication/ACIIDS2026a.pdf](https://lexuanbach.github.io/publication/ACIIDS2026a.pdf)

[43] Chính phủ, Nghị định số 164/2025/NĐ-CP ngày 29/06/2025 quy định về giao dịch điện tử trong lĩnh vực bảo hiểm xã hội và Cơ sở dữ liệu quốc gia về bảo hiểm; đối chiếu metadata Chính phủ và trang Công báo điện tử. [https://vanban.chinhphu.vn/?classid=1&docid=214282&pageid=27160](https://vanban.chinhphu.vn/?classid=1&docid=214282&pageid=27160) ; [https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-164-2025-nd-cp-45316.htm](https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-164-2025-nd-cp-45316.htm)

[44] Y. Hu, L. Gan, W. Xiao, K. Kuang, and F. Wu, “Fine-tuning Large Language Models for Improving Factuality in Legal Question Answering,” *Proceedings of COLING 2025*, pp. 4410–4427. [https://aclanthology.org/2025.coling-main.298/](https://aclanthology.org/2025.coling-main.298/)

[45] J. Chen, S. Xiao, P. Zhang, K. Luo, D. Lian, and Z. Liu, “BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation,” arXiv:2402.03216, 2024. [https://arxiv.org/abs/2402.03216](https://arxiv.org/abs/2402.03216)

[46] Beijing Academy of Artificial Intelligence, “BAAI/bge-reranker-v2-m3 — Model Card,” Hugging Face, truy cập ngày 01/08/2026. [https://huggingface.co/BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3)

[47] Sentence Transformers, “Losses — MultipleNegativesRankingLoss,” documentation, truy cập ngày 01/08/2026. [https://www.sbert.net/docs/package_reference/sentence_transformer/losses.html](https://www.sbert.net/docs/package_reference/sentence_transformer/losses.html)

[48] M. Douze et al., “The Faiss Library,” arXiv:2401.08281, 2024. [https://arxiv.org/abs/2401.08281](https://arxiv.org/abs/2401.08281)

[49] Qwen Team, “Qwen3 Technical Report,” arXiv:2505.09388, 2025; “Qwen/Qwen3-8B — Model Card,” Hugging Face, truy cập ngày 01/08/2026. [https://arxiv.org/abs/2505.09388](https://arxiv.org/abs/2505.09388) ; [https://huggingface.co/Qwen/Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B)

[50] Beijing Academy of Artificial Intelligence, “BAAI/bge-m3 — XLM-R configuration,” Hugging Face, truy cập ngày 02/08/2026. [https://huggingface.co/BAAI/bge-m3/blob/main/config.json](https://huggingface.co/BAAI/bge-m3/blob/main/config.json)

[51] Sentence Transformers, “Training with PEFT Adapters,” documentation, truy cập ngày 02/08/2026. [https://www.sbert.net/examples/sentence_transformer/training/peft/README.html](https://www.sbert.net/examples/sentence_transformer/training/peft/README.html)

[52] E. J. Hu et al., “LoRA: Low-Rank Adaptation of Large Language Models,” *Proceedings of ICLR*, 2022. [https://arxiv.org/abs/2106.09685](https://arxiv.org/abs/2106.09685)

[53] L. Gao, Y. Zhang, J. Han, and J. Callan, “Scaling Deep Contrastive Learning Batch Size under Memory Limited Setup,” *Proceedings of RepL4NLP*, 2021. [https://arxiv.org/abs/2101.06983](https://arxiv.org/abs/2101.06983)

[54] FlagEmbedding, “Encoder-only M3 fine-tuning arguments and tutorial,” documentation, truy cập ngày 02/08/2026. [https://bge-model.com/API/finetune/embedder/encoder_only/m3/arguments.html](https://bge-model.com/API/finetune/embedder/encoder_only/m3/arguments.html) ; [https://bge-model.com/tutorial/7_Finetuning/7.1.2.html](https://bge-model.com/tutorial/7_Finetuning/7.1.2.html)

[55] Kaggle, “Efficient GPU Usage Tips”; Kaggle CLI, “Kernels: accelerator availability and P100 compatibility,” tài liệu chính thức, truy cập ngày 02/08/2026. [https://www.kaggle.com/docs/efficient-gpu-usage](https://www.kaggle.com/docs/efficient-gpu-usage) ; [https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md)

[56] NVIDIA, “NVIDIA T4 Tensor Core GPU — Datasheet,” 2019. [https://www.nvidia.com/content/dam/en-zz/Solutions/Data-Center/tesla-t4/t4-tensor-core-datasheet-951643.pdf](https://www.nvidia.com/content/dam/en-zz/Solutions/Data-Center/tesla-t4/t4-tensor-core-datasheet-951643.pdf)

[57] Qwen Team, “Qwen/Qwen3-8B-AWQ — Model Card and Files,” Hugging Face, truy cập ngày 02/08/2026. [https://huggingface.co/Qwen/Qwen3-8B-AWQ](https://huggingface.co/Qwen/Qwen3-8B-AWQ) ; [https://huggingface.co/Qwen/Qwen3-8B-AWQ/tree/main](https://huggingface.co/Qwen/Qwen3-8B-AWQ/tree/main)

[58] Hugging Face Transformers, “Bitsandbytes quantization,” documentation, truy cập ngày 02/08/2026. [https://huggingface.co/docs/transformers/quantization/bitsandbytes](https://huggingface.co/docs/transformers/quantization/bitsandbytes)

[59] A. Q. Jiang, A. Ziarko, B. Piotrowski, W. Li, M. Jamnik, and P. Miłoś, “Repurposing Language Models into Embedding Models: Finding the Compute-Optimal Recipe,” *Advances in Neural Information Processing Systems 37*, 2024. [https://proceedings.neurips.cc/paper_files/paper/2024/hash/707a2d58641b2192203b4bf4c532cfe1-Abstract-Conference.html](https://proceedings.neurips.cc/paper_files/paper/2024/hash/707a2d58641b2192203b4bf4c532cfe1-Abstract-Conference.html)

[60] PyTorch, “Getting Started with Distributed Data Parallel,” official tutorial, truy cập ngày 02/08/2026. [https://docs.pytorch.org/tutorials/intermediate/ddp_tutorial.html](https://docs.pytorch.org/tutorials/intermediate/ddp_tutorial.html)
