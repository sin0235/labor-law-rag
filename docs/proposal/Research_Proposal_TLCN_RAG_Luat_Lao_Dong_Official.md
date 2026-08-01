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

Về thời gian, giai đoạn đánh giá chính được xác định từ ngày 01/01/2013 đến ngày chốt snapshot corpus. Mốc này bao quát các thế hệ pháp luật quan trọng đối với bài toán, gồm Bộ luật Lao động năm 2012 và năm 2019, Luật Việc làm năm 2013 và năm 2025, Luật Bảo hiểm xã hội năm 2014 và năm 2024, cùng các văn bản hướng dẫn tương ứng. Những văn bản có hiệu lực trước ngày 01/01/2013 vẫn được thu thập khi chúng là tiền nhiệm trong chuỗi sửa đổi–thay thế, còn hiệu lực trong một phần giai đoạn nghiên cứu hoặc cần thiết để giải thích điều khoản chuyển tiếp. Mỗi snapshot và mỗi provision version được gắn ngày chốt dữ liệu, `valid_from`, `valid_to` và nguồn kiểm chứng.

Về nguồn dữ liệu, VBPL là nguồn thu thập chính cho toàn văn máy đọc, metadata và quan hệ ứng viên; Công báo điện tử được dùng để kiểm chứng publication trail và lưu bản phát hành chính thức; Bộ Pháp điển được dùng để đối chiếu cấu trúc và trạng thái quy phạm ở những đề mục có dữ liệu đầy đủ, đã được cập nhật. Không nguồn nào trong ba nguồn được mặc định là ground truth cho mọi trường dữ liệu. Hiệu lực và quan hệ pháp lý chỉ được xác lập sau khi đối soát điều khoản hiệu lực, văn bản sửa đổi và bằng chứng nguồn. Các dataset công khai như DRiLL, VLQA, ALQAC hoặc các corpus tổng hợp có thể được dùng làm dữ liệu seed, baseline hoặc external evaluation, nhưng không được dùng thay nguồn chính thức để kết luận hiệu lực pháp lý.

Về bài toán và sản phẩm, nghiên cứu giới hạn ở xây dựng corpus phiên bản hóa, retrieval ở cấp Điều/Khoản/Điểm, lựa chọn đúng phiên bản, mở rộng bằng chứng liên văn bản, fine-tune embedding/retriever, reranking, sinh câu trả lời có trích dẫn và xây dựng benchmark tiếng Việt. Đề tài không nghiên cứu dự đoán phán quyết, tự động giải quyết tranh chấp, thẩm định hợp đồng hoàn chỉnh hoặc cung cấp tư vấn pháp lý thay cho chuyên gia. Prototype chỉ nhằm hỗ trợ tra cứu và kiểm chứng trong phạm vi corpus đã công bố.

Tóm lại, một mẫu dữ liệu hoặc câu hỏi chỉ thuộc phạm vi đánh giá chính khi thỏa mãn đồng thời ba điều kiện: liên quan trực tiếp đến ít nhất một chế định lao động đã xác định; có căn cứ trong corpus trung ương được phiên bản hóa; và có thể gán thời điểm pháp lý cùng gold evidence ở cấp quy phạm. Ranh giới này giữ benchmark đủ rộng để đánh giá retrieval liên văn bản và theo thời gian, đồng thời bảo đảm kết quả có thể kiểm chứng và tái lập.

## 1.6. Ý nghĩa dự kiến

Về khoa học, đề tài cung cấp một thiết lập thực nghiệm để phân tích riêng tác động của cấu trúc quy phạm, quan hệ liên văn bản, hiệu lực thời gian và domain adaptation đối với Vietnamese Legal Retrieval. Việc sử dụng cùng corpus, benchmark và generator giữa các phương pháp giúp hạn chế biến nhiễu và cho phép quy chênh lệch kết quả về đúng thành phần được nghiên cứu.

