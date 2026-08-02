# MÔ TẢ Ý TƯỞNG VÀ NỘI DUNG TRIỂN KHAI

## TIỂU LUẬN CHUYÊN NGÀNH

# NGHIÊN CỨU VÀ XÂY DỰNG HỆ THỐNG HỎI ĐÁP PHÁP LUẬT LAO ĐỘNG VIỆT NAM DỰA TRÊN RAG NHẬN BIẾT CẤU TRÚC, LIÊN VĂN BẢN VÀ HIỆU LỰC THỜI GIAN

> Sinh viên thực hiện 1: TRẦN PHÚC TOÀN — MSSV: 23110344  
> Sinh viên thực hiện 2: PHAN ĐÌNH SÁNG — MSSV: 23110303  
> Giảng viên hướng dẫn: ThS. Đoàn Minh Trí

## 1. Ý tưởng cốt lõi

Xây dựng hệ thống hỏi–đáp pháp luật lao động Việt Nam dựa trên một corpus pháp luật được:

- phân rã theo cấu trúc Văn bản–Phần–Chương–Mục–Điều–Khoản–Điểm;
- tách định danh quy phạm khỏi từng phiên bản nội dung;
- gắn khoảng hiệu lực và điều kiện chuyển tiếp;
- liên kết bằng các quan hệ sửa đổi, bổ sung, thay thế, bãi bỏ, dẫn chiếu, quy định chi tiết và hướng dẫn;
- truy vết từ bằng chứng về văn bản và tệp nguồn chính thức.

Với câu hỏi `q`, thời điểm pháp lý `legal_as_of=t` và các dữ kiện vụ việc `case_facts=c`, hệ thống trả về:

```text
answer
evidence[]
citations[]
evidence_path[]
legal_as_of
status
```

Các trạng thái đầu ra gồm:

- `ANSWERED`;
- `INSUFFICIENT_EVIDENCE`;
- `NEED_TIME_CLARIFICATION`;
- `NEED_CASE_FACT_CLARIFICATION`.

### 1.1. Các khái niệm được sử dụng

| Khái niệm | Cách hiểu trong đề tài |
|---|---|
| **Document** | Một văn bản pháp luật được nhận diện ổn định bằng số/ký hiệu, loại văn bản, cơ quan và ngày ban hành |
| **Provision identity** | Vị trí pháp lý ổn định của một Điều/Khoản/Điểm, không phụ thuộc nội dung đã thay đổi bao nhiêu lần |
| **Provision version** | Nội dung của provision identity trong một giai đoạn hiệu lực cụ thể |
| **Effectivity interval** | Khoảng thời gian một provision version được phép áp dụng, biểu diễn theo dạng `[valid_from, valid_to)` |
| **Legislative action** | Hành vi pháp lý tạo, sửa, thay thế, bãi bỏ, tạm ngưng hoặc khôi phục một version |
| **Relation** | Quan hệ dẫn chiếu, định nghĩa, quy định chi tiết hoặc hướng dẫn giữa các quy phạm |
| **Evidence path** | Chuỗi quy phạm và quan hệ được hệ thống sử dụng để hình thành căn cứ trả lời |
| **Legal as of** | Thời điểm pháp luật cần được xác định, không mặc nhiên là ngày hệ thống đang chạy |
| **Case facts** | Các mốc và dữ kiện của tình huống như ngày giao kết, chấm dứt, nộp hồ sơ hoặc xảy ra sự kiện |

Ví dụ, “Khoản 1 Điều X” được lưu như một `provision_identity`. Nếu nội dung Khoản này bị sửa từ ngày `t2`, hệ thống tạo hai `provision_version`: phiên bản thứ nhất có hiệu lực trong `[t1,t2)` và phiên bản thứ hai có hiệu lực từ `[t2,+∞)`. Câu hỏi tại thời điểm trước `t2` và sau `t2` cùng trỏ tới một identity nhưng phải nhận hai nội dung khác nhau.

