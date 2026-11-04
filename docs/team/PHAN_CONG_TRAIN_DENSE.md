# Phân công train dense: Toàn (BGE-M3) và Sáng (phần còn lại)

Ngày 03/11/2026, cập nhật 04/11/2026 sau lượt dò lr. Toàn phụ trách BGE-M3, Sáng phụ trách phần còn lại (lời Toàn). Mục 3 (quy tắc ngân sách, lr, ngưỡng dừng) Toàn đã chốt; mục 4 còn chờ.

## 1. Phân công

| Phần | Người | Ô cấu hình / sản phẩm |
|---|---|---|
| Train P1 (BGE-M3 + negative `N_LEX/N_STRUCT/N_TEMP`) | Toàn | `p1_bge_m3_proposed.yaml` |
| Train ô DPR có mask của BGE-M3 (lưới 2 x 2) | Toàn | `p1_bge_m3_dpr.yaml` |
| Ablation `N_TEMP` (P1 bỏ `N_TEMP`) | Toàn | `p1_bge_m3_no_ntemp.yaml`, runner `eval_ntemp_ablation/` |
| Train C1-mmBERT và ô DPR của mmBERT | Sáng | `c1_mmbert_proposed.yaml`, `c1_mmbert_dpr.yaml` |
| Trainer, loader, test CPU của `src/labor_law_rag/training/` | Sáng | duyệt và hợp nhất nhánh `toan/resume-hardening` |
| Dựng bundle C1 và chạy eval cho checkpoint của mình | mỗi người | mẫu `build_c1_dense_aiteamvn/`, `eval_q2_notrain/` |
| Khóa ngân sách, chấm điểm, đóng băng gói dữ liệu, kết luận Q2 | Toàn | `score_version_panels.py`, `FREEZE.json` |

Ràng buộc: kernel dùng `kernel_sources` chỉ đọc được output của chính tài khoản chủ kernel, nên mỗi chuỗi resume (`-r2`, `-r3`) phải chạy trên một tài khoản. `build_kernels.py` đang đặt `OWNER = "sangphanwpgg"`; tài khoản chạy các lượt BGE-M3 chưa chốt.

## 2. Hiện tại (xác định từ repo và log, 03/11/2026)

Đã có:
- Trainer InfoNCE có mask, GradCache hai pha, gradient checkpointing, AMP fp16, AdamW và lịch lr có warmup, resume qua `last/`, chọn checkpoint theo dev `OFFICIAL_QA` (nhánh `sang/c1-mmbert-train`, commit cuối `8c7aa5f`).
- Smoke v3 trên Kaggle T4: bước train median 28,2 giây (mmBERT) và 53,0 giây (BGE-M3); VRAM đỉnh 6,62 GB và 10,76 GB. Đây là số smoke, chưa phải thời gian một lượt train đầy đủ.
- Nhánh `toan/resume-hardening` (commit `c9a5594`, `f27cf0b`, `78a5c4f`, đã push, chưa PR, chưa chạy trên Kaggle): dọn `optimizer.pt` khi lượt kết thúc, `last.old` làm đường lùi, `expect_resume` buộc phiên resume phải thấy output phiên trước, ghim sha256 `FREEZE.json`, tùy chọn `data.drop_negative_types`, runner ghi checkpoint vào `/kaggle/temp` rồi `publish` sang `/kaggle/working`, train tới bão hòa.
- Bản dữ liệu ghim: `FREEZE.json` sha256 `e36af358099c8f57c357d5df900e450517fa2dc2ab1d89702853b6c2a578d147` (release10).
- Mốc không train đã chấm xong (xem `TRANG_THAI.md`): B0, C1, C1-BM25, C1-AITeamVN.

Chưa có:
- Chưa có lượt train đầy đủ nào, nên chưa có checkpoint cho C1-mmBERT, P1 và P1 bỏ `N_TEMP`.
- Chưa thấy smoke của các ô `*_proposed` (smoke hiện có ở ô `*_dpr`).
- Cơ chế `publish` chưa chạy trên Kaggle; kích thước thật của `last/` và `best/` chưa đo (số 15,9 GB BGE-M3 và 8,6 GB mmBERT là ước tính).
- Runner ablation `N_TEMP` chưa có (thư mục `eval_ntemp_ablation/` chưa tồn tại) và chưa chạy được: thiếu hai checkpoint, hai kernel dựng bundle dense, và bản gói dữ liệu mới chứa code có `temporal_gate` (runner mẫu `eval_q2_notrain/run_eval.py` nạp code từ `runtime/code/src` của gói). `score()` không cần sửa (test `test_score_ablation_systems_use_c1_rows_only_for_as_of`): chỉ cần nối dòng C1 đóng băng vào danh sách dòng để lấy `as_of`, truyền `systems=("P1", "P1-noNTEMP")`. Đẩy phiên bản gói dữ liệu mới là thao tác ra ngoài, cần Toàn đồng ý.

## 3. Cấu hình chung đã khóa (`base.yaml`)

File ô chỉ được ghi đè: `model.{name,revision,pooling,max_seq_length}`, `search.lr`, `data.pairs`, `data.drop_negative_types`, `output_dir`. Mọi khóa còn lại dùng chung và `load_config` từ chối ghi đè, để bốn ô và ablation so sánh công bằng. `search.lr` của ô phải cùng số giá trị với base.

