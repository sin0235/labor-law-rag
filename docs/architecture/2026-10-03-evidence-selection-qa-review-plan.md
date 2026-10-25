# Rà soát tích hợp chọn evidence và kế hoạch hoàn thiện QA

Ngày: 03/10/2026. Checkout được rà soát: `95b50e2`.

**Tiến độ đối chiếu ngày 16/10/2026:** bước 1, 3, 2, 4 và 5 đã đạt cổng phần mềm;
bước tiếp theo là bước 6 (smoke model thật). Xem [nghiệm thu bước 2](2026-10-13-evidence-selection-qa-step-2-receipt.md),
[nghiệm thu bước 4](2026-10-14-evidence-selection-qa-step-4-receipt.md) và
[nghiệm thu bước 5](2026-10-16-evidence-selection-qa-step-5-receipt.md).
Đã bổ sung [công cụ và hướng dẫn chuẩn bị bước 6](2026-10-16-evidence-selection-qa-step-6-preparation.md):
preflight, 7 ca dự thảo, runner C1 có receipt/replay. Kiểm tra máy hiện tại trả
`BLOCKED` do thiếu bundle/index, dependency và model cache; chưa đạt cổng model thật.
Các phát hiện và mốc ngày bên dưới giữ nguyên để truy vết lịch sử review.

Audit đối chiếu lại ngày 03/10/2026 trên cùng checkout: giữ sáu bước bên dưới,
bổ sung ranh giới contract, dependency và tiêu chí kiểm chứng. Chỉ sửa tài liệu;
không triển khai runtime hoặc regression trong lần audit này.

Bổ sung ngày 04/10/2026: làm rõ trình tự triển khai, cổng chuyển bước và yêu cầu QA
về mốc hiệu lực theo trao đổi review. Các bổ sung dưới đây là công việc dự kiến,
chưa phải thay đổi đã triển khai hoặc kết quả nghiệm thu.

## 1. Kết luận và phạm vi

C1 đã nối đầy đủ retrieval → graph → reranker → evidence selector → GeneratorContext → QA.
Công việc tiếp theo là sửa các chỗ hở logic, khóa hợp đồng giữa các tầng và bổ sung đánh giá
evidence/QA. Không cần xây một selector hoặc pipeline QA thứ hai.

Đợt này đọc mã, đối chiếu proposal/tài liệu kiến trúc, chạy test liên quan và tạo probe tái hiện.
Chưa sửa implementation runtime, chưa chạy Qwen/NLI thật hoặc benchmark corpus thật.
Các kết luận về lỗi tổng hợp verdict dùng NLI giả lập có xác suất xác định; chúng chứng minh
logic điều phối, không đo độ chính xác pháp lý hay chất lượng mô hình.

## 2. Hiện trạng tích hợp

| Thành phần | Hiện trạng | Việc còn thiếu |
|---|---|---|
| `retrieval/c1_pipeline.py` | QueryPlan, eligibility theo issue, ba kênh, fusion, graph, admission, rerank, selection | Khóa/replay handoff; phân biệt lỗi selection và thiếu corpus |
| `retrieval/c1_evidence.py` | Gán role theo seed/source cue; chọn seed hoặc nhóm path nguyên vẹn; kiểm role và coverage khoảng; budget token | Tìm tổ hợp thay thế khi greedy bế tắc; đánh giá relevance/role độc lập |
| `generation/context.py` | Projection đóng, tách dữ liệu audit khỏi prompt | Sửa validation chuỗi loại cạnh; khóa binding của support obligations |
| `generation/qa.py` | Generator chung, validate, NLI, citation từ corpus, abstain | Handoff support theo claim và lưu trace đủ để đánh giá |
| `generation/verifier.py` | Kiểm IDs, facts, role, interval, provenance, eligibility; NLI cửa sổ | Đồng nhất coverage cấu trúc và coverage đã được hỗ trợ ngữ nghĩa |
| `evaluation/b0_c1_comparison.py` | Freeze đầu vào, join coverage, chạy paired retrieval và metric cấp Điều | Đánh giá tập evidence cuối, claim/citation và abstention |
| `contracts/qa/v1` | Fixture DRAFT riêng, có contract và status khác runtime | Ghi rõ phạm vi legacy; không dùng PASS của fixture để chứng nhận QA C1 |

Luồng đích tiếp tục là:

```text
QueryPlan + eligibility theo issue
  → retrieval / fusion / graph / admission ≤ 100 candidates / rerank
  → chọn nhóm evidence có nguồn, role, path, version và đoạn áp dụng
  → kiểm coverage bắt buộc + budget → EvidencePacketInternal
  → GeneratorContext → structured claims
  → kiểm binding + support obligations + NLI → canonical citations / abstention
```

`READY` của selector chỉ có nghĩa đạt ràng buộc cấu trúc của selector; không đồng nghĩa
mọi câu trả lời từ context đó đã đúng hoặc đủ căn cứ ngữ nghĩa.

## 3. Phát hiện có tái hiện

### F1 — Ưu tiên cao: coverage bắt buộc có thể được lấp bằng evidence NLI-neutral

Vị trí: `generation/verifier.py`, `validate_claims` khoảng dòng 573–614 và
`verify_claim_support` khoảng dòng 691–707; `generation/qa.py` quyết định ANSWERED sau PASS.

`validate_claims` lấy các role và đoạn thời gian từ toàn bộ evidence ID được claim liệt kê.
Sau đó `verify_claim_support` chỉ yêu cầu có entailment cho từng issue, không tính lại
coverage theo những phần đã được chứng minh. Hai tầng đang dùng hai tiêu chí khác nhau.

