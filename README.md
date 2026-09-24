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
  data/interim/<baseline-or-expand>/catalog/2026-09-04/seed.json

labor-law-acquire validate \
  data/interim/<baseline-or-expand>/catalog/2026-09-04/seed.json

labor-law-acquire run \
  data/interim/catalog/2026-09-04/seed.json \
  --workers 4

labor-law-build-catalog expand \
  data/interim/<baseline-or-expand>/catalog/2026-09-04/seed.json \
  data/interim/<baseline-or-expand>/relations/verified_relation_queue.json \
  data/interim/<baseline-or-expand>/catalog/2026-09-04/expanded.json
```

Tên output được khóa: `seed.json` cho SEED và `expanded.json` cho EXPANDED. Mọi lần ghi đè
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

## Source coverage

Đối soát coverage và nạp quyết định source gap đã khóa theo catalog:

```bash
labor-law-build-source-coverage \
  configs/acquisition/labor_law_scope_2026-09-04.json \
  data/interim/<baseline-or-expand>/catalog/2026-09-04/seed.json \
  data/manifests/<baseline-or-expand>/official_sources_2026-09-04.json \
  data/interim/<baseline-or-expand>/source_coverage/2026-09-04 \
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

- Proposal: `docs/proposal/Research_Proposal_TLCN_RAG_Luat_Lao_Dong_Non_official.md`.
- Thiết kế và kế hoạch nội bộ: `docs/architecture/` và `docs/superpowers/plans/`.
- Manifest dataset ngoài: `data/manifests/`.

## Dense index B0 trên Kaggle

Builder `labor-law-build-dense-index` tạo embedding BGE-M3 cho B0 windows và lưu ma trận
`float32`, row mapping cùng `dense_manifest.json`. Lệnh từ chối input sai checksum, snapshot,
namespace hoặc coverage. `labor-law-verify-dense-index` kiểm tra checksum, shape, chuẩn hóa,
mapping và Git commit sau khi artifact được tải về. Model revision và giới hạn 8192 token được
cố định trong manifest; GPU OOM làm batch giảm từ 4 xuống 2 rồi 1, không rút ngắn văn bản.

Sau khi builder B0 hoàn tất, lấy tên file JSONL windows và coverage report từ output của bước đó.
Kaggle API CLI đọc token hiện có ở `~/.kaggle/access_token`; không đưa token vào lệnh, notebook,
metadata hay Git. Dùng slug Kaggle của tài khoản đang đăng nhập:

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
