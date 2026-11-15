# Hướng dẫn train ANCE, chọn checkpoint và đánh giá test cho `C1-mmBERT`

> Cập nhật `15/11/2026` theo nhánh **`main`** (thay thế hướng dẫn `v3` / `v49` ngày `14/11/2026`). Toàn bộ code trainer (gồm vá nhãn `v5`, `GradCache OOM retry`), config `mmBERT` `v5`, cấu hình `C1` trên corpus `rebuild_v51` và `score_panel.py` đều đã hợp nhất về `main`.

---

## 1. Nguồn code và hai phạm vi dữ liệu Kaggle

**Bước đầu tiên trên máy Sáng:**

```bash
git checkout main && git pull --ff-only origin main
```

Mọi lệnh dưới đây dùng `uv run --no-sync` từ gốc repo. **Phân biệt dứt khoát hai gói dữ liệu theo giai đoạn (không trộn lẫn giữa train `v5` và test `v51`):**

| Giai đoạn | Dataset Kaggle (private) | Nội dung dùng tới | Quy tắc bắt buộc |
|---|---|---|---|
| **Train & Dev `v5`** | `phctontrn/vn-labor-law-rag-c1-v49`<br>+ `phctontrn/tlcn-p1-qsplit-v3-20261112` | `corpus/`, `FREEZE.json`, `train_pairs_qsplit_*_v5.jsonl`, `dev_source_qa.jsonl`, `dev_pipeline_official_v1.json` | **Tuyệt đối không mở `eval/`**. `pairs_extra` thay hẳn `train/pairs.jsonl` của `v49`. |
| **Eval Test (`v51`)** | `phctontrn/tlcn-rebuild-20261114-pkg` | Corpus **`rebuild_primary_2026-11-14_v51`** (`26.234` unit, `26.234` row metadata, graph `54.704` node / `116.563` edge / `25.741` `HAS_VERSION`) | Dựng lại index dense `mmBERT` trên đúng kho `v51`; chạy panel 143 câu `@pub` và chấm bằng `score_panel.py`. |

- **Lưu ý về dữ liệu train trên `rebuild_v51`:** nhánh chuẩn bị dữ liệu train cho `rebuild` (`artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/TRAINING_PLAN.json`) đang ở trạng thái **`STOPPED_BY_USER_DO_NOT_TRAIN`** (trước đó mới seed từ `v4`, chưa chuyển `v5`). **Không tự chuyển sang train trên `rebuild_v51` nếu Trần Phúc Toàn chưa thông báo đổi corpus train.**
- **Quyền đọc Kaggle:** nếu tài khoản `sangphanwpgg` chưa đọc được `phctontrn/tlcn-p1-qsplit-v3-20261112` hoặc `phctontrn/tlcn-rebuild-20261114-pkg` (lỗi 403), nhắn Toàn chia sẻ private trên web Kaggle trước khi push kernel. **Không** sao chép dataset sang tài khoản khác; **không** đưa credential GitHub/HF/Kaggle vào notebook, log hoặc commit.

---

## 2. Config chuẩn cho `mmBERT` (`v5`) — Không dùng lại `v3`

Đã bổ sung 3 config `mmBERT` `v5` đồng bộ hoàn toàn với 3 ô `BGE-M3` `v5` (kiểm tự động bởi `tests/test_training_config.py::test_mmbert_ance_cells_mirror_bge_m3_cells`):

| Ô lưới | Config `mmBERT` | File pairs (`tlcn-p1-qsplit-v3-20261112`) | `pairs_extra_sha256` | Ghi chú |
|---|---|---|---|---|
| `real_v5` | [`c1_mmbert_qsplit_real_v5_ance.yaml`](../../../configs/training/dense/c1_mmbert_qsplit_real_v5_ance.yaml) | `train_pairs_qsplit_real_v5.jsonl` | `a87139c60df6e41c47c6dc48505143cc79b0f3fe7a8af29b8dfb059dfc4af772` | 0% `SYNTHETIC`, `OFFICIAL_QA` + `EXTERNAL_QA` đã vá `same_text` (`v5`). |
| `mix13_v5` | [`c1_mmbert_qsplit_mix13_v5_ance.yaml`](../../../configs/training/dense/c1_mmbert_qsplit_mix13_v5_ance.yaml) | `train_pairs_qsplit_mix13_v5.jsonl` | `658df8d4d3894b030ddafffc26f8a59951c538f7e182501b1036a33ca767e196` | `EXTERNAL_QA` vá `v5` + 1/3 `SYNTHETIC`. |
| `mix4k3k_v5` | [`c1_mmbert_qsplit_mix4k3k_v5_ance.yaml`](../../../configs/training/dense/c1_mmbert_qsplit_mix4k3k_v5_ance.yaml) | `train_pairs_qsplit_mix4k3k_v5.jsonl` | `2262ff2f52e2888710e27674c27870c42748d51499a91b418ccf3196e0d095dd` | `4.031` `EXTERNAL_QA` tinh lọc + `3.000` `SYNTHETIC` phân tầng (2.851/2.851 Điều) + `257` `OFFICIAL_QA` (repeat 4) + `77` dev `OFFICIAL_QA` + `770` dev `SYNTHETIC`. |

