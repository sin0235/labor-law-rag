# Vietnamese Labor-Law RAG

Kho mã nghiên cứu hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG. Phạm vi dữ liệu
gồm ba cụm: vòng đời hợp đồng lao động (HĐLĐ), bảo hiểm thất nghiệp (BHTN) gắn với mất việc
hoặc chấm dứt HĐLĐ, và bảo hiểm xã hội (BHXH) gắn với vòng đời HĐLĐ.

## Cấu trúc repository

```text
configs/                  # Cấu hình scope và thí nghiệm
data/raw/                 # Artifact gốc, giữ nguyên byte
data/external/            # Dataset bổ trợ, không phải nguồn pháp lý chuẩn tắc
data/manifests/           # Manifest và checksum
data/interim/             # Kết quả xử lý trung gian
data/processed/           # Corpus và retrieval units
src/labor_law_rag/        # Mã nguồn pipeline offline/online
tests/                    # Unit và integration tests
docs/proposal/            # Proposal và phạm vi nghiên cứu
```

## Cài đặt và kiểm tra

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pip install -e '.[acquisition]'
.venv/bin/python -m pip install -e '.[dense]'  # BGE-M3 embedding index/retrieval
.venv/bin/python -m pytest
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format --check .
```

PDF companion fallback của bước parse cấu trúc cần lệnh `pdftohtml` từ Poppler. Trên Fedora,
cài gói hệ thống bằng `sudo dnf install poppler-utils` trước khi chạy pipeline.

## Xây dựng catalog và thu thập raw

Catalog schema v2 có hai giai đoạn. `SEED` lấy văn bản trụ cột trong registry ổn định và các
candidate khớp domain; `EXPANDED` chỉ thêm endpoint một hop từ hàng đợi relation đã được xác
minh.

```bash
labor-law-build-catalog seed \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/interim/expand/catalog/2026-09-04/seed.json

labor-law-acquire validate \
  data/interim/expand/catalog/2026-09-04/seed.json

labor-law-acquire run \
  data/interim/expand/catalog/2026-09-04/seed.json \
  --workers 4

labor-law-build-catalog expand \
  data/interim/expand/catalog/2026-09-04/seed.json \
  data/interim/expand/relations/verified_relation_queue.json \
  data/interim/expand/catalog/2026-09-04/augmented/expanded.json