### 1.2. Bài toán hệ thống cần thực hiện

$$
F(q,t,c,D,G)\rightarrow(A,E,P,S)
$$

Trong đó:

- `q`: câu hỏi của người dùng;
- `t`: `legal_as_of` hoặc khoảng thời gian cần tra cứu;
- `c`: các `case_facts` đã xác định;
- `D`: corpus chứa nội dung và phiên bản quy phạm;
- `G`: graph cấu trúc–hiệu lực–liên văn bản;
- `A`: câu trả lời;
- `E`: tập bằng chứng đúng phiên bản;
- `P`: evidence path và provenance;
- `S`: trạng thái xử lý.

Một kết quả hợp lệ phải đạt đồng thời bốn điều kiện: đúng vấn đề pháp lý, đúng cấp Điều/Khoản/Điểm, đủ chuỗi căn cứ liên văn bản và đúng phiên bản tại thời điểm được hỏi.

## 2. Phạm vi triển khai

### 2.1. Phạm vi pháp luật

- quan hệ lao động;
- việc làm và bảo hiểm thất nghiệp;
- bảo hiểm xã hội;
- công đoàn;
- an toàn, vệ sinh lao động;
- thanh tra, xử phạt và biện pháp khắc phục hậu quả;
- người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng;
- học nghề, tập nghề và giáo dục nghề nghiệp liên quan trực tiếp đến việc làm.

Corpus cốt lõi gồm văn bản quy phạm pháp luật do cơ quan trung ương ban hành, có phạm vi áp dụng toàn quốc. Văn bản ngoài miền chỉ được đưa vào lớp bằng chứng biên khi cần hoàn chỉnh căn cứ pháp lý.

Giai đoạn đánh giá chính: từ ngày 01/01/2013 đến `snapshot_cutoff`. Văn bản trước năm 2013 được giữ khi còn hiệu lực trong giai đoạn nghiên cứu hoặc thuộc chuỗi tiền nhiệm, sửa đổi, thay thế và chuyển tiếp.

### 2.2. Nguồn dữ liệu

| Nguồn | Nội dung sử dụng |
|---|---|
| Cơ sở dữ liệu quốc gia về pháp luật — VBPL | Toàn văn máy đọc, metadata, lịch sử và quan hệ ứng viên |
| Công báo điện tử | Bản phát hành chính thức, số Công báo, ngày đăng, PDF/DOC và provenance |
| Bộ Pháp điển điện tử | Cấu trúc chủ đề–đề mục, ghi chú nguồn và snapshot quy phạm hiện hành để đối chiếu |
| DRILL, VLQA, ALQAC | Câu hỏi seed, baseline retrieval và external evaluation sau khi ánh xạ định danh |
| ViLegalNLI | Dữ liệu phụ trợ cho semantic verifier sau khi làm sạch và chia lại tập |

## 3. Sản phẩm nghiên cứu

1. Corpus pháp luật lao động có cấu trúc và phiên bản hóa.
2. Version graph chứa quan hệ cấu trúc, hiệu lực và liên văn bản.
3. Pipeline truy xuất hybrid nhận biết cấu trúc–quan hệ–thời gian.
4. Bi-encoder retriever được fine-tune cho pháp luật lao động tiếng Việt.
5. Benchmark temporal/inter-document legal QA có gold retrieval units theo version/Action/relation.
6. Mô-đun sinh câu trả lời có canonical citation, verification và abstention.
7. Prototype hỏi–đáp và bộ kết quả thực nghiệm B0–C1–P1.

## 4. Kiến trúc hệ thống

