# Kế hoạch triển khai P1 — contrastive fine-tuning dense retriever

Ngày 23/10/2026. **Tài liệu kế hoạch; chưa có code huấn luyện, chưa có dữ liệu train,
chưa có kết quả.** Căn cứ: Mục 1.4 (RQ2/H2), 2.8, 3.5–3.6, 4.2–4.8 và Phụ lục C của
[proposal](../proposal/Research_Proposal.md). Tài liệu này không đổi hợp đồng nghiên cứu;
nó chuyển Phụ lục C thành các bước triển khai có cổng, chỉ ra khoảng trống trong code hiện
tại và đánh giá nguồn dữ liệu train.

## 1. Kết luận ngắn

- P1 = C1 giữ nguyên, **chỉ thay trọng số dense encoder** `BAAI/bge-m3`. Reranker,
  generator, fusion, `B_pre=100`, budget và test set giữ nguyên. Mọi việc dưới đây phải
  bảo toàn ràng buộc đó.
- Khó khăn chính không nằm ở hàm loss mà ở **nhãn**: positive đầy đủ, protected set và
  negative đã xác minh. Proposal cấm dùng điểm dense/BM25/reranker/LLM làm nhãn; vì vậy
  lượng `VERIFIED_UNIT` sẽ nhỏ và phần lớn tín hiệu phải đến từ template, synthetic
  query train-only và seed thứ cấp đã entity-link.
- Sentence-Transformers không có sẵn loss multi-positive có protected mask. Cần một loss
  tùy biến (InfoNCE trung bình theo positive + mask) với cơ chế cache kiểu GradCache.
- Temporal negative có giá trị hạn chế ở truy vấn point-in-time vì C1 đã **mask version
  không đủ điều kiện trước khi chấm điểm dense** (`retrieval/c1_pipeline.py`, lời gọi
  `self.dense.retrieve(..., eligible_row_ids=...)`). Cần đặt kỳ vọng đúng cho ablation
  `P1-no-temporal-neg`. Pairwise temporal discrimination đã là metric chính của H2
  (proposal Mục 4.5); việc còn thiếu là **định nghĩa đo khi không mask** (P1-7), vì đo sau
  mask thì chỉ số này tầm thường.
- Fusion C1 dùng RRF theo hạng, nên thang điểm cosine đổi sau fine-tune không làm lệch
  trọng số kênh — phù hợp điều kiện “chỉ đổi encoder”.
- Phần cứng local (RTX 4060 8 GB) không đủ full fine-tune BGE-M3 (~568M tham số) với
  batch lớn; huấn luyện chạy trên Kaggle như dense index hiện tại, local chỉ để test
  pipeline dữ liệu và smoke loss trên model nhỏ.

## 2. Nền tảng kiến thức cần nắm

### 2.1. Bi-encoder và hàm mục tiêu contrastive

Bi-encoder mã hóa query `q` và unit `d` độc lập thành vector `E(q)`, `E(d)` (BGE-M3 dense:
vector CLS 1024 chiều, chuẩn hóa L2), điểm `s(q,d)=cos(E(q),E(d))`. Vì unit được mã hóa
offline, chỉ cần dựng lại index khi đổi trọng số — đúng điều kiện “chỉ đổi dense retriever”.

InfoNCE coi retrieval là bài toán phân loại: trong tập ứng viên gồm positive và các negative,
softmax trên `s/τ` phải đặt xác suất lớn cho positive. Ba yếu tố quyết định chất lượng:

| Yếu tố | Ý nghĩa | Hệ quả thực hành |
|---|---|---|
| Nhiệt độ `τ` | `τ` nhỏ phạt mạnh negative gần positive | FlagEmbedding 1.4.2 mặc định `temperature=0.02`; MNRL `scale=20` tương ứng `τ=0.05`; chọn trong {0.02, 0.05} trên dev |
| Số negative | Mẫu số càng nhiều negative, ước lượng càng sát | In-batch negatives + cache để batch hiệu dụng lớn |
| Độ khó negative | Negative ngẫu nhiên quá dễ, gradient gần 0 | Hard negative mining (ANCE [35]) |

Proposal dùng **positive-averaged InfoNCE**: với mỗi positive `p∈P_q`, mẫu số chỉ gồm
chính `p` và `N_q`; các positive khác không cạnh tranh nhau. Đây là khác biệt quan trọng
so với `MultipleNegativesRankingLoss` (MNRL) chuẩn, nơi mọi tài liệu khác trong batch đều
bị coi là negative.

### 2.2. In-batch negatives và vấn đề trong pháp luật

MNRL lấy positive của query khác trong batch làm negative miễn phí. Với corpus pháp luật
hẹp (ba cụm HĐLĐ/BHTN/BHXH), hai query khác nhau rất dễ có cùng quy phạm định nghĩa,
cùng Điều hoặc version liền kề — tức là **false negative**. Có ba lớp phòng vệ, theo thứ tự
ưu tiên:

