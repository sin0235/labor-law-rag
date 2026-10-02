# Nối C1 đầy đủ và khóa đầu vào so sánh B0–C1

## Phạm vi được giao

Nối QueryPlan → eligibility từng issue → ba kênh → RRF → graph → reranker
→ chọn tập evidence → GeneratorContext có budget → generator chung → citation
và verifier. B0 giữ retrieval cấp Điều, không nhận graph hoặc metadata temporal
trong prompt. Giữ model pins, candidate budget 100 và evidence token budget
chung giữa các hệ thống. Không thay split, gold hoặc metric chính.

## Giải quyết hai xung đột

Graph/evidence upstream hiện dựa vào nhãn eligibility offline và corpus certificate.
C1 đã có quyết định áp dụng theo query cùng SOURCE_CONTENT_VERIFIED. Không
đổi nhãn corpus để hai module khớp nhau. Graph nội dung có role riêng
`CONTENT_QUERY_SCOPED`; nó giữ status gốc và bind checksum inputs/outputs.
Receipt được temporal owner xác minh, bind QueryPlan và logical units, quyết
định endpoint theo từng issue/mốc thời gian. Chỉ semantic edge đã VERIFIED,
có nguồn và căn cứ thời gian hợp lệ được mở rộng. Structural navigation dùng
status riêng SOURCE_BOUND_STRUCTURAL, replay exact parent/document/artifact/locator
và giữ nguyên nhãn CANDIDATE của parser; nó không phải xác minh legal relation. Chứng minh nguồn nội dung
được tách khỏi chứng nhận version/hiệu lực. UNKNOWN/CONFLICT không được nâng
nhãn bằng adapter. Corpus NOT_CERTIFIED không thành chứng nhận toàn corpus
khi một query có evidence đủ điều kiện.

Contract QA v1 từ upstream vẫn DRAFT và có năm trường/status khác proposal.
Runtime QA giữ output contract của proposal, không âm thầm sửa qa.v1 hoặc
biến fixture thành benchmark gold. Canonical citation được dựng từ corpus;
generator không tự viết citation. Model chỉ nhận projection context, không
nhận gold, expected, receipt hay metadata audit có thể gây leakage.

## Khóa và đối soát benchmark

Report coverage 01/10 được giữ nguyên làm lịch sử. Binding logical-units cũ
trong report không được tái sử dụng cho corpus/index revision mới. Freeze
manifest phải bind cùng query/gold/evidence, source snapshot, index triplet
và model/budget của B0/C1. Gold review độc lập với source corpus seal.

Coverage ledger được join tới các entity/evidence/path của từng query trước
khi diễn giải metric. Chênh lệch cấp Điều/provision không tự động là blocker,
và không được xóa case thiếu coverage để tạo một intersection benchmark dễ
hơn. Phân biệt binding sai, thiếu mapping, coverage gap và ảnh hưởng tới case.
Khi chưa có gold đã review, triển khai freeze/join vẫn chạy được nhưng metric
chính thức giữ NOT_COMPUTED; fixture chỉ dùng để kiểm tra phần mềm.

Kiểm tra metadata hiện hành cho thấy B0 và C1 có alias khác nhau do coverage
cấp Điều/provision. Một probe theo tên văn bản ngoài phạm vi Điều tạo ref ở
C1 nhưng không tạo ref ở B0. Vì vậy harness khóa map alias chung từ metadata
của cả hai đã kiểm checksum, rồi truyền cùng map vào query compiler. Map chỉ
phục vụ nhận diện câu hỏi; không thêm record vào index B0 hoặc cung cấp gold.
Graph mở rộng tập ứng viên có giới hạn riêng trước khi admission toàn cục;
không để 100 seed khóa hết chỗ của endpoint graph. Admission ưu tiên nhóm
path nguyên vẹn có thêm vai trò bắt buộc rồi mới bổ sung seed còn lại.
Chỉ tối đa 100 provision versions được đưa vào reranker trên toàn bộ issues.

Với truy vấn có tường minh văn bản hoặc đường dẫn Điều/Khoản/Điểm, seed chỉ
nhận vai trò `DIRECT_RULE` khi metadata nguồn của nó khớp số hiệu văn bản và
đường dẫn được hỏi; tham chiếu tới node cha khớp các node hậu duệ cùng nhánh.
Proof role giữ tham chiếu đã phân giải để replay. Seed không khớp vẫn có thể
được chấm/rà soát như ứng viên, nhưng không được tính là căn cứ trực tiếp của
issue đó.

Selector dùng reranker để phân biệt mức liên quan giữa các evidence có cùng
mức tăng coverage bắt buộc. Token budget là ràng buộc cứng; lượng token chỉ
dùng phân xử khi điểm coverage và độ liên quan bằng nhau. Điều chỉnh này sửa
một lỗi quan sát được ở smoke thật: với issue hỏi điểm a khoản 1 Điều 36 Luật
45/2019, cách tối đa hóa coverage gain/token chọn mảnh “Nghề đào tạo;” (9 token,
điểm reranker `-0.544`) thay cho ứng viên Điều 36 có điểm `3.375` và nội dung
392 ký tự. Hai ứng viên đều lấp cùng vai trò `DIRECT_RULE`; tỷ lệ gain/token
đã ưu tiên mảnh ngắn ngoài mục tiêu. Vì vậy, điểm reranker phá hòa trước chi
phí token, trong khi ngân sách và tập candidate vẫn giữ nguyên.

