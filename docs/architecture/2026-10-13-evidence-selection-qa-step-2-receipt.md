# Nghiệm thu bổ sung bước 2: support contract C1 v2

Ngày đối chiếu: 15/10/2026. Code bước 2 đã có trong checkout `b522a5c`;
biên bản bước 3 ngày 10/10 chưa phản ánh triển khai này. Biên bản hiện tại ghi
kết quả kiểm tra lại, không coi ngày kiểm tra là ngày viết toàn bộ implementation.

## Kết quả

`generation/support.py` triển khai nghĩa vụ theo issue/role/segment, answer
requirements suy từ QueryPlan, kiểm binding claim/group, nguồn chứng minh ngày,
fact isolation, dependency và joint support. Producer C1, context, prompt, parser
và verifier cùng sử dụng v2. B0 giữ schema v1 và semantic diagnostic.

Hai regression F1 đã bỏ `xfail`: exception neutral hoặc một đoạn HISTORY neutral
không thể trả ANSWERED. Ca entailment đầy đủ vẫn đạt; contradiction, missing
obligation/requirement và nguồn sai bị từ chối. Kiểm chứng cũng bao gồm group chỉ
được entail ở một phần của nhiều cửa sổ, fact thuộc issue khác, ngày hiệu lực sai,
ngày hỏi khác ngày hiệu lực, dependency chưa supported và claim đúng nhưng bỏ ý.

## Kiểm chứng

Trước thay đổi bước 4, chạy:

```powershell
.venv/Scripts/python.exe -m pytest tests/unit/test_generation.py tests/unit/test_c1_support_v2.py tests/unit/test_c1_evidence.py tests/unit/test_evidence_qa_regressions.py tests/unit/test_runtime_entrypoints.py -q -p no:cacheprovider --tb=short
```

Kết quả: **242 passed**, 1,88 giây; không xfail. Bộ nghiệm thu kết hợp sau bước 4
cũng chạy lại toàn bộ các test này, xem [biên bản bước 4](2026-10-15-evidence-selection-qa-step-4-receipt.md).

## Giới hạn

Đạt cổng phần mềm của bước 2 trên fixture tổng hợp. NLI được điều khiển trong test;
không kết luận độ chính xác của model, chất lượng pháp luật hoặc benchmark từ các
assertion này. Ngưỡng vẫn `calibrated=false`. Temporal source receipt trong acceptance
fixture không chứng nhận corpus thật đã cung cấp đủ receipt.
