# Bước 6 — chuẩn bị và chạy smoke C1 với mô hình local

Ngày 16/10/2026. **Đã chuẩn bị công cụ; chưa nghiệm thu smoke mô hình thật.**
Kế hoạch: [evidence/QA](2026-10-03-evidence-selection-qa-review-plan.md).

## Phần đã thực hiện

- `evaluation/qa_smoke.py`: kiểm kê dependency theo `pyproject.toml`, revision model
  trong cache, file bundle/graph và GPU; lưu báo cáo ngay cả khi thiếu điều kiện chạy.
- Có `--run` để gọi C1 full → Qwen → NLI bằng pipeline hiện có, lưu receipt từng ca,
  chạy replay tự động và xuất input cho evaluator bước 5. Không thay prompt, threshold,
  model pins, selector hoặc runtime QA.
- `configs/evaluation/qa_smoke_cases.draft.json`: 7 câu hỏi dự thảo cho point-date,
  trước/tại mốc hiệu lực dự kiến, điều kiện/ngoại lệ, HISTORY, thiếu dữ kiện và thiếu
  căn cứ. Đã thử biên dịch QueryPlan, gồm role CONDITION_EXCEPTION và thiếu event fact.
- Tách nhãn review khỏi input chạy; lưu cấu hình, input/hash, lỗi từng ca, thời gian
  khởi tạo và thời gian pipeline từng câu. Dùng thư mục mới cho mỗi lần chạy.

Các câu hỏi và mốc 2021 trong bản draft **chưa phải gold pháp lý**. Khi có bundle,
reviewer cần chọn nguồn và xác nhận mốc chuyển tiếp thật, khả năng trả lời và câu trả
lời kỳ vọng. Ca về quy chế Công ty Ví Dụ là ứng viên kiểm thiếu căn cứ, chưa được xác
nhận là âm tính trên một corpus thực tế.

## Kiểm kê máy hiện tại

- Windows, Python 3.13.0; NVIDIA GeForce RTX 4060 Laptop GPU, 8188 MiB VRAM.
- Môi trường `.venv` thiếu torch, transformers, autoawq, accelerate, sentencepiece,
  safetensors, sentence-transformers, FlagEmbedding và huggingface-hub.
- Không có bundle C1/graph tại các đường dẫn mặc định của runtime; checkout chưa có
  `data/interim` hoặc `data/processed` để khôi phục đầu vào từ đó.
- Cache Hugging Face mặc định chưa có các revision được pin của Qwen, NLI, BGE-M3
  và reranker. Chưa có đường dẫn bundle/model khác được cung cấp.

Kết quả chạy CLI `--run`: **BLOCKED**, dừng trước khi khởi tạo model. Danh sách đầy
đủ nằm trong `preflight.json` của run, cùng cấu hình và QueryPlan dự thảo. Đây là kết
quả kiểm tra môi trường thật, không phải kết quả suy luận mô hình thật.

Run cuối: `artifacts/runs/qa-step6-smoke/20261016T121458586763Z-7b425a1b/REPORT.md`.

## Kiểm tra đã chạy

21 ca mới kiểm input/không đưa nhãn vào query, đủ nhóm câu hỏi và QueryPlan,
cache thiếu shard/sai revision, dependency sai pin, CLI dừng trước khi load model,
early abstention không tính là inference, lỗi backend/retrieval vẫn lưu receipt,
receipt bị sửa bị từ chối, replay, tiếp tục ca sau lỗi và trạng thái chờ review.
Các ca gọi QA trong test dùng backend tổng hợp, được ghi trong metadata receipt.

```powershell
.venv/Scripts/python.exe -m pytest tests/unit tests/integration/test_evidence_qa_handoff.py tests/integration/test_c1_pipeline.py tests/integration/test_b0_pipeline.py tests/qa_contract src/labor_law_rag/evaluation/tests -q -p no:cacheprovider --basetemp=tmp/step6-final-20261016 --tb=short
```