Đã tái hiện hai trường hợp:

- Point-date: E1 mang DIRECT_RULE và entailment 0,99; E2 mang CONDITION_EXCEPTION và
  neutral 0,99. Claim chỉ liệt kê cả hai ID, toàn bộ QAPipeline vẫn trả `ANSWERED/PASS`.
- HISTORY: E1 phủ `[2024-01-01, 2024-01-06)` và entailment; E2 phủ
  `[2024-01-06, 2024-01-11)` và neutral. Claim hỏi cả 01–10/01 vẫn được verifier trả PASS.

Hệ quả: không thể dùng verdict hiện tại để kết luận mọi điều kiện/ngoại lệ hay toàn bộ
khoảng hỏi đã được giải quyết. Neutral không chứng minh claim sai, nhưng cũng không đủ
để xác nhận phần coverage bắt buộc tương ứng.

Hướng sửa: mô hình hóa support obligations theo issue/role/segment và nhóm claim.
Điều kiện/ngoại lệ có claim kiểm chứng riêng hoặc thuộc nhóm evidence hỗ trợ chung;
coverage cuối chỉ tính nghĩa vụ đã được giải quyết. Không sửa máy móc thành “mọi evidence
riêng lẻ phải entail toàn bộ claim”: kết luận nhiều bước có thể cần nhiều căn cứ kết hợp.
Nếu nhóm hỗ trợ chưa được kiểm chứng thì abstain có lý do, không nâng thành PASS.

### F2 — Ưu tiên cao: selector báo vượt budget dù tồn tại tập đầy đủ vừa budget

Vị trí: `retrieval/c1_evidence.py`, vòng greedy khoảng dòng 740 và reason khoảng dòng 843.

Probe dùng bộ đếm whitespace xác định của test, có tính delimiter evidence:

| Candidate | Role | Chi phí | Điểm reranker |
|---|---|---:|---:|
| A | DIRECT_RULE | 9 | 0,99 |
| B | DIRECT_RULE | 5 | 0,80 |
| C | CONDITION_EXCEPTION | 5 | 0,70 |

Budget 10. Greedy chọn A; C không còn vừa, B không tăng role đã phủ nên không được chọn.
Kết quả `INSUFFICIENT_EVIDENCE / MANDATORY_PROOF_OVER_BUDGET`, token_count=9.
Chạy cùng selector với B+C cho `READY`, token_count=10.

Hệ quả: QA từ chối sai vì quyết định chọn tập, không phải vì thật sự thiếu budget.
Reason hiện tại suy từ các role có thể có trong pool; chưa chứng minh tập bắt buộc tối thiểu
vượt budget. Pool cũng chưa phản ánh đầy đủ tính khả dụng của từng nhóm path.

Hướng sửa: giữ greedy làm phương án nhanh; khi thiếu coverage, thử thay thế/backtracking
hoặc beam search có giới hạn trên các nhóm nguyên vẹn. Đo lại token toàn context khi so
phương án. Chỉ báo OVER_BUDGET khi có căn cứ bất khả thi; hết giới hạn tìm kiếm cần reason
riêng, ví dụ `SELECTION_SEARCH_EXHAUSTED`. Không quay lại tối đa hóa gain/token thuần túy,
vì tài liệu ngày 02/10 đã ghi nhận nó ưu tiên mảnh ngắn sai mục tiêu.

### F3 — Ưu tiên cao: validator cấm lặp loại cạnh trong một path

Vị trí: `generation/context.py:235`.

`relation_types` được kiểm bằng `_string_ids`, hàm yêu cầu mỗi giá trị duy nhất. Chuỗi hai
cạnh khác ID nhưng cùng loại, ví dụ `IMPLEMENTS, IMPLEMENTS`, bị báo
`path[p].relation_types có ID trùng`. Loại cạnh là nhãn theo thứ tự bước, không phải ID duy nhất.

Selector chiếu `relation_types` từ từng step rồi gọi validator này; vì vậy đây là điểm
không tương thích với path nhiều bước có loại lặp. Probe xác nhận lỗi ở validator,
chưa xác định tần suất xuất hiện trên graph corpus hiện hành.

Hướng sửa: kiểm list chuỗi hợp lệ, bảo toàn thứ tự và số lượng tương ứng với `edge_ids`;
cho phép lặp loại. Tiếp tục kiểm ID cạnh, endpoints, hướng và chu trình ở lớp path upstream.
Thêm test handoff một path hai bước cùng loại qua selector → context → QA.

### F4 — Ưu tiên thấp: test không tương thích dấu phân cách đường dẫn Windows

`tests/integration/test_c1_pipeline.py:808` so `str(Path(...))` với chuỗi dấu `/`.
Windows trả `\\`, làm test fail dù cùng đường dẫn. Sửa bằng so sánh `Path` với `Path`,
hoặc `.as_posix()` nếu đang kiểm serialization POSIX. Đây không phải lỗi retrieval/QA.

## 4. Khoảng trống thiết kế cần xử lý khi triển khai

Các mục này là nhận xét từ mã, chưa phải lỗi corpus thật được tái hiện:

- Role từ `FUSED_SEED` và regex `SOURCE_CUE` là tín hiệu định tuyến, chưa chứng minh nội dung
  giải quyết issue. Nhất là câu hỏi không có reference tường minh, top seed có thể nhận
  DIRECT_RULE dù yếu về ngữ nghĩa. Cần đánh giá role/relevance, không dùng coverage role
  làm gold. Ngưỡng liên quan nếu thêm phải được chọn trên dev, không lấy một mốc score tùy ý.