```mermaid
flowchart LR
    Q["Question"] --> QC["Query compiler"]
    QC --> QP["QueryPlan: legal_as_of XOR legal_interval + case_facts"]
    D["Frozen versioned corpus"] --> EF["Typed temporal eligibility"]
    G["Verified typed graph: version/Action/relation"] --> EF
    QP --> EF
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
    GE --> RR["Cross-encoder reranker"]
    RR --> ES["Evidence-set selector"]
    ES --> NL["Normative lane: eligible versions"]
    ES --> PL["Provenance/history lane: Action/relation/history versions"]
    Q --> B0["B0: flat retrieval + RRF"]
    D --> B0
    B0 --> BR["Fixed reranker + top-k"]
    NL --> EP["EvidencePacketInternal"]
    PL --> EP
    BR --> EP
    EP --> GC["System-specific GeneratorContext"]
    GC --> GEN["Claim-bound generator"]
    GEN --> VER["Citation and semantic verifier"]
    EP --> VER
    VER --> OUT["Answer + citations + path + status"]
```

Đây là kiến trúc đích; repository hiện tại mới là skeleton nghiên cứu, chưa có các mô-đun runtime trong sơ đồ. Hệ thống gồm hai pha:

- **Offline:** thu thập dữ liệu, chuẩn hóa, dựng phiên bản, tạo graph, lập chỉ mục và fine-tune retriever.
- **Online:** phân tích câu hỏi, lọc phiên bản, truy xuất, mở rộng graph, rerank, chọn bằng chứng, sinh và kiểm chứng câu trả lời.

### 4.1. Trách nhiệm của từng mô-đun

| Mô-đun | Đầu vào | Xử lý chính | Đầu ra |
|---|---|---|---|
| Corpus builder | Artifact từ ba nguồn chính thức | Parse cấu trúc, chuẩn hóa metadata, đối soát | Documents và provision identities |
| Version builder | Quy phạm và legislative actions | Tạo/chấm dứt version, dựng interval | Provision versions và temporal conditions |
| Graph builder | Cấu trúc, actions và relations | Resolve endpoint, kiểm chứng source span | Verified typed graph |
| Query compiler | Câu hỏi người dùng | Trích thời gian, dữ kiện, intent và tham chiếu tường minh | `QueryPlan` |
| Eligibility evaluator | Query plan và version intervals | Lọc theo thời gian và điều kiện chuyển tiếp | Tập version đủ điều kiện |
| Hybrid retriever | Query và tập version đủ điều kiện | Exact matching, BM25, dense retrieval và RRF | Seed candidates |
| Graph expander | Seeds, intent và graph | Duyệt cạnh có kiểu trong hop/node budget | Candidates mở rộng và paths |
| Reranker | Query–candidate pairs | Chấm relevance bằng cross-encoder | Ranked candidates |
| Evidence selector | Candidates, scores và evidence roles | Chọn tập bằng chứng đủ vai trò trong token budget | `EvidencePacket` |
| Generator | Query plan và EvidencePacket | Lập claim và tổng hợp câu trả lời | Claims gắn evidence IDs |
| Verifier | Claims, evidence và metadata | Kiểm tra citation, số/ngày, support và eligibility | Câu trả lời hợp lệ hoặc abstention |

## 5. Mô hình dữ liệu triển khai

| Đối tượng | Nội dung chính |
|---|---|
| `corpus_snapshot` | Mốc khóa dữ liệu, phiên bản schema và trạng thái snapshot |
| `source_artifact` | URL, thời điểm tải, loại tệp, checksum và vị trí lưu |
| `document` | Số/ký hiệu, loại, cơ quan, ngày ban hành, công bố và tiêu đề |
| `provision_identity` | Vị trí ổn định của Phần/Chương/Mục/Điều/Khoản/Điểm |
| `provision_version` | Nội dung của một quy phạm tại một phiên bản xác định |
| `effectivity_interval` | Khoảng hiệu lực `[valid_from, valid_to)` và trạng thái từng biên |
| `temporal_condition` | Điều kiện chuyển tiếp, hồi tố hoặc phụ thuộc sự kiện |
| `legislative_action` | `ADD`, `AMEND`, `REPLACE`, `REPEAL`, `SUSPEND`, `RESUME`, `CORRECT` |
| `relation` | `REFERENCES`, `DETAILS`, `GUIDES`, `DEFINES`, `CONSOLIDATES` |
| `source_assertion` | Giá trị do từng nguồn cung cấp trước khi hợp nhất |
| `adjudication` | Quyết định xử lý xung đột kèm căn cứ và người kiểm tra |
| `retrieval_unit` | Đơn vị được lập chỉ mục và liên kết về đúng version/Action/relation |
| `benchmark_item` | Câu hỏi, thời điểm, dữ kiện, đáp án và loại câu hỏi |
| `benchmark_evidence` | Gold retrieval unit (version/Action/relation), evidence path và alternative evidence set |
| `training_example` | Query, positive units, typed negatives và nguồn tạo |

