# Contract support C1 v2 — quyết định của bước 1

Ngày: 04/10/2026. Phụ thuộc: [kế hoạch review](2026-10-03-evidence-selection-qa-review-plan.md),
đặc biệt A1–A3, A5–A6 và cổng sau bước 1.

**Trạng thái hiện tại, 15/10/2026:** producer/context/prompt/parser/verifier v2 đã
triển khai và được kiểm lại ở [bước 2](2026-10-15-evidence-selection-qa-step-2-receipt.md);
lưu/replay đã nghiệm thu ở [bước 4](2026-10-15-evidence-selection-qa-step-4-receipt.md).
Schema nhãn/evaluator của bước 5 còn dự kiến. Các đoạn dưới nói về trạng thái bước 1
và 3 là ghi nhận lịch sử, không phải trạng thái runtime hiện tại.

**Trạng thái: thiết kế đã chốt để triển khai bước 3 → 2 → 4 → 5.** Đây là contract
đích, chưa phải schema được runtime chấp nhận. Runtime trong bước 1 vẫn dùng context v1
và claim bảy trường. Regression F1/F2 có `xfail(strict=True)` chờ bước 2/3; không tính
chúng là test đã đạt. Chỉ F3/F4 được sửa runtime/test trong bước 1.

Cập nhật 09/10/2026: mục 7 (selector bước 3) đã triển khai với policy
`c1-bounded-feasibility-v1`; F2 đã bỏ xfail. Hai regression F1 còn chờ bước 2.
Context/claim v2 và support verifier vẫn là thiết kế đích; xem
[biên bản bước 3](2026-10-09-evidence-selection-qa-step-3-receipt.md).

## 1. Invariants và phạm vi

- Selector `READY` chứng minh đủ **cấu trúc** trong pool khả dụng và budget. Chỉ QA
  chứng minh support ngữ nghĩa và trả lời đủ yêu cầu. Selector không gọi NLI.
- Server lập toàn bộ obligations và answer requirements trước generation. Model chỉ
  khai claims/groups liên kết tới chúng; không được tạo, sửa, thu hẹp hoặc bỏ nghĩa vụ.
- Claim C1 v2 nguyên tử, thuộc đúng một issue, một role và một temporal scope. Rule,
  exception và từng đoạn HISTORY có claim riêng. Claim về tình tiết áp dụng dùng facts
  thuộc issue đó. Caller fact không được dùng làm premise chứng minh quy tắc pháp luật.
- Evidence giữ binding `(issue, source/version, role, applicable segment, content hash,
  provenance, citation)`. Cùng version ở hai issue không bị gộp mất binding.
- Một DIRECT_RULE supported không giải quyết CONDITION_EXCEPTION neutral dù chúng cùng
  một group. Không bắt mọi node provenance phải entail toàn bộ kết luận.
- Không sửa gold, model pins, ngưỡng, ngân sách chung 4.096, candidate admission ≤100,
  graph policy hoặc contract `qa.v1` DRAFT. B0 tiếp tục context/claim v1, không nhận role,
  graph, temporal obligations; semantic support của B0 giữ phạm vi diagnostic hiện hành.
- Các fixture ở bước 1 là dữ liệu tổng hợp, expected outcome về điều phối; không là nhãn
  pháp lý hoặc bằng chứng chất lượng của Qwen/NLI thật.

## 2. Versions và mapping tương thích

| Thành phần | Hiện tại | Đích C1 |
|---|---|---|
| QueryPlan | `query_compiler` hiện hành | thêm policy `c1-answer-requirements-v1` và `answer_requirements` theo issue; hash bao gồm toàn bộ trường mới |
| EvidencePacketInternal | `schema_version=1` | `schema_version=2`, `support_policy=c1-support-obligations-v2`, bản requirements/obligations server đã kiểm |
| GeneratorContext | `schema_version=1` | `schema_version=2` với ba trường mới: `support_obligations`, `answer_requirements`, `temporal_sources` |
| Output của generator | `{claims, abstain_reason_code?}`, bảy trường claim | exact root `{schema_version:2, claims, support_groups, abstain_reason_code}`; mỗi claim có 12 trường ở dưới |
| Semantic verification | claim verdict và per-evidence scores | policy `c1-support-obligations-v2`; per-group support, resolved/missing obligations và requirements |
| QA trace/replay | `contract=proposal-output-v2` | thêm `trace_schema_version=2` và artifact manifest; không đổi public response |
| Evaluator labels | metric M1 và retrieval Article-version | namespace riêng `c1-qa-labels-v1`; không truyền packet C1 vào metric M1 |
| Public response | `proposal-output-v2` | giữ nguyên keys/status/citations; diagnostics mới nằm trong trace |