```

Tên output được khóa: `seed.json` cho SEED và `augmented/expanded.json` cho catalog active EXPANDED.
Manifest active tương ứng là
`data/manifests/expand/augmented/official_sources_2026-09-04.json`; lineage 716 artifact
không có `augmented/` chỉ là bản cũ, không dùng cho pipeline active. Mọi lần ghi đè
catalog hoặc manifest đều giữ bản cũ trong thư mục `.history/` theo SHA-256; rerun không được
xóa raw, catalog hoặc manifest cũ.
Mỗi stage của snapshot dùng đúng thư mục `data/interim/<stage>/2026-09-04/`; tên có hậu tố
`v6`, `available`, `historical` hoặc `recovered` chỉ được giữ trong archive provenance.

Hàng đợi relation cho bước `expand` phải chứa relation đã có `VERIFIED`, source span hợp lệ,
endpoint đã resolve và `required_for_domain=true`. Chỉ relation như vậy mới được đưa vào catalog
`EXPANDED`.

Queue còn phải ghi `source_catalog_sha256` đúng bằng hash của seed catalog đang dùng; queue cũ bị
từ chối để tránh trộn snapshot. Manifest chỉ có trạng thái `SUCCEEDED` khi mọi artifact hiện hành
đã có bản ghi hợp lệ và file raw còn tồn tại; chạy theo `--artifact-key` hoặc chạy thiếu artifact
giữ trạng thái `PARTIAL` cho tới khi chạy đủ catalog.

Scope v2 nằm tại
[`configs/acquisition/labor_law_scope_2026-09-04.json`](configs/acquisition/labor_law_scope_2026-09-04.json).
Bootstrap metadata/relationships được kiểm tra revision, kích thước và SHA-256 theo
`data/manifests/vietnamese_legal_documents_snapshot.json` trước khi truy vấn.

Discovery chỉ tạo ứng viên thu thập. DuckDB phân loại điều kiện phạm vi, loại văn bản và ngày ban
hành; không dùng `evaluation_start` làm ngày ban hành tối thiểu, để giữ văn bản tiền nhiệm.
Metadata có chủ đề liên quan nhưng thiếu ngày/phạm vi/loại/định danh được ghi `REVIEW_REQUIRED`,
chưa tự thêm vào catalog. Văn bản địa phương được nhận diện rõ, loại ngoài allow-list và ngày sau
cutoff có lý do loại riêng. Ngày hiệu lực trong metadata bootstrap không phải căn cứ hiệu lực pháp lý.

`selection.cluster_patterns` là nguồn regex duy nhất: title hoặc lĩnh vực phải khớp chủ đề;
nếu cấu hình `nexus_pattern`, tiêu đề phải có thêm tín hiệu liên hệ domain. Tín hiệu chủ đề
thiếu liên hệ này được giữ trong audit với `REVIEW_REQUIRED` / `TOPIC_WITHOUT_DOMAIN_NEXUS`.
Config không khai báo `nexus_pattern` giữ behavior discovery cũ. Số hiệu registry được
nhắc chính xác trong title cũng là tín hiệu discovery và được lưu riêng. Đây chưa phải quan hệ
`VERIFIED`. Registry tiếp tục bổ sung các seed bắt buộc; domain ở cấp provision vẫn phải qua gate.

Lệnh `seed` ghi thêm file cùng tên với đuôi `.discovery.json`, có hash được lưu trong catalog.
Report chứa revision/hash đầu vào, số dòng qua từng quyết định, phần giao với registry, các ID chỉ
do registry bổ sung và lý do cho từng dòng metadata. `matched_fields` phân biệt tín hiệu title,
lĩnh vực và số hiệu tham chiếu để ưu tiên review; không có tín hiệu chủ đề được ghi `NO_TOPIC_SIGNAL`,
không có nghĩa đã chứng minh văn bản ngoài domain. Không bỏ qua `REVIEW_REQUIRED` khi đánh giá độ
phủ. File report là output generated, không commit bootstrap hoặc dữ liệu sinh ra.

Khi discovery và static artifact trùng khóa, chỉ gộp nếu source, source ID, số hiệu và URL khớp;
giữ validation policy của static artifact. Xung đột định danh vẫn chặn build. Vai trò
`official_record_candidate` không khẳng định đã có fulltext hoặc đã xác minh pháp luật.

Raw được lưu tại `data/raw/<source>/<snapshot_cutoff>/` bằng tên:

```text
<source>__<document-slug>__<source-id-slug>__<sha256-12>.<ext>
```

Slug bỏ dấu theo Unicode NFKD, chuyển lowercase, thay ký tự ngoài `[a-z0-9]` bằng dấu gạch
ngang và giới hạn lần lượt 80/64 ký tự. Nội dung JSON raw được giữ nguyên byte nguồn, không
format lại. Manifest schema v3 ghi catalog hash, artifact specification hash, checksum, URL,
media type và trạng thái terminal `SUCCEEDED`, `PARTIAL` hoặc `INTERRUPTED`.

Chỉ chạy acquisition trên catalog đã được sinh và validate. Không commit raw artifact, catalog
generated lớn, index, model hoặc report sinh ra; các thư mục này được quản lý bởi `.gitignore`.

## Pipeline offline tiếp theo

Sau khi manifest của catalog hoàn tất, chạy pipeline theo thứ tự:

```text
extract source assertions
→ resolve document identity
→ parse Điều/Khoản/Điểm
→ build relation candidates
→ adjudicate source spans
→ reconstruct và promote temporal versions
→ build domain scope
→ build retrieval units và indexes
```

Sau khi hoàn tất review, tạo normative certificate rồi materialize graph của namespace
`expand`:

```bash
labor-law-materialize-graph \
  data/interim/expand \
  data/processed/graph/expand/2026-09-04 \
  2026-09-04 \
  --normative-gate data/interim/expand/normative_closure/2026-09-04/normative_gate.json