- `depends_on` hiện được kiểm tồn tại và DAG, nhưng không tham gia cách tạo premise trong
  `verify_claim_support`. Claim suy luận nhiều bước có thể bị từ chối vì không có một
  evidence riêng lẻ entail toàn bộ kết luận. Cần quy định và kiểm support groups/dependencies.
- QA mở rộng các path có giao evidence sau verification (`qa.py` khoảng dòng 308).
  Evidence dùng truy vết có thể được thêm vào citations dù chưa được chấm như căn cứ trực tiếp
  của claim. Cần lưu rõ liên kết claim–evidence và phân biệt supporting/context/provenance
  trong audit; không diễn giải tất cả citation là semantic support đã được xác nhận.
- Trace QA hiện có verdict theo claim ID nhưng chưa giữ đầy đủ structured claims và ánh xạ
  hỗ trợ để evaluator replay độc lập. Response nối claim text và gộp citations.
- Ngưỡng NLI đang mang `calibrated=false`, mục đích diagnostic. PASS trong unit test hoặc
  smoke không thay được đánh giá support trên dev đã review.
- Checklist `contracts/qa/v1` và một phần README evaluation mô tả giai đoạn cũ trước khi
  generation được nối. Cần cập nhật trạng thái tài liệu, giữ rõ qa.v1 DRAFT và
  `proposal-output-v2` của runtime thay vì đổi status/field ngầm.

### 4.1. Điều chỉnh sau audit đối chiếu repository

**A1 — Contract support chưa đủ cụ thể để triển khai bước 2 trực tiếp.**
`context.py:prompt_messages` yêu cầu đúng bảy trường claim; `verifier.py:validate_claims`
kiểm exact keys. Hiện không có temporal scope hoặc support group trên claim.
`validate_bound_context` đối chiếu context với packet và QueryPlan; selector tạo context
`schema_version=1`, còn `_full_result` trong `c1_pipeline.py` sao chép selection theo
allow-list. Thêm trường chỉ ở verifier sẽ làm generator, producer hoặc trace không tương thích.
Bước 1 phải chốt ví dụ payload hợp lệ/không hợp lệ, version và mapping cho cả producer,
prompt, parser, binding validator, verifier, trace và evaluator trước khi sửa bước 2.

Obligation có khóa issue/required-role/segment phải được suy từ QueryPlan và evidence đã
bind; model chỉ khai claim/group dùng để giải quyết obligation, không được tự bỏ obligation.
Với point-date, dùng ngày của issue; với HISTORY, chia tại các biên applicable segment
đã xác minh, chuyển end inclusive của QueryPlan sang end exclusive đúng một lần.
Coverage ở selector vẫn là **cấu trúc**; coverage cuối QA mới yêu cầu support ngữ nghĩa.
Không yêu cầu selector chạy NLI hoặc biết trước claim của generator.

Không coi một group chứa DIRECT_RULE entail là đã giải quyết mọi role còn lại trong group:
phải có claim nhỏ cho nghĩa vụ đó, hoặc phép kiểm group thực sự kiểm kết luận bao gồm
nghĩa vụ đó. Chốt cách bind role/segment và cách xử lý mâu thuẫn trong ví dụ contract;
không cho model chỉ gắn nhãn group để tái tạo F1. Scope tối thiểu dùng claim nguyên tử
và group bị chặn khi chưa chứng minh được support; suy luận DAG tổng quát không phải
điều kiện để sửa F1. Nếu dùng dependency làm premise, chỉ dùng dependency đã verify
theo thứ tự topo, cùng scope phù hợp; dependency fail không được truyền như fact đúng.

**A2 — Fact binding nhiều issue cần regression riêng.** `validate_claims` hiện chỉ yêu cầu
fact có giao với một issue của claim; `verify_claim_support` dựng một `fact_context` từ
toàn bộ facts của claim rồi dùng lại cho từng issue. Vì vậy claim có hai issue có thể
đưa fact của issue A vào premise chấm issue B. Đây là rủi ro thấy từ mã, chưa đo tác động
trên corpus. Bước 2 phải lọc facts theo issue đang chấm hoặc tách claim/group theo issue;
test phải quan sát premise thực gửi NLI, không chỉ assert verdict cuối. Giữ B0 không có
issue structure, không áp bắt buộc role/HISTORY của C1 lên B0.

**A3 — Ghép evidence chưa đồng nghĩa NLI kiểm được suy luận nhiều nguồn.**
`TransformersNLI.score` trừ hypothesis/context khỏi giới hạn model rồi chia premise thành
cửa sổ; verifier hiện lấy entailment ở bất kỳ cửa sổ nào và veto contradiction ở mọi cửa sổ.
Nối text của group có thể đặt hai tiền đề vào hai cửa sổ khác nhau. Contract phải quy định
joint-support chỉ được công nhận khi phép kiểm nhìn thấy đủ premise liên quan, lưu mapping
window → source/group và không cắt evidence để ép PASS. Nếu chưa có phép kiểm phù hợp,
abstain có diagnostics. Giữ kiểm full-token coverage, score hữu hạn và contradiction;
không thêm model, fine-tuning hoặc hiệu chuẩn ngưỡng như một phần ngầm của bản sửa.

