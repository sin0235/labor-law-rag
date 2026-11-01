# Chính sách temporal closure có phạm vi cho `expand`

## Quyết định

Tách hai quyết định. Finite reviewed-window là claim cho đúng version có source-content proof:
`coverage.effectivity_review = VERIFIED_QUERY_WINDOW`. Claim này phục vụ cửa sổ truy vấn đã xét,
không xác nhận lịch sử toàn văn bản và không sửa `valid_to`; nếu đầu mút chưa biết thì giữ
`end_bound_state = UNKNOWN`. Nó không cần chứng thư Action coverage. Chỉ `source_role =
NORMATIVE_DOCUMENT` được xét theo path này; `Văn bản hợp nhất` được phân loại
`CONSOLIDATED_TEXT` từ định danh document.

Action-closure là path riêng. Chỉ mở biên cho version khi chứng thư coverage khớp snapshot, nguồn
và artifact; version không nằm trong `affected_version_ids` hoặc unresolved scopes. `COMPLETE` chỉ
mô tả coverage hữu hạn đã khai báo, không chứng minh toàn bộ lịch sử sửa đổi. Không áp dụng blanket
veto lên mọi reconstruction path của VBHN; từng path phải theo predicate và provenance riêng.

Manifest không ghi timestamp riêng về thời điểm nguồn quan sát tình trạng; `observed_at` được lấy
từ `retrieved_at`, không phải ngày hiệu lực hoặc thời điểm nguồn quan sát pháp lý. Snapshot cutoff
là `2026-09-04`; các status assertion hiện mang thời điểm tải `2026-09-08` hoặc `2026-09-14`, đều
sau cutoff. Chúng không chứng minh trạng thái hồi cứu tại ngày 04/09.

## Bằng chứng replay

Hai raw official documents được kiểm tra theo SHA-256 cho thấy `effective_to` ở cấp document không
thể gán an toàn cho mọi version ở cấp Điều. Tại `129/2025/NĐ-CP`, locator Điều 80.2 có điều kiện
kết thúc; raw SHA-256 `39b13b2d6b22c70f16db329b4de42eda3738be04e294d0cddd2180255c5d1112`. Tại
`18/2025/TT-BYT`, locator Điều 4.2 trong nội dung ghi `2027-03-01` nhưng metadata `effective_to`
là `2027-02-28`; raw SHA-256
`124d03ba5cabe421c06571b40f658986c596c9293bb1083ad41c9b62db7cf1e8`. Sửa scoped partial expiry
giữ `valid_to = null` và `end_bound_state = UNKNOWN` cho các version bị ảnh hưởng; raw text và
metadata chính thức được giữ nguyên.

Ở reconstruction, 383 versions chuyển từ bounded sang partial-start/end-unknown: 359 từng bound
`2027-03-01`, 24 từng bound `2027-02-28`. Trong C1 content set có 19 version units của
`129/2025/NĐ-CP` bị tác động; 24 version của `18/2025/TT-BYT` không nằm trong content units.

Logical counts trước/sau: `OPEN_ENDED_VERIFIED` 2.732 → 2.703 (−29),
`PARTIAL_START_VERIFIED_END_UNKNOWN` 11.478 → 11.526 (+48),
`VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY` 12.335 → 12.316 (−19). Conflict 15, relation
temporal-unresolved 164 và start/end-unknown 27 giữ nguyên. Final run có 15.246
normative-temporal units và 9.539 finite reviewed-window candidates. Trong 26.587 provision content
units có 24.539 `NORMATIVE_DOCUMENT`, 1.987 `CONSOLIDATED_TEXT` và 61 `UNKNOWN`. Cả 1.987
consolidated units vẫn `PARTIAL_START_VERIFIED_END_UNKNOWN`, không normative-eligible trong replay
này. Logical proof mới có 26.526 verified; 61 record chưa mang proof mới nhưng giữ legacy verified
path, không phải nhãn lỗi hay gold.

Coverage có 77 documents: 13 `COMPLETE`, 64 `INCOMPLETE`, 127 verified Actions và 615 affected
versions (run trước ghi 546). Reconstruction giữ 110.702/110.702 source-content proofs; interval
counts cuối là 7.172 open-ended, 54.276 partial-start/end-unknown, 49.169 bounded. Semantic endpoint
projection của 115 source versions trong 164 relation summaries đổi ở 0 endpoint; stage relation
được giữ nguyên. Normative snapshot vẫn `NOT_READY`.

Retrieval projection đổi ở 48 dense windows. Bundle mới
`artifacts/indexes/expand/2026-09-04/c1/scoped-closure-2026-10-01` báo `SUCCEEDED`: 26.814 units,
26.823 vectors; giữ 26.775 vectors có projection trùng chính xác và encode lại 48 cửa sổ đổi, với
model revision `5617a9f61b028005a4858fdac845db406aefb181`. Mảng 26.775 vectors tái sử dụng được
xác nhận bitwise identical, mapping không đổi. Raw manifest, catalog, reviewer A/B, units cũ,
source-content cũ và bundle C1 cũ đều giữ nguyên SHA; bundle mới được tạo ở revision riêng.
Không dùng mạng hoặc Kaggle.

Kiểm thử cuối: 896 pytest pass và Ruff pass. Consumer cần mốc pháp lý thì hỏi lại bằng
`NEED_TIME_CLARIFICATION`; thiếu policy/effectivity evidence thì fail-closed bằng
`INSUFFICIENT_EVIDENCE`.

## Giới hạn

Replay không xác nhận status tại cutoff `2026-09-04`, không lấp 64 coverage chưa hoàn tất, không
chứng minh toàn bộ lịch sử VBHN/CHL và không cấp normative certificate. Finite window, Action
closure, temporal eligibility và normative acceptance là các quyết định riêng; mọi kết luận vẫn
phải gắn đúng version, artifact, checksum, locator, scope và mốc thời gian.
