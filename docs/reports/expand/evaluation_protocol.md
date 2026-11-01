# Phương án đánh giá tự động và metric

Ngày xác minh dữ liệu: **10/10/2026**. Tài liệu tách khỏi `docs/proposal/Research_Proposal.md` theo yêu cầu Trần Phúc Toàn. Phương án dùng nhãn đã được dataset cung cấp; **không tạo gold mới, không gán nhãn/review/chấm output thủ công, không phân xử A/B**. Kiểm checksum, schema, ID và leakage vẫn thực hiện tự động. Đây là thiết kế đánh giá **B0/C1-Snapshot/P1-Snapshot**, chưa có kết quả chạy; C1/P1 normative được phân biệt theo hợp đồng task mode trong proposal.

## 1. Mục tiêu và phạm vi đo

Đánh giá tác vụ **`SNAPSHOT_QA`: trả lời theo corpus cố định**, không xác nhận áp dụng pháp luật cho một vụ việc. Đo riêng **retrieval theo nhãn Điều** và **câu trả lời so với đáp án tham chiếu**. Hai metric chính tương ứng là **Article Recall@10** và **Token F1**; không cộng thành một điểm chung. Accuracy chỉ dùng ở tập có đáp án rời rạc. Kết quả phản ánh nhãn của dataset và coverage của runtime, chưa chứng nhận toàn bộ tính đúng pháp lý.

GASR, CER, Evidence Recall ở mức atom, citation support, TSR/WVCR, CAS/UAR và retention recall của domain boundary không nằm trong lần đánh giá này: dữ liệu đã kiểm chưa có đủ nhãn độc lập để chấm tự động các tiêu chí đó. Không dùng verifier của C1 để tạo ground truth hoặc gọi tỷ lệ vượt gate là độ đúng pháp lý. Ràng buộc `Eligible(v,t,c)=TRUE` vẫn giữ cho **normative retrieval**; C1-Snapshot không xét applicability vì chỉ đọc nội dung. Không nạp gói snapshot như release normative, không chuyển `UNKNOWN` thành `VERIFIED` để chấm QA.

## 2. Dữ liệu đã xác minh tải được

Đã tải mới từ URL gắn revision, tính SHA-256 và parse toàn bộ file JSON/JSONL liên quan. Không dùng artifact đã archive. Các con số dưới đây lấy từ file thực tế, không lấy tổng mẫu trong abstract.

| Nguồn | File/nhãn đã tải | Vai trò và giới hạn |
|---|---|---|
| **ViLegalExperts** — `DatNguyenAIML/ViLegalExperts`, revision `0bb255d8016b3bb8829d5b4b55e8719fd847e034` | `QA_single_context/test_data.json`: **17.821** bản ghi có `question`, `answer`, `contexts`, `link`; IR test: **8.862** bản ghi | Nguồn mở rộng có điều kiện cho QA lao động và metadata căn cứ; chưa có corpus khớp để chạy end-to-end. Nhóm ứng viên tại mục 3 có **116** câu; **106** có trường Điều, tương ứng **46** cặp số hiệu–Điều. File QA chứa metadata/context filename, không chứa toàn văn các context |
| **ALQAC 2022** trong `nguyenlab/ALQAC`, revision `699e0d080b010672c2231546a2f4b57bb97b308d` | `additional_data/ALQAC_2022_training_data/{law.json,question.json}`: **4** văn bản, **1.377** Điều, **520** câu có đáp án và `relevant_articles`; mọi tham chiếu đều tồn tại trong corpus | Có **80** câu gắn Bộ luật Lao động 2019; bộ lọc ở mục 3 chọn **19** câu thuộc nhóm hợp đồng/chấm dứt, **14** căn cứ Điều. Nguồn ưu tiên cho thực nghiệm snapshot vì có corpus đầy đủ của bộ gốc; nhãn từ **training release**, không phải official test |
| **ALQAC 2023–2025**, cùng revision trên | Đã tải law, train và các file test GOLD. Private test 2025: **82** câu, trong đó **71** đúng/sai hoặc trắc nghiệm | Đối chứng thành phần ngoài domain. Corpus 2023–2025 đã kiểm không có Bộ luật Lao động/Luật Việc làm/Luật BHXH; không dùng điểm toàn tập làm kết quả chính của đề tài lao động |
| **Zalo bản GreenNode**, revision `12d76d4d04b94ceada970fcfbe7fec20bfa97389` | `corpus.jsonl`: **61.425** Điều; qrels test: **793** cặp positive của **788** query; toàn bộ ID nối được với corpus/query | Đối chứng retrieval ngoài domain. Dùng JSONL đã parse, không phụ thuộc viewer Parquet lỗi. Có **24** query ID trùng train–test; phải loại khỏi pool train trước khi dùng test. Bộ lọc hẹp ở mục 3 không chọn được câu test nào |

