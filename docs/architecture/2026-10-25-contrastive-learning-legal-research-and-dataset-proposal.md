# Contrastive learning cho truy xuất pháp luật — nghiên cứu, hướng áp dụng và đề xuất dữ liệu train

**Tài liệu nghiên cứu và đề xuất; chưa có code, dữ liệu hay kết quả huấn
luyện.** Tài liệu bổ sung cho [kế hoạch P1](2026-10-23-p1-contrastive-retriever-plan.md)
(gọi tắt “kế hoạch P1”), không thay thế nó và không đổi hợp đồng nghiên cứu trong
[proposal](../proposal/Research_Proposal.md) (Mục 2.8, 3.6, 4.6, Phụ lục C). Các phần
đã có trong kế hoạch P1 (model spec, split, loss có mask, GradCache, ngân sách Kaggle)
chỉ được nhắc lại khi có thay đổi.

## 1. Kết luận ngắn

1. Các nghiên cứu gần đây ủng hộ thiết kế P1 hiện tại ở ba điểm: dùng nhiều positive,
   hard negative phải có cơ chế chống false negative, và với văn bản luật thì cấu trúc
   quan trọng hơn kích thước model. Chưa có công trình công bố nào dùng **temporal
   negative theo hiệu lực văn bản** (version cùng identity, khác interval). Đây là điểm
   mới của đề tài và cũng là chỗ rủi ro nhất.
2. Hàm loss của proposal là **trung bình InfoNCE một-positive theo từng positive**: mẫu số
   chỉ gồm `p` và `N_q`, không có các positive khác. Nghiên cứu KDD’26 (Wang et al.)
   cho thấy các loss đưa positive khác vào mẫu số (JointLH) nhạy với positive kém chất
   lượng, còn sampling một positive ngẫu nhiên lại khá bền. Thiết kế của proposal nằm
   giữa hai cách này. Rủi ro còn lại là positive vai trò phụ (`DEFINITION_SCOPE`,
   `DETAIL_GUIDANCE`) kéo query lệch khỏi `DIRECT_RULE`. Kế hoạch P1 đã có phép đo
   recall theo role; tài liệu này thêm một ngưỡng để quyết định (Mục 4.1).
3. Hướng áp dụng nên làm: **P1 dense retriever** (đã nằm trong hợp đồng) cộng một
   **baseline chẩn đoán** là checkpoint BGE-M3 đã fine-tune sẵn cho tiếng Việt. Các hướng
   khác (contrastive cho verifier NLI, reranker, encoder dùng graph) có giá trị nhưng làm
   đổi G2 hoặc reranker, nên chỉ ghi thành hướng phát triển (Mục 3).
4. Bộ dữ liệu train đề xuất xoay quanh **5 cặp thế hệ văn bản** trong corpus (BLLĐ
   2012→2019, Luật Việc làm 2013→2025, Luật BHXH 2014→2024 và các nghị định đi kèm). Đây
   là nguồn temporal/transition negative có thật. Quy mô kế hoạch: khoảng 1k query
   `VERIFIED_UNIT`, 8–15k `SYNTHETIC_UNIT`, 5–10k `IDENTITY_AUX`, mỗi query 4–7
   negative có kiểu (Mục 5).

## 2. Tổng quan nghiên cứu

### 2.1. Nền tảng contrastive cho dense retrieval

| Công trình | Ý chính | Hệ quả cho đề tài |
|---|---|---|
| DPR / InfoNCE, MNRL | Retrieval là bài toán phân loại trên tập {positive ∪ negative}; in-batch negative miễn phí | Nền của loss P1 |
| ANCE [35] | Negative mine từ ANN toàn corpus gần phân phối thật hơn negative ngẫu nhiên | Kênh `SEMANTIC` |
| RocketQA (Qu et al., NAACL 2021) | Kiểm tay 100 query thì khoảng **70%** passage top-k không có nhãn thực ra là positive hoặc rất liên quan. Hard negative không lọc nhiễu làm **giảm** chất lượng; lọc bằng cross-encoder thì tăng | Corpus luật hẹp còn dễ dính false negative hơn. `Protected(q)` và review là bắt buộc, không phải tùy chọn |
| NV-Retriever (Moreira et al., 2024) | Lọc negative dựa trên điểm positive. Naive top-k có tỷ lệ false negative 38,8% (NQ) và 47% (StackExchange). TopK-PercPos (bỏ candidate có điểm ≥ 95% điểm positive) cho kết quả tốt nhất, ít false negative hơn khoảng 50–57% | Dùng để **xếp hàng review**, không để xác lập nhãn (C.6.2 mục 6) |
| Le et al., SoICT 2024 (arXiv:2507.14619) | Semi-hard negative cho luật tiếng Việt giảm thiên lệch và giúp reranking | Nên bỏ vài hạng đầu khi mine `SEMANTIC` |
| GradCache [38] | Batch hiệu dụng lớn với VRAM cố định | Đã có trong kế hoạch P1 |