1. **Sampler**: không đặt vào cùng batch hai query có positive/protected giao nhau, cùng
   `family_id` hoặc cùng `provision_identity` (tương tự `BatchSamplers.NO_DUPLICATES`
   nhưng theo khóa pháp lý thay vì chuỗi).
2. **Mask**: phần tử còn lại chỉ vào mẫu số nếu qua kiểm tra an toàn (P1-6).
3. **Lọc theo positive (positive-aware)**: NV-Retriever loại negative có điểm teacher vượt
   một tỷ lệ của điểm positive; GISTEmbed dùng model dẫn đường để bỏ in-batch negative
   điểm cao hơn positive. Trong đề tài, cơ chế này chỉ được dùng để **đẩy candidate sang
   review/loại khỏi mẫu số**, không bao giờ để xác lập negative (Phụ lục C.6.2 mục 6).

### 2.3. Hard negative mining và false negative

ANCE cho thấy negative lấy từ ANN toàn corpus gần phân phối retrieval thật hơn negative
ngẫu nhiên [35]. Đổi lại, càng gần query thì tỷ lệ false negative càng cao [47]. Kinh
nghiệm thực nghiệm gần đây:

- Bỏ qua vài hạng đầu (`range_min`) và yêu cầu khoảng cách với positive (`absolute_margin`/
  `relative_margin` trong `sentence_transformers.util.mine_hard_negatives`) giảm false negative.
- Le và cộng sự (SoICT Hackathon 2024, arXiv:2507.14619) báo huấn luyện bằng semi-hard
  negative (không lấy sát đỉnh) giảm thiên lệch và cải thiện rõ ở bước re-ranking.
- Negative mine bằng checkpoint cố định rồi khóa checksum giúp tái lập; mine lại bằng
  checkpoint đang huấn luyện (ANCE async refresh) chỉ là ablation `P1-refresh1`.

Đề tài có lợi thế hiếm: negative **có cấu trúc** (sibling Khoản/Điểm, version cùng identity,
láng giềng graph) có thể kiểm bằng quy tắc thay vì chỉ dựa vào điểm mô hình.

### 2.4. GradCache, LoRA và quên kiến thức

- **GradCache** [38]: mã hóa không gradient theo mini-batch, tính loss trên toàn batch
  embedding, rồi lan truyền gradient lại từng mini-batch. Batch hiệu dụng lớn mà không tăng
  VRAM; không đổi nhãn hay loss. `CachedMultipleNegativesRankingLoss` là hiện thực tham khảo.
- **LoRA** [37]: chỉ học ma trận hạng thấp trên attention/FFN; ít tham số, ít quên, phù hợp
  GPU 16 GB. Full fine-tune có thể tốt hơn khi dữ liệu đủ lớn nhưng dễ overfit với vài nghìn
  query. Proposal để cả hai làm cấu hình ứng viên, chọn trên dev.
- **Quên kiến thức chung**: fine-tune trên miền hẹp có thể làm hỏng truy vấn ngoài phân phối
  (tình huống diễn đạt tự nhiên, câu hỏi từ người dân). Đo bằng một tập external giữ nguyên
  (P1-7). Nội suy trọng số giữa base và checkpoint là tùy chọn, nếu dùng thì hệ số
  cũng phải chọn trên dev.

### 2.5. Đặc thù BGE-M3 cần giữ

- Dense dùng CLS + chuẩn hóa L2; không cần instruction prefix cho query.
- Chỉ tối ưu dense head (proposal Mục 2.8); không huấn luyện sparse/ColBERT head vì pipeline
  không dùng.
- Query ngắn (đặt `max_seq_length` query ~128 token). Phía unit, index C1 dùng
  `model.max_seq_length` (8192 với BGE-M3, `indexing/dense.py`) và chỉ cắt cửa sổ khi vượt,
  mỗi cửa sổ lặp lại header (`_unit_windows`). Train ở 512 token mà index ở tới 8192 là lệch
  phân phối: phải đo phân bố token của units, dùng **cùng chính sách cửa sổ** khi tạo text
  train, và có quy tắc chọn cửa sổ cho positive dài nhiều cửa sổ.
- Checkpoint phải lưu định dạng Sentence-Transformers đủ `modules.json` và `1_Pooling` (CLS).
  Thiếu thì ST rơi về mean pooling và embedding lệch với index. B0 lại mã hóa bằng
  `FlagEmbedding.BGEM3FlagModel` fp16 (`indexing/b0_dense.py`); P1 chỉ đi qua đường ST của C1.
