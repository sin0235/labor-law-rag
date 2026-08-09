Cấu trúc repository

```text
TLCN/
├── benchmarks/                  # Gold benchmark, guideline và split được version hóa
├── configs/                     # Cấu hình pipeline và thí nghiệm
├── data/
│   ├── manifests/               # Inventory nguồn, checksum và corpus snapshot
│   ├── raw/                     # Dữ liệu gốc, không chỉnh sửa
│   ├── external/                # Dữ liệu bổ trợ từ nguồn bên ngoài
│   ├── interim/                 # Dữ liệu đang chuẩn hóa/phân tích
│   └── processed/               # Corpus, chunks và relations sẵn sàng sử dụng
├── docs/
│   ├── proposal/                # Đề cương, phạm vi và câu hỏi nghiên cứu
│   ├── architecture/            # ADR, thiết kế hệ thống và schema
│   ├── experiments/             # Thiết kế/thuyết minh thí nghiệm
│   └── references/
│       └── papers/              # Paper và tài liệu tham khảo phục vụ nghiên cứu
│           ├── pdf/             # Bản PDF nguồn
│           └── markdown/        # Bản trích xuất/chuyển ngữ để tra cứu
├── notebooks/                   # EDA và thử nghiệm có đánh số
├── scripts/                     # Điểm chạy cho các tác vụ offline/CLI
├── src/labor_law_rag/
│   ├── config/                  # Đọc và kiểm tra cấu hình
│   ├── ingestion/               # Nạp dữ liệu từ các nguồn
│   ├── parsing/                 # Tách cấu trúc điều/khoản/điểm
│   ├── cross_document/          # Trích xuất và duyệt liên kết văn bản
│   ├── temporal/                # Biểu diễn và suy luận hiệu lực
│   ├── chunking/                # Chiến lược phân đoạn văn bản
│   ├── indexing/                # Xây dựng các chỉ mục
│   ├── retrieval/               # Retrieval, filtering và reranking
│   ├── generation/              # Prompting, sinh đáp án và trích dẫn
│   ├── evaluation/              # Metrics và evaluation harness
│   └── api/                     # Giao diện phục vụ hệ thống
├── tests/
│   ├── unit/                    # Kiểm thử đơn vị
│   ├── integration/             # Kiểm thử pipeline
│   └── fixtures/                # Mẫu văn bản nhỏ dùng cho test
├── artifacts/
│   ├── indexes/                 # Chỉ mục sinh ra (không commit)
│   ├── models/                  # Model/checkpoint cục bộ (không commit)
│   ├── reports/                 # Báo cáo và hình biểu diễn tổng hợp
│   └── runs/                    # Config, metrics và prediction theo từng run
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## Thu thập raw artifact

Catalog `official_sources_pilot_2026-08-04.json` chỉ dùng smoke test. Catalog toàn diện
được dựng xác định từ snapshot bootstrap, các luật trụ cột và closure quan hệ pháp lý
hai chiều đến fixed point:

```bash
python -m pip install -e '.[acquisition]'
labor-law-build-catalog \
  configs/acquisition/labor_law_scope_2026-08-04.json \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json
```

Kiểm tra catalog mà không ghi dữ liệu:

```bash
labor-law-acquire validate \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json
```

Chạy toàn catalog hoặc một artifact:

```bash
labor-law-acquire run \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  --workers 4

labor-law-acquire run \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  --artifact vbpl-175027-record
```

Raw content được lưu bất biến trong `data/raw/`; provenance, checksum và trạng thái từng
lần tải được ghi vào `data/manifests/official_sources_<snapshot_cutoff>.json`. Báo cáo
coverage của snapshot hiện tại nằm tại
`data/manifests/official_sources_coverage_2026-08-04.json`. Hoàn tất raw acquisition không
đồng nghĩa corpus đã đạt legal-effect/delegation closure.

## Trích xuất source assertion

Chỉ chạy extraction sau khi manifest có một lượt xác nhận toàn catalog `SUCCEEDED`:

```bash
labor-law-extract-vbpl \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/manifests/official_sources_2026-08-04.json \
  data/interim/vbpl/2026-08-04