Các đối tượng được liên kết theo chuỗi:

```text
source_artifact
    └── document
          └── provision_identity
                ├── provision_version
                │      └── effectivity_interval
                ├── legislative_action
                └── relation
```

`document` và `provision_identity` cung cấp định danh ổn định; `provision_version` và `effectivity_interval` cung cấp trạng thái tại từng thời điểm; `source_artifact`, locator và checksum cung cấp khả năng truy vết về nguồn.

## 6. Quy trình xây dựng corpus

### 6.1. Thu thập và đóng băng dữ liệu

1. Chốt `snapshot_cutoff`.
2. Tải artifact từ VBPL, Công báo và Bộ Pháp điển.
3. Lưu URL, HTTP metadata, thời điểm tải, kích thước và SHA-256.
4. Tách dữ liệu thành `raw`, `normalized` và `derived`.
5. Không ghi đè artifact khi nguồn thay đổi.

### 6.2. Chuẩn hóa và giải quyết định danh

1. Chuẩn hóa số/ký hiệu, tên văn bản, cơ quan và các trường ngày.
2. Giữ đồng thời giá trị raw và normalized.
3. Ánh xạ ID của VBPL, Công báo, Pháp điển và dataset ngoài thành `external_alias`.
4. Ghép document identity bằng số/ký hiệu, cơ quan, ngày và nội dung; không dùng tiêu đề làm khóa duy nhất.

### 6.3. Phân tích cấu trúc

1. Trích cây Phần–Chương–Mục–Tiểu mục–Điều–Khoản–Điểm.
2. Giữ Điều có hậu tố, đoạn không đánh số, bảng, biểu mẫu và phụ lục.
3. Dùng HTML/DOC làm nguồn máy đọc và đối chiếu PDF Công báo.
4. Tạo `provision_identity` và source locator cho từng node.

### 6.4. Dựng phiên bản và hiệu lực

1. Trích candidate legislative actions từ metadata và toàn văn.
2. Xác định quy phạm phát biểu hành vi, target và affected span.
3. Kiểm chứng action bằng source span và tệp chính thức.
4. Tạo hoặc chấm dứt `provision_version` theo action đã kiểm chứng.
5. Gắn `effectivity_interval` và `temporal_condition`.
6. Giữ `UNKNOWN` hoặc `CONFLICT` khi chưa đủ căn cứ; không tự suy thành open-ended.

### 6.5. Dựng graph

Graph gồm:

- cạnh cấu trúc cha–con;
- predecessor/successor giữa các phiên bản;
- legislative actions tạo hoặc chấm dứt phiên bản;
- dẫn chiếu, định nghĩa, quy định chi tiết và hướng dẫn;
- provenance từ version về artifact và source span.

Chỉ edge `VERIFIED` được sử dụng trong benchmark gold và evidence path chính thức.

## 7. Quy trình truy xuất trực tuyến

### 7.1. Query compiler

Đầu vào:

```text
question
legal_as_of | legal_interval
case_facts[]
```

Đầu ra:

```text
intent
explicit_document_refs[]
explicit_provision_refs[]
legal_concepts[]
required_evidence_roles[]
unresolved_fields[]
```

Các intent chính:

- `LEGAL_STATE`;
- `CHANGE_HISTORY`;
- `INTERDOCUMENT_APPLICATION`;
- `APPLICABILITY_WITH_FACTS`.