```

Lệnh này chỉ đưa record đủ `VERIFIED`, endpoint và temporal provenance vào
`graph_edges.jsonl`; candidate, `UNKNOWN`, `CONFLICT` và relation chưa đủ gate
được giữ trong `rejected_and_unresolved_ledger.jsonl`. Chạy chuẩn yêu cầu chứng nhận
`normative_gate.json` có hash và lineage khớp; input gate bị block sẽ dừng trước khi tạo
output. Chỉ dùng `--allow-partial` để tạo graph audit mang nhãn `PARTIAL`.

Để có graph trình diễn trước khi normative snapshot được chứng nhận, dùng `--demo-only`
và một thư mục output riêng:

```bash
labor-law-materialize-graph \
  data/interim/expand \
  data/processed/graph/expand/demo/2026-09-04 \
  2026-09-04 \
  --demo-only
```

Chế độ này bỏ qua riêng `normative_gate.json`; vẫn kiểm tra trạng thái stage, snapshot,
catalog, manifest và checksum. Chỉ cạnh đủ `VERIFIED`, endpoint và provenance được ghi
vào graph; candidate, `UNKNOWN`, `CONFLICT` và cạnh thiếu căn cứ nằm trong ledger. Mọi
JSONL và `run.json` đều mang `demo_only=true`; `graph_role=DEMO_ONLY`,
`normative_graph_status=NOT_CERTIFIED`, và cạnh không đủ điều kiện làm benchmark gold.
Không dùng output này như normative graph. Lệnh từ chối ghi đè thư mục đang chứa graph
normative hoặc dữ liệu chưa được đánh dấu demo.

### Review và chốt normative snapshot `expand`

`final_gate.json` là báo cáo tiền review và được giữ nguyên. Sau khi hai reviewer
hoàn tất worksheet, đối soát packet A/B:

```bash
labor-law-reconcile-review \
  data/interim/expand/manual_review/2026-09-04/manual_review_master.csv \
  data/interim/expand/double_review/2026-09-04/lineage_repair_2026-09-25/run.json \
  data/interim/expand/double_review/2026-09-04/lineage_repair_2026-09-25/reviewer_A.csv \
  data/interim/expand/double_review/2026-09-04/lineage_repair_2026-09-25/reviewer_B.csv \
  data/interim/expand/reconciliation/2026-09-04/review_resolution \
  --project-root . \
  --decisions data/interim/expand/reconciliation/2026-09-04/human_reconciliation.csv
```

Áp dụng quyết định qua input có cấu trúc tương ứng của từng stage rồi chạy lại lineage phụ thuộc.
Resolution chỉ xác nhận quyết định và provenance; nó không tự suy ngày hiệu lực hoặc endpoint từ
`decision_basis`. Tạo gate mới ở
`post_review_gate.json` bằng `labor-law-check-reconciliation` và truyền
`--review-resolution` trỏ đến `review_resolution.jsonl` cùng `--project-root .`; gate sẽ khóa
checksum resolution, xác minh artifact/span chính thức và đối chiếu từng quyết định với output
stage theo `case_type`. Mỗi case trong `review_decision_application` ghi hash run/output đã được
đối chiếu. Quyết định `KEEP_UNKNOWN` phải xuất hiện tường minh trong output; trạng thái `UNKNOWN`
cũ hoặc `REVIEWED_UNRESOLVED` cũ không được tính là đã áp dụng.

Với case `SOURCE_COVERAGE`, chạy lại stage bằng resolution đã đối soát:

```bash
labor-law-build-source-coverage \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/interim/expand/catalog/2026-09-04/augmented/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/interim/expand/source_coverage/2026-09-04 \
  --review-resolution data/interim/expand/reconciliation/2026-09-04/review_resolution/review_resolution.jsonl