**Không dùng** các file `c1_mmbert_qsplit_{real,mix13,mixall}_ance.yaml` (`v3`) để chạy lượt train mới vì dữ liệu `v3` còn nhãn `EXTERNAL_QA` lỗi đã được vá ở [`fix_external_labels_v5.py`](../../../artifacts/runs/expand/external_real_qa_2026-11-12/fix_external_labels_v5.py).

**Các ràng buộc siêu tham số cố định trong config `mmBERT`:**
- Backbone: `jhu-clsp/mmBERT-base`, revision `c5955035435e2bf121cde7f3c8863ef52ff35d82`, `pooling: mean`, `max_seq_length: 8192`.
- `lr`: cố định **`8e-5`** (đã khóa cho backbone `mmBERT`, khớp [`c1_mmbert_proposed.yaml`](../../../configs/training/dense/c1_mmbert_proposed.yaml)).
- Các trường giữ ngang hàng với `BGE-M3` để so lưới `2 x 2`: `official_train_repeat: 4`, `mine_dense_keep: 4`, `mine_dense_top_k: 64`, `mine_dense_ratio: 0.95`, `evals_per_epoch: 4`, `warmup_epochs: 0.1`, `early_stopping_patience: 6`, `early_stopping_min_delta: 0.0`, `time_budget_hours: 11.0`.
- Trainer đã có sẵn **GradCache OOM retry** trong `src/labor_law_rag/training/dense.py` (tự động đóng gói trong payload của `build_kernels.py`).

### Dựng kernel train (bắt buộc truyền `--slug`)

`artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py` đóng gói bằng `git archive HEAD` — nên **mọi sửa đổi code/config phải được commit trước khi build kernel**. Ngoài ra, tên các file `c1_mmbert_qsplit_*_v5_ance.yaml` dài làm slug mặc định vượt giới hạn 50 ký tự của Kaggle API (`53–56` ký tự), nên bắt buộc truyền **`--slug`** ngắn (tối đa **46 ký tự** để còn chỗ cho hậu tố `-r2`, `-r3` khi resume):

```bash
# 1. Smoke test 15 bước trước khi chạy full (kiểm OOM, tốc độ, đọc đủ dev_pipeline_official_v1.json)
PYTHONPATH=src uv run --no-sync python artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py train \
  --config c1_mmbert_qsplit_mix4k3k_v5_ance.yaml \
  --seed 11 --lr 8e-5 --temperature <T> \
  --max-steps 15 \
  --extra-dataset phctontrn/tlcn-p1-qsplit-v3-20261112 \
  --slug tlcn-smk-mmbert-mix4k3k-v5

# 2. Lượt full đầu (thay <cell> bằng real_v5 / mix13_v5 / mix4k3k_v5)
PYTHONPATH=src uv run --no-sync python artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py train \
  --config c1_mmbert_qsplit_<cell>_v5_ance.yaml \
  --seed 11 --lr 8e-5 --temperature <T> \
  --extra-dataset phctontrn/tlcn-p1-qsplit-v3-20261112 \
  --slug tlcn-mmbert-<cell>-s11-t<T_slug>
```

> **Trước khi push GPU thật:** chốt lại với Toàn giá trị `--temperature` (`0.05` hay `0.02`), thứ tự ưu tiên các ô (`real_v5`, `mix13_v5`, `mix4k3k_v5`), và có cần chạy nhiều seed hay giữ 1 seed đối chứng trước.

---

## 3. Kỷ luật chọn checkpoint ("không bị sai cách")