### 7.2. Temporal eligibility

Một version chỉ được đưa vào luồng bằng chứng quy phạm khi:

$$
Eligible(v,t,c)=Verified(v)\land Active(v,t)\land TransitionSatisfied(v,t,c)
$$

`TransitionSatisfied` dùng logic ba trị `TRUE/FALSE/UNKNOWN`. Trường hợp `UNKNOWN` dẫn tới yêu cầu bổ sung thời gian, dữ kiện hoặc abstention.

Temporal filter được thực hiện trước BM25 và dense scoring.

### 7.3. Hybrid seed retrieval

Ba kênh truy xuất:

1. exact-reference/alias matching;
2. BM25 trên nội dung raw và structural header;
3. dense retrieval bằng BGE-M3.

Kết quả được hợp nhất bằng weighted Reciprocal Rank Fusion:

$$
S_{RRF}(u)=\sum_{r\in R}\frac{w_r}{60+rank_r(u)}
$$

Trọng số khởi tạo: `exact:dense:BM25 = 3:2:1`; giá trị cuối được chọn trên dev set.

### 7.4. Typed graph expansion

1. Khởi tạo từ top seeds và explicit references.
2. Chọn loại cạnh theo intent.
3. Chỉ duyệt edge đã kiểm chứng.
4. Kiểm tra lại eligibility tại mỗi endpoint.
5. Mặc định một hop; chỉ dùng hop thứ hai khi còn thiếu evidence role bắt buộc.
6. Giới hạn số seed, node và token.
7. Lưu đầy đủ evidence path và lý do mở rộng.

### 7.5. Reranking và evidence-set selection

- Reranker cố định: `BAAI/bge-reranker-v2-m3`.
- Candidate được gán các vai trò: `DIRECT_RULE`, `DEFINITION_SCOPE`, `CONDITION_EXCEPTION`, `TRANSITION`, `DETAIL_GUIDANCE`, `PROCEDURE_SANCTION`.
- Evidence selector tối ưu relevance, coverage vai trò, path support và độ dư thừa.
- Kết quả cuối là `EvidencePacket`, không phải danh sách top-k rời rạc.

`DIRECT_RULE` là quy phạm trả lời trực tiếp vấn đề. Các role còn lại bổ sung phạm vi, định nghĩa, điều kiện, ngoại lệ, chuyển tiếp, hướng dẫn hoặc chế tài. Role được gán từ query plan, loại quan hệ trên graph và các mẫu từ khóa đã kiểm chứng. Role do mô hình đề xuất chỉ được dùng như gợi ý; role bắt buộc phải truy ngược được về câu hỏi hoặc verified path.

Mỗi phần tử trong `EvidencePacket` gồm:

```text
evidence_id
version_id
document_and_provision_locator
text
valid_from / valid_to
temporal_condition
evidence_role
relation_path
source_url
```

Nếu thiếu một role bắt buộc hoặc một endpoint trên verified path, selector trả `INSUFFICIENT_EVIDENCE` thay vì đưa kiến thức ngoài corpus vào câu trả lời.

## 8. Fine-tune retriever P1

### 8.1. Backbone và đầu vào

- Backbone: `BAAI/bge-m3`.
- Chỉ sử dụng dense CLS output, cosine similarity và L2 normalization.
- Query gồm câu hỏi, `legal_as_of` hoặc `legal_interval`, và `case_facts`.
- Passage gồm văn bản, cấu trúc, interval và nội dung quy phạm.

### 8.2. Dữ liệu huấn luyện

Ba tầng dữ liệu:

| Tầng | Nội dung |
|---|---|
| `VERIFIED_VERSION` | Query có positive version và dữ liệu thời gian đã kiểm chứng |
| `IDENTITY_AUX` | Câu hỏi DRILL/ALQAC chỉ ánh xạ chắc chắn tới provision identity |
| `SYNTHETIC_VERSION` | Query tổng hợp từ train-only version/action family |