- Unit serialize có header `[VALID_FROM]/[VALID_TO]`. Hai version cùng identity có thể gần
  như trùng text, chỉ khác header. Ép bi-encoder phân biệt chúng là dạy so sánh ngày tháng
  trong không gian vector — việc bi-encoder làm kém và dễ học lối tắt từ chuỗi ngày.
- C1 đưa nguyên câu hỏi vào dense. Query template/synthetic chứa “Tại ngày 15/01/2026” cộng
  với header ngày của unit làm lối tắt này mạnh hơn. Tỷ lệ query có ngày trong text phải bám
  phân phối câu hỏi thật (đo trên seed DRILL/Zalo đã link).

## 3. Hiện trạng repo so với yêu cầu P1

| Thành phần | Hiện trạng | Việc cần cho P1 |
|---|---|---|
| Logical units | `chunking/logical_units.py` sinh `PROVISION_VERSION`, `LEGISLATIVE_ACTION`, `RELATION_SUMMARY` có `retrieval_text`, `content_hash` | Dùng nguyên; thêm thống kê độ dài token |
| Dense index | **Hardcode** model: `_MODEL_NAME` ở `indexing/dense.py`, `indexing/b0_dense.py`; `_MODEL_REVISION` ở `indexing/b0_dense.py`, `indexing/provision.py`; chuỗi `"BAAI/bge-m3"` trong bundle của `provision.py` | Thêm model spec cho checkpoint local (đường dẫn + SHA-256 trọng số + base revision) và ghi vào manifest |
| Tái dùng embedding | `provision.py` chỉ mã hóa lại dense windows đã đổi, khóa theo `_MODEL_REVISION` | Khóa reuse phải gồm **hash trọng số**; nếu không, index P1 có thể trộn vector base và vector P1 |
| Dense retrieval | `retrieval/dense.py` kiểm manifest `DENSE_BGE_M3`, nạp model qua `_load_model` | Nhận model spec từ manifest; C1/P1 chỉ khác ở trường này |
| C1 | Có pipeline đầy đủ, eligibility trước scoring; **pin** `_DENSE_NAME`/`_DENSE_REVISION` và kiểm khớp dense manifest (`retrieval/c1_pipeline.py`) | Không đổi logic; chuyển pin sang model spec; dùng làm candidate generator khi mine |
| QA smoke | `evaluation/qa_smoke.py` dùng chung pin dense để kiểm cache | Nhận model spec; kiểm `modules.json`/`1_Pooling` của checkpoint |
| Graph | `graph/materialize.py` chỉ đưa cạnh `VERIFIED` | Nguồn cho relational negative/protected |
| Split, query, positive, negative, train | Chưa có module | Tạo mới (Mục 4) |
| Benchmark/dev gold | Chưa có gold đã duyệt; bước 6 QA còn `BLOCKED` | Là điều kiện tiên quyết để chọn cấu hình |
| Dữ liệu local | Không có `data/interim`, `data/processed`, `data/external` trong checkout này | Chạy trên máy có bundle hoặc Kaggle |
| Môi trường | `.venv` thiếu torch/sentence-transformers; GPU 8 GB | Thêm extra `training`; huấn luyện trên Kaggle |

Số liệu B0 của snapshot `expand/2026-09-04` (từ kế hoạch promotion B0): khoảng 26.575
source versions, 5.335 Điều-version, 1.065 version bị loại theo ADR không có ARTICLE chính.
P1 không dùng các đơn vị B0 mà dùng **logical units của C1** (theo `unit_type`); số đếm units
và số cửa sổ dense phải đọc từ manifest logical units/dense khi thực thi, chưa có trong
checkout này.

## 4. Kế hoạch theo giai đoạn

Mỗi giai đoạn kết thúc bằng artifact có manifest/checksum và test, giống cách các stage
offline hiện tại. Không chuyển giai đoạn khi cổng chưa đạt.

### P1-0. Điều kiện tiên quyết

- Normative snapshot/graph đã seal hoặc ghi rõ phạm vi `PARTIAL` dùng cho train.
- C1 chạy được end-to-end trên bundle thật (bước 6 hết `BLOCKED`).

Dev gold **không** thuộc P1-0: Phụ lục C.2.2 yêu cầu gán split theo family trước khi tạo
query, và dev gold phải nằm trong dev family. Dev gold được tạo ở P1-2b, sau khi khóa hàm
split.

**Cổng:** snapshot và bundle C1 đã khóa hash.

### P1-1. Model spec cho dense encoder

- Tách các pin (`_MODEL_NAME`, `_MODEL_REVISION`, `_DENSE_NAME`, `_DENSE_REVISION`) thành
  một model spec dùng chung:
  `{"name", "base_revision", "checkpoint": null | {"path", "weights_sha256", "training_manifest_sha256"}}`.
- `labor-law-build-dense-index` và bản provision nhận `--model-spec`; manifest index ghi spec.
- `retrieval/dense.py` và `retrieval/c1_pipeline.py` từ chối khi spec trong manifest khác
  model được nạp; `evaluation/qa_smoke.py` kiểm cache theo spec.