Về tài nguyên, đề tài hướng tới một corpus pháp luật lao động có thể truy vết từ provision version về nguồn chính thức, cùng benchmark có `query_time`, exact citations và gold evidence paths. Các tài nguyên này tạo nền tảng cho những nghiên cứu tiếp theo về temporal legal retrieval, legal entailment và citation verification.

Về ứng dụng, prototype dự kiến trả lời câu hỏi kèm căn cứ pháp lý, thời điểm áp dụng và trạng thái xử lý khi chưa đủ bằng chứng hoặc thiếu thông tin thời gian. Hệ thống là sản phẩm nghiên cứu hỗ trợ tra cứu, không thay thế ý kiến của chuyên gia pháp lý.

# 2. MÔ TẢ BÀI TOÁN



## 2.1. Phát biểu bài toán tổng quát

Cho một câu hỏi pháp luật lao động bằng tiếng Việt `q`, thời điểm pháp lý cần xem xét `t`, thời điểm phát sinh sự kiện `e` nếu có, corpus pháp luật `D` và biểu diễn cấu trúc–liên văn bản–thời gian `G`, hệ thống cần truy xuất tập bằng chứng `E`, xác định đường provenance `P`, sinh câu trả lời `A` và trả về trạng thái xử lý `S`:

$$
F_{\theta}(q,t,e,D,G) \rightarrow (A,E,P,S)
$$

Trong đó:

- `D` chứa văn bản pháp luật gốc cùng metadata và source span;
- `G` chứa cấu trúc phân cấp, các provision identities, provision versions và quan hệ giữa chúng;
- `θ` là tham số của retriever/reranker, bao gồm retriever được fine-tune trong phương pháp chính;
- `E` là tập provision versions được chọn làm bằng chứng;
- `P` là đường liên kết từ câu trả lời đến bằng chứng và nguồn pháp lý;
- `S` là trạng thái như `ANSWERED`, `INSUFFICIENT_EVIDENCE` hoặc `NEED_TIME_CLARIFICATION`.

Một kết quả đúng phải đồng thời thỏa mãn bốn điều kiện:

1. **Relevant:** bằng chứng liên quan trực tiếp đến vấn đề được hỏi.
2. **Structurally appropriate:** bằng chứng được chọn ở cấp Điều/Khoản/Điểm phù hợp và giữ được ngữ cảnh phân cấp cần thiết.
3. **Relationally complete:** chuỗi bằng chứng bao gồm các quy phạm được dẫn chiếu hoặc văn bản hướng dẫn cần thiết.
4. **Temporally eligible:** phiên bản quy phạm có thể áp dụng tại `t`, đồng thời thỏa mãn điều kiện chuyển tiếp gắn với `e` nếu trường hợp pháp lý yêu cầu.

Với các trường hợp thông thường, hiệu lực của một provision version `v` có thể biểu diễn bằng khoảng nửa kín:

$$
Active(v,t)=1 \iff validfrom(v) \leq t < validto(v)
$$

Với phiên bản chưa xác định ngày kết thúc hiệu lực, `valid_to` được xem là dương vô cùng trong phép kiểm tra trên.

Tuy nhiên, `Active(v,t)` chưa đủ cho các quy định chuyển tiếp, hồi tố, tạm ngưng hiệu lực hoặc trường hợp phụ thuộc thời điểm phát sinh sự kiện. Vì vậy, đề tài sử dụng khái niệm tổng quát hơn:

$$
Eligible(v,t,e)=Active(v,t) \land TransitionSatisfied(v,t,e)
$$

Trong đó `TransitionSatisfied` được xác định bằng dữ liệu/rule đã được kiểm chứng cho từng nhóm trường hợp chuyển tiếp. Việc tách `query_time` và `event_time` giúp phân biệt thời điểm cần tra cứu pháp luật với thời điểm phát sinh sự kiện pháp lý.

## 2.2. Bài toán xây dựng corpus