Synthetic query được tạo theo chủ thể, quyền/nghĩa vụ, điều kiện, ngoại lệ, hậu quả, thời gian và quan hệ liên văn bản. Synthetic data chỉ thuộc train split.

### 8.3. Typed hard negatives

| Loại | Nguồn negative |
|---|---|
| `TEMPORAL_SIBLING` | Version cũ, version tương lai hoặc version sai điều kiện chuyển tiếp |
| `STRUCTURAL_SIBLING` | Khoản/Điểm lân cận nhưng khác phạm vi, chủ thể hoặc ngoại lệ |
| `SEMANTIC_SEMI_HARD` | Candidate top BM25/BGE-M3 nhưng không thuộc positive set |
| `RELATIONAL_NEAR_MISS` | Quy phạm gần trên graph nhưng không nằm trên evidence path hợp lệ |

Alternative positives, ancestor/descendant bắt buộc, definition/guidance cần thiết và node `UNKNOWN/CONFLICT` không được dùng làm negative.

Ví dụ với một query hỏi tại ngày `t`:

- positive: đúng Khoản, đúng nội dung và interval chứa `t`;
- temporal negative: cùng Khoản nhưng là version đã hết hiệu lực trước `t`;
- structural negative: Khoản liền kề có thuật ngữ tương tự nhưng điều chỉnh chủ thể khác;
- semantic negative: quy phạm cùng chủ đề được retriever gốc xếp hạng cao nhưng không hỗ trợ kết luận;
- relational near-miss: node ở gần trên graph nhưng không thuộc chuỗi căn cứ hợp lệ.

Thiết kế này tạo tín hiệu huấn luyện để retriever phân biệt những văn bản gần nghĩa nhưng khác phạm vi hoặc thời gian, thay vì chỉ phân biệt positive với các đoạn ngẫu nhiên dễ nhận biết.

### 8.4. Loss và batch

- Positive-averaged multi-positive InfoNCE.
- Mọi positive khác của cùng query được mask khỏi denominator âm.
- Static negative mining cho main run; refresh-once chỉ là diagnostic.
- Cached contrastive loss/GradCache cho logical batch lớn trên GPU giới hạn.
- Kiểm tra parity giữa cached và non-cached loss trên batch nhỏ.

### 8.5. Cấu hình pilot

| Thành phần | Giá trị khởi tạo |
|---|---|
| Query length | 128 token; tăng tối đa 256 nếu cần |
| Passage length | 384 token; tăng tối đa 512 nếu cần |
| Temperature | `0.05` |
| Learning rate | `1e-5` full fine-tune; `2e-5` LoRA |
| Warmup | `5%` |
| Epoch | Tối đa 3, early stopping trên dev |
| Precision | FP16 trên T4 |
| LoRA | `r=32`, `alpha=64`, dropout `0.05`; so sánh pilot với `r=16` và full fine-tune |

Resource gate chọn một cấu hình P1 duy nhất trước sealed test. Full fine-tune chỉ thay LoRA khi vượt qua kiểm tra VRAM/thời gian và cải thiện dev có ý nghĩa thực dụng.

## 9. Sinh và kiểm chứng câu trả lời

- Generator cố định: `Qwen3-8B-AWQ` 4-bit.
- Batch 1, context thực nghiệm tối đa 8.192 token.
- Generator chỉ nhận `EvidencePacket`.
- Đầu ra được lập thành các claim `RULE`, `APPLICATION`, `CONCLUSION`, `LIMITATION`.
- Mỗi claim phải tham chiếu `evidence_ids` và `case_fact_ids` tương ứng.
- Citation được render từ corpus; model không tự viết số hiệu hoặc locator.
- Deterministic verifier kiểm tra ID, version, interval, locator, path, số và ngày.
- Semantic verifier kiểm tra claim–evidence support.
- Chỉ thực hiện một repair pass; claim không đạt bị loại hoặc chuyển sang abstention.

## 10. Ba mức thực nghiệm chính