**A4 — Search cần giới hạn và oracle khả thi riêng.** `_projection_entries` trong
`c1_evidence.py` giữ issue trong group key và đánh lại E1… theo thứ tự chọn. Không cộng
chi phí token từng node hoặc deduplicate cùng version qua các issue; phải render lại
projection hoàn chỉnh của mỗi tập. Chốt giới hạn số trạng thái/beam và tie-break trong
config có version; chỉ tune trên dev nếu có dev đã review. Lập oracle vét cạn cho pool
tổng hợp nhỏ để phân biệt thiếu coverage trong tập atom khả dụng, có tập vừa budget,
chứng minh không có tập vừa budget, và dừng do giới hạn search. Pool khả dụng ở đây là
pool **sau admission/rerank/citation/path gates**, không chứng minh corpus không có nguồn.
Nếu vừa thiếu role vừa có atom quá đắt, không quy toàn bộ lỗi thành OVER_BUDGET.
Giữ incumbent đầy đủ nếu đã tìm được trước khi hết search; không để hết search biến READY
thành từ chối. Tối ưu relevance/dedup sau khi đã khả thi là tùy chọn, không cần cho F2.

**A5 — Replay cần artifact, không chỉ hash và claims.** `QAPipeline.run` hiện chỉ trả
response/trace; không trả retrieval result/context/packet, và nhiều early return chưa có
claims/verdict. Bước 4 lưu hoặc tham chiếu artifact bất biến gồm retrieval result, bound
context/packet, raw generator output, parsed claims, support map, NLI premises/windows/scores,
policy/schema/source hashes và model/tokenizer/config. Lưu cả stage lỗi hoặc chưa chạy.
Phân biệt replay tổng hợp verdict từ score đã lưu với chạy lại model; không hứa output
model giống từng byte giữa thiết bị. Kiểm binding path bằng packet upstream đã validate
và hash artifact; `validate_bound_context` một mình không replay cạnh/direction của graph.

`run_paired_retrieval` hiện chạy và lưu retrieval trước khi đọc gold, chưa chạy QA.
Extension phải dùng chính retrieval result đã khóa cho QA, không retrieve lại qua
`QAPipeline.run` để rồi so với context khác; cần adapter retriever replay hoặc entry point
nhận kết quả đã validate. Thực thi và lưu tất cả output QA trước khi mở nhãn để chấm.
Freeze/join có thể đọc gold để kiểm/hash/join; yêu cầu isolation áp dụng cho execution
consumer, không cấm bước chuẩn bị nhãn độc lập này.

**A6 — Metric cũ không phải adapter C1 có sẵn.** `evaluation/metrics.py:case_metrics`
đọc M1 `query_context/evidence_nodes/paths`, lấy role từ query/packet và complete set từ
entity ID; nó không kiểm span, version-role-segment theo claim. `summarize` còn loại
`SKIPPED_UNSUPPORTED` khỏi supported denominator. `retrieval_metrics.py` và
`b0_c1_comparison.py` chấm ranked Article-version, không phải context cuối theo budget.
Bước 5 cần schema nhãn C1 có version và fixture tổng hợp riêng, adapter giữ source IDs,
span, issue, role, ordered path và thời gian; không truyền packet C1 thẳng vào metric M1.
Giữ metric retrieval @k của proposal §4.4; metric final-set-in-budget là báo cáo bổ sung.
Không sửa oracle M1 hoặc fixtures `qa.v1` để chúng trông như benchmark C1.

Định nghĩa trước numerator/denominator, xử lý missing labels/mapping/ERROR/abstention và
alternative gold sets cho từng metric. Giữ toàn bộ query trong ledger và báo mẫu số đủ
điều kiện của từng metric; không ép missing label thành zero hoặc âm thầm bỏ query lỗi.
Citation mở rộng theo path đang là hành vi được assert trong
`test_c1_qa_success_uses_closed_context_and_renders_path_citations`; giữ citation provenance
và phân loại riêng trong audit, không xóa chúng như sửa lỗi mặc định. Risk–coverage cần
confidence/ordering có định nghĩa và nhãn correctness độc lập; chưa có thì NOT_COMPUTED,
không dùng PASS nhị phân làm đường cong. NLI PASS cũng không là nhãn correctness.

**A7 — Giới hạn phạm vi và phụ thuộc ngoài mã.** Không rebuild corpus/index, thay model
pins/split/gold, viết lại graph, tự động sửa answer hoặc tạo framework QA thứ hai.
`evaluation/README.md` chủ yếu mô tả M1 và các giới hạn bàn giao của M1 vẫn có giá trị;
chỉ thêm phân biệt M1/C1 và liên kết hiện trạng, không tuyên bố M1 đã có QA bridge.
`contracts/qa/v1/fixtures/wrong_support_link.json` kiểm action/unit support link riêng,
không phải claim support group của runtime; không migrate qa.v1 trong đợt này.
Reviewed dev/gold và GPU/model cache là phụ thuộc của đánh giá/smoke, không chặn regression
và evaluator tổng hợp. Chưa có chúng thì ghi phần chưa chạy, không dùng smoke để chứng nhận
chất lượng và không tuyên bố đã hoàn tất benchmark.

## 5. Kế hoạch thực hiện đề xuất

Ước lượng cũ 7–10 ngày chỉ là giả định, chưa có căn cứ cho chi phí schema/group NLI,
replay và evaluator mới. Các khoảng thời gian dưới đây là tham khảo, không phải cam kết;
ước lượng lại sau khi khóa contract ở bước 1. Không gộp thời gian gán nhãn hoặc chờ GPU.

