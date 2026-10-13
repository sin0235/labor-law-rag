# Nghiệm thu bước 1: regression, F3/F4 và contract C1

Ngày: 04/10/2026. Thứ tự được chọn: **1 → 3 → 2 → 4 → 5 → 6**.
Lần triển khai này thực hiện bước 1. Bước kế tiếp là bước 3.

## Kết quả và phạm vi

**Cổng bước 1 đã đạt trong phạm vi regression tổng hợp và thiết kế contract.** F3/F4
đã sửa; F1/F2 vẫn là lỗi runtime chờ đúng bước 2/3. Không chứng nhận semantic accuracy,
benchmark hoặc model smoke từ kết quả này.

| Tiêu chí bước 1 | Bằng chứng |
|---|---|
| Đưa F1 vào tests độc lập với probe tmp | `tests/unit/test_evidence_qa_regressions.py`: QAPipeline với source/text/hash/eligibility đã bind, point-date exception neutral và HISTORY segment neutral; positive entail, negative contradiction và thiếu source |
| Đưa F2 vào regression | `tests/unit/test_c1_evidence.py::test_selector_recovers_feasible_alternative_after_greedy_budget_dead_end`: cùng A/B/C và renderer, chứng minh B+C READY/token=10 nhưng full pool bị từ chối |
| Chứng minh F3 trước sửa | Test context-only fail vì duplicate relation labels; test graph upstream thật có path REFERENCES→REFERENCES đi tới selector rồi fail đúng context validator |
| Sửa F3 xuyên handoff | `tests/integration/test_evidence_qa_handoff.py`: expand_from_seeds → build_packet → validate_packet → select_c1_evidence → context → prompt → QAPipeline; path/citations giữ đủ ba version |
| Giữ gate upstream | Sửa edge ID, direction, endpoint, cycle và applicable interval đều bị validate_packet từ chối; duplicate edge ID, sai kiểu/chuỗi rỗng và lệch count vẫn bị context từ chối |
| Sửa F4 | So `_DEFAULT_INDEX_DIR` với `Path(...)`; baseline fail trên Windows, sau sửa pass |
| Khóa schema/support/temporal policy và mapping | [Contract C1 v2](2026-10-04-c1-support-contract-v2.md): producer/context/prompt/parser/binding/verifier/trace/evaluator; atomic role×segment, issue-local facts, joint-window gate, dependencies fail closed và nguồn chứng minh ngày hiệu lực |
| Acceptance payload hợp lệ/âm tính | [Fixture v2](../../tests/fixtures/c1_support_v2_examples.json): positive đầy đủ rule/exception và 9 mutations có expected stage/reason; thêm matrix facts/HISTORY/mốc ngày/joint/dependencies trong contract |
| Phân biệt support và completeness | Obligations và requirements được lập trước generation; claim còn lại supported không bù mốc hiệu lực được hỏi bị bỏ sót |

Hai test F1 và một test F2 tạm dùng `xfail(strict=True)` với **exception riêng cho đúng
lỗi cuối đã biết**, không bắt mọi AssertionError. Lỗi schema/binding/source fixture hay
precondition khác vẫn làm test fail. Bỏ marker khi triển khai bước 3 (F2) và bước 2 (F1);
XPASS làm suite fail để không bỏ quên việc chuyển chúng thành regression thường.

Contract/fixture v2 là thiết kế cho bước 2/4, chưa được runtime v1 chấp nhận. Không
gọi kiểm tra JSON/ID của fixture là round-trip v2. Regression round-trip v2, case atomic
exception/HISTORY, facts isolation, temporal assertions và joint/dependency support
phải thực hiện ở bước 2/4 theo các acceptance examples đã chốt.

## Kiểm chứng

Baseline trước sửa, cùng nhóm test của audit kế hoạch:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_generation.py tests/unit/test_c1_evidence.py tests/unit/test_content_graph_runtime.py tests/unit/test_interval_coverage.py tests/qa_contract tests/integration/test_c1_pipeline.py src/labor_law_rag/evaluation/tests -q -p no:cacheprovider --basetemp=tmp/step1-baseline-approved
```

Kết quả: **155 passed, 1 failed** (12,83 giây), fail duy nhất F4.

Regression F3 upstream trước sửa validator: **1 failed, 5 passed**; fail ở
`select_c1_evidence → validate_generator_context`, do `relation_types` trùng.
Không đổi graph/traversal policy để đạt positive fixture.

Tắt xfail để chứng minh F1/F2 vẫn tồn tại sau bước 1:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_evidence_qa_regressions.py tests/unit/test_c1_evidence.py -k 'neutral_required_coverage or recovers_feasible_alternative' --runxfail -q -p no:cacheprovider --tb=short
```

Kết quả: **3 failed, 20 deselected**, đúng hai ca neutral mandatory coverage vẫn
ANSWERED và một ca pool khả thi B+C vẫn bị selector từ chối. Đây là lệnh diagnostic,
không phải kết quả nghiệm thu xanh.

Nghiệm thu sau sửa:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_generation.py tests/unit/test_c1_evidence.py tests/unit/test_evidence_qa_regressions.py tests/integration/test_evidence_qa_handoff.py tests/unit/test_content_graph_runtime.py tests/unit/test_interval_coverage.py tests/qa_contract tests/integration/test_c1_pipeline.py src/labor_law_rag/evaluation/tests -q -p no:cacheprovider --basetemp=tmp/step1-acceptance-approved
```

Kết quả: **174 passed, 3 xfailed** (16,77 giây). Không có fail/skip không giải thích.
Pytest tạo thư mục tạm bị PermissionError trong sandbox Windows; baseline/nghiệm thu
đã chạy lại ngoài sandbox theo approval cho pytest. Các test mới không cần models/network.

Ruff check và format check đạt trên năm file Python thay đổi. `git diff --check` đạt.
Kiểm fixture: positive claim/group/obligation/requirement bindings và question spans
nhất quán; cả 9 JSON patches áp dụng được; 8 JSON examples trong contract parse được,
source/question span lengths khớp. Đây là kiểm tra thiết kế, không NLI thật.

## Chuẩn bị cho các bước sau

Đã kiểm read-only môi trường `.venv` và bundle mặc định của `C1Pipeline`:

- `artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01` chưa tồn tại;
  `provision_manifest.json` tại đó cũng thiếu.
- `.venv` chưa có `torch`, `transformers`, `awq`, `accelerate`, `sentencepiece`, `safetensors`.
- Chưa xác định bundle hoặc môi trường model khác; chưa kiểm chứng GPU/model cache.
  Không cài dependency hoặc rebuild corpus/index trong bước 1.

Các thiếu hụt này không chặn regression bước 1–5 bằng fixture. Bước 6 cần xác định đúng
bundle/môi trường và model cache, chạy smoke với receipts riêng; không dùng regression
ở đây thay thế nghiệm thu model thật.

Bước 3 có thể bắt đầu theo contract selector mục 7: atom nguyên vẹn, đo token projection
thực, bounded replacement search deterministic, oracle khả thi và reasons riêng cho
missing role/HISTORY gap, proven over-budget và search exhausted. Sau bước 3 phải kiểm
nghiệm thu riêng trước bước 2.
