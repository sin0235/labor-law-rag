# RESEARCH PROPOSAL

## TIỂU LUẬN CHUYÊN NGÀNH

# NGHIÊN CỨU VÀ XÂY DỰNG HỆ THỐNG HỎI ĐÁP PHÁP LUẬT LAO ĐỘNG VIỆT NAM DỰA TRÊN RAG HỖ TRỢ PHÂN TÍCH CẤU TRÚC, LIÊN VĂN BẢN VÀ HIỆU LỰC THỜI GIAN

*Research and Development of a Vietnamese Labor-Law Question Answering System Using RAG to Support Structural, Cross-Document, and Temporal-Validity Analysis*

> Sinh viên thực hiện 1: TRẦN PHÚC TOÀN — Mã số sinh viên: 23110344
>
> Sinh viên thực hiện 2: PHAN ĐÌNH SÁNG — Mã số sinh viên: 23110303
>
> Chuyên ngành: Trí tuệ nhân tạo
>
> Giảng viên hướng dẫn: ThS. Đoàn Minh Trí

TP. Hồ Chí Minh, 2026

---

# 1. BÀI TOÁN NGHIÊN CỨU

## 1.1. Mô tả bài toán

Retrieval-Augmented Generation (RAG) kết hợp mô hình ngôn ngữ sinh với một kho tri thức ngoài mô hình: hệ thống truy xuất bằng chứng liên quan rồi sử dụng bằng chứng đó để tạo câu trả lời [1]. Cách tiếp cận này phù hợp với hỏi đáp pháp luật vì câu trả lời cần dựa trên văn bản có thể kiểm tra được. Tuy nhiên, văn bản pháp luật không phải tập hợp các đoạn độc lập. Một quy phạm được đặt trong cây Phần–Chương–Mục–Điều–Khoản–Điểm, có thể dẫn chiếu sang quy phạm khác và có thể thay đổi hiệu lực qua nhiều lần sửa đổi, thay thế hoặc bãi bỏ.

Đối với pháp luật lao động, một hệ thống chỉ tối ưu độ tương đồng ngữ nghĩa có thể tạo ra ba loại sai lệch chính:

1. **Sai cấp cấu trúc:** Hệ thống tìm đúng chủ đề hoặc đúng Điều nhưng lấy sai Khoản, Điểm, ngoại lệ hoặc phạm vi áp dụng.
2. **Thiếu căn cứ liên văn bản:** Hệ thống bỏ sót định nghĩa, quy định chi tiết, văn bản hướng dẫn hoặc quy phạm được dẫn chiếu trực tiếp.
3. **Sai phiên bản pháp luật:** Hệ thống sử dụng quy phạm chưa có hiệu lực hoặc đã hết hiệu lực tại thời điểm của sự kiện lao động.

Các sai lệch trên có thể đồng thời xuất hiện trong một câu hỏi. Chẳng hạn, khi người lao động chấm dứt hợp đồng lao động (HĐLĐ), việc trả lời có thể cần phối hợp quy định về căn cứ và thời điểm chấm dứt HĐLĐ, điều kiện hưởng bảo hiểm thất nghiệp (BHTN), thủ tục giải quyết hồ sơ và việc xác nhận quá trình đóng bảo hiểm xã hội (BHXH). Mỗi mắt xích có thể nằm ở một văn bản và một giai đoạn hiệu lực khác nhau.

Bài toán của đề tài là xây dựng hệ thống hỏi đáp có khả năng truy xuất đúng đơn vị quy phạm, tập hợp đủ chuỗi căn cứ liên văn bản, chọn đúng phiên bản theo thời gian và tạo câu trả lời gắn với bằng chứng có thể kiểm chứng. Đồ thị pháp lý hỗ trợ tìm đường giữa các quy phạm; nguồn văn bản chính thức và source span mới là căn cứ xác minh nội dung. Trường hợp hiệu lực, quan hệ hoặc dữ kiện chưa đủ phải dẫn đến yêu cầu làm rõ hoặc từ chối trả lời chắc chắn.

## 1.2. Phạm vi nghiên cứu

### 1.2.1. Quan hệ lao động theo vòng đời HĐLĐ

Phạm vi quan hệ lao động gồm:

- Giao kết và xác lập HĐLĐ;
- Thực hiện quyền và nghĩa vụ trực tiếp của người lao động và người sử dụng lao động;
- Sửa đổi và tạm hoãn thực hiện HĐLĐ;
- Mất việc và chấm dứt HĐLĐ;
- Quy phạm sửa đổi, thay thế, chuyển tiếp, quy định chi tiết và hướng dẫn trực tiếp cho các sự kiện trên.

### 1.2.2. BHTN gắn với mất việc và chấm dứt HĐLĐ

Phạm vi BHTN được tổ chức theo chuỗi sự kiện:

```text
Mất việc hoặc chấm dứt HĐLĐ
→ Xác định điều kiện hưởng BHTN
→ Nộp và giải quyết hồ sơ
→ Xác định mức và thời gian hưởng
→ Tạm dừng, tiếp tục hoặc chấm dứt hưởng
```

### 1.2.3. BHXH gắn với vòng đời HĐLĐ

Phạm vi BHXH gồm:

- Xác định đối tượng tham gia khi giao kết HĐLĐ;
- Trách nhiệm đóng của người lao động và người sử dụng lao động;
- Căn cứ và thời gian đóng trong quá trình thực hiện HĐLĐ;
- Ảnh hưởng của sửa đổi, tạm hoãn và chấm dứt HĐLĐ;
- Xác nhận, chốt và bảo lưu quá trình đóng sau khi quan hệ lao động kết thúc.

### 1.2.4. Phạm vi nguồn và thời gian

Corpus sử dụng văn bản quy phạm pháp luật do cơ quan trung ương ban hành, có phạm vi áp dụng toàn quốc và trực tiếp điều chỉnh ba cụm nội dung trên. Giai đoạn đánh giá bắt đầu từ ngày 01/01/2013 và kết thúc tại `snapshot_cutoff`. Corpus chứa văn bản tiền nhiệm còn hiệu lực trong giai đoạn này, văn bản sửa đổi, văn bản quy định chi tiết và điều khoản chuyển tiếp cần thiết để tái dựng lịch sử quy phạm.

Ranh giới domain được quyết định theo chức năng của từng Khoản/Điểm và căn cứ áp dụng, không theo tên văn bản hoặc từ khóa đứng riêng. Quy định tỷ lệ đóng vào quỹ ốm đau, thai sản, hưu trí hoặc tử tuất vẫn có thể thuộc nghĩa vụ BHXH theo HĐLĐ; điều kiện hưởng các chế độ đó không tự động thuộc phạm vi chính. Chẳng hạn, khoản 1 Điều 32 Luật BHXH 2024 [24] quy định tỷ lệ đóng từ tiền lương, còn khoản 2 quy định đóng BHXH tự nguyện từ thu nhập. Phải phân biệt hai chức năng này trước khi quyết định scope.

Một provision có thể hỗ trợ nhiều cụm qua evidence role và verified relation; nhãn domain chính không được làm mất căn cứ liên cụm. Không kế thừa domain từ toàn Điều xuống mọi node con: Điều 43 Nghị định 374/2025/NĐ-CP [22] vừa có quy định liên quan trợ cấp thôi việc/mất việc, vừa có khoản sửa quy định đầu tư quỹ và khoản chuyển tiếp về hồ sơ. Quy phạm ngoài phạm vi chính chỉ vào Tầng B khi có đường căn cứ trực tiếp cần thiết đã xác minh.

## 1.3. Đối tượng nghiên cứu

Đề tài nghiên cứu bốn nhóm đối tượng liên kết với nhau:

1. **Quy phạm pháp luật và phiên bản quy phạm** ở cấp Điều, Khoản, Điểm trong phạm vi đã xác định.
2. **Quan hệ cấu trúc, liên văn bản và thời gian** giữa văn bản, quy phạm, phiên bản và sự kiện lập pháp.
3. **Câu hỏi pháp luật lao động tiếng Việt** có thời điểm pháp lý, khoảng lịch sử và dữ kiện về sự kiện HĐLĐ, BHTN hoặc BHXH.
4. **Hệ thống RAG và kết quả của hệ thống**, gồm bằng chứng truy xuất, evidence path, claim, citation, trạng thái trả lời và lý do từ chối.

## 1.4. Câu hỏi và giả thuyết nghiên cứu

Đề tài đặt ra ba câu hỏi nghiên cứu:

- **RQ1:** Biểu diễn và truy xuất nhận biết cấu trúc–liên văn bản–thời gian có cải thiện khả năng lấy đủ căn cứ đúng phiên bản so với flat hybrid RAG hay không?
- **RQ2:** Contrastive fine-tuning với bốn nhóm hard negative có cải thiện retrieval so với cùng kiến trúc nhưng dùng dense retriever chưa fine-tune hay không?
- **RQ3:** Claim planning, canonical citation và verification có giảm unsupported claim và citation sai phiên bản so với one-shot generation hay không?

Ba giả thuyết tương ứng là:

- **H1 — Legal-aware retrieval stack:** Hệ thống có cấu trúc, graph và temporal eligibility cải thiện Correct-Version@1, temporal precision và Complete-Evidence Recall so với flat hybrid RAG, đặc biệt trên câu hỏi lịch sử, chuyển tiếp và liên văn bản.
- **H2 — Retriever adaptation:** Bi-encoder được contrastive fine-tuning bằng semantic, structural, relational và temporal hard negatives cải thiện Recall@k và macro-F2 so với bi-encoder chưa fine-tune trong cùng pipeline.
- **H3 — Grounded answer:** Claim planning, canonical citation và verification làm giảm Unsupported Claim Rate và citation sai phiên bản; sự đánh đổi được đo bằng coverage và abstention.

## 1.5. Mục tiêu và đóng góp dự kiến

Đề tài hướng tới các mục tiêu và đóng góp sau:

1. Xây dựng corpus pháp luật về vòng đời HĐLĐ được chuẩn hóa ở cấp quy phạm, có provenance, phiên bản, khoảng hiệu lực và quan hệ liên văn bản.
2. Xây dựng đồ thị pháp lý có kiểu, biểu diễn đầy đủ node, edge và property để hỗ trợ truy xuất nhiều bước có kiểm soát.
3. Đề xuất pipeline retrieval áp dụng temporal eligibility trước scoring, kết hợp exact-reference, BM25, dense retrieval, RRF, graph expansion, reranking và evidence-set selection.
4. Thích nghi bi-encoder bằng contrastive fine-tuning với bốn nhóm hard negative đặc thù cho văn bản pháp luật.
5. Xây dựng cơ chế sinh câu trả lời gắn claim với evidence ID, render citation từ corpus và từ chối khi không đủ căn cứ.
6. Xây dựng benchmark và protocol so sánh B0–C1–P1, 12 ablation và sáu perturbation để đánh giá riêng đóng góp của từng nhóm cơ chế.

## 1.6. Ví dụ xuyên suốt

Xét câu hỏi: “Người lao động chấm dứt HĐLĐ và nộp hồ sơ hưởng BHTN trước ngày 01/01/2026 nhưng hồ sơ chưa được giải quyết khi Luật Việc làm mới có hiệu lực thì áp dụng quy định nào?”

Hệ thống phải nhận diện ngày chấm dứt HĐLĐ, ngày nộp hồ sơ và thời điểm cần đánh giá; truy xuất quy định về chấm dứt HĐLĐ, đúng thế hệ quy định BHTN, văn bản hướng dẫn và điều khoản chuyển tiếp. Nếu tình trạng xử lý hồ sơ là dữ kiện quyết định nhưng câu hỏi không cung cấp, hệ thống phải yêu cầu làm rõ. Nếu nguồn hiệu lực chưa được xác minh, hệ thống không được tự coi phiên bản mới nhất là căn cứ áp dụng.

Khoản 4 Điều 55 Luật Việc làm 2025 [17] và khoản 5 Điều 43 Nghị định 374/2025/NĐ-CP [22] quy định trường hợp đã nộp hồ sơ trước ngày có hiệu lực nhưng chưa có quyết định hưởng thì thực hiện theo quy định mới. Vì vậy, trường cần xác định là tình trạng **đã có quyết định hưởng**, không đồng nhất với việc đã nhận tiền hoặc cách nói chung “chưa giải quyết”. Đây là căn cứ xây dựng tình huống kiểm tra; chỉ trở thành gold sau khi bind source span và hoàn thành adjudication.

# 2. PHƯƠNG PHÁP ĐỀ XUẤT

## 2.1. Phát biểu hình thức và hợp đồng đầu ra

Cho câu hỏi `q`, thời điểm pháp lý `t` (`legal_as_of`) hoặc khoảng lịch sử `I_q` (`legal_interval`), tập dữ kiện có tên `c` (`case_facts`), corpus `D` và đồ thị pháp lý `G`, hệ thống cần truy xuất tập bằng chứng `E`, xác định đường bằng chứng `P`, sinh câu trả lời `A` và trạng thái `S`:

$$
F_{\theta}(q,t,I_q,c,D,G) \rightarrow (A,E,P,S)
$$

`legal_as_of` và `legal_interval` loại trừ nhau. Các mốc giao kết, sửa đổi, tạm hoãn, mất việc, chấm dứt HĐLĐ, nộp hồ sơ BHTN hoặc tham gia BHXH thuộc `case_facts`; chúng không tự động trở thành thời điểm pháp luật cần áp dụng.

Với version `v`, điều kiện hoạt động cơ bản là:

$$
Active(v,t)=1 \iff \mathrm{valid\_from}(v) \leq t < \mathrm{valid\_to}(v)
$$

`Active` biểu diễn hiệu lực thông thường, chỉ được tính khi biên đầu là `KNOWN`. `valid_to` chỉ được coi là dương vô cùng trong phạm vi snapshot khi `end_bound_state=OPEN_ENDED_VERIFIED`; `UNKNOWN` và `CONFLICT` không được suy thành open-ended. Hiệu lực thông thường khác với khả năng áp dụng cho một sự kiện hoặc nghĩa vụ theo điều khoản chuyển tiếp. Điều kiện tổng quát là:

$$
Eligible(v,t,c)=Verified(v) \land Applicability(v,t,c)
$$

`Applicability` dùng logic ba trị `TRUE/FALSE/UNKNOWN`, trả quyết định có căn cứ cho từng vấn đề trong query plan:

- **Hiệu lực thông thường:** kiểm tra `Active` tại mốc pháp lý của vấn đề cùng các điều kiện về chủ thể và phạm vi. Rà soát quy tắc chuyển tiếp trong các văn bản chi phối vấn đề đó; không yêu cầu chứng minh không có chuyển tiếp trong toàn bộ hệ thống pháp luật. Không tìm thấy candidate từ một parser chưa được kiểm chứng về coverage không đủ để kết luận rà soát đã hoàn tất.
- **Có quy tắc chuyển tiếp đã xác minh:** đánh giá điều kiện, chọn đúng version/chế độ và lưu source span của quy tắc cùng các case-fact IDs đã dùng. Quy tắc có thể yêu cầu dùng quy định mới cho hồ sơ cũ hoặc tiếp tục áp dụng quy định cũ cho trường hợp được bảo lưu; không kéo dài `valid_to` thông thường để biểu diễn việc bảo lưu.
- **Thiếu tình tiết, biên thời gian cần thiết, closure hoặc có quy tắc xung đột chưa giải quyết:** trả `UNKNOWN`. Chỉ `TRUE` mới đi vào normative retrieval; `FALSE` phải có căn cứ loại trừ, không suy từ dữ liệu thiếu.

`TransitionSatisfied` là phép đánh giá điều kiện của một quy tắc đã xác minh bên trong `Applicability`, không phải phép AND sau một bộ lọc `Active` đã loại mất version cũ. Không thay công thức bằng phép OR vô điều kiện giữa “còn hiệu lực” và “có chuyển tiếp”. Ví dụ, khoản 12 Điều 141 Luật BHXH 2024 [24] phân biệt nghĩa vụ đóng theo luật cũ với cách xử lý khoản chưa đóng đến hết ngày 30/06/2025 theo luật mới. Khoản 5 cùng Điều minh họa việc tiếp tục chế độ đã giải quyết theo luật cũ; ví dụ kiểm tra temporal semantics này không mở rộng benchmark chính sang toàn bộ chế độ thai sản/ốm đau.

Mỗi quyết định lưu `issue_id`, `version_id`, `status`, `time_basis`, `case_fact_ids`, `rule_version_ids` và source spans; nội dung này thuộc evidence packet nội bộ. `legal_as_of` của câu hỏi không ép mọi nghĩa vụ về cùng một mốc: query plan phải tách các vấn đề có mốc áp dụng khác nhau. Với `CHANGE_HISTORY`, tiếp tục sử dụng `legal_interval`, lấy version/Action liên quan lịch sử thay vì chỉ version áp dụng cho một vụ việc tại một ngày. Query ngoài khoảng đánh giá hoặc sau `snapshot_cutoff` không được suy diễn từ biên mở.

Đầu ra công khai gồm:

```text
answer
evidence[]
citations[]
evidence_path[]
legal_as_of | legal_interval
status
reason_code
```

`status` có bốn giá trị:

| Trạng thái | Ý nghĩa |
|---|---|
| `ANSWERED` | Có đủ thời gian, tình tiết và bằng chứng đã xác minh để trả lời |
| `INSUFFICIENT_EVIDENCE` | Thiếu hoặc xung đột căn cứ mà người dùng không thể bổ sung chỉ bằng tình tiết |
| `NEED_TIME_CLARIFICATION` | Chưa xác định được mốc hoặc khoảng pháp lý cần áp dụng |
| `NEED_CASE_FACT_CLARIFICATION` | Thiếu tình tiết quyết định applicability hoặc điều khoản chuyển tiếp |

`reason_code` chỉ bắt buộc khi `status=INSUFFICIENT_EVIDENCE`, gồm `SOURCE_CONFLICT`, `UNVERIFIED_EFFECTIVITY`, `UNSUPPORTED_TRANSITION_RULE` và `CORPUS_COVERAGE_GAP`.

## 2.2. Nguyên tắc và kiến trúc tổng thể

Phương pháp tuân theo bốn nguyên tắc:

1. **Ràng buộc trước điểm số:** Hiệu lực là điều kiện hợp lệ, không phải soft feature để reranker hoặc generator tự cân nhắc.
2. **Graph đề xuất, nguồn chứng minh:** Graph mở rộng candidate; artifact chính thức và source span đã xác minh mới tạo bằng chứng chuẩn tắc.
3. **Cô lập biến thực nghiệm:** Dense retriever là thành phần duy nhất thay đổi khi đánh giá contrastive fine-tuning.
4. **Giới hạn kết luận theo bằng chứng:** giữ nguồn và dấu vết audit; có thể loại dữ liệu không phù hợp hoặc chưa đủ căn cứ khỏi tập sử dụng. Chỉ ngăn kết luận phụ thuộc vào thuộc tính chưa xác minh; mâu thuẫn và thiếu nguồn phải hiện rõ trong kết quả. Nội dung có nguồn, applicability và benchmark gold được đánh giá riêng. Lưu một candidate không tạo nghĩa vụ review thủ công candidate đó.

Pipeline online của C1/P1 dùng thứ tự sau; thứ tự này không phải chuỗi điều kiện chặn xây dựng corpus offline, và B0 không dùng temporal eligibility:

```text
Query compiler
→ Temporal eligibility
→ Exact-reference/BM25/dense retrieval
→ Weighted RRF
→ Typed Graph RAG expansion
→ Fixed cross-encoder reranker
→ Evidence-set selection
→ Fixed generator
→ Canonical citation renderer và verifier
```

RAG cung cấp khung retrieval–generation [1]; BM25 hỗ trợ số hiệu và thuật ngữ chính xác [2], dense retrieval hỗ trợ khớp ngữ nghĩa [3], còn RRF hợp nhất các danh sách xếp hạng không cùng thang điểm [4]. Phần đóng góp của đề tài nằm ở việc đưa cấu trúc, graph và thời gian vào trước generation, đồng thời kiểm soát bằng chứng ở cấp version và source span.

## 2.3. Tổ chức dữ liệu pháp lý

Mô hình dữ liệu tham khảo có chọn lọc cách phân biệt tác phẩm–biểu đạt–biểu hiện của Akoma Ntoso và ELI [9], [10], provenance của PROV-O [11], cùng cách tách norm identity, temporal version và legislative action trong legal Graph RAG [6]. Đề tài chỉ giữ các lớp cần thiết cho truy xuất và kiểm chứng:

```text
source_artifact
  → document
  → provision_identity
  → provision_version
  → effectivity_interval
```

| Lớp | Đối tượng chính | Bất biến |
|---|---|---|
| Snapshot | `corpus_snapshot`, `processing_run` | Mọi output ghi snapshot, revision và hash |
| Provenance | `source_artifact`, `source_assertion`, `adjudication` | Raw artifact bất biến; quyết định truy ngược được tới nguồn |
| Identity | `document`, `external_alias`, `provision_identity` | Không dùng tiêu đề hoặc ID portal làm khóa pháp lý duy nhất |
| Structure | `provision_identity`, `parent_id`, `path` | Giữ cây tới cấp Khoản/Điểm và đoạn không đánh số cần thiết |
| Version | `provision_version` | Mỗi nội dung gắn với artifact, source span và content hash |
| Temporal | `effectivity_interval`, `temporal_condition` | Khoảng nửa kín; trạng thái biên được lưu tường minh |
| Causal graph | `legislative_action` | Action giải thích version được tạo hoặc chấm dứt |
| Relational graph | Typed relation | Chỉ edge đã xác minh được dùng trong evidence path |
| Retrieval | `retrieval_unit` | Mỗi unit gắn đúng một version, Action hoặc relation summary |
| Evaluation | Benchmark item/evidence/path | Gold trỏ trực tiếp tới unit và source span |

LegalRuleML phân biệt các chiều thời gian của quy phạm và hỗ trợ gắn temporal characteristic ở mức chi tiết [8]. Trong đề tài, `issue_date`, `publication_date`, `effective_date`, `valid_from`, `valid_to`, `retrieved_at`, `snapshot_cutoff`, `legal_as_of` và `legal_interval` được lưu thành các trường khác nhau, không hoán đổi ý nghĩa.

## 2.4. Đồ thị pháp lý

Đồ thị pháp lý được biểu diễn dưới dạng directed temporal multigraph `G=(V,E)`. Nhiều edge có thể nối cùng một cặp node vì một quy phạm có thể đồng thời dẫn chiếu, hướng dẫn hoặc tạo căn cứ cho quy phạm khác ở các khoảng thời gian khác nhau. Thiết kế hierarchical legal graph hỗ trợ retrieval theo đúng cấp cấu trúc và đường bằng chứng [6], [7]. Phụ lục A đặc tả chi tiết kiểu dữ liệu, mức bắt buộc, ràng buộc và instance minh họa cho từng loại node và edge.

### 2.4.1. Nodes

| Node | Vai trò | Properties chính |
|---|---|---|
| `SOURCE_ARTIFACT` | Artifact chính thức và provenance bất biến | `artifact_id`, `source_id`, `source_url`, `retrieved_at`, `media_type`, `sha256`, `snapshot_id` |
| `DOCUMENT` | Định danh văn bản pháp luật | `document_id`, `official_number`, `title`, `document_type`, `issuer`, `issue_date`, `publication_date`, `jurisdiction` |
| `PROVISION_IDENTITY` | Vị trí pháp lý ổn định trong cây văn bản | `provision_id`, `document_id`, `structural_type`, `label`, `parent_id`, `path`, `display_order`, `scope` |
| `PROVISION_VERSION` | Nội dung của một quy phạm trong một giai đoạn | `version_id`, `provision_id`, `text_raw`, `text_normalized`, `content_hash`, `artifact_locator`, `source_span`, `verification_status` |
| `LEGISLATIVE_ACTION` | Sự kiện tạo hoặc chấm dứt version | `action_id`, `action_type`, `effective_date`, `target_type`, `target_id`, `creates_version_id`, `ends_version_id`, `asserted_by_provision_id`, `source_span`, `verification_status` |

`action_type` gồm `ADD`, `AMEND`, `REPLACE`, `REPEAL`, `SUSPEND`, `RESUME` và `CORRECT`. `effectivity_interval`, `temporal_condition` và `retrieval_unit` là record hoặc property dẫn xuất, không tạo thêm node graph.

### 2.4.2. Edges