**Giới hạn truy cập đã kiểm:** ALQAC cần quyền truy cập Hugging Face; tài khoản hiện có tải được file, không bảo đảm một tài khoản mới cũng có quyền. ViLegalExperts và Zalo tải được không cần token. Ba context của nhóm ViLegalExperts được chọn — `context_129823.json`, `context_23402.json`, `context_84617.json` — trả **404** tại revision đã khóa. Không chọn gói này làm benchmark có oracle-context độc lập; không giả định đã có toàn corpus ViLegalExperts. DRiLL/VLQA, VLegal-Bench và bộ 231 câu chưa có gói file đầy đủ được kiểm trong lần này, nên không là phụ thuộc bắt buộc.

Bằng chứng tải và checksum nằm tại:

- [Receipt tải chính](../../../data/external/expand/2026-10-10/evaluation_access/receipt.json).
- [Phân tích sơ bộ pool train ALQAC 2022](../../../artifacts/reports/expand/evaluation_access_2026-10-10/alqac_2022_training_feasibility.json).
- [Receipt ALQAC 2022](../../../data/external/expand/2026-10-10/evaluation_access/alqac/additional_data/ALQAC_2022_training_data/receipt.json).
- [Kết quả kiểm context ViLegalExperts](../../../data/external/expand/2026-10-10/evaluation_access/vilegalexpert/contexts_receipt.json).
- [Quy tắc và ID ứng viên ViLegalExperts](../../../artifacts/reports/expand/evaluation_access_2026-10-10/vilegalexpert_scope_candidates.json).

ALQAC không tái phân phối; chỉ giữ file local phục vụ nghiên cứu theo quyền đã có. Card ViLegalExperts chưa khai báo license rõ; không coi việc tải được là quyền công bố lại dữ liệu. Kết quả nghiên cứu dùng setting của đề tài, không tự gọi là điểm thi/leaderboard chính thức.

## 3. Chọn câu và nối nhãn với runtime

### 3.1. Tập ưu tiên có cả corpus và nhãn — ALQAC 2022

Chuẩn hóa Unicode NFC, lấy câu có positive `law_id=45/2019/QH14` và khớp ít nhất một cụm:

`hợp đồng lao động | chấm dứt hợp đồng | thử việc | sa thải | đơn phương | trợ cấp thôi việc | trợ cấp mất việc | trợ cấp thất nghiệp | bảo hiểm thất nghiệp`

Quy tắc chọn **19 câu**, **14 Điều positive**; mọi nhãn nối được với `law.json`. Giữ nguyên ID, đáp án và nhãn; giữ **toàn bộ 4 văn bản, 1.377 Điều** làm corpus chung, gồm distractor. Đáp án ngắn chấm ở trường `answer`, explanation/citation tách riêng. Đây là bộ câu được chọn tự động theo scope, có thể bỏ sót câu phù hợp; không gọi là nhãn domain đã review.

Nhãn công khai thuộc training release, không phải official held-out test hoặc bảo đảm model chưa từng thấy dữ liệu. Đề tài dành toàn bộ 19 câu cho evaluation và bảo vệ 14 Điều cùng context/version family khỏi train/dev/mining P1. Bộ này đủ input nguồn để **chuẩn bị** thực nghiệm, chưa có frozen split/index hoặc benchmark đã chạy. Chỉ có 19 câu nên kết quả chủ yếu mô tả, không đại diện mọi câu hỏi lao động.

### 3.2. Nguồn mở rộng và đối chứng