Sau bước 2, C1 v1 chỉ được replay với nhãn `LEGACY_DIAGNOSTIC`, không được tự nâng lên
v2 hoặc dùng PASS của v1 để chứng nhận ANSWERED dưới policy mới. Producer, prompt,
parser, binding và verifier phải đổi đồng bộ trong bước 2; bước 4 hoàn thiện lưu/replay.
Input C1 sai/không hỗ trợ version dùng `INSUFFICIENT_EVIDENCE / INVALID_EVIDENCE_PACKET`.
B0 vẫn sinh/parse v1 bằng nhánh riêng đã có. P1 chưa được migrate trong phạm vi này.

Không ánh xạ v1 `evidence_ids` thành nghĩa vụ đã supported: IDs chỉ chứng minh cấu trúc.
Trace v1 không đủ artifacts/scores để replay policy v2 được ghi `NOT_REPLAYABLE` diagnostic.

## 3. Schema đóng

Các object dưới đây dùng exact keys, không nhận unknown/missing fields. ID là chuỗi
không rỗng và duy nhất trong namespace; các list ID không trùng. `relation_types` là
sequence nhãn theo thứ tự cạnh, **được lặp**; `edge_ids` vẫn duy nhất và cùng số phần tử.

`TemporalScope` có đúng một trong hai hình thức:

```json
{"kind":"POINT","legal_as_of":"2024-01-01"}
```

```json
{"kind":"INTERVAL","start_inclusive":"2024-01-01","end_exclusive":"2024-01-06"}
```

Ngày ISO `YYYY-MM-DD`; interval phải có start < end. `null` chỉ dùng ở các trường nêu
rõ cho phép. C1 luôn có scope; không dùng `null` để bỏ kiểm thời gian.

`SupportObligation` có đúng:

```json
{
  "obligation_id":"o-exception",
  "issue_id":"issue-1",
  "required_role":"CONDITION_EXCEPTION",
  "temporal_scope":{"kind":"POINT","legal_as_of":"2024-01-01"},
  "eligible_evidence_ids":["E2"]
}
```

`eligible_evidence_ids` có thể rỗng khi thiếu căn cứ; không xóa obligation tương ứng.
Đây là evidence được bind đúng role/segment, chưa phải evidence được NLI xác nhận.

`AnswerRequirement` có đúng:

```json
{
  "requirement_id":"r-start",
  "issue_id":"issue-1",
  "kind":"EFFECTIVE_START",
  "temporal_scope":{"kind":"POINT","legal_as_of":"2024-01-01"},
  "target":{"document_number":"synthetic-document","provision_path":["ARTICLE:10"],"version_id":"version-1"},
  "question_span":{"start":0,"end":15,"text":"Hiệu lực từ đâu"},
  "required_fact_ids":[]
}
```

`kind` thuộc `RULE_CONTENT`, `APPLICATION`, `EFFECTIVE_START`, `EFFECTIVE_END`,
`HISTORY_SEGMENT`, `HISTORY_CHANGE`. Target có đúng ba keys trên; `version_id` có thể
`null` trước resolution, nhưng phải resolve trước bind một khẳng định ngày. Span là
offset ký tự Python `[start,end)` trong câu hỏi gốc, text phải khớp. Requirement phải
được suy từ QueryPlan đã kiểm: dùng intent/issue, references, time source spans và phần
yêu cầu trong câu hỏi, có receipt policy; không lấy danh sách claim làm nguồn.
Yêu cầu chưa resolve chắc chắn được giữ để abstain; không mặc định mọi câu hỏi hỏi ngày
hiệu lực và không yêu cầu cả lịch sử nếu chỉ hỏi point-date. Các requirement cho rule/role
thường có target được resolve từ nguồn liên quan; `required_fact_ids` là facts thật sự cần
cho APPLICATION, đều thuộc issue. Source span và policy binding nằm trong packet audit.

