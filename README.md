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
.venv/bin/python -m pip install -e '.[dense-b0]'  # dựng B0 dense trên Kaggle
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
  data/interim/expand/manual_review/2026-09-04/remediation_2026-09-26_v4/manual_review_master.csv \
  data/interim/expand/double_review/2026-09-04/run.json \
  data/interim/expand/double_review/2026-09-04/reviewer_A.csv \
  data/interim/expand/double_review/2026-09-04/reviewer_B.csv \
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
`--consumer index` kiểm đủ ba kênh metadata, sparse và dense của B0 trên cùng
SHA cửa sổ, độc lập với review normative. Graph chuẩn được đọc tại
`data/processed/graph/expand/2026-09-04/` và phải khớp chứng nhận normative.
Packet review hiện nằm trực tiếp tại `data/interim/expand/double_review/2026-09-04/`:
reviewer A đã hoàn tất 466/916, còn 450 case A; reviewer B còn 916 case.
Code không tự điền hoặc giả lập quyết định reviewer. Audit cũng báo benchmark là lifecycle riêng của `evaluation`,
không phải blocker của offline snapshot.

Sau khi A và B hoàn tất, reconciliation và mọi stage rebuild phải ghi vào thư mục output
mới; không ghi đè pre-review gate, packet hoặc master CSV đã khóa. Gate hậu review phải
nhận `--offline-acceptance-questions <file.jsonl>`; bộ câu hỏi có ID duy nhất, đủ cả
ba domain và được khóa checksum trong gate.

`labor-law-reconstruct` chỉ mở provision thuộc văn bản `Hết hiệu lực một phần` khi được truyền
`--action-coverage <file.jsonl>`. Mỗi dòng `COMPLETE` phải có `snapshot_cutoff`, artifact nguồn,
`verified_action_ids`, `affected_version_ids`, `unresolved_action_candidate_ids=[]` và
`coverage_certificate_id`; thiếu chứng chỉ thì các biên còn lại vẫn là `UNKNOWN`.
Trạng thái `Còn hiệu lực` ở cấp văn bản cũng không tự chứng nhận biên mở của từng
provision; các version thiếu chứng cứ closure giữ `UNKNOWN` và không eligible cho C1/P1.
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
  data/interim/expand/reconstruction/2026-09-04/remediation_2026-09-26_v3 \
  data/interim/expand/domain_scope/2026-09-04/remediation_2026-09-26_v3 \
  data/interim/expand/domain_boundary/2026-09-04/remediation_2026-09-26_v2 \
  data/interim/expand/logical_units/2026-09-04/remediation_2026-09-26_v4 \
  data/interim/expand/b0_articles/2026-09-04
```

Artifact gồm nội dung Điều-version đầy đủ, cửa sổ structure-blind 512 từ chồng 64 từ,
coverage từng version nguồn và `coverage_report.json` so B0 với unit C1/P1. Header truy xuất
chỉ có số hiệu/tên văn bản và Điều; temporal, cấu trúc dưới Điều, Action và graph nằm ngoài
`retrieval_text`. Chỉ dùng tập cho index khi `run.json` có `status=SUCCEEDED`; `BLOCKED` giữ
nguyên coverage và blocker để xử lý trước khi công bố tập B0 chính. Ở retrieval, gọi
`collapse_b0_window_hits` riêng cho từng kênh để lấy điểm lớn nhất theo Điều-version trước RRF.

Khi B0 `SUCCEEDED`, tạo metadata/exact lookup và BM25 riêng; hai lệnh tự kiểm tra trạng thái
`run.json` cùng checksum đầu vào. Dựng vào thư mục run mới, không ghi lên bundle active:

```bash
B0_DIR=data/interim/expand/b0_articles/2026-09-04/your_new_run
INDEX_DIR=artifacts/indexes/expand/2026-09-04/b0/your_new_run
labor-law-build-metadata-index \
  "$B0_DIR/logical_retrieval_units.jsonl" \
  data/interim/expand/catalog/2026-09-04/augmented/expanded.json \
  "$INDEX_DIR/metadata" \
  --namespace expand