| Hệ thống | Cấu hình |
|---|---|
| **B0 — Flat hybrid RAG** | Exact + BM25 + BGE-M3 chưa fine-tune + RRF ở cấp Điều; không temporal filter, graph hoặc cấu trúc dưới Điều |
| **C1 — Legal-aware comparator** | Provision versions + temporal filter + structural context + typed graph expansion + evidence-set selector; BGE-M3 chưa fine-tune |
| **P1 — Full proposed method** | Giữ nguyên C1 và thay dense retriever bằng bi-encoder đã fine-tune với typed hard negatives |

Các hệ thống dùng chung:

- corpus snapshot;
- query và test set;
- fusion và candidate budget;
- cross-encoder reranker;
- generator;
- final context token budget.

So sánh chính:

- `B0 → C1`: tác động của cấu trúc, graph và temporal eligibility;
- `C1 → P1`: tác động của domain adaptation cho retriever;
- `G0 → G1 → G2`: one-shot generation, canonical citation và verification.

### 10.1. Cách đọc kết quả ba mức

`B0` vẫn truy cập cùng snapshot và toàn bộ nội dung lịch sử, nhưng không được dùng interval hoặc graph để truy xuất. Điều dài được phủ bằng các cửa sổ không nhận biết cấu trúc để tránh làm baseline yếu do cắt mất nội dung.

`C1` giữ nguyên dense retriever gốc và bổ sung biểu diễn provision version, temporal filter, structural context, graph expansion và evidence-set selector. Chênh lệch `B0→C1` được dùng để đánh giá toàn bộ gói truy xuất nhận biết pháp lý. Các ablation của C1 xác định đóng góp riêng của temporal filter, graph, cấu trúc và selector.

`P1` giữ nguyên toàn bộ C1, chỉ thay dense checkpoint bằng retriever đã fine-tune. Chênh lệch `C1→P1` được dùng để đánh giá domain adaptation và typed hard negatives. Reranker và generator không được fine-tune riêng cho P1.

Khi so sánh retrieval, hit của ba hệ thống được ánh xạ về cùng `parent_article_version_id` để tính bảng metric chính. Metric native ở cấp Khoản/Điểm và span coverage được báo riêng, bảo đảm lợi ích của C1/P1 không chỉ đến từ việc dùng đơn vị nhỏ hơn B0.

### 10.2. Ví dụ luồng xử lý rút gọn

Với câu hỏi: “Hồ sơ hưởng bảo hiểm thất nghiệp đã nộp trước ngày luật mới có hiệu lực nhưng chưa được giải quyết thì áp dụng quy định nào?”, hệ thống thực hiện:

1. Query compiler trích ngày nộp hồ sơ, `legal_as_of`, trạng thái chưa giải quyết và intent `APPLICABILITY_WITH_FACTS`.
2. Eligibility evaluator giữ các version có interval phù hợp và đánh giá điều khoản chuyển tiếp bằng `case_facts`.
3. Exact/BM25/dense retrieval lấy các quy phạm về điều kiện hưởng và xử lý hồ sơ.
4. Graph expansion bổ sung điều khoản hiệu lực, chuyển tiếp và văn bản hướng dẫn được dẫn chiếu.
5. Reranker và selector chọn tập bằng chứng gồm quy phạm trực tiếp, điều khoản chuyển tiếp và hướng dẫn cần thiết.
6. Generator tạo từng claim và chỉ chọn các evidence IDs trong packet.
7. Citation renderer tạo số hiệu, Điều/Khoản/Điểm và version từ corpus.
8. Verifier kiểm tra từng claim; nếu thiếu ngày nộp hoặc trạng thái hồ sơ, hệ thống trả `NEED_CASE_FACT_CLARIFICATION`.

## 11. Ablation

- bỏ temporal pre-filter;
- bỏ graph expansion;
- thay typed graph bằng untyped one-hop;
- bỏ structural context;
- thay evidence-set selector bằng top-k;
- chỉ dùng semantic negatives;
- bỏ temporal negatives;
- bỏ synthetic queries;
- bỏ in-batch negatives;
- static mining so với refresh-once;
- oracle evidence so với end-to-end evidence.