**529 passed, 25,68 giây**, không fail/skip/xfail. Chạy ngoài sandbox theo quyền đã
cấp để tránh lỗi quyền thư mục tạm Windows. Ruff check/format trên hai file Python
mới và `git diff --check` đạt.

Chạy lại demo evaluator bằng `python -m tests.qa_evaluation_demo --output-root
artifacts/runs/qa-step6-regression-demo`: 5 tình huống tổng hợp khớp status/reason
kỳ vọng, `SUCCEEDED`. Report tại
`artifacts/runs/qa-step6-regression-demo/20261016T121458861698Z/evaluation/20261016T121459161590Z-0305be1b/REPORT.md`.
Đây là kiểm thử hồi quy sản phẩm evaluator, không thay smoke Qwen/NLI thật.

## Cách chạy lại

Chạy từ root repo trong môi trường có package dự án. Dùng `--index-dir` và
`--graph-dir` để trỏ tới bundle thực, giữ nguyên nguồn/lineage mà manifest tham chiếu.
Chỉ đưa index vào đúng thư mục chưa đủ nếu source artifact mà manifest khóa vẫn thiếu.

```powershell
.venv/Scripts/python.exe -m labor_law_rag.evaluation.qa_smoke `
  --cases configs/evaluation/qa_smoke_cases.draft.json `
  --index-dir artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01 `
  --graph-dir artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3