### 2.2. Loss khi có nhiều positive

Wang et al. (KDD’26, arXiv:2602.12727) so sánh các loss nhiều positive trong cùng một
khung:

| Loss | Mẫu số có positive khác? | Nhận xét của bài |
|---|---|---|
| Rand1LH (sample một positive) | Không | Baseline đơn giản nhưng bền |
| JointLH (trung bình log-softmax trên toàn tập) | **Có** | Ép các positive chia đều xác suất, nhạy với positive yếu/nhiễu |
| SumMargLH (log tổng xác suất positive) | Có | Chịu nhiễu tốt nhưng gần như chỉ học positive mạnh nhất |
| LSEPair (pairwise log-sum-exp) | Không có mẫu số | Bền nhất tổng thể, nhưng gradient lớn ở positive điểm thấp |

Loss của proposal là **trung bình Rand1LH trên mọi `p∈P_q`**. Nó tránh được nhược điểm
chính của JointLH vì các positive không cạnh tranh nhau. Tuy vậy mỗi positive vẫn có
trọng số `1/|P_q|`, nên với query liên văn bản, unit định nghĩa hoặc hướng dẫn cũng
kéo query mạnh như quy tắc trực tiếp. Đề tài không đổi loss (đổi loss là đổi Mục 2.8)
mà theo dõi hiện tượng này bằng chẩn đoán ở Mục 4.1.

### 2.3. Contrastive trong miền pháp luật

| Công trình | Nhiệm vụ | Cơ chế | Bài học cho đề tài |
|---|---|---|---|
| Louis et al., EACL 2023 (“Finding the Law”) | Truy xuất điều luật (BSARD) | Dense retriever + GNN trên cây cấu trúc văn bản, train contrastive; batch dựng subgraph L-hop | Vị trí trong cấu trúc giúp phân biệt điều luật. Đề tài đưa cấu trúc vào bằng header `[STRUCTURE]` và structural negative, không thêm GNN (giữ “chỉ đổi encoder”) |
| SAILER (Li et al., SIGIR 2023) | Truy xuất án lệ | Pre-train bất đối xứng theo cấu trúc Fact/Reasoning/Decision | Cấu trúc văn bản là tín hiệu mạnh. Không áp dụng trực tiếp vì đề tài là văn bản quy phạm, không phải án |
| CaseGNN++ / LEXA (2024) | Truy xuất án lệ | Graph contrastive + augmentation; hard negative từ BM25 | Khi thiếu nhãn, augmentation theo graph là một hướng; ghi thành hướng phát triển |
| THUIR @ COLIEE 2023 | Án lệ | Đưa tri thức cấu trúc vào PLM | Cùng kết luận về vai trò cấu trúc |
| LegalDuet (2024) | Dự đoán phán quyết | Contrastive hai góc nhìn + hard negative từ retriever | Ví dụ hard negative có kiểm soát trong luật |

### 2.4. Contrastive và thời gian

| Công trình | Cách mô hình hóa thời gian | Khác với đề tài |
|---|---|---|
| TsContriever | Supervised temporal contrastive: tài liệu đúng thời điểm là positive, lệch thời điểm là negative | Thời gian là **timestamp của tài liệu** (tin tức) |
| TempRetriever (WSDM’26, arXiv:2502.21024) | Kết hợp embedding ngày của query và tài liệu vào DPR; +6,63% Top-1 trên ArchivalQA | Cần mã hóa ngày riêng; đề tài không đổi kiến trúc |
| TPOUR (ICML’26, arXiv:2606.17664) | Preference optimization cho thời gian, không cần nhãn timestamp; có baseline “Temporal Contrastive” | Unsupervised; đề tài có interval đã xác minh, nhãn tốt hơn |
| Temporal Matryoshka (arXiv:2601.05549) | Adapter thời gian kiểu plug-and-play | Gợi ý cho hướng phát triển |