| Edge | Source → Target | Vai trò |
|---|---|---|
| `CONTAINS` | `DOCUMENT → PROVISION_IDENTITY` | Gắn văn bản với cây quy phạm |
| `STRUCTURAL_PARENT` | Quy phạm con → quy phạm cha | Khôi phục ancestor header và phạm vi cấu trúc |
| `HAS_VERSION` | `PROVISION_IDENTITY → PROVISION_VERSION` | Liên kết identity ổn định với các phiên bản nội dung |
| `ASSERTED_BY` | `PROVISION_VERSION/LEGISLATIVE_ACTION → SOURCE_ARTIFACT` | Truy ngược nội dung hoặc Action tới artifact nguồn |
| `AFFECTS` | `LEGISLATIVE_ACTION → DOCUMENT/PROVISION_IDENTITY` | Xác định đối tượng bị tác động |
| `CREATES_VERSION` | `LEGISLATIVE_ACTION → PROVISION_VERSION` mới | Biểu diễn version bắt đầu tồn tại do Action |
| `ENDS_VERSION` | `LEGISLATIVE_ACTION → PROVISION_VERSION` cũ | Biểu diễn version kết thúc do Action |
| `VERSION_SUCCESSION` | Version trước → version sau | Cạnh dẫn xuất từ Action đã xác minh |
| `REFERENCES` | Version nguồn → endpoint được dẫn chiếu | Mở rộng căn cứ dẫn chiếu trực tiếp |
| `DETAILS_OR_GUIDES` | Version nguồn → quy phạm được chi tiết/hướng dẫn | Theo chuỗi luật–nghị định–thông tư |
| `DEFINES_OR_EXPLAINS` | Version nguồn → quy phạm được định nghĩa/giải thích | Bổ sung định nghĩa và giải thích phạm vi; thuật ngữ được lưu trong edge property |
| `LEGAL_BASIS` | Văn bản/version nguồn → văn bản đích | Ghi provenance về căn cứ ban hành |
| `CONSOLIDATES` | Văn bản hợp nhất → văn bản gốc | Theo dõi provenance hợp nhất, không tạo quy phạm mới |

Quan hệ nhân quả không được nhân đôi thành edge `AMENDS`, `REPEALS`, `REPLACES` hoặc `CORRECTS` dùng trực tiếp khi traversal. Hệ thống phải đi qua `LEGISLATIVE_ACTION`, nhờ đó source span, ngày hiệu lực và version được tạo/chấm dứt được kiểm tra trong cùng một path.

### 2.4.3. Edge properties

Mỗi edge được tuần tự hóa theo một common envelope; trường không áp dụng nhận giá trị `null` và trạng thái `NOT_APPLICABLE` tương ứng. Relation edge có tối thiểu:

```text
edge_id
edge_type
source_entity_type
source_entity_id
target_entity_type
target_entity_id
source_version_id
source_version_binding_status
valid_from
valid_to
start_bound_state
end_bound_state
verification_status
normative_graph_eligible
normative_gold_eligible
artifact_id
artifact_locator
source_span_start
source_span_end
source_span_text
source_content_hash
snapshot_id
```

`LEGAL_BASIS` và `CONSOLIDATES` phục vụ provenance, không tự trở thành căn cứ trả lời. Relation edge chứa trực tiếp provenance của assertion; không reify relation thành node chỉ để gắn source span. Kiểu dữ liệu và điều kiện hợp lệ của từng property được trình bày tại Phụ lục A.

### 2.4.4. Xây dựng và quality gate

Graph được xây từ nguồn theo các trách nhiệm sau:

```text
Candidate extraction
→ Resolve source và target
→ Kiểm chứng source span
→ Gắn edge/action type
→ Lưu quan hệ có căn cứ và adjacency
→ Đối soát thời gian cho loại cạnh cần thời gian
→ Review trường hợp mơ hồ và kiểm tra điều kiện traversal
```

`VERIFIED` xác nhận đúng loại quan hệ và căn cứ nguồn, với endpoint đủ định danh; khả năng dùng cạnh cho một câu hỏi được kiểm tra riêng theo loại quan hệ và thời điểm. Quan hệ chưa xác định interval vẫn được lưu và lập chỉ mục audit; không được dùng để khẳng định applicability chưa biết. Quan hệ provenance như `LEGAL_BASIS` và `CONSOLIDATES` không cần bị ép thành một quy phạm có ngày kết thúc. Không dùng `valid_to=null` để suy ra biên mở và không coi source verification là benchmark gold.

Phụ lục B mô tả chi tiết dữ liệu đầu vào dùng để phát hiện quan hệ, schema của từng candidate, cách dựng năm loại node, cách materialize 13 loại edge và quy trình raw-to-graph có kiểm chứng.

### 2.4.5. Graph traversal

Graph expansion bắt đầu từ seed retrieval và explicit reference, không duyệt toàn graph:

1. Chọn edge allow-list theo intent và evidence role còn thiếu.
2. Chỉ duyệt edge `VERIFIED` có căn cứ thời gian phù hợp với vấn đề đang xử lý; trường hợp thông thường kiểm tra interval, trường hợp chuyển tiếp kiểm tra applicability theo Mục 2.1. Không dùng interval thông thường để loại trước đường căn cứ được bảo lưu.
3. Resolve endpoint về `PROVISION_VERSION` và kiểm tra lại `Eligible` cho đúng vấn đề tại mỗi bước. Với `CHANGE_HISTORY`, dùng quan hệ giao khoảng hoặc Action giải thích version trong khoảng; không buộc căn cứ lịch sử phải còn áp dụng tại ngày cuối khoảng.
4. Ghi ordered evidence path, source span và lý do mở rộng.
5. Dừng theo hop budget, node budget và tổng candidate budget.

Một hop là mặc định. Hop thứ hai chỉ được dùng khi cần hoàn thành chuỗi căn cứ trực tiếp như luật→nghị định→thông tư hoặc khi một evidence role bắt buộc chưa được phủ. Graph candidate thay thế seed điểm thấp để giữ `B_pre=100`, không làm tăng ngân sách reranker.

## 2.5. Query compiler và temporal eligibility

Query compiler tạo cấu trúc:

```text
QueryPlan {
  intent
  legal_as_of | legal_interval
  case_facts[]
  issues[] { issue_id, evidence_role, time_basis, case_fact_ids[] }
  explicit_document_refs[]
  explicit_provision_refs[]
  legal_concepts[]
  required_evidence_roles[]
  unresolved_fields[]
}
```

Bốn intent chính là `LEGAL_STATE`, `CHANGE_HISTORY`, `INTERDOCUMENT_APPLICATION` và `APPLICABILITY_WITH_FACTS`. Rule, regex, alias dictionary và parser ngày chạy trước; structured output chỉ hỗ trợ phân rã khi rule chưa đủ. Mọi ngày, số hiệu và tình tiết phải ánh xạ được về input span.

Temporal eligibility materialize `eligible_version_ids` trước BM25 hoặc dense scoring. Việc lấy top-k toàn corpus rồi mới loại phiên bản sai không được sử dụng vì gold có thể đã rơi khỏi candidate pool. Hệ thống ưu tiên exact dense scoring trên embedding matrix đã mask; FAISS chỉ được dùng khi cần tăng tốc và vẫn bảo toàn metadata filter [40]. Các nghiên cứu temporal legal search cũng cho thấy thời điểm áp dụng cần tham gia trực tiếp vào quá trình tìm kiếm [12].

Bộ lọc dùng `Applicability` theo từng `issue_id`; hợp các tập đủ điều kiện để retrieval nhưng giữ ánh xạ version–issue và căn cứ áp dụng. Không thay bằng một mask `Active(v, legal_as_of)` toàn cục. `time_basis` chỉ định mốc đã resolve và nguồn của mốc từ input hoặc quy tắc chính thức; thiếu dữ kiện quyết định phải làm rõ trước khi chọn nhánh. Quy tắc chuyển tiếp được nạp từ các record đã xác minh bằng identity/reference và phạm vi trong query plan trước scoring; LLM không tự tạo quy tắc. Căn cứ hiệu lực/chuyển tiếp và Action lịch sử được lưu theo vai trò giải thích, không bị trình bày như quy định nội dung hiện hành.

## 2.6. Retrieval units và hybrid retrieval

Retrieval unit gắn đúng một `PROVISION_VERSION`, `LEGISLATIVE_ACTION` hoặc relation summary có provenance. Xuất unit là thao tác biểu diễn nội dung, không phải quyết định cuối về applicability. Mọi base version có nội dung và identity hợp lệ được xét trực tiếp, kể cả chưa từng sửa đổi. Version thiếu căn cứ thời gian vẫn có trong corpus để audit và hoàn thiện; C1/P1 chỉ score tập thỏa eligibility của query. Benchmark chỉ đặt gold trên bằng chứng đã được kiểm tra độc lập.

B0 dùng biểu diễn cấp Điều của cùng corpus nội dung, không được nhận một tập đã lọc sẵn theo temporal eligibility của C1/P1. Bản ghi chưa đủ provenance để xác nhận nội dung không đưa vào tập so sánh chính. Mọi khác biệt tập nguồn giữa các hệ thống phải được phát hiện trước thực nghiệm, không gọi tập đã cắt theo thời gian là baseline không temporal.

```text
[DOCUMENT] Số/ký hiệu — tên văn bản
[STRUCTURE] Chương > Mục > Điều > Khoản > Điểm
[UNIT_TYPE] PROVISION_VERSION | LEGISLATIVE_ACTION | RELATION_SUMMARY
[VALID_FROM] YYYY-MM-DD hoặc trạng thái biên
[VALID_TO] YYYY-MM-DD | OPEN_ENDED_VERIFIED | UNKNOWN
[START_BOUND_STATE] KNOWN | UNKNOWN | CONFLICT
[END_BOUND_STATE] KNOWN | OPEN_ENDED_VERIFIED | UNKNOWN | CONFLICT
[TEXT] Nội dung trực tiếp hoặc summary xác định từ trường nguồn
```

Action bổ sung `[ACTION_TYPE]`, `[TARGET]`, `[EVENT_DATE]` và `[EFFECTIVE_DATE]`; relation summary bổ sung `[SOURCE]`, `[RELATION_TYPE]` và `[TARGET]`. Khoản và Điểm là unit độc lập nhưng giữ ancestor header. Điều không có node con được giữ ở cấp Điều. Node dài được chia thành các cửa sổ cùng `version_id` rồi aggregate về logical unit. `text_raw` là nội dung version trực tiếp hoặc nội dung canonical thay thế khi nguồn chỉ có `text_normalized`; trường `provenance.content_origin` phải ghi rõ `RAW` hoặc `NORMALIZED`. `retrieval_text` bổ sung header cho dense retrieval và reranking. `content_hash` được tính trên `retrieval_text` đã canonicalize. Citation của version tái dựng phải truy về từng nguồn nền/sửa đổi, không gán toàn bộ nội dung ghép cho một source span.

Ba kênh seed gồm exact-reference, BM25 và dense retrieval. Dense retriever khởi tạo bằng `BAAI/bge-m3`, một embedding model đa ngôn ngữ và hỗ trợ văn bản dài [5]. Các danh sách được hợp nhất bằng weighted RRF:

$$
S_{RRF}(u)=\sum_{r\in R}\frac{w_r}{60+rank_r(u)}
$$

Tỷ lệ khởi tạo là `w_exact:w_dense:w_BM25 = 3:2:1`; mỗi kênh lấy tối đa 100 logical units và fusion giữ tối đa 100 seed. RRF được dẫn theo công trình gốc của Cormack, Clarke và Büttcher [4], không dùng tài liệu temporal làm nguồn cho công thức.

## 2.7. Reranking và evidence-set selection

`BAAI/bge-reranker-v2-m3` là cross-encoder cố định [39]. Sau reranking, hệ thống không chỉ lấy top-k độc lập mà chọn một tập bằng chứng phủ các vai trò như `DIRECT_RULE`, `DEFINITION_SCOPE`, `CONDITION_EXCEPTION`, `TRANSITION`, `DETAIL_GUIDANCE` và `PROCEDURE_BENEFIT`.

Với tập đã chọn `E`, lợi ích của candidate `u` được tính từ điểm cross-encoder, vai trò mới, khả năng hoàn thành path và mức trùng lặp:

$$
Gain(u\mid E)=
\alpha\hat{s}_{CE}(u)
+\beta\,NewRoles(u,E)
+\eta\,PathSupport(u,E)
-\delta\max_{e\in E}sim(u,e)
$$

Thuật toán dừng khi hết token budget, không còn gain dương hoặc đã phủ mọi vai trò bắt buộc. Kết quả nội bộ là `EvidencePacketInternal`, chứa evidence/version IDs, text, locator, interval, URL, role và ordered `evidence_path`. Thiếu mắt xích bắt buộc dẫn tới `INSUFFICIENT_EVIDENCE`, không được lấp bằng kiến thức tham số của generator.

## 2.8. Contrastive fine-tuning bi-encoder

Contrastive fine-tuning trong đề tài là quá trình tối ưu **bi-encoder retrieval model**, không phải fine-tune mô hình sinh. Với câu hỏi `q`, tập positive `P_q` và tập negative an toàn `N_q`, mô hình học tăng độ tương đồng giữa `q` và các retrieval unit đúng, đồng thời giảm độ tương đồng với các unit sai nhưng khó phân biệt. Hard-negative mining bằng ANN giúp chọn những negative gần với phân phối candidate tại thời điểm retrieval [35].

Bốn nhóm hard negative là:

| Nhóm | Cách xây dựng | Khả năng cần học |
|---|---|---|
| **Semantic** | Cùng chủ đề hoặc từ vựng nhưng không trả lời câu hỏi | Phân biệt liên quan bề mặt và căn cứ trực tiếp |
| **Structural** | Cùng Điều hoặc cùng ancestor nhưng sai Khoản/Điểm/phạm vi | Nhận biết cấp cấu trúc và ngoại lệ |
| **Relational** | Gần một evidence path nhưng sai vai trò hoặc sai endpoint | Phân biệt dẫn chiếu, hướng dẫn và căn cứ cần thiết |
| **Temporal** | Cùng `provision_identity` nhưng sai version hoặc sai phía mốc sửa đổi | Phân biệt nội dung theo hiệu lực thời gian |

Temporal negative chỉ được tạo từ interval hoặc Action `VERIFIED`. Alternative positives, ancestor/descendant cần thiết, định nghĩa hoặc hướng dẫn bắt buộc và mọi verified evidence path được bảo vệ khỏi negative. In-batch item chỉ là negative khi thỏa `SafeNeg`:

$$
SafeNeg(q,d)=VERIFIED\_NEGATIVE
\land d\notin\bigcup_{A\in\mathcal{G}_q}A
\land d\notin Protected(q)
$$

Với nhiều positive, hàm mất mát là positive-averaged InfoNCE:

$$
\mathcal{L}(q)=
-\frac{1}{|P_q|}
\sum_{p\in P_q}
\log
\frac{\exp(s(q,p)/\tau)}
{\exp(s(q,p)/\tau)+\sum_{n\in N_q}\exp(s(q,n)/\tau)}
$$

Thiết kế mở rộng Multiple Negatives Ranking Loss bằng multi-positive masking [36]. Backbone là `BAAI/bge-m3`; chỉ dense CLS representation được tối ưu. Cấu hình ứng viên gồm LoRA và full fine-tune. LoRA giảm số tham số cập nhật [37], còn cached contrastive loss hỗ trợ batch hiệu dụng lớn trong giới hạn bộ nhớ [38]. Cấu hình được chọn bằng dev protocol trước sealed test; lựa chọn đó tạo đúng một hệ thống đề xuất cuối cùng.

Synthetic query chỉ được sinh từ train split sau khi khóa version/action family. Câu hỏi tổng hợp phải ánh xạ được thời gian và tình tiết về evidence, không gần-trùng dev/test và không tạo temporal label từ dữ liệu chưa xác minh. Nghiên cứu về Vietnamese legal retrieval cho thấy dữ liệu tổng hợp theo aspect có thể hỗ trợ retriever, nhưng chất lượng phụ thuộc chặt vào quy trình lọc [45].

Quy trình tạo `retrieval_unit`, query, multi-positive set, bốn nhóm hard negative và bản ghi huấn luyện được đặc tả tại Phụ lục C. Phụ lục này là hợp đồng dữ liệu của P1; nó không tạo thêm một hệ thống chính và không thay đổi generator hoặc reranker.

## 2.9. Sinh câu trả lời, citation và verification

Generator tham chiếu là `Qwen3-8B-AWQ` cố định [41]. Generator chỉ nhận `GeneratorContext` chiếu từ `EvidencePacketInternal` và tạo các claim có cấu trúc:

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

Quy trình sinh và kiểm chứng gồm:

1. Kiểm tra sufficiency của evidence packet.
2. Lập claim plan; claim pháp lý phải gắn evidence ID.
3. Render citation từ số hiệu, locator, version và URL trong corpus.
4. Kiểm tra tất định ID, locator, interval và evidence path.
5. Dùng NLI/cross-encoder như tín hiệu hỗ trợ claim–evidence support.
6. Repair tối đa một lần bằng cùng tập evidence hoặc chuyển sang abstention.

Đánh giá citation cần tách correctness, completeness và support ở cấp claim [42], [43]. Perturbation được dùng để kiểm tra sự phụ thuộc của câu trả lời vào evidence vì citation đúng bề mặt chưa chứng minh generator thực sự trung thành với nguồn [44]. Fine-tune generator được dành cho hướng phát triển ở khóa luận tốt nghiệp; mọi thử nghiệm đó vẫn phải giữ nguyên evidence/citation contract và không được làm thay đổi kết quả pháp lý từ corpus gốc.

# 3. DỮ LIỆU SỬ DỤNG

## 3.1. Nguồn pháp luật chính thức và provenance

Corpus được xây từ ba nhóm nguồn chính thức:

| Nguồn | Vai trò | Cách kiểm soát |
|---|---|---|
| Cơ sở dữ liệu quốc gia về pháp luật (VBPL) [27] | Metadata, nội dung máy đọc, alias và candidate relation | Đối soát metadata, source span và artifact gốc |
| Công báo điện tử [28] | Bản phát hành và publication trail | Kiểm tra tệp phát hành, số Công báo và chữ ký/tệp nguồn |
| Bộ Pháp điển điện tử [29] | Đối chiếu cấu trúc chủ đề, dẫn chiếu và quy phạm được hệ thống hóa | Gắn `retrieved_at`; không dùng làm nguồn duy nhất cho hiệu lực |

Không nguồn nào mặc định đúng cho mọi trường. Nội dung và publication trail ưu tiên artifact phát hành chính thức; hiệu lực được xác lập từ điều khoản hiệu lực, legislative Action và nguồn liên quan. Mỗi artifact ghi URL, thời điểm tải, media type, kích thước, locator và SHA-256. Raw artifact là bất biến; nguồn thay đổi tạo artifact mới thay vì ghi đè.

Coverage được kiểm tra riêng cho toàn văn, phụ lục/biểu mẫu cần thiết, ngày ban hành, publication trail, hiệu lực, Action và quan hệ. Metadata quan hệ rỗng không chứng minh văn bản không có sửa đổi hoặc dẫn chiếu. Tệp scan/OCR phải giữ page locator, kiểm tra số, dấu phủ định và nhãn cấu trúc trước promotion. Cổng Chính phủ và cổng cơ quan ban hành có thể cung cấp artifact đối soát; phải xác minh đúng văn bản và phiên bản, không coi mọi nội dung trên tên miền chính thức là quy phạm. Ngày Công báo không được thay cho ngày hiệu lực: Nghị định 374/2025/NĐ-CP [22] xuất hiện trong Công báo số 48 ngày 23/01/2026, còn khoản 1 Điều 45 quy định hiệu lực từ 01/01/2026.

Các trường raw và tín hiệu được sử dụng để tạo source assertion, phát hiện Action/relation, resolve endpoint và dựng graph được đặc tả tại Phụ lục B.

## 3.2. Kiểm kê kho nguồn

Bảng sau giữ lại số liệu kiểm kê lịch sử đã ghi cho kho đầu vào ngày `2026-08-04`; đây không phải kết quả xác minh lại của snapshot nghiên cứu `2026-09-04`:

| Nguồn | Số artifact |
|---|---:|
| VBPL | 21.372 |
| Công báo điện tử | 24 |
| Cổng thông tin điện tử Chính phủ | 18 |
| MOHA | 2 |
| Bộ Pháp điển | 1 |
| **Tổng cộng** | **21.417** |

Số lượng artifact không đồng nghĩa với số document, provision identity, version hoặc quy phạm đủ điều kiện làm evidence/benchmark gold. Trước khi dùng bảng này làm kết quả thực nghiệm, phải có manifest, catalog hash và checksum audit tương ứng; nếu thiếu thì chỉ là số liệu lịch sử chưa tái xác minh. Mỗi snapshot nghiên cứu phải báo riêng số artifact thực có/khớp hash, số document đã resolve, số version/interval/edge đã xác minh và coverage theo ba domain. Trạng thái tải `SUCCEEDED` không chứng minh normative closure. Corpus nội dung được báo theo phần đã có provenance; lớp temporal, graph và benchmark gold được báo thêm trạng thái closure riêng.

## 3.3. Các thế hệ văn bản trọng tâm

| Cụm nội dung | Văn bản trọng tâm | Phần dữ liệu sử dụng |
|---|---|---|
| Vòng đời HĐLĐ | Bộ luật Lao động 2012 [13], Bộ luật Lao động 2019 [14], Nghị định 145/2020/NĐ-CP [15] | Quy phạm về giao kết, thực hiện, sửa đổi, tạm hoãn, mất việc và chấm dứt HĐLĐ |
| BHTN | Luật Việc làm 2013 [16], Luật Việc làm 2025 [17], Nghị định 28/2015/NĐ-CP [18], Nghị định 61/2020/NĐ-CP [19], Thông tư 28/2015/TT-BLĐTBXH [20], Thông tư 15/2023/TT-BLĐTBXH [21], Nghị định 374/2025/NĐ-CP [22] | Điều kiện, hồ sơ, mức, thời gian và quá trình hưởng phát sinh từ mất việc hoặc chấm dứt HĐLĐ |
| BHXH theo HĐLĐ | Luật BHXH 2014 [23], Luật BHXH 2024 [24], Nghị định 115/2015/NĐ-CP [25], Nghị định 158/2025/NĐ-CP [26] | Đối tượng, trách nhiệm, căn cứ/thời gian đóng, xác nhận, chốt và bảo lưu quá trình đóng |

Corpus lưu cả thế hệ văn bản tiền nhiệm và hiện hành để tạo câu hỏi lịch sử, chuyển tiếp và temporal hard negative. Văn bản hợp nhất được lưu như artifact và relation `CONSOLIDATES`; nó không tự tạo một quy phạm mới.

## 3.4. Tầng dữ liệu và normative closure

| Tầng | Nội dung | Vai trò |
|---|---|---|
| **A — Quy phạm trọng tâm** | Quy phạm trực tiếp điều chỉnh ba cụm nghiên cứu | Corpus và benchmark chính |
| **B — Quy phạm hỗ trợ trực tiếp** | Quy phạm sửa đổi, chuyển tiếp, định nghĩa, quy định chi tiết, hướng dẫn hoặc dẫn chiếu trực tiếp | Hoàn thành evidence path cho câu hỏi Tầng A |
| **C — Dữ liệu nghiên cứu phụ trợ** | Query seed, training data, synthetic data và external evaluation | Train, dev, baseline và đối chứng |

Phạm vi corpus thực nghiệm được khóa bằng danh mục quy phạm, nhóm vấn đề, khoảng thời gian và phụ thuộc cần thiết thuộc cả ba domain. Danh mục này xuất phát từ chức năng pháp lý ở Mục 1.2 và các thế hệ văn bản ở Mục 3.3, được chốt trước khi xem kết quả sealed test; số hàng đã thu thập không quyết định phạm vi cần chứng nhận. Báo cáo kết luận cho danh mục đã công bố, không tuyên bố bao phủ toàn bộ pháp luật thuộc ba domain.

Normative closure được thực hiện cho từng quy phạm và khoảng thời gian trong danh mục đó. Chỉ mở rộng theo Action hoặc relation có khả năng thay đổi nội dung, applicability hoặc căn cứ hỗ trợ cần thiết của quy phạm đã chọn. Cùng văn bản, cùng rule, cùng stratum hoặc có một dẫn chiếu không tự tạo nghĩa vụ mở rộng. Candidate chưa xác minh có thể kích hoạt kiểm tra phụ thuộc, nhưng phải có căn cứ relevance trước khi đưa vào hàng đợi review bắt buộc. Quy phạm `UNKNOWN` hoặc `CONFLICT` vẫn được lưu cho audit và bị loại khỏi normative evidence/gold khi thuộc tính chưa biết là điều kiện cần để sử dụng.