Trainer (`src/labor_law_rag/training/dense.py`) và runner (`artifacts/runs/expand/train_dense_2026-11-03/runner.py`) đã cài sẵn luật chọn `best/`; **Sáng phải tuân thủ nguyên tắc chọn dưới đây khi quyết định resume, kết thúc run, hay chọn checkpoint đem test:**

1. **Khóa chọn duy nhất trong mỗi run: `pipeline_recall@10` trên 62 câu dev `OFFICIAL_QA` qua cổng**
   - Tập dev pipeline được ghim cứng tại `dev_pipeline_official_v1.json` (`sha256: eb24e501f8c645e6046307d2d4b08f1a0b91479e7833040ed42b08f827a29387`; `15/77` câu không có Điều gold hợp lệ đã tách trước khi train theo luật replay).
   - Trainer chỉ ghi đè `best/` khi:
     $$\text{pipeline\_recall@10}_{\text{mới}} \ge \text{pipeline\_recall@10}_{\text{best}} + \frac{1}{62} - 10^{-9}$$
     và **ưu tiên bước nhỏ hơn (`-step`)** nếu hòa điểm.
   - Early stopping: `patience = 6` lần eval liên tiếp không vượt ngưỡng `1/62`.
   - Khác BGE-M3: `mmBERT` không kiểm `[parity]` so với C1-BGE-M3 ở bước 0; bước 0 sẽ ghi mức `mmBERT` chưa fine-tune trong RRF của C1.

2. **Những lỗi TUYỆT ĐỐI TRÁNH khi chọn checkpoint:**
   - **KHÔNG** chọn checkpoint theo `last/`, step cuối cùng, hoặc step có `loss` nhỏ nhất thay cho `best/`.
   - **KHÔNG** chọn checkpoint theo raw dense `recall@10` / `article_recall@10` trên `OFFICIAL_QA`, `SOURCE_QA` (`dev_source_qa.jsonl`, 88 câu — chỉ dùng chẩn đoán quá khớp), `SYNTHETIC`, hay `dense_in_eligible`.
   - **KHÔNG** nhìn kết quả trên tập test (panel 143 câu hoặc `eval/`) để chọn lại step, chọn ô (`real_v5` vs `mix13_v5` vs `mix4k3k_v5`), sửa `lr`, hay đổi `temperature` — mọi lựa chọn checkpoint/ô chỉ căn cứ dev `pipeline_recall@10`.

3. **Kỷ luật resume phiên dài (`-r2`, `-r3`, ...):**
   - Mỗi phiên Kaggle tối đa 12h (ngân sách trong config `11.0h` để kịp `publish` sang `/kaggle/working/run/last`). Nếu kernel thoát với trạng thái `PAUSED` / `RUNNING` / `MAX_STEPS`, kiểm tra `metrics.jsonl` và `best/`; chỉ resume khi `best/` chưa bị early-stop và đường `pipeline_recall@10` còn xu hướng tăng hoặc chỉ kém đỉnh trong biên độ nhỏ (không kéo dài phiên đã chững nhiều vòng).
   - Lệnh build bản resume **bắt buộc giữ nguyên YAML, `--seed`, `--lr`, `--temperature`, `--extra-dataset`, `--slug` gốc và cùng `--owner`**:
     ```bash
     PYTHONPATH=src uv run --no-sync python artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py train \
       --config c1_mmbert_qsplit_mix4k3k_v5_ance.yaml \
       --seed 11 --lr 8e-5 --temperature <T> \
       --extra-dataset phctontrn/tlcn-p1-qsplit-v3-20261112 \
       --slug tlcn-mmbert-mix4k3k-v5-s11-t0p05 \
       --resume-kernel sangphanwpgg/tlcn-mmbert-mix4k3k-v5-s11-t0p05
     ```
   - Tuyệt đối **không** thay đổi dữ liệu, `lr` hay `temperature` giữa các phiên resume `-r2`, `-r3` của cùng một lượt.

4. **Chọn checkpoint đại diện giữa nhiều ô `mmBERT` (`real_v5` / `mix13_v5` / `mix4k3k_v5`):**
   - Áp dụng đúng quy tắc ở [`TRAINING_PLAN.json`](../../../artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/TRAINING_PLAN.json):
     1. Chọn ô có `best pipeline_recall@10` trên `dev_pipeline_official_v1.json` cao nhất.
     2. Nếu bằng nhau (dưới ngưỡng `1/62` hoặc cùng giá trị): ưu tiên ô **ít dữ liệu synthetic hơn** (`real_v5` < `mix13_v5` < `mix4k3k_v5`), rồi ưu tiên **step sớm hơn**.
   - Nếu `best/` không vượt baseline `mmBERT` chưa train ở bước 0 (hoặc không có cải thiện thực chất trên dev), báo lại Toàn trước khi chạy test đại diện.

