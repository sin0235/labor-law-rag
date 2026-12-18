# Danh mục kernel Kaggle `.py`

Rà ngày 18/12/2026 trên 29 thư mục có `kernel-metadata.json` dạng `script` trong `artifacts/runs/expand/`. Mỗi kernel xếp theo đầu ra chính. Lượt dựng index rồi chạy panel nằm ở Eval. Lượt train dữ liệu giả để dò cấp GPU nằm ở Test.

Các liên kết dẫn đến mã gốc bên cạnh `kernel-metadata.json`. Các mục **kho lưu** giữ đường dẫn gốc trong `thu-nghiem-v49-v51.tar.zst` hoặc `kernel-phu-va-script-ban-nhap.tar.zst`. [Kho Drive và hướng dẫn khôi phục](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)

Mục có chữ **cục bộ** cần mở trong checkout TLCN có thư mục lượt chạy. Trạng thái trong bảng lấy từ lượt mới nhất Kaggle trả về tại ngày rà.

## Điểm vào cho quy trình đang dùng

| Công đoạn | Mã và mốc tra cứu |
| --- | --- |
| Xử lý dữ liệu | [Dựng corpus v2](../scripts/official_v2/build.sh), [đóng gói dữ liệu train](../scripts/official_v2/make_train_package.py) và [FREEZE của gói r9 multi2](../data/processed/official_v2/2026-11-18_r9/train_package_multi2/FREEZE.json) (cục bộ). |
| Train | [Dựng kernel dense](../artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py) ở chế độ `train`, với cấu hình [P1 r9ab](../configs/training/dense/p1_bge_m3_v2_r9ab_10ep.yaml) hoặc [C1-mmBERT r9ab](../configs/training/dense/c1_mmbert_v2_r9ab_10ep.yaml). [Kernel P1 r9 gốc](https://www.kaggle.com/code/phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02) báo `COMPLETE`. |
| Eval | [Đánh giá truy xuất corpus v2](../scripts/official_v2/eval_retrieval.py) và bộ [chuẩn bị](../scripts/official_v2/prepare_combined.py), [xếp hạng dense](../scripts/official_v2/rank_dense.py), [chấm xếp hạng](../scripts/official_v2/score_rankings.py). [Kernel xếp hạng Q2 r9](https://www.kaggle.com/code/luphuc/tlcn-eval-q2-r9) báo `COMPLETE` cho lượt Kaggle. Kết quả benchmark cần đối chiếu đầu ra scorer và tập câu đã chấm. |
| Test | [Trình dựng kernel dense](../artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py) có chế độ `check`, `memprobe` và `vramdiag`. Hai probe hàng đợi tháng 12 tra ở mục Test. |

Các điểm vào trên dùng corpus v2 và quy ước chấm `dev_b`, `test_b`, `eval_full` theo thiết kế thực nghiệm của repo. Các gói v49/v51 và panel 143 câu bên dưới phục vụ tra cứu và tái lập kết quả lịch sử.

## Xử lý dữ liệu (11)

| Kernel | Mã gốc | Công việc |
| --- | --- | --- |
| `phctontrn/tlcn-dev-pipeline-precompute-v1` | `artifacts/runs/expand/dev_pipeline_2026-11-13/kernel/kernel.py` · **kho lưu** | Tiền tính exact, BM25, dense và RRF cho 77 câu dev chính thức trên C1 v49. |
| `phctontrn/tlcn-c1-dense-build` | [`build.py`](../artifacts/runs/expand/eval_runtime_2026-11-01/build_c1_dense/build.py) | Dựng dense BGE-M3 cho index C1 v49. |
| `phctontrn/tlcn-c1-dense-aiteamvn` | [`build.py`](../artifacts/runs/expand/eval_runtime_2026-11-01/build_c1_dense_aiteamvn/build.py) | Dựng index C1 v49 với embedding AITeamVN. |
| `luphuc/tlcn-real-mix-fnfilter` | `artifacts/runs/expand/external_real_qa_2026-11-12/fnfilter_kernel/run.py` · **kho lưu** | Lọc false negative của `real_mix_v1`. |
| `mefixbugswith/tlcn-qsplit-fnfilter` | `artifacts/runs/expand/external_real_qa_2026-11-12/fnfilter_kernel_qsplit/run.py` · **kho lưu** | Lọc false negative của `qsplit_v1`. |
| `mefixbugswith/tlcn-qsplit-mix13-v3-fnfilter` | `artifacts/runs/expand/external_real_qa_2026-11-12/fnfilter_kernel_qsplit_mix13_v3/run.py` · **kho lưu** | Lọc false negative của `qsplit_mix13_v3`. |
| `phctontrn/tlcn-qsplit-synall-v3-fnfilter` | `artifacts/runs/expand/external_real_qa_2026-11-12/fnfilter_kernel_qsplit_synall_v3/run.py` · **kho lưu** | Lọc false negative của `qsplit_synall_v3`. |
| `minh0810/tlcn-qsplit-v3-fnfilter` | `artifacts/runs/expand/external_real_qa_2026-11-12/fnfilter_kernel_qsplit_v3/run.py` · **kho lưu** | Lọc false negative của `qsplit_real_v3`. |
| `phctontrn/tlcn-train-pairs-fnfilter` | `artifacts/runs/expand/synthetic_qa_2026-11-01/fnfilter/run.py` · **kho lưu** | Lọc false negative của gói train pairs thế hệ v49. |
| `phctontrn/tlcn-synth-qa-full` | `artifacts/runs/expand/synthetic_qa_2026-11-01/kernel_full/gen.py` · **kho lưu** | Sinh câu hỏi tổng hợp cho toàn bộ seed v49. |
| `phctontrn/tlcn-synth-qa-ntemp` | `artifacts/runs/expand/synthetic_qa_2026-11-01/kernel_ntemp/gen.py` · **kho lưu** | Sinh thêm câu hỏi từ nhóm seed `N_TEMP` của v49. |

## Train (1)

| Kernel | Mã gốc | Công việc |
| --- | --- | --- |
| `phctontrn/tlcn-p1-r9-train-replay-1214` | [`tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02.py`](../artifacts/runs/expand/kaggle_train_queue_probe_2026-12-14/p1_real/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02.py) · **cục bộ** | Bản chạy lại P1 r9 theo cấu hình 10 epoch. Kaggle báo `CANCEL_ACKNOWLEDGED`. |

## Eval (14)

| Kernel | Mã gốc | Công việc |
| --- | --- | --- |
| `minh0810/tlcn-c1-v51-build-replay` | [`run_v51.py`](../artifacts/runs/expand/c1_v51_repeal_clause_closure_2026-11-12/kernel/run_v51.py) | Dựng lại index C1 v51 rồi replay panel 143 câu theo ngày đăng. |
| `phctontrn/tlcn-b0-aligned-eval` | `artifacts/runs/expand/eval_b0_aligned_2026-11-13/kaggle_b0_aligned.py` · **kho lưu** | Dựng B0 từ corpus căn chỉnh theo C1 rồi chấm panel 143 câu. |
| `luphuc/tlcn-eval-luna-v3-best812-full158` | `artifacts/runs/expand/eval_luna_2026-11-07/v3/best812_full/run_eval.py` · **kho lưu** | Eval V3 bước 812 với trace dense và thứ hạng trước/sau rerank. |
| `mefixbugswith/tlcn-q2pub-aiteamvn` | `artifacts/runs/expand/eval_luna_2026-11-09/q2_pub/aiteamvn/run_q2_pub.py` · **kho lưu** | Replay đối chứng C1-AITeamVN trên panel 143 câu theo ngày đăng. |
| `mefixbugswith/tlcn-q2pub-bm25` | `artifacts/runs/expand/eval_luna_2026-11-09/q2_pub/bm25/run_q2_pub.py` · **kho lưu** | Replay đối chứng C1-BM25 trên panel 143 câu theo ngày đăng. |
| `luphuc/tlcn-replay-a29-v3-812` | `artifacts/runs/expand/eval_luna_2026-11-09/replay_a29/run_replay.py` · **kho lưu** | Replay C1 và P1 bước 812 cho shard A29. |
| `luphuc/tlcn-replay-pub-v3-812` | `artifacts/runs/expand/eval_luna_2026-11-09/replay_pub/run_replay.py` · **kho lưu** | Replay C1 và P1 bước 812 theo ngày đăng của từng câu. |
| `minh0810/tlcn-p1-real-v4-step280-v51-eval` | `artifacts/runs/expand/eval_p1_real_v4_2026-11-15/kaggle_kernel/kernel.py` · **kho lưu** | Chấm P1 `real_v4` bước 280 trên v51, panel 143 câu. |
| `minh0810/tlcn-p1-real-v5-step390-v51-eval` | `artifacts/runs/expand/eval_p1_real_v5_2026-11-15/kaggle_kernel/kernel.py` · **kho lưu** | Chấm P1 `real_v5` bước 390 trên v51, panel 143 câu. |
| `mefixbugswith/tlcn-rrpub-aiteamvn` | `artifacts/runs/expand/eval_rerank_2026-11-12/aiteamvn/run_rr_pub.py` · **kho lưu** | Thử AITeamVN reranker trên pool của C1-AITeamVN. |
| `mefixbugswith/tlcn-rrpub-c1` | `artifacts/runs/expand/eval_rerank_2026-11-12/c1/run_rr_pub.py` · **kho lưu** | Thử AITeamVN reranker trên pool của C1. |
| `phctontrn/tlcn-eval-full` | `artifacts/runs/expand/eval_runtime_2026-11-01/eval_full/run_eval.py` · **kho lưu** | Chạy B0 và C1 theo bộ câu hỏi của runtime v49. |
| `phctontrn/tlcn-eval-q2-notrain` | `artifacts/runs/expand/eval_runtime_2026-11-01/eval_q2_notrain/run_eval.py` · **kho lưu** | Đo hai mốc C1-BM25 và C1-AITeamVN trên runtime v49. |
| `phctontrn/tlcn-seed-ablation-eval` | `artifacts/runs/expand/eval_seed_ablation_2026-11-14/run_seed_ablation.py` · **kho lưu** | Thang ablation Q1 ở bước seed, có lượt bật/tắt cổng hiệu lực. |

## Test (3)

| Kernel | Mã gốc | Công việc |
| --- | --- | --- |
| `llllluuuuu/tlcn-train-queue-probe-1214` | [`train.py`](../artifacts/runs/expand/kaggle_train_queue_probe_2026-12-14/train.py) · **cục bộ** | Dò cấp GPU bằng 64 bước train giả lập. Kaggle báo `QUEUED`. |
| `phctontrn/tlcn-train-queue-probe-1214` | [`train.py`](../artifacts/runs/expand/kaggle_train_queue_probe_2026-12-14/phctontrn/train.py) · **cục bộ** | Probe đối chứng cùng mã train giả lập trên tài khoản chính. Kaggle báo `CANCEL_ACKNOWLEDGED`. |
| `phctontrn/tlcn-synth-qa-sample` | `artifacts/runs/expand/synthetic_qa_2026-11-01/kernel/gen.py` · **kho lưu** | Thử các model sinh câu hỏi trên `sample_ids.json` trước khi chạy lô đầy đủ. |
