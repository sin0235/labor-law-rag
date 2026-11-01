# Nhãn temporal/evidence tự động từ câu hỏi và đáp án nguồn

Ngày: **17/10/2026**. Người phụ trách: **Trần Phúc Toàn**.

Theo chỉ đạo mới nhất của Trần Phúc Toàn, **bỏ yêu cầu review độc lập/thủ công**. Quy trình hiện hành tạo nhãn tự động từ nguồn thật và kiểm bằng provenance, checksum, span, mapping và quy tắc đã khóa. Không có gate hai người duyệt, phiếu A/B hoặc bước chờ phê duyệt nhãn. `P0` được xác nhận là `B0`.

Protocol này thay phương án review đã chuẩn bị trước đó trong cùng ngày. Packet cũ tại `data/interim/expand/evaluation_gold_2026-10-17/review_packet` chỉ là artifact lịch sử, không được dùng để điều khiển workflow mới. Bộ Snapshot 19 câu và protocol ngày 10/10 giữ nguyên checksum để tái lập.

## Quyết định phạm vi ngày 22/10/2026

Trần Phúc Toàn yêu cầu ngừng tìm nguồn và loại ba câu còn `PARTIAL`: `official-qa:fb0c1da0eb8ab8ef90ed`, `official-qa:d579ea30932d5ca77201`, `official-qa:13a86b0223f1821613a2`. Bản ứng viên chính còn **278 câu COMPLETE**; ba ID bị loại khỏi gold, danh sách inference và mẫu số chấm của lượt mới. Quyết định được ghi trước lượt inference mới, không dựa vào điểm B0/C1. Các bản cũ, inventory 281 câu và protection family/training được giữ để tái lập; không sửa nhãn ba câu thành COMPLETE hoặc MISSING.

Receipt loại câu ở `data/interim/expand/evaluation_complete64_2026-10-22_v21_r6/exclusion_receipt.json`. Lượt chạy giữ hai câu panel temporal và năm câu lịch sử: **278/2/5 câu, 570 lượt B0/C1**. Báo cáo phải ghi đúng mẫu số được chọn; điểm của bộ 278 câu không thay thế điểm đã công bố cho bộ 281 câu. Trạng thái phát hành và kết quả thực thi vẫn lấy từ manifest, pointer và receipt hiện hành.

## Cập nhật contract ngày 18/10/2026

Các mục đếm seed ở phần dưới được giữ để tái lập. Release được chọn lấy từ `data/manifests/expand/evaluation_sources_current.json`; không dùng số câu của seed để suy số câu hiện hành. Theo chỉ đạo bổ sung, assertion trên câu hỏi thật có thể được gán từ văn bản gốc trước khi xem output B0/C1. Bỏ yêu cầu review thủ công vẫn giữ kiểm identity, raw span, hash, tính nhất quán nhãn và bảo vệ family/exposure.

Nhãn temporal phân biệt `TEMPORAL_VALIDITY` với `CASE_APPLICABILITY`. Scope đầu chỉ xác định chế độ của candidate tại mốc đã có trong question; scope sau còn phụ thuộc tình tiết và phạm vi áp dụng. Một điều kiện hưởng chưa thỏa không đồng nghĩa điều khoản xác lập điều kiện đã hết hiệu lực. Thiếu nguồn hoặc mapping mơ hồ không được đổi thành nhãn người hỏi thiếu facts.

`source_temporal_runtime.py` khóa gold, family, alignment, code temporal và code chấm trước inference. `source_temporal_scoring.py` đối chiếu issue span, mốc, candidate và scope; chỉ nhận quyết định validity từ trường `temporal_validity` độc lập trong trace. Không dùng trạng thái eligibility tổng hợp thay validity. Không tự lấy version đầu tiên của mapping `AMBIGUOUS`, và không bỏ `UNRESOLVED` hay output lỗi khỏi mẫu số gold đã khóa.

B0 không thực thi quyết định eligibility nên phép đo quyết định temporal riêng này báo `NOT_EVALUATED_BY_B0`. Phép chấm context/citation/QA chung vẫn áp dụng cho cặp B0/C1. Không đổi `N/A` thành B0 sai toàn bộ, và không gọi độ chính xác quyết định riêng C1 là bằng chứng C1 vượt B0 về truy xuất temporal. Gold `UNKNOWN` không cho điểm đúng khi consumer thiếu trace hoặc không chạy.

Cận cuối tháng trong gold là exclusive; QueryPlan dùng ngày cuối tháng inclusive. Bộ chấm chuyển cận này trước khi so sánh, giữ nguyên độ chính xác tháng và không tự đoán một ngày cụ thể. Nhiều mốc trong cùng câu là nhiều quyết định cần kiểm, không phải nhiều câu độc lập.