---

## 4. Quy trình đóng băng & đánh giá test (`rebuild_primary_2026-11-14_v51`)

### Bước 1 — Công bố và ghim SHA checkpoint `best/` lên Hugging Face private

Không eval trực tiếp từ thư mục cục bộ hoặc branch `main` chưa ghim commit SHA. Dùng [`publish_model.py`](../../../artifacts/runs/expand/eval_p1_qsplit_2026-11-13/publish_model.py) trên thư mục đã tải về chứa `best/` (`metrics.jsonl`, `receipt.json`):

```bash
uv run --no-sync python artifacts/runs/expand/eval_p1_qsplit_2026-11-13/publish_model.py \
  --input <thư_mục_chứa_run_best_tải_về> \
  --repo <hf_user>/<ten_repo_private> \
  --source-kernel <owner>/<slug_kernel_train>
```

Kiểm tra file `model_publication.json` sinh ra phải có `"status": "VERIFIED"`, `"private": true`, `model.name`, `model.revision` (40 hex SHA) và đầy đủ `files[*].sha256` (tham khảo mẫu chuẩn tại [`eval_p1_real_v4_2026-11-15/model_publication.json`](../../../artifacts/runs/expand/eval_p1_real_v4_2026-11-15/model_publication.json)).

### Bước 2 — Dựng index `C1-mmBERT` và chạy panel 143 câu `@pub` trên `v51`

Không dùng lại runner/panel `v49` cũ (`eval_p1_qsplit_2026-11-13/kernel/run_p1_eval.py`, `panel_unified_143_2026-11-13.json`, `score_replay.py`). Toàn bộ đánh giá test mới phải chạy trên **`rebuild_primary_2026-11-14_v51`** (`phctontrn/tlcn-rebuild-20261114-pkg`):

1. **Dựng lại dense index của `mmBERT` trên đúng kho `v51`:**
   - Đầu vào bắt buộc của gói `v51`: `26.234` unit (`logical_retrieval_units.jsonl`, sha prefix `be6f634c…`) và `26.234` row metadata (`metadata.jsonl`, sha prefix `56c8198b…`). Tuyệt đối không dùng nhầm `26.103` unit của `v49` hay `B0`.
   - Khớp tham số model card của `mmBERT`: **`pooling="mean"`**, **`max_seq_length=8192`**, `normalize_embeddings=True` (khác BGE-M3 dùng `cls`). Lưu manifest kiểm SHA256 cho `embeddings.npy`, `vector_row_ids.npy` và ghim đúng `model.name + model.revision`.
2. **Giữ đúng cấu hình `C1` hiện hành trên `v51`:**
   - Retrieval config [`configs/retrieval/c1_full.json`](../../../configs/retrieval/c1_full.json): profile `c1-full-query-scoped-v3`, `max_physical_steps=16`, `_PRE_RERANK_BUDGET=200`.
   - `discovery_only` đưa node đích vào `generator_context["evidence"]` dạng singleton (hướng A), không đưa `discovery_paths` vào `evidence_path`.
   - Preflight phải xác minh đủ graph `54.704` node / `116.563` cạnh / **`25.741` cạnh `HAS_VERSION`** (nếu mất edge `HAS_VERSION` phải dừng ngay).
3. **Chạy an toàn bộ nhớ trên Kaggle (mẫu 4 pha):**
   - Tham khảo trực tiếp kiến trúc 4 pha tách subprocess trong [`eval_p1_real_v4_2026-11-15/kaggle_kernel/kernel.py`](../../../artifacts/runs/expand/eval_p1_real_v4_2026-11-15/kaggle_kernel/kernel.py) (tải gói `v51` -> dựng/verify dense index `mmBERT` trong subprocess riêng để giải phóng VRAM/RAM -> chạy C1 retrieval + rerank -> chạy `select_c1_evidence` trong subprocess CPU riêng).
   - Loại các trường trung gian nặng khỏi `results.jsonl` trước khi ghi xuống đĩa (`BULKY_RESULT_KEYS`), ghi log tiến độ + checkpoint từng lượt để không tràn `/kaggle/working`.
   - Nhãn hệ thống trong `results.jsonl`: dùng thống nhất tên hệ thống của bảng (ví dụ `C1-mmBERT@pub`). Không dùng output này để chọn lại checkpoint/step train.
