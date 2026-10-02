# Phân loại domain theo chức năng nguồn

Ngày: 02/10/2026. Phạm vi: namespace `expand`, snapshot `2026-09-04`.
Trạng thái: đang triển khai và kiểm chứng; chưa thay bundle C1 active.

## Vấn đề

Snapshot active có 4.106 provision chưa phân loại domain trong 112.659 provision.
Thiếu từ khóa trong classifier không đồng nghĩa với thiếu nguồn chính thức hoặc
không xác định được hiệu lực pháp luật. Kiểm tra nguồn cho thấy phần lớn nhóm này
có nội dung và binding nguồn đã được xác minh.

Preview V4 giảm còn 843 `UNKNOWN`, nhưng phát hiện nhánh loại theo tiêu đề toàn
văn bản đã phủ quyết chức năng cục bộ. Văn bản xử phạt hỗn hợp có nhắc lao động
đi nước ngoài vẫn chứa các Điều về giao kết HĐLĐ trong nước và đóng BHXH/BHTN.
Các Điều đó không được loại chỉ vì tiêu đề chứa một chủ đề ngoài phạm vi.
Ngược lại, từ “quyền và nghĩa vụ” trong Điều về quản trị công ty không tự chứng
minh quyền hoặc nghĩa vụ trong quan hệ lao động.

Ledger đề xuất được dùng để tìm bất đồng và đối chứng với nguồn. Nó không phải
ground truth và không được nhập nguyên nhãn để làm giảm số `UNKNOWN`.

## Quyết định triển khai

Sửa tại `cross_document.domain_scope`, nơi sở hữu phân loại phạm vi. Chức năng
tác nghiệp của provision và ngữ cảnh nguồn gần nhất được xét trước nhãn chủ đề
toàn văn bản. Ngữ cảnh lấy từ heading và nội dung trực tiếp của cây cấu trúc
cùng artifact; không dùng version gộp của parent để truyền nội dung sibling.

Bổ sung input căn cứ chức năng cho stage hiện có. Mỗi record gắn provision,
artifact, checksum nguồn, mã chức năng kín và các node hỗ trợ có quote nguyên
trường nguồn. Node hỗ trợ phải là chính target, ancestor hoặc descendant trong
cùng cây nguồn theo vai trò khai báo. Descendant có thể chứng minh membership
của aggregate, nhưng không truyền membership đó sang child hay sibling khác.
Mã chức năng quyết định domain; không nhận một nhãn IN/OUT tùy ý thay thế mã.

Input được bind với catalog và output cấu trúc. Raw artifact được lấy từ
official source manifest có checksum khớp run cấu trúc, không lấy catalog specs
làm bản ghi artifact đã tải. Binding theo checksum nội dung cho phép cùng input
được chạy từ checkout khác mà không thay lineage. ID trùng, mã không hợp lệ,
checksum cũ, quote hoặc locator không khớp, node khác nguồn hay quan hệ cây sai
phải bị từ chối. Trạng thái nguồn `UNKNOWN`/`CONFLICT` không được giải tỏa bằng
input này. Các quyết định được áp trước khi dựng lại tập eligible và output
phụ thuộc; output cũ được bảo toàn để đối chiếu.

Nếu provision có reconstructed source versions, mọi version được consumer lấy
theo provision đó phải có source proof khớp artifact và checksum của fact.
Thiếu hoặc khác binding phải bị từ chối; không truyền nhãn của một source
snapshot sang nội dung nguồn khác. Promoted Action-derived versions tiếp tục
được phân loại độc lập theo nội dung tại owner hiện có.

Điều kiện về tuổi hoặc số năm đã đóng để hưởng một chế độ hưu trí riêng biệt
khác với nghĩa vụ đóng, tham gia hoặc chốt BHXH của người lao động và người sử
dụng lao động. Classifier xét đúng nhánh nguồn tác nghiệp để phân biệt hai chức
năng này; tiêu đề văn bản không tự quyết định toàn bộ các provision bên trong.

## Ranh giới suy luận

Đây là phân loại phạm vi khoa học và truy hồi, không phải review pháp lý,
quyết định applicability cho query, promotion Action hoặc chứng nhận benchmark
gold. Không đổi nội dung version, hiệu lực, source provenance hay trạng thái
pháp lý. Membership domain vẫn phải đi qua eligibility theo issue, thời gian
và case facts ở C1.

Node cấu trúc thuần heading được giữ làm ngữ cảnh hỗ trợ. Heading tác nghiệp
có nguồn chính thức nhưng chưa có reconstructed version là coverage gap ở
khâu dựng version; không gọi đó là thiếu raw và không tạo version hoặc hiệu
lực giả để lấp gap.