```

Đầu ra gồm document candidate, source assertion, reference assertion và attachment
assertion dạng JSONL. Các giá trị hiệu lực và quan hệ tại bước này vẫn là khẳng định từ
nguồn; extraction không merge identity hoặc nâng chúng thành evidence `VERIFIED`.

## Giải quyết document identity

Resolver chỉ gộp candidate khi số/ký hiệu, ngày ban hành, loại, cơ quan và tiêu đề cùng
trùng sau chuẩn hóa. Mọi collision khác được giữ thành candidate riêng trong conflict ledger:

```bash
labor-law-resolve-identity \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/interim/vbpl/2026-08-04 \
  data/interim/identity/2026-08-04
```

Đầu ra gồm document ID, alias VBPL, candidate alias từ artifact tĩnh và `identity_conflicts`.
`CANDIDATE_UNIQUE_NUMBER` là gợi ý đối soát, không phải alias hay legal evidence `VERIFIED`.

## Tách structure candidate

Từ fulltext VBPL đã kiểm chứng, parser tách node Điều/Khoản/Điểm và ngữ cảnh cha–con,
nhưng chưa khẳng định `provision_identity`, version hoặc hiệu lực:

```bash
labor-law-parse-structure \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/manifests/official_sources_2026-08-04.json \
  data/interim/identity/2026-08-04 \
  data/interim/structure/2026-08-04
```

Mỗi node có artifact/content hash và HTML locator. `NO_EMBEDDED_FULLTEXT` và
`NO_STRUCTURE` được xuất riêng trong `document_parse_status`, không bị bỏ qua.

## Relation candidate từ metadata VBPL

Reference metadata được resolve endpoint qua alias đã dựng, nhưng mã loại quan hệ nguồn vẫn
được giữ nguyên và toàn bộ edge là `CANDIDATE`:

```bash
labor-law-build-relation-candidates \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/interim/vbpl/2026-08-04 \
  data/interim/identity/2026-08-04 \
  data/interim/relations/2026-08-04
```

Endpoint chưa có artifact VBPL trong snapshot được ghi `UNRESOLVED_EXTERNAL_ALIAS`, không tự
map qua số/ký hiệu hoặc tiêu đề.

## Action và effectivity candidate

Context rule chỉ giữ câu trực tiếp sửa đổi, bãi bỏ, thay thế hoặc xác lập hiệu lực; các cách dùng
nghiệp vụ như “hồ sơ bổ sung”, “thuốc thay thế” và chú thích VBHN được loại khỏi luồng Action/
Effectivity này. Kết quả vẫn không tự tạo interval, version hay edge `VERIFIED`:

```bash
labor-law-extract-legal-candidates \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/interim/structure/2026-08-04 \
  data/interim/legal-candidates/2026-08-04
```

Mỗi candidate giữ source span, context, artifact và locator để reviewer phân xử target,
affected span và mốc pháp lý trước khi dùng cho reconstruction.

## Target candidate cho Action

Resolver ưu tiên số/ký hiệu chính xác trong source/ancestor context. Với `ADD`/`AMEND` không
nêu lại số văn bản, resolver chỉ fallback khi metadata chính thức VBPL thuộc nhóm “Văn bản bị
sửa đổi” (`referenceType=10`) quy về đúng một document đích; kết quả vẫn là candidate:

```bash
labor-law-resolve-action-targets \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/interim/legal-candidates/2026-08-04 \
  data/interim/identity/2026-08-04 \
  data/interim/action-targets/2026-08-04 \
  --relations-dir data/interim/relations/2026-08-04
```

## Hàng đợi adjudication và pilot

Tạo queue P0–P4, lấy mẫu pilot ổn định theo stratum và sinh template chưa có quyết định:

```bash
labor-law-adjudication build \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/interim/identity/2026-08-04 \
  data/interim/legal-candidates/2026-08-04 \
  data/interim/action-targets/2026-08-04 \
  data/interim/adjudication/2026-08-04 \
  --pilot-per-stratum 10
```

Reviewer có thể điền trực tiếp `pilot_review.csv` (có source context, metadata và link chính
thức của văn bản khẳng định/văn bản đích), sau đó kiểm tra contract và checksum:

```bash
labor-law-adjudication validate \
  data/interim/adjudication/2026-08-04/pilot_review_sample.jsonl \
  data/interim/adjudication/2026-08-04/pilot_review.csv \
  data/interim/adjudication/2026-08-04/adjudications.jsonl