Claim giữ bảy trường v1 và thêm đúng năm trường:

```json
{
  "claim_id":"c-exception",
  "claim_type":"LIMITATION",
  "text":"Synthetic exception applies only when the required condition holds.",
  "evidence_ids":["E2"],
  "case_fact_ids":[],
  "issue_ids":["issue-1"],
  "depends_on":[],
  "temporal_scope":{"kind":"POINT","legal_as_of":"2024-01-01"},
  "obligation_ids":["o-exception"],
  "support_group_ids":["g-exception"],
  "answer_requirement_ids":["r-exception"],
  "temporal_assertion":null
}
```

`claim_type` giữ RULE/APPLICATION/CONCLUSION/LIMITATION. `issue_ids` phải có đúng một
phần tử; claim đa issue tách thành claims riêng dù cùng text/version. `obligation_ids`
không rỗng, tất cả cùng role/scope/issue của claim. `answer_requirement_ids` có thể rỗng
cho claim bổ trợ; requirements bắt buộc vẫn phải được giải quyết ở cuối QA.

`SupportGroup` có đúng:

```json
{
  "group_id":"g-exception",
  "claim_id":"c-exception",
  "issue_id":"issue-1",
  "required_role":"CONDITION_EXCEPTION",
  "temporal_scope":{"kind":"POINT","legal_as_of":"2024-01-01"},
  "evidence_ids":["E2"],
  "dependency_claim_ids":[],
  "mode":"ATOMIC"
}
```

Một group chỉ một role/issue/scope. ATOMIC có một evidence, không dependency; JOINT
có nhiều evidence hoặc dependency và chịu gate mục 5. Evidence trong group phải nằm
trong `eligible_evidence_ids` của obligation được khai và `claim.evidence_ids`.
Union evidence của các groups bằng claim.evidence_ids; provenance-only evidence giữ
trên packet/path và citation audit, không giả làm group support. Union dependencies
của groups bằng claim.depends_on. Claim và group phải tham chiếu nhau, không có group
mồ côi hoặc group của claim khác. Mỗi obligation chỉ được resolve từ group supported
cho chính role/segment đó; nhiều groups là alternative proofs, không OR theo issue.

Output abstain duy nhất:

```json
{"schema_version":2,"claims":[],"support_groups":[],"abstain_reason_code":"INSUFFICIENT_EVIDENCE"}
```

Output có claims: `abstain_reason_code=null`. Không trộn claims và abstention.

## 4. Sinh obligations, facts và thời gian

Point-date: tích `(issue_id, required_role, POINT(issue.legal_as_of))`. Không dùng
top-level legal_as_of khi issue có thời điểm riêng. Eligibility TRUE phải được replay
với đúng QueryPlan hash, units hash và source proof.

HISTORY: chuyển end inclusive của QueryPlan sang end exclusive **một lần** tại bộ dựng
support contract; giữ QueryPlan gốc. Thu thập start/end của applicable segments đã bind,
clip trong cửa sổ query và sort các biên cùng start/end query. Tạo các đoạn nguyên tử
liên tiếp và tích với mọi required role. Gaps vẫn tạo nghĩa vụ với candidate list rỗng.
Không chuyển end exclusive lần nữa ở verifier/evaluator. Source không có đoạn ứng dụng
được xác minh không được lấp gap. Segment đã cắt là phạm vi được hỏi, không phải ngày
bắt đầu/kết thúc hiệu lực thật của version.

Claim scope phải đúng đoạn nguyên tử/point trên obligation; claim phủ nhiều đoạn phải
tách. Mỗi đoạn có claim riêng và version binding riêng. HISTORY_CHANGE yêu cầu claim
so sánh có dependencies từ hai HISTORY_SEGMENT đã supported, cùng issue, đúng hai đoạn
kề nhau; đây là ngoại lệ có kiểm soát cho dependency scope, không cho phép fact/role
chuyển tùy ý qua đoạn. Nếu chưa kiểm được joint conclusion, abstain.

Facts: verify claim chỉ dùng fact IDs giao với `issue.case_fact_ids`; v2 reject fact chỉ
thuộc issue khác. Rule/limitation NLI không dùng caller facts chứng minh quy tắc. Với
APPLICATION/CONCLUSION, nêu facts là tình tiết caller, không nguồn luật. Required facts
trong requirements phải được bind bởi APPLICATION supported. Test spy kiểm cả premise
và NLI context: fact A không được đi vào phép kiểm issue B. Hai claims cùng version vẫn
chấm riêng để giữ role/scope/facts.