- Khóa tái dùng embedding trong `indexing/provision.py` theo `weights_sha256`, không chỉ
  theo revision.
- Checkpoint lưu định dạng Sentence-Transformers đủ `modules.json`, `1_Pooling` (CLS); nạp
  thử và so embedding với base trên vài unit cố định khi checkpoint chưa train (phải trùng).
- Test: C1 index và P1 index trên cùng units chỉ khác trường model spec và file embedding;
  rebuild với spec mới không tái dùng vector cũ.

### P1-2. Family split (`training/split.py`, CLI mới)

- Gom `PROVISION_VERSION` cùng `provision_identity` + Action trực tiếp thành `family_id`
  (Phụ lục C.2.2). Gán split ổn định bằng hash `family_id` + seed, cân bằng theo domain.
- Đo trước khi khóa: số family, kích thước thành phần liên thông qua cạnh evidence path,
  tỷ lệ query liên văn bản bị loại do khác split. Quy phạm định nghĩa dùng chung là điểm nghẽn;
  ghi quyết định gom/gán trước khi niêm phong.
- Hàm gán chỉ phụ thuộc `family_id`, seed và quy tắc gom; không đọc nhãn hay query.
- Output: `split_manifest.json` + checksum. Test: không family nào ở hai split.

### P1-2b. Dev và test gold cho retrieval

- Gán nhãn query, thời gian, positive sets theo family đã khóa; dev chỉ từ dev family, test
  chỉ từ test family. Niêm phong test trước mọi bước sinh query hoặc mine negative.
- Không có dev thì không chọn được `τ`, quota negative, LoRA/full, epoch.

**Cổng:** số liệu C1 trên dev (Recall@10/50, macro-F2, Correct-Version@1, pairwise temporal
không mask) đã lưu làm mốc.

### P1-3. Query records (`training/queries.py`)

Bốn nguồn theo Phụ lục C.4.2, ưu tiên theo chi phí/độ tin cậy:

1. **Template** từ thuộc tính đã xác minh (chủ thể, hành vi, locator, `legal_as_of`, Action).
   Rẻ, nhãn chắc, nhưng đơn điệu — dùng để phủ `POINT_IN_TIME` và `CHANGE_HISTORY`.
2. **Seed thứ cấp đã entity-link** (Mục 5): chuẩn hóa câu hỏi, link về unit chính thức,
   gán lại thời gian. Seed không link được chỉ dùng phân tích coverage.
3. **Synthetic train-only** theo sáu aspect đóng của Phụ lục C.4.2, chỉ từ evidence packet
   đã chọn trước. Generator: Qwen3-8B-AWQ đã pin trong dự án (tránh phụ thuộc API ngoài);
   lưu raw generation bất biến, prompt, decoding config. Qua đủ 8 điều kiện C.4.3.
4. **Human**: chủ yếu cho dev/test; train chỉ nhận phần dư sau khi benchmark đủ cỡ.

Lọc gần-trùng xuyên split bằng chuẩn hóa text + MinHash n-gram + cosine BGE-M3 gốc; ngưỡng
chọn trên dev.

### P1-4. Positive và protected sets (`training/positives.py`)

- Positive bắt đầu từ source span, gán role, thêm endpoint cho path liên văn bản, lưu
  alternative sets riêng (C.5.1). `P_q` là hợp các set.
- `Protected(q)`: ancestor/descendant chứa scope, định nghĩa/điều kiện/chuyển tiếp trên path,
  unit cùng source span, và **mọi unit chưa đủ bằng chứng để kết luận negative** (C.5.2).
- Query không có positive → benchmark abstention, không vào InfoNCE.

### P1-5. Mining bốn nhóm negative (`training/negatives.py`)

| Kênh | Nguồn candidate | Kiểm tra trước khi promote |
|---|---|---|
| `SEMANTIC` | Top-k BM25 và BGE-M3 gốc (đã mask eligibility như C1) | Bỏ `range_min` hạng đầu; margin so với positive; không trong protected; lý do phủ định có rule/reviewer |
| `STRUCTURAL` | Sibling Khoản/Điểm, cùng Điều, cùng ancestor | Sibling chứa ngoại lệ/điều kiện cần trả lời → chuyển protected |
| `RELATIONAL` | Láng giềng 1–2 hop trên graph `VERIFIED` | Thêm vào bất kỳ set nào mà hoàn thành path → không phải negative |
| `TEMPORAL` | Version cùng identity / gần mốc Action | `Eligible=FALSE` cho mọi issue; `UNKNOWN`/`CONFLICT` loại; **`text_raw` phải khác** version positive |

