# Thiết kế vòng đời gate và trạng thái pipeline offline `expand`

## Mục tiêu

Khép kín vòng đời mọi gate, trạng thái tiến trình và cờ eligibility của pipeline offline
namespace `expand`. Mỗi trạng thái chưa hoàn tất phải có đúng một owner, điều kiện kết thúc có thể
kiểm tra bằng code và hành động tiếp theo. Dữ liệu thiếu bằng chứng vẫn fail-closed ở cấp record,
nhưng không chặn toàn snapshot khi record đã bị loại khỏi normative path, được ghi đầy đủ trong
unresolved ledger và phần corpus còn lại vượt nghiệm thu độ phủ ba domain.

Thiết kế này dựa trên hành vi code và dữ liệu snapshot hiện hành. Proposal là nguồn yêu cầu nghiên
cứu, không được dùng để hợp thức hóa một trạng thái không có đường chuyển trong code.

## Phạm vi

Trong phạm vi:

- pipeline offline từ acquisition đến logical units, graph và indexes;
- các artifact active dưới `data/interim/expand/**/2026-09-04/`;
- catalog active `data/interim/expand/catalog/2026-09-04/augmented/expanded.json`;
- manifest active `data/manifests/expand/augmented/official_sources_2026-09-04.json`;
- double-review, reconciliation, post-review application và normative snapshot seal;
- mọi field có ý nghĩa gate, tiến trình, eligibility hoặc provenance trong các output trên.

Ngoài phạm vi:

- tự điền reviewer B hoặc giả lập một reviewer độc lập;
- suy ngày hiệu lực, identity, endpoint hay source span từ `decision_basis` dạng prose;
- tạo benchmark gold hoặc đánh giá online. Benchmark là artifact riêng của `evaluation`, không phải
  thuộc tính được mở dần trên corpus offline;
- namespace `baseline`.

## Bằng chứng hiện trạng

- Test hiện hành: 586 test pass; Ruff không có lỗi.
- `final_gate.json` đang `READY_FOR_MANUAL_REVIEW`, không có hard blocker.
- Packet lineage-repair hợp lệ có 791 case; reviewer A hoàn tất 791, reviewer B chưa hoàn tất case
  nào. Đây là công việc con người còn thiếu, không phải lỗi code.
- Packet canonical cũ không còn khớp pre-review gate do gate đã bị ghi đè bởi một run mới có UUID
  và thời điểm sinh khác.
- Seal yêu cầu `offline_acceptance_questions`, nhưng CLI tạo post-review gate chưa có input này;
  integration test tự chèn field vào JSON fixture.
- Chỉ source coverage hiện đọc `review_resolution`. Các stage còn lại chưa có đường áp dụng
  resolution production, dù seal yêu cầu chứng minh quyết định đã xuất hiện trong output stage.
- Builder của manual review master không nhận resolution; fixture seal tự dựng
  `post_review_master.csv` thay vì dùng code production.
- `token_count_status=PENDING_MODEL_TOKENIZER` và `index_status=PENDING_MODEL_INDEX` được ghi trên
  mọi logical unit nhưng không có consumer hay transition.
- `normative_gold_eligible` luôn false và `normative_gold_status` luôn mang trạng thái blocked; chưa
  có owner mở gate trong codebase.

## Taxonomy trạng thái

Mọi field trạng thái phải thuộc đúng một trong bốn loại sau.

### 1. Scientific fact

Mô tả quan sát bất biến của artifact tại thời điểm sinh, ví dụ `verification_status`,
`parse_status`, `end_bound_state`. Fact không cần “mở”; một stage mới muốn thay đổi kết luận phải
sinh artifact mới có lineage mới.

Yêu cầu:

- enum hữu hạn và được validate tại trust boundary;
- có provenance giải thích nguồn của fact;
- không dùng tên `PENDING`, `BLOCKED`, `NOT_READY` hoặc `UNREVIEWED`.

### 2. Eligibility decision

Kết quả hàm tất định trên record hiện tại, ví dụ `normative_retrieval_eligible` hoặc
`normative_graph_eligible`. Eligibility được tính lại khi stage owner chạy lại; nó không phải cờ
mutable và không cần transition tại chỗ.