### Bổ sung ngày 19/10: đối chiếu temporal trên prompt chung B0/C1

`source_temporal_scoring.score_temporal_contexts` bổ sung phép đo cho **cả B0 và C1**, dùng candidate có nhãn `TEMPORAL_VALIDITY` và mapping `SINGLE` ở cả hai view. Một hit cần đúng version, binding Điều/văn bản và đoạn nguồn được chiếu từ alignment, nằm trong cùng một prompt thực. Chỉ ID/citation, text của version khác hoặc ghép các phần qua hai prompt không tạo hit. CLI kiểm checksum clauses, pin code reader/shared scorer và replay context từ trace trước khi chấm.

- `true_candidate_context_coverage` giữ mọi assertion TRUE có binding chung trong mẫu số; lỗi chạy, thiếu output hoặc không tạo prompt tính chưa phủ.
- `false_candidate_context_exposure` và `unknown_candidate_context_exposure` đo sự hiện diện trên các ca hoàn tất có prompt quan sát được, báo riêng từng trạng thái. Không tạo prompt không được tính thành tránh căn cứ sai thành công.
- Mọi ca mapping `AMBIGUOUS`/`UNRESOLVED` vẫn hiện trong ledger và số ca chưa đo; không tự chọn một version để tăng mẫu số chấm được. Các assertion `CASE_APPLICABILITY` không bị coi thành nhãn hiệu lực văn bản.

Đây là **sự hiện diện của căn cứ trong context**, chưa chứng minh model đã dùng căn cứ đó để kết luận quy phạm. Căn cứ hết hiệu lực vẫn có thể được nêu hợp lệ để giải thích lịch sử; không gọi exposure là tỷ lệ câu trả lời sai. Các kết quả chạy lại trên output cũ phải ghi `POSTRUN_DIAGNOSTIC_NOT_PRECOMMITTED_PRIMARY_METRIC`, giữ nguyên điểm chính, gold và prediction đã khóa. Lượt mới dùng hash scorer mới trong precommit.

Một câu có thể có cả nhãn QA/evidence và nhãn lịch sử. Overlay family dùng lại đúng `query_id` khi nội dung và URL nguồn xuất bản khớp nguyên văn; giữ checksum, mọi protection và exposure cũ, bổ sung target lịch sử vào cùng record. Không đổi ID để tăng số mẫu hoặc coi hai task của cùng câu là hai quan sát độc lập.

Job dựng source gold có thể nhận family cha đã khóa và vận chuyển ba input thực sự cần: manifest, groups, train exclusions. Closure mới phải giữ mọi article/context protection và không tách family hoặc giảm exposure cũ. Các source/span chỉ chứng minh thời gian không tự tạo liên kết family theo cùng toàn văn; chúng vẫn được bảo vệ khỏi training/mining.

### Diagnostic thành phần với mốc gold cấp trực tiếp

Để phân biệt compiler chưa giải được thời gian với lỗi của hàm hiệu lực, có thể gọi trực tiếp `temporal_validity` trên snapshot C1 đã khóa. Chỉ thực thi candidate có mapping `SINGLE`; giữ mọi assertion validity chưa nối trong ledger và mẫu số toàn panel, báo riêng accuracy có điều kiện trên ca nối được. Không chọn version đầu tiên khi AMBIGUOUS. Không dùng hàm hiệu lực thuần để chấm CASE_APPLICABILITY.

Input native gồm unit thật và `time_basis`, `legal_as_of`, `legal_interval`; expected, lý do và căn cứ gold chỉ thuộc phía chấm. Cận tháng/năm exclusive của gold đổi thành ngày cuối inclusive theo contract native. Vì ngày và candidate được cấp trực tiếp từ gold/alignment, kết quả phải ghi `CONTROLLED_GOLD_TIME_COMPONENT_NOT_END_TO_END`, `gold_time_inputs_used=true` và việc bỏ qua compiler/retriever/generator. Không đưa các input này vào lượt QA chính, gọi đó là cải thiện đầu cuối hoặc so độ chính xác riêng C1 với B0.

Diagnostic v16 được lập sau khi đã biết kết quả study chính, không thay metric đã khóa hoặc tuyên bố precommit cho study cũ. Pin worker trên server, payload, gold, family, alignment, units, code native và output; phân biệt lời gọi thành phần với lượt QA. UNKNOWN do source coverage chưa giải quyết không phải nhãn người hỏi thiếu facts và không được nới gate để khớp expected. [Receipt v16](/home/sin235/Projects/TLCN/artifacts/runs/expand/comprehensive_dataset_2026-10-17/temporal_component_v16_import_receipt.json) ghi phạm vi thực thi và giới hạn này.