labor-law-build-sparse-index \
  "$B0_DIR/logical_retrieval_units.jsonl" \
  "$INDEX_DIR/metadata" \
  "$INDEX_DIR/sparse" \
  --namespace expand

# Chạy trong Kaggle notebook sau khi gắn Dataset B0 và checkout đúng
# expected_git_sha trong input_manifest.json; bản dựng mới bắt đầu batch 32
# và tự giảm batch khi CUDA hết bộ nhớ. Mỗi commit mới cần input bundle mới.
INPUT_DIR=/kaggle/input/datasets/your-expand-b0-input-dataset
labor-law-build-b0-dense-index \
  "$INPUT_DIR/logical_retrieval_units.jsonl" \
  "$INPUT_DIR/run.json" \
  "$INPUT_DIR/coverage_report.json" \
  "$INPUT_DIR/input_manifest.json" \
  /kaggle/working/dense_b0_index \
  --namespace expand
```

### BM25 và dense seed retrieval

Nạp mỗi retriever một lần để dùng cho nhiều câu hỏi. B0 dùng cả ba index dưới
`artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/` và không lọc temporal;
C1/P1 chỉ truyền
`eligible_row_ids` vào các index provision-level cùng row space sau temporal eligibility.
Dense manifest khóa model revision để truy vấn dùng đúng model:

```python
from labor_law_rag.retrieval import BM25Retriever, DenseRetriever

bm25 = BM25Retriever(
    "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/sparse",
    "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/metadata",
)
dense = DenseRetriever(
    "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/dense",
    "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/metadata",
)
bm25_seeds = bm25.retrieve(question, limit=100)
dense_seeds = dense.retrieve(question, limit=100)
```

Mỗi kênh trả `{channel, rank, row_id, unit_id, source_entity_id, score}`; truy vấn gộp cửa sổ
cùng `source_entity_id` trước giới hạn top-100. BM25 dùng tokenizer đã lưu trong sparse manifest.

### Exact-reference seed retrieval

Query Compiler truyền các tham chiếu có cấu trúc vào exact retriever:

```python
from labor_law_rag.retrieval import retrieve_exact_reference_seeds, weighted_rrf

seeds = retrieve_exact_reference_seeds(
    query_plan,
    "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/metadata",
    namespace="expand",
    limit=100,
)

fused_seeds = weighted_rrf(seeds, dense_seeds, bm25_seeds, limit=100)
```

`explicit_document_refs` và `explicit_provision_refs` do Query Compiler tạo; retriever chỉ
resolve lookup đã kiểm tra checksum và lineage. B0 exact-reference, BM25 và dense đều dùng
cùng tập Điều-version rồi collapse cửa sổ trước weighted RRF. Không trộn hit từ index B0 với
row IDs của index khác. C1/P1 cần metadata và exact lookup provision-level riêng trước khi
truyền `eligible_row_ids` sau temporal eligibility. Retriever không tự parse câu hỏi, lọc temporal hay fusion. Fusion dùng
trọng số mặc định `3:2:1` theo thứ tự exact-reference, dense, BM25 và trả tối đa 100 seed có
`source_entity_id`, `rank`, `score` cùng các hit gốc trong `channel_hits`.

### Truy vấn B0 đến evidence context

Chạy B0 từ câu hỏi đến context bằng index đã dựng. Cài extra `dense` trước khi dùng CLI;
`--context-token-budget` là bắt buộc và chỉ dành cho evidence context:

```bash
.venv/bin/python -m labor_law_rag.retrieval.b0_pipeline \
  "Điều 36 của Bộ luật 45/2019/QH14 quy định về đơn phương chấm dứt hợp đồng lao động như thế nào?" \
  --context-token-budget 4096 \
  --legal-as-of 2026-09-04