**ViLegalExperts:** áp dụng cùng bộ cụm từ và yêu cầu metadata tên Bộ luật Lao động, Luật Việc làm hoặc Luật BHXH vào QA test. Hiện có **116 câu không trùng nguyên văn sau chuẩn hóa**: 81 câu Bộ luật Lao động 2019, 30 Luật Việc làm 2013, 5 Luật BHXH 2014. **106 câu có trường Điều**, tương ứng 46 khóa căn cứ; 10 câu còn lại chỉ có nhãn QA, không tự suy Điều từ đáp án.

Ba context trả 404 khiến nhóm này **chưa là benchmark RAG sẵn sàng**. Chỉ mở lượt chạy khi có corpus nguồn phù hợp được khóa độc lập với nhãn đáp án, mapping/version rõ và báo inventory coverage trước inference. Không dựng corpus bằng cách chép nội dung `answer`, không thay toàn corpus bằng 46 Điều gold. Có thể giữ toàn nhóm và tính nguồn thiếu thành không có hit/answer, nhưng phải báo đó là thí nghiệm coverage trên corpus riêng; không gộp với ALQAC như cùng setting. QA test và IR test có nội dung chung, không tính là hai kiểm chứng độc lập.

**Đối chứng ngoài domain, không bắt buộc:** ALQAC 2025 dùng 71 câu QA rời rạc; 11 câu tự luận không gộp Accuracy. Zalo dùng 788 query có qrels test trong JSONL; không suy mẫu số từ 818 query của card Parquet. Corpus gốc của từng bộ được giữ đủ; B0 hoặc thành phần retrieval/QA generic có thể chạy đối chứng, không gọi lượt ngoài domain là C1 lao động đầy đủ. Không đưa các điểm này vào kết quả chính hoặc dùng mở rộng phạm vi phục vụ.

### 3.3. Mapping và hợp đồng input/output

ALQAC dùng `(law_id, article_id)` trong cùng bản `law.json` có checksum; C1-Snapshot unit/window giữ parent article key để evaluator gộp về Điều. Với ViLegalExperts, `(Số hiệu:, điều)` chỉ là khóa ứng viên: mapping tới corpus riêng còn cần đối chiếu nội dung/provenance và bản nguồn, không merge version bằng số hiệu/tiêu đề. Không dùng `Tình trạng:` làm eligibility đã xác minh. Không phân biệt được version thì ghi `AMBIGUOUS_VERSION`, không gọi mapping đã hoàn tất.

| Input/output | Quy ước chung |
|---|---|
| Input câu hỏi | `query_id`, `question`, `task_mode=SNAPSHOT_QA`; `choices` khi có nhãn rời rạc |
| Input cấp run | Một `corpus_snapshot_id` và manifest chung, không chọn snapshot/Điều theo gold từng query |
| Thời gian/tình tiết | Chỉ giữ dữ kiện trong câu hỏi; không điền ngày tải, năm competition hoặc hôm nay thành `legal_as_of` |
| Output | `answer`, `explanation`, `citations`, ranked retrieval trace; `answer_label` khi cần |
| Trạng thái kỹ thuật | `run_status=COMPLETED/RUN_FAILURE`, `abstained` và reason; không ánh xạ thành bốn trạng thái pháp lý $S$ |
| Nhãn evaluator | Reference, relevant articles và thông tin gold không đi vào runtime; compiler không đọc context metadata gold để giới hạn tìm kiếm |

**B0** giữ truy xuất lai cấp Điều, structure-blind windows, RRF/reranker và generator. **C1-Snapshot** dùng unit/structural context, graph từ text có span và target rõ, selector, verifier và tối đa một repair; kiểm content/span nhưng không xác nhận applicability. **P1-Snapshot** chỉ thay dense đã fine-tune của C1-Snapshot. Query BM25/dense snapshot giữ toàn câu hỏi theo serializer chung; issue chỉ phục vụ chọn context/graph, tránh lệch với nhãn QA dùng train P1. Cả ba giữ toàn corpus, fusion, **`B_pre=100`**, budget context, reranker, generator và schema trả lời. Không có cạnh liên văn bản đạt điều kiện thì báo graph coverage và không tuyên bố đã đo lợi ích graph liên văn bản.

Đây là adapter tác vụ đọc nguồn, không phải cờ bỏ temporal filter trong production normative. Kết luận normative, kiểm phiên bản/chuyển tiếp và bốn trạng thái pháp lý cần dữ liệu thời gian/tình tiết cùng nhãn riêng; chưa thuộc lượt định lượng này.