### Chứng minh ngày hiệu lực

Chọn **text/span đã bind và temporal receipt đã kiểm**, không chiếu valid_from/valid_to
chưa xác minh vào prompt. `temporal_sources` là projection tối thiểu của receipt:

```json
{
  "temporal_source_id":"t-start-1",
  "evidence_id":"E3",
  "target_version_id":"version-1",
  "target_document_number":"synthetic-document",
  "target_provision_path":["ARTICLE:10"],
  "boundary":"START",
  "date":"2023-07-01",
  "source_span":{"start":0,"end":41,"text":"Synthetic start date applies: 2023-07-01."}
}
```

Span offsets trên evidence.text, phải khớp text/hash. Receipt audit còn chứa artifact,
content/source hash, locator, review/verification basis và binding nguồn → **target**
version/document/provision/boundary/date. Một điều về hiệu lực của văn bản có thể khác
điều đang hỏi; evidence_id là nguồn của mốc, target_version_id là điều được mốc đó áp
dụng. Cross-source binding phải được xác minh, không tự lấy ngày toàn văn bản cho điều
khoản có ngày riêng. Prompt chỉ nhận record sau kiểm receipt; record không có chứng cứ
hoặc binding target thiếu/CONFLICT không được chiếu như fact.

Claim về ngày có `temporal_assertion` với exact keys
`{temporal_source_id, target_version_id, boundary, date}` và values khớp record đã bind.
NLI chấm claim.text với source span và identity target đã kiểm; binding ngày exact là
gate riêng, không để NLI xác nhận một ngày sai. `legal_as_of`, biên HISTORY cắt và ngày
nguồn khác không thay thế record này. `EFFECTIVE_END` thiếu ngày xác minh → thiếu
requirement → abstain; end unknown không thành "vô thời hạn". Receipt
OPEN_ENDED_VERIFIED chỉ cho phép nói chưa xác định mốc kết thúc trong phạm vi closure
đã xác minh, không khẳng định hiệu lực vĩnh viễn. Khi question hỏi mốc end chính xác mà
không có ngày, các claims đúng còn lại không đủ để trả ANSWERED.

Các phép kiểm eligibility vẫn giữ `[valid_from,valid_to)`: tại start nhận version mới,
tại end loại version cũ; nguồn TRANSITION đúng scope phải supported nếu requirement
yêu cầu chuyển tiếp. Ngày được khẳng định và ngày xét áp dụng là hai dữ liệu riêng.

## 5. Semantic policy và dependencies

1. Kiểm exact schema, IDs, scope, roles, facts, source hashes/citations/eligibility và
   path upstream trước NLI. Obligations/requirements trong context phải bằng bản server
   suy lại từ QueryPlan+packet, không tin bản generator tự dựng.
2. Verify claims theo topo. Không tồn tại dependency, cycle, dependency cùng issue sai
   scope hoặc dependency chưa SUPPORTED đều fail. DAG tổng quát không là điều kiện của
   bước 2: nếu backend chưa kiểm được dependency/joint premise thì abstain diagnostic.
3. ATOMIC: NLI đúng source, claim, scope. Kiểm full-token coverage, scores hữu hạn và
   contradiction mọi window. Entailment ở một window chỉ support claim đó, không role
   khác, source khác hoặc đoạn khác.
4. JOINT: premise gồm toàn bộ evidence được khai + dependencies đã supported đúng
   scope; lưu mapping token/window → source/group/dependency. Chỉ công nhận khi phép
   kiểm nhìn thấy đồng thời toàn bộ premise liên quan. Chính sách tối thiểu chấp nhận
   group khi toàn premise vào một window có entailment; nhiều window mà không window
   nào chứa đủ premise → `JOINT_SUPPORT_UNVERIFIED`, không lấy entailment một source
   làm joint entailment. Backend thiếu mapping → fail closed. Không cắt text để ép PASS.
5. Contradiction ở bất kỳ source/window thuộc support group của claim là veto; không
   chọn bỏ window cuối. Dependency failed không được thêm như fact đúng. Evidence chỉ
   provenance không được NLI chấm như direct support, vẫn phải giữ citation audit.