**Khác biệt cốt lõi:** trong pháp luật, “thời gian” là **khoảng hiệu lực của một
version** và quan hệ chuyển tiếp, không phải ngày đăng bài. Hai version cùng identity
thường gần như trùng chữ. C1 đã mask version không đủ điều kiện trước khi chấm dense.
Vì vậy temporal negative chủ yếu có ích ở (i) điểm dense không mask, (ii) query
`CHANGE_HISTORY` cần cả version trước và sau, (iii) phân biệt nội dung **thật sự đã
đổi**. Kế hoạch P1 đã ghi nhận điều này (điều kiện `text_raw` phải khác nhau).

### 2.5. Truy xuất luật tiếng Việt

| Nguồn | Nội dung | Ghi chú |
|---|---|---|
| BKAI, arXiv:2412.00657 [45] | LLM sinh query theo aspect cho đoạn luật; pre-train rồi fine-tune contrastive với hard negative từ BGE-M3 | Cơ sở cho `SYNTHETIC_UNIT` và aspect đóng ở C.4.2 |
| Le et al., arXiv:2507.14619 | Bi-encoder + cross-encoder, semi-hard negative; top 3 SoICT 2024 | Mục 2.1 |
| FPT.AI @ VLSP 2025 DRiLL | Hybrid sparse+dense, thêm tiêu đề Điều vào chunk, rerank bằng cross-encoder | Cùng hướng với header cấu trúc của C1 |
| `AITeamVN/Vietnamese_Embedding` | Fine-tune BGE-M3 trên khoảng 300k triplet tiếng Việt; model card báo Acc@1 0,7274 / MRR@10 0,8181 so với BGE-M3 0,5682 / 0,6822 trên Zalo Legal 2021 (khai báo không train trên tập này) | **Số tự báo, chưa kiểm lại.** Hợp làm baseline chẩn đoán (Mục 3) |
| `bqbbao6/vietnamese-legal-embedding` | Fine-tune `multilingual-e5-base`, NDCG@10 0,876 trên Zalo | Khác backbone, chỉ để tham khảo |

Kết luận cho đề tài: fine-tune BGE-M3 trên dữ liệu luật tiếng Việt tăng mạnh điểm ở
benchmark kiểu Zalo. Nhưng các benchmark đó **không có thời gian và không có
multi-positive**. Phần đóng góp riêng của P1 phải đo bằng benchmark của đề tài
(Correct-Version, Complete-Evidence, pairwise temporal không mask), không đo bằng Zalo.

## 3. Các hướng áp dụng vào dự án

| Mã | Hướng | Module liên quan | Trong hợp đồng? | Giá trị | Chi phí | Đề xuất |
|---|---|---|---|---|---|---|
| A | **P1: fine-tune dense BGE-M3** bằng positive-averaged InfoNCE + 4 nhóm negative | `indexing/dense.py`, `retrieval/c1_pipeline.py`, `training/*` mới | Có (RQ2/H2) | Cao | Cao (nhãn) | **Làm** — theo kế hoạch P1 và Mục 5 |
| B | Baseline chẩn đoán: thay encoder C1 bằng checkpoint tiếng Việt có sẵn (`AITeamVN/Vietnamese_Embedding`) | Model spec P1-1 | Không phải hệ thống chính; là diagnostic | Trung bình — tách “thích nghi tiếng Việt chung” khỏi “thích nghi theo thời gian/cấu trúc của đề tài” | Thấp khi P1-1 xong | **Làm** như một dòng chẩn đoán, báo riêng, không thay C1/P1 |
| C | Dùng embedding để entity-link seed ngoài (Zalo/DRILL/large-vi-legal-queries) về `provision_identity` | Bước 5.3 kế hoạch P1 | Có, nhưng chỉ làm triage | Trung bình — tăng tỷ lệ link | Thấp | **Làm**, với điều kiện điểm chỉ xếp hàng review; link cuối dựa trên số hiệu + Điều/Khoản + so khớp text |
| D | Contrastive cho verifier: fine-tune NLI/support classifier với premise sai version / sibling chứa ngoại lệ làm hard negative | `generation/verifier.py` (mDeBERTa, ngưỡng chưa hiệu chỉnh) | **Không** — đổi G2/H3 | Cao cho H3 | Trung bình | Hướng phát triển. Có thể chuẩn bị sẵn cặp dữ liệu vì dùng chung nguồn với Mục 5 |
| E | Fine-tune reranker bằng listwise contrastive | `retrieval/reranker.py` | Không — proposal giữ reranker cố định | Cao | Cao | Hướng phát triển |
| F | Encoder dùng graph (GNN trên cây cấu trúc hoặc graph contrastive) | `graph/`, `indexing/` | Không — đổi kiến trúc | Chưa rõ với corpus nhỏ | Cao | Hướng phát triển |
| G | Temporal adapter/fusion (kiểu TempRetriever/Matryoshka) | Encoder + query compiler | Không | Thấp khi C1 đã mask trước khi chấm | Cao | Không làm |