Đầu vào của pha xây dựng corpus là các văn bản pháp luật chính thức thuộc phạm vi xác định tại Mục 1.5 cùng metadata, lịch sử và các văn bản có liên quan. Đầu ra là một snapshot corpus có provenance và các đối tượng chính sau:


| Đối tượng            | Nội dung chính                                                                  | Vai trò                          |
| -------------------- | ------------------------------------------------------------------------------- | -------------------------------- |
| `document`           | Số ký hiệu, loại văn bản, cơ quan ban hành, ngày ban hành, ngày hiệu lực, nguồn | Quản lý provenance cấp văn bản   |
| `provision_identity` | Định danh và đường cấu trúc Điều/Khoản/Điểm                                     | Biểu diễn vị trí pháp lý ổn định |
| `provision_version`  | Nội dung, `valid_from`, `valid_to`, source span, trạng thái kiểm chứng          | Đơn vị truy xuất theo thời gian  |
| `relation`           | Nguồn, đích, loại quan hệ, khoảng hiệu lực, căn cứ xác lập                      | Biểu diễn liên kết pháp lý       |


Các quan hệ trọng tâm gồm `REFERENCES`, `GUIDES`, `AMENDS`, `REPLACES` và `REPEALS`. Candidate relations có thể được phát hiện bằng metadata, rule/regex và mô hình hỗ trợ, nhưng relation dùng trong gold benchmark phải có source span và được kiểm chứng.

Việc tách `provision_identity` khỏi `provision_version` là yêu cầu cốt lõi. Một Điều hoặc Khoản có thể giữ cùng vị trí pháp lý nhưng thay đổi nội dung qua nhiều lần sửa đổi. Nếu mỗi vị trí chỉ được lưu thành một đoạn văn duy nhất, hệ thống không thể trả lời nhất quán cho các câu hỏi tại các thời điểm khác nhau.

## 2.3. Bài toán truy xuất bằng chứng

Với đầu vào trực tuyến tối thiểu `(q,t)`, retriever phải xếp hạng các provision versions theo mức độ phù hợp. `event_time` được bổ sung khi câu hỏi liên quan đến điều khoản chuyển tiếp. Quá trình truy xuất có thể sử dụng:

- sparse retrieval để nhận diện thuật ngữ và định danh pháp lý chính xác;
- dense retrieval để khớp các cách diễn đạt tương đương về ngữ nghĩa;
- fusion để kết hợp các ranked lists;
- structure-aware context để bảo toàn quan hệ Điều–Khoản–Điểm;
- graph expansion để lấy thêm quy phạm được dẫn chiếu hoặc hướng dẫn;
- temporal eligibility để loại hoặc hạ hạng phiên bản không phù hợp;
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
| `as_of_date`    | Thời điểm pháp lý được sử dụng                                     |
| `status`        | `ANSWERED`, `INSUFFICIENT_EVIDENCE` hoặc `NEED_TIME_CLARIFICATION` |


Nếu câu hỏi phụ thuộc thời gian nhưng không xác định được `query_time`, hệ thống phải yêu cầu làm rõ thay vì tự chọn phiên bản. Nếu evidence không đủ để hỗ trợ mệnh đề chính, hệ thống phải abstain thay vì tạo câu trả lời không có căn cứ.

## 2.6. Ví dụ minh họa

Xét câu hỏi: “Một hồ sơ hưởng bảo hiểm thất nghiệp được nộp trước ngày 01/01/2026 nhưng chưa được giải quyết khi Luật Việc làm mới có hiệu lực thì áp dụng quy định nào?”

Câu hỏi này không thể được giải quyết chỉ bằng cách truy xuất văn bản đang có hiệu lực tại ngày hệ thống trả lời. Hệ thống phải xác định ít nhất:

1. thời điểm nộp hồ sơ (`event_time`);
2. thời điểm pháp lý cần xem xét (`query_time`);
3. phiên bản Luật Việc làm tương ứng;
4. điều khoản hiệu lực và chuyển tiếp;
5. văn bản được dẫn chiếu hoặc hướng dẫn nếu cần.

Một retriever chỉ dựa trên semantic similarity có thể ưu tiên quy định mới vì nội dung gần câu hỏi và đang hiện hành. Retriever nhận biết thời gian phải giữ lại phiên bản và transition provision phù hợp với trạng thái của hồ sơ. Câu trả lời cuối cùng phải dẫn chính xác chuỗi căn cứ đã được sử dụng, thay vì chỉ nêu tên luật chung.

## 2.7. Thiết lập so sánh ở mức bài toán

Để kiểm chứng đóng góp theo từng tầng, nghiên cứu sử dụng ba hệ thống đại diện:


| Hệ thống                                     | Thành phần khái quát                                                                                                                    | Vai trò                                                     |
| -------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| **B0 — Flat hybrid RAG baseline**            | BM25 + dense retrieval + RRF ở cấp Điều; không graph; không temporal eligibility                                                        | Mốc so sánh cơ sở                                           |
| **C1 — Structure–graph–temporal comparator** | Cùng retriever nền của B0 nhưng truy xuất provision versions, sử dụng cấu trúc, graph expansion và temporal eligibility; chưa fine-tune | Làm rõ giá trị của corpus và retrieval có nhận biết pháp lý |
| **P1 — Full proposed method**                | C1 kết hợp retriever được fine-tune bằng hard negatives và reranking                                                                    | Phương pháp chính hướng tới kết quả tốt nhất                |


Ở giai đoạn này, B0 và C1 xác lập đối chứng tối thiểu cần thiết; thiết kế chi tiết của P1 sẽ được hoàn thiện sau pilot dữ liệu. Cả ba hệ thống sử dụng cùng snapshot corpus, benchmark, generator và protocol đánh giá để bảo đảm tính so sánh.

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
| Người lao động Việt Nam đi làm việc ở nước ngoài        | Luật số 72/2006/QH11; Luật số 69/2020/QH14 [22]                              | Nghị định số 112/2021/NĐ-CP, 372/2025/NĐ-CP và hướng dẫn trực tiếp                                                     | Giữ dữ liệu cấp phép và nghĩa vụ liên quan; loại quyết định xử lý từng doanh nghiệp khỏi corpus cốt lõi                                                       |
| Học nghề và giáo dục nghề nghiệp liên quan đến lao động | Luật Giáo dục nghề nghiệp số 74/2014/QH13; Luật số 124/2025/QH15 [23]        | Văn bản trực tiếp điều chỉnh học nghề, tập nghề, đào tạo lại hoặc kỹ năng nghề gắn với việc làm                        | Lưu toàn văn văn bản trụ cột để bảo toàn ngữ cảnh, nhưng chỉ index các quy phạm trực tiếp thuộc phạm vi nghiên cứu và các quy phạm biên cần cho evidence path |


Danh mục trên là seed catalog, không phải danh mục đóng. Cụm “pháp luật lao động” trong đề tài được xác định theo nội dung quy phạm và đường quan hệ pháp lý, không chỉ theo tên luật, trường lĩnh vực hoặc cơ quan quản lý. Điều này cần thiết vì luật mới có thể sửa Bộ luật Lao động dù tên luật thuộc một miền khác, và việc sắp xếp lại cơ quan nhà nước làm thay đổi nơi công bố/quản lý hồ sơ. Khi tìm kiếm phải dùng đồng thời số, ký hiệu; biến thể tên; toàn văn; cơ quan cũ và mới; danh mục văn bản còn hiệu lực theo từng thời kỳ; cùng incoming/outgoing relations.

## 3.4. Quy tắc mở rộng và lựa chọn corpus

Quy trình lựa chọn văn bản được cố định trước khi gán nhãn benchmark:

1. Khởi tạo bằng các thế hệ luật trụ cột trong Mục 3.3 và các văn bản tiền nhiệm còn hiệu lực trong hoặc cần cho giai đoạn từ 01/01/2013.
2. Mở rộng đệ quy theo các quan hệ làm thay đổi hiệu lực/nội dung: sửa đổi, bổ sung, thay thế, bãi bỏ, tạm ngưng, đình chỉ, đính chính và hợp nhất. Cả quan hệ đi và đến đều được kiểm tra.
3. Bổ sung văn bản quy định chi tiết/hướng dẫn có quy phạm cần thiết để trả lời câu hỏi; kiểm tra bằng điều khoản giao Chính phủ/Bộ trưởng quy định và điều khoản phạm vi của văn bản đích.
4. Mở rộng qua dẫn chiếu khi quy phạm đích là một phần bắt buộc của câu trả lời hoặc evidence path. Quan hệ “căn cứ” chung không tự động kéo toàn bộ văn bản đích vào index vì sẽ làm corpus lan sang mọi miền pháp luật.
5. Đối chiếu lại bằng tìm kiếm chính xác số, ký hiệu, tên biến thể và toàn văn trên VBPL, Công báo, Bộ Pháp điển và danh mục văn bản của cơ quan quản lý cũ/mới [30].
6. Chấp nhận ở cấp quy phạm: toàn bộ raw document được lưu để truy vết, nhưng chỉ `provision_version` thuộc phạm vi hoặc cần cho chuỗi căn cứ mới đi vào retrieval index chính.

Corpus cốt lõi chỉ gồm văn bản quy phạm pháp luật trung ương có phạm vi toàn quốc. Văn bản địa phương, dự thảo, tin giải thích, hỏi–đáp hành chính, bản án, án lệ, hợp đồng, quyết định cá biệt và văn bản nội bộ không được dùng làm quy phạm trả lời. Chúng chỉ có thể được lưu ngoài corpus để phân tích truy vấn, không được trộn với gold evidence.

## 3.5. Mô hình dữ liệu chuẩn hóa


| Đối tượng            | Trường tối thiểu                                                                                                         | Quy tắc chính                                                                                                                                                |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `source_artifact`    | `source`, `source_url`, `retrieved_at`, `media_type`, `byte_size`, `sha256`, `local_path`                                | Raw file bất biến; mỗi lần nguồn thay đổi tạo artifact mới                                                                                                   |
| `document`           | `document_key`, số/ký hiệu raw và normalized, loại, cơ quan, ngày ban hành, tiêu đề, source aliases                      | Không định danh bằng tiêu đề. Khóa được tạo từ số/ký hiệu chuẩn hóa, cơ quan, ngày ban hành và loại; giữ VBPL ID, Công báo ID/URL và mã nguồn khác như alias |
| `provision_identity` | `document_key`, đường Phần/Chương/Mục/Điều/Khoản/Điểm, nhãn raw                                                          | Giữ nguyên số/chữ được ban hành, kể cả Điều/Khoản chèn thêm; không đánh số lại để “làm sạch”                                                                 |
| `provision_version`  | `provision_identity`, nội dung chuẩn hóa, `valid_from`, `valid_to`, `content_hash`, `source_span`, `verification_status` | Một vị trí pháp lý có thể có nhiều phiên bản; khoảng hiệu lực dùng dạng nửa kín `[valid_from, valid_to)`                                                     |
| `relation`           | nguồn, đích, loại, `valid_from`, `valid_to`, `legal_basis`, `source_span`, provenance, trạng thái                        | Tách `CANDIDATE`, `VERIFIED`, `CONFLICT`, `REJECTED`; relation gold bắt buộc có căn cứ kiểm tra được                                                         |
| `source_assertion`   | nguồn, đối tượng, trường, giá trị, thời điểm lấy, artifact                                                               | Lưu riêng khẳng định của từng nguồn trước khi hợp nhất để không che mất mâu thuẫn                                                                            |
| `benchmark_item`     | câu hỏi, `query_time`, `event_time`, đáp án, gold versions, evidence path, annotator/adjudication                        | Chỉ lấy từ dữ liệu đã `VERIFIED`; dữ liệu tổng hợp không xuất hiện trong test gold                                                                           |