6. Resolve nghĩa vụ từ groups/claims đã supported. Resolve requirement khi claim atomic
   có nội dung trả đúng loại yêu cầu, scope/target/facts/mốc hợp lệ và semantic support.
   Việc gắn requirement ID không tự chứng minh nội dung trả lời: ví dụ RULE_CONTENT
   không resolve EFFECTIVE_START nếu temporal_assertion=null. HISTORY_CHANGE phải có
   kết luận thay đổi được kiểm, không chỉ kê hai version. Mọi claim được đưa ra đều phải
   supported; mọi nghĩa vụ/requirement bắt buộc đều resolved mới PASS/ANSWERED.

Ngưỡng NLI giữ policy diagnostic hiện hành (`calibrated=false`), không tune trong đợt
sửa logic. Joint support có nhiều window không được coi là đã giải quyết nhờ coverage
token đầy đủ. Full-token coverage là điều kiện vận hành, không bằng chứng ngữ nghĩa.

## 6. Mapping lỗi ra response hiện hành

| Lỗi | Status/reason công khai | Diagnostic trong trace |
|---|---|---|
| Sai context/packet/version/receipt | INSUFFICIENT_EVIDENCE / INVALID_EVIDENCE_PACKET | stage, schema/binding violation |
| Claim thiếu/trường lạ/ID group giả/cycle/sai scope | INSUFFICIENT_EVIDENCE / UNSUPPORTED_CLAIM | invalid_claim/group/dependency |
| Neutral/contradiction/thiếu obligation hoặc yêu cầu được hỏi | INSUFFICIENT_EVIDENCE / UNSUPPORTED_CLAIM | MISSING_SUPPORT_OBLIGATION / MISSING_ANSWER_REQUIREMENT / CONTRADICTED_SUPPORT |
| Joint chưa được chứng minh do tách window | INSUFFICIENT_EVIDENCE / UNSUPPORTED_CLAIM | JOINT_SUPPORT_UNVERIFIED |
| NLI unavailable/coverage hoặc scores không hợp lệ | INSUFFICIENT_EVIDENCE / SEMANTIC_VERIFICATION_UNAVAILABLE | backend/window/score failure |
| Selector thiếu coverage/budget/search exhausted | INSUFFICIENT_EVIDENCE / reason của selection | theo bảng mục 7 |
| Time chưa resolve | NEED_TIME_CLARIFICATION / reason hiện hành | requirement/time source chưa resolve |

Không thêm status công khai. Diagnostics riêng biệt giúp phân biệt claim sai với câu
trả lời đúng từng claim nhưng bỏ mốc được hỏi. Giữ citations mở rộng theo path trong
response; trace phân loại supporting/context/provenance theo claim/group, không gọi
tất cả citation là semantic support.

## 7. Contract cho bước 3 (selector)

Atom là seed hợp lệ hoặc path nguyên vẹn sau admission/rerank/citation/path gates.
Phương án phải render lại toàn projection (đánh lại E1…, delimiter, giữ issue key),
đếm tokenizer pinned; không cộng chi phí node hoặc gộp version qua issue.

Chốt config đích `selector_policy_version=c1-bounded-feasibility-v1`,
`max_search_states=4096`, `max_token_evaluations=4096`. Đây là giới hạn vận hành ban
đầu, không tuyên bố đã tune dev. Giữ greedy nhanh; khi thiếu coverage duyệt tổ hợp atom
có giới hạn bằng thứ tự deterministic, cho phép thay atom đắt. Tie-break bằng coverage
bắt buộc, reranker relevance giảm dần, rồi sorted `(issue_id, source_entity_id, path_id,
unit_id)`; không tối đa hóa gain/token thuần túy. Nếu chọn DFS/backtracking, không dùng
beam width; mọi pruning/giới hạn phải được ghi trong trace. Count states/token calls
được cache theo tập atom chuẩn hóa và dừng trước khi vượt giới hạn.

