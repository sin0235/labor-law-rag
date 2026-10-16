# Contract đánh giá evidence cuối và QA — v1

Phạm vi bước 5 của kế hoạch Evidence → QA. Implementation:
`evaluation/qa_projection.py`, `qa_metrics.py`, `qa_evaluation.py`.
Không thay schema `qa.v1`, runner M1, prompt, model pins hoặc policy QA.

## Thực thi và cô lập nhãn

`run_evaluation(cases, output_root, gold_path=None, pipelines=None,
evaluation_mode="SYNTHETIC")` trả `(run_dir, run_manifest)`.
Mỗi case có `case_id`, `system` (`B0` hoặc `C1`) và đúng một trong:

- `retrieval_result`: kết quả retrieval đã khóa. Runner gọi chính
  `pipelines[system].run_from_retrieval(..., artifact_dir=...)`, không retrieve lại.
- `receipt`: `{directory, manifest_sha256}`. Runner kiểm checksum/source revision,
  replay quyết định nếu có, rồi giữ một bản receipt tại run hiện tại. Receipt exception
  được giữ dưới dạng lỗi thực thi, không tuyên bố replay được quyết định chưa tồn tại.

Case có thể kèm `article_mapping` ánh xạ source ID → Article-version ID từ metadata
upstream, và `confidence: {value, policy, higher_is_better}` từ policy được định nghĩa
trước khi chấm. Các trường này không được truyền vào QA/model. Không suy Article từ ID.
ID case/system trùng hoặc envelope sai bị từ chối trước execution.

Runner ghi `inputs.json`, mọi receipt, `outputs/case_NNNN.json` và `execution.jsonl`
**trước khi mở hoặc hash gold**. Exception từng query vẫn tạo record; query tiếp theo
tiếp tục chạy. Gold không tồn tại/sai schema tạo báo cáo FAILED sau execution.
Không cung cấp gold là chế độ chạy để lấy output cho reviewer: metric cần nhãn giữ
`NOT_COMPUTED`. Có thể chấm lại receipt với nhãn sau review mà không gọi model.

`SUCCEEDED` của run chỉ nghĩa execution/scoring không gặp exception, không phải mọi
câu trả lời đúng. QA abstention có kiểm soát là một output hợp lệ; điểm đúng/sai và lý do
vẫn nằm trong record. Báo cáo giữ tất cả status, kể cả unsupported, abstention và ERROR.

## Schema nhãn độc lập

Gold là JSON `{schema: "evidence-qa-gold.v1", evaluation_mode, cases: [...]}`.
Mode là `SYNTHETIC` hoặc `REVIEWED` và phải khớp run; mode là khai báo của caller,
không phải chứng nhận tự động về người review. Case được join bằng `(case_id, system)`.
Thiếu một case giữ `gold_status=MISSING`; case thừa/trùng trong gold là lỗi.
Không dùng regex role, NLI verdict hoặc obligation do runtime sinh làm nhãn chuẩn.

Ví dụ case chưa có review output:

```json
{
  "case_id": "example-1",
  "system": "C1",
  "evidence": {
    "alternatives": [[{
      "source_entity_id": "version-A",
      "issue_id": "issue-1",
      "role": "DIRECT_RULE",
      "temporal_scope": {"kind": "POINT", "legal_as_of": "2024-01-01"}
    }]]
  },
  "requirements": [{"requirement_id": "rule", "temporal": false}],
  "decision": {"status": "ANSWERED", "reason_code": null}
}
```

- `evidence.alternatives`: các bộ căn cứ đầy đủ thay thế nhau. Mỗi slot C1 bắt buộc
  version (`source_entity_id`), issue, role và temporal scope. Scope là POINT hoặc
  INTERVAL với `start_inclusive`, `end_exclusive`. Không cộng coverage từ hai alternative
  khác nhau để tạo một bộ hoàn chỉnh. Nhãn B0 dùng source ID, không tự thêm role/time.