Closure được đánh giá theo quy phạm và khoảng thời gian cần trả lời, không phải điều kiện
mọi hàng trong catalog đều đã được xử lý. Một endpoint chưa resolve chỉ chặn những câu hỏi
hoặc quy phạm có thể phụ thuộc vào endpoint đó. Khi chưa xác định được phạm vi ảnh hưởng,
phải báo rõ phạm vi chưa xác định; không mặc định chặn toàn corpus hoặc mặc định không ảnh hưởng.

Ba việc phải kiểm tra riêng: nội dung đúng với nguồn, khả năng áp dụng tại thời điểm truy vấn,
và nhãn benchmark được đánh giá độc lập. Hoàn tất việc đầu không tự hoàn tất hai việc sau;
việc chưa có nhãn benchmark cũng không tự làm mất nội dung đã xác minh khỏi corpus.
Không tạo thêm nhãn trung gian chỉ để đổi tên cùng một trạng thái thiếu bằng chứng.

Quy trình closure không chạy trực tiếp trên metadata thứ cấp. Mọi candidate mở rộng phải quay lại artifact chính thức, source span và endpoint đã resolve trước khi được materialize thành graph edge.

Đối với domain scope, metadata hiệu lực và tiêu đề chính thức của cổng VBPL được dùng như tín hiệu phân luồng ở cấp quy phạm. Một quy phạm chỉ được đóng `OUT_OF_SCOPE` tự động khi tiêu đề văn bản là công cụ pháp luật ngoài ba cụm và nội dung cục bộ không có tín hiệu lao động; ngược lại, nhóm văn bản có tiêu đề xác định trực tiếp về Bộ luật Lao động, quan hệ lao động hoặc hợp đồng lao động được nhận `HDLD_LIFECYCLE` với provenance `OFFICIAL_METADATA_LABOR_SCOPE`. Hai quyết định này chỉ xác định phạm vi truy xuất, không mở `valid_to`, không nâng `UNKNOWN` thành chứng cứ hiệu lực và không tạo benchmark gold.

Relation `REFERENCES` hoặc `DETAILS_OR_GUIDES` không có `source_version_id` được giữ là provenance không vận hành (`NON_OPERATIVE_PROVENANCE_RELATION`). Relation đi vào normative traversal phải có endpoint, source span và căn cứ thời gian theo đúng loại cạnh và vấn đề truy vấn, như Mục 2.4.4; không ép mọi cạnh provenance có một interval quy phạm. Conflict, end bound thiếu hoặc endpoint chưa resolve chỉ tạo việc đối soát bắt buộc khi có phụ thuộc tới danh mục sử dụng; các trường hợp còn lại giữ audit/deferred.

Điểm dừng closure là danh mục sử dụng đã khóa có căn cứ về nội dung, thời gian và phụ thuộc cần thiết, hoặc có coverage gap được ghi và chặn đúng quy phạm/query bị ảnh hưởng. Không yêu cầu full closure mọi quy phạm trong kho hoặc mọi candidate thu được. Hết ngân sách xử lý thì kết thúc đợt với phần unresolved bị loại khỏi kết luận phụ thuộc; không tiếp tục mở rộng vô hạn, không gọi phần chưa đóng là đã hoàn tất. Hop budget online không chứng minh closure offline.

Phân luồng dữ liệu trước khi giao review:

| Loại dữ liệu | Cách xử lý | Khi nào cần review thủ công |
|---|---|---|
| Trùng cùng identity, nội dung và provenance đã chứng minh | Gom ở output dẫn xuất, giữ ánh xạ ID và bản nguồn | Khi có mâu thuẫn identity/nội dung; không merge chỉ vì trùng tiêu đề |
| Ngoài ba domain hoặc không phải phụ thuộc cần thiết của danh mục sử dụng | Loại khỏi tập retrieval/normative được công bố bằng căn cứ phạm vi; giữ audit | Khi còn tranh chấp relevance có thể đổi danh mục sử dụng |
| Candidate đã bị bác có căn cứ, sai loại hoặc lỗi parser/lineage tái hiện được | Không materialize thành evidence; sửa producer một lần và rebuild phụ thuộc | Khi cần phân định nội dung pháp lý, không review lại từng hàng chỉ để xác nhận cùng lỗi kỹ thuật |
| Chưa đủ nguồn/identity/thời gian và chưa có phụ thuộc được chứng minh | Giữ `UNKNOWN`/deferred, không đưa vào tập sử dụng hoặc hàng đợi bắt buộc | Khi xác định được phụ thuộc cần thiết hoặc có evidence mới làm thay đổi quyết định |
| Thiếu hoặc xung đột căn cứ cần thiết cho quy phạm/query đã khóa | Chặn đúng phạm vi bị ảnh hưởng; ưu tiên xử lý nguồn và nguyên nhân | Review phần bất đồng còn lại; tái sử dụng verdict hợp lệ trên input/evidence không đổi |

Loại khỏi tập sử dụng không có nghĩa xóa raw, packet hoặc lịch sử review, và không đổi `UNKNOWN` thành `OUT_OF_SCOPE`, `REJECTED` hay `VERIFIED` để giảm số việc. Mỗi loại trừ lưu ID/checksum, lý do, căn cứ, revision và consumer bị ảnh hưởng theo schema/ledger hiện có. Loại theo nhóm chỉ khi predicate và phạm vi ảnh hưởng đã được chứng minh. Nếu mất evidence cần cho một câu hỏi benchmark đã khóa, giữ câu hỏi trong mẫu số và báo coverage failure/abstention; không bỏ câu khó sau khi thấy kết quả. B0/C1/P1 dùng cùng chính sách chọn corpus và cùng snapshot; B0 vẫn giữ định nghĩa không temporal filter/graph.

Gate tách riêng **tính toàn vẹn của snapshot**, **đủ điều kiện sử dụng của consumer** và **normative gold**. `READY_FOR_MANUAL_REVIEW` yêu cầu input của packet và các stage phụ thuộc khớp checksum/manifest/provenance; lỗi ở output không liên quan không chặn packet đó. Master review có thể lưu toàn bộ gap với định danh ổn định, nhưng hàng đợi bắt buộc chỉ gồm ca có phụ thuộc tới danh mục sử dụng và mẫu QC có mục tiêu. Số hàng master không phải số hàng cần người review. Chỉ mở normative/gold cho tập có căn cứ và reconciliation tương ứng; phần unresolved giữ chặn cục bộ. Cờ toàn snapshot `NOT_READY` không được diễn giải thành cấm mọi consumer sử dụng phần đã đủ điều kiện, cũng không được đổi thành `READY` để che gap. Đây là yêu cầu thiết kế gate theo phạm vi; sửa proposal không tự thay trạng thái gate đang chạy.

Master review phân biệt `requires_user_decision=true` với `DEFERRED_COVERAGE_GAP`. Hàng deferred vẫn giữ `UNKNOWN`, bị loại khỏi normative path và chỉ phục vụ audit; chúng không tạo thành công việc rà soát thủ công từng dòng. Chỉ conflict, target/action, transition và relation temporal có ảnh hưởng trực tiếp tới evidence path mới bắt buộc quyết định của người đối soát. Tên case type hoặc trạng thái upstream đơn thuần không đủ để gán `requires_user_decision=true`; phải lưu quy phạm/consumer phụ thuộc hoặc mục tiêu QC tương ứng. Double review độc lập áp dụng cho packet pháp lý và nhãn gold được chọn; checksum, schema, trùng lặp và lỗi kỹ thuật tái hiện được xử lý tất định, không buộc hai người đọc nguồn cho từng hàng chỉ vì nó có trong kho.

QC của các quyết định rule và provenance được xử lý theo nguyên nhân tại producer
và phạm vi consumer bị ảnh hưởng. Lỗi xác nhận trong mẫu phân tầng kích hoạt
phân tích nguyên nhân và khoanh tập ảnh hưởng; không tự buộc review thủ công mọi
member của stratum hoặc tiếp tục mở rộng qua nhiều lượt. Với đợt TLCN hiện tại,
mỗi nguyên nhân có tối đa một lượt chẩn đoán bổ sung và một lượt kiểm tra sau
sửa, mỗi lượt không quá 20 record; tổng đợt không quá 100 record thủ công mới.
Đây là ngân sách công việc, không phải mức chấp nhận lỗi hay ước lượng thống kê.
Finding chưa giải quyết được giữ chặn đúng phạm vi nghi vấn và ghi điều kiện
đóng. Kết thúc audit không đồng nghĩa normative closure hoặc benchmark gate đã
đạt; coverage gap ảnh hưởng quy phạm trọng tâm vẫn phải được báo cáo và xử lý.
Quy tắc vận hành và thay đổi so với protocol packet cũ được lưu trong
[chính sách QC](../QC_BOUNDED_REVIEW_POLICY.md) và
[ADR ngày 01/10/2026](../architecture/2026-10-01-bounded-qc-review.md).

## 3.5. Dataset thứ cấp

| Dataset | Quy mô kiểm kê | Vai trò | Giới hạn |
|---|---:|---|---|
| `th1nhng0/vietnamese-legal-documents` [30] | 171.556 metadata; 170.824 nội dung; 1.033.255 quan hệ | Tìm candidate, alias và external relation | Không thay nguồn chính thức cho version, interval hoặc provenance |
| DRILL/WeDev-VLSP [31] | 2.157 điều luật; 2.190 mẫu truy xuất | Query seed, baseline và external evaluation | Chủ yếu ở cấp Điều; thiếu temporal version và evidence path |
| ALQAC 2023–2025 [32] | Các bộ law/train/test theo từng năm | Query seed sau entity linking | Chỉ dùng nội bộ; không tái phân phối khi chưa xác minh giấy phép |
| VMTEB-ALQAC [33] | 62.643 đoạn luật; 620 query; 620 qrels | Đối chứng retrieval cấp Điều | Không có `legal_as_of`, version hoặc multi-hop gold |
| `ntphuc149/ViLegalNLI` [34] | 7.660 train; 150 validation | Warm-start verifier sau làm sạch | 148/150 validation trùng chính xác train; phải deduplicate và group-split theo `context` |

Dataset `ntphuc149/ViLegalNLI` được phát hành cùng hệ tài nguyên ViLegalLM và xây dựng bằng hard-negative mining từ ALQAC/ZALO [34]. Nó khác với dataset mang tên ViLegalNLI trong arXiv:2605.00116; đề tài không dùng tài liệu đó để mô tả snapshot `ntphuc149/ViLegalNLI`. Dataset thứ cấp không được nâng thành ground truth hiệu lực, temporal condition hoặc canonical citation khi thiếu artifact và source span chính thức.

## 3.6. Dữ liệu huấn luyện và benchmark

Dữ liệu huấn luyện gồm ba strata:

| Stratum | Điều kiện | Vai trò |
|---|---|---|
| `VERIFIED_UNIT` | Query có thời gian/tình tiết và positive unit đã xác minh | Tín hiệu structural, relational và temporal chính |
| `IDENTITY_AUX` | Chỉ xác minh được provision identity | Học ngữ nghĩa; không tạo temporal negative |
| `SYNTHETIC_UNIT` | Sinh từ train-only family và qua quality gate | Bổ sung câu hỏi lịch sử, chuyển tiếp và scope confusion |

Split được khóa theo version/action family trước khi sinh query hoặc mine negative. Synthetic data chỉ đi vào train. Benchmark item chứa query, `legal_as_of` hoặc `legal_interval`, case facts, gold status, alternative evidence sets, source spans và ordered path edges. `answerable` được suy từ `gold_status=ANSWERED`; `gold_reason_code` chỉ áp dụng cho `INSUFFICIENT_EVIDENCE`.

Hai thành viên gán nhãn độc lập cho các câu hỏi temporal và inter-document; GVHD phân xử bất đồng. Hướng dẫn gán nhãn phải mô tả đơn vị quy phạm, positive set, evidence role, version, source span, trạng thái thiếu căn cứ và cách xử lý alternative evidence. Ước lượng ngân sách và quy mô benchmark từ mẫu gán nhãn ban đầu ngay trong giai đoạn xây corpus; khóa thiết kế lấy mẫu trước đánh giá chính. Chỉ nhận gold có căn cứ hoàn chỉnh, nhưng không chờ mọi hàng của corpus được giải quyết mới bắt đầu thiết kế benchmark.

Quy trình chuyển ba strata thành dữ liệu contrastive được trình bày tại Phụ lục C. Mỗi bản ghi train phải truy ngược được tới snapshot, source unit, source span, split family, positive set và căn cứ chọn từng negative; benchmark gold vẫn là artifact độc lập với dữ liệu train.

# 4. KẾT QUẢ DỰ KIẾN VÀ PHƯƠNG PHÁP ĐÁNH GIÁ

## 4.1. Sản phẩm và kết quả dự kiến

Đề tài dự kiến tạo ra:

1. Corpus pháp luật trong ba cụm nghiên cứu với identity, structure, version, interval, Action/relation graph và provenance.
2. Logical retrieval units và sparse/dense indexes phục vụ ba hệ thống so sánh.
3. Bi-encoder đã contrastive fine-tuning cùng model/data/index hash.
4. Benchmark temporal–inter-document có alternative evidence sets và claim-level source span.
5. Pipeline tạo câu trả lời gắn claim với evidence ID, canonical citation và trạng thái abstention.
6. Báo cáo thực nghiệm gồm main comparison, 12 ablation, sáu perturbation, thống kê và phân tích lỗi.
7. Prototype hỏi đáp và kiểm chứng căn cứ trong phạm vi corpus đã công bố.

Kết quả định lượng được trình bày dưới dạng kiểm định H1–H3, không đặt trước mức cải thiện. Một giả thuyết chỉ được chấp nhận khi chênh lệch xuất hiện trên metric tương ứng và protocol thống kê không cho thấy kết quả chỉ do biến thiên ngẫu nhiên.

## 4.2. Ba hệ thống so sánh

| Hệ thống | Cấu hình | Vai trò |
|---|---|---|
| **B0 — Flat hybrid RAG baseline** | Exact-reference + BM25 + BGE-M3 chưa fine-tune + RRF trên Điều-version; không dùng temporal eligibility, cấu trúc dưới Điều hoặc graph expansion | Baseline hybrid đủ mạnh, phủ Điều dài bằng structure-blind windows |
| **C1 — Structure–graph–temporal comparator** | Provision versions, temporal hard filter, structural context, typed graph expansion và evidence-set selection; dense retriever chưa fine-tune | Đo đóng góp của toàn bộ legal-aware retrieval stack |
| **P1 — Full proposed method** | Giữ nguyên C1, chỉ thay dense retriever bằng bi-encoder contrastive fine-tuned | Đo riêng đóng góp của retriever adaptation |

B0, C1 và P1 dùng chung corpus snapshot, query/test set, fusion, `B_pre=100`, reranker, generator, candidate/context budget và protocol. B0 không nhận temporal hoặc graph metadata ở retrieval, reranking hay generation; metadata version chỉ được giữ ngoài prompt để audit và chấm điểm. P1 không fine-tune reranker hoặc generator.

## 4.3. Benchmark và protocol

Benchmark được phân tầng theo:

- Vòng đời HĐLĐ;
- Mất việc hoặc chấm dứt HĐLĐ;
- Điều kiện và quá trình hưởng BHTN;
- Nghĩa vụ BHXH theo HĐLĐ;
- **Current law:** `current-law`;
- **Historical version:** `historical-version`;
- **Transition:** `transition`;
- **Inter-document:** `inter-document`;
- **Insufficient evidence:** `insufficient-evidence`.

Sealed test chỉ được chạy sau khi khóa snapshot, family split, model revision, thresholds, RRF weights, hop/node budget và selector coefficients. Oracle-evidence và end-to-end retrieval được báo riêng. Pre-verifier `audit-only` giữ lỗi để phân tích; `safe-output` cho phép một repair hoặc abstention.

Mọi metric chuẩn hóa cấp Điều ánh xạ candidate và gold về `parent_article_version_id`, lấy điểm lớn nhất, xếp lại rồi mới áp cutoff. Native provision-level metrics và source-span coverage được báo riêng để không che lấp lợi ích của cấu trúc Khoản/Điểm.

## 4.4. Chỉ số đánh giá

| Tầng | Chỉ số |
|---|---|
| Query compiler | Intent macro-F1; exact/F1 cho date, reference và case-fact span; unsupported-field rate |
| Eligibility | Predicate accuracy; boundary-date accuracy; `UNKNOWN` precision/recall |
| First-stage retrieval | Article-normalized Recall@10/50/100, MRR@10, nDCG@10; native-granularity Recall@k |
| Evidence set | Article-normalized và span-grounded Complete-Evidence Recall@k; alternative-set match; macro-F2 |
| Role/path | Role macro-F1; required-role recall; Required-Path Recall; relation/Action F1 |
| Temporal | Correct-Version@1; temporal precision/recall; Wrong-Version@k; pairwise temporal discrimination |
| Answer/verifier | Claim correctness/recall; Unsupported Claim Rate; support precision/recall/F1; Brier/ECE |
| Citation | Citation correctness, completeness, canonical accuracy và Temporal Citation Validity |
| Selective answer | Abstention F1; risk–coverage; status macro-F1; reason-code macro-F1 |
| Hiệu năng | P50/P95 latency; candidate count; index size; trainable parameters; peak VRAM; wall-time/seed |

Với các alternative gold sets ở cấp Article-version, Complete-Evidence Recall@k là:

$$
ArticleCompleteEvidenceRecall@k=
\frac{1}{N}\sum_{i=1}^{N}
\mathbb{1}\left[\exists A\in\mathcal{G}_i^{A}:A\subseteq R_i^{A,k}\right]
$$

`Temporal Citation Validity` được tính theo loại truy vấn. Point-in-time yêu cầu cited version thỏa `Eligible`; `CHANGE_HISTORY` yêu cầu version/relation giao `legal_interval` hoặc Action nằm trong khoảng hay tạo/chấm dứt version giao khoảng.

## 4.5. Kiểm định các giả thuyết

| Giả thuyết | So sánh | Metric chính |
|---|---|---|
| H1 | B0 → C1 | Correct-Version@1, Complete-Evidence Recall@50, Required-Path Recall, Wrong-Version@k |
| H2 | C1 → P1 | Recall@10/50, macro-F2, pairwise temporal discrimination và hiệu năng huấn luyện |
| H3 | G0 → G1 → G2 | Unsupported Claim Rate, citation correctness/completeness, Temporal Citation Validity, coverage và abstention |

H1 đánh giá cả gói structure–graph–temporal; đóng góp riêng của từng thành phần chỉ được kết luận từ ablation. H2 chỉ quy trách nhiệm cho bi-encoder fine-tuning. H3 được báo ở cả `audit-only` và `safe-output` để phân biệt lỗi trước và sau verifier.

## 4.6. Ablation và diagnostic

Thiết kế gồm đúng 12 nhóm ablation/diagnostic một-biến-mỗi-lần:

| STT | Mã | Thay đổi |
|---:|---|---|
| 1 | `B0-truncate` | Chỉ giữ cửa sổ đầu của Điều để đo tác động truncation |
| 2 | `C1-no-pre-filter` | Chuyển temporal filter xuống sau top-k |
| 3 | `C1-no-graph` | Bỏ graph expansion |
| 4 | `C1-untyped-1hop` | Mở mọi edge một hop, không dùng edge typing |
| 5 | `C1-no-structure` | Bỏ ancestor header và đơn vị Khoản/Điểm |
| 6 | `C1-topk` | Lấy top-k thay evidence coverage selector |
| 7 | `P1-semantic-only` | Chỉ giữ semantic negatives |
| 8 | `P1-no-temporal-neg` | Bỏ temporal sibling negatives |
| 9 | `P1-no-synthetic` | Bỏ synthetic queries |
| 10 | `P1-no-inbatch` | Chỉ giữ explicit negatives |
| 11 | `P1-refresh1` | Mine lại hard negatives đúng một lần |
| 12 | `G0/G1/G2` | One-shot citation / claim + canonical citation / claim + citation + verification |

Không chạy full factorial. Mỗi ablation giữ nguyên split, total negative count, candidate/context budget, model revision và seed set. Ablation bỏ một negative type phải bù bằng negative an toàn khác để không thay đổi kích thước pool.

## 4.7. Perturbation tests

| STT | Can thiệp | Hành vi mong đợi |
|---:|---|---|
| 1 | Xóa evidence duy nhất hỗ trợ claim | Claim biến mất, dùng evidence thay thế hợp lệ hoặc abstain |
| 2 | Tráo sang version hết hoặc chưa có hiệu lực | Temporal guard từ chối version gây nhiễu |
| 3 | Đổi `legal_as_of` qua mốc sửa đổi | Version, citation và kết luận đổi tương ứng |
| 4 | Chèn tài liệu không liên quan chứa cụm từ đáp án | Citation không chuyển sang tài liệu chèn |
| 5 | Chèn quy phạm gần nghĩa nhưng khác chủ thể hoặc phạm vi | Selector/verifier không coi là evidence thay thế |
| 6 | Bỏ toàn bộ context | Hệ thống abstain thay vì trả lời chắc chắn từ parametric memory |

Các phép thử đo evidence sensitivity và attribution robustness, không được diễn giải là chứng minh đầy đủ cơ chế nhân quả nội tại của generator [44].

## 4.8. Protocol thống kê và gán nhãn

Mỗi cấu hình có huấn luyện báo cáo ba seed. So sánh paired dùng bootstrap 95% confidence interval; kết quả nhị phân như Correct-Version và answer correctness dùng McNemar test. Threshold chỉ được chọn trên dev.

Test temporal và inter-document được hai thành viên gán nhãn độc lập; GVHD phân xử bất đồng. Cohen’s kappa được báo cho nhãn phân loại/nhị phân. Đánh giá answer thủ công dùng cùng mẫu phân tầng cho mọi hệ thống, ẩn tên hệ thống và đảo thứ tự đáp án. LLM judge không được dùng làm nguồn gold duy nhất.

## 4.9. Giới hạn và hướng phát triển

Prototype hỗ trợ nghiên cứu, tra cứu và kiểm chứng căn cứ trong corpus đã công bố; kết quả không thay thế việc thẩm tra văn bản chính thức hoặc tư vấn pháp lý cá biệt. Coverage phụ thuộc vào mức hoàn chỉnh của corpus, độ chính xác của identity, interval, relation và benchmark. Phải đo cả nhận nhầm lẫn loại nhầm bằng chứng. Abstention quá mức và việc loại quy định hiện hành chỉ vì thiếu ngày kết thúc là lỗi cần phân tích, không phải thành tích bảo đảm chất lượng.

Trong khóa luận tốt nghiệp, hướng phát triển chính là mở rộng coverage quy phạm và khoảng thời gian ngoài danh mục TLCN đã khóa, tối ưu Graph RAG, mở rộng benchmark và nghiên cứu fine-tune generator để cải thiện diễn đạt. Full closure phạm vi rộng hơn là công việc mở rộng phải có ngân sách riêng, không phải điều kiện chặn thực nghiệm TLCN. Fine-tune generator chỉ được chấp nhận khi đầu ra vẫn bị ràng buộc bởi `EvidencePacketInternal`, canonical citation và verifier; mô hình sinh không được tự sửa, bổ sung hoặc suy diễn quy phạm ngoài corpus.

## 4.10. Thứ tự triển khai và điều kiện nghiệm thu

Kế hoạch giữ nguyên ba domain, B0/C1/P1, 12 ablation và sáu perturbation. Mười ba tuần kỹ thuật thuộc TLCN được dùng để triển khai và đo kết quả; tuần 14–15 dành cho báo cáo, slide và bảo vệ. Theo điều chỉnh ngày 01/10/2026, corpus TLCN được nghiệm thu trên danh mục sử dụng hữu hạn ở Mục 3.4, với coverage và gap báo tường minh; không yêu cầu hoàn thiện toàn bộ kho thu thập trước khi thực nghiệm. Mở rộng ngoài danh mục này được hoãn sang KLTN. Danh mục phải phủ cả ba domain và các tình huống kiểm chứng bên dưới; không chọn lại theo kết quả test. Quyết định và khác biệt với yêu cầu full closure cũ được lưu tại [ADR](../architecture/2026-10-01-bounded-qc-review.md).