### Phân loại giới hạn chọn mốc áp dụng

Ngày sự kiện có span hoặc input có provenance không tự chứng minh `legal_as_of`. Nếu compiler đã nhận được ngày sự kiện của đúng issue nhưng chưa có căn cứ chọn mốc pháp lý, runtime ghi `UNRESOLVED_LEGAL_TIME_BASIS` và `INSUFFICIENT_EVIDENCE`; không yêu cầu người hỏi bổ sung lại ngày đã có. Vẫn giữ thời gian chưa resolve và chặn kết luận áp dụng. Không áp phân loại này cho fact sai kiểu/ngày không hợp lệ, sự kiện giả định/phủ định hoặc ngày của issue khác; câu lịch sử còn cần khoảng được yêu cầu rõ.

Đổi reason đúng nguyên nhân không phải cải thiện độ chính xác chọn thời điểm hoặc chất lượng QA. Phải báo riêng số cảnh báo còn lại, số ca được mở gate, các giá trị thời gian thực sự thay đổi và các ca chưa nhận diện được. Replay compiler/gate v17 không nạp gold và dùng cùng alias rỗng ở hai phiên bản; không chấm lại hoặc thay thế các lượt pipeline đã khóa. Fixture phần mềm không được cộng vào số câu gold. [Receipt v17](/home/sin235/Projects/TLCN/artifacts/runs/expand/comprehensive_dataset_2026-10-17/time_basis_v17_import_receipt.json) giữ bằng chứng và giới hạn.

## 1. Ý nghĩa các lớp nhãn

### Nguồn quy định đính kèm dạng DOCX

`PRIMARY_DOCX_ATTACHMENT` nhận XML gốc tại `word/document.xml`, pin raw bằng URL, thời điểm, revision/checksum và locator. Reader kiểm tiêu đề `QUY ĐỊNH`, dòng dẫn quyết định mẹ, thứ tự paragraph và phạm vi thân quy định. Nó giữ tab/break gốc, nhận Điều thụt đầu dòng và từ chối tracked changes, field, DTD/entity hoặc nội dung ngoài XML tĩnh chưa hỗ trợ. Không chuyển Word thành PDF rồi mô tả như bản PDF gốc.

Các Điều trong quy định kèm theo không tự thành `article_key` của quyết định mẹ; căn cứ giữ text span, identity quyết định và locator XML, với `article_key=null`. Paragraph chỉ có identity/header không được dùng thay căn cứ nội dung. Đây là kiểm provenance và text, không chứng nhận bản ký, hiệu lực hiện hành hoặc diễn giải pháp lý.

Lô v18 thêm hai câu thật về thủ tục và kinh phí theo quy định gốc 6696/QĐ-TLĐ. Cả hai giữ `PARTIAL`; không suy thủ tục gốc áp dụng suốt năm 2023, không thay hạn gốc bằng hạn sửa đổi, không thêm gold temporal hoặc cảnh báo thiếu facts. Gold cũ được tái dựng và đối chiếu payload trước khi chọn reader mới; panel temporal/lịch sử cùng được kiểm tương thích, giữ các bản cũ để tái lập. [Receipt chọn v18](/home/sin235/Projects/TLCN/artifacts/runs/expand/comprehensive_dataset_2026-10-17/union_v18_promotion_receipt.json) khóa thay đổi.

| Nhãn | Cách tạo | Kết luận được phép |
|---|---|---|
| `references` | Kế thừa nguyên đáp án đã phát hành, tách khỏi question | So Token F1/ROUGE/EM với đáp án nguồn; chưa chứng nhận đúng pháp lý tuyệt đối |
| `source_article_keys` | Trích Điều + số hiệu rõ; tên luật có năm chỉ nối khi duy nhất trong catalog đã khóa | Coverage những căn cứ nguồn đã dẫn, không tự coi là danh sách mọi căn cứ bắt buộc |
| `question_time_mentions` | Ngày hợp lệ xuất hiện trực tiếp trong question, có offset | Dữ kiện thời gian nguồn; không tự biến mọi ngày thành `legal_as_of` |
| `source_time_links` | Cùng ngày có ở question và câu trả lời, câu trả lời nêu thời điểm/chấm dứt/thôi việc và văn bản rõ | Concordance ngày–văn bản theo nguồn; chưa chứng minh applicability đầy đủ hoặc đúng mọi provision version |
| `source_quotes` | Đoạn đặt trong dấu trích dẫn ở đáp án, có offset và hash nguồn | Quote coverage; chưa chứng minh entailment hoặc completeness pháp lý |
| `source_joint_bases` | Phát biểu nguồn “thực hiện theo quy định tại”/“phải căn cứ đồng thời”, nối rõ các Điều bằng “và” | Tập căn cứ đồng thời nguồn đã khẳng định; không tự suy mọi dependency của luật |
| `source_status_signals` | Cụm nguồn nói không đủ thông tin, đối chứng attribution, hệ quả, topic câu hỏi và phản chứng | Tín hiệu nghiên cứu có assessment; không tự tạo cảnh báo hoặc expected status |

