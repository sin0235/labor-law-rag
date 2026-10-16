# Nghiệm thu bước 4: QA artifacts và replay

Ngày: 14/10/2026. Thứ tự thực hiện: **1 → 3 → 2 → 4 → 5 → 6**.
Bước 2 đã được đối chiếu lại trong [biên bản riêng](2026-10-13-evidence-selection-qa-step-2-receipt.md).
Bước kế tiếp là **bước 5: evaluator evidence cuối và QA**.

## Sản phẩm

`QAPipeline.run(..., artifact_dir=...)` lưu một receipt vào thư mục mới;
`run_from_retrieval(result, artifact_dir=...)` dùng đúng retrieval result đã khóa,
chạy lại các gate của QA và không gọi retriever. B0 cần registry metadata/unit của
retriever đã nạp để tạo citation; chỉ các row/unit được chọn được đưa vào receipt.

`generation/replay.py` cung cấp `replay(directory)` và CLI
`python -m labor_law_rag.generation.replay`. Replay dùng lại QAPipeline hiện hành,
thay backend bằng chuỗi lời gọi đã ghi; kiểm lại input từng lần gọi và yêu cầu
tiêu thụ chính xác toàn bộ chuỗi. Binding, support aggregation, completeness và
citation được tính lại; không lấy response đã lưu làm kết quả trả thẳng.

Receipt `qa-replay.v1` gồm:

- `manifest.json`, `manifest.sha256`, các JSON `objects/<sha256>.json`;
- request, retrieval result, context/packet gồm upstream issue packets và selected
  paths, prompt, raw model output kể cả JSON sai, parsed output, claims/groups;
- lời gọi tokenizer/generator/NLI, premise/hypothesis/context, kết quả NLI với
  windows/scores/coverage, metadata model trước và sau lời gọi;
- ledger nghĩa vụ/yêu cầu, source ranges, response và citation classifications
  trong result trace; exceptions và stage ledger cho mọi early return;
- source hashes, model/tokenizer revision, budget, threshold policy, môi trường;
  index/graph/selector binding đã có của producer được giữ trong retrieval result.

Mỗi stage ghi `NOT_RUN`, `SUCCEEDED` hoặc `FAILED` cùng reason; dữ liệu chưa sinh
ghi null. Retrieval abstention là quyết định đã hoàn tất, các stage sau là NOT_RUN.
Exception chưa tạo được response vẫn được lưu rồi phát lại cho caller; receipt đó
chỉ phục vụ chẩn đoán, CLI không tuyên bố replay được một QA decision chưa tồn tại.

File dùng JSON canonical UTF-8, sorted keys, không JSON NaN. Giá trị nonfinite do
backend lỗi được lưu bằng tag `__qa_nonfinite_float__` để replay đúng gate từ chối.
Prompt JSON của B0/C1 cũng được sắp keys ổn định (`canonical-json-v1`), giúp prompt
không phụ thuộc thứ tự key sau khi đọc artifact. Không đổi nội dung fields hoặc
model pins, ngưỡng, token budget chung, admission và graph policy.

## Kiểm chứng

```powershell
.venv/Scripts/python.exe -m pytest tests/unit tests/integration/test_evidence_qa_handoff.py tests/integration/test_c1_pipeline.py tests/integration/test_b0_pipeline.py tests/qa_contract src/labor_law_rag/evaluation/tests -q -p no:cacheprovider --basetemp=tmp/step4-acceptance-approved --tb=short
```

Kết quả: **435 passed**, 13,05 giây; không fail/skip/xfail. Bao gồm:

- Point-date/HISTORY: entailment, neutral, contradiction, thiếu requirement;
- Mốc hiệu lực START/END có source receipt và citation đúng phiên bản;
- Joint windows: đủ premise, split, contradiction cuối, NaN, thiếu mapping;
- JSON lỗi/duplicate key, tokenizer/model unavailable, prompt/evidence quá budget,
  counter sai kiểu, NLI coverage lỗi, terminal retrieval và context bị sửa;
- Artifact claim/score/packet/response bị sửa, inventory được tính hash lại nhưng
  không khớp kết quả tính lại, thiếu/thừa lời gọi, khác code, đường dẫn thoát receipt;
- Graph thật trong fixture: traversal hai cạnh REFERENCES liên tiếp → selection
  → QA → lưu → replay; citation provenance và upstream packet được giữ;
- B0 flat context v1, registry tối thiểu, scope diagnostic; CLI replay không gọi
  generator, tokenizer, NLI hoặc retrieval thật.

Lượt pytest đầu trong sandbox bị Windows chặn thư mục tạm; lượt nghiệm thu đã chạy
ngoài sandbox theo approval. Test và artifact không cần network, GPU hoặc rebuild index.

Ruff check và format check đạt trên toàn bộ `generation/` và hai file test thay đổi;
`git diff --check` đạt. Sau nghiệm thu đã tạo ba receipt mẫu cục bộ tại
`artifacts/runs/qa-step4-demo-20261015T104741Z/`: point-date supported, HISTORY neutral
và effective-start. Cả ba đều `REPLAY_MATCH`; lượt HISTORY giữ
`INSUFFICIENT_EVIDENCE`. Đã kiểm thêm CLI trong process Python riêng với manifest
hash được truyền tường minh; kết quả `REPLAY_MATCH / ANSWERED`. Artifact demo nằm
trong `.gitignore`, là fixture tổng hợp để xem sản phẩm, không là model smoke.

## Phạm vi và ranh giới tin cậy

Replay này là **tính lại policy từ score đã lưu**, không chạy lại model/tokenizer.
Không hứa kết quả model giống từng byte giữa thiết bị. Source hashes phải khớp;
muốn replay receipt cũ cần giữ đúng source đã ghi.

Graph đã được producer kiểm bằng `validate_packet` trước handoff. Replay khóa nguyên
upstream packet bằng artifact hash và kiểm lại projection/selected path với packet
đó; không tải graph/corpus để duyệt graph lại. Trust boundary được ghi trong manifest
là `FROZEN_RETRIEVAL_OUTPUT_NOT_GRAPH_REEXECUTION`. Fixture integration kiểm độc lập
cả upstream edge/direction/endpoint/interval và handoff; receipt không nâng graph
`NOT_CERTIFIED` thành normative hay biến fixture thành gold.

Checksum bảo vệ tính toàn vẹn so với manifest được tin cậy, không là chữ ký xác thực.
Caller có thể truyền `expected_manifest_sha256`/`--manifest-sha256` từ kết quả đã lưu
riêng để phát hiện cả trường hợp manifest và sidecar cùng bị thay.

`qa.v1` DRAFT và evaluation M1 giữ phạm vi riêng. Chưa có evaluator QA tổng hợp nhãn
độc lập, paired QA benchmark hoặc smoke Qwen/NLI thật trong bước này. Checkout vẫn
thiếu corpus/index/model dependencies cho bước 6.
