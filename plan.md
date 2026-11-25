# Phân công song song: Toàn (dữ liệu) và Sáng (model)

Trạng thái: bản nháp AI, chưa được Trần Phúc Toàn duyệt. Kế hoạch gốc: `docs/plans/2026-11-01-ke-hoach-tong-the.md` (GĐ3–GĐ6) và `docs/plans/2026-11-01-ba-moc-khe-dense.md`.

## Nguyên tắc để chạy song song

- Hai người chỉ phụ thuộc nhau qua **một hợp đồng file** là `train_pairs.jsonl` (mô tả ở dưới). Sáng code và test trên fixture giả theo hợp đồng này, không cần chờ dữ liệu thật.
- Mỗi người làm trên một nhánh riêng tách từ `chore/on-dinh-2026-11-01`: `feat/du-lieu-train` (Toàn) và `feat/train-dense` (Sáng). Hai người sửa các file khác nhau (bảng ở cuối), nên khi merge sẽ không xung đột.
- Sáng không đọc file test/holdout/gold. Trainer chỉ nhận `train` và `dev` trong `train_pairs.jsonl`.
- Code đã có trên nhánh (commit `3b1cd60`): khe dense nhận `dense_model={name, revision}`, builder index có `--model-name`. Sáng dùng lại phần này, không viết lại.

## Data dùng chung (đã đẩy 01/11/2026)

- Kaggle dataset private: `llllluuuuu/tlcn-shared-corpus-v49`. Cần thêm Sáng làm collaborator trên web Kaggle.
- Nội dung khớp snapshot C1 v49 (`C1_V49_SNAPSHOT_TIME`), không chứa query, gold hay eval manifest:
  - units C1: `data/processed/expand/2026-09-04/fair_eval_v48_data_repair/logical_units/logical_retrieval_units.jsonl` (26103 units, sha256 `03e73f25...`);
  - catalog `.../catalog/expanded.json`;
  - bundle C1 đã ở trạng thái PREPARED (metadata + sparse, chưa có dense): `artifacts/indexes/expand/fair_eval_v48_data_repair/c1`. Sáng dựng dense bằng `complete_provision_indexes(..., model_name=...)`;
  - graph `.../review_repair_v48/prepared_data_native/graph`.
- `SHARED_MANIFEST.json` ghi sha256 từng file. Cả 23 file đều đã đối chiếu với `prepared_cpu_transfer.json` và `provision_manifest.json`. Nguồn: `prepared_data.payload` (sha256 `e2b86d30...`). Bản manifest lưu ở `artifacts/reports/expand/shared_corpus_v49_2026-11-01/`.
- Kaggle tự giải nén file tar thành thư mục `shared_corpus_v49/`, giữ nguyên path tương đối. Trong `provision_manifest.json`, `source.*.path` vẫn là path tuyệt đối `/kaggle/temp/...` của lượt chạy cũ. Các path này còn có hiệu lực: `_load_prepared_bundle` kiểm cả path đã resolve lẫn sha256 (`indexing/provision.py`, khoảng dòng 352–358). Vì vậy trên Kaggle phải chép toàn bộ `shared_corpus_v49/` vào `/kaggle/temp/fair_eval_v30_provision_scope/project/` (thư mục này cũng ghi được), rồi chạy `complete_provision_indexes` từ đó. Không nới phép kiểm path.

## Hợp đồng `train_pairs.jsonl` (khóa trước khi tách việc)

Mỗi dòng là một câu hỏi:

```json
{
  "query_id": "str, duy nhất",
  "query": "str, văn bản gốc chưa tách từ",
  "query_time": "YYYY-MM-DD hoặc null",
  "split": "train | dev",
  "family_id": "str, dùng cho group split",
  "origin": "OFFICIAL_QA | SYNTHETIC",
  "positives": ["unit_id", "..."],
  "negatives": [{"unit_id": "str", "type": "N_LEX | N_STRUCT | N_TEMP"}]
}
```

- `unit_id` và văn bản lấy từ units của provision bundle (`unit_id`, `retrieval_text`), cùng snapshot với index C1. Trainer nạp text theo `unit_id`, không chép text vào file này.
- Kèm theo file là receipt: sha256 của file, sha256 units, code revision, số câu theo split/origin, số negative theo loại và số mẫu bị loại theo lý do.
- `positives` có thể nhiều phần tử, vì loss là InfoNCE trung bình trên các positive.
- Nếu cần đổi schema thì hai người thống nhất trước. Người đổi phải sửa fixture của Sáng trong cùng commit.

## Toàn: dữ liệu (GĐ3)