```

Truyền thêm `--source-coverage-dir data/interim/expand/source_coverage/2026-09-04` cho gate hậu
review. Gate kiểm tra run manifest, checksums của report/outputs, hash source manifest, hash
resolution và việc `final_decision` khớp source support. Nếu stage chưa phản ánh quyết định, gate ghi
blocker và không thể seal.
`REVIEW_INCOMPLETE`,
`RECONCILIATION_REQUIRED` và `EXPANSION_REQUIRED` đều không thể seal; mẫu audit
báo lỗi yêu cầu review toàn bộ stratum.

Sau khi post-review gate không còn blocker ảnh hưởng normative, khóa tập câu hỏi
nghiệm thu và closure assessment kèm unresolved ledger (nếu còn `UNKNOWN` ngoài
normative path), rồi tạo chứng nhận riêng:

```bash
labor-law-seal-normative-snapshot \
  data/interim/expand/reconciliation/2026-09-04/final_gate.json \
  data/interim/expand/reconciliation/2026-09-04/review_resolution \
  data/interim/expand/reconciliation/2026-09-04/post_review_gate.json \
  data/interim/expand/manual_review/2026-09-04/post_review_master.csv \
  data/interim/expand/reconciliation/2026-09-04/closure_assessment.json \
  data/interim/expand/normative_closure/2026-09-04 \
  --project-root .
```

Chứng nhận chỉ đặt `normative_snapshot_status=READY`; benchmark gold không phải
thuộc tính của corpus offline và không được tạo bởi bước seal. Materializer chuẩn mặc định yêu cầu chứng nhận tại
`data/interim/expand/normative_closure/2026-09-04/normative_gate.json`; hash hoặc
lineage sai sẽ dừng trước khi tạo output. `--allow-partial` chỉ tạo graph audit
mang nhãn `PARTIAL`.

### Audit trạng thái offline

Lệnh chỉ đọc dưới đây là nguồn kiểm tra duy nhất cho lifecycle active `expand`:

```bash
labor-law-audit-offline-state \
  --project-root . \
  --snapshot-cutoff 2026-09-04
```

Mã thoát `0` vẫn được trả khi chỉ còn work queue đã có owner; `1` chỉ khi consumer
được yêu cầu chưa sẵn sàng và `2` khi checksum/lineage không toàn vẹn. Có thể dùng
`--consumer normative_snapshot|graph|index` để kiểm tra riêng một consumer.
Packet active hiện là `lineage_repair_2026-09-25`: reviewer A đã hoàn tất 791/791,
reviewer B còn 0/791 và là hành động con người tiếp theo. Code không tự điền hoặc
giả lập reviewer B. Audit cũng báo benchmark là lifecycle riêng của `evaluation`,
không phải blocker của offline snapshot.

Sau khi B hoàn tất, reconciliation và mọi stage rebuild phải ghi vào thư mục output
mới; không ghi đè pre-review gate, packet hoặc master CSV đã khóa. Gate hậu review phải
nhận `--offline-acceptance-questions <file.jsonl>`; bộ câu hỏi có ID duy nhất, đủ cả
ba domain và được khóa checksum trong gate.

`labor-law-reconstruct` chỉ mở provision thuộc văn bản `Hết hiệu lực một phần` khi được truyền
`--action-coverage <file.jsonl>`. Mỗi dòng `COMPLETE` phải có `snapshot_cutoff`, artifact nguồn,
`verified_action_ids`, `affected_version_ids`, `unresolved_action_candidate_ids=[]` và
`coverage_certificate_id`; thiếu chứng chỉ thì các biên còn lại vẫn là `UNKNOWN`.
Sinh chứng chỉ bằng `labor-law-build-action-coverage` sau bước provision targets; config versioned
được dùng để ghi rõ action nào bị loại khỏi coverage vì chỉ là mô tả lịch sử, không phải mệnh đề
tác động trực tiếp.

Các bước xử lý hiệu lực và quan hệ phải giữ `UNKNOWN`/`CONFLICT` ở trạng thái fail-closed. Dataset
ngoài chỉ dùng để tìm candidate, tạo seed query, baseline hoặc external evaluation; không thay
thế artifact chính thức và không tự tạo normative gold.

Offline corpus giữ lại `PROVISION_VERSION` có nội dung và provenance hợp lệ kể cả khi khoảng
thời gian chưa đóng. `normative_retrieval_eligible` được ghi riêng để C1/P1 lọc theo `legal_as_of`
hoặc `legal_interval`; B0 có thể dùng content corpus chung để không biến thiếu ngày kết thúc
thành mất toàn bộ quy định hiện hành. `UNKNOWN`/`CONFLICT` vẫn không được dùng để khẳng định
applicability hay benchmark gold.

## Kiểm tra đầu vào relation candidates

`labor-law-build-relation-candidates` yêu cầu identity được sinh từ đúng extraction run
và hash `documents.jsonl` đang sử dụng. Assertion phải có ID duy nhất, artifact và locator;
artifact đầu nguồn phải khớp alias identity.

Khi dùng `--endpoint-aliases`, config cần `source_endpoint_queue_path` trỏ tới queue đã dùng
để lập quyết định và `source_endpoint_queue_sha256` khớp file đó. Đường dẫn tương đối được
tính từ thư mục chứa config. Mỗi mapping cần số hiệu khớp canonical alias, cùng
`official_source_url`, `resolution_basis`, `reviewer`, `reviewed_at` có timezone.
Kiểm tra này không xác minh nội dung pháp lý trên URL; output vẫn là `CANDIDATE`.
Config cũ thiếu queue nguồn phải bổ sung bằng chứng thật, không tạo file giả để qua kiểm tra.

## Adjudication review

`labor-law-adjudication review` là rà soát theo quy tắc. Queue phải đi cùng `run.json`
do bước `build` tạo; `review`, `validate` và `finalize` kiểm tra checksum queue, structure,
raw artifact và span/context trước khi sử dụng quyết định. Queue cũ thiếu liên kết structure
cần dựng lại. Không sửa trực tiếp queue hoặc checksum để bỏ qua validation.

`static_seed` được đưa vào review cùng các seed khác; việc được chọn vào queue không xác lập
phạm vi normative. `relation_candidate` vẫn bị loại theo chính sách hiện hành.
`manual_review_required` chỉ đếm `CONFLICT`; xem thêm `needs_source_count`,
`unresolved_review_items` và `needs_source_review.jsonl` cho phần còn thiếu bằng chứng.
`precision_proxy` không phải precision đo bằng nhãn độc lập; `VERIFIED` của rule review
không chứng minh đã có người xác nhận và chưa đủ để dùng làm normative gold.

## Tập retrieval B0 cấp Điều-version

Sau khi có `logical_units`, dựng riêng artifact B0 từ các stage `expand` đã xác minh:

```bash
labor-law-build-b0-articles \
  data/interim/expand/catalog/2026-09-04/augmented/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/interim/expand/identity/2026-09-04 \
  data/interim/expand/reconstruction/2026-09-04 \
  data/interim/expand/domain_scope/2026-09-04 \
  data/interim/expand/domain_boundary/2026-09-04 \
  data/interim/expand/logical_units/2026-09-04 \
  data/interim/expand/b0_articles/2026-09-04
