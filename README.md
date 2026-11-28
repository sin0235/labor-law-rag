# Vietnamese Labor-Law RAG

Kho mã nghiên cứu hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG. Phạm vi dữ liệu
gồm ba cụm: vòng đời hợp đồng lao động (HĐLĐ), bảo hiểm thất nghiệp (BHTN) gắn với mất việc
hoặc chấm dứt HĐLĐ, và bảo hiểm xã hội (BHXH) gắn với vòng đời HĐLĐ.

## Hỏi đáp web B0/C1 trên Kaggle

Backend ở `api/server.py` phục vụ giao diện và API cùng origin. Giao diện chọn B0/C1,
mốc pháp lý và hiển thị câu trả lời cùng citation từ corpus. Hai hệ thống dùng chung
Qwen3-32B-AWQ và reranker; chỉ C1 dùng NLI verifier và repair nội dung. C1 chạy đủ temporal
filter, graph và evidence selection. B0 kiểm schema, ID và nguồn citation, sinh đúng một lần.
Generator chung dùng `repetition_penalty=1.0` để không phạt các token nguồn cần trích lại.
Generator chọn nguồn bằng greedy (`do_sample=false`, seed 42, `presence_penalty=0`).
Decoder `llguidance==1.3.0`
ràng buộc schema ngay khi sinh; parse, kiểm ID/citation và gate riêng C1/P1 vẫn chạy sau đó.
Luồng hiện hành sinh lựa chọn `sources` và `coverage`; chương trình tạo claim `QUOTE`
và trích nguyên văn từ corpus. Tokenizer đếm context của index vẫn giữ pin 8B;
QA kiểm lại budget bằng tokenizer 32B trước khi sinh. Thay generator không tự rebuild index.
Nhãn claim của B0 phục vụ audit, không tạo gate fact/RULE tiền đề như C1/P1; ID bịa,
citation sai và dependency có chu trình vẫn bị chặn. `ANSWERED` của B0 không chứng nhận
độ đúng, đủ điều kiện hoặc applicability; các thuộc tính này phải được evaluator đo riêng.
Lỗi model/tokenizer, packet sai, JSON không hợp lệ hoặc sinh bị cắt trả `RUN_FAILURE`
kèm `reason_code`; không gán trạng thái pháp lý `INSUFFICIENT_EVIDENCE` cho lỗi thực thi.
Thiếu nguồn, claim không được hỗ trợ và giới hạn tìm/chọn căn cứ vẫn giữ lý do riêng.

Với QUOTE hoặc RULE trích nguyên toàn bộ một evidence và không gắn tình tiết, bộ kiểm chứng C1/P1
ghi proof `SOURCE_TEXT_IDENTITY` thay vì đưa hypothesis dài vào NLI. Binding, eligibility,
history và dependency vẫn phải đạt các gate hiện hành; diễn giải và áp dụng vẫn qua NLI.
Trace ghi riêng `nli_pair_count` và `proof_method_counts`, không tạo điểm NLI cho proof
đồng nhất. Span của proof neo vào text context, không giả thành offset HTML nguồn.

Bộ chạy Kaggle chọn corpus/index/graph theo `content_indexes_current.json` và kiểm checksum
cùng receipt. Khi có `runtime_current.json`, packager dùng code snapshot đã bind; khi chưa có,
packager freeze code/config hiện hành với scope `OFFLINE_C1_CANDIDATE`. Đóng gói không tự
kích hoạt runtime. Dùng [packager Kaggle](scripts/kaggle_qa_server.py) để chạy GPU và mở
Cloudflare Tunnel. Inference chạy trên Kaggle; gói chạy mới nằm dưới `artifacts/runs/expand/`.
Backend có [trace từng bước và prompt thực gửi model](src/labor_law_rag/generation/qa.py);
debug là log riêng tư, không trả qua API public.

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
candidate khớp domain. Cửa sổ thu thập bắt đầu từ `evaluation_start` (2013-01-01) đến
cutoff; văn bản ban hành trước 2013 vẫn được giữ nếu còn chồng cửa sổ hoặc chưa rõ ngày
kết thúc. Metadata có ngày kết thúc hợp lý trước 2013 được đưa vào discovery ledger
`DEFERRED`, kể cả registry và companion, không xóa raw lịch sử. Dependency ngoài cửa sổ
có thể được chọn lại khi có nhu cầu cụ thể trong domain; nối đồ thị tự nó không đủ lý do.
`EXPANDED` thêm endpoint một hop từ relation ứng viên hoặc đã xác minh, ở cả hai chiều.