## 12. Benchmark và đánh giá

### 12.1. Nhóm câu hỏi

- `current-law`;
- `historical-version`;
- `transition`;
- `multi-hop`;
- `scope-confusion`;
- `insufficient-evidence`.

Mỗi benchmark item gồm câu hỏi, `legal_as_of` hoặc `legal_interval`, `case_facts`, reference answer, answerability, question type và một hoặc nhiều alternative gold evidence sets.

### 12.2. Chỉ số

| Tầng | Chỉ số |
|---|---|
| Query compiler | Intent macro-F1; date/reference/fact span F1; unsupported-field rate |
| Eligibility | Predicate accuracy; boundary-date accuracy; `UNKNOWN` precision/recall |
| Retrieval | Recall@10/50/100; MRR@10; nDCG@10; macro-F2 |
| Evidence set | Complete-Evidence Recall; alternative-set match; span coverage |
| Temporal | Correct-Version@1; Wrong-Version@k; temporal precision/recall |
| Graph | Required-Path Recall; relation/Action F1; path completeness |
| Answer | Claim correctness/recall; Unsupported Claim Rate |
| Citation | Correctness; completeness; canonical accuracy; Temporal Citation Validity |
| Abstention | Abstention F1; risk–coverage |
| Hiệu năng | P50/P95 latency; index size; peak VRAM; tokens/s; wall-time |

Test temporal/inter-document được hai thành viên gán nhãn độc lập; GVHD phân xử bất đồng. Báo cáo Cohen's kappa, ba training seeds, paired bootstrap 95% confidence interval và McNemar test cho chỉ số nhị phân.

### 12.3. Faithfulness perturbation

- xóa evidence hỗ trợ duy nhất;
- tráo sang version hết hoặc chưa có hiệu lực;
- thay đổi `legal_as_of` qua mốc sửa đổi;
- chèn tài liệu không liên quan chứa cụm từ đáp án;
- chèn quy phạm gần nghĩa nhưng sai phạm vi;
- bỏ toàn bộ context.

## 13. Các giai đoạn triển khai

| Giai đoạn | Công việc | Đầu ra |
|---|---|---|
| 1. Khóa protocol | Khóa snapshot, split, metric và quality gate | Snapshot ID, split hash, test sealed |
| 2. Resource pilot | Profile token, VRAM, throughput; kiểm tra LoRA/full-FT và Qwen AWQ | Cấu hình huấn luyện và inference được khóa |
| 3. Xây corpus | Thu thập, parse, chuẩn hóa, đối soát và dựng version graph | Corpus và graph đã kiểm chứng |
| 4. Xây benchmark | Gán nhãn query, time, facts, evidence set và path | Train/dev/test và annotation report |
| 5. Dựng B0 | Flat article retrieval và fixed reranking | Baseline report |
| 6. Dựng C1 | Eligibility, hybrid retrieval, graph và selector | Legal-aware retrieval report |
| 7. Huấn luyện P1 | Synthetic queries, typed negatives và contrastive fine-tuning | Retriever checkpoint và index P1 |
| 8. Sinh và kiểm chứng | Claim planning, canonical citation, verifier và abstention | QA prototype |
| 9. Đánh giá | Main comparison, ablation, perturbation và error analysis | Bảng kết quả và kết luận thực nghiệm |

## 14. Công nghệ dự kiến

- Python;
- Parquet và DuckDB;
- BM25;
- NumPy/FAISS;
- PyTorch;
- SentenceTransformers/FlagEmbedding;
- PEFT/LoRA và GradCache;
- Hugging Face Transformers;
- BGE-M3, BGE reranker và Qwen3-8B-AWQ;
- adjacency lists hoặc recursive SQL cho graph;
- Kaggle GPU cho embedding, fine-tuning, reranking và generation.