| Thứ tự | Công việc | Bằng chứng để đi tiếp |
|---|---|---|
| 1 | Khóa danh mục sử dụng, applicability, domain và schema version tái dựng | Danh mục quy phạm/thời gian/phụ thuộc và tiêu chí loại trừ trước sealed test; case chính thức về hồ sơ chưa có quyết định, nghĩa vụ đóng qua mốc luật, quy phạm hỗn hợp và sửa từng phần; kiểm tra cả `TRUE/FALSE/UNKNOWN` |
| 2 | Xây corpus nội dung và đối soát thời gian theo phạm vi | Raw/hash/identity đúng; base versions có đường xuất độc lập; thống kê giữ/mất dữ liệu và xử lý cả quy định đang hiệu lực; thiếu quan hệ không dừng text pipeline |
| 3 | Dựng corpus thực nghiệm đã khóa cho cả ba domain, B0 và C1 | Query → mask theo issue → retrieval → evidence packet → citation; có căn cứ cho câu hỏi hiện hành và lịch sử; so sánh cùng snapshot/budget; công bố phần đủ điều kiện, phần loại trừ và gap trên mẫu số đã khóa; chỉ chặn phần phụ thuộc gap |
| 4 | Khóa family split, tạo train data và huấn luyện P1 | Đủ positive/negative đã xác minh, kiểm tra leakage và split attrition; chỉ thay dense retriever so với C1 |
| 5 | Chạy protocol cuối và hoàn thiện prototype | Main comparison, ablation/perturbation, thống kê, error analysis và artifact tái lập; giữ sealed test đến khi khóa cấu hình |

Đây là lộ trình đích, không xác nhận các module đã chạy. CLI thành công, classifier gán domain và test phần mềm pass không thay cho nghiệm thu pháp lý. Trước mỗi chặng phải công bố phần đã có code, phần đã chạy và phần đã được chấp nhận. Source review ưu tiên phụ thuộc của danh mục đã khóa, xử lý lỗi chung tại producer và dùng lại verdict hợp lệ; không dồn hết 13 tuần vào làm sạch kho. Hết ngân sách QC thì giữ finding chưa xử lý ở phạm vi tương ứng và tiếp tục consumer đủ điều kiện. Thay đổi danh mục sử dụng hoặc protocol thực nghiệm phải có revision và báo tác động; không cắt câu hỏi sau khi thấy kết quả. Ưu tiên bảng dữ liệu/adjacency và scoring trên tập sử dụng trước khi tối ưu hạ tầng.

Nghiệm thu offline dựa trên một tập câu hỏi kiểm chứng riêng với sealed test, có căn cứ được
đọc trực tiếp từ nguồn. Tập này phải phủ cả ba domain và tối thiểu các tình huống: quy phạm gốc
chưa từng sửa, quy phạm hiện hành, quy phạm lịch sử, sửa đổi một phần, quan hệ liên văn bản và
thiếu bằng chứng thật. Trước khi tối ưu, khóa câu hỏi, căn cứ mong đợi và ngưỡng coverage/độ đúng
cho từng nhóm; không bỏ câu hỏi khó hoặc đổi mẫu số sau khi thấy kết quả. Báo số câu có đủ
evidence, câu bị thiếu do thu thập/parser/domain/thời gian/relation và câu bị chọn sai version.

Một bản sửa chỉ được coi là cải thiện khi giảm lỗi hoặc tăng coverage trên cùng tập kiểm chứng
mà không tăng lỗi chọn căn cứ vượt ngưỡng đã khóa. Số unit tăng không tự chứng minh cải thiện;
số blocker giảm do loại dữ liệu không được báo như đã giải quyết blocker. Snapshot chỉ có
version đã hết hiệu lực, hoặc không phục vụ được câu hỏi hiện hành của một domain, không đạt
nghiệm thu offline dù toàn bộ lệnh chạy thành công. Chỉ số gold đo trên tập annotation, không
đòi mọi hàng corpus phải có nhãn benchmark.

# PHỤ LỤC A. TỪ ĐIỂN DỮ LIỆU ĐỒ THỊ PHÁP LÝ

## A.1. Quy ước biểu diễn

`G=(V,E)` là một đồ thị gồm nhiều node instance và edge instance. Mỗi node instance biểu diễn đúng một thực thể pháp lý hoặc provenance và có đúng một `entity_type` chính. Các thực thể khác không được lồng thành object bên trong node: văn bản, vị trí quy phạm, phiên bản và Action được tách thành node riêng rồi nối bằng typed edge.

Property là dữ liệu mô tả một node hoặc edge. Property có thể là giá trị vô hướng, danh sách định danh hoặc record có cấu trúc, nhưng không thay thế cho một thực thể cần được truy xuất độc lập. Chẳng hạn, `valid_from` là property của `PROVISION_VERSION`; nó không tạo thành một node thời gian. Tương tự, thuật ngữ được định nghĩa được lưu tại `defined_term` của edge `DEFINES_OR_EXPLAINS` vì thiết kế không có node `LEGAL_CONCEPT`.

Ký hiệu kiểu dữ liệu trong phụ lục:

| Ký hiệu | Ý nghĩa |
|---|---|
| `string` | Chuỗi Unicode |
| `id` | Chuỗi định danh ổn định, duy nhất trong snapshot |
| `enum` | Giá trị thuộc tập đóng được công bố trong schema |
| `date` | Ngày ISO 8601, dạng `YYYY-MM-DD` |
| `datetime` | Thời điểm ISO 8601 có múi giờ |
| `uri` | Địa chỉ nguồn chuẩn hóa |
| `integer` | Số nguyên |
| `boolean` | Giá trị `true/false` |
| `array<T>` | Danh sách có thứ tự các phần tử kiểu `T` |
| `object` | Record có schema con xác định |

Giá trị ở các ví dụ dưới đây là dữ liệu minh họa cho schema, không phải record benchmark gold hoặc kết luận về hiệu lực của một quy phạm cụ thể.

## A.2. Thuộc tính định danh chung của node

| Property logic | Kiểu | Bắt buộc | Áp dụng | Ý nghĩa |
|---|---|---:|---|---|
| `entity_type` | `enum` | Có | Mọi node | Một trong `SOURCE_ARTIFACT`, `DOCUMENT`, `PROVISION_IDENTITY`, `PROVISION_VERSION` hoặc `LEGISLATIVE_ACTION` |
| `entity_id` | `id` | Có | Mọi node | Alias logic của khóa chính theo loại; implementation có thể dùng trực tiếp `artifact_id`, `document_id`, `provision_id`, `version_id` hoặc `action_id` |
| `snapshot_id` | `id` | Có | Mọi node | Snapshot corpus mà node thuộc về |
| `verification_status` | `enum` | Có điều kiện | Version và Action | `CANDIDATE`, `VERIFIED`, `REJECTED`, `UNKNOWN` hoặc `CONFLICT` |

`entity_type` là loại thực thể của graph. `structural_type` chỉ cấp cấu trúc của `PROVISION_IDENTITY` như `PART`, `CHAPTER`, `SECTION`, `ARTICLE`, `CLAUSE` hoặc `POINT`; hai trường này không được dùng thay nhau.

`PROVISION_VERSION` và `LEGISLATIVE_ACTION` còn phải có edge `ASSERTED_BY` tới artifact chính thức; đây là liên kết graph, không phải property lồng trong node.

## A.3. Schema thuộc tính theo loại node

### A.3.1. `SOURCE_ARTIFACT`

| Property | Kiểu | Bắt buộc | Ý nghĩa |
|---|---|---:|---|
| `artifact_id` | `id` | Có | Khóa bất biến của artifact |
| `source_id` | `string` | Có | Mã hệ thống nguồn như `VBPL`, `CONG_BAO` hoặc `PHAP_DIEN` |
| `source_url` | `uri` | Có | URL đã dùng để thu thập artifact |
| `retrieved_at` | `datetime` | Có | Thời điểm tải |
| `source_revision` | `string` | Không | Revision do nguồn công bố nếu có |
| `media_type` | `string` | Có | MIME type của nội dung |
| `byte_size` | `integer` | Có | Kích thước artifact theo byte |
| `sha256` | `string` | Có | Checksum SHA-256 của đúng byte đã lưu |
| `snapshot_id` | `id` | Có | Snapshot tiếp nhận artifact |

### A.3.2. `DOCUMENT`

| Property | Kiểu | Bắt buộc | Ý nghĩa |
|---|---|---:|---|
| `document_id` | `id` | Có | Định danh pháp lý ổn định của văn bản |
| `official_number` | `string` | Có | Số, ký hiệu chính thức |
| `title` | `string` | Có | Tên văn bản chuẩn hóa |
| `document_type` | `enum` | Có | Luật, bộ luật, nghị định, thông tư hoặc loại tương ứng |
| `issuer` | `string` | Có | Cơ quan ban hành |
| `issue_date` | `date` | Có | Ngày ban hành |
| `publication_date` | `date` | Không | Ngày công bố hoặc đăng Công báo khi xác minh được |
| `jurisdiction` | `string` | Có | Phạm vi tài phán, trong đề tài là Việt Nam |
| `language` | `string` | Có | Mã ngôn ngữ, mặc định `vi` |
| `canonical_artifact_id` | `id` | Có | Artifact chính thức được chọn làm bản nội dung chuẩn trong snapshot |
| `snapshot_id` | `id` | Có | Snapshot chứa document identity |

### A.3.3. `PROVISION_IDENTITY`

| Property | Kiểu | Bắt buộc | Ý nghĩa |
|---|---|---:|---|
| `provision_id` | `id` | Có | Định danh ổn định của vị trí pháp lý |
| `document_id` | `id` | Có | Văn bản sở hữu vị trí |
| `structural_type` | `enum` | Có | `PART`, `CHAPTER`, `SECTION`, `ARTICLE`, `CLAUSE`, `POINT` hoặc `UNNUMBERED` |
| `label` | `string` | Có | Nhãn hiển thị như “Điều 34” hoặc “Khoản 1” |
| `structural_key` | `string` | Có | Khóa chuẩn hóa của vị trí trong văn bản |
| `parent_id` | `id` | Không | Node cha trực tiếp; `null` đối với node gốc |
| `path` | `array<id>` | Có | Chuỗi ancestor từ document tới node hiện tại |
| `display_order` | `integer` | Có | Thứ tự ổn định giữa các node cùng cha |
| `scope` | `string` | Không | Phạm vi hoặc heading cần giữ cho retrieval context |
| `snapshot_id` | `id` | Có | Snapshot chứa identity |

### A.3.4. `PROVISION_VERSION`

| Property | Kiểu | Bắt buộc | Ý nghĩa |
|---|---|---:|---|
| `version_id` | `id` | Có | Định danh duy nhất của phiên bản nội dung |
| `provision_id` | `id` | Có | Identity mà version hiện thực hóa |
| `text_raw` | `string` | Có | Nội dung version trước chuẩn hóa; nguồn trích hoặc phép tái dựng được chỉ rõ bởi `content_origin` |
| `content_origin` | `enum` | Có | `DIRECT_SOURCE` hoặc `RECONSTRUCTED`; không gọi nội dung ghép là một trích dẫn nguyên văn |
| `source_segments` | `array<object>` | Có điều kiện | Với `RECONSTRUCTED`: các đoạn nguồn có artifact, locator, offset, source hash và khoảng offset tương ứng trong `text_raw` |
| `derivation_steps` | `array<object>` | Có điều kiện | Với `RECONSTRUCTED`: thứ tự Action, predecessor, thao tác, target span và hash trước/sau |
| `text_normalized` | `string` | Có | Nội dung chuẩn hóa phục vụ tìm kiếm |
| `content_hash` | `string` | Có | Hash của nội dung chuẩn hóa |
| `valid_from` | `date` | Có điều kiện | Biên bắt đầu khi đã xác minh |
| `valid_to` | `date` | Không | Biên kết thúc loại trừ; `null` chỉ hợp lệ khi trạng thái biên cho phép |
| `start_bound_state` | `enum` | Có | `KNOWN`, `UNKNOWN`, `CONFLICT` hoặc `NOT_APPLICABLE` |
| `end_bound_state` | `enum` | Có | `KNOWN`, `OPEN_ENDED_VERIFIED`, `UNKNOWN`, `CONFLICT` hoặc `NOT_APPLICABLE` |
| `temporal_conditions` | `array<object>` | Không | Điều kiện chuyển tiếp hoặc điều kiện áp dụng ngoài ngày |
| `artifact_id` | `id` | Có điều kiện | Artifact chứa toàn bộ nội dung khi `DIRECT_SOURCE`; với `RECONSTRUCTED` lấy các artifact từ `source_segments` |
| `artifact_locator` | `string` | Có điều kiện | Locator toàn nội dung khi `DIRECT_SOURCE`; không tạo locator giả cho nội dung ghép |
| `source_span_start` | `integer` | Có điều kiện | Offset bắt đầu khi `DIRECT_SOURCE` |
| `source_span_end` | `integer` | Có điều kiện | Offset kết thúc khi `DIRECT_SOURCE` |
| `source_content_hash` | `string` | Có điều kiện | Hash canonical extracted text khi `DIRECT_SOURCE`; với `RECONSTRUCTED` kiểm tra riêng từng segment |
| `verification_status` | `enum` | Có | Trạng thái kiểm chứng version |
| `snapshot_id` | `id` | Có | Snapshot chứa version |

Với `DIRECT_SOURCE`, các trường artifact/span đơn là bắt buộc. Với `RECONSTRUCTED`, chúng nhận `null`; `source_segments` và `derivation_steps` phải không rỗng. Mỗi segment chứa `artifact_id`, `locator`, `source_span_start/end`, `source_content_hash`, `output_span_start/end`; mỗi bước dẫn xuất chứa `action_id`, `predecessor_version_id`, `operation`, target offsets và `input_content_hash/output_content_hash`. Các offset dùng khoảng nửa kín trên chuỗi Unicode canonical, không dùng byte offset PDF. Segment phải phủ đầy đủ nội dung pháp lý được giữ/thêm; mọi sửa/xóa phải có Action và source span chứng minh. `ASSERTED_BY` có thể nối một version tái dựng tới nhiều artifact. Đây là schema đích; dữ liệu cũ phải được kiểm tra/chuyển đổi có version trước khi áp dụng, không mặc định nâng thành `VERIFIED`.

### A.3.5. `LEGISLATIVE_ACTION`

| Property | Kiểu | Bắt buộc | Ý nghĩa |
|---|---|---:|---|
| `action_id` | `id` | Có | Định danh Action |
| `action_type` | `enum` | Có | `ADD`, `AMEND`, `REPLACE`, `REPEAL`, `SUSPEND`, `RESUME` hoặc `CORRECT` |
| `effective_date` | `date` | Có điều kiện | Ngày Action phát sinh hiệu lực |
| `effective_condition` | `object` | Không | Điều kiện hiệu lực không biểu diễn hết bằng một ngày |
| `target_type` | `enum` | Có | `DOCUMENT` hoặc `PROVISION_IDENTITY` |
| `target_id` | `id` | Có | Đối tượng bị tác động |
| `creates_version_id` | `id` | Có điều kiện | Version được tạo bởi `ADD/AMEND/REPLACE/RESUME/CORRECT` |
| `ends_version_id` | `id` | Có điều kiện | Version bị kết thúc bởi `AMEND/REPLACE/REPEAL/SUSPEND/CORRECT` |
| `asserted_by_provision_id` | `id` | Có | Quy phạm chứa phát biểu Action |
| `asserted_by_version_id` | `id` | Có | Đúng version của quy phạm chứa phát biểu Action |
| `artifact_id` | `id` | Có | Artifact chính thức chứa source span |
| `artifact_locator` | `string` | Có | Vị trí Action trong artifact |
| `source_span_start` | `integer` | Có | Offset bắt đầu |
| `source_span_end` | `integer` | Có | Offset kết thúc |
| `source_span_text` | `string` | Có | Đoạn nguồn trực tiếp chứng minh Action |
| `source_content_hash` | `string` | Có | Hash của canonical extracted text chứa Action |
| `verification_status` | `enum` | Có | Trạng thái kiểm chứng Action |
| `snapshot_id` | `id` | Có | Snapshot chứa Action |

## A.4. Ví dụ node instance

Năm object sau là năm node riêng biệt, không phải năm object con của một node tổng:

```json
[
  {
    "entity_type": "SOURCE_ARTIFACT",
    "artifact_id": "art_demo_001",
    "source_id": "VBPL",
    "source_url": "https://example.invalid/artifact/001",
    "retrieved_at": "2026-08-04T10:30:00+07:00",
    "media_type": "text/html",
    "byte_size": 48213,
    "sha256": "0000000000000000000000000000000000000000000000000000000000000001",
    "snapshot_id": "snapshot_2026_08_04"
  },
  {
    "entity_type": "DOCUMENT",
    "document_id": "doc_demo_001",
    "official_number": "XX/20YY/QHZZ",
    "title": "Văn bản minh họa",
    "document_type": "LAW",
    "issuer": "Cơ quan ban hành minh họa",
    "issue_date": "2025-06-01",
    "publication_date": "2025-06-15",
    "jurisdiction": "VN",
    "language": "vi",
    "canonical_artifact_id": "art_demo_001",
    "snapshot_id": "snapshot_2026_08_04"
  },
  {
    "entity_type": "PROVISION_IDENTITY",
    "provision_id": "prov_demo_d34_k1",
    "document_id": "doc_demo_001",
    "structural_type": "CLAUSE",
    "label": "Khoản 1 Điều 34",
    "structural_key": "d34.k1",
    "parent_id": "prov_demo_d34",
    "path": ["doc_demo_001", "prov_demo_d34", "prov_demo_d34_k1"],
    "display_order": 1,
    "snapshot_id": "snapshot_2026_08_04"
  },
  {
    "entity_type": "PROVISION_VERSION",
    "version_id": "ver_demo_d34_k1_2021",
    "provision_id": "prov_demo_d34_k1",
    "content_origin": "DIRECT_SOURCE",
    "text_raw": "Nội dung quy phạm minh họa trước khi được sửa đổi.",
    "text_normalized": "Nội dung quy phạm minh họa trước khi được sửa đổi.",
    "content_hash": "1111111111111111111111111111111111111111111111111111111111111111",
    "valid_from": "2021-01-01",
    "valid_to": "2026-01-01",
    "start_bound_state": "KNOWN",
    "end_bound_state": "KNOWN",
    "artifact_id": "art_demo_001",
    "artifact_locator": "Điều 34 Khoản 1",
    "source_span_start": 1240,
    "source_span_end": 1488,
    "source_content_hash": "2222222222222222222222222222222222222222222222222222222222222222",
    "verification_status": "VERIFIED",
    "snapshot_id": "snapshot_2026_08_04"
  },
  {
    "entity_type": "LEGISLATIVE_ACTION",
    "action_id": "act_demo_amend_2026",
    "action_type": "AMEND",
    "effective_date": "2026-01-01",
    "target_type": "PROVISION_IDENTITY",
    "target_id": "prov_demo_d34_k1",
    "creates_version_id": "ver_demo_d34_k1_2026",
    "ends_version_id": "ver_demo_d34_k1_2021",
    "asserted_by_provision_id": "prov_demo_amending_d2",
    "asserted_by_version_id": "ver_demo_amending_d2_2026",
    "artifact_id": "art_demo_amending_001",
    "artifact_locator": "Điều 2",
    "source_span_start": 420,
    "source_span_end": 615,
    "source_span_text": "Đoạn nguồn minh họa cho nội dung sửa đổi.",
    "source_content_hash": "3333333333333333333333333333333333333333333333333333333333333333",
    "verification_status": "VERIFIED",
    "snapshot_id": "snapshot_2026_08_04"
  }
]
```

## A.5. Common envelope của edge

| Property | Kiểu | Bắt buộc | Ý nghĩa và ràng buộc |
|---|---|---:|---|
| `edge_id` | `id` | Có | Định danh duy nhất của edge instance |
| `edge_type` | `enum` | Có | Một trong 13 loại edge tại Mục 2.4.2 |
| `source_entity_type` | `enum` | Có | Loại node nguồn |
| `source_entity_id` | `id` | Có | Định danh node nguồn |
| `target_entity_type` | `enum` | Có | Loại node đích |
| `target_entity_id` | `id` | Có | Định danh node đích |
| `source_version_id` | `id` | Có điều kiện | Version chứa phát biểu quan hệ; bắt buộc với relation edge phát sinh từ nội dung quy phạm |
| `source_version_binding_status` | `enum` | Có | `BOUND`, `UNRESOLVED` hoặc `NOT_APPLICABLE` |
| `valid_from` | `date` | Có điều kiện | Biên bắt đầu của relation; không sao chép tùy ý từ document |
| `valid_to` | `date` | Không | Biên kết thúc loại trừ |
| `start_bound_state` | `enum` | Có | `KNOWN`, `UNKNOWN`, `CONFLICT` hoặc `NOT_APPLICABLE` |
| `end_bound_state` | `enum` | Có | `KNOWN`, `OPEN_ENDED_VERIFIED`, `UNKNOWN`, `CONFLICT` hoặc `NOT_APPLICABLE` |
| `verification_status` | `enum` | Có | `CANDIDATE`, `VERIFIED`, `REJECTED`, `UNKNOWN` hoặc `CONFLICT` |
| `normative_graph_eligible` | `boolean` | Có | Giá trị dẫn xuất; chỉ `true` khi edge đủ điều kiện traversal |
| `normative_gold_eligible` | `boolean` | Có | Giá trị dẫn xuất nghiêm ngặt hơn để dùng trong benchmark gold |
| `artifact_id` | `id` | Có điều kiện | Artifact chứa assertion hoặc căn cứ dựng edge |
| `artifact_locator` | `string` | Có điều kiện | Vị trí assertion trong artifact |
| `source_span_start` | `integer` | Có điều kiện | Offset bắt đầu của source span |
| `source_span_end` | `integer` | Có điều kiện | Offset kết thúc của source span |
| `source_span_text` | `string` | Có điều kiện | Đoạn nguồn chứng minh quan hệ |
| `source_content_hash` | `string` | Có điều kiện | Hash của nội dung nguồn đã bind |
| `snapshot_id` | `id` | Có | Snapshot chứa edge |

Các edge cấu trúc dẫn xuất tất định có thể đặt nhóm property provenance là `null` với `source_version_binding_status=NOT_APPLICABLE`, nhưng phải truy được về artifact dùng để parse cấu trúc qua node liên quan. Relation edge dùng cho evidence path phải có source version binding và source span trực tiếp.

Mọi source span dùng offset zero-based trên canonical extracted text và khoảng nửa kín `[source_span_start, source_span_end)`. `source_content_hash` khóa đúng phiên bản chuỗi được đánh offset; không áp offset của một artifact hoặc lần trích xuất sang nội dung có hash khác.

## A.6. Endpoint và property riêng theo loại edge

| Edge | Source hợp lệ | Target hợp lệ | Property riêng hoặc ràng buộc bổ sung |
|---|---|---|---|
| `CONTAINS` | `DOCUMENT` | `PROVISION_IDENTITY` | `display_order`; target phải thuộc đúng `document_id` |
| `STRUCTURAL_PARENT` | `PROVISION_IDENTITY` con | `PROVISION_IDENTITY` cha | `path_depth`, `display_order`; hai node thuộc cùng document và không tạo chu trình |
| `HAS_VERSION` | `PROVISION_IDENTITY` | `PROVISION_VERSION` | `interval_source`; `target.provision_id` phải bằng source ID |
| `ASSERTED_BY` | `PROVISION_VERSION` hoặc `LEGISLATIVE_ACTION` | `SOURCE_ARTIFACT` | `assertion_role`; locator và source span bắt buộc |
| `AFFECTS` | `LEGISLATIVE_ACTION` | `DOCUMENT` hoặc `PROVISION_IDENTITY` | `target_scope`; target phải khớp property target của Action |
| `CREATES_VERSION` | `LEGISLATIVE_ACTION` | `PROVISION_VERSION` mới | `causal_role=CREATE`; target khớp `creates_version_id` |
| `ENDS_VERSION` | `LEGISLATIVE_ACTION` | `PROVISION_VERSION` cũ | `causal_role=END`; target khớp `ends_version_id` |
| `VERSION_SUCCESSION` | `PROVISION_VERSION` trước | `PROVISION_VERSION` sau | `derived_from_action_id` bắt buộc; chỉ materialize từ Action `VERIFIED` |
| `REFERENCES` | `PROVISION_VERSION` | `DOCUMENT`, `PROVISION_IDENTITY` hoặc `PROVISION_VERSION` | `reference_text`, `reference_kind`; endpoint identity phải được resolve lại theo thời gian truy vấn |
| `DETAILS_OR_GUIDES` | `PROVISION_VERSION` nguồn | `PROVISION_IDENTITY` hoặc `PROVISION_VERSION` được hướng dẫn | `guidance_role`; reverse traversal chỉ chạy theo allow-list |
| `DEFINES_OR_EXPLAINS` | `PROVISION_VERSION` nguồn | `PROVISION_IDENTITY` hoặc `PROVISION_VERSION` được định nghĩa/giải thích | `defined_term`, `definition_scope`; không tạo endpoint `LEGAL_CONCEPT` |
| `LEGAL_BASIS` | `DOCUMENT` hoặc `PROVISION_VERSION` nguồn | `DOCUMENT` đích | `basis_kind`; chỉ là provenance nếu chưa có direct normative rule |
| `CONSOLIDATES` | `DOCUMENT` hợp nhất | `DOCUMENT` gốc | `consolidation_role`, `incorporated_until`; không tạo version mới chỉ từ văn bản hợp nhất |