Các ngày `issue_date`, `publication_date`, `effective_from`, `effective_to`, `consolidation_date` và `retrieved_at` phải được lưu riêng. Trạng thái “hết hiệu lực một phần” không được gán một `effective_to` duy nhất cho toàn văn bản nếu các Điều/Khoản có lịch sử khác nhau. Chú thích của văn bản hợp nhất, tiêu đề, chữ ký và header/footer Công báo cũng phải tách khỏi normative text để tránh đưa provenance note vào embedding như nội dung quy phạm.

## 3.6. Đối soát hiệu lực và quan hệ pháp lý

Đề tài không áp dụng một thứ tự ưu tiên duy nhất cho mọi trường dữ liệu. Nguồn được chọn theo loại thông tin:

- nội dung đã công bố và publication trail: ưu tiên PDF Công báo/bản gốc có xác thực;
- nội dung máy đọc: dùng HTML/DOC của VBPL sau khi so sánh với bản phát hành;
- cấu trúc và nhóm quy phạm: dùng cấu trúc văn bản gốc, đối chiếu mã/cây Pháp điển ở đề mục đã cập nhật;
- hiệu lực và sửa đổi: xác lập từ điều khoản hiệu lực, điều khoản sửa đổi/bãi bỏ, ghi chú văn bản hợp nhất và lịch sử văn bản; metadata trạng thái chỉ là một assertion;
- quan hệ liên văn bản: chỉ nâng lên `VERIFIED` khi xác định được nguồn, đích, loại quan hệ và source span hoặc điều khoản làm căn cứ.

Nếu các nguồn mâu thuẫn, hệ thống giữ nguyên các `source_assertion`, gắn `CONFLICT`, ghi lý do và đưa vào hàng đợi thẩm tra. Không tạo `valid_to`, không loại văn bản khỏi index lịch sử và không đưa trường hợp đó vào benchmark gold trước khi giải quyết. Quyết định thủ công phải lưu người kiểm tra, thời điểm, căn cứ và artifact được dùng để có thể tái lập.

## 3.7. Kiểm soát chất lượng và phòng ngừa phát sinh

Các kiểm tra tối thiểu được thực hiện ở mỗi snapshot gồm:

- kiểm tra đủ tệp và checksum; phát hiện HTML lỗi, PDF/DOC thiếu hoặc source URL không còn truy cập được;
- so sánh số, ký hiệu, cơ quan, ngày và tiêu đề giữa ít nhất hai nguồn đối với văn bản trụ cột;
- kiểm tra thứ tự cấu trúc, Điều/Khoản/Điểm trùng hoặc khuyết, hậu tố như Điều 154a và nội dung bị dính header/footer;
- deduplicate relation theo nguồn–đích–loại–căn cứ, nhưng giữ các assertion khác nguồn;
- kiểm tra temporal consistency: `effective_from` không sau `effective_to`, phiên bản không chồng lấn nếu không có căn cứ và điều khoản chuyển tiếp không bị ép vào mô hình thời gian đơn giản;
- audit thủ công toàn bộ câu hỏi temporal/inter-document trong test set; dùng hai người gán nhãn và GVHD phân xử mẫu bất đồng quan trọng;
- ghi manifest gồm ngày chốt, phiên bản code/schema, số lượng văn bản/quy phạm/quan hệ, lỗi còn mở và hash của các tập dữ liệu;
- kiểm tra trùng lặp theo câu hỏi, quy phạm và họ phiên bản trước khi chia train/dev/test để tránh temporal leakage.