Các nhãn trích tự động của lớp kế thừa nguồn này ghi `AUTO_SOURCE_DERIVED`; không gọi là gold pháp lý độc lập, không ghi review thủ công hoặc chuyên gia đã duyệt. Khi số hiệu/năm/Điều chưa nối chắc chắn, giữ `UNMAPPED_ALIAS`, `AMBIGUOUS_ALIAS` hoặc `MISSING_EXPLICIT_INSTRUMENT`. Không đoán năm từ ngày đăng, tự sửa citation nguồn hoặc gán Điều chưa có nhãn.

`temporal_applicability_gold` và `alternative_evidence_sets` giữ `null` khi chưa có căn cứ tự động đủ mạnh. Metric tương ứng là `NOT_MEASURED`, không biến thành 0 điểm của hệ thống hoặc gán `VERIFIED`. Việc bỏ review không tạo thêm thông tin mà nguồn chưa cung cấp.

### Đối chứng tín hiệu thiếu thông tin

Giữ mọi mention trong ledger, cùng span và kết quả đối chứng:

- `EXCLUDED`: mention nằm trong quotation, giả định, phủ định nhận định thiếu thông tin, hoặc mô tả việc cung cấp thông tin mà không gán cho câu hỏi hiện tại; không diễn giải thành hạn chế của ca đang hỏi. Ví dụ nguồn mô tả hành vi người sử dụng lao động cung cấp không đầy đủ thông tin đóng BHXH không phải kết luận rằng người hỏi thiếu dữ kiện.
- `UNCONFIRMED`: chỉ có cụm từ, chưa có đồng thời phát biểu về câu hỏi hiện tại, tình tiết đang thiếu, topic khớp question và hệ quả không thể trả lời cụ thể.
- `CONFLICT`: nguồn đồng thời khẳng định đủ thông tin trong cùng đoạn, hoặc question đã có field/value được nguồn báo thiếu. Giữ cả phản chứng, không mặc định nguồn đúng hơn input.
- `CORROBORATED_SOURCE_LIMITATION`: có đủ các dấu hiệu trên, không thấy phản chứng đã hỗ trợ. Đây là đối chứng trong nguồn, không phải hai nguồn độc lập hoặc chứng nhận tình tiết thực sự thiếu.

Ngay cả trạng thái cuối vẫn có `warning_eligible=false`, `expected_status_eligible=false`. Chưa có kiểm chứng yêu cầu facts và issue binding pháp lý thì không phát cảnh báo tự động. Một phần BHXH thiếu facts không được gán thành toàn câu thiếu thông tin khi nguồn vẫn giải quyết được phần trợ cấp thôi việc. Nguồn tự mâu thuẫn hoặc parser chưa hiểu giữ trạng thái chưa giải quyết, không bỏ ca khỏi cohort.

Ở consumer C1, lỗi tách issue được phân biệt với thiếu facts: `ISSUE_DECOMPOSITION_UNRESOLVED`/`UNSUPPORTED_ISSUE_DECOMPOSITION` đi cùng `INSUFFICIENT_EVIDENCE` và thông báo giới hạn xử lý. Các gate thiếu/mâu thuẫn thời gian hoặc case facts thật sự vẫn giữ nguyên. Các test đối chứng là fixture phần mềm; không cộng vào số query benchmark hoặc dùng tỷ lệ pass để tuyên bố false-positive rate ngoài thực tế bằng 0.

## 2. Pipeline