Hướng D đáng ghi chú: mọi temporal/structural negative đã có `verification_basis` ở Mục 5
đều chuyển thành cặp `(claim, premise sai version) → NOT_SUPPORTED` cho verifier mà không
tốn thêm công gán nhãn. Nên giữ schema đủ để tái dùng (trường `text_diff` ở Mục 5.7),
nhưng không huấn luyện verifier trong phạm vi đề tài.

## 4. Bổ sung cho kế hoạch P1

Các điểm dưới đây chỉ thêm chẩn đoán hoặc quy tắc dữ liệu. Không đổi loss, kiến trúc hay
benchmark.

### 4.1. Chẩn đoán lệch role (từ Mục 2.2)

- Đo Recall@10 dense đơn kênh **theo role** cho base và P1 trên dev.
- Ngưỡng cảnh báo đề xuất: Recall@10 của `DIRECT_RULE` giảm quá 2 điểm so với base trong
  khi tổng thể tăng. Gặp trường hợp này thì xem lại quota strata (giảm query liên văn
  bản trong train) trước khi nghĩ tới đổi loss. Đổi loss phải sửa Mục 2.8.

### 4.2. Kiểm tra lối tắt chuỗi ngày

Bổ sung cho rủi ro “ngày trong câu hỏi” mà kế hoạch P1 đã nêu:

- **Date-swap probe:** với query dev có ngày, đổi ngày sang mốc thuộc version khác và giữ
  nguyên chữ. Đo `s(q', v_đúng_mới) − s(q', v_cũ)`. Nếu model chỉ học khớp ngày theo kiểu
  bề mặt, hiệu số đổi dấu ngay cả với version có `text_raw` giống nhau. Nếu học nội
  dung thì hiệu số chỉ đổi ở cặp version mà nội dung khác nhau.
- **Header-ablation probe:** mã hóa unit bỏ `[VALID_FROM]/[VALID_TO]` rồi đo lại pairwise
  temporal không mask. Phần cải thiện biến mất khi bỏ header là phần học từ chuỗi ngày.
- Cả hai chỉ là chẩn đoán, báo cùng H2. Không dùng để chọn cấu hình.

### 4.3. Quy tắc mine `SEMANTIC` cụ thể

1. Candidate: hợp top-50 BM25 và top-50 BGE-M3 gốc, đã mask eligibility như C1.
2. Bỏ `range_min` hạng đầu của từng kênh (lưới dev {0, 3, 5}).
3. Đánh dấu `REVIEW_PRIORITY=HIGH` cho candidate có `s(q,d) ≥ 0,95 · min_{p∈P_q} s(q,p)`
   (TopK-PercPos). Nhóm này **không bị tự loại** mà phải qua reviewer, vì đây là vùng
   false negative dày đặc nhất.
4. Candidate dưới ngưỡng vẫn cần rule hoặc reviewer ghi lý do phủ định (C.6.2 mục 5).

### 4.4. Temporal negative chỉ lấy từ thay đổi có nội dung

Tách temporal candidate thành ba mức theo diff `text_raw` giữa version positive và
candidate:

| Mức | Điều kiện | Dùng làm |
|---|---|---|
| `T0_IDENTICAL` | Text giống hệt, chỉ khác header | **Không** làm negative; đưa vào `Protected(q)` |
| `T1_MINOR` | Chỉ khác cách viết, số hiệu dẫn chiếu, dấu câu | Không làm negative; chỉ dùng để chẩn đoán |
| `T2_SUBSTANTIVE` | Khác điều kiện, mức, thời hạn, chủ thể hoặc phạm vi | `TEMPORAL` negative nếu qua `SafeNeg` |

Phân loại T1/T2 bằng diff token + quy tắc (số, đơn vị thời gian, tỷ lệ phần trăm, chủ
thể), sau đó reviewer xác nhận T2. LLM chỉ được gợi ý, không gán nhãn.

## 5. Đề xuất bộ dữ liệu train

### 5.1. Nguyên tắc

- Nhãn chỉ đến từ corpus và graph `VERIFIED` của snapshot `expand/2026-09-04`. Dataset
  ngoài chỉ đóng góp **cách đặt câu hỏi** và tín hiệu `IDENTITY_AUX`.
- Mọi bản ghi theo schema C.7.1 và thêm vài trường mở rộng (Mục 5.7).
- Quy mô dưới đây là **mục tiêu lập kế hoạch**. Số thật phải đo sau P1-2 (split) và P1-3
  (query).