Các trang danh mục và API nội bộ của nguồn chính thức có thể thay đổi mà không báo trước. Vì vậy, bộ thu thập phải dựa trên artifact đã lưu và kiểm tra schema ở mỗi lần chạy; không hard-code giả định rằng một trường luôn tồn tại hoặc một endpoint giao diện là API ổn định. Proposal này chỉ xác lập dữ liệu và quy tắc; chi tiết crawler sẽ được triển khai tối thiểu sau khi chốt snapshot pilot.

## 3.8. Dataset thứ cấp dùng trong thực nghiệm


| Dataset                                              | Quyết định sử dụng                      | Vai trò và giới hạn                                                                                                                                                           |
| ---------------------------------------------------- | --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `th1nhng0/vietnamese-legal-documents` [24]           | **Sử dụng làm bootstrap**               | Khám phá văn bản và candidate relations; phải đối soát lại với nguồn chính thức, không dùng trực tiếp làm ground truth hiệu lực                                               |
| `WeDev-VLSP/legal-corpus` và `WeDev-VLSP/train` [25] | **Sử dụng**                             | Dựng B0/đối chứng retrieval và tạo dữ liệu bổ trợ; cần ánh xạ lại số hiệu, loại bỏ overlap với test chính và không coi `relevant_laws` là gold temporal                       |
| VLQA [5]                                             | **Sử dụng để so sánh ngoài miền chính** | Đánh giá khả năng legal retrieval/QA ở cấp Điều; không thay benchmark temporal–inter-document của đề tài                                                                      |
| `nguyenlab/ALQAC` [26]                               | **Sử dụng có điều kiện**                | Benchmark bổ sung nếu quyền truy cập và điều kiện sử dụng cho phép; không đưa vào bản phát hành công khai khi chưa rõ quyền phân phối                                         |
| `ntphuc149/ViLegalNLI` [27]                          | **Tùy chọn**                            | Dữ liệu phụ cho reranking/verification nếu pilot cho thấy có lợi; không phải thành phần bắt buộc của B0 hoặc C1                                                               |
| `CMC-OPENAI/VLegal-Bench` [28]                       | **Đánh giá ngoài bổ sung**              | Kiểm tra năng lực hiểu/suy luận của mô hình sinh; không dùng làm retrieval gold cho corpus lao động                                                                           |
| `ntphuc149/ViLegalText`                              | **Không dùng trong kế hoạch chính**     | Continual pretraining vượt khỏi câu hỏi nghiên cứu cốt lõi và không cần cho baseline RAG; chỉ xem xét nếu thí nghiệm sau chứng minh retriever thiếu dữ liệu miền nghiêm trọng |


Dữ liệu tổng hợp chỉ được tạo từ train split sau khi khóa benchmark. Các hard negatives theo phiên bản phải được chọn từ cùng `provision_identity` hoặc cùng vấn đề pháp lý nhưng sai thời điểm, đồng thời giữ nguồn tạo và rule lựa chọn. Mọi dữ liệu gated hoặc không tuyên bố license rõ ràng chỉ được dùng nội bộ theo điều kiện của chủ sở hữu.

## 3.9. Sản phẩm dữ liệu dự kiến

Kết quả của pha dữ liệu gồm: (1) manifest các nguồn và artifact chính thức; (2) corpus văn bản và quy phạm chuẩn hóa; (3) tập `provision_version` có khoảng hiệu lực; (4) graph quan hệ có provenance và trạng thái kiểm chứng; (5) retrieval index cho B0, C1 và P1; (6) train/dev/test cùng benchmark gold temporal–inter-document. Mỗi kết quả thực nghiệm phải chỉ rõ `snapshot_cutoff` và hash dữ liệu đã dùng. Việc công bố raw file hoặc bản sao dataset phụ thuộc điều khoản sử dụng của từng nguồn; nếu không được phép phân phối lại, đề tài công bố manifest, mã thu thập/chuyển đổi và định danh nguồn để tái lập thay vì đóng gói lại nội dung.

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