```

Tokenizer mặc định khóa revision `Qwen/Qwen3-8B-AWQ` tại
`4da05a8edb55c6046cce958586c33b61da07bb79`; reranker cố định
`BAAI/bge-reranker-v2-m3` tại `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, khởi tạo
`max_length=1024`, `batch_size=4`. Query compiler hiện dùng rule, regex và alias đã index; phần
chưa phân giải được nằm trong `unresolved_fields`. Ngày áp dụng và tình tiết đi vào `QueryPlan`
để audit; B0 không dùng chúng để lọc retrieval. Budget không tính system prompt, câu hỏi hay
output; caller của generator phải dành chỗ riêng cho các phần đó. Kết quả kết thúc ở context,
không xác nhận đủ căn cứ hay sinh câu trả lời. Có thể truyền `--case-facts <file.json>` khi cần
bổ sung tình tiết caller.

API Python dùng cùng luồng và cho phép truyền tokenizer context đã nạp sẵn:

```python
from labor_law_rag.retrieval.b0_pipeline import B0Pipeline

pipeline = B0Pipeline(context_token_budget=4096)
result = pipeline.retrieve(
    "Điều 36 của Bộ luật 45/2019/QH14 quy định về đơn phương chấm dứt hợp đồng lao động như thế nào?",
    legal_as_of="2026-09-04",
)
```

## Tập index provision-level

Dựng metadata/exact-reference, BM25 và dense thành một bundle riêng cho các logical units cấp
provision. Index giữ nguyên mọi unit `PROVISION_VERSION`, `LEGISLATIVE_ACTION` và
`RELATION_SUMMARY`, kể cả record có `normative_retrieval_eligible=false`; temporal eligibility
được áp dụng lúc truy vấn. Mặc định model revision được khóa cùng B0.

```bash
UNITS=data/interim/expand/logical_units/2026-09-04/remediation_2026-09-26_v4/logical_retrieval_units.jsonl
CATALOG=data/interim/expand/catalog/2026-09-04/augmented/expanded.json
INDEX=artifacts/indexes/expand/2026-09-04/c1/your_new_run

# Metadata/exact và BM25; provision_manifest.json ở trạng thái PREPARED.
labor-law-build-provision-indexes "$UNITS" "$CATALOG" "$INDEX" --prepare-only

# Chạy sau khi có môi trường phù hợp để dựng dense bằng model revision đã khóa.
labor-law-build-provision-indexes "$UNITS" "$CATALOG" "$INDEX" --finalize-only
```

Lệnh đầy đủ có thể chạy một lần nếu muốn dựng cả ba channel. Chọn run directory mới cho mỗi
lần dựng; lệnh từ chối ghi lên thư mục đã tồn tại. `SUCCEEDED` xác nhận đủ ba channel content
index và row/vector mapping, còn `normative_snapshot_status=NOT_CERTIFIED` nên chưa xác nhận
C1 hoặc mức sẵn sàng normative.

Để dựng dense trên Kaggle GPU, helper đóng gói source và code snapshot cùng manifest/checksum; notebook dùng trực tiếp snapshot đã xác minh, không clone GitHub hoặc dùng Kaggle Secrets.
Nếu thao tác ngoài notebook cần credential GitHub, chỉ import tại máy từ `/run/media/sin235/ShareData/Projects/TLCN/gh.env` theo `AGENTS.md`; không đưa credential vào notebook.

```bash
.venv/bin/python scripts/kaggle_provision_index.py prepare \
  --input-dir /path/to/c1-input \
  --kernel-dir /path/to/c1-kernel \
  --source-local-git-sha "$(git rev-parse HEAD)"
```

Sau khi Kaggle trả `provision_c1_bundle.zip` và `kaggle_run_receipt.json`, giữ `input_manifest.json`,
`source_bundle.zip` và `code_snapshot.zip` cùng thư mục input rồi nhập vào một run directory mới:

```bash
UNITS=data/interim/expand/logical_units/2026-09-04/remediation_2026-09-26_v4/logical_retrieval_units.jsonl
CATALOG=data/interim/expand/catalog/2026-09-04/augmented/expanded.json
IMPORT_INDEX=artifacts/indexes/expand/2026-09-04/c1/gpu-import-2026-10-01
.venv/bin/python scripts/import_provision_kaggle.py \
  /path/to/provision_c1_bundle.zip \
  /path/to/kaggle_run_receipt.json \
  /path/to/c1-input/input_manifest.json \
  "$UNITS" "$CATALOG" "$IMPORT_INDEX"
```

Importer tạo lại metadata/BM25 local, giữ nguyên byte embeddings và row mapping từ Kaggle, rồi nạp
lại ba retriever. Bundle hoàn tất vẫn là `scope=CONTENT_INDEX` với
`normative_snapshot_status=NOT_CERTIFIED`; transfer receipt và bản manifest nguồn nằm ngoài bundle.

### Truy vấn C1 đến logical seed

C1 biên dịch câu hỏi theo issue, áp dụng temporal eligibility trước exact-reference, BM25 và dense,
hợp nhất tối đa 100 provision-version bằng weighted RRF `3:2:1`, rồi dùng reranker cố định.
`--applicability-rules` và `--applicability-decisions` là tùy chọn; truyền chúng khi query cần
predicate theo case facts hoặc nhánh transition đã review:

```bash
INDEX=artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01
labor-law-retrieve-c1 \
  "Điều kiện chấm dứt hợp đồng lao động tại ngày 2026-09-04 là gì?" \
  --index-dir "$INDEX" \
  --legal-as-of 2026-09-04
```

Có thể truyền receipt đã review thay rules bằng `--applicability-decisions`; hai cờ loại trừ nhau.
Thiếu policy không tự chặn ordinary query: interval đã xác minh cho phép xét ngày điểm hoặc
`HISTORY` overlap. Khi `valid_to` còn `UNKNOWN`, metadata trạng thái chính thức “Còn hiệu lực” chỉ
hỗ trợ ordinary tại một ngày điểm nếu assertion được bind vào đúng canonical `document_id`, artifact
riêng có SHA-256 và locator, `role=NORMATIVE_DOCUMENT`, `bound_scope=DOCUMENT`,
`ordinary_metadata_blocked=false`, interval không `CONFLICT`, và ngày query nằm trong cửa sổ gồm cả
hai đầu:

```text
max(valid_from, DATE(data.updatedDate)) <= legal_as_of <= min(DATE(observed_at), snapshot_cutoff)
```

`data.updatedDate` là mốc revision nguồn suy luận từ field metadata để giới hạn cửa sổ status tại
ngày điểm; nó không chứng minh status pháp lý bắt đầu từ ngày đó, không phải ngày hiệu lực và không
phải `retrieved_at`. Metadata không mở `valid_to`; biên kết thúc version đã xác minh thắng trạng
thái cấp văn bản. Assertion chính thức mâu thuẫn cùng canonical document/scope không được tự chọn:
giữ `UNKNOWN` cho đến khi phân xử. “Hết hiệu lực toàn bộ” có thể cho kết luận âm tại ngày điểm đủ
căn cứ nhưng không tạo ngày kết thúc giả. “Hết hiệu lực một phần” không loại toàn văn bản/provision
nếu chưa có liên kết xác định tới provision bị ảnh hưởng. Query lịch sử cần interval đã xác minh;
cửa sổ hữu hạn được review là ngoại lệ tùy chọn khi cần xử lý `HISTORY` với biên chưa rõ, còn
metadata point-in-time không thay thế chứng cứ lịch sử. Policy tường minh điều khiển predicate và
transition, không bị metadata fallback bỏ qua. Thiếu policy tự nó không phải lý do chặn ordinary;
producer cũng không tự suy ra rằng mọi điều kiện pháp lý đã được mô hình hóa khi policy vắng mặt.
Temporal bound, official evidence hoặc applicability còn unresolved vẫn cho `UNKNOWN`. Thời gian
hoặc facts cần làm rõ được trả riêng.
`RETRIEVAL_COMPLETE` chỉ có nghĩa là đã xếp hạng được logical candidates. Luồng này dừng tại
`RERANKER`, chưa chạy graph expansion, evidence-set selection, sinh câu trả lời hay xác nhận
normative readiness. Schema receipt/rules và giới hạn consumer nằm trong
[`docs/architecture/2026-10-01-c1-retrieval-pipeline.md`](docs/architecture/2026-10-01-c1-retrieval-pipeline.md).