### 5.2. Xương sống: các cặp thế hệ văn bản

Corpus đã lưu cả thế hệ cũ và mới (proposal Mục 3.3). Đây là nguồn temporal, transition
và change-history negative có thật:

| Cặp | Văn bản cũ → mới | Ngày cần kiểm khi bind | Loại query sinh nhiều nhất |
|---|---|---|---|
| G1 | BLLĐ 2012 → BLLĐ 2019 (+ NĐ 145/2020) | Hiệu lực BLLĐ 2019: 01/01/2021 | `POINT_IN_TIME` về giao kết, tạm hoãn, chấm dứt HĐLĐ; `CHANGE_HISTORY` |
| G2 | Luật Việc làm 2013 → Luật Việc làm 2025 (74/2025/QH15) | Hiệu lực 01/01/2026; chuyển tiếp k4 Đ55 | `CASE_APPLICATION` có ngày chấm dứt/nộp hồ sơ; transition |
| G3 | NĐ 28/2015 + NĐ 61/2020 + TT 28/2015, TT 15/2023 → NĐ 374/2025 | Theo Action đã xác minh trong graph | `INTER_DOCUMENT` (luật → nghị định → thông tư), `DETAIL_GUIDANCE` |
| G4 | Luật BHXH 2014 → Luật BHXH 2024 | Theo Action đã xác minh (dự kiến 01/07/2025) | `POINT_IN_TIME`, bảo lưu/chốt quá trình đóng |
| G5 | NĐ 115/2015 → NĐ 158/2025 | Theo Action đã xác minh | `INTER_DOCUMENT`, `DETAIL_GUIDANCE` |

Ngày hiệu lực ghi ở đây chỉ để lập kế hoạch. Nhãn phải lấy từ interval/Action `VERIFIED`
trong graph, không lấy từ bảng này. Ngày của G4/G5 chưa được kiểm lại trong tài liệu
này.

### 5.3. Ma trận phân bổ query (train)

Mục tiêu khoảng 1.000 query `VERIFIED_UNIT` cho train, phân bổ theo cụm × intent. Dev và
test gold tách riêng (Mục 5.8).

| Intent \ Cụm | HĐLĐ | BHTN | BHXH | Tổng | Nguồn chủ yếu |
|---|---:|---:|---:|---:|---|
| `POINT_IN_TIME` | 120 | 100 | 80 | 300 | Template + seed DRILL/Zalo đã link + gán ngày |
| `STRUCTURAL_SCOPE` | 100 | 60 | 60 | 220 | Template theo Khoản/Điểm + human |
| `CASE_APPLICATION` | 60 | 80 | 40 | 180 | Human (tình huống) |
| `INTER_DOCUMENT` | 40 | 70 | 50 | 160 | Template từ path `VERIFIED` (G3, G5) |
| `CHANGE_HISTORY` | 50 | 50 | 40 | 140 | Template từ Action |
| **Tổng** | 370 | 360 | 270 | **1.000** | |

`SYNTHETIC_UNIT` (8–15k) giữ cùng tỷ lệ intent nhưng tăng `POINT_IN_TIME` và
`STRUCTURAL_SCOPE`, vì hai loại này dễ qua quality gate C.4.3. `CASE_APPLICATION`
synthetic giới hạn ≤ 15% vì case facts dễ bị bịa.

### 5.4. Template query theo intent

Template điền từ thuộc tính đã xác minh. Mỗi template có 3–5 biến thể diễn đạt; tỷ lệ
query có ngày viết trong text phải bám tỷ lệ đo trên seed DRILL/Zalo đã link (kế hoạch P1
Mục 2.5). Ví dụ minh họa, chưa phải nhãn:

| Intent | Template | Ví dụ điền |
|---|---|---|
| `POINT_IN_TIME` | `{thời điểm}, {chủ thể} có {quyền/nghĩa vụ} {hành vi} không?` | “Năm 2020, người lao động có được đơn phương chấm dứt HĐLĐ không cần báo trước khi bị ngược đãi không?” (`legal_as_of` = 2020-06-30) |
| `STRUCTURAL_SCOPE` | `Trường hợp nào {chủ thể} không được {hành vi}?` | “Trường hợp nào người sử dụng lao động không được thực hiện quyền đơn phương chấm dứt HĐLĐ?” |
| `CASE_APPLICATION` | `{facts}. {câu hỏi}` | “Tôi nghỉ việc ngày 10/12/2025, nộp hồ sơ BHTN ngày 20/12/2025 nhưng đến tháng 1/2026 chưa có quyết định hưởng. Áp dụng quy định nào?” |
| `INTER_DOCUMENT` | `{quy định luật} được hướng dẫn chi tiết ở đâu về {khía cạnh}?` | “Hồ sơ đề nghị hưởng trợ cấp thất nghiệp theo Luật Việc làm 2013 gồm giấy tờ gì?” → luật + nghị định + thông tư |
| `CHANGE_HISTORY` | `{khía cạnh} thay đổi thế nào từ {mốc 1} đến {mốc 2}?` | “Điều kiện hưởng trợ cấp thất nghiệp thay đổi gì từ 2025 sang 2026?” |