Ba domain và định nghĩa B0/C1/P1 giữ nguyên. B0 đóng băng cần dùng cùng corpus
nguồn đã sửa trước khi đưa ra so sánh chính thức. Rebuild và smoke C1 chứng minh
đường truy hồi tới reranker; không chứng minh graph expansion, generation hay
QA cuối, và không thay trạng thái `NOT_CERTIFIED` bằng nhãn chứng nhận.

## Kiểm chứng và công bố

Chỉ công bố stage mới sau khi kiểm tra các nhãn thay đổi với chức năng nguồn,
chạy test và Ruff liên quan, xác minh checksum producer/consumer và bảo toàn
artifact cũ. Consumer được rebuild theo lineage mới; không sửa tay hash hoặc
default trỏ vào output chưa hoàn tất. Số lượng cuối, receipt, bundle và smoke
sẽ được bổ sung sau khi các bước kiểm chứng hoàn tất.

Input cuối gồm 1.245 fact, phủ đủ 843 trường hợp `UNKNOWN` của preview V4.
Strict loader kiểm tra toàn bộ fact với reconstruction, cấu trúc và manifest
active; input được lưu tại
`data/interim/expand/domain_scope/2026-09-04/binary_source_function_facts_2026-10-02_v1.json`,
SHA-256 `3ab7dd3c66b8b579c5de611a02df2785f862192ab13a1d334f5c9c035bc247ba`.
Coverage này là coverage input, chưa phải kết quả phân loại toàn corpus.

Code đã qua 140 test trực tiếp về scope và consumer. Lượt toàn suite trong
worktree có 982 test pass; một test catalog thiếu bootstrap parquet đã ignore.
Chạy lại riêng test đó từ checkout gốc với cùng code và config thì pass.
Ruff toàn repository pass. 156 file được bảo toàn vẫn khớp checksum trước rebuild.

Ngày 02/10/2026, Trần Phúc Toàn chấp nhận giữ 170 provision `UNKNOWN` của
preview V5 và dừng phân loại thêm để đưa consumer vào chạy. Stage scope đã
`SUCCEEDED`: 14.524 `HDLD_LIFECYCLE`, 6.259 `BHXH_HDLD`, 3.030
`BHTN_TERMINATION`, 88.676 `OUT_OF_SCOPE` và 170 `UNKNOWN`, tổng 112.659.
Các provision chưa xác định giữ `labor_domain_eligible=False`, được ghi trong
ledger loại trừ và không đưa vào tập truy hồi. Đây là chấp nhận coverage gap
cục bộ; không đổi nhãn thành IN/OUT, không nới điều kiện hiệu lực hoặc applicability.
Gate vận hành dùng đúng danh sách 170 ID cùng checksum của preview đã duyệt,
thay cho yêu cầu số lượng `UNKNOWN` bằng 0. Trường `domain_function_code`
được đối chiếu với 1.245 fact đã qua strict loader trước khi consumer chạy.

Scope V5 được sao chép nguyên byte sang revision `binary_scope_2026-10-01`.
Bốn consumer domain relations, domain boundary, relation intervals và logical
units đều `SUCCEEDED`. Logical units có 23.739 đơn vị; checksum file là
`759548ed7802c07bfb8374a55a81cb05f7ba67a6feb397111af1927400d54f5e`.
Đối chiếu source entity với version/provision xác nhận không có unit thuộc
170 ID đã loại trừ. Receipt tổng hợp tại
`tmp/domain_binary_scope_2026-10-01/scope_reuse_consumers_receipt.json`, checksum
`b225e575b2f3d7fcc4e418ad452d72843659404f98120dbde91fba763a34d56b`.
156 file được bảo toàn vẫn khớp checksum. Relation intervals giữ 239 mục trong
review queue; domain boundary giữ 32 interval `UNKNOWN_END_BOUND`. Các gap
pháp lý này được giữ ở đúng consumer, không được chuyển thành căn cứ đã xác minh.

Notebook Kaggle C1 version 9 chạy trực tiếp code snapshot đã xác minh, không
phụ thuộc GitHub clone hoặc Kaggle Add-ons/Secrets. Job đã `SUCCEEDED` trên
Tesla T4; import vào `artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01`
hoàn tất với 23.739 units và 23.740 vectors. Manifest mới có checksum
`b0d8ef896b0d13eb67ab5d7ac142aa7f64492e7a0f84482e351a7d79bc76a7c4`.
Kiểm tra độc lập xác nhận checksum cả ba kênh, ma trận `(23740, 1024)` hữu hạn
và chuẩn hóa L2, lineage trỏ đúng logical units mới, 156 file cũ không đổi.
Index vẫn là `CONTENT_INDEX` / `NOT_CERTIFIED`.