## Source coverage

### Khóa đầu vào so sánh B0–C1

C1 full chạy graph trước reranker và chọn tập evidence nguyên vẹn trong budget:

```bash
labor-law-retrieve-c1 "Điểm a khoản 1 Điều 36 Bộ luật 45/2019/QH14 quy định gì?" \
  --mode full --legal-as-of 2026-09-04 \
  --graph-dir artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3 \
  --graph-config configs/retrieval/c1_full.json --context-token-budget 4096
```

`--mode seed` giữ behavior cũ. Trong full mode, graph có pool mở rộng tối đa 200
ứng viên mỗi issue; admission trên toàn query vẫn chỉ đưa tối đa 100 provision versions
vào reranker. Với HISTORY, evidence và path giữ đoạn thời gian có căn cứ; selector
báo `HISTORY_COVERAGE_GAP` khi các đoạn chưa phủ hết khoảng hỏi theo vai trò bắt buộc.

Receipt mới đối chiếu checksum logical-units, source coverage, ba index và model/budget
của hai hệ thống. Không tái sử dụng binding trong báo cáo coverage 01/10 cho revision mới:
Mặc định lệnh binding dùng graph C1 r3 tại
artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3.

```bash
labor-law-compare-b0-c1 binding \
  --project-root . \
  --c1-graph-dir artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3 \
  --c1-graph-config configs/retrieval/c1_full.json \
  --output artifacts/reports/expand/2026-09-04/b0_c1_binding_new.json
```

`freeze_comparison_inputs` khóa query/gold/evidence; `join_frozen_coverage` giữ nguyên
mọi query và gold thiếu coverage. `run_paired_retrieval` yêu cầu luồng C1 đầy đủ,
không nhận kết quả C1 seed làm metric chính. Khi chưa có bộ gold đã review,
receipt chỉ chứng minh binding và coverage hiện tại; metric giữ `NOT_COMPUTED`.
Xem [quyết định tích hợp](docs/architecture/2026-10-02-c1-full-pipeline-and-comparison.md).

Khi đã có bộ nhãn được người phụ trách review, chạy tuần tự bằng các đường dẫn của bộ đó:

```bash
labor-law-compare-b0-c1 freeze \
  --binding-receipt /path/to/binding.json \
  --queries /path/to/queries.jsonl --gold /path/to/gold.jsonl \
  --evidence /path/to/evidence.jsonl --review-receipt /path/to/review_receipt.json \
  --context-token-budget 4096 --output /path/to/frozen_manifest.json
labor-law-compare-b0-c1 join \
  --frozen-manifest /path/to/frozen_manifest.json --output /path/to/coverage_join.json
labor-law-compare-b0-c1 run \
  --frozen-manifest /path/to/frozen_manifest.json --coverage-join /path/to/coverage_join.json \
  --output-results /path/to/paired_results.jsonl --output-metrics /path/to/paired_metrics.json \
  --device cuda
```