Câu hỏi không có ngày (“Người lao động … có được …?”) vẫn có `legal_as_of` trong metadata.
Query compiler điền ngày mặc định; text query giữ tự nhiên để không tạo lối tắt chuỗi
ngày.

### 5.5. Synthetic query (train-only)

- Generator: Qwen3-8B-AWQ đã pin. Input là **evidence packet** gồm `retrieval_text` của
  positive set, role, interval và một aspect trong 6 aspect đóng (C.4.2). Prompt cấm thêm
  số liệu/ngày không có trong packet.
- Mỗi packet sinh 3 câu ở ba phong cách: người lao động hỏi tự nhiên, cán bộ nhân sự
  hỏi, câu hỏi kiểu tra cứu. Dùng phong cách của seed DRILL làm few-shot (chỉ lấy seed
  train).
- Quality gate C.4.3, cộng hai kiểm tra tự động trước khi đến reviewer:
  1. Mọi số, ngày, số hiệu trong query phải xuất hiện trong packet (regex).
  2. Query không chứa nguyên văn hơn 12 token liên tiếp của positive, để tránh model học
     copy-match.
- Reviewer duyệt mẫu ngẫu nhiên 10% mỗi lô. Lô có tỷ lệ lỗi > 10% thì bỏ cả lô và sửa
  prompt.
- Ghi `accept_rate` theo aspect và intent; aspect nào accept < 30% thì giảm quota thay vì
  nới gate.

### 5.6. Seed ngoài và `IDENTITY_AUX`

| Nguồn | Lọc | Số dự kiến sau link | Stratum |
|---|---|---:|---|
| DRILL/WeDev-VLSP train | `relevant_laws` thuộc danh mục ba cụm | 200–500 | Seed cho `VERIFIED_UNIT` (gán lại ngày + duyệt) |
| Zalo legal 2021 train | Positive thuộc BLLĐ/Luật Việc làm/Luật BHXH | 300–800 | Seed + `IDENTITY_AUX` |
| `phamson02/large-vi-legal-queries` | Domain “Lao động - Tiền lương”, “Bảo hiểm, Lao động - Tiền lương”, rồi lọc passage theo số hiệu | 5.000–10.000 | `IDENTITY_AUX` |
| ALQAC 2022–2025 | Luật lao động/BHXH trong từng năm | Vài chục | Seed nội bộ |

Lưu ý: positive của seed ngoài thường là **văn bản cũ** (BLLĐ 2012, Luật Việc làm 2013,
Luật BHXH 2014). Khi link về snapshot, positive phải là version của thế hệ cũ, và
`IDENTITY_AUX` không bao giờ có temporal negative.

**Tỷ lệ trộn trong batch** (điểm khởi đầu, chọn trên dev): `VERIFIED_UNIT` 40%,
`SYNTHETIC_UNIT` 40%, `IDENTITY_AUX` 20%. Lấy mẫu `VERIFIED_UNIT` lặp 2–3 lần mỗi epoch.

### 5.7. Negative mỗi query và mở rộng schema

Quota khởi đầu (số explicit negative, chọn lại trên dev; ablation giữ tổng không đổi theo
Mục 4.6 của proposal):

| Intent | SEMANTIC | STRUCTURAL | RELATIONAL | TEMPORAL (`T2`) | Tổng |
|---|---:|---:|---:|---:|---:|
| `POINT_IN_TIME` | 2 | 1 | 1 | 2 | 6 |
| `STRUCTURAL_SCOPE` | 2 | 3 | 1 | 0–1 | 6–7 |
| `CASE_APPLICATION` | 2 | 2 | 1 | 1 | 6 |
| `INTER_DOCUMENT` | 2 | 1 | 3 | 0–1 | 6–7 |
| `CHANGE_HISTORY` | 2 | 1 | 1 | 2 (version ngoài khoảng) | 6 |
| `IDENTITY_AUX` | 3 | 1 | 0 | 0 | 4 |