- Mọi candidate vào `hard_negative_pool.jsonl` với `reason_code`; chỉ `VERIFIED_NEGATIVE`
  vào `training_examples`. Điểm teacher (dense/BM25/reranker) chỉ dùng xếp hàng review.
- Ước lượng tải review: thống kê số candidate cần người xem theo kênh. Quy tắc cấu trúc và
  thời gian có thể tự động hóa phần lớn; `SEMANTIC` là kênh tốn review nhất — nên đặt
  quota nhỏ hơn hoặc chỉ dùng candidate qua margin rõ ràng.
- Khóa checksum pool trước huấn luyện.

### P1-6. Huấn luyện (`training/contrastive.py`, extra `training` trong `pyproject.toml`)

**Lựa chọn framework.** FlagEmbedding (đã pin 1.4.2) có script fine-tune BGE-M3 nhưng
`AbsDataset` chỉ lấy ngẫu nhiên **một** positive mỗi query mỗi bước
(`random.choice` trên `pos`) và không có protected mask. Đề xuất dùng
Sentence-Transformers với loss tùy biến, sao chép cơ chế cache của
`CachedMultipleNegativesRankingLoss`.

Lõi loss (minh họa, chưa phải code đã kiểm thử):

```python
def masked_multi_positive_infonce(q, d, pos_mask, neg_mask, tau):
    """q: [B,H], d: [N,H] đã chuẩn hóa L2; pos_mask, neg_mask: [B,N] bool."""
    logits = q @ d.T / tau
    neg_lse = torch.logsumexp(logits.masked_fill(~neg_mask, float("-inf")), dim=1, keepdim=True)
    per_pos = -(logits - torch.logaddexp(logits, neg_lse))
    per_pos = per_pos.masked_fill(~pos_mask, 0.0)
    return (per_pos.sum(dim=1) / pos_mask.sum(dim=1)).mean()
```

`d` gồm positive, explicit negative của mọi query trong batch; `neg_mask[i,j]` bật khi `j`
là explicit `VERIFIED_NEGATIVE` của `i` hoặc là tài liệu của query khác và qua kiểm tra an
toàn in-batch. Unit protected và positive của chính `i` luôn tắt trong `neg_mask`.

Nếu một hàng không có positive trong batch (khi luân phiên positive), `pos_mask.sum` bằng 0
→ phải loại hàng đó trước khi chia. Hàng không có negative hợp lệ cho loss 0; cần đếm và log.

**Quyết định cần họp với GVHD: in-batch negative (chưa chốt).** Công thức `SafeNeg` ở Mục 2.8
yêu cầu `VERIFIED_NEGATIVE`, và Mục C.5.2 đưa “unit chưa đủ bằng chứng để kết luận là
negative” vào `Protected(q)`. Positive của query khác chưa từng được xác minh là negative cho
`q_i`, nên theo đúng proposal nó bị protected. Hai phương án:

| | (a) Giữ đúng proposal | (b) `BATCH_SAFE` — sửa proposal |
|---|---|---|
| Quy tắc | In-batch chỉ tính khi cặp `(q_i, d)` có trong pool `VERIFIED_NEGATIVE` | Thêm lớp xác minh bằng quy tắc: khác family, khác domain cluster hoặc khác `provision_identity`, không thuộc protected, không vượt margin trong candidate pool của `q_i` |
| Hợp đồng | Không đổi | Phải sửa Mục 2.8 (`SafeNeg`), C.5.2 (`Protected`) và C.9 bước 3; không thể chỉ ghi ADR |
| Tín hiệu | In-batch gần như không đóng góp; bù bằng nhiều explicit negative hơn (tăng tải review) | In-batch là nguồn negative chính khi explicit ít |
| Ablation | `P1-no-inbatch` gần như trùng P1; phải báo rõ, không âm thầm nới | `P1-no-inbatch` đo được đóng góp thật |
| Rủi ro | Ít negative, model học chậm, dễ overfit | False negative từ quy tắc lỏng; cần đo tỷ lệ bằng review mẫu |

Dù chọn phương án nào, quy tắc phải ghi vào training manifest và báo cáo; không dùng teacher
score làm căn cứ xác minh.

**Cấu hình khởi đầu (chọn trên dev, không cố định trước):**

| Tham số | Lưới đề xuất |
|---|---|
| Biến thể | LoRA (r ∈ {16, 32}, α=2r, query/key/value/dense) và full fine-tune |
| `τ` | {0.02, 0.05} |
| Batch hiệu dụng | 64–128 query (cache mini-batch 8–16) |
| Negative/query | 3–7 explicit, quota theo kênh chọn trên dev |
| LR | LoRA 1e-4; full 1e-5; warmup 10% |
| Epoch | 1–3, early stop theo Recall@50 dev |
| Seed | 3 seed cho mọi cấu hình có huấn luyện báo cáo (proposal Mục 4.8) |
| Trộn strata | `VERIFIED_UNIT` lấy mẫu dày hơn; `IDENTITY_AUX` giới hạn tỷ lệ để không lấn tín hiệu miền |