Mỗi query có `query_id`, `question`, mốc `legal_as_of` hoặc `legal_interval`,
`case_facts` nếu cần, `query_plan_sha256` và
`query_plan_source=labor_law_rag.retrieval.query_compiler.compile_query.v1`.
Freeze biên dịch lại với map alias chung đã bind để kiểm hash trước khi chạy model.
Gold dùng nhãn metric hiện có (`relevant_articles`, `relevant_entities`,
`correct_versions`, `article_grades`, `complete_article_sets`); evidence giữ
`evidence_entities` và `paths` với `node_refs` có kiểu entity. Mỗi bộ giữ cùng tập `query_id`.
Receipt review có `status=HUMAN_REVIEWED`, `reviewer`, `reviewed_at`, `protocol_version`
và SHA-256 của cả ba file query/gold/evidence. Không tự tạo receipt này khi chưa có review.
Nếu cần policy chuyển tiếp hoặc predicates theo case facts, thêm
`--applicability-rules /path/to/reviewed_rules.json` lúc freeze; manifest khóa cả file hash
và digest đã được producer kiểm tra. Run chỉ truyền policy này cho C1. Khi bỏ cờ,
manifest ghi rõ `AUTO_ORDINARY`, không tự thay policy giữa các lần chạy.
Harness giữ query lỗi, làm rõ hoặc thiếu coverage trong mẫu số; aggregate chưa đủ căn cứ
được ghi `NOT_COMPUTED` cùng lý do, thay vì chỉ lấy trung bình các case thuận lợi.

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
- Thiết kế hiện hành: `docs/architecture/`.
- Manifest dataset ngoài: `data/manifests/`.

## Contract QA và demo upstream

Contract và fixture của phần graph/evidence/evaluation nằm trong `contracts/qa/v1/`;
xem `contracts/qa/v1/README.md` và `src/labor_law_rag/evaluation/README.md`.
Các demo độc lập chưa xác nhận generator thực tế đã nối với pipeline B0/C1.

### QA runtime dùng chung cho B0 và C1

Runtime mới dùng `generation.qa.QAPipeline`, giữ contract câu trả lời theo proposal;
contract QA v1 upstream vẫn là DRAFT. Generator cố định `Qwen/Qwen3-8B-AWQ`
tại revision `4da05a8edb55c6046cce958586c33b61da07bb79`; NLI cố định
`MoritzLaurer/mDeBERTa-v3-base-mnli-xnli` tại
`8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c`. Cài extra `dense,generation`
trong môi trường GPU riêng để tránh đổi runtime đang dùng cho ingestion:

```bash
python -m pip install -e '.[dense,generation]'
labor-law-answer \
  "Điểm a khoản 1 Điều 36 Bộ luật 45/2019/QH14 quy định gì?" \
  --system C1 \
  --graph-dir artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3 \
  --graph-config configs/retrieval/c1_full.json \
  --legal-as-of 2026-09-04 \
  --context-token-budget 4096
```

C1 phải dựng graph cùng logical-units trước khi dùng lệnh trên. QA gọi retrieval
full, rồi kiểm projection/eligibility, sinh claims gắn ID, render citation từ corpus
và chạy NLI. Clarification hoặc evidence không đủ sẽ kết thúc trước khi gọi generator.
`--system B0` dùng cùng generator/verifier và budget, giữ context phẳng của B0.
`--include-trace` bổ sung trace kiểm chứng; mặc định chỉ trả response.

Budget 4096 áp dụng evidence body `[evidence_id]\ntext`; giới hạn model kiểm thêm toàn
prompt và phần output. NLI dùng FP32, chấm các cửa sổ có chồng lấn để phủ hết evidence
dài. Ngưỡng NLI hiện là policy chẩn đoán chưa hiệu chuẩn bằng gold pháp luật;
smoke backend hoặc test phần mềm không xác nhận chất lượng benchmark.

Notebook `notebooks/kaggle/dense_index.ipynb` là workflow B0 cũ được giữ để
đối chiếu upstream. Workflow active dùng snapshot đã xác minh, không dùng
Kaggle Add-ons/Secrets; xem phần index provision-level và `AGENTS.md`.