```

Lệnh trên chỉ kiểm kê và biên dịch QueryPlan sơ bộ, chưa dùng document aliases từ
bundle. Khi đủ điều kiện, thêm `--run` để thực thi. Các artifact nằm trong
`artifacts/runs/qa-step6-smoke/<run-id>/`:

| File | Nội dung |
|---|---|
| `inputs.json`, `query_plans.json` | Input đã khóa và QueryPlan để rà soát; khi `--run`, plan được compile lại với document aliases của C1 (`compiled_with`, `document_aliases_sha256`) |
| `graph_config.json`, `preflight.json` | Cấu hình graph và kiểm kê môi trường/cache |
| `run.json`, `REPORT.md` | Trạng thái, cấu hình, hash, thời gian và giới hạn |
| `records.jsonl`, `receipts/` | Kết quả/lỗi, backend calls và receipt mỗi ca đã chạy |
| `evaluation_cases.json` | Danh sách receipt/hash để replay hoặc chấm sau review |

CLI đặt `HF_HUB_OFFLINE=1` và `TRANSFORMERS_OFFLINE=1` trước khi khởi tạo backend;
cache thiếu thì dừng. Cài dependency và chuẩn bị cache là bước riêng. Dùng đúng các
pins `generation`/`dense` trong `pyproject.toml`; chưa thử cài/chạy native backend trên
Python/Windows hiện tại, không coi GPU có mặt là bằng chứng backend tương thích.

Mặc định reranker và NLI chạy CPU; Qwen giữ `device_map=auto`. Dense giữ cách chọn
device của loader hiện có. Bộ nhớ cực đại khi các model cùng tồn tại chưa được đo;
chưa xác nhận 8 GB VRAM đủ cho bộ cấu hình này. `pipeline_ms` gồm retrieval và QA,
lần đầu có thể gồm tải model; `initialization_ms` chỉ đo constructor, không phải
toàn bộ thời gian warm-up. Replay không nằm trong `pipeline_ms`.

## Cách đọc trạng thái

- `BLOCKED`: thiếu dependency/pin, bundle hoặc cache; chưa chạy inference.
- `PREFLIGHT_ONLY`: kiểm kê xong, chưa gọi pipeline. Cache `PRESENT_UNVERIFIED` chỉ
  nói các file chính có mặt; chưa kiểm nội dung trọng số hay khả năng load.
- `FAILED`: lỗi setup, retrieval/runtime, backend hoặc receipt/replay; giữ lỗi và
  tiếp tục các câu sau khi lỗi xảy ra trong từng ca. `PromptBudgetError` là abstention
  có chủ đích của pipeline, được ghi riêng ở `handled_backend_errors` và không làm ca
  `FAILED`.
- `INCOMPLETE`: thiếu nhóm ca, hoặc ca cần inference chưa chạy xong cả generation
  và NLI. Retrieval trả sớm không được tính như đã thử model.
- `EXECUTED_PENDING_REVIEW`: đủ các nhóm ca đã chạy theo yêu cầu kỹ thuật; **còn cần
  đối chiếu đáp án**. Trạng thái này không có nghĩa câu trả lời đúng hay đáp án âm
  tính đã khớp. `legal_quality` luôn là `NOT_EVALUATED`.

Exit code 2 cho BLOCKED/FAILED/INCOMPLETE; exit code 0 cho PREFLIGHT_ONLY hoặc
EXECUTED_PENDING_REVIEW. Không dùng riêng exit code 0 để nghiệm thu bước 6.

Preflight kiểm version cài đặt theo đúng specifier trong `pyproject.toml`: pin `==`
(`EXACT_PIN`) và khoảng phiên bản (`VERSION_RANGE`), kể cả khoảng của `bm25s`.
Receipt của ca lỗi được kiểm với file `manifest.sha256` do chính lần lưu receipt ghi ra;
thiếu file này thì checksum giữ `UNAVAILABLE`. Loader hiện có vẫn kiểm checksum và
lineage của index/graph khi chạy. Việc có cache theo revision không chứng minh byte
trọng số chưa bị sửa; công cụ này không phát hành chứng nhận model hoặc corpus.

## Phiếu review cần hoàn tất trên dữ liệu thật

Trước khi chấm, ghi reviewer/ngày, snapshot/index hash, ID và phiên bản nguồn,
đoạn trích chính xác, thời gian áp dụng, điều kiện/ngoại lệ, các alternative evidence
sets, yêu cầu câu trả lời và quyết định kỳ vọng. Giữ các nhãn này độc lập với NLI.
Sau khi chạy, review claims/citations/correctness và gắn `output_sha256` theo
[schema bước 5](2026-10-16-evidence-qa-evaluation-v1.md).

| Case | Việc cần xác minh trước nghiệm thu |
|---|---|
| `point-date` | Đúng phiên bản và đủ căn cứ tại ngày hỏi |
| `candidate-boundary-before` | Căn cứ đang áp dụng trước mốc đã xác minh |
| `candidate-boundary-on` | Căn cứ tại mốc và quy định chuyển tiếp nếu có |
| `condition-exception` | Đủ điều kiện/ngoại lệ, không suy từ điều luật chung |
| `history` | Đủ đoạn thời gian và phiên bản, không có khoảng hở |
| `missing-facts` | Yêu cầu làm rõ dữ kiện phù hợp, không tự điền ngày |
| `candidate-missing-evidence` | Xác nhận corpus thiếu nguồn; câu trả lời không bịa căn cứ |

Một diễn đạt tự nhiên ban đầu của ca ngoại lệ được query compiler nhận thành
DIRECT_RULE. Draft dùng cụm tường minh “điều kiện và ngoại lệ” để thử đúng nhánh
CONDITION_EXCEPTION; chưa mở rộng bộ quy tắc nhận diện cách diễn đạt khác. Cần giữ
điểm này trong review chất lượng câu hỏi thực tế.

Sau review, dùng `evaluation_cases.json` và gold đã duyệt để chấm bằng
`python -m labor_law_rag.evaluation.qa_evaluation`; chọn `REVIEWED` chỉ khi nhãn đã
được rà soát thực sự. Không tự biến bản draft thành gold hoặc suy nhãn từ output/NLI.
Runner bước này chỉ chạy C1; chưa chạy paired B0/C1 trên corpus thật.

## Cổng chuyển bước

Bước 6 chỉ hoàn tất sau khi chạy model thật trên bundle đã xác minh, có receipt
replay được, đủ các nhóm ca, xử lý các lỗi quan trọng và đối chiếu kết quả với nhãn
đã duyệt. Bộ smoke nhỏ chứng minh tích hợp trong phạm vi đã thử, không thay benchmark.