1. [T] Chốt các quyết định đầu vào: gold trên văn bản hết hiệu lực (a/b/c), danh sách nguồn Q&A và điều khoản sử dụng, có mở rộng bộ eval không.
2. Đóng băng bộ eval chính cho Q1/Q2: manifest có danh sách câu, checksum và mẫu số chấm.
3. Pool train/dev (3.2): thu thập Q&A chính thức, nối nhãn `AUTO_SOURCE_DERIVED`, loại theo `train_exclusions.jsonl` và `train_mining_exclusion_required`, khóa split theo family và nhóm Điều, kiểm near-duplicate với eval.
4. Câu hỏi tổng hợp (3.3, Kaggle): chạy mẫu nhỏ, sau đó mới sinh toàn bộ, chỉ trên train family.
5. Mining negative (3.4): `N_LEX`, `N_STRUCT`, `N_TEMP` kèm mask chung. Lọc false negative bằng BGE-M3 zero-shot, dùng `C1Pipeline`/dense hiện có.
6. Xuất `train_pairs.jsonl` cùng receipt theo hợp đồng. Bàn giao cho Sáng bằng path và sha256.
7. Thẻ dữ liệu (3.5).

## Sáng: model (GĐ4 phần còn lại và chuẩn bị GĐ5)

1. **Kiểm môi trường Kaggle** (làm đầu tiên, vì có thể đổi hướng mục 2): VnCoreNLP/RDRSegmenter có chạy được không (cần Java), cài phiên bản nào, thời gian tách từ toàn corpus là bao lâu. Nếu không chạy được thì báo Toàn quyết phương án thay thế. Dependency mới đều cần [T].
2. **Tách từ cho PhoBERT:**
   - Thêm trường tiền xử lý (ví dụ `"preprocessing": "rdrsegmenter@<version>"` hoặc `null`) vào dense manifest và spec `dense_model`.
   - Builder index và encode query ở runtime cùng áp dụng bước này.
   - Runtime từ chối khi manifest và spec lệch nhau. BGE-M3 giữ `null`, manifest cũ không có trường này hiểu là `null`.
   - Có test cho trường hợp lệch.
   - File: `indexing/dense.py`, `retrieval/dense.py`, `retrieval/c1_pipeline.py`, `indexing/provision.py`.
3. **Trainer InfoNCE** (module mới, ví dụ `src/labor_law_rag/training/dense.py`, dùng sentence-transformers đã có):
   - Đọc `train_pairs.jsonl` và units; tách từ nếu backbone yêu cầu.
   - Loss InfoNCE trung bình trên các positive. Mask theo query, để positive của câu này không bị tính là negative trong batch.
   - Tham số: backbone, seed, lr, temperature, epoch, batch. Chọn checkpoint theo recall trên dev.
   - Receipt ghi sha256 input, cấu hình, seed, phiên bản thư viện và đường cong dev.
   - Test trên fixture giả nhỏ, chạy được local bằng CPU.
4. **Notebook Kaggle smoke train:** chạy vài trăm bước cho mỗi backbone (PhoBERT, BGE-M3) trên fixture hoặc dữ liệu giả. Kiểm loss giảm, checkpoint lưu được, đẩy lên HF private lấy commit SHA, rồi dựng index bằng `--model-name` và nạp được qua `C1Pipeline(dense_model=...)`.
5. **Scorer hai tầng** (trước rerank và sau rerank) cho mọi mốc. Dựa trên `scripts/score_version_panels.py`. Có test.

## Điểm hội tụ

| Mốc | Điều kiện | Sau đó |
| --- | --- | --- |
| M1 | Hợp đồng `train_pairs.jsonl` được duyệt | Tách nhánh, hai bên làm độc lập |
| M2 | Sáng xong mục 1 (môi trường Kaggle) | Toàn quyết phương án tách từ nếu có vấn đề |
| M3 | Toàn bàn giao `train_pairs.jsonl` thật, Sáng xong mục 3–4 | [T] khóa ngân sách train, train 4 ô x 3 seed (GĐ5) |
| M4 | Có checkpoint đã chọn và index | Mẫu nhỏ, sau đó full eval 2 shard (GĐ6) |

## Bảng sở hữu file (tránh xung đột merge)

| Phạm vi | Toàn | Sáng |
| --- | --- | --- |
| `src/labor_law_rag/evaluation/` (pool, split, mining), `cross_document/`, `temporal/` | sửa | chỉ đọc |
| `src/labor_law_rag/indexing/`, `retrieval/dense.py`, `retrieval/c1_pipeline.py` | chỉ đọc | sửa |
| `src/labor_law_rag/training/` (mới), scorer hai tầng | chỉ đọc | sửa |
| `data/`, manifest/pointer | sửa | chỉ đọc |
| `pyproject.toml` | [T] | đề xuất, Toàn duyệt |

## Việc chưa giao

- Cấu hình không có gate để đo `N_TEMP` (GĐ4): phụ thuộc quyết định dùng `SNAPSHOT_QA` hay ablation mới, nên để Toàn sau M1.
- Phần còn lại của GĐ1 (đối chiếu `src/` với runtime v49, kiểm kê `scripts/`): không chặn đường train. Ai rảnh trước thì làm.