```bash
labor-law-build-catalog seed \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/processed/expand/2026-09-04/offline/catalog/seed.json

labor-law-acquire validate \
  data/processed/expand/2026-09-04/offline/catalog/seed.json

labor-law-acquire run \
  data/processed/expand/2026-09-04/offline/catalog/seed.json \
  --manifest-root data/manifests/expand \
  --workers 4

labor-law-build-catalog expand \
  data/processed/expand/2026-09-04/offline/catalog/seed.json \
  data/processed/expand/2026-09-04/offline/relations/verified_relation_queue.json \
  data/processed/expand/2026-09-04/offline/catalog/expanded.json

labor-law-acquire run \
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
  --manifest-root data/manifests/expand/augmented \
  --workers 4

labor-law-build-source-coverage \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/interim/expand/2026-09-04/source_coverage

labor-law-extract-vbpl \
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/interim/expand/2026-09-04/vbpl
```

CLI chấp nhận đường dẫn output chỉ định; tên file không chứng minh catalog active.
Catalog, manifest và receipt phải khớp checksum; runtime active xác định bằng
`data/manifests/expand/runtime_current.json` khi đã bàn giao corpus. Các lệnh trên là
công thức thu thập, không tự chuyển trạng thái runtime. Mọi lần ghi đè
catalog hoặc manifest dùng ghi tạm + atomic replace. Catalog và checkpoint thu thập không sinh
archive; manifest chỉ giữ bản cũ khi record provenance nguồn bị thay thế hoặc loại khỏi tập active.
Raw/source artifact vẫn bất biến và được khóa checksum.
Mỗi stage của snapshot dùng đúng thư mục `data/processed/expand/2026-09-04/offline/<stage>/`; tên có hậu tố
`v6`, `available`, `historical` hoặc `recovered` không được dùng thay cho active; xóa revision
dẫn xuất đã hết consumer theo chính sách retention trong `AGENTS.md`.

Hàng đợi relation cho bước `expand` phải gắn checksum seed, có endpoint đã resolve,
domain cluster hợp lệ và `required_for_domain=true`. Relation `CANDIDATE` cũng có thể
chọn nguồn để tải; source span không phải điều kiện tải ứng viên. `CONFLICT` và endpoint
không nối seed không được thêm. Builder lưu `collection_dependencies` để truy nhu cầu
thu thập; consumer pháp lý vẫn yêu cầu quan hệ `VERIFIED` và source span đủ bằng chứng.

`selection_verification_status` xác nhận lựa chọn văn bản vào corpus theo scope đã cấu hình.
Seed ở giai đoạn đề xuất mang `CANDIDATE`; khi đưa vào catalog `EXPANDED`, các văn bản seed
đã chọn nhận `VERIFIED`, không cần có relation để xác nhận lại lựa chọn đó. Văn bản bổ sung
cần dependency được chọn rõ ràng. Khi endpoint trùng artifact hiện có,
builder kiểm source ID và số hiệu trước khi gộp; khác biệt khoảng trắng hoặc tiền tố
hiển thị được chuẩn hóa. Nhãn lựa chọn nguồn không thay thế kiểm identity, nội dung
hay hiệu lực của provision version. Coverage ghi mọi gap nguồn trong catalog vào
ledger, kể cả candidate; nhãn candidate không chặn việc thu thập raw.

Manifest `PARTIAL` hoặc `INTERRUPTED` vẫn có thể bàn giao raw hợp lệ của từng artifact.
Trích xuất ghi `collection_gaps.jsonl`; receipt phân biệt `status` của lần chạy với
`collection_status` của tập đầu vào. Lần tải một subset không làm vô hiệu raw hoàn chỉnh
đã có. Checksum, URL, provenance và identity vẫn được kiểm trước khi sử dụng.

Coverage giữ `source_coverage_status` để mô tả đối chứng lịch sử, đồng thời ghi
`source_content_status` và `content_source_support`. VBPL có nội dung nhìn thấy hoặc
companion chính thức hợp lệ đủ cho bước thu thập, không bắt buộc nguồn đối chứng hay
snapshot Pháp điển. `collection_gap_queue.jsonl` chỉ ghi phần thiếu raw/nội dung;
`official_source_gap_queue.jsonl` giữ ledger đối chứng, với `requires_collection=false`
khi đã đủ nội dung. Các trường này không xác minh hiệu lực hay quyết định benchmark gold.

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

Hai companion của `82/2008/TT-BTC` và `58-TC/HCSN` được thu thập dưới dạng DOC/RTF gốc.
Sau acquisition và trước extraction/parse, chuẩn hóa chúng bằng:

```bash
.venv/bin/python scripts/convert_office_companions.py \
  --manifest data/manifests/expand/augmented/official_sources_2026-09-04.json
```

Script chỉ đọc raw đã kiểm checksum; PDF và `run.json` nằm tại
`data/interim/expand/2026-09-04/office_companions/`. Manifest giữ record raw và thêm record
PDF có `derivation` trỏ tới ID/hash nguồn. Parser kiểm liên kết này trước khi dùng PDF;
chuyển đổi không tự tạo thời điểm tải, metadata HTTP hoặc quyết định review. Nếu dùng manifest
SEED, truyền đường dẫn manifest đó qua `--manifest`.

## Pipeline offline tiếp theo

Sau khi manifest của catalog hoàn tất, chạy pipeline theo thứ tự:

```text
extract source assertions
→ resolve document identity
→ parse Điều/Khoản/Điểm
→ build relation candidates
→ build provision domain scope từ nguồn
→ extract Action/effectivity candidates và resolve document targets
→ phân luồng domain trước xác minh source spans
→ reconstruct và promote temporal versions
→ chốt domain cho Action/version và xác minh domain boundary
→ build retrieval units và indexes
```

Khi dựng mới namespace `expand`, tạo quyết định domain ngay sau parser, không cần
reconstruction, promotion hoặc dữ liệu từ lần chạy trước:

```bash
labor-law-build-provision-domain-scope \
  "$EXPAND_SCOPE" "$EXPAND_CATALOG" "$EXPAND_IDENTITY_DIR" \
  "$EXPAND_STRUCTURE_DIR" "$EXPAND_RELATIONS_DIR" "$EXPAND_PROVISION_SCOPE_DIR"

labor-law-adjudication build \
  "$EXPAND_CATALOG" "$EXPAND_IDENTITY_DIR" "$EXPAND_LEGAL_CANDIDATES_DIR" \
  "$EXPAND_ACTION_TARGETS_DIR" "$EXPAND_ADJUDICATION_DIR" \
  --provision-scope-dir "$EXPAND_PROVISION_SCOPE_DIR" --pilot-per-stratum 0

labor-law-build-domain-scope \
  "$EXPAND_SCOPE" "$EXPAND_CATALOG" "$EXPAND_IDENTITY_DIR" \
  "$EXPAND_ADJUDICATION_DIR" "$EXPAND_RECONSTRUCTION_DIR" \
  "$EXPAND_PROMOTION_DIR" "$EXPAND_DOMAIN_SCOPE_DIR" \
  --provision-scope-dir "$EXPAND_PROVISION_SCOPE_DIR"
```

Các biến trên trỏ vào input/output của cùng snapshot mới trong `expand`; chạy các
bước discovery/target trước tạo queue và các bước reconstruction/promotion trước
chốt domain. Quyết định sớm giữ locator/checksum và chỉ xét domain nội dung. Nó
không xác minh hiệu lực hoặc tạo cạnh normative. Queue chỉ bỏ xử lý sâu khi nguồn
và mọi đích đã resolve đều có căn cứ ngoài domain và không có phụ thuộc cần giữ;
`UNKNOWN`, đích chưa resolve, `ADD` và phụ thuộc trực tiếp vẫn được xử lý.

Tiêu đề Điều, câu dẫn Khoản và ngữ cảnh cấp trên được dùng để phân loại phần con;
phần con không phải lặp từ khóa. Metadata chính thức bổ sung chủ đề khi nội dung
không chỉ ra nhánh độc lập khác. Nhánh lương hưu, y tế, hợp đồng thương mại và
nguồn lỗi được xét riêng, không lan nhãn giữa các Khoản độc lập. Ledger ghi
`domain_decision_reason`, `domain_context` và ID ancestor dùng làm căn cứ.
Nhãn domain nội dung không nâng trạng thái xác minh nguồn hoặc hiệu lực thành
`VERIFIED` hoặc eligibility `TRUE`. Số hiệu được dẫn trong nội dung nguồn được
lưu cùng locator/span/checksum ở
`source_dependency_candidates.jsonl`; candidate này giữ dependency để xử lý và
được chuyển sang bước xác minh relation, chưa phải cạnh normative. Endpoint chưa
resolve vẫn ở queue, kể cả khi tên văn bản nằm ngoài domain.