Default C1 và ví dụ README đã trỏ vào index mới. 22 test pipeline và Ruff
liên quan pass. Smoke dùng câu hỏi thời hạn báo trước theo Điều 35 Bộ luật
Lao động 45/2019, ngày xét 04/09/2026, hoàn tất đến reranker: 8.835 units
đủ điều kiện, mỗi kênh trả 100 candidates, RRF và reranker đều giữ 100.
Report tại `tmp/domain_binary_scope_2026-10-01/c1_binary_scope_pipeline_smoke_2026-10-02.json`;
model và reranker giữ đúng revision đã khóa. Đây là `SEED_RETRIEVAL`, chưa
bao gồm graph expansion, evidence-set selector hoặc generation.

B0 chịu ảnh hưởng vì input logical units và scope actions cũ khác revision mới.
Corpus B0 đã được dựng lại ở `b0_articles/2026-09-04/binary-scope-2026-10-01`:
5.020 Điều, 6.234 windows, input logical units đúng checksum `759548ed…` ở trên.
Metadata và BM25 mới đã hoàn tất. Coverage ledger giữ 2.655 source versions
không có Điều tổ tiên và 4 Action ngoài phạm vi Điều; không đổi định nghĩa B0
để xóa chênh lệch cấu trúc này. Dense tái sử dụng 5.667 vectors có text/model pin
khớp và mã hóa riêng 567 windows bằng GPU FP16 trước khi kiểm tra index cuối.

Dense B0 đã hoàn tất: kernel riêng
`phctontrn/tlcn-b0-dense-delta-v5-2026-10-02/1` mã hóa 567 windows trên Tesla T4
với FP16 thực tế; receipt GPU có checksum
`26249417e5c93847c3d1319870515e88c82c5ef622acadacf7945987e3382cbf`.
Notebook gọi worker bằng `runpy` trong cùng tiến trình và tắt progress bar;
job mới hoàn tất sau khoảng hai phút, thay cho phiên cũ dừng log khi nạp weights.
Không thay model, input hay tham số embedding để xử lý sự cố này.

Owner builder ghép 5.667 vectors tái sử dụng và 567 vectors mới, chuẩn hóa lại
đủ 6.234 windows. Manifest dense cuối có checksum
`85922329735ad736a6657a8cec68495bbd1d3b9ce1f36233632fda7fb3b843b5`;
ma trận có checksum
`b99b858781ad56c893ee922c2f7289dba266f4d2a2ac636be69ed34301624d03`.
Root kiểm tra độc lập checksum input/output, mapping toàn bộ units, shape
`(6234, 1024)`, giá trị hữu hạn và chuẩn hóa L2: pass. Receipt
`dense/mixed_vector_provenance_receipt.json` ghi riêng runtime GPU và runtime
CPU dùng để ghép; không trình bày toàn bộ vectors là được encode mới.

Default B0 và ví dụ README trỏ vào index `binary-scope-2026-10-01`.
Smoke đầu tiên phát hiện reader chỉ nhận key `input_manifest.json`, trong khi
B0 builder ghi key theo tên file bundle thực tế. Sửa tại `retrieval/dense.py`:
nhận đúng một bundle lineage, kiểm tra basename/checksum và dùng validator
của B0 builder; giữ binding checksum run/coverage, từ chối schema trộn lẫn,
và giữ cơ chế canonical corpus có hash trùng cho index đã tải về.
22 test B0 pipeline/retrieval/channel pass; Ruff check và format pass.
Regression kiểm tra tên bundle tùy ý và run/coverage checksum sai.

Smoke B0 sau bản sửa hoàn tất với model thật trên CPU (`RETRIEVAL_COMPLETE`):
exact-reference, dense và BM25 mỗi kênh trả 100 Điều khác nhau; RRF giữ 100
Điều; reranker chấm 128 windows và trả 100 Điều. Context `READY`, gồm 11 Điều,
4.051/4.096 token được đếm bằng tokenizer Qwen3 đã khóa revision. Runtime
437,58 giây; 156 file được bảo toàn vẫn khớp checksum. Report tại
`tmp/domain_binary_scope_2026-10-01/b0_binary_scope_pipeline_smoke_2026-10-02.json`.
B0 và C1 hiện dùng default index mới; công việc rebuild và nối pipeline trong
phạm vi này đã hoàn tất. Không suy từ smoke một câu hỏi thành chất lượng
benchmark hay chứng nhận toàn corpus. Phiên B0 GPU cũ đã `CANCEL_ACKNOWLEDGED`.