1. **Khóa nguồn:** URL, thời điểm, locator, checksum raw và HTML giải nén; nguồn đổi tạo artifact mới. Gzip nhận diện bằng magic bytes.
2. **Tách input:** hai layout đã kiểm của cổng Chính phủ. Báo Chính phủ lấy sapo và đoạn trước đoạn duy nhất bắt đầu `Về vấn đề này,`; phần còn lại là tài liệu trả lời. Bỏ đúng widget `RelatedNewsBox`. Hai footer đã đối chiếu chỉ được tách khi là `div` trực tiếp ở cuối nội dung, phía sau không có text: `Chinhphu.vn` và thông báo chuyên mục chỉ có giá trị tham khảo. Giữ chúng trong `non_answer_blocks` với locator/thứ tự div gốc, text và hash; không đưa vào QA. Footer đặt giữa câu trả lời, nội dung lạ hoặc ranh giới mơ hồ vẫn báo lỗi.
3. **Scope:** dùng chung quy tắc của `evaluation/cohort.py` và config đã khóa, xét question; giữ mọi record ngoài scope/candidate trong ledger. Không lọc theo thành công B0/C1.
4. **Sinh nhãn:** Điều, văn bản, ngày, quotation và tín hiệu thiếu facts được trích có offset. Chỉ nối citation với văn bản rõ trong cùng đoạn, trước Điều kế tiếp và trong cửa sổ 180 ký tự. Đây là giới hạn parser, citation chưa nối vẫn giữ trong ledger.
5. **Binding:** tên luật + năm nối tới catalog identity duy nhất, có checksum file. Đây là mapping kỹ thuật; không dùng interval/gate/verifier của C1 để tạo expected applicability.
6. **Freeze tự động:** xuất nhãn, câu hỏi sạch, toàn bộ ledger, exclusion, config/protocol/code/input hash; verifier tái tạo nhãn và scope để so sánh. Không có bước review thủ công.
7. **Chạy:** chỉ cấp allowlist `query_id`, `question`, `task_mode=NORMATIVE_QA` cho cả B0/C1. Nhãn/đáp án không được đọc bởi compiler, retriever, selector hoặc generator.

## 3. Artifact và metric

Setting bổ sung là `TLCN_CORPUS_SOURCE_REFERENCE_STUDY`: đối chiếu câu hỏi/đáp án nguồn với corpus TLCN cố định, không tuyên bố tái lập native context của dataset ngoài. Chưa thay bộ Snapshot hay metric chính Article Recall@10 và Token F1. Không dựng corpus từ đáp án hoặc chỉ những Điều được nguồn dẫn.

| File | Nội dung |
|---|---|
| `queries.jsonl` | Input chung, chỉ ba field trong allowlist |
| `labels.jsonl` | QA reference và nhãn nguồn theo capability, chỉ evaluator đọc |
| `records.jsonl` | Toàn bộ nguồn/case checksum, scope và lý do giữ/chọn |
| `train_exclusions.jsonl` | Bảo vệ source consultation/case trước training/mining; cần consumer áp dụng |
| `groups.jsonl` | Nhóm theo source context, Article family và exact/near duplicate bằng thuật toán cohort hiện có |
| `identity_documents.jsonl` | Catalog mapping kỹ thuật đã khóa, không phải gold temporal |
| `build_config.json`, `protocol.md`, `manifest.json` | Quy tắc, lineage, coverage và readiness riêng |

Phép đo bổ sung ban đầu:

- **Source citation recall trong context:** phần Điều–văn bản nguồn dẫn có text thực trong prompt. Citation/ID không có text không tạo hit.
- **Source quote exact coverage:** tỷ lệ quotation nguồn xuất hiện nguyên sau NFC/casefold/gộp whitespace trong ít nhất một chunk context. Không nhân điểm theo số chunk trùng; quote bị cắt qua nhiều chunk chưa được nối thì tính chưa phủ. Chỉ là concordance text, không phải semantic support hoặc đúng version.
- **Source date–instrument concordance:** coverage các văn bản được câu trả lời nguồn liên hệ với ngày đã có trong question. Không gọi đây là temporal success rate/applicability accuracy.
- **Source joint-basis completion:** nguồn đã khẳng định `ALL_OF` thì phải có text của mọi Điều trong tập đó. Thiếu một căn cứ không đạt; không thay “hoặc” bằng “và”, không tạo tập đủ từ một danh sách citation thông thường. Đây là completion của yêu cầu nguồn đã nêu, chưa phải đầy đủ mọi căn cứ/ngoại lệ pháp lý.

Mỗi capability có mẫu số riêng. Thiếu nhãn không đo; có nhãn nhưng failure/timeout/thiếu output thì điểm bằng 0 và giữ mẫu số. Abstain vẫn có thể có context thực để chấm retrieval/concordance. Độ đúng trạng thái issue, full evidence completeness, ordered paths, GASR/CER và normative applicability vẫn chưa đo nếu không có nhãn nguồn đủ.

## 4. Family, exposure và giới hạn