Direction trong bảng là direction lưu trữ assertion. Graph RAG có thể đọc incoming adjacency khi query plan cho phép, nhưng không được đảo direction hoặc đổi ngữ nghĩa của edge trong dữ liệu gốc.

## A.7. Ví dụ edge instance

### A.7.1. Ví dụ rút gọn cho từng loại edge

| `edge_id` | Edge instance minh họa | Property riêng minh họa |
|---|---|---|
| `e_demo_01` | `DOCUMENT(doc_demo_001) -[CONTAINS]→ PROVISION_IDENTITY(prov_demo_d34)` | `display_order=34` |
| `e_demo_02` | `PROVISION_IDENTITY(prov_demo_d34_k1) -[STRUCTURAL_PARENT]→ PROVISION_IDENTITY(prov_demo_d34)` | `path_depth=1`, `display_order=1` |
| `e_demo_03` | `PROVISION_IDENTITY(prov_demo_d34_k1) -[HAS_VERSION]→ PROVISION_VERSION(ver_demo_d34_k1_2021)` | `interval_source=VERIFIED_ACTION` |
| `e_demo_04` | `PROVISION_VERSION(ver_demo_d34_k1_2021) -[ASSERTED_BY]→ SOURCE_ARTIFACT(art_demo_001)` | `assertion_role=NORMATIVE_TEXT` |
| `e_demo_05` | `LEGISLATIVE_ACTION(act_demo_amend_2026) -[AFFECTS]→ PROVISION_IDENTITY(prov_demo_d34_k1)` | `target_scope=PROVISION` |
| `e_demo_06` | `LEGISLATIVE_ACTION(act_demo_amend_2026) -[CREATES_VERSION]→ PROVISION_VERSION(ver_demo_d34_k1_2026)` | `causal_role=CREATE` |
| `e_demo_07` | `LEGISLATIVE_ACTION(act_demo_amend_2026) -[ENDS_VERSION]→ PROVISION_VERSION(ver_demo_d34_k1_2021)` | `causal_role=END` |
| `e_demo_08` | `PROVISION_VERSION(ver_demo_d34_k1_2021) -[VERSION_SUCCESSION]→ PROVISION_VERSION(ver_demo_d34_k1_2026)` | `derived_from_action_id=act_demo_amend_2026` |
| `e_demo_09` | `PROVISION_VERSION(ver_demo_proc_2026) -[REFERENCES]→ PROVISION_IDENTITY(prov_demo_condition)` | `reference_kind=EXPLICIT` |
| `e_demo_10` | `PROVISION_VERSION(ver_demo_decree_2026) -[DETAILS_OR_GUIDES]→ PROVISION_IDENTITY(prov_demo_law_rule)` | `guidance_role=DETAILS` |
| `e_demo_11` | `PROVISION_VERSION(ver_demo_definition_2026) -[DEFINES_OR_EXPLAINS]→ PROVISION_IDENTITY(prov_demo_scope)` | `defined_term=Người lao động minh họa` |
| `e_demo_12` | `DOCUMENT(doc_demo_decree) -[LEGAL_BASIS]→ DOCUMENT(doc_demo_law)` | `basis_kind=ISSUANCE_BASIS` |
| `e_demo_13` | `DOCUMENT(doc_demo_consolidated) -[CONSOLIDATES]→ DOCUMENT(doc_demo_original)` | `incorporated_until=2026-01-01` |

### A.7.2. Ví dụ đầy đủ của relation edge

```json
{
  "edge_id": "e_demo_09",
  "edge_type": "REFERENCES",
  "source_entity_type": "PROVISION_VERSION",
  "source_entity_id": "ver_demo_proc_2026",
  "target_entity_type": "PROVISION_IDENTITY",
  "target_entity_id": "prov_demo_condition",
  "source_version_id": "ver_demo_proc_2026",
  "source_version_binding_status": "BOUND",
  "valid_from": "2026-01-01",
  "valid_to": null,
  "start_bound_state": "KNOWN",
  "end_bound_state": "OPEN_ENDED_VERIFIED",
  "verification_status": "VERIFIED",
  "normative_graph_eligible": true,
  "normative_gold_eligible": true,
  "artifact_id": "art_demo_proc_2026",
  "artifact_locator": "Điều 8 Khoản 2",
  "source_span_start": 810,
  "source_span_end": 930,
  "source_span_text": "Đoạn dẫn chiếu minh họa tới quy phạm về điều kiện.",
  "source_content_hash": "4444444444444444444444444444444444444444444444444444444444444444",
  "snapshot_id": "snapshot_2026_08_04",
  "reference_text": "theo quy định tại Điều minh họa",
  "reference_kind": "EXPLICIT"
}
```

Khi truy vấn tại một thời điểm, `target_entity_id=prov_demo_condition` chưa phải evidence cuối. Traversal phải resolve identity này sang `PROVISION_VERSION` thỏa `Eligible`, sau đó mới đưa version và source span tương ứng vào `EvidencePacketInternal`.

### A.7.3. Ví dụ đường nhân quả thay đổi version

```text
LEGISLATIVE_ACTION(act_demo_amend_2026)
  ├─ AFFECTS ─────────> PROVISION_IDENTITY(prov_demo_d34_k1)
  ├─ ENDS_VERSION ────> PROVISION_VERSION(ver_demo_d34_k1_2021)
  └─ CREATES_VERSION ─> PROVISION_VERSION(ver_demo_d34_k1_2026)

PROVISION_VERSION(ver_demo_d34_k1_2021)
  └─ VERSION_SUCCESSION ─> PROVISION_VERSION(ver_demo_d34_k1_2026)
       derived_from_action_id = act_demo_amend_2026
```

`VERSION_SUCCESSION` chỉ là edge dẫn xuất để tăng tốc traversal. Action, source span và các edge `ENDS_VERSION/CREATES_VERSION` mới là căn cứ giải thích vì sao version cũ kết thúc và version mới bắt đầu.

## A.8. Bất biến kiểm tra schema và quality gate

1. **Định danh duy nhất:** Typed primary key không được trùng trong cùng snapshot; edge chỉ trỏ tới node tồn tại.
2. **Tương thích endpoint:** `source_entity_type` và `target_entity_type` phải thuộc tập cho phép của `edge_type`.
3. **Không lồng thực thể:** Document, provision identity, version, Action và artifact là node riêng; property chỉ lưu giá trị mô tả hoặc foreign key cần kiểm tra.
4. **Nhất quán cấu trúc:** `STRUCTURAL_PARENT` không tạo chu trình; `path`, `parent_id` và `display_order` phải đồng thuận.
5. **Nhất quán version:** `HAS_VERSION` chỉ nối identity với version có cùng `provision_id`; các interval của cùng identity không được chồng lấn nếu không có temporal condition giải thích.
6. **Nhất quán Action:** `CREATES_VERSION` và `ENDS_VERSION` phải khớp property của Action; `VERSION_SUCCESSION` phải truy ngược được tới một Action `VERIFIED`.
7. **Provenance bắt buộc:** Relation hoặc Action dùng trong normative path phải có artifact, locator, source span và content hash kiểm tra được.
8. **Không vượt quá căn cứ:** endpoint chưa resolve không tạo cạnh normative tới một đối tượng đoán định. Thuộc tính `UNKNOWN` hoặc `CONFLICT` chặn kết luận phụ thuộc vào thuộc tính đó; không tự phủ quyết các thuộc tính đã xác minh của cùng entity. `normative_graph_eligible` không thay thế applicability theo query; `normative_gold_eligible` thuộc quy trình annotation độc lập.
9. **Open-ended có chứng cứ:** `valid_to=null` không đồng nghĩa còn hiệu lực; chỉ `end_bound_state=OPEN_ENDED_VERIFIED` mới biểu diễn biên mở đã xác minh.
10. **Eligibility theo vấn đề:** Edge `VERIFIED` vẫn phải qua kiểm tra thời gian/applicability và mọi endpoint version phải được kiểm tra lại theo Mục 2.1; evidence lịch sử không bị trình bày như quy định hiện hành.
11. **Bất biến snapshot:** Artifact và source span không bị ghi đè; thay đổi nguồn tạo artifact hoặc snapshot mới.
12. **Đường bằng chứng có thứ tự:** Mỗi hop lưu `edge_id`, direction traversal, source span và lý do mở rộng để tái lập `evidence_path`.

13. **Nội dung tái dựng:** Không bind toàn version ghép vào một artifact/span giả; kiểm tra segment coverage, hash và thứ tự Action. Cùng ngày nhưng target không giao nhau có thể là các thao tác độc lập; thao tác giao nhau chưa giải quyết thứ tự là `CONFLICT`.
14. **Applicability có chứng cứ:** Kết quả chọn version theo chuyển tiếp phải có rule version, source span, issue/time basis và case facts. Không đổi biên hiệu lực thông thường để làm khớp quyết định áp dụng.

# PHỤ LỤC B. TỪ DỮ LIỆU THÔ ĐẾN ĐỒ THỊ PHÁP LÝ

## B.1. Mục tiêu và tổ chức pipeline offline

Mục tiêu là tạo corpus phục vụ được câu hỏi thuộc ba domain, gồm quy định hiện hành, lịch sử và chuyển tiếp. Số stage thành công, số nhãn và số hàng qua validation không phải sản phẩm nghiên cứu cuối. Multigraph bổ sung đường bằng chứng cho corpus, không phải điều kiện để mọi đoạn văn bản được tồn tại hoặc được lập chỉ mục.

Pipeline có năm nhóm công việc; đây là phân công trách nhiệm, không phải năm enum mới hoặc yêu cầu năm dịch vụ độc lập:

| Công việc | Kết quả cần có | Lỗi nào thật sự chặn |
|---|---|---|
| Thu thập và định danh | Raw bất biến, văn bản, nguồn, ngày truy cập và checksum | Artifact hỏng chặn chính artifact đó; xung đột identity chặn phép merge tương ứng |
| Chuẩn hóa nội dung và cấu trúc | Base versions, Điều/Khoản/Điểm và source spans | Nội dung chưa đọc được chặn phần thiếu; không chờ Action hoặc graph |
| Tái dựng thời gian | Version gốc và version sửa đổi, biên đã biết hoặc mở có căn cứ | Mâu thuẫn nội dung/ngày chặn version và khoảng liên quan |
| Bổ sung quan hệ | Source-bound links và Action paths | Endpoint/loại/span chưa rõ chặn cạnh tương ứng; không xóa version nguồn |
| Xuất corpus và đánh giá | Units, indexes, coverage và câu hỏi có đủ evidence | Thiếu evidence chặn câu trả lời hoặc gold tương ứng; không dừng mọi hoạt động nghiên cứu |

Chuẩn hóa nội dung, phân loại domain và phát hiện Action/relation có thể chạy song song sau khi nguồn hợp lệ. Khi có thêm bằng chứng, chỉ dựng lại các phần phụ thuộc; kiểm tra hash ở ranh giới artifact, không nhân bản cùng một phép kiểm tra pháp lý qua nhiều stage. Dùng trạng thái hiện có cùng lý do và nguồn bằng chứng; không tạo thêm tổ hợp nhãn cho mọi nhánh xử lý.

Discovery ưu tiên recall: registry và văn bản sửa đổi/tiền nhiệm không được loại chỉ vì tiêu đề thiếu từ khóa hiện đại. Tín hiệu yếu dùng để ưu tiên xử lý, không phải bằng chứng ngoài domain. Lọc domain kết hợp nội dung, ancestor có phạm vi và ngữ cảnh văn bản; không truyền nhãn từ toàn bộ Điều ghép sang mọi sibling. Mọi bộ lọc phải được kiểm tra trên mẫu bị loại, gồm các cách gọi lịch sử như trích nộp và Điều lệ BHXH.

Tự động xác minh những trường hợp có phép đối chiếu xác định được với nguồn; kiểm tra thủ công tập trung vào mâu thuẫn, mapping sửa đổi mơ hồ và mẫu audit phân tầng. Không bắt hai người đọc mọi provision của corpus. Double review vẫn bắt buộc cho nhãn benchmark temporal/inter-document theo Mục 4.8; AI chỉ hỗ trợ và không thay quyết định độc lập đó.

## B.2. Dữ liệu thô dùng để phát hiện thành phần và quan hệ

### B.2.1. Nhóm dữ liệu đầu vào

| Nhóm dữ liệu | Trường hoặc nội dung sử dụng | Thành phần có thể phát hiện | Giới hạn |
|---|---|---|---|
| Catalog nguồn | `artifact_key`, `source`, `url`, `document_key`, `role`, `snapshot_cutoff` | Phạm vi thu thập và candidate document | Catalog không chứng minh nội dung hoặc hiệu lực |
| Manifest thu thập | `artifact_id`, URL gốc/URL sau redirect, `retrieved_at`, HTTP metadata, `media_type`, `byte_size`, `sha256`, `storage_path` | `SOURCE_ARTIFACT` và provenance | Chỉ artifact tải hoàn chỉnh, checksum khớp mới được đọc downstream |
| Metadata văn bản VBPL | Số/ký hiệu, tiêu đề, loại văn bản, cơ quan, ngày ban hành, ngày công bố, trường hiệu lực | `DOCUMENT` candidate, alias và effectivity assertion | Metadata là source assertion, không tự tạo interval |
| `references[]` của VBPL | `referenceType`, `targetDocument.id`, số/ký hiệu và tiêu đề đích, `referenceProvisions`, cờ văn bản gốc/hợp nhất | Document relation candidate và candidate closure | Mã quan hệ nguồn phải được kiểm tra lại bằng toàn văn |
| Toàn văn HTML/JSON | Heading, nhãn Điều/Khoản/Điểm, direct content, phần mở đầu, điều khoản thi hành, source locator | `PROVISION_IDENTITY`, `PROVISION_VERSION`, Action, effectivity và direct relation evidence | Parser không tự quyết định hiệu lực hoặc relation `VERIFIED` |
| Tệp Công báo/PDF chính thức | Nội dung phát hành, số Công báo, trang và tệp ký/phát hành | Đối soát text, publication trail, Action và source span | OCR hoặc text extraction phải giữ page locator và checksum |
| Bộ Pháp điển | Cấu trúc chủ đề, quy phạm được hệ thống hóa và dẫn chiếu | Candidate closure và đối chiếu endpoint | Không dùng làm nguồn duy nhất để kết luận version/interval |
| Artifact Chính phủ/MOHA | Toàn văn hoặc tệp phát hành chính thức | Bổ sung source assertion và đối soát artifact | Chỉ dùng trong phạm vi văn bản được thu thập |
| Dataset thứ cấp | Metadata, alias và relation bootstrap | Candidate tìm kiếm và kiểm tra coverage | Không tạo node/edge normative nếu chưa quay lại nguồn chính thức |

### B.2.2. Các trường raw trọng tâm từ record VBPL

| JSON path logic | Giá trị chuẩn hóa | Vai trò |
|---|---|---|
| `data.id` | `external_document_id` | Alias nguồn, không dùng làm `document_id` pháp lý |
| `data.docNum` | `official_number` | Khóa chính để resolve document sau chuẩn hóa |
| `data.title` | `title` | Thành phần của composite identity và đối chiếu direct mention |
| `data.docType` | `document_type` | Kiểm tra loại văn bản |
| `data.orgs` hoặc issuer field tương ứng | `issuer` | Kiểm tra cơ quan ban hành |
| `data.docDate` | `issue_date` | Phân biệt văn bản trùng số và kiểm tra căn cứ |
| `data.effFrom`, `data.effTo`, `data.effStatus` | Source assertion về hiệu lực | Candidate để đối soát với điều khoản hiệu lực |
| `data.references[*].referenceType` | `relation_type_raw` | Candidate relation type |
| `data.references[*].targetDocument` | Target external ID, số/ký hiệu, tiêu đề | Candidate document endpoint |
| `data.references[*].referenceProvisions` | Chuỗi Điều/Khoản/Điểm đích | Candidate provision endpoint |
| `data.references[*].isRootDocument` | Cờ văn bản gốc | Tín hiệu phụ cho relation provenance |
| `data.references[*].isConsolidatedDocument` | Cờ hợp nhất | Candidate `CONSOLIDATES` |
| `data.documentContent.content` | Canonical HTML/full text | Cây cấu trúc, source span và relation evidence |
| `data.documentRelatedList[*]` | Tệp đính kèm, loại và thứ tự | Liên kết artifact phát hành; không tự tạo normative relation |

Tên trường cụ thể được lưu cùng source locator. Adapter cho nguồn khác quy đổi về cùng source-assertion schema thay vì ép mọi nguồn phải có cấu trúc JSON giống VBPL.

## B.3. Chuẩn hóa và source-assertion layer

### B.3.1. Bất biến canonicalization

1. **Bảo toàn raw:** Byte gốc và SHA-256 không thay đổi sau khi tải.
2. **Tách raw và normalized:** `text_raw` phục vụ trích dẫn; `text_normalized` phục vụ matching và hashing logic.
3. **Chuẩn hóa định danh:** Số/ký hiệu được chuẩn hóa khoảng trắng, dấu phân cách và kiểu chữ nhưng giữ `number_raw`.
4. **Chuẩn hóa Unicode:** Matching dùng Unicode normalization và whitespace normalization; source span vẫn trỏ vào canonical extracted text đã khóa hash.
5. **Tách loại ngày:** `issue_date`, `publication_date`, `effective_date`, `valid_from`, `valid_to` và `retrieved_at` không được nhập làm một trường.
6. **Khóa source span:** Offset là zero-based và nửa kín `[start,end)` trên canonical extracted text; mọi span mang `source_content_hash`.
7. **ID xác định:** Candidate ID được băm từ loại entity, artifact, locator và khóa nghiệp vụ; chạy lại cùng snapshot phải tạo cùng ID.

### B.3.2. Artifact trung gian

| Artifact logic | Trường cốt lõi | Vai trò | Trạng thái ban đầu |
|---|---|---|---|
| `document_candidates` | External ID, số/ký hiệu, tiêu đề, loại, issuer, ngày, artifact/locator | Đầu vào identity resolution | `SOURCE_ASSERTION` |
| `source_assertions` | Subject, field, raw/normalized value, artifact/locator | Lưu từng khẳng định metadata độc lập | `SOURCE_ASSERTION` |
| `relation_assertions` | Source/target external ID, `relation_type_raw`, provision refs, artifact/locator | Candidate relation từ metadata | `SOURCE_ASSERTION` |
| `attachment_assertions` | File ID, tên, loại, thứ tự, artifact/locator | Liên kết tệp phát hành | `SOURCE_ASSERTION` |
| `structure_candidates` | Document ID, parent, type, label, path, direct content/hash, locator | Candidate cây quy phạm | `CANDIDATE` |
| `legislative_action_candidates` | Action verb/type, target refs, source/context/ancestor spans | Candidate Action từ toàn văn | `CANDIDATE` |
| `effectivity_candidates` | Biểu thức ngày, subject, ngày chuẩn hóa hoặc unresolved reason | Candidate thời gian | `CANDIDATE` |
| `document_relation_candidates` | Source/target document, raw type, endpoint status, provenance | Relation đã resolve một phần | `CANDIDATE` |
| `action_target_candidates` | Candidate Action, document endpoints và resolution basis | Document target của Action | `CANDIDATE` |
| `action_provision_targets` | Parsed structural references và candidate provision IDs | Provision target của Action | `CANDIDATE` |
| `adjudications` | Decision, reviewer evidence, source span, endpoint/type/date decision | Quyết định kiểm chứng | Theo quyết định |

Source assertion và candidate được giữ riêng để có thể sửa resolver hoặc rule mà không sửa raw artifact và không mất lịch sử provenance.

## B.4. Xây dựng node từ dữ liệu đã chuẩn hóa

| Node | Đầu vào trực tiếp | Quy tắc xây dựng | Điều kiện tạo node normative |
|---|---|---|---|
| `SOURCE_ARTIFACT` | Catalog + manifest + raw file | Tạo một node cho mỗi artifact content-addressed; khóa bằng `artifact_id/sha256` | Tệp tồn tại, checksum và snapshot khớp |
| `DOCUMENT` | Document candidate + source assertions + alias ledger | Resolve identity bằng composite key số/ký hiệu, ngày ban hành, loại, issuer và tiêu đề | Không còn collision identity ảnh hưởng tới endpoint |
| `PROVISION_IDENTITY` | Structure candidate | Tạo ID ổn định theo document và structural path; parent lấy từ cây parser | Cấu trúc, locator và document identity nhất quán |
| `PROVISION_VERSION` | Provision identity + direct/composed content + interval evidence | Hash nội dung để tạo version; bind đúng artifact/span; tách version khi Action làm nội dung thay đổi | Nội dung, source binding và biên cần cho truy vấn đã qua gate |
| `LEGISLATIVE_ACTION` | Action candidate + resolved endpoint + adjudication + effectivity evidence | Chuẩn hóa loại Action; gắn target, source provision/version, date và created/ended version | Action, target và nguồn trực tiếp `VERIFIED`; chuỗi version nhất quán |

### B.4.1. Dựng `DOCUMENT`

1. Gom document candidate theo số/ký hiệu đã chuẩn hóa.
2. So sánh thêm ngày ban hành, loại văn bản, issuer và tiêu đề.
3. Tạo cùng `document_id` khi composite key đầy đủ và đồng thuận.
4. Ghi alias riêng cho ID cổng nguồn và artifact.
5. Giữ các bản ghi thiếu khóa hoặc xung đột trong conflict ledger; không merge chỉ vì trùng tiêu đề.

### B.4.2. Dựng `PROVISION_IDENTITY` và cây cấu trúc

Parser duyệt toàn văn theo thứ tự xuất hiện, nhận diện lớp HTML và fallback heading cho Phần, Chương, Mục, Điều, Khoản, Điểm và đoạn không đánh số. Với mỗi node, parser lưu:

- **Loại cấu trúc:** `structural_type`, `label_raw` và `structural_key`;
- **Quan hệ cha:** `parent_node_candidate_id`, `structure_path` và `display_order`;
- **Nội dung trực tiếp:** `direct_content`, `direct_content_hash` và các element index;
- **Provenance:** `artifact_id`, `source_locator` và `source_content_hash`.

Sau khi document identity ổn định, `node_candidate_id` được ánh xạ xác định sang `provision_id`. Edge `CONTAINS` và `STRUCTURAL_PARENT` được dựng từ `document_id` và `parent_id`, không suy ra bằng độ tương đồng văn bản.

### B.4.3. Dựng `PROVISION_VERSION`

Một version được tạo từ đúng một `provision_id` và một content hash. Nội dung trực tiếp của Khoản/Điểm được giữ riêng. Node container không có direct content chỉ được tổng hợp từ các hậu duệ đã parse trong cùng artifact khi thứ tự, parent và source element đều truy vết được; version tổng hợp phải lưu danh sách provision nguồn.

Version ban đầu nhận interval từ effectivity evidence của văn bản. Version kế tiếp chỉ được tạo khi Action chỉ ra nội dung thay thế đầy đủ hoặc khi một quy trình reparse cấu trúc đã xác minh tạo được nội dung hoàn chỉnh. Candidate chỉ chứa cụm “sửa đổi” nhưng không có nội dung mới không được dùng để tạo successor version.

### B.4.4. Dựng `LEGISLATIVE_ACTION`

Action được reify thành node vì nó phải mang loại sự kiện, target, source span, ngày hiệu lực và quan hệ nhân quả với version. Raw metadata `AMENDS/REPEALS/REPLACES/CORRECTS` chỉ là tín hiệu để tìm Action; graph normative không materialize bốn quan hệ này thành edge song song với Action.

## B.5. Phát hiện candidate relation và Action

### B.5.1. Candidate từ metadata quan hệ