Khi không đủ negative của một kênh, bù bằng kênh `SEMANTIC` đã qua gate và ghi
`quota_backfill` để báo cáo.

Trường mở rộng đề xuất thêm vào `negatives[*]` (không đổi trường bắt buộc C.7.1):

```json
{
  "unit_id": "pv-lvl2013-d49-k1",
  "negative_type": "TEMPORAL",
  "secondary_types": ["SEMANTIC"],
  "verification_basis": "SAME_IDENTITY_AND_ELIGIBLE_FALSE",
  "temporal_diff_level": "T2_SUBSTANTIVE",
  "text_diff": {"changed_spans": [[120, 168]], "diff_kinds": ["DURATION", "CONDITION"]},
  "mining": {"channel_rank": 2, "teacher_score": 0.81, "review_priority": "HIGH"},
  "review": {"reviewer": "r1", "decision": "VERIFIED_NEGATIVE", "reason_code": "WRONG_VERSION_SUBSTANTIVE"}
}
```

`teacher_score` chỉ được lưu để audit, không dùng làm căn cứ. Locator và ID trong ví dụ
là minh họa.

### 5.8. Dev/test gold và ngân sách gán nhãn

| Tập | Quy mô đề xuất | Nguồn | Ghi chú |
|---|---:|---|---|
| Dev gold | 250–350 query | Human + seed DRILL đã link, chỉ từ dev family | Dùng chọn `τ`, quota, LoRA/full, epoch |
| Test gold (niêm phong) | 400–600 query | Human, double-annotate cho temporal/liên văn bản | Niêm phong trước khi sinh query/mine |
| Train `VERIFIED_UNIT` | khoảng 1.000 | Mục 5.3 | |

Ước lượng công (để lập kế hoạch, cần đo lại trên 30 query đầu tiên): positive set đầy đủ
mất khoảng 8–12 phút/query; review 6 negative mất khoảng 4–6 phút/query; query
temporal/liên văn bản trong test phải gán đôi. Như vậy 1.000 query train tốn khoảng
200–300 giờ người. Nếu vượt khả năng nhóm, giảm `VERIFIED_UNIT` xuống 500 và tăng phần
template có nhãn tự động (STRUCTURAL/TEMPORAL theo quy tắc) trước khi giảm dev/test.

### 5.9. Bố cục artifact

```text
data/processed/training/expand/2026-09-04/
  split_manifest.json
  query_records.jsonl
  positive_sets.jsonl
  hard_negative_pool.jsonl        # mọi candidate + reason_code
  training_examples.jsonl         # chỉ VERIFIED_NEGATIVE
  synthetic/raw_generations.jsonl # bất biến, kèm prompt/decoding
  external_seeds/<source>/linked.jsonl
  dataset_report.json             # thống kê ở Mục 5.10
  training_manifest.json
```

Toàn bộ thư mục này là output generated, không commit (theo `.gitignore` hiện tại).

### 5.10. Kiểm tra chất lượng của chính dataset

Trước khi khóa checksum, `dataset_report.json` phải có:

- Số query theo stratum × intent × cụm; số positive/query; phân bố role.
- Số negative theo kênh, tỷ lệ `quota_backfill`, tỷ lệ `T0/T1/T2` của temporal candidate.
- Tỷ lệ false negative ước lượng: reviewer xem lại 100 negative ngẫu nhiên đã promote.
  **Ngưỡng chặn: > 5%** thì không khóa dataset.
- Tỷ lệ query có ngày trong text so với seed thật (lệch > 10 điểm phần trăm là cảnh báo).
- Gần-trùng xuyên split = 0. Overlap family = 0.
- Recall@100 của BGE-M3 gốc trên positive train, chỉ dùng làm triage: query có positive
  ngoài top-100 được đưa vào review, không tự đổi nhãn.

## 6. Lộ trình đề xuất

Tính từ tuần 0 = tuần bắt đầu sau khi bước 6 QA hết `BLOCKED`. Mỗi bước dùng cổng nghiệm
thu của kế hoạch P1 Mục 7.