| Bước | Công việc và file chính | Sản phẩm / tiêu chí hoàn thành | Ước lượng |
|---|---|---|---|
| 1 | Chuyển probe F1–F3 thành regression; sửa F3, F4; chốt invariants và payload/version theo A1–A3, gồm yêu cầu trả lời về thời gian | Test chứng minh hành vi sai trước sửa; path lặp loại đi qua handoff; baseline; contract có case hợp lệ/âm tính, policy support và nguồn chứng minh mốc hiệu lực rõ trước bước 2 | 0,5–1 ngày |
| 2 | Sửa support contract và verifier F1 trong `generation/context.py`, `verifier.py`, `qa.py` | Coverage theo nghĩa vụ đã được kiểm chứng; neutral không lấp chỗ trống; xử lý evidence kết hợp và DAG có quy tắc | 2–3 ngày |
| 3 | Hoàn thiện selector F2 trong `retrieval/c1_evidence.py`, tích hợp trace ở `c1_pipeline.py` | Tìm được B+C của regression; không bẻ path; giữ eligibility/interval; phân biệt thiếu nguồn, thiếu role, budget và hết search | 1–2 ngày |
| 4 | Tích hợp prompt/parser theo contract đã chốt; lưu structured claims/support map trong trace; khóa version/config/hash của handoff | Evidence → claim → verification → response nhất quán; replay được verdict và citation; generator không nhận gold/audit; B0/C1 giữ thiết lập so sánh đã khóa | 1 ngày |
| 5 | Bổ sung evaluator tập evidence cuối và QA, tận dụng freeze/join/metrics có sẵn | Báo cáo từng tầng và từng query; gold chỉ nạp sau execution; case lỗi vẫn giữ trong mẫu số | 1,5–2 ngày |
| 6 | Chạy smoke thật và review tài liệu | Receipt mới có model/config/hash, latency; cập nhật docs/contract mapping; phân biệt smoke và benchmark | 1 ngày |

Thứ tự phụ thuộc: bước 1 khóa contract → bước 2 và 3 có thể triển khai độc lập trên
contract đã chốt → tích hợp bước 4 → hoàn tất bước 5 → bước 6. Thiết kế artifact replay
và schema nhãn của bước 4–5 bắt đầu ngay khi chốt contract, tránh sửa lại producer sau đó.
Selector kiểm đủ cấu trúc, QA kiểm support của obligations tương ứng; không đánh đồng
hai loại coverage. Có thể so policy cũ bằng replay diagnostic, nhưng ANSWERED phải dùng
policy thống nhất. Không đợi gold/GPU để triển khai và kiểm thử các bước 1–5 bằng fixture.

### Trình tự triển khai và cổng chuyển bước

Ưu tiên chốt tiêu chí QA trước để selector và generator cùng đáp ứng một contract.
Nếu làm tuần tự, thực hiện 1 → 2 → 3 → 4 → 5 → 6; bước 2 và 3 có thể làm độc lập
sau bước 1. Repo đã có selector, generator và verifier: điều chỉnh các thành phần này,
không xây lại luồng sinh câu trả lời hoặc thêm pipeline QA thứ hai.

| Cổng | Điều kiện hoàn thành trước khi chuyển bước |
|---|---|
| Sau bước 1 | Có acceptance examples đủ/thiếu căn cứ cho rule, điều kiện/ngoại lệ, facts và thời gian; chốt schema/version và mapping producer → context → prompt → parser → verifier → trace. Phân biệt support của claim với mức độ trả lời đủ yêu cầu câu hỏi. |
| Sau bước 2 | Ca neutral ở điều kiện bắt buộc hoặc một đoạn HISTORY không còn PASS toàn cục; ca đủ support vẫn PASS. Kiểm chứng phạm vi thời gian và ngăn facts của issue khác tham gia premise. |
| Sau bước 3 | Regression chọn được tổ hợp khả thi trong budget; giữ nhóm path, eligibility và version; có lý do riêng cho thiếu căn cứ, thiếu budget và search exhausted. |
| Sau bước 4 | Contract chạy xuyên suốt với generator giả lập có kiểm soát; claim/support/temporal binding được kiểm tra và lưu đủ để replay. Mốc thời gian trong response có nguồn truy vết; output thiếu yêu cầu bắt buộc không được coi là hoàn tất chỉ vì các claim hiện có đều supported. |
| Sau bước 5 | Evaluator phân biệt lỗi retrieval, selection, generation và verification; có kiểm thử cho câu trả lời đúng nhưng thiếu ý được hỏi. Chỉ tiêu chưa có nhãn được ghi NOT_COMPUTED; giữ các ca lỗi trong mẫu số phù hợp. |
| Sau bước 6 | Chạy model thật với point-date, câu hỏi mốc hiệu lực, điều kiện/ngoại lệ và HISTORY; lưu input/output/trace cùng model/config/hash. Smoke xác nhận hoạt động toàn luồng; chất lượng chỉ được kết luận trong phạm vi tập đã review, không thay thế benchmark. |

Contract prompt/parser phải được thiết kế từ bước 1 và cập nhật đồng bộ khi sửa support
contract ở bước 2; bước 4 hoàn tất tích hợp và replay, không để tới đó mới quyết định
generator phải xuất trường nào. Thiết kế evaluator và trace cũng bắt đầu từ bước 1.

Chuẩn bị bundle/index, dependency và model cache ngay từ đầu để mở đường cho bước 6.
Lần thử CLI ngày 04/10 bị chặn trước retrieval vì thiếu `provision_manifest.json` tại
bundle C1 mặc định; môi trường `.venv` được kiểm tra cũng chưa có các package model cần
thiết. Xác định đúng môi trường/bundle chạy thật trước khi cài đặt hoặc rebuild; việc
chuẩn bị này không mở rộng phạm vi sang xây lại corpus. Fixture có thể mở đường cho
bước 1–5 nhưng không thay thế nghiệm thu bằng model thật.