```

Artifact gồm nội dung Điều-version đầy đủ, cửa sổ structure-blind 512 từ chồng 64 từ,
coverage từng version nguồn và `coverage_report.json` so B0 với unit C1/P1. Header truy xuất
chỉ có số hiệu/tên văn bản và Điều; temporal, cấu trúc dưới Điều, Action và graph nằm ngoài
`retrieval_text`. Chỉ dùng tập cho index khi `run.json` có `status=SUCCEEDED`; `BLOCKED` giữ
nguyên coverage và blocker để xử lý trước khi công bố tập B0 chính. Ở retrieval, gọi
`collapse_b0_window_hits` riêng cho từng kênh để lấy điểm lớn nhất theo Điều-version trước RRF.

Khi B0 `SUCCEEDED`, tạo metadata/exact lookup và BM25 riêng; hai lệnh tự kiểm tra trạng thái
`run.json` cùng checksum đầu vào:

```bash
labor-law-build-metadata-index \
  data/interim/expand/b0_articles/2026-09-04/logical_retrieval_units.jsonl \
  data/interim/expand/catalog/2026-09-04/augmented/expanded.json \
  artifacts/indexes/expand/2026-09-04/b0/metadata \
  --namespace expand

labor-law-build-sparse-index \
  data/interim/expand/b0_articles/2026-09-04/logical_retrieval_units.jsonl \
  artifacts/indexes/expand/2026-09-04/b0/metadata \
  artifacts/indexes/expand/2026-09-04/b0/sparse \
  --namespace expand