Giữ ID consultation nguồn riêng; `split_family_id` và family trong nhãn được tính bằng thuật toán cohort dùng chung: context nguồn, Article family và exact/near query. Exclusion có Article/context keys cùng case/family. Family có thể gộp nhiều câu; không dùng số consultation làm số family độc lập. Chưa chứng minh độc lập giữa các family hoặc kiểm đủ exposure thì tiếp tục `NOT_CERTIFIED`. Chín ca runtime đã dùng tuning không được coi là held-out mới. Không giả vờ một receipt/exclusion đã chứng minh mọi consumer tránh leakage.

Trong setting corpus TLCN cố định, input và reference giống nhau sau chuẩn hóa được chạy một lần, các bản còn lại giữ `ALIAS`. Cùng input nhưng reference khác nhau giữ `REFERENCE_CONFLICT` trong ledger, không chọn một đáp án để cứu kết quả và không coi đó là hệ thống báo thiếu thông tin. Near duplicate chỉ dùng nhóm bảo vệ, không tự hợp nhãn.

Năm trang đầu tiên là pool kiểm intake, không phải kích thước mục tiêu hoặc tập đại diện. Mở rộng theo nguồn/strata vòng đời hợp đồng, BHTN, BHXH theo hợp đồng, nhiều issue, lịch sử/chuyển tiếp, điều kiện và dependency. Không tạo query synthetic, đổi ngày hoặc phủ định để tăng số benchmark. Corpus toàn miền/index và các job nặng chạy Kaggle.

Acquisition hiện nhận danh sách listing đã khóa của Chính sách Online, dùng title/preview cho discovery rồi kiểm ranh giới question/answer trên trang thật. Lưu raw, discovery/access ledger và lỗi; tối đa ba request đồng thời. Các trang danh mục được chọn cố định, không phải mẫu xác suất từ toàn dân số câu hỏi. Build/kiểm toàn cohort được đóng bằng `scripts/kaggle_evaluation.py --source-evidence-catalog ... --scope-config ... --identity-source ...`, chạy trên Kaggle CPU riêng tư và khóa tất cả input/code hash.

### Nguồn ViLegalExperts trong setting corpus TLCN

Catalog có thể khai báo `question_sources` với format `vilegalexperts`, revision và descriptor câu hỏi đã khóa. Kế thừa nguyên question/answer và căn cứ metadata số hiệu–Điều; giữ riêng `provided_article_keys`, locator record và context filename. Mỗi ca ghi `native_content_equivalence=NOT_ESTABLISHED`. Đây là đối chiếu reference trên corpus TLCN riêng, không mở gate native Snapshot đang thiếu context; không dùng answer để dựng corpus hoặc giả nội dung context.

Record thiếu question/answer được cách ly riêng với reason; metadata citation lỗi chỉ làm mất binding citation tương ứng, không làm mất QA hợp lệ của nguồn khác. Source/context family được nhóm từ filename có revision, không gom toàn file QA thành một consultation. Mọi record/căn cứ thiếu tiếp tục ở ledger/exclusion; kết quả native và corpus TLCN không được gộp thành cùng estimand.

Scope source mới ở `configs/evaluation/expand_source_reference_2026-10-17_v2.json` bám mục 1.2 của proposal: hợp đồng lao động, BHTN liên quan việc làm và nghĩa vụ BHXH của quan hệ lao động. Giao kết/chấm dứt hợp đồng dân sự, tử tuất/BHXH tự nguyện hoặc chế độ công chức không tự vào main cohort chỉ vì có từ “đóng BHXH”. Câu hỏi xếp lương/tuyển dụng viên chức có nhắc quá trình làm HĐLĐ và hỗ trợ đặc biệt từ Quỹ BHTN theo Nghị quyết 116/NQ-CP có thể khớp cả in/out; giữ `CANDIDATE` trong ledger. Bộ Snapshot và scope config cũ giữ nguyên.

Inventory exposure mới chứa các question đã biết được dùng ở development/runtime và lượt Snapshot trước, có hash từng input. Bản v2 bổ sung Article keys từ 19 nhãn đã dùng ở lượt Snapshot trước; chỉ dùng chúng để bảo vệ family và đánh dấu exposure, không dùng làm gold mới. `complete=false`: chỉ kiểm phạm vi inventory đã khai báo, chưa chứng minh model nền chưa thấy source công khai hoặc đã kê đủ context development. Match lan theo family và được ghi `DEVELOPMENT_EXPOSED`; ca đó vẫn giữ nhãn và output để chẩn đoán, phải báo riêng khỏi các ca `NO_MATCH_DECLARED_INVENTORY`. Trạng thái không match chưa phải bằng chứng tuyệt đối held-out. Không có yêu cầu review thủ công để hoàn tất audit này.