### 3.4. P1: tạo nhãn train tự động, giữ nhãn evaluation gốc

> Cập nhật 01/11/2026: nguồn train, các loại negative và các mốc so sánh của P1 được thay bằng `docs/proposal/Research_Proposal_04_p1.md` mục 2.4.1, 2.4.3 và 2.4.5. Train/dev sinh từ corpus nhóm; ALQAC 2022 chỉ còn là benchmark ngoài. Nội dung dưới đây giữ lại để tái lập lịch sử, không phải cấu hình chính.

Dành test trước, loại query trùng và mọi câu chia sẻ 14 Điều positive với 19 câu evaluation. Kiểm sơ bộ còn **499 câu ứng viên** ALQAC 2022, gồm **59 câu gắn Bộ luật Lao động**; phần còn lại phục vụ thích nghi QA pháp luật rộng, không đổi domain ứng dụng. Nhóm context/Điều trong phần còn lại để tách dev, kiểm near-duplicate và version/action family khi nguồn có thông tin. Tập family test/dev không được dùng trong positive, negative mining hoặc synthetic; nội dung vẫn hiện diện trong corpus inference.

Đối với train, dùng Điều positive gốc và answer string để tạo anchor: đáp án có biên token, xuất hiện duy nhất trong Điều, có ánh xạ span và window chứa trọn nội dung/chapeau cần thiết. Mẫu không đạt bị bỏ khỏi train với lý do tự động. **413/499** câu qua phép kiểm duy nhất bằng chuỗi chuẩn hóa sơ bộ; đây chưa phải số triplet sau biên token/window, dev và leakage. Các window khác của Điều positive không tự thành negative.

DPR cho cơ sở distant supervision từ answer string; nghiên cứu entailment chỉ ra chứa đáp án chưa đủ để chứng minh support. Vì vậy anchor là **nhãn yếu cho train**, không tạo gold span hoặc hiệu lực đã xác minh. ALQAC 2022 mô tả nhãn Điều liên quan đầy đủ; negative ngoài nhãn chỉ được hiểu là nonrelevant **theo dataset**, qua mask positive/family/dẫn chiếu/context/answer string. Không áp giả định này cho qrels không rõ completeness. Không dùng temporal/relational/structural negatives chưa có nhãn độc lập, không thêm gán nhãn hoặc review thủ công.

Chi tiết window và loss ở mục 2.4 proposal. Giữ nguyên đáp án/nhãn evaluation; không dùng anchor train để sửa gold test. Chưa đủ mẫu/checkpoint sau kiểm thì báo P1 chưa thực hiện, không dùng dense gốc rồi ghi tên P1.

## 4. Quy trình chạy không cần review thủ công

1. **Khóa dữ liệu:** revision, checksum, ID câu, nhãn gốc, mapping, danh sách câu của từng phép chấm và quy tắc chuẩn hóa. Loại bản ghi sai schema trước khi xem output và ghi inventory; không sửa đáp án/căn cứ bằng suy đoán.
2. **Chặn leakage tự động:** đối chiếu query, context trùng/gần trùng và version/action family có trong snapshot với training/mining P1. Dành test ưu tiên; loại dữ liệu giao khỏi train/dev, không loại câu test sau khi thấy điểm. Với Zalo, ít nhất phải loại 24 ID giao và query chuẩn hóa trùng. Nhãn/test không được vào training hay chọn cấu hình; synthetic chỉ dùng train.
3. **Khóa cấu hình trên dev riêng:** cùng input, snapshot, task mode, fusion, `B_pre=100` và budget context, reranker, generator và cách serialize. P1-Snapshot chỉ thay dense của C1-Snapshot; giữ các khác biệt phương pháp B0/C1. Không dùng 116/19/71 câu evaluation để chọn prompt, threshold, checkpoint hoặc seed. Chưa có dev hợp lệ thì giữ cấu hình cố định đã công bố, không tuning bằng test.
4. **Chạy trên Kaggle:** B0/C1-Snapshot mỗi phương pháp một lượt với decoding xác định; P1-Snapshot dùng ba seed huấn luyện `17,29,43` nếu có đủ checkpoint, báo từng seed và mean/std. Thiếu seed ghi chưa chạy đủ, không chọn seed tốt nhất. Đây là cấu hình cần thực hiện, chưa phải job đã chạy.
5. **Lưu trace và chấm cơ học:** query ID, ranked candidates, mapping Điều, context thực, output cuối, citations, status/reason, lỗi, latency, token và model/config revision. Nhãn tham chiếu chỉ xuất hiện trong evaluator, không đưa vào retrieval/generator/verifier.
6. **Xuất kết quả:** từng dataset, từng subset, số câu/mẫu số, điểm, failure, coverage và chi phí. Output trống, timeout, chỉ hỏi làm rõ hoặc từ chối không bị xóa khỏi tập; QA cho 0. Có câu trả lời thực chất một phần thì chấm phần trả lời và giữ status/reason. Retrieval vẫn chấm checkpoint đã tạo được trước lỗi, checkpoint không có cho 0. Mẫu số rỗng báo `N/A`.