Giá trị chung: `batch_queries: 64` (Toàn giữ 03/11); GradCache 8192 token; gradient checkpointing bật; fp16; AdamW, `weight_decay: 0.01`, clip 1.0; `max_epochs: null` (train tới bão hòa); `early_stopping_patience: 6` lần eval dev (khoảng 1,5 epoch) kèm `early_stopping_min_delta: 0.005`; `warmup_steps: 115` rồi lr hằng; eval dev mỗi 58 bước (khoảng 4 lần mỗi epoch); `time_budget_hours: 11`; temperature {0,02; 0,05}; seed [11, 22, 33].

Quy tắc ngân sách (Toàn chốt 03/11/2026): mỗi backbone một lr cố định, chỉ tinh chỉnh temperature. Mỗi ô: 2 lượt temperature ở seed 11, chọn theo dev, rồi thêm seed 22 và 33 với temperature đã chọn (4 lượt mỗi ô); ablation `p1_bge_m3_no_ntemp` 3 seed. Tổng 19 lượt.
- lr BGE-M3 = 1e-5 (Toàn đồng ý 04/11/2026 sau lượt dò, thay 2e-5 chốt 03/11). Lượt dò seed 11, temperature 0,02, 230 bước, dev OFFICIAL 41 câu (mỗi câu 2,4 điểm recall): chưa train recall@10 0,134; cả hai lr đạt đỉnh khoảng 0,30 ở bước 115; đến bước 230 lr 2e-5 sập về 0,134 (recall SYNTHETIC vẫn khoảng 0,77) còn lr 1e-5 giữ 0,280. Bằng chứng chỉ có 1 seed và dev nhỏ, nên chưa kết luận chắc về 2e-5; 1e-5 trùng ví dụ FlagEmbedding. Bước train trung vị 50,2 giây, chuẩn gradient trung vị 16,7 (luôn bị clip 1,0); 230 bước cộng 3 lần eval mất 3,64 giờ.
- lr mmBERT = 8e-5: ModernBERT-base tốt nhất ở 8e-5 (ModernBERT paper, bảng 9) và là mặc định của script dense retrieval trong model card `jhu-clsp/mmBERT-base` (kiểm 03/11/2026). Cả hai là ví dụ công bố, chưa dò trên dữ liệu này.
- `early_stopping_min_delta: 0.005` là giá trị TẠM THỜI: dev chính thức chỉ 41 câu (một câu = 2,4 điểm recall) nên cải thiện nhỏ là nhiễu. Chỉ đổi lúc dừng; checkpoint `best` vẫn chọn theo khóa đầy đủ (recall@10 OFFICIAL_QA, MRR@10, recall@10 SYNTHETIC, bước nhỏ hơn). Chỉnh sau khi xem dao động giữa các lần eval liền kề ở lượt thử đầu.

## 4. Còn chờ Toàn chốt

1. Hạn mức giờ GPU hàng tuần của ba tài khoản Kaggle: chưa kiểm. Không còn trần epoch nên ngân sách chỉ biết sau lượt thử; `TRANG_THAI.md` (92 giờ, 2 epoch) không còn đúng.
2. Giá trị `early_stopping_min_delta` (mục 3).
3. Chạy song song hai lượt BGE-M3 trên một kernel: chưa viết; cần số `publish` thật.
4. Hợp nhất PR #32 vào `main`: CI qua, bị chặn vì ruleset yêu cầu code owner review (Toàn vừa là tác giả vừa là code owner); chờ Toàn merge bằng quyền bypass.

## 5. Việc tiếp theo, theo thứ tự

Toàn (BGE-M3, tài khoản `phctontrn`, `build_kernels.py ... --owner phctontrn`):
1. `p1_bge_m3_proposed` seed 11, lr 1e-5, temperature 0,02 và 0,05, đặt `--time-budget-hours` theo hạn mức GPU còn lại của tài khoản (phctontrn chỉ còn khoảng 4 giờ, `luphuc` và `llllluuuuu` đã dùng khoảng 3,64 giờ mỗi tài khoản cho lượt dò). `publish` đã chạy trên Kaggle ở lượt dò: `best/` 2.293.236.251 byte, `last/` 6.827.230.699 byte.
2. Sau khi có đường cong dev: chốt `min_delta`, chọn temperature, chạy seed 22 và 33, rồi `p1_bge_m3_dpr` và `p1_bge_m3_no_ntemp`.
3. Đẩy gói dữ liệu release mới có `temporal_gate` (cần Toàn đồng ý), viết runner ablation theo mẫu `eval_q2_notrain/run_eval.py`, nối dòng C1 đóng băng khi chấm, chạy ablation.

Sáng (mmBERT, tài khoản `sangphanwpgg`):
1. Lấy nhánh `toan/resume-hardening` (hoặc `main` sau khi PR #32 được merge) và đọc `base.yaml`, `config.py` (khóa cấu hình chung).
2. Chạy smoke `c1_mmbert_proposed` (10 bước) để kiểm `publish` trên tài khoản của mình, rồi `c1_mmbert_proposed` seed 11 với temperature 0,02 và 0,05 (lr 8e-5 đã đặt trong YAML) cùng quy tắc với BGE-M3.
3. Sửa các điểm review còn lại trong loader (sha256 tính hai lần, `KeyError` thô) nếu thấy đáng; báo Toàn nếu thấy luật khóa cấu hình quá chặt.
4. Sau khi Toàn khóa ngân sách: chạy hai ô mmBERT còn lại, đẩy checkpoint lên HF private lấy commit SHA, dựng bundle và chạy eval C1-mmBERT.

Cả hai: không dùng `eval/` để train, mining hay chọn checkpoint; GPU và model chạy trên Kaggle; không đưa credential vào notebook, log hay output; mỗi chuỗi resume (`-r2`, `-r3`) chạy trên cùng một tài khoản.