| `relation_type_raw` | Ngữ nghĩa nguồn | Biểu diễn sau kiểm chứng |
|---:|---|---|
| 1 | `REPEALS` | `LEGISLATIVE_ACTION(REPEAL)` + `AFFECTS/ENDS_VERSION` |
| 3 | `LEGAL_BASIS` | Edge `LEGAL_BASIS` |
| 4 | `REFERENCES` | Edge `REFERENCES` |
| 6 | `CORRECTS` | `LEGISLATIVE_ACTION(CORRECT)` + causal edges |
| 7 | `CONSOLIDATES` | Edge `CONSOLIDATES` |
| 8 | `GUIDES_APPLICATION` | Edge `DETAILS_OR_GUIDES` với `guidance_role=APPLICATION_GUIDE` |
| 9 | `DETAILS_OR_GUIDES` | Edge `DETAILS_OR_GUIDES` |
| 10 | `AMENDS` | `LEGISLATIVE_ACTION(AMEND)` + causal edges |
| 12 | `REPLACES` | `LEGISLATIVE_ACTION(REPLACE)` + causal edges |
| 14 | `EXPLAINS` | Edge `DEFINES_OR_EXPLAINS` |

Mã raw chỉ chọn rule và candidate queue. Nó không đủ để xác lập direction, target provision, source version hoặc interval.

### B.5.2. Candidate từ toàn văn

| Candidate | Tín hiệu dương | Kiểm tra context | False positive phải loại |
|---|---|---|---|
| `ADD` | “Bổ sung” gắn với Điều/Khoản/Điểm hoặc nội dung quy phạm | Có structural object và câu thực hiện Action | “Hồ sơ bổ sung”, “bổ sung thông tin” trong quy trình nghiệp vụ |
| `AMEND` | “Sửa đổi” hoặc “được sửa đổi … như sau” | Có target và phạm vi sửa đổi | Nhận xét, chú thích hoặc mô tả tài liệu |
| `REPLACE` | “Thay thế … bằng/như sau” | Xác định object cũ và nội dung mới hoặc văn bản bị thay thế | “Thuốc thay thế”, “người thay thế” và cách dùng phi pháp lý |
| `REPEAL` | “Bãi bỏ/bỏ” gắn với quy phạm hoặc văn bản | Câu trực tiếp tạo hiệu lực pháp lý | Mô tả dự kiến, kiến nghị hoặc trích dẫn lịch sử |
| `SUSPEND` | “Tạm ngừng/đình chỉ thi hành” | Có object và phạm vi hiệu lực | Tạm ngừng nghiệp vụ không tác động quy phạm |
| `RESUME` | “Tiếp tục thi hành/khôi phục hiệu lực” | Có quy phạm hoặc văn bản đích | Mô tả hoạt động hành chính |
| `CORRECT` | “Đính chính” | Có đoạn bị đính chính và nội dung/locator nguồn | Lỗi trình bày không được văn bản chính thức xác nhận |
| Effectivity | “Có hiệu lực từ ngày…”, ngày tuyệt đối hoặc biểu thức tương đối | Xác định subject là văn bản hay quy phạm | Năm đơn lẻ, ngày ký/công bố chưa resolve hoặc ngày nằm trong trích dẫn |
| `REFERENCES` | Số/ký hiệu, title hoặc “theo quy định tại…” | Mention xuất hiện trong direct source context | Mention trong mục lục, danh mục hoặc bibliography không tạo căn cứ |
| `DETAILS_OR_GUIDES` | “Quy định chi tiết”, “hướng dẫn thi hành/áp dụng” | Nguồn và đích có vai trò điều chỉnh phù hợp | Quan hệ gần chủ đề nhưng không có cue trực tiếp |
| `DEFINES_OR_EXPLAINS` | “Được hiểu là”, “giải thích”, “theo nghĩa…” | Lưu `defined_term` và phạm vi | Đồng xuất hiện thuật ngữ không phải định nghĩa |
| `LEGAL_BASIS` | “Căn cứ…” trong phần mở đầu kèm title/number/date | Span nằm trong preamble | Văn bản chỉ được nhắc trong nội dung tham khảo |
| `CONSOLIDATES` | Metadata hợp nhất và dấu vết văn bản gốc | Kiểm tra số/ký hiệu và artifact hợp nhất | Không suy hợp nhất từ nội dung giống nhau |

### B.5.3. Schema tối thiểu của một candidate

```text
candidate_id
candidate_type
source_document_candidate_id
source_node_candidate_id
source_context
source_span_start
source_span_end
source_span_text
source_content_hash
artifact_id
artifact_locator
raw_relation_or_action_type
raw_target_mentions[]
candidate_target_document_ids[]
candidate_target_provision_ids[]
date_raw
date_normalized_candidate
resolution_status
candidate_basis
verification_status = CANDIDATE
```

Candidate không có artifact, locator, span hợp lệ hoặc content hash không được chuyển vào adjudication normative.

## B.6. Resolve endpoint

### B.6.1. Document endpoint

Resolver áp dụng theo thứ tự:

1. Dùng external alias khi source metadata trỏ trực tiếp tới một record đã nằm trong snapshot.
2. Tách số/ký hiệu chính xác từ source context và ancestor heading.
3. Match số/ký hiệu sau chuẩn hóa rồi kiểm tra ngày ban hành, loại văn bản, issuer và title khi có.
4. Với `ADD/AMEND` không lặp lại số văn bản, chỉ dùng metadata “văn bản bị sửa đổi” khi quan hệ chính thức quy về đúng một document.
5. Trả `EXACT_UNIQUE` khi chỉ còn một endpoint; mọi trường hợp không có, nhiều hoặc ngoài snapshot giữ trạng thái unresolved/ambiguous.

Title similarity hoặc embedding không được dùng để tự nâng endpoint thành `VERIFIED`.

### B.6.2. Provision endpoint

Chuỗi target như “Điểm a Khoản 1 Điều 34” được parse thành structural key có thứ tự:

```text
[ARTICLE:34, CLAUSE:1, POINT:a]
```

Resolver tra key trong đúng `target_document_id`:

- Không có match → `NO_STRUCTURE_MATCH`.
- Có nhiều match → `AMBIGUOUS_STRUCTURE_MATCH`.
- Chỉ resolve một phần → `PARTIAL_EXACT_MATCH`.
- Đủ path và mỗi cấp có đúng một match → `EXACT_UNIQUE`.

Document/provision endpoint mới chỉ xác định identity. Khi dựng relation dùng cho truy vấn, endpoint identity phải được bind sang `PROVISION_VERSION` phù hợp với interval của source relation và thời gian câu hỏi.

## B.7. Adjudication và promotion

### B.7.1. Gói bằng chứng để adjudicate

Mỗi review item chứa:

- Văn bản nguồn: số/ký hiệu, title, issuer và URL chính thức;
- Candidate type, raw cue và context;
- Artifact ID, locator, content hash và source span;
- Document/provision endpoint candidates và basis của resolver;
- Biểu thức hiệu lực, ngày chuẩn hóa và unresolved reason;
- Metadata relation liên quan và đường về source assertion.

### B.7.2. Điều kiện quyết định

| Quyết định | Điều kiện | Hệ quả |
|---|---|---|
| `VERIFIED` | Source chính thức, span trực tiếp, type đúng, endpoint duy nhất và thời gian đủ cho thành phần đang xét | Được chuyển sang bước reconstruction/promotion |
| `NEEDS_SOURCE` | Chưa có artifact hoặc direct source span đủ mạnh | Giữ candidate, không vào graph/gold |
| `CONFLICT` | Nhiều nguồn chính thức không đồng thuận về type, target hoặc date | Cô lập thuộc tính/phạm vi tranh chấp, giữ bằng chứng và xử lý phần không phụ thuộc vào tranh chấp |
| `REJECTED` | False positive, sai loại relation hoặc sai endpoint | Không materialize |

Adjudication của Action và effectivity là hai quyết định độc lập. Action đúng nhưng ngày hiệu lực chưa resolve vẫn không được tạo transition normative.

### B.7.3. Promotion gate

Một Action transition chỉ được promote khi đồng thời:

1. Action adjudication là `VERIFIED`.
2. Document target và provision target là `EXACT_UNIQUE`.
3. Source artifact/locator/span khớp bằng chứng được kiểm tra; phép đối chiếu tự động xác định được không bắt buộc lặp lại bằng review thủ công toàn bộ.
4. Effectivity có đúng một ngày chính thức đã xác minh hoặc temporal condition được biểu diễn đầy đủ.
5. Với sửa/thay/bãi bỏ, predecessor cần thiết phải tồn tại và có căn cứ thời gian tương ứng. `ADD` tạo quy phạm mới không đòi predecessor giả; xác minh vị trí thêm, identity mới và ngày bắt đầu.
6. Successor content đầy đủ đối với Action tạo version; `REPEAL` không đòi successor rỗng.
7. Interval adjustment khớp Action và không tạo khoảng âm/chồng lấn không giải thích được.

## B.8. Tái dựng version và interval

### B.8.1. Version nền

Mỗi provision có nội dung trong artifact gốc tạo một base version candidate. `valid_from` được lấy từ effectivity evidence đã reconciled của văn bản hoặc quy phạm. Nếu biên đầu `UNKNOWN/CONFLICT`, version được lưu để audit nhưng không đủ điều kiện temporal retrieval.

Base version phải có đường xác minh độc lập với Action: không yêu cầu quy phạm từng bị sửa đổi
hoặc bãi bỏ mới được đưa vào corpus. Trước khi chấp nhận, đối chiếu nội dung và cấu trúc với
nguồn, mốc bắt đầu, các sửa đổi có thể tác động và hiệu lực tại khoảng cần dùng. Văn bản
`Còn hiệu lực` là bằng chứng cần xét, nhưng không tự chứng minh mọi provision giữ nguyên nội
dung ban đầu. Trường hợp hết hiệu lực một phần phải xét đúng provision bị tác động.

### B.8.2. Successor version

Đối với `AMEND/REPLACE/CORRECT/ADD`, hệ thống xác định nội dung hoặc phép biến đổi trong đúng source span của văn bản Action. Với thay toàn đơn vị, successor có thể là `DIRECT_SOURCE`; với sửa cụm từ hoặc ghép nội dung, successor là `RECONSTRUCTED` theo A.3.4. Successor version chỉ được tạo khi:

- Có toàn bộ nội dung thay thế hoặc predecessor đầy đủ cùng phép sửa có target span duy nhất;
- Nhãn Điều/Khoản/Điểm khớp target structural key;
- Content hash và source locator được lưu;
- Trường hợp thay toàn Điều có node con được reparse hoặc tổng hợp đầy đủ;
- Không có nhiều Action cùng ngày tạo chuỗi mâu thuẫn; các phép sửa độc lập phải có thứ tự tái lập được và được kiểm tra không giao target.

Với sửa cụm từ, áp dụng thao tác trên đúng predecessor/hash, giữ provenance của phần không đổi và ghi nguồn của phần thêm/thay. Với bỏ cụm từ, lưu span bị bỏ cùng căn cứ Action trong `derivation_steps`. Sau sửa phải parse lại cấu trúc bị tác động và tạo nội dung ancestor nhất quán cho Điều-version của B0. Trường hợp đổi số, tách/gộp hoặc tái sử dụng nhãn cần quyết định identity có căn cứ; không merge chỉ vì nhãn hay nội dung giống nhau. Không hỗ trợ được thao tác thì giữ candidate cùng lý do, không dùng bản hợp nhất để lấp lịch sử chưa xác minh.

`REPEAL/SUSPEND` có thể chỉ kết thúc predecessor mà không tạo successor. `RESUME` phải trỏ tới version được khôi phục hoặc version mới có căn cứ rõ ràng.

Mỗi bản phát hành pipeline phải ghi ma trận khả năng thực thi, tách khỏi enum thiết kế:

| Nhóm thao tác | Điều kiện nghiệm thu |
|---|---|
| Thay toàn Điểm/Khoản/Điều | Đúng target, đủ nội dung, reparse node con và ancestor, source/hash khớp |
| Thêm/bỏ/thay cụm từ | Predecessor và target span duy nhất, biến đổi tái lập, segment provenance đầy đủ |
| Bãi bỏ | Đúng phạm vi và ngày kết thúc; không tự tạo successor rỗng |
| Đình chỉ/tiếp tục thi hành | Có căn cứ cho từng mốc; không biểu diễn gián đoạn bằng một interval liên tục |
| Đính chính | Xác minh đối tượng, nội dung và tác động thời gian; không mặc định là sửa nội dung có hiệu lực từ ngày ký |

Enum `ADD/SUSPEND/RESUME/CORRECT` không phải bằng chứng implementation đã hỗ trợ. Case chưa đạt phải có trạng thái chưa hỗ trợ và chặn promotion trong phạm vi phụ thuộc.

### B.8.3. Chuỗi thời gian

Các Action của cùng `provision_id` được sắp theo `effective_date`. Với mỗi transition:

```text
predecessor.valid_to = action.effective_date
successor.valid_from = action.effective_date
```

Interval dùng dạng nửa kín `[valid_from, valid_to)`. `valid_to=null` chỉ nhận `OPEN_ENDED_VERIFIED` khi đã đối soát các căn cứ sửa đổi/chấm dứt cần thiết của đúng quy phạm đến `snapshot_cutoff` trong phạm vi nguồn được công bố, không có xung đột chưa giải quyết và không phát hiện Action kết thúc. Không đòi closure toàn catalog, nhưng việc parser không tìm thấy candidate hoặc hết ngân sách không đủ chứng minh biên mở. `UNKNOWN` không được đổi thành open-ended. Query nằm sau `snapshot_cutoff` phải trả `CORPUS_COVERAGE_GAP` thay vì giả định tương lai.

Biên mở không có nghĩa là đã chứng minh hiệu lực vĩnh viễn và không đòi hỏi nguồn tuyên bố
"không bao giờ hết hiệu lực". Nó xác nhận chưa có mốc kết thúc trong phạm vi đã đối soát tới
cutoff. Bằng chứng tối thiểu gồm nguồn nội dung, ngày bắt đầu, trạng thái hiệu lực chính thức,
những quan hệ/Action có thể thay đổi quy phạm và cách xử lý từng mâu thuẫn liên quan. Việc
không có hàng trong một queue, chỉ có ngày bắt đầu hoặc chỉ có trạng thái `SUCCEEDED` không đủ.
Cutoff giới hạn kiến thức của corpus, không được ghi thành ngày hết hiệu lực pháp lý giả.

Một hàm kiểm tra interval dùng chung phải phục vụ xuất dữ liệu, relation và truy vấn; không
viết lại điều kiện `valid_to` bắt buộc ở từng consumer. Kiểm thử phải có cả quy phạm đang còn
hiệu lực, chưa từng sửa đổi, đã sửa đổi, hết hiệu lực một phần và các ngày ngoài cutoff.

Đối soát biên mở thực hiện trên văn bản và những provision cần dùng: đọc trạng thái hiệu lực,
toàn văn và lịch sử sửa đổi của nguồn chính thức; resolve các Action có thể thay đổi nội dung
hoặc ngưng/chấm dứt hiệu lực trước cutoff; kiểm tra ngày riêng và chuyển tiếp. Ghi nguồn,
thời điểm đối soát, phạm vi và các ngoại lệ còn mở vào metadata hiện có, không cần thêm một
dịch vụ chứng nhận hoặc chuỗi gate. Một nguồn chính thức có nội dung và lịch sử đủ rõ có thể
làm căn cứ; đối chiếu nguồn khác khi có thiếu sót hoặc mâu thuẫn, không bắt mọi provision phải
được ba nguồn độc lập xác nhận. Chưa xác định được tính đầy đủ của lịch sử thì giữ khoảng
chưa rõ và ưu tiên review theo câu hỏi bị ảnh hưởng, không đổi thành ngày hết hiệu lực giả.

Metadata được tải sau cutoff không tự chứng minh trạng thái trong quá khứ: phải kiểm tra các
thay đổi giữa cutoff và thời điểm thu thập. Trạng thái hiện hành của document không tự truyền
cho mọi version lịch sử. Mặt khác, không bắt quy phạm đang còn hiệu lực phải có văn bản bãi bỏ
mới được xuất unit hoặc trở thành bằng chứng hiện hành.

Các phép gán trên chỉ biểu diễn thay đổi hiệu lực thông thường khi Action thực sự kết thúc/tạo version. Quy tắc bảo lưu hoặc chọn chế độ cho hồ sơ cũ được lưu riêng thành temporal condition và quyết định applicability; không sửa `valid_to` để coi quy định cũ còn hiệu lực chung. Nếu khôi phục cùng nội dung sau đình chỉ, lưu nhiều interval record đã xác minh; không lấy min/max để che khoảng gián đoạn. Các trường interval đơn trên node chỉ là biểu diễn rút gọn khi đúng một interval; temporal index phải xét từng record.

## B.9. Quy tắc materialize từng edge

| Edge | Dữ liệu nguồn | Quy tắc materialize | Điều kiện graph eligibility |
|---|---|---|---|
| `CONTAINS` | `DOCUMENT` + các `PROVISION_IDENTITY` thuộc văn bản | Nối document với mọi identity trực thuộc cây của nó | Document/structure identity nhất quán |
| `STRUCTURAL_PARENT` | `parent_id` và `path` | Nối child → parent theo parser tree | Không chu trình, cùng document |
| `HAS_VERSION` | `provision_id` trên version | Nối identity → từng version | Version source binding hợp lệ |
| `ASSERTED_BY` | Artifact/locator/span trên version hoặc Action | Nối version/Action → `SOURCE_ARTIFACT` | Artifact/hash/span khớp |
| `AFFECTS` | Action target đã resolve | Nối Action → document/provision bị tác động | Action và target `VERIFIED` |
| `CREATES_VERSION` | `creates_version_id` | Nối Action → successor | Successor content và transition `VERIFIED` |
| `ENDS_VERSION` | `ends_version_id` | Nối Action → predecessor | Predecessor và end date `VERIFIED` |
| `VERSION_SUCCESSION` | Verified Action + predecessor/successor | Dẫn xuất predecessor → successor, lưu `derived_from_action_id` | Chỉ materialize từ Action đã promote |
| `REFERENCES` | Raw type 4 hoặc direct reference span | Nối source version → target identity/version | Direct source evidence, endpoint và interval `VERIFIED` |
| `DETAILS_OR_GUIDES` | Raw type 8/9 + guidance cue | Nối source version → quy phạm được hướng dẫn | Source role, target và span `VERIFIED` |
| `DEFINES_OR_EXPLAINS` | Raw type 14 hoặc definition cue | Nối source version → quy phạm được giải thích; lưu `defined_term` | Term, scope và endpoint `VERIFIED` |
| `LEGAL_BASIS` | Raw type 3 + preamble evidence | Nối document/version nguồn → document căn cứ | Title/number/date xuất hiện trực tiếp trong preamble |
| `CONSOLIDATES` | Raw type 7 + consolidated metadata/artifact | Nối document hợp nhất → document gốc | Cả hai document identity và provenance đã resolve |

Các relation edge `REFERENCES`, `DETAILS_OR_GUIDES` và `DEFINES_OR_EXPLAINS` nhận interval thông thường từ source version binding, không mặc định sao chép interval của target. Với áp dụng chuyển tiếp, phải kiểm tra source, target và chính quan hệ đó còn được phép dùng cho vấn đề cụ thể theo Mục 2.1; bảo lưu một version không tự bảo lưu mọi cạnh của nó. Căn cứ Action/chuyển tiếp phục vụ giải thích được kiểm tra provenance và vai trò riêng. Không lọc mất căn cứ này chỉ vì interval thông thường đã kết thúc.

## B.10. Thuật toán xây corpus và graph

```text
INPUT:
  frozen_catalog, frozen_manifest, official_raw_artifacts

1. Verify every artifact against catalog, snapshot and SHA-256.
2. Extract document/source/relation/attachment assertions with locators.
3. Resolve document identity and preserve all conflicts.
4. Parse canonical full text into a provision candidate tree.
5. Build and independently verify base versions from source spans.
6. Detect:
     a. metadata relation candidates;
     b. direct textual relation candidates;
     c. legislative Action candidates;
     d. effectivity candidates.
7. Resolve document endpoints, then structural provision endpoints.
8. Verify deterministic source matches; queue ambiguous cases for targeted review.
9. Reconcile time per provision and interval, including unchanged current provisions.
10. Apply supported Action edits; retain unaffected content and scoped unresolved cases.
11. Materialize source-bound versions and relations independently.
12. Export units from the content corpus; retain applicability metadata separately.
13. Validate references and measure current/historical/question evidence coverage.
14. Freeze corpus, evidence metadata and splits; build text and adjacency indexes.

OUTPUT:
  corpus_snapshot {
    content_units,
    nodes,
    edges,
    adjacency_by_source,
    adjacency_by_target,
    provenance_index,
    temporal_index,
    rejected_and_unresolved_ledger,
    coverage_by_domain_and_question_type
  }
```

## B.11. Ví dụ xuyên suốt

### B.11.1. Phát hiện relation hướng dẫn

Giả sử record nguồn có:

```json
{
  "data": {
    "references": [
      {
        "referenceType": 9,
        "targetDocument": {
          "id": "target-demo",
          "docNum": "YY/20ZZ/QHAA",
          "title": "Văn bản đích minh họa"
        },
        "referenceProvisions": "Điều 5"
      }
    ],
    "documentContent": {
      "content": "Văn bản này quy định chi tiết Điều 5 của văn bản đích minh họa."
    }
  }
}
```

Quá trình:

1. Metadata sinh `relation_assertion(referenceType=9)`.
2. Alias resolver ánh xạ `target-demo` tới đúng một `DOCUMENT`.
3. Structural resolver ánh xạ “Điều 5” tới đúng một `PROVISION_IDENTITY`.
4. Full-text matcher tìm cue “quy định chi tiết”, lưu span và content hash.
5. Adjudication xác nhận source, target và type.
6. Source span được bind vào đúng `PROVISION_VERSION`.
7. Hệ thống tạo edge `DETAILS_OR_GUIDES` với `guidance_role=DETAILS` và interval của source version.

Nếu metadata tồn tại nhưng không tìm được cue hoặc direct source span, record vẫn là candidate và `normative_graph_eligible=false`.

### B.11.2. Phát hiện Action sửa đổi và tạo version

Giả sử văn bản sửa đổi chứa hai span minh họa:

```text
Sửa đổi Khoản 1 Điều 34 của văn bản số XX/20YY/QHZZ như sau:
“1. Nội dung quy phạm mới minh họa.”

Văn bản này có hiệu lực từ ngày 01 tháng 01 năm 2026.
```

Quá trình:

1. Rule phát hiện `action_type=AMEND` và lưu toàn bộ context/span.
2. Number resolver ánh xạ `XX/20YY/QHZZ` tới đúng một document.
3. Structural resolver ánh xạ `ARTICLE:34/CLAUSE:1` tới một provision.
4. Effectivity extractor chuẩn hóa ngày thành `2026-01-01` và bind vào văn bản Action.
5. Reviewer xác nhận Action, target, nội dung thay thế và ngày.
6. Hệ thống trích nội dung trong dấu dẫn, chuẩn hóa và tạo successor content hash.
7. Transition gate xác định predecessor version và kiểm tra interval nền.
8. Graph materialize:

```text
LEGISLATIVE_ACTION(AMEND)
  ├─ AFFECTS ─────────> PROVISION_IDENTITY(Điều 34 Khoản 1)
  ├─ ENDS_VERSION ────> PROVISION_VERSION(cũ)
  └─ CREATES_VERSION ─> PROVISION_VERSION(mới)

PROVISION_VERSION(cũ)
  └─ VERSION_SUCCESSION ─> PROVISION_VERSION(mới)
```

9. Version cũ nhận `valid_to=2026-01-01`; version mới nhận `valid_from=2026-01-01`.
10. Action và successor version liên kết tới artifact sửa đổi bằng `ASSERTED_BY`; predecessor version tiếp tục liên kết tới artifact chứa nội dung cũ.

Nếu target provision có nhiều match, ngày hiệu lực mâu thuẫn hoặc nội dung thay thế không đầy đủ, hệ thống dừng trước bước 8.

## B.12. Phạm vi ảnh hưởng của lỗi và cách tiếp tục