Receipt domain cuối dùng schema 3. Action xét cả version trước và sau; Action đã
promote nhưng chưa rõ domain trên identity core đi qua
`DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION`. Hai output
`b0_legislative_actions.jsonl` và `b0_provision_versions.jsonl` giữ Action/endpoint
cần dựng đầy đủ Điều của B0, độc lập với `labor_domain_eligible` của C1/P1. Consumer
B0 và export kiểm checksum hai output này. `--review-resolution` được áp dụng
trước khi chọn lại document/version/interval/Action; gate kiểm marker resolution
và trạng thái fail-closed. Sau thay đổi code, cần chạy lại các producer/consumer
liên quan trong cùng snapshot để có receipt phù hợp.

`domain_processing_exclusions.jsonl` lưu record/checksum gốc và lý do loại khỏi
queue; gate kiểm tra đủ partition candidate = queue + exclusions. Receipt ràng
buộc quyết định sớm với nguồn và code bằng checksum. Không xóa raw/candidate hoặc
lọc bớt nội dung Điều của B0. CLI không truyền `--provision-scope-dir` vẫn hỗ trợ
contract cũ, nhưng không có phân luồng sớm. Số mục giảm trong receipt chỉ chứng
minh giảm số việc xác minh, không phải kết quả benchmark hoặc đo thời gian/RAM
trên toàn corpus.

Sau khi hoàn tất review, tạo normative certificate rồi materialize graph của namespace
`expand`:

```bash
labor-law-materialize-graph \
  data/processed/expand/2026-09-04/offline \
  data/processed/graph/expand/2026-09-04 \
  2026-09-04 \
  --normative-gate data/processed/expand/2026-09-04/offline/normative_closure/normative_gate.json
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
  data/processed/expand/2026-09-04/offline \
  data/processed/graph/expand/demo/2026-09-04 \
  2026-09-04 \
  --demo-only
```

Chế độ này bỏ qua riêng `normative_gate.json`; vẫn kiểm tra trạng thái stage, snapshot,
catalog, manifest và checksum. Chỉ cạnh đủ `VERIFIED`, endpoint và provenance được ghi
vào graph; candidate, `UNKNOWN`, `CONFLICT` và cạnh thiếu căn cứ nằm trong ledger. Mọi
JSONL và `run.json` đều mang `demo_only=true`; `graph_role=DEMO_ONLY`,
và cạnh không đủ điều kiện làm benchmark gold.
Không dùng output này như normative graph. Lệnh từ chối ghi đè thư mục đang chứa graph
normative hoặc dữ liệu chưa được đánh dấu demo.

### Chốt corpus `expand` theo nguồn

Corpus không cần hoàn tất hai worksheet A/B. Chính sách
[`SOURCE_GROUNDED_CORPUS_V1`](docs/architecture/2026-10-01-source-grounded-corpus-gate.md)
giữ validator nguồn, identity/span/thời gian, checksum/lineage, exclusions và
acceptance ba domain. Review độc lập vẫn áp dụng cho nhãn benchmark/gold.

`CONTENT_VALIDATED` xác nhận integrity của pipeline, không xác nhận toàn bộ nội dung
đã đủ căn cứ pháp lý. Identity chưa phân giải, thiếu fulltext/cấu trúc và endpoint
chưa resolve nằm trong `source_findings` cùng output nguồn/checksum; chỉ phần hoặc
consumer liên quan chịu giới hạn. Lỗi checksum, lineage và binding vẫn chặn gate.
`UNKNOWN`/`CONFLICT` không được nâng nhãn hoặc vào normative retrieval chỉ vì gate
integrity đã qua.

Dựng gate nguồn mới bằng `labor-law-check-reconciliation`, với các stage active
và `--offline-acceptance-questions`, không truyền `--review-resolution`. Dựng
master từ gate đó bằng `labor-law-build-manual-review-master`. Các hàng deferred
hoặc còn `requires_user_decision=true` giữ nguyên và phải được ledger hóa cùng
bằng chứng đã loại khỏi consumer; không cần điền worksheet để làm sạch master.
Sau khi acceptance đạt, dùng:

```bash
labor-law-seal-corpus \
  data/processed/expand/2026-09-04/offline/reconciliation/final_gate.json \
  data/processed/expand/2026-09-04/offline/reconciliation/corpus_gate.json \
  data/processed/expand/2026-09-04/offline/manual_review/corpus_master.csv \
  data/processed/expand/2026-09-04/offline/reconciliation/closure_assessment.json \
  data/processed/expand/2026-09-04/offline/normative_closure \
  --project-root .
```

Các path gate/master/assessment ở trên là output cần tạo, không xác nhận chúng
đã tồn tại. Seal chạy lại validator hiện hành và bác ledger nếu identity đã
loại còn nằm trong projection normative. Certificate không cấp nhãn benchmark.
Giữ nguyên raw, packet A/B và receipt cũ; sửa producer chỉ cần kiểm tra và
rebuild output phụ thuộc, không tự sinh đợt review từng hàng.