### Yêu cầu QA về mốc hiệu lực

Chốt trong bước 1 ba loại yêu cầu khác nhau, có thể cùng xuất hiện trong một câu hỏi:

| Yêu cầu của câu hỏi | Căn cứ và hành vi cần kiểm chứng |
|---|---|
| “Tại ngày X, quy định nào áp dụng?” | Eligibility đúng version tại X, giữ kiểm tra biên `[valid_from, valid_to)` và chính sách chuyển tiếp nếu có. `legal_as_of` là thời điểm xét, không phải ngày bắt đầu hiệu lực. |
| “Quy định có hiệu lực từ khi nào/đến khi nào?” | Cần nguồn chứng minh mốc được hỏi, gắn đúng điều khoản/version và phạm vi văn bản. Không suy mốc từ `legal_as_of`, đầu/cuối đoạn HISTORY đã cắt theo query hoặc ngày của văn bản khác. Nếu chưa xác minh được mốc thì không khẳng định một ngày hoặc hiệu lực vô thời hạn. |
| “Trong khoảng thời gian này quy định thay đổi thế nào?” | Support riêng từng đoạn/version; kiểm đủ khoảng được hỏi và thể hiện thay đổi có căn cứ, không dùng một đoạn supported để chứng minh toàn khoảng. |

Hiện context cho câu hỏi point-date không truyền riêng đầy đủ `valid_from`/`valid_to`
của evidence. Ở bước 1, chốt cách biểu diễn căn cứ thời gian: source text/span hoặc
metadata đã xác minh với binding tương ứng; nếu cần trường mới thì cập nhật đồng bộ
schema, producer, prompt, parser và verifier. Không đưa ngày từ metadata chưa xác minh
vào prompt như một sự thật. Không bắt mọi câu trả lời phải liệt kê toàn bộ lịch sử hiệu
lực: chỉ bắt buộc những mốc/phạm vi được hỏi hoặc cần để giải thích kết luận áp dụng.

Yêu cầu trả lời phải được xác định trước generation từ QueryPlan/contract đã kiểm tra,
không chỉ từ danh sách claim do generator tự xuất. Chốt hành vi khi thiếu yêu cầu bắt
buộc theo status/reason hiện hành và mapping tương thích; không tự thêm status công khai.
Việc các claim còn lại đều đúng không bù được một mốc thời gian được hỏi nhưng bị bỏ sót.

### Thiết kế selector cụ thể

1. Tạo các nghĩa vụ `(issue_id, required_role, temporal_segment)` từ QueryPlan đã kiểm tra.
2. Candidate khả dụng phải giữ binding source/version/provenance/citation và eligibility
   từng issue. Tập chọn chỉ gồm seed hợp lệ hoặc nhóm path đầy đủ; không suy eligibility
   từ reranker hoặc regex role.
3. Ưu tiên tìm tập thỏa nghĩa vụ bắt buộc trong budget, sau đó so relevance và độ trùng lặp
   giữa những tập khả thi. Giữ lịch sử lựa chọn để có thể thay candidate đắt bằng tổ hợp khác.
4. Tối ưu trên nhóm có giới hạn; dùng deterministic tie-break. Thử nghiệm beam width trên dev;
   ghi số trạng thái duyệt và lý do dừng. Không tuyên bố tối ưu toàn cục từ search có giới hạn.
5. Đếm token bằng tokenizer đã pin trên evidence body thực tế (`[E#]` + text + delimiter,
   cùng định nghĩa B0 hiện hành), không đổi 4.096 thành budget toàn JSON context; kiểm full prompt + output budget
   riêng trong generator. Không cắt mất câu điều kiện/ngoại lệ chỉ để vừa budget.
6. Packet lưu candidate bị loại và lý do, covered/missing obligations, selected paths,
   token count, selector policy version và input hashes. Context chỉ chiếu các trường cần sinh.

### Thiết kế QA cụ thể

1. Tách kiểm cấu trúc/citation/eligibility khỏi kiểm support ngữ nghĩa.
2. Lập nghĩa vụ hỗ trợ: quy tắc, điều kiện/ngoại lệ, tình tiết áp dụng, kết luận và khoảng thời gian.
   Dùng claims đủ nhỏ, có phạm vi thời gian khi cần; validate phạm vi đó với issue/evidence.
3. Gắn claim với support group và dependency có kiểm chứng. Chỉ dùng facts thuộc issue đó;
   một fact caller không tự trở thành quy tắc pháp lý.
4. Với HISTORY, tổng hợp coverage từ các claim/nhóm support được xác nhận cho từng đoạn,
   không từ toàn bộ ID mà model kê khai. Phải phân biệt được thay đổi giữa các version.
5. Evidence chỉ có vai trò bối cảnh/truy vết không được tính là căn cứ trực tiếp đã được NLI
   xác nhận. Không bắt mọi node trung gian phải entail toàn bộ kết luận.
6. Tính verdict cuối từ support obligations đã giải quyết; nếu thiếu thì abstain có reason
   và diagnostics. Không hạ ngưỡng để làm smoke PASS.
7. Lưu structured claims, support groups, NLI scores và coverage trong trace để evaluator
   tái kiểm. Nếu cần đổi schema công khai, tăng version và viết mapping tương thích.

## 6. Đánh giá và nghiệm thu

Tách các tầng để biết lỗi đến từ retrieval, chọn evidence hay QA:

| Tầng | Đo gì |
|---|---|
| Retrieval | Recall/MRR/nDCG cấp Điều theo mapping exact hiện có |
| Tập sau selection | Complete-Evidence Recall; alternative-set match; span-grounded coverage; role/path recall; temporal coverage |
| Selector | Số query có tập khả thi nhưng bị từ chối; budget violations; latency; chất lượng theo budget |
| QA | Claim support/correctness/recall; unsupported claim; citation correctness/completeness; status và reason-code; risk–coverage |

Với selector token-bounded, báo rõ Complete-Evidence ở **tập đã chọn trong budget**, không
gọi nhầm metric top-k candidate là chất lượng context. Các hàm metric sẵn có có thể tái sử dụng,
nhưng phải có adapter projection sang schema C1 hiện hành và kiểm mapping.

Gold cần alternative complete evidence sets, version/source spans, role/path, thời gian và
nhãn support độc lập. Không lấy regex role, verdict NLI hay fixture làm ground truth.
Thiếu gold thì metric chính thức giữ `NOT_COMPUTED`, không bỏ query khó hoặc tạo nhãn để lấp.

Bộ nghiệm thu tối thiểu:

- Contract: round-trip producer → prompt → parser → binding → verifier → trace; từ chối
  unknown/missing fields, obligation bị bỏ/đổi scope, group ID giả, dependency cycle và
  dependency chưa support. Positive case có claim riêng cho exception và các claim cho
  từng đoạn HISTORY phải PASS khi đủ support, tránh sửa F1 bằng abstain tất cả.
- Multi-issue: cùng source/version được dùng ở hai issue vẫn giữ role/time/fact binding
  riêng; NLI premise của issue B không chứa fact chỉ thuộc A. B0 vẫn không nhận role,
  graph hoặc temporal structure và dùng cùng model/token budget đã khóa.
- Group NLI: hai premise cần kết hợp; chúng nằm trong/ngoài cùng cửa sổ; contradiction ở
  cửa sổ cuối; context/hypothesis quá dài; backend unavailable. Fail closed khi không
  kiểm được joint support, không coi full-token coverage là bằng chứng joint entailment.
- Search: oracle vét cạn pool nhỏ; atom giao nhau, thiếu citation/rerank endpoint, role
  không tồn tại, HISTORY gap, infeasible thật, search exhausted và incumbent đã đủ;
  kết quả deterministic khi đảo input tương đương. Đo số trạng thái và token calls trên
  pool admitted tối đa 100, giới hạn search kiểm được, không chỉ latency smoke.
- Replay/evaluator: fixture riêng cho positive, abstain, malformed output, lỗi model,
  thiếu mapping/label, alternative set và provenance-only citation; đổi hash/claim/score
  bị phát hiện; có thể tổng hợp lại verdict không gọi model/retrieval. Test spy bảo đảm
  gold không vào execution và không mở để chấm trước khi ghi xong output của mọi query.
- F3 end-to-end dùng path upstream thật có hai cạnh cùng loại khác ID; validator-only
  probe hiện tại chưa chứng minh graph policy nhận path đó. Giữ test upstream sai cạnh,
  hướng, endpoint, cycle và interval; không nới traversal policy chỉ để fixture PASS.

- F1: neutral ở điều kiện bắt buộc hoặc đoạn HISTORY không còn tạo PASS toàn cục.
- F2: cùng pool A/B/C phải chọn được B+C; trường hợp thật sự không vừa không cắt nhóm path.
- F3: hai cạnh khác ID cùng loại được chấp nhận; path sai ID/hướng/endpoints vẫn bị chặn upstream.
- Các regression nhiều issue, sai version, biên `[from,to)`, thiếu facts, sửa text/hash/citation,
  claim phụ thuộc nhiều căn cứ và source dài nhiều cửa sổ NLI.
- Mốc hiệu lực: positive case trả đúng mốc có nguồn; bỏ mốc được hỏi; nêu sai mốc;
  lấy `legal_as_of` hoặc đầu đoạn HISTORY đã cắt làm ngày hiệu lực; dùng ngày hiệu lực
  toàn văn bản cho điều khoản có mốc riêng; unknown end không trở thành vô thời hạn.
  Có case tại đúng ngày bắt đầu/kết thúc, chuyển version và căn cứ chuyển tiếp.
  Đánh giá riêng temporal correctness và temporal answer completeness; fixture có
  expected result được review, không dùng verdict NLI làm nhãn chuẩn.
- Perturbation: bỏ evidence duy nhất, thay sai version, bỏ ngoại lệ, cắt mắt xích path,
  chuyển một đoạn HISTORY từ support sang neutral; verdict thay đổi đúng hoặc dùng alternative hợp lệ.
- Giữ candidate budget tối đa 100 và evidence budget chung 4.096 theo cấu hình so sánh;
  tokenizer/model/config/hash phải được ghi để đối chiếu các lần chạy.
- Smoke thật với point-date, câu hỏi mốc hiệu lực, nhiều role và HISTORY; benchmark chỉ công bố khi query/gold/evidence
  đã review và freeze cùng source/index/model revision.

## 7. Kiểm chứng đã thực hiện trong đợt review