**Hạ tầng.** Kaggle GPU 16 GB, notebook tách khỏi `notebooks/kaggle/dense_index.ipynb`,
nhận dataset gồm `training_examples` + manifest đã khóa; output checkpoint + `training_manifest`
(base revision, git SHA, config, seed, checksum input/output, VRAM đỉnh, wall time).
Local: smoke loss trên model nhỏ và kiểm mask bằng unit test.

**Ngân sách tính toán.** Proposal Mục 4.8 yêu cầu 3 seed cho mọi cấu hình có huấn luyện:
P1 + ablation 7–11 = 6 cấu hình × 3 seed = **18 lần train**, chưa kể lưới dev (LoRA r16,
r32, full × 2 giá trị `τ` = 6 cấu hình). Mỗi đánh giá end-to-end còn cần mã hóa lại toàn bộ
logical units. Để vừa quota GPU Kaggle:

- Chọn cấu hình trên dev bằng **dense-only retrieval trên ma trận embedding trong bộ nhớ**
  (chỉ mã hóa units một lần mỗi checkpoint, không dựng bundle C1).
- Chỉ dựng index/bundle C1 đầy đủ cho cấu hình cuối và các ablation.
- Đo thời gian một epoch và một lần mã hóa corpus trên Kaggle trước khi khóa lưới; nếu
  vượt quota, thu hẹp lưới trên dev và ghi quyết định, không giảm số seed của run báo cáo.

### P1-7. Đánh giá

1. Dựng lại dense index bằng checkpoint (Kaggle), verify như quy trình B0/C1.
2. Chạy C1 và P1 trên dev cùng snapshot, budget; paired bootstrap 95% CI; McNemar cho
   Correct-Version@1.
3. Ablation 7–11 giữ nguyên tổng số negative (bù bằng negative an toàn khác).
4. Chẩn đoán bổ sung:
   - Recall dense đơn kênh trước fusion (tách tác động encoder khỏi BM25/exact).
   - **Định nghĩa pairwise temporal discrimination (metric H2, Mục 4.5 proposal)**: đo trên
     điểm dense **không mask**, tỷ lệ `s(q, version đúng) > s(q, version cùng identity sai)`.
     Đo sau mask thì chỉ số tầm thường, vì version sai đã bị loại trước khi chấm.
   - Recall theo role (`DIRECT_RULE`, `DETAIL_GUIDANCE`, …): loss trung bình theo positive
     kéo query về trọng tâm các unit khác role và có thể làm tụt hạng `DIRECT_RULE`.
   - Độ ổn định ngoài miền: NDCG@10 trên Zalo legal test (MTEB `ZacLegalTextRetrieval`) cho
     base và P1, để phát hiện quên kiến thức.
5. Chỉ mở sealed test sau khi khóa cấu hình.

## 5. Nghiên cứu nguồn dữ liệu train

### 5.1. Nguyên tắc chọn

- Corpus của dự án là nguồn positive/negative duy nhất cho nhãn chính. Dataset ngoài chỉ
  cung cấp **câu hỏi** (cách diễn đạt của người dùng) hoặc tín hiệu ngữ nghĩa `IDENTITY_AUX`.
- Positive của dataset ngoài thường là văn bản cũ (BLLĐ 2012, Luật Việc làm 2013, Luật BHXH
  2014) và không mang version → **không bao giờ tạo nhãn temporal**.
- Chỉ dùng split train của dataset ngoài; split test của chúng chỉ để đánh giá ngoài miền.
- Kiểm gần-trùng giữa câu hỏi ngoài và benchmark của đề tài trước khi khóa split.

### 5.2. Bảng đánh giá