Kiểm schema/checksum/mapping là kiểm kỹ thuật, không phải review pháp lý hoặc gán gold mới. Nếu kiểm tự động thất bại, ghi lỗi/phạm vi chưa đo được; không thêm hàng đợi bắt buộc gán nhãn thủ công vào phương án này.

## 5. Metric và cách tính

### 5.1. Retrieval theo Điều

Với câu $q$, $G_q$ là tập khóa Điều positive **dataset đã ghi**; $R_{q,k}$ là top-$k$ Điều phân biệt của output sau khi nối identifier. Dùng thứ hạng xuất hiện đầu tiên để gộp nhiều window/Khoản cùng Điều. Candidate không nối được không được xóa để đẩy positive lên; nó chiếm vị trí nhưng không tạo hit. Gold không rỗng mới thuộc tập chấm retrieval $Q_R$.

$$
ArticleRecall_q@k=\frac{|G_q\cap R_{q,k}|}{|G_q|},\qquad
ArticleRecall@k=\frac{1}{|Q_R|}\sum_{q\in Q_R}ArticleRecall_q@k
$$

**Article Recall@10** là chính cho retrieval; báo thêm $k\in\{5,20,50,100\}$ khi checkpoint có độ sâu tương ứng. Giá trị nằm trong $[0,1]$, càng cao càng tốt. Gold chưa mapping được với runtime vẫn giữ trong $G_q$ và không tạo hit; báo tỷ lệ thiếu mapping kèm điểm, không âm thầm rút mẫu số. Hit một phần của Điều chỉ được hiểu là hit căn cứ ở mức Điều, chưa chứng minh giữ đủ điều kiện/ngoại lệ hoặc đúng version.

Để thấy vị trí positive, báo **MRR@10**: $r_q$ là vị trí positive đầu tiên; điểm câu bằng $1/r_q$ nếu $r_q\le10$, ngược lại bằng 0; MRR là trung bình trên $Q_R$. Chỉ đo tìm thấy ít nhất một positive, không đo đủ mọi căn cứ.

Ở lượt ALQAC/Zalo có corpus và qrels nguyên trạng, có thể báo **macro-F2** trên tập dự đoán $R_q$ chọn bằng cutoff/threshold đã khóa trên dev:

$$
P_q=\frac{|G_q\cap R_q|}{|R_q|},\quad
R_q^{rec}=\frac{|G_q\cap R_q|}{|G_q|},\quad
F2_q=\frac{5P_qR_q^{rec}}{4P_q+R_q^{rec}}
$$

Output rỗng đặt $P_q=R_q^{rec}=F2_q=0$; mẫu số F2 bằng 0 cũng cho 0. Macro-F2 là trung bình $F2_q$. Đây là cách chấm theo qrels công bố: căn cứ hợp lệ nhưng dataset không ghi có thể bị tính không relevant; không diễn giải precision này như độ đúng pháp lý tuyệt đối.

Chấm retrieval **trước reranker** và **sau reranker**, ghi độ sâu thật. Pool graph không có thứ hạng chỉ báo recall của toàn pool, không gọi là `Recall@10`. Đối với context cuối, báo `ArticlePresence_context=|G_q∩C_q|/|G_q|`, với $C_q$ là các Điều có nội dung thực sự trong prompt. Có tên/ID mà không có nội dung không tạo presence. Không gọi phép đo này là CER.