`SOURCE_LABELS_BUILT` có nghĩa dữ liệu/nhãn nguồn đã tạo. `run_ready=false` còn có thể do chưa xong common-corpus adapter hoặc exposure audit; không liên quan review thủ công. `normative_gold_certified=false` nêu giới hạn kết luận, không phải gate buộc phải tìm người duyệt.

Giữ B0 không temporal filter/graph/cấu trúc dưới Điều; C1 giữ `Eligible(v,t,c)=TRUE` cho normative retrieval. Dùng cùng snapshot, model, fusion, reranker, generator, `B_pre=100`; khóa trước inference. Không đổi nhãn để cứu C1, không dùng output C1 làm expected cho chính C1.

## 5. Lệnh

```bash
rtk env PYTHONPATH=src:. .venv/bin/python -m labor_law_rag.evaluation.source_evidence build \
  --catalog artifacts/reports/expand/temporal_evidence_research_2026-10-17/source_candidate_catalog.json \
  --scope-config configs/evaluation/expand_cohort_2026-10-16.json \
  --project-root /home/sin235/Projects/TLCN \
  --identity-source artifacts/reports/expand/temporal_evidence_implementation_2026-10-17/identity_source.json \
  --output-dir data/processed/expand/evaluation/source_evidence_2026-10-17
```

`--identity-source` là descriptor có provenance/checksum của file identity catalog; thiếu catalog vẫn tạo QA, giữ alias chưa mapping. Dùng subcommand `verify OUTPUT_DIR --project-root ...` để tái tạo và kiểm nhãn. Output mới không ghi đè artifact cũ.

## 6. Bổ sung assertion theo vấn đề từ văn bản gốc

`evaluation/source_gold.py` nhận một pack assertion đã xác lập từ nghiên cứu nguồn, kiểm grounding và khóa thành supplement riêng. Đây là bước bổ sung bên cạnh nhãn trích tự động ở mục 1; không đổi nhãn hoặc manifest cohort nguồn đã đóng băng. Pack chỉ nhận full text VBPL gốc đã kiểm hash, URL, thời điểm tải và locator; không nhận output, graph hoặc quyết định eligibility B0/C1 làm nguồn.

Mỗi ca phải khớp `query_id` và `case_checksum` của cohort cha. Mỗi issue có span câu hỏi, intent `RULE_LOOKUP`/`CASE_APPLICATION`, phạm vi giải thích quy tắc/kết luận vụ việc và khai báo phạm vi issue của toàn query. Mỗi căn cứ phải nằm trong đúng số hiệu–Điều của văn bản gốc, có span text duy nhất và hash. Điều trùng số trong phụ lục được phân biệt bằng vị trí span; không gộp với Điều của phần chính.

Các tập căn cứ thay thế chứa cặp `clause_id`–`role` cho đúng issue. Mọi phần tử trong một tập là bắt buộc; hoàn thành một tập thay thế là đủ theo các yêu cầu đã khóa. Căn cứ lịch sử không tự nhận role áp dụng hiện tại. Nhãn temporal lưu riêng candidate, role, ngày có trong question, `TRUE/FALSE/UNKNOWN`, các căn cứ và lý do. Không gán ngày đăng thành ngày áp dụng hoặc nâng nhãn vụ việc lên `TRUE` khi facts cần thiết còn `MISSING/UNKNOWN`.

Nhãn facts `MISSING` cần ít nhất hai nhánh tình tiết và hai kết quả khác nhau, mỗi nhánh có căn cứ gốc, cùng lý do đối chứng trên question. `PRESENT` cần span input. `NOT_REQUIRED` chỉ dùng trong `RULE_LOOKUP`; facts chưa được chú giải không tự trở thành đã đủ. Các kiểm này xác nhận cấu trúc và grounding của assertion, **không tự chứng minh diễn giải luật, tính đầy đủ của mọi issue hoặc đúng ngữ nghĩa của hai nhánh**. Nhãn ghi `SOURCE_GROUNDED_ANNOTATION`, không ghi review thủ công hoặc chuyên gia đã chứng nhận. Không có gate tìm người duyệt.