labor-law-build-dense-index \
  data/interim/expand/b0_articles/2026-09-04/logical_retrieval_units.jsonl \
  artifacts/indexes/expand/2026-09-04/b0/metadata \
  artifacts/indexes/expand/2026-09-04/b0/dense \
  --namespace expand
```

### BM25 và dense seed retrieval

Nạp mỗi retriever một lần để dùng cho nhiều câu hỏi. C1/P1 truyền `eligible_row_ids` sau
temporal eligibility; B0 truyền `None`. Dense index lưu model commit để truy vấn dùng đúng revision:

```python
from labor_law_rag.retrieval import BM25Retriever, DenseRetriever

bm25 = BM25Retriever(
    "artifacts/indexes/expand/2026-09-04/c1/sparse",
    "artifacts/indexes/expand/2026-09-04/c1/metadata",
)
dense = DenseRetriever(
    "artifacts/indexes/expand/2026-09-04/c1/dense",
    "artifacts/indexes/expand/2026-09-04/c1/metadata",
)
bm25_seeds = bm25.retrieve(question, eligible_row_ids=eligible_row_ids, limit=100)
dense_seeds = dense.retrieve(question, eligible_row_ids=eligible_row_ids, limit=100)
```

Mỗi kênh trả `{channel, rank, row_id, unit_id, source_entity_id, score}`; truy vấn gộp cửa sổ
cùng `source_entity_id` trước giới hạn top-100. BM25 dùng tokenizer đã lưu trong sparse manifest.

### Exact-reference seed retrieval

Query Compiler truyền các tham chiếu có cấu trúc vào exact retriever:

```python
from labor_law_rag.retrieval import retrieve_exact_reference_seeds, weighted_rrf

seeds = retrieve_exact_reference_seeds(
    query_plan,
    "artifacts/indexes/expand/2026-09-04/metadata",
    namespace="expand",
    eligible_row_ids=eligible_row_ids,  # None cho B0
    limit=100,
)

fused_seeds = weighted_rrf(seeds, dense_seeds, bm25_seeds, limit=100)
```

`explicit_document_refs` và `explicit_provision_refs` do Query Compiler tạo; retriever chỉ
resolve lookup đã kiểm tra checksum và lineage. C1/P1 truyền `eligible_row_ids` sau temporal
eligibility, còn B0 truyền `None`. Exact channel được collapse theo Điều-version trước khi
đưa vào weighted RRF; retriever không tự parse câu hỏi, lọc temporal hay fusion. Fusion dùng
trọng số mặc định `3:2:1` theo thứ tự exact-reference, dense, BM25 và trả tối đa 100 seed có
`source_entity_id`, `rank`, `score` cùng các hit gốc trong `channel_hits`.

## Source coverage

Đối soát coverage và nạp quyết định source gap đã khóa theo catalog:

```bash
labor-law-build-source-coverage \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/interim/expand/catalog/2026-09-04/augmented/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/interim/expand/source_coverage/2026-09-04 \
  --decisions configs/acquisition/official_source_gap_decisions_2026-09-04.json