```

`CORE_SOURCE_CANDIDATE` chỉ là bucket ưu tiên review, không phải `Tầng A`; mọi template
vẫn là `PENDING` và không được dùng làm version, interval hoặc evidence `VERIFIED`.

## Reconciliation quality gate

Gate kiểm tra checksum chain và luôn chặn tạo normative version, interval hoặc benchmark gold
khi còn candidate chưa được adjudicate:

```bash
labor-law-check-reconciliation \
  configs/acquisition/official_sources_comprehensive_2026-08-04.json \
  data/interim/identity/2026-08-04 \
  data/interim/structure/2026-08-04 \
  data/interim/relations/2026-08-04 \
  data/interim/legal-candidates/2026-08-04 \
  data/interim/action-targets/2026-08-04 \
  data/interim/reconciliation/2026-08-04/readiness.json
```

## Temporal hóa relation đã xác minh

Với snapshot local hiện tại, dùng `data/interim/CURRENT_RUNS.json` làm con trỏ tới chain mới nhất;
không chọn run chỉ dựa trên số version trong tên thư mục.

Batch review schema v3 khóa cả queue nguồn, artifact nguồn và endpoint. Candidate đã review nhưng
chưa có căn cứ trực tiếp vẫn giữ `UNKNOWN`:

```bash
labor-law-review-domain-relations \
  configs/acquisition/official_sources_comprehensive_2026-08-04-v3.json \
  data/interim/identity/2026-08-04-v4 \
  data/interim/relations/2026-08-04-v4 \
  data/interim/reconstruction/2026-08-04-v8 \
  data/interim/transition-promotion/2026-08-04-v11 \
  data/interim/domain-scope/2026-08-04-v14 \
  data/interim/domain-relations/2026-08-04-v27 \
  --source-manifest \
    data/manifests/official_sources_2026-08-04-v2/official_sources_2026-08-04.json \
  --review-decisions configs/reconciliation/domain_relation_reviews_2026-08-04-v2.json \
  --review-source-queue \
    data/interim/domain-relations/2026-08-04-v22/priority_relation_review_queue.jsonl
```

Stage này phân loại mỗi relation đúng một lần. Chỉ `REFERENCES` hoặc
`DETAILS_OR_GUIDES` có interval nguồn `KNOWN/KNOWN` mới vào graph; relation causal chỉ đi qua
`legislative_action`, còn `UNKNOWN`/`CONFLICT` luôn fail-closed:

```bash
labor-law-build-relation-intervals \
  configs/acquisition/official_sources_comprehensive_2026-08-04-v3.json \
  data/interim/domain-relations/2026-08-04-v27 \
  data/interim/reconstruction/2026-08-04-v8 \
  data/interim/transition-promotion/2026-08-04-v11 \
  data/interim/domain-scope/2026-08-04-v14 \
  data/interim/domain-boundary/2026-08-04-v15 \
  data/interim/relation-intervals/2026-08-04-v7 \
  --review-decisions configs/reconciliation/relation_temporal_reviews_2026-08-04.json \
  --source-manifest \
    data/manifests/official_sources_2026-08-04-v2/official_sources_2026-08-04.json
```

`relation_interval_decisions.jsonl` là partition đầy đủ; chỉ
`normative_domain_relations.jsonl` được phép cấp edge cho normative graph. Review không tìm được
căn cứ trực tiếp vẫn giữ interval `UNKNOWN` và không đủ điều kiện graph/gold.

Chỉ có một bảng người dùng cần mở:
`artifacts/reports/manual_review_master_2026-08-04-v2.csv`. Bảng này hợp nhất conflict Action,
relation source, end-bound và relation temporal; mỗi dòng tự mang checksum bundle và provenance.
Chỉ review dòng `requires_user_decision=true` theo thứ tự `CRITICAL`, `HIGH`, rồi `NORMAL`, sau đó
điền `final_decision`, `decision_basis` và `decided_at`. Các dòng `AUDITED` hoặc `DEFERRED` chỉ để
đối soát, không yêu cầu quyết định. Không dùng worksheet như normative evidence trước khi quyết
định được nạp lại và xác minh.

```bash
labor-law-build-manual-review-master \
  artifacts/reports/reconciliation_2026-08-04-v32.json \
  artifacts/reports/manual_review_master_2026-08-04-v2.csv
```