Yêu cầu:

- code phải chứa predicate tạo cả `true` và `false`, hoặc field phải bị xóa;
- false phải đi kèm reason code/ledger đủ để audit;
- eligibility của corpus không được dùng thay eligibility của benchmark.

### 3. Work-queue state

Mô tả việc còn phải làm, ví dụ `UNREVIEWED`, `NEEDS_SOURCE`, `REVIEW_INCOMPLETE`.

Yêu cầu:

- có owner cụ thể;
- có input cần bổ sung và command/code path tiêu thụ input đó;
- có terminal outcome hữu hạn: resolved, excluded fail-closed, hoặc invalid input;
- status report phải đưa ra số lượng và hành động tiếp theo.

### 4. Gate state

Quyết định cho phép một consumer cụ thể chạy, ví dụ normative graph materialization.

Yêu cầu:

- scope của gate phải ghi rõ consumer bị chặn;
- điều kiện mở phải là predicate chạy được, không phải mô tả prose;
- gate output bất biến sau khi trở thành input của review;
- unknown record đã bị loại khỏi consumer không được tiếp tục chặn consumer đó.

## Lifecycle chuẩn

```text
verified stage outputs
  -> immutable pre-review gate
  -> manual review master
  -> independent packets A/B
  -> review resolution
  -> stage-owned application in dependency order
  -> post-review gate + application proof
  -> post-review master + unresolved ledger
  -> locked offline acceptance question set
  -> closure assessment
  -> normative snapshot certificate READY
  -> normative graph/logical units/indexes
```

`review_resolution` là quyết định cần được áp dụng, không phải bằng chứng rằng quyết định đã được
áp dụng. Post-review gate chỉ thành công khi output của stage owner chứa kết quả có cấu trúc và
lineage khóa đúng resolution.

## Ownership áp dụng review

Một helper chung chỉ làm ba việc: đọc resolution, kiểm checksum/lineage và trả decision theo
`case_type`. Helper không sửa domain data và không diễn giải prose.

| Case type | Stage owner | Terminal outcomes |
|---|---|---|
| `ADJUDICATION_CONFLICT` | `cross_document.adjudication` | evidence verified hoặc reviewed out |
| `ADJUDICATION_SOURCE_GAP` | `cross_document.adjudication` | evidence verified hoặc reviewed out |
| `BASE_RULE_AUDIT` | stage được audit, trước hết `adjudication` | verified/rejected/needs source/conflict có provenance |
| `PROVISION_TARGET` | `cross_document.provision_targets` | exact target có cấu trúc hoặc excluded unknown |
| `RECONSTRUCTION_END_BOUND` | `temporal.reconstruct` | known bound có source hoặc excluded unknown |
| `TRANSITION_CHAIN` | `temporal.transitions` | verified chain hoặc excluded unknown |
| `TRANSITION_PROMOTION` | `temporal.promotion` | promoted hoặc reviewed out/unknown |
| `DOMAIN_TRANSITION` | `cross_document.domain_scope` | in scope, reviewed out hoặc unknown |
| `DOMAIN_SCOPE` | `cross_document.domain_scope` | một domain, out of scope hoặc unknown |
| `DOMAIN_SCOPE_END_BOUND` | `temporal.domain_boundary` | known bound hoặc reviewed unresolved |
| `BOUNDARY_END_BOUND` | `temporal.domain_boundary` | known bound hoặc reviewed unresolved |
| `DOMAIN_RELATION_SOURCE` | `cross_document.domain_relations` | source verified hoặc excluded |
| `RELATION_TEMPORAL` | `temporal.relation_intervals` | interval/action verified hoặc excluded |
| `SOURCE_COVERAGE` | `cross_document.source_coverage` | direct, fallback hoặc unresolved excluded |

Contract test phải thất bại nếu một `case_type` không có owner, có nhiều owner, hoặc có decision
không dẫn tới terminal outcome.

## Quy tắc áp dụng quyết định

### Không suy từ prose