### Đối soát packet và certificate lịch sử

`final_gate.json` là báo cáo tiền review và được giữ nguyên. Sau khi hai reviewer
hoàn tất worksheet, đối soát packet A/B:

```bash
labor-law-reconcile-review \
  data/processed/expand/2026-09-04/offline/manual_review/manual_review_master.csv \
  data/processed/expand/2026-09-04/offline/double_review/run.json \
  data/processed/expand/2026-09-04/offline/double_review/reviewer_A.csv \
  data/processed/expand/2026-09-04/offline/double_review/reviewer_B.csv \
  data/processed/expand/2026-09-04/offline/reconciliation/review_resolution \
  --project-root . \
  --decisions data/processed/expand/2026-09-04/offline/reconciliation/human_reconciliation.csv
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
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/processed/expand/2026-09-04/offline/source_coverage \
  --review-resolution data/processed/expand/2026-09-04/offline/reconciliation/review_resolution/review_resolution.jsonl
```

Truyền thêm `--source-coverage-dir data/processed/expand/2026-09-04/offline/source_coverage` cho gate hậu
review. Gate kiểm tra run manifest, checksums của report/outputs, hash source manifest, hash
resolution và việc `final_decision` khớp source support. Nếu stage chưa phản ánh quyết định, gate ghi
blocker và không thể seal.
Trong đường lịch sử, packet chưa hoàn tất không thể seal theo contract A/B.
QC theo nguyên nhân và ngân sách hữu hạn; không tự giao review toàn stratum.

Sau khi post-review gate không còn blocker ảnh hưởng normative, khóa tập câu hỏi
nghiệm thu và closure assessment kèm unresolved ledger (nếu còn `UNKNOWN` ngoài
normative path), rồi tạo chứng nhận riêng:

```bash
labor-law-seal-normative-snapshot \
  data/processed/expand/2026-09-04/offline/reconciliation/final_gate.json \
  data/processed/expand/2026-09-04/offline/reconciliation/review_resolution \
  data/processed/expand/2026-09-04/offline/reconciliation/post_review_gate.json \
  data/processed/expand/2026-09-04/offline/manual_review/post_review_master.csv \
  data/processed/expand/2026-09-04/offline/reconciliation/closure_assessment.json \
  data/processed/expand/2026-09-04/offline/normative_closure \
  --project-root .
```

Chứng nhận đặt `status=READY` sau khi kiểm tra nguồn và lineage; benchmark gold không phải
thuộc tính của corpus offline và không được tạo bởi bước seal. Materializer chuẩn mặc định yêu cầu chứng nhận tại
`data/processed/expand/2026-09-04/offline/normative_closure/normative_gate.json`; hash hoặc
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
Packet A/B hiện được giữ để audit lịch sử, không chặn corpus. Audit báo
`SOURCE_GROUNDED_CERTIFICATE_REQUIRED` khi chưa có chứng nhận nguồn/acceptance;
không yêu cầu hoàn tất reviewer B. Benchmark thuộc lifecycle riêng của
`evaluation` và vẫn cần review độc lập nhãn gold.

Khi xử lý packet lịch sử, reconciliation và mọi stage rebuild phải ghi vào thư mục output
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
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/processed/expand/2026-09-04/offline/identity \
  data/processed/expand/2026-09-04/offline/reconstruction \
  data/processed/expand/2026-09-04/offline/domain_scope \
  data/processed/expand/2026-09-04/offline/domain_boundary \
  data/processed/expand/2026-09-04/offline/logical_units \
  data/processed/expand/2026-09-04/offline/b0_articles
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
B0_DIR=data/processed/expand/2026-09-04/offline/b0_articles/your_new_run
INDEX_DIR=data/processed/expand/2026-09-04/indexes/b0/your_new_run
labor-law-build-metadata-index \
  "$B0_DIR/logical_retrieval_units.jsonl" \
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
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
`data/processed/expand/2026-09-04/indexes/b0/` và không lọc temporal; C1/P1 chỉ truyền
`eligible_row_ids` vào các index provision-level cùng row space sau temporal eligibility.
Dense manifest khóa model revision để truy vấn dùng đúng model:

```python
from labor_law_rag.retrieval import BM25Retriever, DenseRetriever

bm25 = BM25Retriever(
    "data/processed/expand/2026-09-04/indexes/b0/sparse",
    "data/processed/expand/2026-09-04/indexes/b0/metadata",
)
dense = DenseRetriever(
    "data/processed/expand/2026-09-04/indexes/b0/dense",
    "data/processed/expand/2026-09-04/indexes/b0/metadata",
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
    "data/processed/expand/2026-09-04/indexes/b0/metadata",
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

Chạy B0 từ câu hỏi đến context bằng index đã dựng. Cài extra `dense` trước khi dùng CLI.
Đặt `B0_INDEX_DIR` tới bộ index `expand` đã kiểm chứng; CLI bắt buộc truyền `--index-dir`,
không tự chọn bộ offline chưa kích hoạt. `--context-token-budget` cũng bắt buộc và chỉ dành
cho evidence context:

```bash
.venv/bin/python -m labor_law_rag.retrieval.b0_pipeline \
  "Điều 36 của Bộ luật 45/2019/QH14 quy định về đơn phương chấm dứt hợp đồng lao động như thế nào?" \
  --index-dir "$B0_INDEX_DIR" \
  --context-token-budget 4096 \
  --legal-as-of 2026-09-04
```

Tokenizer mặc định khóa revision `Qwen/Qwen3-8B-AWQ` tại
`4da05a8edb55c6046cce958586c33b61da07bb79`; reranker cố định
`BAAI/bge-reranker-v2-m3` tại `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, khởi tạo
`max_length=1024`, `batch_size=4`. Query compiler hiện dùng rule, regex và alias đã index; phần
chưa phân giải được nằm trong `unresolved_fields`. Ngày áp dụng và tình tiết đi vào `QueryPlan`
để audit và được giữ trong prompt sinh; B0 không dùng chúng để lọc retrieval. Selector duyệt
window theo thứ hạng, bỏ window có span đã được phủ và thêm nguyên window nếu vừa budget;
window khác của cùng Điều vẫn có thể được chọn. Budget không tính system prompt, câu hỏi hay
output; caller của generator phải dành chỗ riêng cho các phần đó. Kết quả kết thúc ở context,
không xác nhận đủ căn cứ hay sinh câu trả lời. Có thể truyền `--case-facts <file.json>` khi cần
bổ sung tình tiết caller.

API Python dùng cùng luồng và cho phép truyền tokenizer context đã nạp sẵn:

```python
import os

from labor_law_rag.retrieval.b0_pipeline import B0Pipeline

pipeline = B0Pipeline(
    os.environ["B0_INDEX_DIR"],
    context_token_budget=4096,
)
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
UNITS=data/processed/expand/2026-09-04/offline/logical_units/logical_retrieval_units.jsonl
CATALOG=data/processed/expand/2026-09-04/offline/catalog/expanded.json
INDEX=data/processed/expand/2026-09-04/indexes/c1/your_new_run

# Metadata/exact và BM25; provision_manifest.json ở trạng thái PREPARED.
labor-law-build-provision-indexes "$UNITS" "$CATALOG" "$INDEX" --prepare-only

# Chạy sau khi có môi trường phù hợp để dựng dense bằng model revision đã khóa.
labor-law-build-provision-indexes "$UNITS" "$CATALOG" "$INDEX" --finalize-only
```

Lệnh đầy đủ có thể chạy một lần nếu muốn dựng cả ba channel. Chọn run directory mới cho mỗi
lần dựng; lệnh từ chối ghi lên thư mục đã tồn tại. `SUCCEEDED` xác nhận đủ ba channel content
index và row/vector mapping. Applicability của từng provision version do temporal kiểm tra
theo truy vấn; trạng thái chạy index không thay thế kết quả đó.

Để dựng dense trên Kaggle GPU, chạy helper chuẩn bị input/notebook; token GitHub lấy từ `gh.env` (nằm
ngoài Git) và được nhúng vào notebook riêng tư; không dùng Kaggle Secrets, không đưa token vào lệnh:

```bash
.venv/bin/python scripts/kaggle_provision_index.py prepare \
  --input-dir /path/to/c1-input \
  --kernel-dir /path/to/c1-kernel \
  --source-local-git-sha "$(git rev-parse HEAD)" \
  --gh-env gh.env
```

Sau khi Kaggle trả `provision_c1_bundle.zip` và `kaggle_run_receipt.json`, giữ `input_manifest.json`,
`source_bundle.zip` và `code_snapshot.zip` cùng thư mục input rồi nhập vào một run directory mới:

```bash
UNITS=data/processed/expand/2026-09-04/offline/logical_units/logical_retrieval_units.jsonl
CATALOG=data/processed/expand/2026-09-04/offline/catalog/expanded.json
IMPORT_INDEX=data/processed/expand/2026-09-04/indexes/c1/gpu-import-2026-10-01
.venv/bin/python scripts/import_provision_kaggle.py \
  /path/to/provision_c1_bundle.zip \
  /path/to/kaggle_run_receipt.json \
  /path/to/c1-input/input_manifest.json \
  "$UNITS" "$CATALOG" "$IMPORT_INDEX"
```

Importer tạo lại metadata/BM25 local, giữ nguyên byte embeddings và row mapping từ Kaggle, rồi nạp
lại ba retriever. Bundle hoàn tất có `scope=CONTENT_INDEX`;
transfer receipt và bản manifest nguồn nằm ngoài bundle.

### Truy vấn C1 đến logical seed

CLI yêu cầu `--index-dir` tường minh. Lấy `c1_index_dir` và `graph_dir` từ
`data/manifests/expand/content_indexes_current.json`, rồi kiểm checksum/lineage của bundle
trong runtime Kaggle. Content pointer chọn artifact offline; nó không tự kích hoạt runtime.

C1 biên dịch câu hỏi theo issue, áp dụng temporal eligibility trước exact-reference, BM25 và dense,
hợp nhất tối đa 100 provision-version bằng weighted RRF `3:2:1`, rồi dùng reranker cố định. Có thể
truyền rules applicability đã được review để producer tạo receipt theo từng issue/version:

```bash
INDEX=/path/to/selected-c1-index
labor-law-retrieve-c1 \
  "Điều kiện chấm dứt hợp đồng lao động tại ngày 2026-09-04 là gì?" \
  --index-dir "$INDEX" \
  --legal-as-of 2026-09-04 \
  --applicability-rules /path/to/reviewed-applicability-rules.json
```

Có thể truyền receipt đã review thay rules bằng `--applicability-decisions`; hai cờ loại trừ nhau.
Hiệu lực thông thường được đánh giá từ interval đã xác minh hoặc assertion chính thức đã bind
cho đúng mốc query; không bắt người hỏi cung cấp policy hay biết Điều/Khoản. Trường hợp chuyển
tiếp cần policy có căn cứ, không suy từ interval thông thường. Khi không có version đủ điều kiện,
trả `INSUFFICIENT_EVIDENCE` mà không gọi encoder/reranker. Thời gian hoặc event facts cần thiết
chưa rõ được trả dưới dạng yêu cầu làm rõ. Producer chỉ áp dụng predicate đã review, không tự xác
minh nguồn pháp lý hay chứng nhận normative. `RETRIEVAL_COMPLETE` chỉ có nghĩa là đã xếp hạng được
logical candidates. Luồng này dừng tại `RERANKER`, chưa chạy graph expansion, evidence-set
selection, sinh câu trả lời hay xác nhận normative readiness. Schema receipt/rules và giới hạn
consumer nằm trong [`docs/architecture/2026-10-02-c1-full-pipeline-and-comparison.md`](docs/architecture/2026-10-02-c1-full-pipeline-and-comparison.md).

### C1 đầy đủ với graph hiện hành

`--mode full` nối tiếp RRF bằng typed graph expansion, kiểm eligibility từng endpoint,
reranker, evidence-set selection và `GeneratorContext`. Chạy lệnh này trong runtime Kaggle
đã đóng gói code/input; không nạp model hay toàn graph trên máy local:

```bash
labor-law-retrieve-c1 \
  "Khi nào công ty được chấm dứt hợp đồng lao động, có phải báo trước không?" \
  --index-dir /path/to/selected-c1-index \
  --mode full \
  --graph-dir /path/to/selected-content-graph \
  --graph-config configs/retrieval/c1_full.json \
  --context-token-budget 4096 \
  --legal-as-of 2026-09-04
```

Người hỏi không cần chỉ đích danh Điều/Khoản. Query compiler nhận diện vấn đề từ câu hỏi;
temporal owner xác định applicability từ proof và dữ liệu hiện có, hoặc yêu cầu làm rõ/abstain
khi chưa đủ căn cứ. CLI retrieval dừng tại `CONTEXT_PROJECTION`; `QAPipeline` và API gọi C1 ở
`mode=full`, rồi sinh claim, dựng citation từ corpus và kiểm chứng. API chỉ báo `ready` sau khi
graph khớp snapshot/logical units; health ghi mode cùng checksum graph/config. Graph có
`graph_role=CONTENT_QUERY_SCOPED`: temporal kiểm applicability theo truy vấn, còn graph kiểm
endpoint và proof của đường đi. Bước này không tạo benchmark gold.