Với HISTORY, version đủ điều kiện do giao khoảng thời gian không chứng minh
cả khoảng hỏi. Temporal owner chiếu các đoạn có căn cứ vào query window;
graph path phải có giao thời gian chung. Selector kiểm coverage theo vai trò
và đoạn thời gian; generator nhận các đoạn áp dụng gắn đúng issue/version.
Khoảng trống được báo rõ, không tự mở biên UNKNOWN để lấp coverage.

Hai pipeline vẫn phải tạo cùng QueryPlan SHA. Mỗi kết quả ghi checksum map
alias thực dùng để phát hiện cấu hình lệch khỏi freeze.

## Kiểm chứng

Pytest ưu tiên `src/` trong checkout đang kiểm tra, trước package đã cài ở
môi trường. Điều này tránh kiểm nhầm implementation từ một editable checkout khác.
Kiểm tra compiler/B0 sau khi thêm alias chung: 72 test pass và Ruff pass.

Backend NLI cố định tại `MoritzLaurer/mDeBERTa-v3-base-mnli-xnli`, revision
`8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c`. Smoke CPU dùng FP32 đã chạy hai
cặp chẩn đoán tiếng Việt, nhận entailment 0,998978 và contradiction 0,999253.
Đây là kiểm tra thực thi, không phải gold hay bằng chứng hiệu chuẩn ngưỡng.
Receipt nằm trong `tmp/domain_binary_scope_2026-10-01/c1_full_pipeline_2026-10-02/`.

Smoke C1 dùng index hiện hành và graph r3 đã chạy đủ ba kênh, RRF và
reranker thật trên 100 candidates. Lần đầu phát hiện adapter so nhầm hash
nội dung nguồn với hash retrieval_text có header; runtime hiện kiểm riêng
hai hash và không thay nhãn nguồn. Graph r3 có 23.435 version với source
proof; kiểm tra toàn bộ không có hash sai hoặc thiếu.

Qwen đã chạy thật trên T4 bằng snapshot code kiểm checksum; không dùng
Secrets, clone GitHub hoặc credential để chạy snapshot. Output thực tế có
claims hợp lệ và marker abstain rỗng; parser xem marker rỗng là vắng mặt,
vẫn từ chối marker sai kiểu hoặc abstain thật kèm claims. Cùng claim đó, NLI
chỉ nhận body trả neutral vì thiếu danh tính Điều/văn bản có trong claim.
Thêm document_number/title/locator đã bind từ corpus vào context của mọi
cửa sổ NLI cho entailment 0,946720 trong QA replay, vượt ngưỡng chẩn đoán hiện hành; không
sửa claim hoặc hạ ngưỡng. Receipt FAIL cũ được giữ lại. Backend diagnostic
không phải lượt QA full hoặc benchmark gold.

Đã kiểm checksum 156 artifact bảo vệ: không thay đổi. B0 vẫn bind cùng
logical-units revision với C1, nên không cần rebuild corpus hoặc dense B0.
Không coi test fixture hoặc smoke backend là nghiệm thu pháp lý.

Kiểm tra độc lập tại root: toàn bộ `tests` và test harness comparison đạt
1.097 test; regression graph đạt 7 test. Ruff toàn repo và kiểm tra
format 25 file liên quan đạt. Phần metric chính thức chưa chạy vì chưa có
query/gold/evidence cùng receipt review đã đóng băng; không thay bằng nhãn
tự sinh hoặc loại các query thiếu coverage.

Replay sau sửa giữ nguyên 100 candidates và điểm reranker thật; kiểm tra lại
admission xác nhận cùng tập entity. Selector chọn đúng điểm a khoản 1 Điều 36,
102/4.096 token, và context bằng hoàn toàn context của lần Qwen T4 đã lưu.
QA replay dùng nguyên output Qwen đó và NLI FP32 thật đạt ANSWERED/PASS;
đây là kiểm chứng handoff, không phải lần chạy Qwen mới hoặc benchmark.
Receipt QA: `tmp/c1_generation_smoke_2026-10-02/full_context_qa_cpu_receipt.json`,
SHA256 `f502cb1b78f5b4758c0ae613f74fc9162c7a1bf6c555b284989137dd50f72e7a`.

Replay còn phát hiện issue binding của graph bị suy từ primary role. Trong
content mode, binding nay theo issue đã kiểm eligibility; candidate không có
role hoặc chỉ mang required role phụ vẫn giữ issue, không nhận DIRECT_RULE
để hợp thức hóa coverage. Producer và packet replay dùng cùng quy tắc;
legacy graph giữ behavior cũ.
