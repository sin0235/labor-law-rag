[Mục lục proposal](Research_Proposal.md)

## 2.4. P1 — C1 với bi-encoder được contrastive fine-tune

### 2.4.1. Ý tưởng

P1 giữ toàn bộ pipeline C1 **trong cùng task_mode** và chỉ thay dense BGE-M3 chưa fine-tune bằng bi-encoder đã thích nghi với dữ liệu pháp luật của đề tài. Đối chiếu định lượng dùng `NORMATIVE_QA` trên cùng panel chính như Q1 (chương 2), mọi mốc chạy cùng task_mode. Mục tiêu là cải thiện relevance trong tập phiên bản đủ điều kiện của tác vụ normative. Khả năng phân biệt sai cấu trúc, quan hệ hoặc phiên bản được đo bằng các chỉ số phiên bản của panel chính (`correct_version_at_1`, `wrong_version_at_10`) và panel thời gian; không suy từ số lượng dữ liệu retrieval cấp Điều.

Reranker, generator, graph, temporal eligibility, selector và ngân sách truy xuất được giữ nguyên. Nhờ đó, so sánh C1–P1 tập trung vào đóng góp của dense retriever đã fine-tune.

**Các mốc khe dense (câu hỏi Q2 ở chương 2).** Ba hướng C1-BM25, C1-mmBERT và P1 dùng cùng khung C1; bổ sung BGE-M3 gốc và embedding tiếng Việt có sẵn làm hai mốc tham chiếu. Mỗi mốc là một cấu hình của cùng pipeline C1:

| Mốc | Khe dense | Huấn luyện | Vai trò và căn cứ |
|---|---|---|---|
| C1-BM25 | Rỗng; chỉ còn exact-reference và BM25 trên văn bản đã tách từ | Không | Phương pháp truyền thống: trọng số từ được thiết kế thủ công, không học biểu diễn [20][21][22]. Đây là cận dưới thường được báo cáo trên văn bản luật tiếng Việt [30] |
| C1-mmBERT | Bi-encoder `jhu-clsp/mmBERT-base` [32], mean pooling; không cần bước tách từ | Bắt buộc fine-tune. Công thức SBERT/DPR có mask: in-batch negative qua mask và `N_LEX` [17][24] | Mốc học sâu từ backbone chỉ tiền huấn luyện MLM, cùng loại với PhoBERT trong các công trình truy xuất luật tiếng Việt [30][31]. Thay mốc PhoBERT theo quyết định của Trần Phúc Toàn vì PhoBERT không chia được window cho phần lớn đơn vị (xem dưới bảng) |
| C1 (tham chiếu) | BGE-M3 chưa fine-tune | Không | Hàng tham chiếu, tách tác dụng của riêng việc fine-tune |
| C1-AITeamVN (đối chứng tiếng Việt) | `AITeamVN/Vietnamese_Embedding`, dùng nguyên checkpoint công bố | Không huấn luyện thêm trong đề tài; checkpoint đã được tác giả fine-tune từ BGE-M3 trên khoảng 300.000 triplet tiếng Việt | Đối chứng với embedding đã thích nghi tiếng Việt; đo tính cạnh tranh của P1 với mô hình có sẵn |
| P1 (đề xuất) | BGE-M3 | Bắt buộc fine-tune. InfoNCE [28] với `N_LEX`, `N_STRUCT`, `N_TEMP` và lọc false negative (mục 2.4.3) | Khắc phục các hạn chế đã biết của mốc học sâu từ backbone MLM (xem dưới bảng) |