## Source coverage

Đối soát coverage và nạp quyết định source gap đã khóa theo catalog:

```bash
labor-law-build-source-coverage \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/processed/expand/2026-09-04/offline/catalog/expanded.json \
  data/manifests/expand/augmented/official_sources_2026-09-04.json \
  data/processed/expand/2026-09-04/offline/source_coverage \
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
- Manifest dataset ngoài: `data/manifests/`.

Runtime được chọn và kiểm checksum qua `data/manifests/expand/runtime_current.json` khi pointer này tồn tại. Corpus/index/graph offline được chọn qua `data/manifests/expand/content_indexes_current.json`; code và phạm vi kiểm chứng đi kèm receipt của lần chạy.

### Xuất corpus cuối sang processed

```bash
labor-law-export-corpus . --snapshot 2026-09-04
labor-law-export-corpus . --snapshot 2026-09-04 --verify-only
```

Nếu chưa cài entry point mới, dùng `PYTHONPATH=src python -m labor_law_rag.corpus.export .`.
Output nằm tại `data/processed/expand/2026-09-04/offline/`: biểu diễn B0/C1,
phiên bản, interval, phạm vi, quan hệ đã xử lý, source manifest và run của producer.
`manifest.json` ghi ánh xạ nguồn, SHA-256, số bytes, counts và trạng thái producer.
Lệnh này kiểm tra output producer và ghi manifest ngay tại `data/processed/expand/2026-09-04/offline/`. `EXPORTED_VERIFIED` xác nhận tính toàn vẹn kỹ thuật; không cấp chứng nhận hiệu lực pháp lý hoặc quyền sử dụng benchmark gold.

Công bố cả index và graph trên cùng cây output:

```bash
rtk .venv/bin/python -m labor_law_rag.corpus.export . --all-completed
rtk .venv/bin/python -m labor_law_rag.corpus.export . --all-completed --verify-only
```

Consumer đọc trực tiếp `indexes/b0`, `indexes/c1` và `graph` dưới snapshot processed. Không copy sang một bản release, không lưu original manifest song song. Công bố lại sau thay đổi producer sẽ kiểm tra đầy đủ binding và cập nhật manifest tại chỗ. Receipt/config của lần chạy được giữ tại vị trí dùng thật, không sao chép sang một tầng evidence khác.

`excluded_artifacts` ghi các stage chưa hoàn tất. Packet review corpus cũ
là lịch sử audit (`LEGACY_CORPUS_REVIEW_NOT_REQUIRED`), không tạo việc chờ review hoặc
blocker export. `corpus_manual_review_required=false`: corpus không cần review thủ công
để xuất. Nhãn pháp lý và điều kiện benchmark/gold vẫn giữ theo bằng chứng tương ứng.
Raw artifact giữ tại `data/raw`; không xuất lại model weights hoặc benchmark chưa khóa.
Có thể truyền `--index-dir data/processed/expand/2026-09-04/indexes/b0`
hoặc đường dẫn tương ứng `c1` cho CLI retrieval; graph nằm ở thư mục `graph` cùng snapshot.

### Audit corpus active không dùng review thủ công

`labor-law-audit-offline-state --project-root .` mặc định kiểm tra integrity và manifest công bố,
không yêu cầu packet A/B, không báo chờ reviewer. Gate dựng lại trả `CONTENT_VALIDATED`
hoặc `BLOCKED_FOR_RECONCILIATION` theo lỗi toàn vẹn; finding căn cứ nguồn không tạo
nghĩa vụ review corpus. Chỉ thêm `--legacy-review-audit` khi muốn đọc packet lịch sử.
Các hướng dẫn tạo master/A/B và seal bằng review bên trên thuộc workflow lịch sử,
không phải các bước bắt buộc của pipeline corpus hiện hành.
Xem [chính sách corpus không review thủ công](docs/architecture/2026-10-03-corpus-without-manual-review.md).

## Web QA Lexi r9

Dựng gói code và notebook GPU worker bằng `rtk .venv/bin/python -m scripts.build_r9_web_demo`.
Gói cần manifest của r9 web assets hiện có. Notebook ghim SHA-256 của gói code sinh ra.
Cấu hình triển khai mặc định dùng Luna để tách ý hỏi.

Để chạy giao diện quản trị cục bộ, cài dependency bằng `rtk pnpm --dir admin_dashboard install --frozen-lockfile`
và chạy `rtk pnpm --dir admin_dashboard build`. Gateway phục vụ thư mục export `admin_dashboard/out`
ở `/admin/` khi chưa có bản sao ở `frontend/admin`.