`decision_basis` chỉ là provenance giải thích. Code không được parse trường này để lấy ngày,
document ID, provision ID, relation type hoặc source URL.

Một quyết định tích cực chỉ được áp dụng khi một trong hai điều kiện đúng:

1. input stage đã chứa duy nhất giá trị có cấu trúc mà reviewer xác nhận; hoặc
2. resolution chứa payload có schema theo `case_type`, tham chiếu đúng candidate/source đã khóa
   trong packet.

Nếu thiếu payload cần thiết, application trả lỗi actionable `STRUCTURED_PAYLOAD_REQUIRED`; không
được đổi thành `UNKNOWN` âm thầm và không được coi là đã áp dụng.

### Fail-closed terminal outcome

`KEEP_UNKNOWN`, `KEEP_UNRESOLVED`, `REVIEWED_OUT_*`, `PARSER_OR_BINDING_BUG` và các outcome thiếu
bằng chứng phải:

- giữ record khỏi normative retrieval/graph path;
- ghi `review_case_id`, decision, reason code và resolution hash vào ledger;
- không còn chặn normative snapshot nếu ledger bao phủ record và acceptance coverage đạt;
- vẫn có thể tạo work queue cho một snapshot tương lai, nhưng queue đó không phải gate của
  snapshot hiện tại.

### Thứ tự rebuild

Stage được chạy lại theo dependency hiện hữu:

```text
adjudication
  -> reconstruction + provision targets
  -> transitions
  -> promotion
  -> domain scope
  -> domain relations + domain boundary
  -> relation intervals + source coverage
  -> reconciliation gate
```

Mỗi stage chỉ nhận phần resolution do mình sở hữu và ghi resolution hash vào `inputs` của
`run.json`.

## Gate bất biến và idempotence

`final_gate.json` trở thành pre-review artifact bất biến:

- nếu output chưa tồn tại: ghi bình thường;
- nếu output tồn tại và semantic payload giống hệt, bỏ qua ghi và trả artifact hiện có;
- nếu output tồn tại nhưng semantic payload khác, dừng và yêu cầu output path mới;
- UUID và timestamp không tham gia semantic identity;
- builder packet khóa semantic gate hash và byte hash của artifact bất biến.

`post_review_gate.json` luôn là file riêng. Không có `--force` để ghi đè gate đã dùng cho review.

## Normative snapshot và benchmark gold

Hai lifecycle không được trộn:

- Normative snapshot certificate xác nhận lineage, review application, fail-closed exclusions và
  acceptance coverage. Trạng thái terminal là `READY`.
- Benchmark gold là artifact độc lập do package `evaluation` tạo sau này từ corpus đã chứng nhận và
  protocol split đã khóa.

Vì benchmark stage chưa tồn tại, pipeline offline xóa `normative_gold_eligible` khỏi record,
metadata index và graph; đồng thời xóa `normative_gold_status=BLOCKED_*` khỏi run manifest.
Không thay bằng một cờ pending khác. Khi benchmark adjudication được triển khai, nó tạo một bảng
label riêng join bằng stable ID, không sửa corpus snapshot.

## Token và index state

Logical unit chỉ chứa nội dung, provenance, temporal metadata và eligibility thực sự được tính tại
stage đó. Xóa:

- `token_count=None`;
- `token_count_status=PENDING_MODEL_TOKENIZER`;
- `index_status=PENDING_MODEL_INDEX`.

Tokenization và index completion thuộc manifest của metadata/sparse/dense index. Consumer xác minh
checksum manifest thay vì chờ logical unit được mutate.

## Acceptance questions và closure assessment

Post-review reconciliation gate nhận thêm `--offline-acceptance-questions`:

- file phải nằm trong project root;
- checksum được khóa trong gate input;
- file không rỗng, question ID duy nhất và mỗi domain có ít nhất một case;
- schema tối thiểu chứa `question_id`, `domain`, `question`, `expected_evidence_ids` và
  `legal_as_of` hoặc `legal_interval`.

Closure assessment vẫn là attestation của Trần Phúc Toàn, nhưng có JSON schema được validate bằng
code. Nó phải chứng minh:

- đủ ba domain;
- mọi case nghiệm thu pass và source-grounded;
- mọi deferred record xuất hiện trong unresolved ledger;
- mọi ledger item có impact scope và `normative_path_excluded=true`;
- question-set hash khớp post-review gate.

## Status audit

Thêm CLI đọc-only `labor-law-audit-offline-state` cho namespace `expand`. Output gồm:

- trạng thái hiện tại của từng lifecycle stage;
- owner và artifact đang chờ;
- count theo reason code;
- `blocking_scope`: record, normative snapshot, graph, index hoặc benchmark;
- command/action tiếp theo;
- phát hiện field trạng thái không thuộc taxonomy hoặc không có owner.

CLI trả exit code khác 0 chỉ cho lỗi integrity hoặc gate chặn consumer được yêu cầu. Work queue đã
được ledger hóa không làm audit thất bại.

Với dữ liệu hiện tại, output phải thể hiện tối thiểu:

- pre-review gate: ready;
- reviewer A: 791/791;
- reviewer B: 0/791, `WAITING_FOR_REVIEWER_B`;
- normative certificate: chưa thể seal vì independent review chưa hoàn tất;
- benchmark: không thuộc gate offline hiện hành.

## Chuẩn hóa dữ liệu active

- README và mọi command active dùng catalog/manifest `augmented` 1.154 artifact.
- Manifest non-augmented 716 artifact được ghi rõ là lineage cũ, không dùng cho stage active.
- Không ghi đè reviewer A/B hoặc master CSV.
- Packet lineage-repair được coi là packet active cho tới khi có migration có checksum và audit
  record rõ ràng; không copy ngầm về canonical path.
- Sau khi reviewer B hoàn tất, reconciliation và rebuild chạy vào thư mục output mới. Pre-review
  artifact hiện tại được giữ nguyên.

## Kiểm thử

### Contract tests

- mọi status field được phân loại;
- mọi work queue/gate có owner và terminal outcome;
- mọi review `case_type`/decision có đúng một application owner;
- không còn placeholder pending trên logical units;
- offline artifacts không còn benchmark-gold flag.

### TDD cho từng owner

Mỗi application path có ít nhất:

- một test positive với structured evidence;
- một test fail-closed;
- một test từ chối quyết định thiếu structured payload;
- một test lineage/checksum mismatch.

### End-to-end

Fixture production phải chạy thật:

```text
pre gate -> master -> packets -> reconciliation -> stage rebuild
-> post gate -> post master -> closure assessment -> seal -> graph
```

Test không được sửa JSON gate trực tiếp hoặc tự dựng post-review master bằng helper test-only.

### Verification cuối

- test liên quan chạy RED rồi GREEN cho từng thay đổi;
- toàn bộ `pytest` pass;
- `ruff check .` và `ruff format --check .` pass;
- chạy CLI audit trên snapshot `expand` và đối chiếu count với artifact thật.

## Tương thích và migration

- Reader chấp nhận schema logical unit cũ trong thời gian migration nhưng writer chỉ sinh schema
  mới không có pending/gold fields.
- Metadata index builder bỏ yêu cầu `normative_gold_eligible` và tiếp tục khóa unit checksum.
- Graph materializer yêu cầu `normative_snapshot_status=READY`; không yêu cầu một gold-blocked
  sentinel.
- Dữ liệu generated được rebuild theo lineage; không sửa JSONL lớn tại chỗ.
- Không thay đổi raw artifact hoặc checksum manifest active.

## Tiêu chí hoàn tất

1. Không còn progress/gate field nào không có owner và terminal outcome.
2. Không còn test-only mutation cần thiết để seal normative snapshot.
3. Gate rerun không thể vô hiệu hóa packet review đã tồn tại.
4. Mọi resolution được stage owner áp dụng hoặc bị từ chối với lỗi cấu trúc actionable.
5. Unknown/excluded record được ledger hóa nhưng không chặn toàn snapshot.
6. Snapshot active được audit bằng một CLI read-only với next action rõ ràng.
7. Reviewer B vẫn là yêu cầu con người độc lập; code không giả lập hoặc tự điền.