Lệnh test dùng Python của `.venv`:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_generation.py tests/unit/test_c1_evidence.py tests/qa_contract tests/integration/test_c1_pipeline.py src/labor_law_rag/evaluation/tests/test_b0_c1_comparison.py -q -p no:cacheprovider
```

Kết quả: **96 passed, 1 failed**. Test fail duy nhất là F4 (dấu phân cách đường dẫn Windows).
Lần đầu Python hệ thống thiếu `bm25s`; lần chạy `.venv` trong sandbox gặp quyền thư mục tạm.
Kết quả trên là lần chạy lại ngoài sandbox đã được cho phép.

Probe cục bộ, không dùng model/network:

```powershell
.venv/Scripts/python.exe tmp/review_evidence_qa_20261003.py
```

Output: `tmp/review_evidence_qa_20261003.json`. Hai file trong `tmp/` là artifact cục bộ bị
gitignore, không phải bộ test đã commit. Probe sử dụng helper fixture của checkout đang review.
Khi triển khai bước 1, chuyển chúng thành regression độc lập trong `tests/unit` và
`tests/integration`, bao gồm trường hợp tích cực và âm tính.

### Kiểm chứng bổ sung của audit kế hoạch

Đã đọc proposal §4.3–4.4, thiết kế C1 ngày 02/10, producer/selector/context/QA/verifier,
freeze/join/paired runner, metric M1 và retrieval, contract/fixture qa.v1 cùng các test
liên quan. Chạy lại probe trên cùng checkout tái hiện F1–F3 đúng như mô tả; đây vẫn là
test double, không phải phép đo model thật.

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_generation.py tests/unit/test_c1_evidence.py tests/unit/test_content_graph_runtime.py tests/unit/test_interval_coverage.py tests/qa_contract tests/integration/test_c1_pipeline.py src/labor_law_rag/evaluation/tests -q -p no:cacheprovider
```

Kết quả audit mới: **155 passed, 1 failed** (11,90 giây); fail duy nhất vẫn là F4 ở
`tests/integration/test_c1_pipeline.py:808`. Lượt trong sandbox bị PermissionError ở
pytest temp directory; kết quả trên là lượt chạy lại ngoài sandbox được cho phép.
Không sửa test để làm baseline xanh. Không chạy model thật hoặc benchmark trong audit.

**Trạng thái sẵn sàng:** có thể bắt đầu bước 1 và sửa F2/F3/F4 theo ràng buộc đã bổ sung.
Toàn bộ kế hoạch chưa sẵn sàng triển khai một mạch: contract/payload và chính sách
joint-support ở A1–A3 cùng yêu cầu/căn cứ mốc hiệu lực phải được chốt bằng acceptance
examples tại bước 1 trước bước 2;
schema nhãn/mẫu số phải khóa trước bước 5. Benchmark và nghiệm thu chất lượng còn phụ
thuộc gold review và model smoke; không coi việc hoàn tất sửa logic là đã đạt các cổng đó.

## 8. Tiến độ triển khai sau review

Ngày 04/10/2026: đã thực hiện và kiểm tra **bước 1** theo thứ tự được chọn
**1 → 3 → 2 → 4 → 5 → 6**. Chi tiết và cổng nghiệm thu:
[receipt bước 1](2026-10-04-evidence-selection-qa-step-1-receipt.md).

F3/F4 đã sửa; F1/F2 có regression `xfail(strict=True)` chờ bước 2/3. Bộ test nghiệm thu
đạt **174 passed, 3 xfailed**. Contract đích đã chốt tại
[C1 support v2](2026-10-04-c1-support-contract-v2.md), kèm acceptance payload và mapping.
Contract v2 chưa được runtime triển khai ở bước 1. Các mục review/audit phía trên giữ
kết quả tại thời điểm review; không dùng baseline cũ thay receipt triển khai này.
Bước kế tiếp là **bước 3**, với kiểm chứng riêng trước khi chuyển bước 2.

Ngày 09/10/2026: **bước 3 đã triển khai**: greedy có fallback tìm tổ hợp atom nguyên
vẹn, giới hạn/cache theo config versioned, phân biệt pool gap, chứng minh over-budget
và search exhausted; selection trace được giữ qua pipeline. F2 chuyển thành regression
thường; hai ca F1 tiếp tục `xfail(strict=True)` cho bước 2. Xem
[biên bản bước 3](2026-10-09-evidence-selection-qa-step-3-receipt.md).
Bước tiếp theo trong thứ tự đã chọn là **bước 2**; contract/context QA vẫn v1.

Ngày 15/10/2026: đối chiếu code hiện tại xác nhận **bước 2 đã triển khai**, các ca F1
không còn xfail. Hoàn tất **bước 4** với receipt `qa-replay.v1`, entry point nhận
retrieval result đã khóa, stage ledger và replay score/binding/citation bằng pipeline
chung. Bộ nghiệm thu kết hợp đạt **435 passed**. Chi tiết và giới hạn trong hai biên
bản ngày 15/10 ở đầu tài liệu. **Bước kế tiếp: bước 5**; benchmark/model smoke chưa chạy.
Nghiệm thu cuối ngày 10/10/2026: **216 passed, 2 xfailed**, Ruff check/format và
`git diff --check` đạt; hai expected failures đều thuộc F1.

Ngày 16/10/2026: **bước 5 đã hoàn tất cổng phần mềm**: adapter C1/B0 từ receipt,
schema nhãn độc lập có version và hash binding, metric evidence cuối/claim/citation/
answer completeness, runner lưu output trước khi mở gold, báo cáo từng query và paired
comparison có kiểm cấu hình. **498 passed**, gồm 44 ca mới cho evaluator. Demo 5 tình
huống và CLI replay/scoring đều chạy được. **Bước tiếp theo: bước 6**; chưa có benchmark
corpus hoặc smoke Qwen/NLI thật. Chi tiết, lệnh tái tạo và giới hạn tại receipt bước 5.