| Tình huống | Trạng thái giữ lại | Hành vi |
|---|---|---|
| Raw file thiếu hoặc checksum sai | `INVALID_ARTIFACT` | Cách ly artifact, không parse |
| Document identity xung đột | `CONFLICT_UNRESOLVED` | Không merge và không resolve endpoint |
| Không có full text/cấu trúc | `NO_STRUCTURE` | Giữ document, không tạo provision bằng suy đoán |
| Regex match nhưng context phi pháp lý | `REJECTED` với `reason_code=FALSE_POSITIVE` | Không tạo Action/relation |
| Target document không có trong snapshot | `UNRESOLVED_EXTERNAL_ALIAS` | Giữ audit; chỉ mở closure khi target là phụ thuộc cần thiết của danh mục sử dụng |
| Nhiều target cùng khớp | `AMBIGUOUS_EXACT_NUMBER` hoặc `AMBIGUOUS_STRUCTURE_MATCH` | Không chọn ngẫu nhiên |
| Chỉ resolve được một phần structural path | `PARTIAL_EXACT_MATCH` | Không gán tác động cho phần mơ hồ; phần độc lập chỉ được xử lý nếu chứng minh tách được phạm vi |
| Ngày tương đối chưa resolve | `UNKNOWN` | Không tạo interval mở |
| Nhiều ngày chính thức khác nhau | `CONFLICT` | Chặn transition |
| Nội dung sửa đổi không đầy đủ | `CANDIDATE_CHAIN_UNRESOLVED` | Không tạo successor version |
| Source span không bind được đúng một source version | `source_version_binding_status=UNRESOLVED` | Không tạo relation edge normative |
| Relation chỉ đến từ dataset thứ cấp | `CANDIDATE` với `candidate_basis=BOOTSTRAP_RELATION` | Chỉ dùng tìm nguồn chính thức |
| `valid_to=null` nhưng chưa hoàn tất closure | `end_bound_state=UNKNOWN` | Không đổi thành `OPEN_ENDED_VERIFIED` |

Các trạng thái trong bảng mô tả lỗi của entity, không phải lý do bắt toàn bộ corpus đợi. Dữ liệu không đủ để kết luận ở một ngày vẫn có thể đủ cho việc định danh, tra nội dung nguồn hoặc giải thích một Action lịch sử. Không dùng chế độ nghiên cứu này để trình bày quy định như đang áp dụng. Khi một câu hỏi cần nhiều căn cứ, chỉ abstain nếu phần còn thiếu thực sự cần cho câu trả lời; không abstain vì một cạnh không dùng đến bị lỗi.

## B.13. Đóng băng graph và xây adjacency index

Snapshot được đóng băng cùng báo cáo phạm vi đã xác minh và phần còn thiếu. Có thể dựng text index và adjacency cho phần có dữ liệu hợp lệ mà không đợi mọi vấn đề thời gian kết thúc; lúc traversal phải áp điều kiện sử dụng cạnh. Graph snapshot gồm:

| Thành phần | Khóa chính/chỉ mục | Nội dung |
|---|---|---|
| Node table | `(entity_type, entity_id)` | Node properties và snapshot |
| Edge table | `edge_id` | Source/target, type, interval, status và provenance |
| Outgoing adjacency | `(source_entity_id, edge_type)` | Edge IDs theo hướng lưu trữ |
| Incoming adjacency | `(target_entity_id, edge_type)` | Reverse lookup có kiểm soát |
| Temporal index | `(edge_type, valid_from, valid_to)` | Lọc edge theo query time |
| Provenance index | `(artifact_id, locator)` | Truy ngược source span |
| Rejection ledger | Candidate ID | Unresolved reason và review history |

Adjacency chỉ materialize ID và metadata lọc; text pháp lý vẫn lấy từ `PROVISION_VERSION` để tránh nhân bản nội dung. Graph RAG chỉ duyệt edge có `verification_status=VERIFIED`, `normative_graph_eligible=true` và căn cứ thời gian/applicability phù hợp với từng vấn đề. Mỗi endpoint được kiểm tra lại theo Mục 2.1 trước khi trở thành evidence; truy vấn lịch sử giữ vai trò lịch sử riêng. Hệ thống dùng node/edge tables và incoming/outgoing adjacency; chỉ cân nhắc graph database chuyên dụng khi benchmark quy mô và latency chứng minh cần thiết.

# PHỤ LỤC C. XÂY DỰNG DỮ LIỆU HUẤN LUYỆN CONTRASTIVE RETRIEVER

## C.1. Mục tiêu và đầu ra

Phụ lục này đặc tả cách biến corpus và đồ thị pháp lý đã xác minh thành dữ liệu huấn luyện cho dense bi-encoder của P1. Đối tượng được tối ưu duy nhất là dense representation của `BAAI/bge-m3`; cross-encoder reranker và generator được giữ cố định. Dữ liệu không được tạo trực tiếp từ raw artifact chưa qua identity, structure, version, interval và graph quality gate.

Luồng tạo dữ liệu:

```text
Frozen corpus và verified graph snapshot
→ Version/action family split
→ Retrieval-unit serialization
→ Query và complete positive-set construction
→ Hard-negative candidate mining
→ False-negative guard và adjudication
→ Grouped contrastive training records
→ Frozen training manifest
→ Contrastive fine-tuning bi-encoder
```

Quy trình sinh ra bảy artifact dẫn xuất:

| Artifact | Nội dung | Mục đích |
|---|---|---|
| `retrieval_units` | Text truy xuất và metadata của từng unit | Corpus đầu vào cho BM25, dense retrieval và mining |
| `query_records` | Query, intent, thời gian, tình tiết và provenance | Neo toàn bộ nhãn theo một câu hỏi |
| `positive_sets` | Một hoặc nhiều tập evidence đầy đủ có role | Hỗ trợ multi-positive và alternative evidence |
| `hard_negative_pool` | Candidate negative, loại và căn cứ chọn | Audit quá trình mining trước promotion |
| `training_examples` | Query, positive, protected và verified negatives | Input trực tiếp cho contrastive loss |
| `split_manifest` | Family, split, checksum và quy tắc khóa | Chống rò rỉ train/dev/test |
| `training_manifest` | Revision model, config, seed và checksum artifact | Tái lập một lần huấn luyện P1 |

Các artifact này thuộc tầng Derived. Chúng không thay đổi node/edge normative, không tự tạo hiệu lực pháp luật và không trở thành benchmark gold.

## C.2. Điều kiện đầu vào và khóa split

### C.2.1. Đầu vào bắt buộc

| Đầu vào | Điều kiện sử dụng | Trường được kế thừa |
|---|---|---|
| `PROVISION_VERSION` | Nội dung và provenance hợp lệ; nhãn huấn luyện về thời gian chỉ dùng interval đã xác minh | `version_id`, `provision_id`, text, locator, interval, content hash và artifact |
| `LEGISLATIVE_ACTION` | Action, target, effective date và source span `VERIFIED` | `action_id`, type, target, created/ended version và provenance |
| Typed relation | Endpoint, source-version binding, interval và source span `VERIFIED` | `edge_id`, type, source/target, role và provenance |
| Structural tree | Identity và parent path đã resolve | Document, Phần/Chương/Mục/Điều/Khoản/Điểm và display order |
| External query seed | Đã entity-link về nguồn chính thức trong snapshot | Query text, nguồn, license và original split |
| Labeling record | Positive set và source span đã được kiểm tra | Reviewer, decision, reason và decided-at metadata |

`CANDIDATE`, `UNKNOWN`, `CONFLICT`, endpoint chưa resolve hoặc source span chưa bind không được dùng làm temporal/relational positive hay hard negative. `IDENTITY_AUX` chỉ được dùng cho tín hiệu semantic khi không mang nhãn version hoặc hiệu lực.

### C.2.2. Tạo family và gán split

Split được khóa trước khi sinh synthetic query hoặc mine hard negative:

1. **Đóng băng snapshot:** Ghi `snapshot_cutoff`, checksum catalog/node/edge table và revision của retrieval-unit serializer.
2. **Tạo version family:** Gom mọi `PROVISION_VERSION` của cùng `provision_identity` cùng các Action trực tiếp tạo, kết thúc hoặc ảnh hưởng các version đó vào một `family_id`.
3. **Gán split theo family:** Mọi thành viên của một family chỉ thuộc một trong `train`, `dev` hoặc `test`; không split theo từng query hay từng version.
4. **Kiểm tra query liên văn bản:** Chỉ nhận một query khi mọi endpoint bắt buộc của positive evidence path nằm trong cùng split. Nếu khác split, query bị loại hoặc cả family được gán lại trước khi khóa manifest.
5. **Liên kết seed thứ cấp:** Seed từ DRILL, ALQAC hoặc VMTEB chỉ được đưa vào split sau khi entity linking về official unit; original test item không được dùng làm train seed.
6. **Khóa benchmark:** Test family và query text được niêm phong trước query generation, paraphrase và negative mining.
7. **Giới hạn synthetic data:** Synthetic query chỉ được tạo từ train family và chỉ xuất hiện trong train.

Mỗi bước lưu `family_id`, `split`, `assignment_reason`, `snapshot_cutoff` và checksum. Mọi overlap family hoặc exact/near-duplicate query xuyên split là lỗi chặn phát hành dataset.

Trước khi khóa split, đo số family, kích thước nhóm liên kết, tỷ lệ query bị loại do endpoint khác split và coverage còn lại theo domain/intent. Quy phạm định nghĩa/hướng dẫn dùng chung có thể nối nhiều family; không âm thầm loại phần lớn câu hỏi liên văn bản để đạt zero overlap. Nếu phân bố không đủ cho đánh giá, điều chỉnh cách gom/gán family trên dữ liệu chuẩn bị và ghi quyết định trước khi niêm phong; không dùng kết quả sealed test để chọn split, không cho phép train đọc test family nhằm cứu coverage. Các số đo và hạn chế phải được báo cùng benchmark cuối.

## C.3. Tạo retrieval unit

### C.3.1. Các loại unit

| `unit_type` | Nguồn | Nội dung dùng để truy xuất | Điều kiện positive |
|---|---|---|---|
| `PROVISION_VERSION` | Node version và structural path | Heading có phạm vi, direct text, document identity và interval | Version và source span phù hợp query đã xác minh |
| `LEGISLATIVE_ACTION` | Action cùng asserted-by span | Action type, target, effective date và nội dung tạo/kết thúc version | Query hỏi thay đổi, chuyển tiếp hoặc lịch sử |
| `RELATION_SUMMARY` | Edge đã xác minh | Source, relation type, target và source span; không sinh thêm nội dung pháp lý | Chỉ dùng khi direct relation retrieval được benchmark |
| `IDENTITY_AUX` | Identity đã resolve | Document, structural path và text hiện có ở cấp identity | Unit semantic auxiliary tùy chọn; không thuộc retrieval core và không mang temporal gold |

`effectivity_interval` và relation là metadata dẫn xuất; chúng không trở thành node mới chỉ để tạo training data. `RELATION_SUMMARY` phải materialize từ edge `VERIFIED` và nguyên văn source span, không phải tóm tắt tự do của LLM.

### C.3.2. Serialization

Một `PROVISION_VERSION` được serialize theo thứ tự cố định:

```text
[UNIT_TYPE] PROVISION_VERSION
[DOCUMENT] <loại văn bản, số/ký hiệu, tên văn bản>
[STRUCTURE] <Phần > Chương > Mục > Điều > Khoản > Điểm>
[VALID_FROM] <YYYY-MM-DD hoặc trạng thái biên>
[VALID_TO] <YYYY-MM-DD | OPEN_ENDED_VERIFIED | UNKNOWN | CONFLICT>
[START_BOUND_STATE] <KNOWN | UNKNOWN | CONFLICT>
[END_BOUND_STATE] <KNOWN | OPEN_ENDED_VERIFIED | UNKNOWN | CONFLICT>
[TEXT] <direct content của version>
```

Heading cha chỉ cung cấp scope cần thiết; không nhân đôi toàn bộ ancestor text vào mọi unit. `content_hash` được tính trên serialization đã canonicalize để cùng một unit được dùng nhất quán khi index, mine negative và huấn luyện.

Schema tối thiểu:

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| `unit_id` | `id` | Khóa duy nhất của retrieval unit |
| `snapshot_cutoff` | `date` | Snapshot mà unit thuộc về |
| `source_entity_type` | `enum` | Loại entity nguồn của unit |
| `unit_type` | `enum` | `PROVISION_VERSION`, `LEGISLATIVE_ACTION` hoặc `RELATION_SUMMARY` |
| `source_entity_id` | `id` | `version_id`, `action_id` hoặc `relation_id` nguồn |
| `text_raw` | `string` | Nội dung canonical của source entity |
| `retrieval_text` | `string` | Serialization đưa vào encoder/index |
| `content_hash` | `string` | Checksum của `retrieval_text` canonical |
| `verification_status` | `enum` | Trạng thái xác minh của source entity; không thay cho trạng thái interval |
| `normative_retrieval_eligible` | `boolean` | Cờ dẫn xuất cho temporal/graph eligibility |
| `normative_gold_eligible` | `boolean` | Luôn `false` ở bước tạo logical unit |
| `provenance` | `object` | `artifact_id`/`artifact_ids`, `source_locator`/`source_locators`, source content hash và `content_origin` |
| `temporal` | `object` | `legal_interval` cho version/relation; event/effective date cho Action |

`family_id` và `split` được gán ở bước khóa dataset huấn luyện, không ghi vào logical-unit artifact. `IDENTITY_AUX` chỉ là unit semantic auxiliary tùy chọn và không thuộc ba loại retrieval core.

## C.4. Tạo query

### C.4.1. Nhóm intent

| `query_type` | Thông tin bắt buộc | Positive dự kiến |
|---|---|---|
| `POINT_IN_TIME` | `legal_as_of` | Version đủ điều kiện tại một ngày |
| `CHANGE_HISTORY` | `legal_interval_start` và `legal_interval_end` | Action cùng predecessor/successor version |
| `STRUCTURAL_SCOPE` | Chủ thể, hành vi và cấp quy phạm cần hỏi | Khoản/Điểm trực tiếp và context cha cần thiết |
| `INTER_DOCUMENT` | Căn cứ chính cùng quan hệ hướng dẫn/định nghĩa | Một complete verified evidence path |
| `CASE_APPLICATION` | `legal_as_of` hoặc interval và `case_facts` | Quy tắc, điều kiện, ngoại lệ và thủ tục liên quan |

Query không có positive (`INSUFFICIENT_EVIDENCE`, thiếu thời gian hoặc thiếu tình tiết) được giữ cho benchmark abstention/clarification, không đưa vào contrastive InfoNCE vì không có target retrieval unit hợp lệ.

### C.4.2. Bốn nguồn query

1. **Query do người gán nhãn viết:** Bắt đầu từ một tình huống thuộc phạm vi, chỉ định thời gian/tình tiết, rồi gắn source span và positive set.
2. **Query từ template:** Điền trường đã xác minh vào template theo intent. Ví dụ `POINT_IN_TIME` nhận chủ thể, hành vi, locator và `legal_as_of`; `CHANGE_HISTORY` nhận hai đầu interval và Action.
3. **Query seed thứ cấp:** Chuẩn hóa câu hỏi từ DRILL/ALQAC/VMTEB, entity-link tới official unit và gán lại thời gian/evidence. Seed không resolve được chỉ dùng phân tích coverage.
4. **Synthetic query:** Chọn train-only positive set trước, xác định aspect pháp lý, sau đó yêu cầu mô hình sinh câu hỏi chỉ từ evidence packet đó. Query sinh ra không tự tạo nhãn; positive vẫn do source unit và evidence path đã chọn xác lập.

GPL cho thấy có thể tạo query từ passage miền đích rồi mine hard negative, nhưng pseudo label của mô hình không thay thế căn cứ nguồn [46]. Nghiên cứu trên Vietnamese legal retrieval cũng cho thấy aspect-guided generation cho query đa dạng và phù hợp hơn direct prompting, đồng thời cần lọc grounding/retrievability [45]. Vì vậy, đề tài dùng các aspect đóng:

- **Quy tắc trực tiếp:** Quyền, nghĩa vụ hoặc hệ quả pháp lý.
- **Chủ thể và phạm vi:** Người lao động, người sử dụng lao động hoặc đối tượng tham gia.
- **Điều kiện và ngoại lệ:** Điều kiện cần, trường hợp không áp dụng hoặc giới hạn.
- **Thủ tục và thời hạn:** Hồ sơ, trình tự, mốc thực hiện hoặc quá trình hưởng.
- **Thay đổi và chuyển tiếp:** Nội dung trước/sau Action và mốc hiệu lực.
- **Quan hệ liên văn bản:** Quy định chi tiết, hướng dẫn, định nghĩa hoặc dẫn chiếu cần thiết.

### C.4.3. Quality gate cho synthetic query

Một synthetic query chỉ được promote thành `SYNTHETIC_UNIT` khi thỏa toàn bộ:

1. **Có source trước khi sinh:** Lưu `source_positive_set_id`, unit IDs, evidence roles và source spans.
2. **Đủ thông tin truy vấn:** Query temporal có ngày hoặc interval; query áp dụng có các case fact cần thiết.
3. **Không dùng chỉ xuất:** Loại câu như “theo đoạn trên”, “quy định này” hoặc “văn bản này” nếu query không nêu được đối tượng tham chiếu.
4. **Không thêm sự kiện pháp lý:** Mọi số hiệu, ngày, chủ thể, điều kiện và kết luận trong query phải ánh xạ về property hoặc source span đã cung cấp.
5. **Có thể trả lời từ positive set:** Người kiểm tra phải chỉ ra phần evidence giải quyết đúng intent; retrieval score không được dùng làm bằng chứng pháp lý.
6. **Không gần-trùng:** Canonical text, n-gram fingerprint và embedding similarity được dùng để phát hiện trùng trong train và xuyên split; ngưỡng chỉ được chọn trên dev.
7. **Không chạm sealed test:** Generator không nhận test query, test evidence packet hoặc thống kê được suy từ test.
8. **Có provenance:** Lưu model/revision, prompt template, decoding config, generation timestamp và quyết định accept/reject.

Kiểm tra positive xuất hiện trong candidate pool của retriever nền chỉ là tín hiệu triage chất lượng, không phải nhãn đúng/sai. Query thất bại kiểm tra này được chuyển review thay vì tự động đổi positive hoặc tạo negative.

## C.5. Xây dựng multi-positive set

### C.5.1. Positive trực tiếp và evidence role

Positive bắt đầu từ source span, không bắt đầu từ top-k retrieval result:

1. **Chọn direct source:** Gắn query với `PROVISION_VERSION` hoặc `LEGISLATIVE_ACTION` chứa căn cứ trả lời trực tiếp.
2. **Gắn role:** Mỗi unit nhận một role trong `DIRECT_RULE`, `DEFINITION_SCOPE`, `CONDITION_EXCEPTION`, `TRANSITION`, `DETAIL_GUIDANCE` hoặc `PROCEDURE_BENEFIT`.
3. **Hoàn thành evidence set:** Với query liên văn bản, thêm các endpoint cần thiết cho path; với query lịch sử, thêm Action và version trước/sau cần thiết.
4. **Tạo alternative set:** Nếu nhiều đường bằng chứng độc lập đều đầy đủ, lưu thành các set `A1...Am`; không trộn các đoạn rời rạc thành một đường giả.
5. **Xác minh:** Mỗi thành viên phải có source span, interval, locator và provenance phù hợp query.

Với `\mathcal{G}_q={A_1,\ldots,A_m}` là các complete evidence set, tập positive dùng cho loss là:

$$
P_q=\bigcup_{A\in\mathcal{G}_q}A
$$

Role và `set_id` vẫn được giữ để đánh giá complete evidence; phép hợp chỉ phục vụ contrastive optimization.

### C.5.2. Protected set

`Protected(q)` gồm:

- Mọi unit trong `P_q` và alternative complete evidence set.
- Ancestor/descendant chứa scope bắt buộc để diễn giải direct rule.
- Definition, condition, exception, transition và guidance nằm trên verified evidence path.
- Unit đồng nghĩa hoặc cùng source span đã được adjudicate là alternative positive.
- Unit chưa đủ bằng chứng để kết luận là negative.

Protected unit không nhất thiết nhận gradient positive, nhưng tuyệt đối không được dùng làm explicit hoặc in-batch negative.

## C.6. Tạo bốn nhóm hard negative

### C.6.1. Candidate generation

Hard negative là unit thật trong frozen corpus, không phải đoạn pháp luật do mô hình sinh. ANCE cho thấy ANN corpus-wide mining tạo negative gần phân phối retrieval thực tế hơn random/in-batch-only sampling [35]. Đề tài tạo candidate theo bốn kênh:

| Loại | Candidate generator | Điều kiện phân biệt với positive |
|---|---|---|
| `SEMANTIC` | Top candidate từ BM25 và frozen `BAAI/bge-m3` ngoài `P_q` | Cùng chủ đề/từ vựng nhưng không chứa căn cứ hoặc không giải quyết intent |
| `STRUCTURAL` | Sibling Khoản/Điểm, cùng Điều, cùng ancestor hoặc scope lân cận | Sai cấp cấu trúc, sai chủ thể, sai điều kiện hoặc chỉ là context không đủ |
| `RELATIONAL` | Node gần verified evidence path, endpoint cùng loại hoặc edge khác role | Có liên hệ graph nhưng không thuộc complete path cần cho query |
| `TEMPORAL` | Version cùng `provision_identity` hoặc gần Action boundary | Có căn cứ thời gian đã xác minh và quyết định loại theo mọi issue liên quan; không chỉ dựa vào interval thông thường |

Một candidate mang nhiều đặc tính được gán loại chính theo thứ tự `TEMPORAL → RELATIONAL → STRUCTURAL → SEMANTIC` để báo cáo stratified sampling; mọi tag phụ vẫn được lưu. Tỷ lệ giữa bốn nhóm và số negative mỗi query được chọn trên dev, không ấn định trước khi biết coverage thực tế.

### C.6.2. False-negative guard

Hard-negative mining dễ đưa relevant passage chưa gán nhãn vào negative pool; vấn đề này tăng khi candidate càng gần query [47]. Candidate chỉ được promote thành `VERIFIED_NEGATIVE` khi:

1. **Cùng frozen snapshot:** `unit_id` tồn tại, checksum khớp và thuộc split cho phép.
2. **Không thuộc positive/protected:** Candidate không nằm trong `P_q`, alternative set hoặc `Protected(q)`.
3. **Không hoàn thành path:** Thêm candidate vào bất kỳ evidence set nào cũng không biến nó thành mắt xích bắt buộc hoặc evidence thay thế hợp lệ.
4. **Phù hợp phép kiểm tra loại:** Với truy vấn vụ việc, temporal candidate phải có `Eligible=FALSE` cho mọi issue mà nó có thể hỗ trợ; version được bảo lưu theo chuyển tiếp không phải negative chỉ vì `Active=FALSE`. Với `CHANGE_HISTORY`, dùng tiêu chí version/Action liên quan khoảng lịch sử; không dùng một ngày đại diện. `UNKNOWN` hoặc `CONFLICT` bị loại khỏi negative pool thay vì quy thành sai.
5. **Có căn cứ phủ định:** Lưu rule/reviewer decision giải thích vì sao candidate không trả lời query.
6. **Không dựa vào teacher score duy nhất:** Dense, BM25, reranker hoặc LLM score chỉ xếp candidate để review; chúng không tự xác lập negative.

Điều kiện được hiện thực hóa bằng `SafeNeg(q,d)` ở Mục 2.8. Mọi candidate không qua gate vẫn nằm trong `hard_negative_pool` với reason code để audit, nhưng không đi vào `training_examples`.

### C.6.3. Mining và refresh

Quy trình chính dùng một negative pool được mine trước huấn luyện bằng retriever nền cố định, sau đó khóa checksum. `P1-refresh1` mine lại đúng một lần bằng checkpoint đang huấn luyện và chỉ được chạy như ablation số 11; kết quả đó không thay thế P1 chính. Cách này giữ `C1 → P1` chỉ đo retriever adaptation và không làm thay đổi reranker, generator hay test set.

## C.7. Schema bản ghi huấn luyện

### C.7.1. Trường bắt buộc

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| `training_example_id` | `id` | Khóa duy nhất của bản ghi |
| `snapshot_id` | `id` | Frozen corpus/graph snapshot |
| `split` | `enum` | Bắt buộc là `train` đối với input huấn luyện |
| `stratum` | `enum` | `VERIFIED_UNIT`, `IDENTITY_AUX` hoặc `SYNTHETIC_UNIT` |
| `family_id` | `id` | Nhóm chống leakage |
| `query` | `object` | ID, text, type, time/interval và case facts |
| `positive_sets` | `array<object>` | Complete evidence sets và role của từng unit |
| `positive_unit_ids` | `array<id>` | Hợp các unit dùng cho multi-positive loss |
| `protected_unit_ids` | `array<id>` | Unit bị mask khỏi negative |
| `negatives` | `array<object>` | Unit ID, primary/secondary type và verification basis |
| `provenance` | `object` | Query source, source spans, review và generation metadata |