Supplement hiện tại tại `data/processed/expand/evaluation/primary_gold_expanded_2026-10-17` có **14 câu thật đã nằm trong 281 câu**, 45 đoạn từ tám văn bản gốc, 14 issue và 14 tập yêu cầu bằng chứng. Bốn assertion temporal vẫn ở hai câu seed: tra cứu quy tắc lương tối thiểu và quyền hưởng trợ cấp thôi việc. Mười hai câu mới không được tự gắn ngày áp dụng. Gold có 13 `RULE_LOOKUP`, một `CASE_APPLICATION`; chưa có query nhiều issue hoặc issue nhiều alternatives. Một câu tra cứu quy tắc chung không mặc định cần tình tiết cá nhân. Ca cụ thể còn thiếu căn cứ chấm dứt vẫn giữ giới hạn, cùng phần giải thích cách tính có điều kiện.

Các file supplement là `assertions.json`, `clauses.json`, `labels.jsonl`, `train_exclusions.jsonl` và `manifest.json`. Manifest producer giữ trạng thái tại lúc freeze; audit bổ sung không sửa manifest này. Verifier tái tạo từ raw và kiểm cả count/readiness. Các seed lịch sử và code tương ứng được giữ để tái lập.

`evaluation/source_families.py` bảo toàn partition cũ, bổ sung cạnh từ căn cứ đích của task trên toàn inventory. URL văn bản gốc hoặc căn cứ chỉ chứng minh thời gian không tự nối mọi câu cùng luật thành một family; protection training vẫn giữ toàn bộ căn cứ và raw span. Job Kaggle CPU riêng tư đã audit 17.994 record: 281 query thuộc 58 family, 149 development và 132 không match inventory khai báo. Artifact ở `data/processed/expand/evaluation/source_reference_family_audit_2026-10-17`; verifier tái tạo đầy đủ closure. Gold 14 câu thuộc hai family; inventory `complete=false`, independence `NOT_CERTIFIED`, không tự trở thành held-out. `manual_review_required=false` và `normative_gold_certified=false` là hai thông tin riêng; không phát sinh gate tìm người duyệt.

### Bộ chấm bổ sung

Trước inference, `source_runtime.py --family-audit ...` chỉ đọc metadata manifest audit và khóa hash gold, family, code chấm. Model vẫn chỉ nhận question gốc. Sau inference, `source_scoring.py --gold-dir ... --family-audit ...` kiểm hash cam kết, trace, grounding và closure. Gold/family thêm sau inference, thay đổi hash hoặc đổi code metric bị từ chối. Evaluator dùng assignment family/exposure đã audit cho cả metric chính và supplement; không dùng nhãn gold làm query options.

- `grounded_obligation_completion`: kiểm text thực trong context, đúng số hiệu–Điều và đủ một tập yêu cầu của issue. Có thể nối phần span giữa các chunk cùng version và cùng prompt, chỉ khi từng anchor từ tám token là duy nhất trong span gold. Span ngắn cần nguyên văn trong một chunk. Không ghép qua version chưa bind hoặc các lần generation khác nhau. Metric này không tự xác nhận đủ kết luận vụ việc, entailment, role mà hệ thống đã dùng hoặc eligibility.
- `grounded_query_obligation_completion`: chỉ tính khi coverage query `COMPLETE`, đòi một prompt chứa đủ một alternative của từng issue. Báo thêm metric theo family và exposure; không coi các câu cùng family là độc lập.
- Ca âm tính về cảnh báo facts cần khai báo đủ issue, mọi issue có nhãn facts và mọi yêu cầu đã `PRESENT/NOT_REQUIRED`. `PARTIAL`, `UNKNOWN` hoặc thiếu annotation không vào mẫu số âm tính.
- `false_positive_rate` chỉ dùng các ca âm tính đã hoàn tất; không có output thì để `null` khi mẫu số hoàn tất bằng 0. `no_false_warning_success` giữ mẫu số âm tính đã khóa và tính lỗi/thiếu output bằng 0. Báo đồng thời số hoàn tất, số chưa phân loại và recall của ca thực sự thiếu facts; không dùng lỗi chạy để tạo FPR đẹp.
- Bốn assertion temporal đã có nhãn nhưng consumer hiện chưa có phép đối chiếu quyết định theo đúng issue–role cho cả B0/C1. `temporal_applicability_accuracy` tiếp tục `NOT_MEASURED`; không suy accuracy từ việc một căn cứ có mặt/vắng mặt trong context.

Lượt kiểm local hiện tại: **726 passed, 1 skipped**, Ruff đạt. Audit family đã chạy CPU Kaggle và import kiểm hash/tái tạo. Đây là proof code/dữ liệu, chưa có output GPU mới hoặc ước lượng FPR ngoài thực tế. Receipt: `artifacts/runs/expand/comprehensive_dataset_2026-10-17/expanded_gold_family_release_receipt.json`.
