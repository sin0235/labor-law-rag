# Nghiệm thu bước 5 — evaluator evidence cuối và QA

Ngày 16/10/2026. Đạt cổng phần mềm của bước 5 trên fixture tổng hợp.
Contract: [evidence-qa-evaluation.v1](2026-10-16-evidence-qa-evaluation-v1.md).

## Sản phẩm

- `evaluation/qa_projection.py`: chiếu receipt B0/C1, giữ source/version/unit,
  provenance, binding riêng theo issue/role/time, path có thứ tự, claims và trace.
  Nhãn review gắn hash với response/trace **và context/packet nguồn**.
- `evaluation/qa_metrics.py`: alternative evidence sets trong budget, span/role/path/
  temporal coverage; claim support/correctness, completeness, citation, decision;
  giữ retrieval @k bằng adapter explicit Article mapping. Path bắt buộc còn thiếu
  không được tính là complete evidence. Correctness lấy từ nhãn độc lập, không từ NLI.
- `evaluation/qa_evaluation.py`: thực thi QAPipeline với retrieval đã khóa, hoặc replay
  receipt; ghi mọi output và execution ledger trước khi mở/hash gold. Lỗi từng query
  vẫn có record. Case thiếu gold/mapping báo NOT_COMPUTED với mẫu số đủ điều kiện.
- Paired B0/C1 kiểm QueryPlan, metadata model/NLI, token budget và policy tương ứng.
  Chấm recall yêu cầu/citation còn kiểm bộ yêu cầu độc lập chung. B0 vẫn context phẳng.
- CLI `python -m labor_law_rag.evaluation.qa_evaluation` và entry point
  `labor-law-evaluate-qa` sau khi cài package. Có REPORT.md, records.jsonl,
  summary.json, inputs, outputs, gold copy, receipts và source/output checksums.

## Kiểm tra logic và regression

44 ca mới trong `tests/unit/test_qa_evaluation.py` kiểm:

- Point/HISTORY positive; sai version/issue/role/date, khoảng hở và khoảng tiếp giáp;
  không trộn hai alternative để tạo complete set; không mất ordered path hoặc span.
- Claim đúng nhưng thiếu ngoại lệ; abstention không nhận credit cho câu trả lời đã
  bị giữ lại; runtime NLI PASS không thay nhãn correctness; provenance citation không
  được tính như supporting citation; thiếu review hoặc sai hash không thành điểm 0/1.
- Thiếu temporal label, missing mapping, quá budget; retrieval metric khác final-set.
- Risk–coverage gom ties, giữ ERROR trong mẫu số coverage và thiếu ordering thì
  NOT_COMPUTED. Paired delta bị chặn khi khác câu hỏi/budget hoặc bộ yêu cầu.
- Spy kiểm gold không được đọc/hash trước khi mọi output đã lưu; không retrieve lại;
  caller input không bị sửa; pipeline đổi frozen input bị phát hiện.
- JSON hỏng, NLI neutral, generator unavailable, exception chưa được QA xử lý,
  retrieval abstention, receipt thiếu và gold sai đều được giữ trong ledger/report.
- CLI chấm lại receipt; B0/C1 chạy chung query/config, B0 giữ schema v1.

Lệnh nghiệm thu cuối:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit tests/integration/test_evidence_qa_handoff.py tests/integration/test_c1_pipeline.py tests/integration/test_b0_pipeline.py tests/qa_contract src/labor_law_rag/evaluation/tests -q -p no:cacheprovider --basetemp=tmp/step5-final-20261016 --tb=short
```

**498 passed, 22,00 giây**, không fail/skip/xfail. Chạy ngoài sandbox theo approval
vì lỗi quyền thư mục tạm Windows đã xác định ở các lượt trước. Ruff check/format và
`git diff --check` được kiểm riêng trên thay đổi bước 5.

## Thử sản phẩm

```powershell
.venv/Scripts/python.exe -m tests.qa_evaluation_demo
```

Demo dùng fixture hiện có và oracle tổng hợp khai báo độc lập, có 5 case:
supported, HISTORY neutral, omitted exception, malformed JSON và generator unavailable.
Cả 5 status/reason khớp oracle. Evidence có thể đủ ở cả 5 case, trong khi chỉ case
supported có câu trả lời đầy đủ; báo cáo phản ánh riêng lỗi generation/verification.
Đã thử thêm CLI trong process riêng đọc cases/gold do demo xuất.
Artifact demo nằm trong `artifacts/runs/qa-step5-demo/` (gitignored).

## Giới hạn và bước tiếp theo

Không chạy index/retrieval/model thật và không thay model pins, threshold hoặc prompt.
Nhãn demo là SYNTHETIC; `REVIEWED` là khai báo nguồn nhãn của caller, không chứng nhận
chất lượng pháp luật. Receipt chỉ khóa kết quả retrieval đã có, không tái chứng nhận
upstream corpus/graph. Metrics cần gold/mapping/confidence không có vẫn NOT_COMPUTED.

Việc thực thi paired QA được hỗ trợ qua Python với các QAPipeline đã cấu hình; CLI
chỉ replay/chấm receipt. Không có `b0_c1_comparison.py` trong checkout hiện tại để nối
runner paired retrieval như mô tả lịch sử của kế hoạch; bước này nhận trực tiếp frozen
retrieval result và tái sử dụng `retrieval_metrics.py`, `records.py`, receipt/replay.

Bước tiếp theo là **bước 6**: xác định bundle corpus/index, môi trường và model cache,
chạy smoke mô hình thật với point-date, mốc hiệu lực, điều kiện/ngoại lệ và HISTORY,
lưu receipt mới rồi đánh giá trong phạm vi nhãn đã review. Không cần rebuild corpus
trong bước 5.