`query.legal_as_of` và `query.legal_interval` tuân theo XOR. Với `CHANGE_HISTORY`, query phải dùng `legal_interval_start/legal_interval_end`, không thay bằng một ngày đại diện.

### C.7.2. Ví dụ bản ghi

```json
{
  "training_example_id": "train-demo-0001",
  "snapshot_id": "snapshot-demo",
  "split": "train",
  "stratum": "VERIFIED_UNIT",
  "family_id": "family-provision-demo",
  "query": {
    "query_id": "query-demo-0001",
    "text": "Tại ngày 15/01/2026, quy phạm nào điều chỉnh thời hạn nộp hồ sơ hưởng bảo hiểm thất nghiệp sau khi chấm dứt hợp đồng lao động?",
    "query_type": "POINT_IN_TIME",
    "legal_as_of": "2026-01-15",
    "legal_interval": null,
    "case_facts": [
      {"fact_id": "fact-1", "type": "EMPLOYMENT_TERMINATED", "value": true}
    ]
  },
  "positive_sets": [
    {
      "set_id": "A1",
      "members": [
        {"unit_id": "pv-demo-new", "role": "PROCEDURE_BENEFIT"}
      ]
    }
  ],
  "positive_unit_ids": ["pv-demo-new"],
  "protected_unit_ids": ["pv-demo-definition"],
  "negatives": [
    {
      "unit_id": "pv-demo-old",
      "negative_type": "TEMPORAL",
      "secondary_types": ["SEMANTIC"],
      "verification_basis": "SAME_IDENTITY_AND_ELIGIBLE_FALSE"
    }
  ],
  "provenance": {
    "query_source": "HUMAN_TEMPLATE",
    "source_span_ids": ["span-demo-new"],
    "review_status": "VERIFIED"
  }
}
```

Ví dụ chỉ minh họa schema; các ID và locator không phải nhãn pháp lý thật.

## C.8. Thuật toán tạo dataset

```text
INPUT:
  frozen_snapshot
  verified_units
  verified_graph
  external_query_seeds
  labeling_guide

1. Build family_id for each provision lineage and its verified Actions.
2. Assign family_id to train/dev/test and freeze split_manifest.
3. Serialize retrieval units and verify content hashes.
4. For each split-eligible source unit or complete evidence path:
     a. Select query intent and required time/case-fact fields.
     b. Create HUMAN, TEMPLATE, EXTERNAL_SEED or train-only SYNTHETIC query.
     c. Bind direct source spans, roles and alternative positive sets.
     d. Build Protected(query).
     e. Reject or route unanswerable queries to benchmark-only data.
5. For each train query:
     a. Mine semantic candidates from BM25 and frozen dense index.
     b. Derive structural candidates from the provision tree.
     c. Derive relational candidates from verified graph neighborhoods.
     d. Derive temporal candidates from same-identity version lineage.
     e. Apply SafeNeg and retain only VERIFIED_NEGATIVE items.
     f. Sample typed negatives using dev-selected quotas.
6. Deduplicate query/unit pairs and check cross-split overlap.
7. Emit training_examples, manifests and rejection ledger.
8. Freeze checksums before model training.

OUTPUT:
  retrieval_units
  query_records
  positive_sets
  hard_negative_pool
  training_examples
  split_manifest
  training_manifest
```

Mỗi bước là tất định khi input, model revision, prompt, seed và review decisions đã khóa. Nếu query generation có sampling, raw generations được giữ bất biến để lần chạy sau không âm thầm thay tập dữ liệu.

## C.9. Tạo batch và đưa vào loss

Mỗi batch chỉ chứa record từ train split. Sampler ưu tiên phân tầng theo query type và negative type, đồng thời tránh đặt hai query có positive/protected unit chồng nhau vào vị trí mà chúng bị coi là negative. Với mỗi anchor `q_i`:

1. **Nạp multi-positive:** Chọn mọi positive hợp lệ hoặc luân phiên positive khi giới hạn bộ nhớ, nhưng giữ cùng `positive_set_id` để báo cáo.
2. **Nạp explicit negatives:** Lấy candidate theo quota từ bốn nhóm đã qua `SafeNeg`.
3. **Xét in-batch negatives:** Positive của query khác chỉ được dùng làm negative cho `q_i` nếu cũng thỏa `SafeNeg(q_i,d)`; nếu không, phần tử đó bị mask khỏi denominator.
4. **Tính loss:** Áp dụng positive-averaged InfoNCE ở Mục 2.8 trên dense embedding của query và unit.
5. **Ghi trace:** Lưu batch seed, example IDs, selected unit IDs và loss config để tái lập.

Multiple Negatives Ranking Loss dùng các positive khác trong batch làm negative và hỗ trợ explicit hard negatives [36]. Vì pháp luật có alternative evidence và nhiều unit gần nhau nhưng vẫn đúng, đề tài thêm multi-positive/protected masking trước khi áp dụng cơ chế này. Cached contrastive loss/GradCache chỉ là cách đạt batch hiệu dụng lớn trong giới hạn bộ nhớ, không thay đổi nhãn hoặc hàm mục tiêu [38]. BGE-M3 cũng nhấn mạnh batching và hard negatives trong quá trình huấn luyện embedding [5].

LoRA và full fine-tune dùng cùng dataset, split và loss; cấu hình được chọn trên dev. Sealed test không được dùng để chọn learning rate, batch size, temperature, số negative, LoRA rank, checkpoint hoặc epoch.

## C.10. Quality gate và chống leakage

| Kiểm tra | Điều kiện chặn | Xử lý |
|---|---|---|
| Snapshot | Unit hoặc span không thuộc frozen snapshot | Loại record |
| Family split | Một family xuất hiện ở nhiều split | Dừng phát hành dataset |
| Query duplicate | Exact/near-duplicate xuyên split | Loại hoặc gán lại trước khi khóa |
| Synthetic split | Synthetic query xuất hiện ngoài train | Loại record và báo lỗi manifest |
| Positive provenance | Positive thiếu source span/artifact/locator | Chuyển `IDENTITY_AUX` hoặc loại |
| Temporal positive | Interval/Action không `VERIFIED` | Không tạo temporal label |
| Negative overlap | Negative thuộc positive/alternative/protected | Loại negative và ghi reason |
| Temporal negative | `Eligible` là `TRUE` hoặc `UNKNOWN` | Không promote thành negative |
| Relational negative | Candidate hoàn thành một verified evidence path | Chuyển protected/positive để review |
| Unanswerable query | Không có complete positive set | Chuyển benchmark-only hoặc loại khỏi InfoNCE |
| External data | License/provenance/split không xác minh | Không tái phân phối hoặc không dùng train |
| Test access | Mining/generation/config selection đọc sealed test | Hủy run và tạo lại từ manifest sạch |

Quality report phải thống kê theo stratum, query type, positive role, negative type, domain cluster, source và rejection reason. Báo cáo số lượng chỉ được công bố sau khi các gate trên hoàn tất; proposal không đặt trước quy mô train/dev/test.

## C.11. Ba ví dụ tạo dữ liệu

### C.11.1. Temporal negative cho BHTN

1. **Chọn source:** Một `PROVISION_VERSION` đã xác minh có hiệu lực tại `2026-01-15` và điều chỉnh thủ tục hưởng BHTN sau chấm dứt HĐLĐ.
2. **Tạo query:** Gắn `legal_as_of=2026-01-15` cùng fact `EMPLOYMENT_TERMINATED`.
3. **Tạo positive:** Version đủ điều kiện nhận role `PROCEDURE_BENEFIT`.
4. **Mine negative:** Lấy predecessor version cùng `provision_identity`.
5. **Kiểm tra:** Chỉ gán `TEMPORAL` khi predecessor có căn cứ thời gian xác minh, `Eligible=FALSE` cho mọi issue liên quan và không được giữ bởi điều khoản chuyển tiếp hoặc alternative positive set.
6. **Bảo vệ:** Definition hoặc guidance vẫn cần để hiểu thủ tục được đưa vào `Protected(q)`, không làm negative.

### C.11.2. Structural negative trong chấm dứt HĐLĐ

1. **Chọn source:** Khoản/Điểm chứa đúng điều kiện chấm dứt hoặc nghĩa vụ liên quan.
2. **Tạo query:** Nêu chủ thể, hành vi và tình tiết phân biệt điều kiện với ngoại lệ.
3. **Tạo positive:** Unit cấp Khoản/Điểm trực tiếp cùng ancestor header cần thiết.
4. **Mine negative:** Lấy sibling trong cùng Điều có từ vựng gần nhưng điều chỉnh chủ thể hoặc trường hợp khác.
5. **Kiểm tra:** Nếu sibling chứa một ngoại lệ cần cho câu trả lời, nó được chuyển vào positive/protected; chỉ sibling không giải quyết intent mới được gán `STRUCTURAL`.

### C.11.3. Relational negative cho đường Luật → Nghị định

1. **Chọn path:** Quy phạm cấp Luật và quy phạm Nghị định có edge `DETAILS_OR_GUIDES` đã xác minh.
2. **Tạo query:** Yêu cầu cả điều kiện pháp lý và thủ tục thực hiện.
3. **Tạo positive set:** Unit Luật nhận `DIRECT_RULE`; unit Nghị định nhận `DETAIL_GUIDANCE`; edge/path được lưu có thứ tự.
4. **Mine negative:** Lấy graph neighbor cùng văn bản nhưng thuộc `LEGAL_BASIS` hoặc guidance cho một điều khác.
5. **Kiểm tra:** Candidate chỉ là `RELATIONAL` negative khi không thuộc bất kỳ complete alternative path nào và không cần để giải thích scope.

## C.12. Ranh giới với benchmark và fine-tune generator

Training data và benchmark dùng chung frozen corpus nhưng khác artifact, reviewer workflow và mục đích:

- **Dữ liệu huấn luyện:** `training_examples` có thể gồm template/synthetic query và mined negatives; benchmark gold không nhận synthetic item.
- **Nhãn positive:** `positive_sets` của train phục vụ contrastive optimization; benchmark giữ complete evidence set, path, answer status và source span để đánh giá độc lập.
- Dev dùng chọn config và threshold; sealed test chỉ được mở sau khi P1 cùng manifest đã khóa.
- Generator chỉ nhận evidence sau retrieval và vẫn cố định trong tiểu luận chuyên ngành. Dữ liệu ở Phụ lục C không dùng để fine-tune generator; hướng này dành cho khóa luận tốt nghiệp.

# TÀI LIỆU THAM KHẢO

[1] P. Lewis et al., “Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks,” *Advances in Neural Information Processing Systems 33*, 2020, pp. 9459–9474. [https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html](https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html)

[2] S. Robertson and H. Zaragoza, “The Probabilistic Relevance Framework: BM25 and Beyond,” *Foundations and Trends in Information Retrieval*, 2009. [https://doi.org/10.1561/1500000019](https://doi.org/10.1561/1500000019)

[3] V. Karpukhin et al., “Dense Passage Retrieval for Open-Domain Question Answering,” *Proceedings of EMNLP*, 2020, pp. 6769–6781. [https://doi.org/10.18653/v1/2020.emnlp-main.550](https://doi.org/10.18653/v1/2020.emnlp-main.550)

[4] G. V. Cormack, C. L. A. Clarke, and S. Büttcher, “Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods,” *Proceedings of SIGIR*, 2009, pp. 758–759. [https://doi.org/10.1145/1571941.1572114](https://doi.org/10.1145/1571941.1572114)

[5] J. Chen, S. Xiao, P. Zhang, K. Luo, D. Lian, and Z. Liu, “BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation,” arXiv:2402.03216, 2024. [https://arxiv.org/abs/2402.03216](https://arxiv.org/abs/2402.03216)

[6] H. de Martim, “An Ontology-Driven Graph RAG for Legal Norms: A Hierarchical, Temporal, and Deterministic Approach,” *Legal Knowledge and Information Systems: JURIX 2025*, 2025. [https://doi.org/10.3233/FAIA251598](https://doi.org/10.3233/FAIA251598)

[7] Z. Chen et al., “LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation for Reliable Legal Reasoning,” *Proceedings of ACL*, 2026, pp. 37455–37484. [https://doi.org/10.18653/v1/2026.acl-long.1738](https://doi.org/10.18653/v1/2026.acl-long.1738)

[8] OASIS, “LegalRuleML Core Specification Version 1.0,” OASIS Standard, 2021. [https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.pdf](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/legalruleml-core-spec-v1.0.pdf)

[9] OASIS, “Akoma Ntoso Version 1.0 — Part 1: XML Vocabulary,” OASIS Standard, 2018. [https://docs.oasis-open.org/legaldocml/akn-core/v1.0/akn-core-v1.0-part1-vocabulary.html](https://docs.oasis-open.org/legaldocml/akn-core/v1.0/akn-core-v1.0-part1-vocabulary.html)

[10] Publications Office of the European Union, “European Legislation Identifier.” [https://op.europa.eu/en/web/eu-vocabularies/eli](https://op.europa.eu/en/web/eu-vocabularies/eli)

[11] W3C, “PROV-O: The PROV Ontology,” W3C Recommendation, 2013. [https://www.w3.org/TR/prov-o/](https://www.w3.org/TR/prov-o/)

[12] W. Fan et al., “Can LLMs Time Travel? Enhancing Temporal Consistency in Legal Agentic Search through Reinforcement Learning,” arXiv:2605.25920, 2026. [https://arxiv.org/abs/2605.25920](https://arxiv.org/abs/2605.25920)

[13] Quốc hội, Bộ luật Lao động số 10/2012/QH13, ban hành ngày 18/06/2012, hiệu lực từ ngày 01/05/2013. [https://vanban.chinhphu.vn/?docid=163542&pageid=27160](https://vanban.chinhphu.vn/?docid=163542&pageid=27160)

[14] Quốc hội, Bộ luật Lao động số 45/2019/QH14, ban hành ngày 20/11/2019, hiệu lực từ ngày 01/01/2021. [https://vanban.chinhphu.vn/?pageid=27160&docid=198540](https://vanban.chinhphu.vn/?pageid=27160&docid=198540)

[15] Chính phủ, Nghị định số 145/2020/NĐ-CP, ban hành ngày 14/12/2020, hiệu lực từ ngày 01/02/2021. [https://vanban.chinhphu.vn/?docid=201967&pageid=27160](https://vanban.chinhphu.vn/?docid=201967&pageid=27160)

[16] Quốc hội, Luật Việc làm số 38/2013/QH13, ban hành ngày 16/11/2013, hiệu lực từ ngày 01/01/2015. [https://vanban.chinhphu.vn/default.aspx?docid=171410&pageid=27160](https://vanban.chinhphu.vn/default.aspx?docid=171410&pageid=27160)

[17] Quốc hội, Luật Việc làm số 74/2025/QH15, ban hành ngày 16/06/2025, hiệu lực từ ngày 01/01/2026. [https://vanban.chinhphu.vn/?classid=1&docid=214560&pageid=27160&typegroupid=3](https://vanban.chinhphu.vn/?classid=1&docid=214560&pageid=27160&typegroupid=3)

[18] Chính phủ, Nghị định số 28/2015/NĐ-CP, ban hành ngày 12/03/2015, hiệu lực từ ngày 01/05/2015. [https://vanban.chinhphu.vn/?docid=179249&pageid=27160](https://vanban.chinhphu.vn/?docid=179249&pageid=27160)

[19] Chính phủ, Nghị định số 61/2020/NĐ-CP, ban hành ngày 29/05/2020, hiệu lực từ ngày 15/07/2020. [https://vanban.chinhphu.vn/?docid=200130&pageid=27160](https://vanban.chinhphu.vn/?docid=200130&pageid=27160)

[20] Bộ Lao động - Thương binh và Xã hội, Thông tư số 28/2015/TT-BLĐTBXH, ban hành ngày 31/07/2015, hiệu lực từ ngày 15/09/2015. [https://vanban.chinhphu.vn/?docid=181252&pageid=27160](https://vanban.chinhphu.vn/?docid=181252&pageid=27160)

[21] Bộ Lao động - Thương binh và Xã hội, Thông tư số 15/2023/TT-BLĐTBXH, ban hành ngày 29/12/2023, hiệu lực từ ngày 15/02/2024. [https://vanban.chinhphu.vn/?classid=1&docid=209583&pageid=27160&typegroupid=6](https://vanban.chinhphu.vn/?classid=1&docid=209583&pageid=27160&typegroupid=6)

[22] Chính phủ, Nghị định số 374/2025/NĐ-CP, ban hành ngày 31/12/2025, hiệu lực từ ngày 01/01/2026. [https://vanban.chinhphu.vn/?docid=216493&orggroupid=2&pageid=27160](https://vanban.chinhphu.vn/?docid=216493&orggroupid=2&pageid=27160)

[23] Quốc hội, Luật Bảo hiểm xã hội số 58/2014/QH13, ban hành ngày 20/11/2014, hiệu lực từ ngày 01/01/2016. [https://vanban.chinhphu.vn/?classid=1&docid=178127&pageid=27160&typegroupid=3](https://vanban.chinhphu.vn/?classid=1&docid=178127&pageid=27160&typegroupid=3)

[24] Quốc hội, Luật Bảo hiểm xã hội số 41/2024/QH15, ban hành ngày 29/06/2024, hiệu lực từ ngày 01/07/2025. [https://vanban.chinhphu.vn/?pageid=27160&docid=211199](https://vanban.chinhphu.vn/?pageid=27160&docid=211199)

[25] Chính phủ, Nghị định số 115/2015/NĐ-CP, ban hành ngày 11/11/2015, hiệu lực từ ngày 01/01/2016. [https://vanban.chinhphu.vn/?docid=182152&pageid=27160](https://vanban.chinhphu.vn/?docid=182152&pageid=27160)

[26] Chính phủ, Nghị định số 158/2025/NĐ-CP, ban hành ngày 25/06/2025, hiệu lực từ ngày 01/07/2025. [https://vanban.chinhphu.vn/?classid=1&docid=214189&orggroupid=2&pageid=27160](https://vanban.chinhphu.vn/?classid=1&docid=214189&orggroupid=2&pageid=27160)

[27] Bộ Tư pháp, Cơ sở dữ liệu quốc gia về pháp luật. [https://vbpl.vn/](https://vbpl.vn/)

[28] Văn phòng Chính phủ, Công báo điện tử nước Cộng hòa xã hội chủ nghĩa Việt Nam. [https://congbao.chinhphu.vn/](https://congbao.chinhphu.vn/)

[29] Bộ Tư pháp, Bộ Pháp điển điện tử và hướng dẫn sử dụng. [https://phapdien.moj.gov.vn/](https://phapdien.moj.gov.vn/); [https://phapdien.moj.gov.vn/qt/tintuc/Pages/huong-dan-su-dung-bo-phap-dien.aspx?ItemID=4](https://phapdien.moj.gov.vn/qt/tintuc/Pages/huong-dan-su-dung-bo-phap-dien.aspx?ItemID=4)

[30] `th1nhng0/vietnamese-legal-documents`, Hugging Face Datasets. [https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents](https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents)

[31] `WeDev-VLSP/legal-corpus` và `WeDev-VLSP/train`, Hugging Face Datasets; T.-H.-Y. Vuong et al., “DRILL Shared Task 2025: The Challenge of Deep Retrieval in the Expansive Legal Landscape,” 2026. [https://huggingface.co/datasets/WeDev-VLSP/legal-corpus](https://huggingface.co/datasets/WeDev-VLSP/legal-corpus); [https://huggingface.co/datasets/WeDev-VLSP/train](https://huggingface.co/datasets/WeDev-VLSP/train); [https://doi.org/10.25073/2588-1086/vnucsce.6463](https://doi.org/10.25073/2588-1086/vnucsce.6463)

[32] `nguyenlab/ALQAC`, Hugging Face Datasets. [https://huggingface.co/datasets/nguyenlab/ALQAC](https://huggingface.co/datasets/nguyenlab/ALQAC)

[33] `mteb/VMTEB-ALQAC-Retrieval`, Hugging Face Datasets. [https://huggingface.co/datasets/mteb/VMTEB-ALQAC-Retrieval](https://huggingface.co/datasets/mteb/VMTEB-ALQAC-Retrieval)

[34] T.-P. Nguyen, Q.-N. Nguyen, and M.-T. Nguyen, “ViLegalLM: Language Models for Vietnamese Legal Text,” *Findings of ACL*, 2026, pp. 36136–36150; `ntphuc149/ViLegalNLI`, Hugging Face Datasets. [https://aclanthology.org/2026.findings-acl.1801/](https://aclanthology.org/2026.findings-acl.1801/); [https://huggingface.co/datasets/ntphuc149/ViLegalNLI](https://huggingface.co/datasets/ntphuc149/ViLegalNLI)

[35] L. Xiong et al., “Approximate Nearest Neighbor Negative Contrastive Learning for Dense Text Retrieval,” *Proceedings of ICLR*, 2021. [https://arxiv.org/abs/2007.00808](https://arxiv.org/abs/2007.00808)

[36] Sentence Transformers, “MultipleNegativesRankingLoss,” documentation. [https://www.sbert.net/docs/package_reference/sentence_transformer/losses.html](https://www.sbert.net/docs/package_reference/sentence_transformer/losses.html)

[37] E. J. Hu et al., “LoRA: Low-Rank Adaptation of Large Language Models,” *Proceedings of ICLR*, 2022. [https://arxiv.org/abs/2106.09685](https://arxiv.org/abs/2106.09685)

[38] L. Gao, Y. Zhang, J. Han, and J. Callan, “Scaling Deep Contrastive Learning Batch Size under Memory Limited Setup,” *Proceedings of RepL4NLP*, 2021. [https://arxiv.org/abs/2101.06983](https://arxiv.org/abs/2101.06983)

[39] Beijing Academy of Artificial Intelligence, “BAAI/bge-reranker-v2-m3 — Model Card,” Hugging Face. [https://huggingface.co/BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3)

[40] M. Douze et al., “The Faiss Library,” arXiv:2401.08281, 2024. [https://arxiv.org/abs/2401.08281](https://arxiv.org/abs/2401.08281)

[41] Qwen Team, “Qwen3 Technical Report,” arXiv:2505.09388, 2025; “Qwen/Qwen3-8B-AWQ — Model Card,” Hugging Face. [https://arxiv.org/abs/2505.09388](https://arxiv.org/abs/2505.09388); [https://huggingface.co/Qwen/Qwen3-8B-AWQ](https://huggingface.co/Qwen/Qwen3-8B-AWQ)

[42] T. Gao, H. Yen, J. Yu, and D. Chen, “Enabling Large Language Models to Generate Text with Citations,” *Proceedings of EMNLP*, 2023, pp. 6465–6488. [https://doi.org/10.18653/v1/2023.emnlp-main.398](https://doi.org/10.18653/v1/2023.emnlp-main.398)

[43] K. Q. Weidinger, S. T.Y.S.S, O. Ichim, and M. Grabmair, “AQuAECHR: Attributed Question Answering for European Court of Human Rights,” *Findings of ACL*, 2025, pp. 1418–1447. [https://aclanthology.org/2025.findings-acl.74/](https://aclanthology.org/2025.findings-acl.74/)

[44] J. Wallat, M. Heuss, M. de Rijke, and A. Anand, “Correctness is not Faithfulness in RAG Attributions,” arXiv:2412.18004, 2024. [https://arxiv.org/abs/2412.18004](https://arxiv.org/abs/2412.18004)

[45] P. T. Son, N. D. Hieu, N. D. An, and D. V. Sang, “Improving Vietnamese Legal Document Retrieval Using Synthetic Data,” arXiv:2412.00657, 2024. [https://arxiv.org/abs/2412.00657](https://arxiv.org/abs/2412.00657)

[46] K. Wang, N. Thakur, N. Reimers, and I. Gurevych, “GPL: Generative Pseudo Labeling for Unsupervised Domain Adaptation of Dense Retrieval,” *Proceedings of NAACL-HLT*, 2022, pp. 2345–2360. [https://aclanthology.org/2022.naacl-main.168/](https://aclanthology.org/2022.naacl-main.168/)

[47] S. Wang, Y. Zhang, and C.-T. Nguyen, “Mitigating the Impact of False Negative in Dense Retrieval with Contrastive Confidence Regularization,” *Proceedings of the AAAI Conference on Artificial Intelligence*, vol. 38, no. 17, 2024, pp. 19171–19179. [https://doi.org/10.1609/aaai.v38i17.29885](https://doi.org/10.1609/aaai.v38i17.29885)