4. **Kiểm tra Smoke & Toàn vẹn kết quả:**
   - Trước lượt full mới trên code/index mới, chạy **Smoke 3 câu** (khớp schema `SMOKE`, xác nhận có `HAS_VERSION=25741`, đủ trường `fused_top` / `pre_rerank` / `post_rerank` / `dense_only`), trừ khi Toàn yêu cầu rõ bỏ qua smoke.
   - Chạy đủ **143 câu** theo [`panel_unified_143_rebuild_2026-11-14.json`](../../../configs/evaluation/panel_unified_143_rebuild_2026-11-14.json) với `legal_as_of` theo ngày đăng Q&A (`@pub`).
   - Giữ nguyên `RUN_FAILURE` nếu có câu lỗi — **không** xóa câu lỗi hoặc trộn output từ các commit/corpus khác nhau.
   - Tải output Kaggle chỉ các file kết quả bằng `--file-pattern`, lưu tại `artifacts/runs/expand/<tên_lượt>/` và tạo/kiểm `sha256sum -c SHA256SUMS`.

### Bước 3 — Chấm bảng bằng `scripts/score_panel.py`

Sử dụng [`scripts/score_panel.py`](../../../scripts/score_panel.py) với config [`configs/evaluation/panel_unified_143_rebuild_2026-11-14.json`](../../../configs/evaluation/panel_unified_143_rebuild_2026-11-14.json) (đã ghim `B0` từ `phctontrn/tlcn-rebuild-primary-q1` và `gold_reference_metadata/units`; lưu ý thư mục `scoring_inputs/` nằm trong `.gitignore`, nhận từ output đã kiểm checksum của Toàn):

```bash
uv run --no-sync python scripts/score_panel.py score \
  --config configs/evaluation/panel_unified_143_rebuild_2026-11-14.json \
  --results \
    artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/scoring_inputs/B0.jsonl \
    artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/scoring_inputs/C1.jsonl \
    artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/scoring_inputs/C1-BM25.jsonl \
    artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/scoring_inputs/C1-AITeamVN.jsonl \
    artifacts/runs/expand/<lượt_c1_mmbert>/results.jsonl \
  --require B0@pub C1@pub C1-BM25@pub C1-AITeamVN@pub C1-mmBERT@pub \
  --system-ci \
  --train-seen <file_json_article_keys_đã_thấy_lúc_train> \
  --overlay-exclude <file_json_article_keys_overlay_cần_loại_khi_kiểm_độ_vững> \
  --out artifacts/reports/expand/<tên_lượt>/panel_143_mmbert.json
```

> **Kiểm tra trước khi gửi kết quả:**
> - Nếu đối chứng cùng budget `200`, ghép thêm `B0-200@pub` (và chú thích rõ `B0` native là `B_pre=100`, còn họ `C1` trên `v51` dùng `_PRE_RERANK_BUDGET=200`).
> - Báo cáo phải kèm CI95 bootstrap (`--system-ci`, các cụm câu / `split_family_id` / `gold_article`), phân tích độ nhạy `--train-seen` và `--overlay-exclude`, nêu rõ giới hạn (overlay `TEXTUAL`+`DATE` sửa sau khi xem kết quả, tầng `DATE` là nhãn yếu, `score_panel.py` chưa đóng băng), và **không** kết luận hệ nào "tốt hơn" khi CI95 của hiệu chứa 0.

---

## 5. Danh sách việc cần Toàn xác nhận trước khi Sáng chạy GPU

1. Chia sẻ private trên web Kaggle dataset `phctontrn/tlcn-p1-qsplit-v3-20261112` và `phctontrn/tlcn-rebuild-20261114-pkg` cho `sangphanwpgg` (nếu chưa chia sẻ).
2. Chốt giá trị `temperature` cho `mmBERT` (`0.05` khớp mặc định `build_v5` hay dò `0.02` trên smoke/mẫu nhỏ) và thứ tự ưu tiên chạy trong 3 ô `real_v5` / `mix13_v5` / `mix4k3k_v5`.
3. Xác nhận có giữ `v49 + tlcn-p1-qsplit-v3-20261112 (v5)` làm tập train đối chứng trực tiếp trong lưới 2 x 2 với `P1 v5`, hay chờ quyết định mở lại nhánh train trên `rebuild_v51`.