```

## Domain gate

Provision được phân loại ở cấp provision vào một trong các nhãn:

- `HDLD_LIFECYCLE`: giao kết, thực hiện, sửa đổi, tạm hoãn, mất việc và chấm dứt HĐLĐ.
- `BHTN_TERMINATION`: điều kiện, hồ sơ, mức, thời gian và quá trình hưởng BHTN phát sinh từ
  mất việc hoặc chấm dứt HĐLĐ.
- `BHXH_HDLD`: đối tượng, trách nhiệm đóng, căn cứ/thời gian đóng, xác nhận, chốt và bảo lưu
  BHXH gắn với HĐLĐ.
- `BOUNDARY`: endpoint được chứng minh cần thiết bằng relation/action `VERIFIED`.

Chỉ dữ liệu có source span và provenance tương ứng mới được nâng qua các gate tiếp theo. Phạm vi
và tiêu chí chi tiết được mô tả trong proposal chính thức của đề tài.

## Tài liệu

- Proposal: `docs/proposal/Research_Proposal.md`.
- Thiết kế và kế hoạch nội bộ: `docs/architecture/` và `docs/superpowers/plans/`.
- Manifest dataset ngoài: `data/manifests/`.

## QA C1 v2 và lưu/replay kết quả

Đã nghiệm thu support v2 và handoff/replay ở
[bước 2](docs/architecture/2026-10-13-evidence-selection-qa-step-2-receipt.md) và
[bước 4](docs/architecture/2026-10-14-evidence-selection-qa-step-4-receipt.md).
Evaluator evidence cuối/QA đã hoàn tất ở
[bước 5](docs/architecture/2026-10-16-evidence-selection-qa-step-5-receipt.md).
Bước tiếp theo là smoke model thật, cần corpus/index và môi trường model đã chuẩn bị.
PASS của fixture không là benchmark pháp luật.

Thêm `--artifact-dir <thư-mục-mới>` vào lệnh `labor-law-answer` để lưu receipt:

```powershell
.venv/Scripts/python.exe -m labor_law_rag.generation.qa "Điều 35 Bộ luật 45/2019/QH14 quy định gì?" --system C1 --legal-as-of 2024-01-01 --graph-config configs/retrieval/c1_full.json --artifact-dir artifacts/runs/qa/example-001 --include-trace
```

Lệnh trên cần index/graph và model thật; nếu đã có retrieval result được khóa,
Python caller dùng `pipeline.run_from_retrieval(result, artifact_dir=...)` để không
retrieve lại. B0 dùng thêm registry của retriever đã nạp để dựng citation.

Replay receipt đã lưu, không cần model/index:

```powershell
.venv/Scripts/python.exe -m labor_law_rag.generation.replay artifacts/runs/qa/example-001
```

Sau khi cài lại package editable, cũng có lệnh `labor-law-replay-qa`. Kết quả
`REPLAY_MATCH` xác nhận các gate, verdict, citation và artifacts được tính lại khớp.
Replay dùng count/output/score đã lưu; không chạy model hoặc traversal graph lại.
Nguồn code phải khớp hashes trong receipt. Có thể truyền `--manifest-sha256 <hash>`
đã lưu riêng để kiểm manifest. Mỗi lượt lưu dùng thư mục mới; file đang có không bị
ghi đè. Các artifacts này chứa câu hỏi, tình tiết và evidence của lượt chạy.

Đánh giá receipt với nhãn độc lập, hoặc bỏ `--gold` để xuất output cho review:

```powershell
.venv/Scripts/python.exe -m labor_law_rag.evaluation.qa_evaluation --cases cases.json --gold gold.json --output-root artifacts/runs/qa-evaluation
```

Runner lưu mọi output trước khi mở gold, giữ ca lỗi trong ledger và báo rõ mẫu số
từng metric. Nhãn thiếu giữ `NOT_COMPUTED`. Xem
[schema nhãn, định nghĩa metric và paired execution](docs/architecture/2026-10-16-evidence-qa-evaluation-v1.md).
Demo tổng hợp không cần model/index: `.venv/Scripts/python.exe -m tests.qa_evaluation_demo`.

Chuẩn bị bước 6 bằng `python -m labor_law_rag.evaluation.qa_smoke`: kiểm kê môi trường,
cache và bundle; thêm `--run` để chạy C1 với model local, lưu receipt và kiểm replay.
Xem [hướng dẫn smoke và trạng thái hiện tại](docs/architecture/2026-10-16-evidence-selection-qa-step-6-preparation.md).
Máy hiện tại còn thiếu dữ liệu/model; bước 6 chưa được nghiệm thu trên mô hình thật.
Demo dùng fixture và backend thử nghiệm, xuất `REPORT.md`, records và receipts tại
`artifacts/runs/qa-step5-demo/`.

## Dense index B0 trên Kaggle

Builder `labor-law-build-dense-index` tạo embedding BGE-M3 cho B0 windows và lưu ma trận
`float32`, row mapping cùng `dense_manifest.json`. Lệnh từ chối input sai checksum, snapshot,
namespace hoặc coverage. `labor-law-verify-dense-index` kiểm tra checksum, shape, chuẩn hóa,
mapping và Git commit sau khi artifact được tải về. Model revision và giới hạn 8192 token được
cố định trong manifest; GPU OOM làm batch giảm từ 4 xuống 2 rồi 1, không rút ngắn văn bản.

Sau khi builder B0 hoàn tất, lấy tên file JSONL windows và coverage report từ output của bước đó.
Kaggle API CLI đọc token hiện có ở `~/.kaggle/access_token`; không đưa token vào lệnh, notebook,
metadata hay Git. Dùng slug Kaggle của tài khoản đang đăng nhập:

Với B0 đang nghiệm thu trong promotion run tạm, có thể đóng gói trực tiếp từ
`tmp/expand-interim-promotion-<run-id>/expand/b0_articles/2026-09-04`; script chỉ nhận namespace
`expand` và vẫn kiểm tra run status, checksum cùng coverage trước khi tạo Dataset.

```bash
KAGGLE_ID="<owner>/tlcn-b0-dense-input"
KERNEL_ID="<owner>/tlcn-b0-dense-index"
MAIN_SHA="$(rtk git rev-parse HEAD)"