C1–P1 đo tác dụng fine-tune từ cùng checkpoint BGE-M3 gốc; C1-AITeamVN–P1 so sánh hai checkpoint đã thích nghi bằng dữ liệu và quy trình khác nhau, không cô lập tác dụng riêng của công thức huấn luyện. Theo [model card của AITeamVN](https://huggingface.co/AITeamVN/Vietnamese_Embedding), model dùng vector 1024 chiều, dot product và giới hạn đầu vào 2048 token. Khóa model/tokenizer revision và cách encode trong manifest, dựng embedding/index riêng; không dùng lại vector BGE-M3 chỉ vì cùng số chiều. Dữ liệu train công bố chưa đủ chi tiết để xác nhận không giao với evaluation của đề tài; ghi rõ giới hạn này khi báo kết quả.

**Lý do thay PhoBERT bằng mmBERT.** PhoBERT-base-v2 có độ dài tối đa 256 subword token và cần văn bản tách từ RDRSegmenter [22][23]. Đo trên 26.103 đơn vị C1 v49 bằng tokenizer `vinai/phobert-base-v2` với văn bản chưa tách từ: 18.959 đơn vị (72,6%) dài hơn 256 token, trong đó 16.236 đơn vị (62,2% toàn corpus) không chia được window vì phần tiền tố `context_header` và `[TEXT]` đã chiếm quá 189 token, tức không còn chỗ cho thân văn bản cộng phần chồng lấn. Chưa đo với văn bản đã tách từ. Cùng phép đo cho thấy mmBERT-base không chia được window với 0 đơn vị ở `max_seq_length` 8192, 3 đơn vị (0,01%) ở 2048, 27 đơn vị (0,10%) ở 1024 và 596 đơn vị (2,3%) ở 512.

Các hạn chế đã biết của mốc mmBERT, nêu từ đặc tính đã công bố của mô hình và công thức huấn luyện, không từ kết quả thực nghiệm của đề tài:

1. Tiền huấn luyện MLM, không có tiền huấn luyện hướng truy xuất như BGE-M3 [8][32].
2. Model card của mmBERT liệt kê tiếng Việt (`vie`) trong metadata ngôn ngữ nhưng không nêu tiếng Việt có thuộc nhóm 110 ngôn ngữ của giai đoạn mở rộng ngữ cảnh 8K hay không; chưa có số liệu truy xuất tiếng Việt cho model này.
3. 307 triệu tham số (110 triệu không tính embedding) theo model card; kích thước, tokenizer và độ dài ngữ cảnh khác BGE-M3, nên chênh lệch giữa C1-mmBERT và P1 không quy riêng cho công thức dữ liệu; lưới 2 x 2 ở mục 2.4.5 dùng để tách phần này.
4. Negative lấy từ thứ hạng retriever dễ chứa false negative [25].

`max_seq_length` dùng khi huấn luyện và khi dựng index phải bằng nhau và được ghi vào manifest. Phép đo trên Kaggle T4 cho thấy fine-tune đầy đủ fp16 với gradient checkpointing vừa bộ nhớ đến 8192 token; Trần Phúc Toàn chốt `max_seq_length = 8192` cho cả huấn luyện và dựng index của C1-mmBERT, vì chỉ ở ngưỡng này không còn đơn vị nào không chia được window.

### 2.4.2. Sơ đồ phương pháp

```mermaid
flowchart TD
    subgraph TRAIN["Huấn luyện dense retriever"]
        C["Corpus snapshot mới từ mục 2.1"]
        T["Train families đã khóa split"]
        P["Queries, positive từ nhãn gốc/anchor và negative theo dataset"]
        L["Contrastive fine-tuning: BGE-M3 cho P1, mmBERT cho C1-mmBERT"]
        M["Bi-encoder đã fine-tune"]
        I["Tính lại embedding corpus và xây dense index"]
        C --> T --> P --> L --> M --> I
    end

    subgraph ONLINE["Pipeline C1 cùng task_mode; snapshot theo mục 2.3.4"]
        Q["Task mode, câu hỏi và dữ kiện đã cung cấp"]
        E["QueryPlan và gate của tác vụ; normative hoặc đọc snapshot"]
        X["Exact-reference và BM25 giữ nguyên"]
        D["Dense retrieval bằng bi-encoder đã fine-tune"]
        F["Weighted RRF giữ nguyên"]
        R["Graph expansion và reranker giữ nguyên"]
        S["Evidence-set selection giữ nguyên"]
        G["Generator, citation renderer và verifier giữ nguyên"]
        A["Câu trả lời, bằng chứng, evidence path và trạng thái"]
        Q --> E
        E --> X
        E --> D
        X --> F
        D --> F
        F --> R --> S --> G --> A
    end

    M --> D
    I --> D
```

Các nhánh yêu cầu làm rõ và thiếu bằng chứng của P1 được giữ như C1; sơ đồ tập trung thể hiện thành phần dense được thay đổi.

### 2.4.3. Dữ liệu contrastive không gán nhãn thủ công

Input encoder là $\tilde q=Serialize(task\_mode,q,t,I_q,c)$. `Serialize` chỉ định dạng nhiệm vụ, câu hỏi và dữ kiện đã có, không thêm đáp án hoặc suy luận pháp lý; trường không dùng nhận giá trị rỗng. C1 và các mốc Q2 dùng cùng serializer khi train/inference; C1-mmBERT không thêm bước tiền xử lý tách từ. Trong `SNAPSHOT_QA`, dense nhận toàn câu hỏi như nhãn QA gốc; compiler dùng issue cho selector/graph, không tự tạo cặp issue–anchor chưa có nhãn. Không tự điền $t$ từ năm dataset.

**Nguồn và split.** Dữ liệu train/dev của P1 và C1-mmBERT được sinh từ corpus snapshot của đề tài, không lấy từ dataset ngoài corpus. Có hai nguồn:

1. **Câu hỏi–đáp thật từ nguồn chính thức.** Câu hỏi và trả lời trên cổng Chính sách Online (`chinhsachonline.chinhphu.vn`, mục lao động – tiền lương và bảo hiểm – trợ cấp xã hội) được thu thập có URL, thời điểm tải, locator và checksum, lọc theo phạm vi ở mục 1.2.1.a. robots.txt của nguồn cho phép thu thập; nội dung có bản quyền và khi phát hành lại phải ghi rõ nguồn, nên mỗi câu giữ `source_url`. Các Điều được trả lời viện dẫn được nối về provision của corpus bằng cùng quy trình `AUTO_SOURCE_DERIVED` của bộ evaluation. Mọi family nằm trong bộ evaluation hoặc trong danh sách loại trừ train của nó (`train_exclusions.jsonl` và các nguồn trong `train_mining_exclusion_required`) không được dùng.
2. **Câu hỏi tổng hợp.** Câu hỏi được sinh từ provision version thuộc train family, chỉ sau khi khóa split. Mỗi câu ghi provision nguồn, model/revision của generator và prompt checksum. Chỉ dùng cho train, không dùng cho dev, test hoặc gold.

Split khóa theo version/action family và nhóm Điều trước mọi bước sinh câu hoặc mine negative. Điều positive của evaluation được bảo vệ: câu train/dev cùng Điều hoặc trùng gần (near-duplicate) với câu evaluation bị loại khỏi pool, và các Điều này không dùng để sinh câu hoặc làm negative. Corpus inference vẫn giữ toàn bộ provision. ALQAC 2022 [16] không còn là nguồn huấn luyện của cấu hình chính. Nó chỉ dùng làm benchmark ngoài cho kiểm tra hợp lý (sanity check), cùng một ablation riêng "thêm ALQAC vào train" nếu cần.

**Positive window tự động.** Nhãn `(law_id, article_id)` xác định Điều positive, chưa xác định mọi Khoản/Điểm/window. Với train, chuẩn hóa NFC, casefold và whitespace, tìm đáp án gốc như một chuỗi liên tiếp có biên token trong Điều positive. Chỉ tạo anchor khi đáp án không rỗng, xuất hiện duy nhất trong Điều và ánh xạ được về span gốc. Chọn window C1 chứa trọn anchor và chapeau/context bắt buộc; nhiều window do overlap thì chọn anchor gần tâm nhất, hòa điểm lấy ID ổn định. Không có window phù hợp thì bỏ mẫu khỏi train, ghi lý do; không đưa sang review thủ công. Không gán các window còn lại của Điều thành negative.

Cách dùng answer string để tạo positive có cơ sở từ distant supervision của DPR [17]. Nhưng chứa đáp án chưa chứng minh entailment hoặc đủ căn cứ [18]; nhãn này chỉ là `WEAK_TRAIN_LABEL`, không nâng source span, applicability hoặc gold thành `VERIFIED`. Số triplet sẵn sàng huấn luyện chỉ được báo sau khi kiểm biên token, window/context, split và leakage trên pool đã khóa. Với multi-positive, chỉ các Điều có anchor đạt điều kiện đóng góp window; mọi Điều positive gốc vẫn được bảo vệ khỏi negative pool.

Với câu hỏi tổng hợp, positive là window của chính provision version dùng để sinh câu; nhãn này cũng chỉ là `WEAK_TRAIN_LABEL`.

**Negative.** Mọi negative đều là `WEAK_TRAIN_LABEL`, không được gọi là căn cứ sai pháp lý đã xác minh. Mọi loại negative đều qua cùng một **mask chung** trước khi vào loss. Mask loại:

- provision positive và ancestor/descendant của nó;
- target dẫn chiếu `VERIFIED` từ positive;
- family được bảo vệ;
- window khác vẫn chứa answer string.

Điểm khác biệt chính so với công thức DPR nằm ở chỗ nhãn negative được suy từ cấu trúc và khoảng hiệu lực mà corpus đã xác minh, chứ không chỉ từ thứ hạng của một retriever. Có bốn loại negative:

| Loại | Định nghĩa | Điều kiện bắt buộc | Căn cứ |
|---|---|---|---|
| `N_LEX` | Ứng viên BM25 thứ hạng cao trên phần train | Qua mask chung | DPR [17] |
| `N_STRUCT` | Khoản/Điều anh em trong cùng văn bản hoặc cùng Chương, gần nghĩa với positive | Không có quan hệ `VERIFIED` với positive; qua mask chung | Negative lấy từ chính index của corpus [26] |
| `N_TEMP` | Provision version khác của **cùng** `provision_identity` | Xem ba điều kiện dưới bảng | Lọc hiệu lực cứng [3]; góp ý hướng dẫn |
| Lọc false negative | Loại ứng viên có điểm quá gần positive | Ngưỡng tỷ lệ theo điểm positive, chọn trên dev rồi khóa | [25][27] |

Ba điều kiện bắt buộc của `N_TEMP`:

1. Câu hỏi có $t$ tường minh. Với câu thật, $t$ lấy từ `question_time_mentions`; với câu tổng hợp, $t$ được sinh nằm trong interval `VERIFIED` của positive.
2. Tại $t$, positive có `Eligible=TRUE`, còn negative có `Eligible=FALSE` với lý do `OUTSIDE_EFFECTIVITY`, cả hai suy từ interval `VERIFIED`.
3. Văn bản của negative khác văn bản positive sau chuẩn hóa NFC, casefold và whitespace.

Version có trạng thái `UNKNOWN` hoặc `CONFLICT`, hoặc trùng văn bản với positive, không được làm negative. Lý do: một bản cũ trùng nội dung không sai về mặt nội dung, và một trạng thái hiệu lực chưa xác minh không được suy thành "hết hiệu lực".

Trong `NORMATIVE_QA`, temporal gate đã loại version ngoài hiệu lực trước dense, nên `N_TEMP` không tác động lúc suy luận của luồng này. Vai trò của `N_TEMP` là dạy encoder tách nội dung khác biệt giữa các version gần trùng. Tác dụng của nó được đo ở ablation tắt temporal gate trên cùng corpus normative, không được suy ra từ C1–P1 normative. ALQAC không có phiên bản nên không dùng để đo `N_TEMP`.

In-batch item phải qua cùng mask theo từng query; không tự coi positive của câu khác là negative. Mẫu thiếu positive không tham gia loss. Câu không có hard negative sau lọc vẫn dùng in-batch negative đã qua mask; chỉ câu không còn negative nào bị bỏ. Hai công thức dữ liệu của lưới 2 x 2 dùng cùng tập câu train, nên khác biệt giữa chúng không do tập câu. Dataset có qrels chưa đầy đủ không cho phép suy mọi item chưa gán nhãn thành negative. Không dùng ViLegalExperts đang thiếu context, Zalo ngoài scope hoặc DRiLL chưa kiểm file làm phụ thuộc huấn luyện.

P1 không thay gate hoặc tự xác lập hiệu lực. Lợi ích từ pool QA pháp luật rộng phải được đo trên evaluation lao động đã giữ độc lập; chưa đủ mẫu/checkpoint thì báo P1 chưa thực hiện, không đổi tên dense chưa fine-tune thành P1.

### 2.4.4. Mục tiêu huấn luyện và cách đưa vào pipeline

P1 tối ưu embedding dense lấy tại token đại diện `[CLS]` của BGE-M3 bằng positive-averaged InfoNCE:

$$
\mathcal{L}(\tilde q)=-\frac{1}{|P_{\tilde q}|}\sum_{p\in P_{\tilde q}}\log\frac{\exp(s(\tilde q,p)/\tau)}{\exp(s(\tilde q,p)/\tau)+\sum_{n\in N_{\tilde q}}\exp(s(\tilde q,n)/\tau)}
$$

| Ký hiệu | Ý nghĩa và miền giá trị |
|---|---|
| $q$, $\tilde q$ | Câu hỏi thuộc train split và input văn bản có task mode, thời gian/tình tiết đã cung cấp theo mục 2.4.3 |
| $P_{\tilde q}$, $p$ | Tập window positive từ nhãn gốc và anchor tự động theo mục 2.4.3 của input $\tilde q$ và một phần tử trong tập; $\lvert P_{\tilde q}\rvert$ ít nhất bằng 1 |
| $N_{\tilde q}$, $n$ | Tập window negative qua nhãn dataset/mask tự động và một phần tử trong tập; có ít nhất một negative và $P_{\tilde q}\cap N_{\tilde q}=\varnothing$ |
| $s(\tilde q,u)$ | Cosine similarity giữa embedding input câu hỏi và window $u$, nhận giá trị trong $[-1,1]$ |
| $\tau$ | Temperature dương; giá trị nhỏ làm chênh lệch điểm nổi bật hơn, giá trị lớn làm trọng số gần nhau hơn; chọn trên dev rồi khóa |
| $\exp$, $\log$ | Hàm mũ cơ số $e$ và logarit tự nhiên |
| $\mathcal{L}(\tilde q)$ | Loss không âm của input câu hỏi; lấy trung bình trên các positive, cần được tối thiểu hóa khi huấn luyện |

Bi-encoder tạo embedding query và window cùng số chiều, được chuẩn hóa về độ dài L2 bằng 1; khi đó cosine similarity bằng tích vô hướng của hai vector. Với mỗi $p$, tử số là trọng số $\exp(s(\tilde q,p)/\tau)$, còn mẫu số cộng trọng số đó với toàn bộ negative qua mask ở mục 2.4.3. Tỷ số nằm trong $(0,1)$; dấu trừ trước log làm loss lớn khi positive kém nổi bật so với negative. Hệ số $1/|P_{\tilde q}|$ lấy trung bình để câu hỏi nhiều positive không tự có trọng số lớn hơn.

Mỗi positive được so riêng với $N_{\tilde q}$; các positive khác không xuất hiện như negative trong mẫu số. Mask cho in-batch negatives là quyết định giữ/loại từng cặp query–window khỏi $N_{\tilde q}$, dựa trên nhãn và protected set của đúng tình huống; window thuộc unit được bảo vệ cũng không trở thành negative chỉ vì thiếu nhãn span. Loss huấn luyện được lấy trung bình trên các input câu hỏi trong batch.

Loss này học relevance theo nhãn huấn luyện, chưa trực tiếp tối ưu tính đầy đủ của cả tập bằng chứng. Retrieval và context cuối được chấm theo nhãn Điều có sẵn; không suy ra nhãn căn cứ thay thế, dependency bắt buộc hoặc span gold từ anchor train.

Version/action family split được khóa trước khi sinh synthetic query hoặc mine negative. Synthetic queries chỉ được sinh từ train families và chỉ sử dụng cho train; benchmark dùng nhãn tham chiếu có sẵn và được giữ độc lập với training. Test không được dùng cho training, mining hoặc chọn cấu hình.

Chế độ full fine-tune hay LoRA theo quy tắc ở mục 2.4.5; checkpoint chọn bằng dev độc lập, không chọn bằng test. Khi chưa có dev hợp lệ, khóa một cấu hình trước chạy và không tuyên bố đã tìm cấu hình tối ưu. Sau huấn luyện, embedding các window corpus được tính lại bằng mô hình đã chọn và dense index được xây tương ứng. Khi xử lý câu hỏi, cả embedding query và embedding window phải sử dụng cùng model/tokenizer revision; manifest không khớp thì runtime từ chối nạp index. Kết quả window vẫn được gộp về logical unit như C1, không thay đơn vị retrieval hoặc budget cuối.

Dense retriever đã fine-tune truy xuất đúng tập của C1 cùng tác vụ: content đã kiểm trong snapshot hoặc phiên bản đủ điều kiện trong normative. Nó không thay thế temporal hard filter của luồng normative hoặc tự quyết định hiệu lực. Mọi bước sau dense retrieval tiếp tục sử dụng cấu hình C1, từ fusion và graph expansion đến chọn bằng chứng, sinh và kiểm chứng câu trả lời.


### 2.4.5. Quy tắc so sánh các mốc khe dense

1. **Giữ chung:** snapshot, split, serializer $\tilde q$, đơn vị provision, trọng số weighted RRF, `B_pre=100`, reranker, generator và ngân sách context. Bảng chính của Q1 và Q2 dùng panel thống nhất 143 câu tại ngày đăng Q&A (quyết định ngày 09/11/2026, thay quyết định 30 câu ngày 08/11/2026; xem đầu chương 2). Mốc P1 trong bảng chính là một checkpoint duy nhất, v3 bước 812, chọn theo dev trước khi chạy eval; các checkpoint v3 khác và v4 không đưa vào bảng.
2. **Window theo độ dài tối đa của model:** đơn vị dài hơn `max_seq_length` của model được chia thành các window chồng lấn, rồi lấy điểm cao nhất (max) gộp về đơn vị, như C1 hiện đang làm với BGE-M3. Tỷ lệ đơn vị bị chia window và số đơn vị không chia được window (nếu có) được đo bằng tokenizer của từng model trên 26.103 đơn vị C1 v49 và báo cho từng mốc như một đặc tính của model, không đổi đơn vị riêng cho từng mốc. Dựng index dừng khi còn đơn vị không chia được window; không cắt bớt `context_header` riêng cho một mốc.
3. **Cùng ngân sách tinh chỉnh trên dev:**
   - C1-BM25 chỉnh tham số $k_1$ và $b$.
   - C1-AITeamVN dùng nguyên checkpoint, không chọn checkpoint hoặc huấn luyện thêm bằng dữ liệu đề tài; không thêm vào lưới train 2 x 2. Chi phí bổ sung gồm encode corpus, dựng index và eval. Trước full eval phải chạy mẫu nhỏ B0/C1-AITeamVN trên đúng runtime Kaggle, kiểm trace và receipt theo gate chung.
   - C1-mmBERT và P1 chỉnh learning rate, temperature (lưới $\{0{,}02;\,0{,}05\}$) và số epoch với cùng số lượt thử, cùng 3 seed; báo trung bình và độ lệch.
   - Checkpoint chọn bằng dev. LoRA [29] chỉ dùng khi full fine-tune không vừa phần cứng, và áp dụng cùng chế độ cho hai mốc có huấn luyện.
4. **Báo hai tầng chỉ số:** trước rerank để khảo sát ảnh hưởng của khe dense trong khung dùng chung, và sau rerank cho kết quả đầu-cuối, cùng panel `CURRENT_VERIFIED` và cùng mẫu số. Danh sách trước rerank đã qua fusion/graph theo pipeline, không gọi là kết quả dense-only. Reranker dùng chung có thể làm co chênh lệch giữa các mốc; đây là đặc tính của khung, phải nêu khi diễn giải.
5. **Tách backbone khỏi công thức dữ liệu:** chạy lưới 2 x 2 dưới đây. Nếu dữ liệu đề xuất cải thiện cả hai backbone, đó là bằng chứng giá trị của bộ dữ liệu không phụ thuộc vào một mô hình.

| | DPR có mask (in-batch qua mask + `N_LEX`) | Negative đề xuất (mục 2.4.3) |
|---|---|---|
| mmBERT | C1-mmBERT | C1-mmBERT + dữ liệu đề xuất |
| BGE-M3 | P1 − dữ liệu đề xuất | P1 |

Hai công thức còn khác nhau ở số negative mỗi câu: bản đề xuất trung bình 3,8 hard negative (0 đến 7), bản DPR có mask luôn 3. Chênh lệch giữa hai ô có thể một phần do số negative chứ không do loại negative; số negative theo loại được ghi lúc huấn luyện để báo kèm. Bản đề xuất còn qua lọc false negative loại khoảng 52% ứng viên theo điểm BGE-M3 gốc, nên negative còn lại là những cái BGE-M3 vốn xếp thấp hơn positive.

6. **Thống kê:** bootstrap ghép cặp theo câu hỏi, có khoảng tin cậy. Ước lượng sai khác tối thiểu phát hiện được (MDE) trên dev trước khi chốt cỡ test. Không kết luận "tốt hơn" khi khoảng tin cậy chứa 0.

7. **Quyết định về C1-AITeamVN (09/11/2026):** giữ làm mốc đối chứng, không fine-tune thêm. Checkpoint đã được tác giả huấn luyện trên khối dữ liệu lớn hơn nhiều so với 11.389 cặp tổng hợp của đề tài (khoảng 300.000 triplet theo model card; thành phần dữ liệu và mức trùng với panel chưa được kiểm), nên mốc này trả lời câu hỏi dữ liệu đề tài có đáng công so với một mô hình có sẵn. Fine-tune thêm làm lẫn đóng góp của hai nguồn dữ liệu và mất vai trò mốc không huấn luyện. Không loại trừ được khả năng checkpoint đã thấy văn bản pháp luật tiếng Việt khi huấn luyện; giới hạn này đi kèm mọi bảng có mốc này.

### 2.4.6. Kết quả bản nháp trên panel thống nhất 143 câu

Bản nháp, chưa đóng băng: scorer chưa được Trần Phúc Toàn duyệt, chấm ở cấp Điều (chưa phân biệt version), không gọi model.[^unified-results] Mọi hệ thống họ C1 chạy với `legal_as_of` bằng ngày đăng Q&A của từng câu (proxy, không phải `legal_as_of` của vụ việc); B0 không lọc thời gian nên dùng lượt đóng băng. Cả 143 câu đều hoàn tất, không có `RUN_FAILURE`. Khoảng tin cậy là bootstrap 10.000 lần, hạt giống 7.

**Trước rerank (cột chính theo xác nhận ngày 07/11/2026)**

| Hệ thống | recall@10 | MRR@10 | complete@50 | recall@100 | temporal_invalid@10 |
|---|---|---|---|---|---|
| B0 | 0,214 | 0,157 | 0,434 | 0,620 | 0,473 |
| C1-BM25 | 0,300 | 0,189 | 0,538 | 0,613 | 0 |
| C1 | 0,531 | 0,354 | 0,727 | 0,793 | 0 |
| P1 (v3 bước 812) | 0,547 | 0,371 | 0,783 | 0,858 | 0 |
| C1-AITeamVN | 0,582 | 0,371 | 0,818 | 0,870 | 0 |

**Sau rerank**

| Hệ thống | recall@10 | MRR@10 | complete@50 | recall@100 | temporal_invalid@10 |
|---|---|---|---|---|---|
| B0 | 0,248 | 0,145 | 0,441 | 0,620 | 0,504 |
| C1-BM25 | 0,447 | 0,316 | 0,538 | 0,613 | 0 |
| C1 | 0,575 | 0,359 | 0,720 | 0,786 | 0 |
| P1 | 0,567 | 0,353 | 0,804 | 0,858 | 0 |
| C1-AITeamVN | 0,579 | 0,351 | 0,818 | 0,870 | 0 |

**Chỉ tầng dense, trước lọc thời gian và fusion** (lấy từ `dense_top`; C1-BM25 không có khe dense): recall@10 là 0,286 (C1), 0,279 (P1), 0,369 (C1-AITeamVN); MRR@10 là 0,147, 0,174, 0,267; recall@100 là 0,513, 0,590, 0,629. `temporal_invalid@10` của tầng này là 0,49 đến 0,57 vì chưa qua cổng temporal.

**Kết luận được ủng hộ (khoảng tin cậy 95%, ghép cặp):**

- **Q1, C1 so với B0:** recall@10 sau rerank tăng 0,327 (CI theo câu 0,26 đến 0,40; theo Điều gold 0,25 đến 0,40; thắng 62, thua 0); MRR@10 tăng 0,214; complete@50 tăng 0,280; `temporal_invalid@10` giảm 0,504. Phép so đo cả gói khung, như mô tả ở đầu chương 2. Việc `temporal_invalid@10` về 0 là hệ quả thiết kế của cổng temporal, không phải phát hiện thực nghiệm.
- **Q2, khe dense có giá trị:** C1-BM25 kém C1 ở mọi chỉ số, recall@10 giảm 0,128 sau rerank và 0,231 trước rerank; complete@50 giảm khoảng 0,18; CI không chứa 0.
- **Q2, fine-tune mở rộng độ phủ ứng viên:** recall@100 của P1 hơn C1 0,065 (CI 0,015 đến 0,119; thắng 17, thua 5); của C1-AITeamVN hơn C1 0,077 (CI 0,033 đến 0,125). Recall@100 được thêm vào scorer sau khi đã xem kết quả nên là chỉ số thăm dò (post hoc), không phải chỉ số khóa từ đầu.
- **P1 so với C1-AITeamVN:** trên pipeline đầy đủ không phân biệt được ở mọi chỉ số (recall@10 sau rerank −0,012, CI −0,055 đến 0,029; recall@100 −0,012, CI −0,061 đến 0,037). Điều này cho thấy "không phân biệt được", không chứng minh "ngang nhau". Ở tầng dense thuần C1-AITeamVN xếp hạng tốt hơn ở top đầu: MRR@10 chênh 0,093 (CI của P1 trừ AITeamVN −0,153 đến −0,035).

**Không được kết luận từ bảng này:**

- P1 hơn C1 ở top 10: recall@10 sau rerank khác −0,008 (CI −0,05 đến 0,04) và MRR@10 khác −0,006.
- Gain complete@50 sau rerank của P1 so với C1 là 0,084 (CI theo câu 0,02 đến 0,15) nhưng CI theo Điều gold chạm 0 (0,00 đến 0,16); chỉ ghi là xu hướng.
- Reranker và fusion dùng chung làm co chênh lệch giữa các mốc ở top 10: C1-AITeamVN có độ phủ dense@100 cao hơn C1 nhưng recall@10 sau rerank chỉ hơn 0,005. Có 19 câu mà gold nằm trong top 100 dense của C1-AITeamVN nhưng mất khỏi top 10 cuối (10 với C1, 15 với P1); nguyên nhân từng câu chưa được phân tích và thuộc phạm vi KLTN.

**Giới hạn phải đi kèm mọi bảng:** panel chỉ có 9 cụm `split_family_id` nên CI theo cụm gần như suy biến; gold chỉ gồm 2 văn bản và 22 Điều ở phần panel đến từ `CURRENT_VERIFIED`, trong đó 20 trong 30 câu thuộc `DEVELOPMENT_EXPOSED`; panel được chọn bằng cổng `temporal_validity` của C1 nên thiên về C1; ngày đăng là proxy; 5 câu có mốc sự kiện sau ngày đăng (panel `UNIFIED_clean` 138 câu bỏ các câu này và cho kết luận như trên); phạm vi báo cáo được chọn sau khi đã xem kết quả nên không phải test độc lập mới; `temporal_invalid@10` không cùng định nghĩa với `wrong_version_at_10` đóng băng; recall@100 là chỉ số post hoc. Panel snapshot 30 câu (`A_snapshot_reference_frozen`) được giữ để đối chiếu và không so số trực tiếp với bảng này. Việc phân tích 19 câu mất ở fusion hoặc rerank, test độc lập và cải thiện negative của P1 để lại cho KLTN.

[^unified-results]: Bằng chứng nội bộ, tách khỏi danh mục tài liệu công bố: số liệu từ `artifacts/reports/expand/eval_unified_2026-11-09/multi_v13.json` do `artifacts/runs/expand/eval_luna_2026-11-09/replay_pub/score_replay.py` sinh (`status` là `PRELIMINARY_UNFROZEN_SCORER`), từ lượt replay `replay_pub`, `replay_a29`, `q2_pub/bm25`, `q2_pub/aiteamvn` (đều cùng `package_freeze_sha256` e36af358099c8f57c357d5df900e450517fa2dc2ab1d89702853b6c2a578d147; B0 lấy từ lượt đóng băng `eval_luna_2026-11-07/results_b0_c1_q2_luna.jsonl`). Nhãn panel từ `eval_freeze_2026-11-09_v3/label_audit.jsonl`. Thông tin dữ liệu huấn luyện của C1-AITeamVN lấy từ model card công bố (xem ghi chú ở mục 2.4.1); chưa kiểm độc lập.
