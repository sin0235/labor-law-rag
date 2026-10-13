# Nghiệm thu bước 3: bounded evidence feasibility

Triển khai: 09/10/2026. Nghiệm thu: 10/10/2026.
Thứ tự đã chọn: **1 → 3 → 2 → 4 → 5 → 6**.
Bước kế tiếp là **bước 2**, sửa support verifier F1 và triển khai contract C1 v2.

## Thay đổi

`retrieval/c1_evidence.py` giữ greedy ưu tiên coverage, rồi reranker relevance và
identity deterministic. Khi greedy thiếu coverage nhưng atom pool đủ, selector
duyệt tổ hợp atom bằng depth-first có giới hạn, cho phép thay lựa chọn đắt bằng
tổ hợp khác. Dừng ngay khi có tập đủ coverage trong budget; không tuyên bố tối ưu
toàn cục hoặc tune relevance trên dev.

Atom vẫn là seed khả dụng hoặc path đầy đủ sau gates hiện hành. Mỗi tập được render
lại toàn projection theo thứ tự node cố định, đánh lại E1… và đếm evidence body với
tokenizer do pipeline cung cấp. Shared endpoint trong cùng issue được tính một lần;
cùng version ở hai issue vẫn có hai binding/projection. Không cộng chi phí atom,
không prune superset vì subset vượt token: tokenizer không được giả định monotone.
Pruning duy nhất là phần atom còn lại không thể đủ coverage role/interval.

Config mặc định tại `configs/retrieval/c1_selector.json` và default runtime giống nhau:

```json
{
  "selector_policy_version": "c1-bounded-feasibility-v1",
  "max_search_states": 4096,
  "max_token_evaluations": 4096
}
```

Giới hạn bao gồm greedy và fallback; state/token cache có khóa tập atom chuẩn hóa.
Config có exact schema, version cố định; có thể giảm hai giới hạn về [1, 4096].
`C1Pipeline(selector_config=...)` và CLI retrieval `--selector-config <file.json>`
cho phép truyền config, mặc định giữ policy trên. Không thay graph config.

## Reasons và trace

- Pool atom thiếu role: `MISSING_REQUIRED_EVIDENCE_ROLE`, kể cả có atom quá đắt.
- Pool có role nhưng thiếu một đoạn HISTORY: `HISTORY_COVERAGE_GAP`, giữ missing segments.
- Không có atom khả dụng vì source/citation/rerank/path gates: giữ reason gate và exclusions.
- Duyệt hết mọi tổ hợp có thể đủ coverage mà không có tập vừa budget:
  `MANDATORY_PROOF_OVER_BUDGET` với proof basis exhaustive và suffix-coverage pruning.
- Hết giới hạn trước khi chứng minh bất khả thi: `SELECTION_SEARCH_EXHAUSTED`.
- Có tập đủ trong budget: `READY`, giữ incumbent ngay cả khi vừa dùng hết giới hạn.

`_full_result` giữ policy/config/hash, input hashes, atom exclusions và search trace
trong result selection và evidence packet. Trace có atom IDs, selected atom indices,
states/token calls, fallback, pruning, stop reason và proof basis. Hash units/metadata
chỉ bind các unit được query packet sử dụng (scope được ghi rõ), tránh serialize toàn
corpus cho mỗi query. QueryPlan, packet, reranked candidates và evidence body cũng
được bind hash. Audit fields không thêm vào GeneratorContext/prompt.

## Kiểm chứng

F2 A/B/C đã bỏ `xfail`: full pool chọn B+C, `READY`, token_count=10. Oracle độc lập
vét cạn pool nhỏ bằng renderer/counter runtime với tokenizer tổng hợp theo từ/ký tự,
nhiều budget và đảo input cho cùng feasibility/context/search trace. Các regression
khác kiểm path đầy đủ, HISTORY replacement/gap, source gates, orphan expansion,
path chồng lấp, cùng source ở hai issue, tokenizer không monotone, config âm tính,
cache/counters và cap trên pool 100 admitted candidates. Integration kiểm trace đi
qua `_full_result` và packet dùng được với QA v1.

Lệnh nghiệm thu:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_generation.py tests/unit/test_c1_evidence.py tests/unit/test_evidence_qa_regressions.py tests/integration/test_evidence_qa_handoff.py tests/unit/test_content_graph_runtime.py tests/unit/test_interval_coverage.py tests/qa_contract tests/integration/test_c1_pipeline.py src/labor_law_rag/evaluation/tests -q -p no:cacheprovider --basetemp=tmp/step3-final-approved --tb=short
```

Kết quả cuối: **216 passed, 2 xfailed** (15,86 giây). Ruff check/format check trên
bốn file Python của bước 3 và `git diff --check` đều đạt. Hai expected failures còn lại
là F1 (neutral exception/HISTORY coverage), thuộc bước 2. Lượt đầu trong sandbox
bị Windows chặn quyền pytest temp; nghiệm thu integration chạy lại ngoài sandbox
theo approval. Các test không cần network/model hoặc rebuild corpus/index.

## Phạm vi nghiệm thu

Bước này xác nhận feasibility/coverage cấu trúc trong pool khả dụng và handoff phần
mềm. Không xác nhận support ngữ nghĩa, chất lượng pháp lý hoặc benchmark/model smoke.
QA context/claim schema vẫn v1, contract support v2 chờ bước 2/4; F1 chưa sửa.
Không thay model pins, token budget chung, admission ≤100, graph policy, B0 hoặc gold.