| Kết quả | Reason/điều kiện |
|---|---|
| Có tập khả thi | READY; giữ incumbent đầy đủ kể cả hết giới hạn sau đó |
| Atom pool thiếu role | MISSING_REQUIRED_EVIDENCE_ROLE; không gọi thiếu corpus |
| Atom pool thiếu interval | HISTORY_COVERAGE_GAP với missing_segments |
| Toàn pool đã khả dụng nhưng không có căn cứ | dùng reason nguồn/citation/gates hiện hành và diagnostics |
| Đã duyệt đủ mọi tổ hợp có thể đủ, không tổ hợp nào vừa budget | MANDATORY_PROOF_OVER_BUDGET; lưu exhaustion/proof basis |
| Chưa tìm được tập và chưa chứng minh bất khả thi trước giới hạn | SELECTION_SEARCH_EXHAUSTED |

Không chứng minh infeasible từ tổng token atom vì overlap/render không cộng được.
Không prune supersets chỉ vì một subset vượt token nếu chưa chứng minh monotonicity
với tokenizer/render. Oracle vét cạn độc lập pool nhỏ dùng renderer/counter thực tế,
so feasibility/status và tính deterministic khi đảo input. Test states/token calls với
pool admitted 100. `c1_pipeline._full_result` phải mở allow-list trace selection cho
policy/input hashes, atom exclusions, search counters/stop reason/proof basis.

## 8. Mapping producer → context → prompt → parser → verifier → trace

| Nơi triển khai | Công việc bắt buộc theo contract |
|---|---|
| query_compiler / requirement builder | xác định yêu cầu từ câu hỏi/issue trước generation, bind spans/targets/facts, hash policy và QueryPlan |
| c1_evidence / c1_pipeline._full_result | tạo obligations từ source đã bind; giữ packet audit, projection v2, selection trace allow-list |
| context.validate_generator_context | exact v2 keys, scopes/IDs; cho phép repeated relation labels, cấm duplicate edge IDs |
| verifier.validate_bound_context | suy lại obligations/requirements; so packet/context/QueryPlan, proof ngày/source span/target; replay path bằng upstream packet đã validate |
| context.prompt_messages | hướng dẫn 12 keys claim + groups và abstention; chỉ projection facts/roles/segments/obligations/requirements/temporal sources, không gold/audit/hash receipt |
| qa._parse_claims + verifier.validate_claims | parse v2 output/groups đồng bộ; không silently drop unknown keys; bind requirements/group/scope/facts/dependency |
| verifier.verify_claim_support | NLI group/source/window theo policy mục 5; resolve obligations và completeness riêng, không tái sử dụng facts issue khác |
| qa.QAPipeline | ANSWERED chỉ khi final PASS; giữ public status/citations; trace gồm cả early return/failure stages |
| evaluator/replay | dùng artifacts bất biến của chính retrieval đã chạy, không retrieve lại; replay scores/binding/coverage độc lập không gọi model |

Thiết kế trace v2: manifest tham chiếu artifacts content-addressed cho retrieval result,
upstream packets, bound context/packet, raw generator output (kể cả malformed), parsed
claims/groups, premises, hypothesis, source token ranges, NLI windows/scores, obligation
và requirement ledger, response/citation classifications. Mọi stage có `NOT_RUN`,
`SUCCEEDED` hoặc `FAILED` cùng reason; artifact chưa tồn tại ghi null, không bịa claims
ở early return. Hash canonical JSON UTF-8, sorted keys, separators `,`/`:`, không NaN;
artifact file hash SHA256 trên bytes. Manifest lưu policy/schema/config/source/index/
model/tokenizer revision và hashes. Tampering claim/score/hash phải bị phát hiện.

Replay score aggregation khác chạy lại model: chỉ hứa replay verdict/citations từ
artifacts đã khóa, không hứa model cho cùng bytes trên mọi thiết bị. QA paired runner
phải dùng retrieval result đã lưu, chạy/lưu tất cả QA output trước khi mở labels.

Thiết kế labels `c1-qa-labels-v1`: mỗi query giữ independent correctness/support labels,
required answer units (gồm temporal targets), alternative complete evidence sets với
source/version/span/issue/role/segment/ordered path; confidence ordering nếu có để tính
risk–coverage. Mỗi metric có eligible ledger và numerator/denominator riêng. ERROR và
abstention vẫn giữ trong ledger và denominator mà metric định nghĩa. Missing label/
mapping không tự thành zero; metric cần nó ghi NOT_COMPUTED và báo số lượng thiếu.
Final-set-in-budget tách retrieval @k. NLI verdict/regex role/fixture không là gold.