### 5.2. QA so với đáp án tham chiếu

Lấy đúng trường `answer` cuối làm $A_q$, không nối `explanation`, danh sách citation hoặc trace vào prediction. Chuẩn hóa Unicode NFC, casefold, gộp whitespace; token hóa bằng regex Unicode `\w+|[^\w\s]`. Giữ dấu tiếng Việt, từ phủ định, số và đơn vị; không dùng quy tắc bỏ từ để che sai thời hạn/mức hưởng. Bỏ markup citation do renderer tạo bằng parser đã khóa, không xóa tùy ý nội dung pháp lý trong câu trả lời hoặc reference.

Gọi $T_p,T_g$ là multiset token của prediction và reference; $m=\sum_w\min(count_{T_p}(w),count_{T_g}(w))$:

$$
P^{tok}_q=\frac{m}{|T_p|},\quad R^{tok}_q=\frac{m}{|T_g|},\quad
TokenF1_q=\frac{2P^{tok}_qR^{tok}_q}{P^{tok}_q+R^{tok}_q}
$$

Prediction trống hoặc tổng precision/recall bằng 0 cho Token F1 bằng 0. Reference trống là lỗi dữ liệu, loại trước inference và ghi inventory. **Token F1 chính cho QA** là trung bình trên toàn tập QA đã khóa; nằm trong $[0,1]$, càng cao càng gần reference về mặt token. Nếu dataset cung cấp nhiều reference thì lấy điểm tốt nhất trong các reference đó, không tự sinh thêm reference.

Báo thêm **ROUGE-L F1** theo cùng tokenization: thay $m$ bằng độ dài longest common subsequence trong hai chuỗi token rồi tính precision, recall và F1 như trên. **Normalized Exact Match (EM)** bằng 1 khi hai chuỗi sau chuẩn hóa giống hệt, ngược lại 0; lấy trung bình theo query. Với ALQAC 2022 đáp án ngắn, yêu cầu phần `answer` ngắn và ghi explanation/citation riêng bằng cùng prompt/schema cho mọi phương pháp để tránh chấm cả bài giải thích với một span ngắn.

Các điểm lexical có thể thấp dù diễn đạt đúng hoặc cao dù sai một từ phủ định/con số. Chúng không thay GASR, không chứng minh đầy đủ ý bắt buộc hoặc đúng luật hiện hành. Không thêm LLM judge/NLI như bước review thay thế bắt buộc; không thêm chi phí judge của evaluator; verifier/repair thuộc pipeline vẫn được tính vào chi phí inference.

### 5.3. QA đáp án rời rạc

Trên 71 câu ALQAC 2025, output thêm trường `answer_label`: `Đúng/Sai` hoặc đúng một key trong `choices` của câu đó. Cùng schema/prompt cho các lượt đối chứng. Chỉ chuẩn hóa whitespace/case để so key; không dò chữ A/B/C/D trong explanation hoặc suy đáp án bằng mô hình khác.

$$
Accuracy=\frac{\sum_{q\in Q_{disc}}\mathbf1[\hat y_q=y_q]}{|Q_{disc}|}
$$

$y_q$ là nhãn gốc; $\hat y_q$ là label parse được. Thiếu/sai schema, nhiều lựa chọn, label ngoài choices, lỗi hoặc abstain cho 0. Báo đúng/sai và trắc nghiệm riêng, rồi Accuracy toàn bộ theo số câu; không gộp tự luận. Đây là kết quả thành phần ngoài domain, không dùng thay điểm QA lao động.

### 5.4. Coverage, citation kỹ thuật và chi phí