- Slot tùy chọn có `source_span: {unit_id, start, end, text_sha256, span_sha256}`.
  Offset là chỉ số ký tự Python `[start,end)` trong **text_raw của logical unit**,
  không phải byte PDF/HTML. Hai checksum dùng UTF-8 SHA-256 của toàn text và đoạn text.
  Provenance artifact/locator/hash gốc vẫn được giữ riêng trong projection và receipt.
- `evidence.paths`: các path bắt buộc `{issue_id, steps}`; mỗi step gồm `edge_id`,
  `edge_type`, `traversal_direction`, đúng thứ tự. Không suy hướng từ danh sách edge ID.
- `evidence.feasible_in_budget`: nhãn boolean độc lập về tồn tại tập khả thi trong
  pool/budget đã khóa, dùng riêng cho metric từ chối sai của selector.
- `requirements`: danh sách yêu cầu trả lời do reviewer định nghĩa, có ID riêng và
  cờ `temporal`. Không dùng ID obligation/requirement runtime làm oracle tự động.
- `decision`: status kỳ vọng và tùy chọn reason-code. Đây là nhãn theo câu hỏi,
  không cần gắn với một output cụ thể.
- `retrieval`: schema gold của `evaluate_ranked_retrieval`; giữ metric @10/50/100.

Sau khi xem output, thêm `qa_review`:

```json
{
  "output_sha256": "<hash trong execution.jsonl>",
  "answer_correct": true,
  "claims": [{
    "claim_id": "c-0", "correct": true, "supported": true,
    "requirement_ids": ["rule"]
  }],
  "citations": [{
    "evidence_id": "E1", "correct": true,
    "classification": "SUPPORTING", "requirement_ids": ["rule"]
  }]
}
```

Hash khóa response, diagnostic claims/trace và context/packet nguồn bằng canonical JSON;
chỉ loại đường dẫn `artifact_manifest` phụ thuộc vị trí lưu. Nhãn cũ không được áp cho
output hoặc evidence mới. Nhãn claim phải phủ đúng toàn bộ validated claims đã lưu;
nhãn citation phải phủ đúng toàn bộ citation trong response. Thiếu nhãn trả
`NOT_COMPUTED`, không coi claim chưa chấm là sai hoặc đúng. Các claims mang assertion
mốc thời gian hoặc scope INTERVAL cần thêm `temporal_correct` để tính temporal correctness.
Citation có classification độc lập `SUPPORTING`, `CONTEXT` hoặc `PROVENANCE`;
phân loại của runtime được lưu riêng để đối chiếu, không thay nhãn độc lập.

## Tử số, mẫu số và trường hợp thiếu dữ liệu

| Metric | Tử số / mẫu số của một query |
|---|---|
| `evidence_slot_recall` | Slot khớp đủ version/issue/role/time và span nếu được khai / số slot; lấy alternative có recall cao nhất |
| `alternative_set_match` | 1 nếu có một alternative đủ slot và đủ mọi path bắt buộc đã khai; mẫu số 1 |
| `complete_evidence_in_budget` | Như alternative-set match và token ≤ budget; 0 nếu không; mẫu số 1 |
| `role_recall` | Slot khớp version/issue/role / số slot, bỏ điều kiện time/span |
| `temporal_coverage` | Slot khớp version/issue/role và phủ đủ scope / số slot; hợp nhất khoảng cùng version, không lấy ngày đầu làm toàn khoảng |
| `span_grounded_recall` | Như slot recall nhưng yêu cầu mọi slot gold có source_span; thiếu span gold thì NOT_COMPUTED |
| `ordered_path_recall` | Path khớp issue và toàn chuỗi step / số path bắt buộc |
| `budget_violation` | 1 khi số token đo được vượt budget / 1; thiếu bộ đếm thì NOT_COMPUTED |
| `feasible_selection_rejection` | 1 nếu selector không READY / 1, chỉ đủ điều kiện khi gold xác nhận có tập khả thi |
| `generated_claim_support/correctness` | Validated claim được reviewer đánh dấu supported/correct / tổng validated claims |
| `unsupported_claim_rate` | Validated claim được đánh dấu không supported / tổng validated claims |
| `generated_requirement_recall` | Yêu cầu được claim vừa correct vừa supported giải quyết / tổng yêu cầu độc lập |
| `answer_requirement_recall` | Như trên nhưng chỉ credit khi response ANSWERED; abstention/ERROR là 0 trên tổng yêu cầu đã có nhãn |
| `temporal_answer_completeness` | Như answer recall, chỉ xét yêu cầu có temporal=true |
| `temporal_claim_correctness` | Claim thời gian có temporal_correct=true / tất cả claim thời gian; thiếu nhãn bất kỳ claim thời gian thì NOT_COMPUTED |
| `citation_correctness` | Citation được chấm correct / tổng citation trả ra, gồm cả citation truy nguồn |
| `citation_completeness` | Yêu cầu có citation correct và SUPPORTING / tổng yêu cầu; PROVENANCE/CONTEXT không lấp thiếu căn cứ |
| `answer_correctness` | Boolean độc lập / 1, chỉ trên response ANSWERED đã được review đúng hash |
| `status_accuracy/reason_accuracy` | Quyết định khớp nhãn / 1; reason còn yêu cầu status khớp |