rtk python scripts/kaggle/prepare_dense_kaggle.py dataset \
  data/interim/expand/b0_articles/2026-09-04 \
  data/interim/expand/kaggle/b0-input \
  --dataset-id "$KAGGLE_ID" \
  --git-sha "$MAIN_SHA" \
  --units-name logical_retrieval_units.jsonl \
  --coverage-name coverage_report.json

rtk kaggle datasets create -p data/interim/expand/kaggle/b0-input -q -t
```

Dataset riêng tư là mặc định. Khi cập nhật input, dùng `rtk kaggle datasets version -p
data/interim/expand/kaggle/b0-input -m "B0 expand 2026-09-04" -q -t`.

Thêm Kaggle Secret `GH_TOKEN` một lần trong Notebook Editor tại **Add-ons → Secrets**; secret
cần quyền đọc repo private `sin0235/labor-law-rag`. Chuẩn bị metadata kernel và chạy GPU T4:

```bash
rtk python scripts/kaggle/prepare_dense_kaggle.py kernel \
  /tmp/tlcn-b0-dense-kernel \
  --dataset-id "$KAGGLE_ID" \
  --kernel-id "$KERNEL_ID"

rtk kaggle kernels push -p /tmp/tlcn-b0-dense-kernel \
  --accelerator NvidiaTeslaT4 -t 21600
rtk kaggle kernels status "$KERNEL_ID"
```

Notebook clone nhánh `main` bằng URL sạch, kiểm tra commit theo input manifest, cài `.[dense]`,
gọi CLI rồi đóng gói `dense_b0_index.zip` dưới `/kaggle/working/`. Ghi lại Dataset version và
kernel version từ lần push thành công, rồi tải đúng version về:

```bash
KERNEL_VERSION="<version>"
DATASET_VERSION="<version>"
DOWNLOAD_DIR="artifacts/runs/expand/2026-09-04/b0-dense/kaggle-output"
INDEX_PARENT="artifacts/indexes/expand/2026-09-04/b0-dense"
rtk kaggle kernels output "$KERNEL_ID/$KERNEL_VERSION" -p "$DOWNLOAD_DIR" -o
rtk python -m zipfile -e "$DOWNLOAD_DIR/dense_b0_index.zip" "$INDEX_PARENT"
rtk labor-law-verify-dense-index "$INDEX_PARENT/dense_b0_index" \
  --expected-git-sha "$MAIN_SHA" --namespace expand
rtk python scripts/kaggle/prepare_dense_kaggle.py record \
  "$INDEX_PARENT/dense_b0_index" \
  "$DOWNLOAD_DIR/dense_b0_index.zip" \
  artifacts/runs/expand/2026-09-04/b0-dense/kaggle_run_receipt.json \
  --dataset-id "$KAGGLE_ID" --dataset-version "$DATASET_VERSION" \
  --kernel-id "$KERNEL_ID" --kernel-version "$KERNEL_VERSION" \
  --expected-git-sha "$MAIN_SHA"
```

Chỉ dùng kết quả khi coverage B0 `PASSED` với 0 blocker và lệnh verify trả `VERIFIED`. Nếu tài
khoản Kaggle chưa cấp GPU hoặc Secret chưa có, notebook dừng trước khi tạo index; không fallback
sang CPU.