| Metric | Định nghĩa, mẫu số và ý nghĩa |
|---|---|
| Answer Coverage | Số query `COMPLETED`, `abstained=false` và `answer` không rỗng chia toàn bộ query. Báo theo status và reason; không phải tỷ lệ trả lời đúng |
| Failure Rate | Số query lỗi nạp/chạy, timeout hoặc output không parse được chia toàn bộ query; không đổi nhãn nguồn thành thiếu căn cứ |
| Citation Locator Validity | Số citation nối được tới ID/locator và nội dung đã đưa vào prompt chia số citation xuất ra. Không có citation báo `N/A`; đọc cùng tỷ lệ query có citation. Chỉ đo tính hợp lệ kỹ thuật, không đo support/applicability |
| Mapping Coverage | Số khóa căn cứ gốc nối được duy nhất tới nguồn runtime chia tổng khóa căn cứ cần chấm; báo thiếu/mơ hồ riêng, không gọi là retrieval recall |
| Latency | Median/p95 thời gian query end-to-end trên cùng phần cứng; tách retrieval/rerank/graph/generation/repair. Timeout ghi giá trị giới hạn và cờ timeout, không bỏ khỏi báo cáo |
| Tài nguyên | Token input/output, số window được chấm, số node/cạnh duyệt, số lượt repair, peak RAM/VRAM; chi phí build/fine-tune báo riêng inference |

## 6. Tổng hợp và kết luận được phép

Bảng kết quả chính có từng dataset/subset và **B0/C1-Snapshot/P1-Snapshot**, Article Recall@10, Token F1, ROUGE-L, failure, coverage và latency; metric không áp dụng ghi `N/A`. ViLegalExperts chỉ được báo khi đáp ứng điều kiện corpus/mapping ở mục 3.2; không trộn 116 câu QA với 106 câu retrieval thành cùng mẫu số, không gộp điểm ngoài domain vào điểm lao động, không xem các diễn đạt chung căn cứ là các kiểm chứng độc lập.

So C1-Snapshot–B0 và P1-Snapshot–C1-Snapshot trên cùng query. Chênh lệch báo bằng điểm phần trăm; P1 dùng mean của ba seed theo từng query và báo std riêng. Nếu đủ family độc lập, dùng paired cluster bootstrap 10.000 lần, seed `20261010`, giữ cùng cặp output và mọi query trong family. Các kiểm định chính ở hai metric và hai đối chiếu là bốn phép; CI percentile 98,75% cho mỗi phép (biên 0,625%–99,375%, mức tổng xấp xỉ 95% theo Bonferroni). Family phải dựa trên context/version/action đã mapping, không lấy số câu làm số family. Ít family hoặc mapping chưa đủ thì chỉ báo điểm mô tả và giới hạn; 19 câu ALQAC không đủ cơ sở mặc định xác nhận cải thiện nhỏ.

Có thể kết luận phương pháp tìm được nhiều căn cứ **được dataset ghi** hơn, gần đáp án tham chiếu hơn hoặc có chi phí khác. Chưa thể kết luận C1/P1 xử lý đúng mọi phiên bản/chuyển tiếp, tìm đủ mọi ngoại lệ, từ chối đúng tình huống thiếu thông tin hoặc domain boundary không loại nhầm. Các kiểm invariant tự động vẫn hữu ích nhưng là kiểm cơ chế, không thay benchmark pháp lý.

## 7. Nguồn

- [ViLegalExperts: repository phát hành của tác giả](https://huggingface.co/datasets/DatNguyenAIML/ViLegalExperts); [bài ViLegalExpert](https://arxiv.org/abs/2609.39189).
- [ALQAC: repository Nguyen Lab](https://huggingface.co/datasets/nguyenlab/ALQAC); [protocol ALQAC 2022](https://alqac.github.io/alqac-2022/); [protocol ALQAC 2025](https://sites.google.com/view/ALQAC-2025).
- [Zalo bản GreenNode](https://huggingface.co/datasets/GreenNode/zalo-ai-legal-text-retrieval-vn).
- [DPR: Dense Passage Retrieval](https://aclanthology.org/2020.emnlp-main.550/), mục 4.2: distant supervision từ answer string; thiết kế anchor trong proposal là lựa chọn của đề tài, không phải protocol pháp lý của DPR.
- [Dai và cộng sự: Improve Dense Passage Retrieval with Entailment Tuning](https://aclanthology.org/2024.emnlp-main.636/): chứa answer string chưa đủ để suy ra đáp án; dùng để nêu giới hạn nhãn yếu, không thêm NLI judge bắt buộc.

Trạng thái hiện tại: đã xác minh tải/schema/checksum và thống kê nguồn; **chưa triển khai scorer, build corpus/index, freeze benchmark/mapping, kiểm toàn bộ leakage, chạy mô hình hoặc có điểm thực nghiệm**. Không thêm bước gán nhãn/review thủ công vào các bước tiếp theo.