Mẫu số 0 trả `NOT_COMPUTED`; thiếu mapping/nhãn có reason riêng. Nếu không thể quan sát
evidence vì lỗi artifact/mapping, metric evidence không được bịa thành 0. Record vẫn
nằm trong `total_queries`; answer recall của ERROR là 0 khi có yêu cầu đã gán nhãn.
Tập evidence quan sát được nhưng thiếu căn cứ bắt buộc có complete-evidence=0 ngay cả
khi chưa chạy tokenizer; nếu tập đã đủ căn cứ mà thiếu token count thì không chứng nhận
được complete-evidence-in-budget.
Metric generated nói về validated diagnostic claims, không chấm JSON hỏng như claim.

Summary có macro mean trên các query đủ nhãn, `eligible_queries`, `total_queries`, số
NOT_COMPUTED theo reason và tử/mẫu số cộng gộp khi metric có dạng tỷ lệ cộng được.
Không cộng tử/mẫu số MRR như một tỷ lệ recall. Không loại unsupported khỏi ledger.

Risk–coverage chỉ tính khi mọi query ANSWERED có confidence hữu hạn từ cùng policy
và nhãn answer_correct độc lập. Gom ties thành một threshold; coverage chia cho toàn
bộ query, risk chia cho số query được nhận tại threshold. Thiếu ordering/label giữ
NOT_COMPUTED. Không dùng NLI PASS làm confidence hoặc correctness.

Paired delta C1−B0 yêu cầu cùng case ID, QueryPlan, token budget, metadata model/NLI,
threshold/prompt policy đã ghi. Recall yêu cầu/citation còn yêu cầu bộ requirements
độc lập giống nhau. Thiếu pair/nhãn hoặc cấu hình khác thì không tính delta; vẫn báo
tổng case ID và số pair đủ điều kiện. Đây là kiểm tra metadata đã ghi, không chứng
nhận model cache hoặc split/gold ngoài receipt.

## Chạy và xem sản phẩm

CLI nhận JSON list case dùng receipt; đường dẫn receipt tương đối tính từ file cases:

```powershell
.venv/Scripts/python.exe -m labor_law_rag.evaluation.qa_evaluation --cases cases.json --gold gold.json --output-root artifacts/runs/qa-evaluation
```

Sau khi cài package editable có alias `labor-law-evaluate-qa`. Python entry point
cho paired execution nhận các QAPipeline đã cấu hình qua `pipelines={"B0": ..., "C1": ...}`.

Run có REPORT.md, records.jsonl, summary.json, execution ledger, frozen inputs,
gold canonical đã chấm, copies receipts, source/output hashes và thời gian execution.
Replay latency chỉ là thời gian replay, không được coi là latency model thật.
M1/qa.v1 vẫn giữ phạm vi riêng. Reviewed gold, benchmark corpus và smoke model thật
thuộc công việc tiếp theo; SYNTHETIC chỉ chứng minh logic phần mềm.