| Tuần | Việc | Bằng chứng |
|---|---|---|
| 0–1 | P1-1 model spec; chạy baseline B (`Vietnamese_Embedding`) trên C1 để kiểm đường đổi encoder | Index chỉ khác model spec |
| 1–2 | P1-2 split; đo family, attrition liên văn bản | `split_manifest` |
| 2–4 | Dev/test gold (Mục 5.8); niêm phong test | Số liệu C1 + baseline B trên dev |
| 3–5 | Link seed ngoài (Mục 5.6); template (Mục 5.4) | Tỷ lệ link; `query_records` template |
| 4–6 | Positive/protected; mine 4 kênh; review | `hard_negative_pool`, báo cáo FN rate |
| 5–7 | Synthetic theo lô (Mục 5.5) | `accept_rate`, raw generations |
| 7 | Khóa `training_examples` | `dataset_report.json` đạt Mục 5.10 |
| 7–9 | Train trên Kaggle: lưới dev, rồi 3 seed cho cấu hình chọn + ablation 7–11 | `training_manifest` |
| 9–10 | Đánh giá dev + chẩn đoán Mục 4.1–4.2; mở test một lần | Báo cáo H2 |

## 7. Câu hỏi cần chốt với GVHD

1. In-batch negative: phương án (a) giữ đúng proposal hay (b) `BATCH_SAFE` (kế hoạch P1
   Mục P1-6). Quyết định này ảnh hưởng trực tiếp quota explicit negative ở Mục 5.7: với
   (a), quota nên tăng lên khoảng 8–10.
2. Có chấp nhận baseline chẩn đoán B (checkpoint ngoài) trong báo cáo không? B không phải
   hệ thống chính nên không vi phạm Mục 4.2, nhưng cần ghi rõ.
3. Ngân sách gán nhãn thực tế: chọn 1.000 hay 500 query `VERIFIED_UNIT`.
4. Có muốn lưu sẵn cặp dữ liệu cho hướng D (verifier) để làm sau đề tài không?

## Tài liệu tham khảo

Ngoài các tài liệu [35]–[38], [45]–[47] của proposal và phần tham khảo của kế hoạch P1:

- Y. Qu et al., “RocketQA: An Optimized Training Approach to Dense Passage Retrieval for
  Open-Domain Question Answering,” NAACL 2021. <https://arxiv.org/abs/2010.08191>
- G. Moreira et al., “NV-Retriever: Improving text embedding models with effective
  hard-negative mining,” arXiv:2407.15831. <https://arxiv.org/html/2407.15831v2>
- B. Wang, M. Tang, H. Zhang, J. Guo, K. Bi, “Training Dense Retrievers with Multiple
  Positive Passages,” KDD 2026. <https://arxiv.org/abs/2602.12727>
- A. Louis, G. van Dijck, G. Spanakis, “Finding the Law: Enhancing Statutory Article
  Retrieval via Graph Neural Networks,” EACL 2023. <https://arxiv.org/abs/2301.12847>
- H. Li et al., “SAILER: Structure-aware Pre-trained Language Model for Legal Case
  Retrieval,” SIGIR 2023. <https://arxiv.org/abs/2304.11370>
- THUIR @ COLIEE 2023. <https://arxiv.org/abs/2305.06812>
- CaseGNN++ / LEXA: graph contrastive learning cho truy xuất án lệ.
  <https://arxiv.org/abs/2405.11791>
- LegalDuet: dual-view contrastive learning cho dự đoán phán quyết.
  <https://arxiv.org/abs/2401.15371>
- TempRetriever: Fusion-based Temporal Dense Passage Retrieval, WSDM 2026.
  <https://arxiv.org/abs/2502.21024>
- Temporal Preference Optimization for Unsupervised Retrieval (TPOUR), ICML 2026.
  <https://arxiv.org/abs/2606.17664>
- Efficient Temporal-aware Matryoshka Adaptation. <https://arxiv.org/abs/2601.05549>
- Improving Vietnamese Legal Document Retrieval using Synthetic Data (BKAI).
  <https://arxiv.org/abs/2412.00657>
- V.-H. Le et al., “Optimizing Legal Document Retrieval in Vietnamese with Semi-Hard
  Negative Mining,” arXiv:2507.14619. <https://arxiv.org/abs/2507.14619>
- FPT.AI @ VLSP 2025 DRiLL. <https://preview.aclanthology.org/anlp-naacl/2025.vlsp-1.20.pdf>
- `AITeamVN/Vietnamese_Embedding` (model card, số tự báo).
  <https://huggingface.co/AITeamVN/Vietnamese_Embedding>
- Negative Sampling Techniques in Information Retrieval: A Survey, 2026.
  <https://arxiv.org/abs/2603.18005>
- Luật Việc làm 2025 (74/2025/QH15), hiệu lực 01/01/2026 (tra cứu thứ cấp, cần đối chiếu
  bản chính thức trong corpus).
  <https://thuvienphapluat.vn/van-ban/lao-dong-tien-luong/Luat-Viec-lam-2025-so-74-2025-QH15-530912.aspx>