## 9. Acceptance examples phải dùng khi triển khai bước 2/4/5

Các ví dụ sau là expected outcome tổng hợp; không khẳng định runtime v1 đã thực hiện.
Payload JSON đầy đủ rule/exception: [fixture](../../tests/fixtures/c1_support_v2_examples.json).

| ID | Đầu vào/thay đổi | Expected outcome |
|---|---|---|
| P-rule-exception | c-rule/E1/o-rule + c-exception/E2/o-exception, mỗi group role đúng, cả hai entail | PASS, ANSWERED |
| N-neutral-exception | E1 entail, E2 neutral; model khai cả obligations | FAIL missing o-exception, UNSUPPORTED_CLAIM |
| N-omit-exception | chỉ sinh c-rule dù selector READY | FAIL missing o-exception/requirement; không ANSWERED |
| N-relabel-group | g-exception dùng E1 DIRECT_RULE thay E2 | reject binding trước NLI |
| N-mixed-role | g-rule thêm E2 CONDITION_EXCEPTION để lấy entail E1 | reject group role binding, không che neutral |
| N-contradiction | E2 contradiction bất kỳ window, kể cả window cuối | FAIL, không bỏ source/window để lấy PASS |
| P-facts | APPLICATION dùng fact-1 thuộc issue-1 + nguồn luật đúng role, entail | PASS khi requirements đủ |
| N-facts | claim issue-2 dùng fact-1 chỉ thuộc issue-1 | reject; NLI spy không bao giờ nhận fact-1 ở issue-2 |
| P-history | query 01–10/01 inclusive → [01,11); E1 [01,06), E2 [06,11), claims riêng mỗi segment/version đều entail | PASS đủ role×segment; chuyển end đúng một lần |
| N-history-neutral | đoạn thứ hai neutral | FAIL missing obligation đoạn [06,11) |
| N-history-gap | evidence đoạn sau bắt đầu 07/01 | thiếu [06,07) dù toàn claim còn lại supported |
| N-history-shrink | model khai scope [01,06) cho obligation [06,11) hoặc xóa nó | reject scope / thiếu obligation |
| P-joint | hai nguồn cùng role cần kết hợp, toàn premise cùng window, joint entail | SUPPORTED đúng group, không đòi từng source entail toàn claim |
| N-joint-window | hai premises rơi hai windows, chỉ một window entail | JOINT_SUPPORT_UNVERIFIED; abstain |
| N-joint-backend | backend unavailable/NaN/thiếu coverage hoặc mapping | SEMANTIC_VERIFICATION_UNAVAILABLE |
| P-dependency | predecessor supported cùng issue/scope, kết luận JOINT đủ một window | PASS nếu mọi requirement đủ |
| N-dependency | predecessor neutral, ID giả, cycle hoặc scope khác | fail, không truyền predecessor như fact |
| P-start-date | hỏi start, t-start nguồn/span/target verified, date exact và claim entail | PASS; date không phải legal_as_of |
| N-omit-date | rule supported nhưng không có claim về start được hỏi | missing r-start; UNSUPPORTED_CLAIM |
| N-wrong-date | temporal_assertion khác record hoặc claim.text nêu ngày khác | reject exact binding hoặc FAIL semantic support |
| N-as-of-date | lấy legal_as_of làm start dù không có temporal source | reject / missing temporal requirement |
| N-clipped-date | dùng start segment HISTORY đã clip làm ngày hiệu lực | reject temporal binding |
| N-document-date | source nói start văn bản khác / điều có mốc riêng | reject target binding |
| N-unknown-end | valid_to unknown, model nói vô thời hạn hoặc ngày tùy ý | thiếu source/requirement; abstain |
| P-boundaries | X=valid_from và X=valid_to, version switch có nguồn transition | nhận version mới tại start, loại cũ tại end; transition phải supported |
| N-output | unknown/missing field; group không tồn tại hoặc nhóm của claim khác | parser/binding reject, không NLI |
| P-provenance | path có node trung gian chỉ truy vết | citation giữ nguyên; audit PROVENANCE, không tính semantic support |

Các negative payload có expected stage/reason trong fixture; áp dụng mutation lên bản
positive, không sửa gold. Test round-trip v2 qua runtime là cổng bước 2/4, không gọi
việc đọc được fixture là đã hoàn tất round-trip.