| Nguồn | Quy mô | Giấy phép | Phần liên quan ba cụm | Vai trò đề xuất |
|---|---|---|---|---|
| Corpus + graph `expand/2026-09-04` | ~26,6k version, Actions, cạnh `VERIFIED` | Văn bản pháp luật | Toàn bộ | **Nguồn chính**: unit, positive, bốn nhóm negative, template và synthetic |
| [`phamson02/large-vi-legal-queries`](https://huggingface.co/datasets/phamson02/large-vi-legal-queries) | 507.152 cặp query–passage, 368 domain | CC-BY-4.0 | 8.010 dòng domain đúng “Lao động - Tiền lương”; 28.033 dòng có “Lao động” trong tổ hợp domain; 3.722 dòng đúng “Bảo hiểm”, 3.033 “Bảo hiểm, Lao động - Tiền lương” (14.387 có “Bảo hiểm”, trong đó 10.733 không kèm lao động, phần lớn bảo hiểm thương mại/y tế, ngoài phạm vi) | Seed và `IDENTITY_AUX` sau entity-link; mẫu aspect cho synthetic. Query là synthetic của bài [45] |
| Zalo legal 2021 ([`GreenNode/zalo-ai-legal-text-retrieval-vn`](https://huggingface.co/datasets/GreenNode/zalo-ai-legal-text-retrieval-vn); bản trong `nguyenlab/ALQAC/ZALO`) | ~61,4k đoạn; MTEB test 788 query | MIT ghi trên bản đóng gói GreenNode; không thay điều khoản gốc của Zalo AI Challenge | Lọc câu hỏi có positive thuộc BLLĐ/BHXH/Việc làm | Như ALQAC: dùng nội bộ. Train split: seed sau entity-link; test: chẩn đoán ngoài miền |
| ALQAC 2022–2025 (đã tải, gated) | 4–28 luật/năm; vài trăm câu/năm | Chưa khai báo | Lọc theo luật lao động trong từng năm | Seed nội bộ, không tái phân phối (proposal 3.5) |
| DRILL/WeDev-VLSP train (đã tải) | 2.190 query, 2.157 văn bản | Chưa khai báo | Lọc theo `relevant_laws` | Seed câu hỏi người dân thật; giá trị cao vì gần phân phối thực |
| VMTEB-ALQAC | 620 query | Theo MTEB | — | Chỉ đối chứng, không train |
| ViLegalExpert (arXiv 2025) | >172k câu hỏi tư vấn thực tế, 34 lĩnh vực | Chưa xác minh phát hành | Có khả năng có lĩnh vực lao động/bảo hiểm | **Ứng viên cần kiểm tra**: câu hỏi thực tế sát mục tiêu nhất nếu được phát hành |
| `ntphuc149/ViLegalNLI` (đã tải) | 7.660 train | Apache-2.0 | Không lọc theo lĩnh vực | Không dùng cho P1; giữ cho verifier để không trộn mục đích |
| `th1nhng0/vietnamese-legal-documents` | 518k văn bản | Theo dataset | — | Discovery/alias như hiện tại; không cần cho P1 |

Mô hình tham khảo (chỉ để đối chứng chẩn đoán, không thay BGE-M3 trong B0/C1/P1):
`bkai-foundation-models/vietnamese-bi-encoder`, `mainguyen9/vietlegal-e5` (huấn luyện trên
`large-vi-legal-queries`). Số liệu trên model card của chúng chưa được kiểm lại.

Số đếm domain lấy từ API thống kê Hugging Face (`datasets-server.huggingface.co/statistics`,
đủ 368 giá trị), so khớp sau chuẩn hóa Unicode NFC. Nhãn domain gắn ở cấp **văn bản**, và
“Lao động - Tiền lương” gồm cả quy định lương công chức, không chỉ HĐLĐ; phải lọc lại ở cấp
passage sau entity-link.

### 5.3. Quy trình đưa dataset ngoài vào

1. Tải theo revision pin, ghi vào `data/manifests/` như các snapshot hiện có.
2. Lọc miền: theo `domain` (large-vi-legal-queries) làm lọc thô, rồi theo số hiệu văn bản
   của positive (mọi nguồn) khớp danh mục ba cụm.
3. Entity-link positive về `provision_identity` trong snapshot: số hiệu văn bản + Điều/Khoản,
   kiểm text tương đồng với version tương ứng. Link thất bại → chỉ dùng phân tích coverage.
4. Gán stratum: link được nhưng không xác định version → `IDENTITY_AUX`; người gán nhãn
   bổ sung thời gian/tình tiết và xác minh positive → `VERIFIED_UNIT`.
5. Gán split theo family của positive đã link; seed gốc thuộc test của dataset ngoài không
   vào train (C.2.2 mục 5).

### 5.4. Ước lượng quy mô (để lập kế hoạch, không phải cam kết)

Proposal không đặt trước quy mô; con số dưới đây chỉ để ước lượng công và GPU, phải thay
bằng số đo sau P1-2/P1-3.

| Stratum | Ước lượng | Ràng buộc chính |
|---|---|---|
| `VERIFIED_UNIT` | vài trăm đến ~2k query | Công review positive/negative |
| `SYNTHETIC_UNIT` | 5k–20k query | Quality gate C.4.3 và thời gian sinh trên GPU |
| `IDENTITY_AUX` | 5k–15k cặp sau lọc miền và link | Tỷ lệ link thành công |

## 6. Rủi ro và quyết định cần chốt

| Rủi ro / quyết định | Ảnh hưởng | Đề xuất |
|---|---|---|
| Dev gold chưa có | Không chọn được cấu hình hợp lệ | Khóa hàm split rồi gán nhãn dev ngay (P1-2b) |
| Định nghĩa in-batch `SafeNeg` quá chặt | Mất nguồn negative chính | Họp GVHD chọn (a) hoặc (b) ở P1-6; (b) là sửa proposal |
| Ngân sách GPU (18 run báo cáo + lưới dev) | Vượt quota Kaggle | Chọn trên dev bằng dense-only trong bộ nhớ; đo thời gian trước khi khóa lưới |
| Lệch độ dài/cửa sổ train và index | Embedding train khác embedding index | Dùng chung `_unit_windows`; đo phân bố token |
| Tái dùng vector base khi rebuild | Index P1 trộn hai model | Khóa reuse theo `weights_sha256` (P1-1) |
| Checkpoint thiếu `1_Pooling` | Mean pooling thay CLS, lệch index | Kiểm định dạng ST khi lưu và trong preflight |
| Ngày trong câu hỏi | Học khớp chuỗi ngày | Bám tỷ lệ query có ngày của câu hỏi thật |
| Temporal negative bị mask trong C1 | H2 không phản ánh temporal | Báo chỉ số pairwise không mask; không hứa cải thiện Correct-Version@1 |
| Version cùng text khác header | Dạy lối tắt chuỗi ngày | Chỉ dùng temporal negative khi `text_raw` khác |
| Shared definition nối nhiều family | Mất query liên văn bản khi split | Đo trước, ghi quyết định gom family |
| Dữ liệu ngoài là version cũ | Nhãn temporal sai | Chỉ `IDENTITY_AUX`, không temporal |
| Giấy phép ALQAC/DRILL chưa rõ | Không phát hành dataset dẫn xuất | Dùng nội bộ, phát hành chỉ ID + script |
| Synthetic query lệch phân phối | Tốt trên train, kém trên câu hỏi thật | Ablation `P1-no-synthetic`; đánh giá riêng trên seed DRILL/Zalo đã link |
| Quên kiến thức chung | Giảm recall với diễn đạt tự nhiên | Theo dõi Zalo test; ưu tiên LoRA nếu full FT giảm mạnh |
| VRAM local 8 GB | Không train được local | Kaggle; local chỉ smoke |
| Model name hardcode | P1 không dựng được index | P1-1 trước mọi huấn luyện |

## 7. Thứ tự đề xuất và cổng nghiệm thu

| Thứ tự | Việc | Bằng chứng để đi tiếp |
|---|---|---|
| 1 | P1-0 | Snapshot và bundle C1 đã khóa hash |
| 2 | P1-1 model spec | Test: C1/P1 index chỉ khác model spec; không tái dùng vector cũ |
| 3 | P1-2 split | `split_manifest` không overlap; báo attrition |
| 4 | P1-2b dev/test gold | Số liệu C1 trên dev; test niêm phong |
| 5 | Tải/lọc/link dataset ngoài (Mục 5.3) | Manifest snapshot; tỷ lệ link; kiểm near-duplicate |
| 6 | P1-3, P1-4 | `query_records`, `positive_sets` qua quality gate |
| 7 | P1-5 | `hard_negative_pool` có reason code; `training_examples` khóa checksum |
| 8 | Quyết định in-batch với GVHD + P1-6 | Biên bản quyết định; unit test loss/mask; smoke train local; ước lượng GPU; run Kaggle có `training_manifest` |
| 9 | P1-7 | C1→P1 trên dev, ablation 7–11, rồi sealed test một lần |

## Nguồn tham khảo bổ sung

Ngoài [5], [35]–[38], [45]–[47] của proposal:

- G. Moreira et al., “NV-Retriever: Improving text embedding models with effective
  hard-negative mining,” arXiv:2407.15831. <https://arxiv.org/abs/2407.15831>
- Sentence-Transformers, losses (`GISTEmbedLoss`, `CachedMultipleNegativesRankingLoss`) và
  `util.mine_hard_negatives`. <https://sbert.net/docs/package_reference/sentence_transformer/losses.html>,
  <https://sbert.net/docs/package_reference/util/hard_negatives.html>
- V.-H. Le, D.-V. Nguyen, K. V. Nguyen, and N. L.-T. Nguyen, “Optimizing Legal Document
  Retrieval in Vietnamese with Semi-Hard Negative Mining,” arXiv:2507.14619, 2025.
  <https://arxiv.org/abs/2507.14619>
- FlagEmbedding v1.4.2, `FlagEmbedding/abc/finetune/embedder/AbsArguments.py`
  (`temperature=0.02`, `train_group_size=8`) và `AbsDataset.py` (một positive ngẫu nhiên mỗi
  query). <https://github.com/FlagOpen/FlagEmbedding/tree/v1.4.2>
- ViLegalExpert: benchmark Vietnamese legal retrieval/QA từ tư vấn thực tế. **Chưa kiểm
  chứng**: chỉ đọc được abstract, chưa rõ trạng thái phát hành dữ liệu.
