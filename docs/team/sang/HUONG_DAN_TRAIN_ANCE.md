# Hướng dẫn train dense theo thiết kế ance (14/11/2026)

Trần Phúc Toàn yêu cầu đẩy ngày 14/11/2026 để Sáng train mmBERT theo đúng ràng buộc của các ô BGE-M3 đang chạy. Nguồn
là code và config trên nhánh `toan/p1-qsplit-s2-v3` (commit `9a09049`, `a175aed`, `284f135`, `0b5971f`); nhánh
`toan/sang-ance-guide` là nhánh đó cộng tài liệu này và ba config mmBERT. Với các lượt mới, tài liệu này thay mục 3 của
`docs/team/PHAN_CONG_TRAIN_DENSE.md` (eval mỗi 58 bước, warmup 115 bước, `min_delta` 0,005, khóa chọn recall@10 dense
trên toàn corpus không còn dùng cho ô ance).

## 1. Code và dữ liệu

Kernel nhúng code từ commit đã push (`build_kernels.py` đóng gói bằng `git archive`), không sửa code tay trong kernel.

Hai gói Kaggle, đều private trên `phctontrn`:
- `phctontrn/vn-labor-law-rag-c1-v49`: corpus, units, metadata, graph, `FREEZE.json` (Sáng đã đọc được).
- `phctontrn/tlcn-p1-qsplit-v3-20261112`: file pairs của các ô, `dev_source_qa.jsonl`, `dev_pipeline_official_v1.json`.
  Toàn phải chia sẻ gói này cho tài khoản Kaggle của Sáng trước khi chạy.

Ba ô của lưới tỉ lệ synthetic (câu thật giữ nguyên, chỉ đổi lượng synthetic):

| Ô | Config mmBERT | File pairs (sha256) | EXTERNAL_QA | OFFICIAL_QA train | SYNTHETIC | Tỉ lệ synthetic |
|---|---|---|---|---|---|---|
| real | `c1_mmbert_qsplit_real_ance.yaml` | `train_pairs_qsplit_real_v3.jsonl` (`049addf6…`) | 9.379 | 257 | 0 | 0 |
| mix13 | `c1_mmbert_qsplit_mix13_ance.yaml` | `train_pairs_qsplit_mix13_v3.jsonl` (`3b34006d…`) | 9.379 | 257 | 4.818 | 33,3% |
| mixall | `c1_mmbert_qsplit_mixall_ance.yaml` | `train_pairs_qsplit_mixall_v3.jsonl` (`278c34f4…`) | 9.379 | 257 | 10.619 | 52,4% |

`pairs_extra` thay hẳn `train/pairs.jsonl` của gói v49 (`training/dense.py`, hàm nạp input), nên ô chỉ train trên file
pairs của nó. Synthetic là câu Luna sinh từ corpus, chưa lọc round-trip. Ô `synoff_ance` và `synall_ance` (không có câu
ngoài) chỉ là ablation của BGE-M3, mmBERT không cần chạy.

Dev chọn checkpoint: 62 câu OFFICIAL (77 câu dev trừ 13 câu bị cổng hiệu lực, 1 câu lỗi chạy, 1 câu gold rỗng), gold là
gold gốc cộng overlay TEXTUAL và DATE. Train, dev và panel 143 câu tách theo câu hỏi, corpus dùng chung. Không dùng
`eval/` hay panel 143 câu để train, đào negative hay chọn checkpoint.

## 2. Ràng buộc train

Ba config mmBERT là bản sao của ba ô BGE-M3 cùng tên, chỉ đổi backbone và lr. Test
`test_mmbert_ance_cells_mirror_bge_m3_cells` (`tests/test_training_config.py`) chặn mọi khác biệt khác; `load_config`
từ chối ghi đè khóa chung của `base.yaml`. Không sửa YAML; cần đổi gì thì báo Toàn trước.

| Nhóm | Giá trị |
|---|---|
| Backbone | `jhu-clsp/mmBERT-base` revision `c5955035…`, pooling mean, `max_seq_length` 8192 |
| lr | 8e-5 cố định (Toàn chốt 03/11/2026) |
| Temperature | chưa chốt, xem mục 7 |
| Seed | 11 |
| Batch | 64 câu, GradCache 8192 token, gradient checkpointing, fp16 với GradScaler |
| Tối ưu | AdamW, weight decay 0,01, clip gradient 1,0 |
| Lịch lr | warmup 0,1 epoch rồi lr hằng; không đặt trần epoch, early stopping hoặc ngân sách phiên quyết định lúc dừng |
| Ngân sách | `time_budget_hours` 11 mỗi phiên (Kaggle cắt ở 12h) |
| Positive | cấp Điều: mọi unit của Điều gold, lọc anh em theo độ liên quan (ngưỡng 0,5 so với unit tốt nhất) |
| OFFICIAL | mỗi câu OFFICIAL train lặp 4 lần mỗi epoch |
| Eval | 4 lần mỗi epoch |

Loss (`training/losses.py`): InfoNCE có mask theo từng câu. Positive cấp Điều gộp thành một bag (`logsumexp`), chỉ cần
một unit của Điều xếp cao. Điểm unit là max qua các window, giống lúc dựng index. Negative của câu gồm N_LEX và N_STRUCT
trong file pairs, N_DENSE đào lại, và in-batch của câu khác sau mask (cùng Điều, cùng văn bản, quan hệ VERIFIED với
positive thì không làm negative).

N_DENSE: ở mỗi lần eval, trainer đào lại 4 negative mỗi câu train từ top 64 của chính model đang train, bỏ positive,
unit cùng Điều, trùng văn bản, quan hệ VERIFIED, unit không có Điều và unit có cosine từ 0,95 lần positive cao nhất trở
lên. Kết quả ghi `mined_negatives.json`; resume dùng lại bản đã đào.

## 3. Chọn checkpoint

Khóa chọn là `pipeline_recall@10` trên 62 câu dev: dense của model đang train thay vào kênh dense trong RRF của C1 v49
(exact trọng số 3, dense 2, BM25 1, k = 60, lấy 100), chỉ trên các row còn hiệu lực tại ngày đăng của câu hỏi, chấm cấp
Điều ở top 10 (`training/pipeline_dev.py`). Đây là đúng đại lượng của cột trước rerank trên panel.

- Cải thiện khi khóa tăng ít nhất 1 câu dev (từ best + 1/62 trở lên). Hòa không thay best, nên giữ checkpoint sớm hơn.
- Early stopping: 6 lần eval liên tiếp không cải thiện theo cùng luật thì dừng (EARLY_STOPPED).
- Mỗi ô giữ một `best/` duy nhất; đó là kết quả của ô.
- Panel 143 câu chỉ chạy một lần cho checkpoint đã chọn, sau khi chọn.

Luật giữa các ô của BGE-M3 (Toàn chốt 14/11/2026): P1 là ô có khóa dev cao nhất ở checkpoint best trong ba ô của lưới.
Luật tương ứng cho mmBERT chưa chốt, xem mục 7.

## 4. Log cần theo dõi

Đọc log khi kernel đang chạy:

```bash
KAGGLE_API_TOKEN="$(cat <file token>)" timeout 60 kaggle kernels logs -f sangphanwpgg/<slug> > run.log
```

Các dòng trong Logs của Kaggle (stdout), theo thứ tự xuất hiện:

| Dòng | Nội dung | Kiểm |
|---|---|---|
| `{"stage": "install" / "env" / "train_start"}` | commit code, sha payload, GPU, dung lượng đĩa, tham số chạy | `code_commit` đúng commit đã push, 2 GPU T4 |
| `[data] positive cấp Điều: {...}` | số positive trước và sau lọc anh em | không rỗng |
| `[data] dev pipeline: 62 câu, sha eb24e501f8c6` | file dev pipeline đã nạp | đúng 62 câu và sha này |
| `[parity] ...` | chỉ có với BGE-M3 gốc | mmBERT không có dòng này (mục 5) |
| `[mine] {...}` | sau mỗi lần eval: `mine/queries`, `kept_per_query`, `short_frac`, `dropped_fn_per_query`, `pos_minus_neg_cos` | `mine/queries` bằng số câu train khác nhau: real 9.636, mix13 14.454, mixall 20.255 |
| `[dev] bước N \| epoch ...` | recall dense toàn corpus (OFFICIAL, SOURCE, SYNTHETIC) và `C1 trước rerank recall@10 X (dense trong eligible Y, best Z)`, cuối dòng `chưa cải thiện k/6` | X là khóa chọn checkpoint |
| `[train] bước N \| ...` | mỗi 5 bước: loss, top1, bag_top1, lr, grad_norm, giây/bước, giờ đã dùng của phiên, bước eval kế tiếp | xem bên dưới |
| `{"status": ..., "best": {...}}`, `{"stage": "publish"}` | trạng thái cuối phiên và dung lượng checkpoint | PAUSED, EARLY_STOPPED hoặc COMPLETED |

File trong output: `metrics.jsonl` (mỗi dòng một số đo; tên chỉ số ở docstring `training/metrics_log.py`; dev có
`selected=1` tại checkpoint được chọn), `config.json`, `receipt.json` (sha input, phiên bản thư viện, đường cong dev),
`best/`, `last/` (gồm `trainer_state.json` và trạng thái optimizer để resume), `mined_negatives.json`. Vẽ đường cong bằng
`scripts/plot_training_curves.py`.

Khi nào dừng và báo Toàn (không tự chỉnh ngưỡng hay dữ liệu):
- thiếu dòng `[data] dev pipeline` hoặc số câu khác 62;
- `[mine]` có `kept_per_query` bằng 0;
- loss hoặc chỉ số không hữu hạn liên tục (logger tự dừng khi gặp giá trị không hữu hạn); `grad_norm inf` thỉnh thoảng
  một bước là bình thường với fp16, GradScaler bỏ bước đó;
- khóa dev tụt ngay sau lần đào N_DENSE đầu tiên: dấu hiệu N_DENSE chứa Điều đúng mà gold thiếu (false negative).

Số tham chiếu của các ô BGE-M3 ngày 14/11 (để so độ lớn, không phải ngưỡng): loss khoảng 2,2 tới 2,8 ở bước 5 tới 10 và 0,5
tới 1,25 trong nửa epoch đầu; `kept_per_query` 1,5 tới 2,3 ở lần đào đầu, khoảng 3,5 từ lần thứ hai; 108 tới 143 giây mỗi bước. Smoke
03/11 cho mmBERT nhanh gần gấp đôi BGE-M3 mỗi bước.

## 5. Khác biệt của mmBERT so với các ô BGE-M3

- Không có kiểm parity ở bước 0. Trainer chỉ so kênh dense với lượt C1 v49 tiền tính khi model là BGE-M3 gốc (dense của
  C1 v49 là BGE-M3). Đường ánh xạ row, unit, source của khóa pipeline dùng chung code và đã khớp 99,7% ở cả bốn ô BGE-M3.
- Khóa ở bước 0 là mmBERT chưa train đặt vào RRF của C1, không phải 0,472. So mmBERT với C1 gốc thì dùng mốc 0,472;
  so cải thiện do train thì dùng khóa bước 0 của chính ô.
- Lúc chạy eval, index dense của mmBERT phải dựng bằng chính checkpoint và `max_seq_length` 8192, cửa sổ chia như lúc
  train (`indexing.dense._unit_windows`).

## 6. Kaggle, GPU và resume

Dựng kernel (owner mặc định của script là `sangphanwpgg`):

```bash
PYTHONPATH=src .venv/bin/python artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py train --config c1_mmbert_qsplit_mix13_ance.yaml --seed 11 --lr 8e-5 --temperature <T> --extra-dataset phctontrn/tlcn-p1-qsplit-v3-20261112
```

- Slug Kaggle dài hơn 50 ký tự bị từ chối (400). Đổi tên thư mục kernel và `id`, `title` trong `kernel-metadata.json`
  bằng tay (BGE-M3 dùng dạng `tlcn-p1-ance-<ô>-s11-lr1e-05`). `--resume-kernel` tính slug từ tên config dài nên phiên
  resume cũng phải đổi tên tay theo cùng cách, thêm `-r2`.
- Mỗi tài khoản tối đa 2 phiên GPU cùng lúc, 30 giờ mỗi tuần, phiên bị cắt ở 12 giờ. Kiểm `kaggle quota` và các phiên
  đang chạy trước khi đẩy. Gửi Toàn bảng giờ GPU dự kiến (ô x số phiên, gồm resume và eval panel) trước khi đẩy.
- Resume phải chạy trên cùng tài khoản đã train (`last/` chỉ tài khoản chủ kernel đọc được). Chỉ resume ô PAUSED còn có
  thể thắng: best cách ô dẫn đầu không quá 1 câu dev, hoặc best nằm ở một trong 2 lần eval cuối của phiên. Ô khác dừng,
  best của phiên đầu là kết quả của ô.
- Không đưa credential vào notebook, log hay output. Token Kaggle đặt ngay trong lệnh (`KAGGLE_API_TOKEN="$(cat ...)"`),
  không `export` lâu dài. Token Hugging Face chỉ dùng ở máy local khi đăng checkpoint.
- Dataset mới (nếu có) tạo trên `phctontrn` ở chế độ private, thêm phiên bản bằng `kaggle datasets version`, không dùng
  `kaggle datasets metadata --update` (làm dataset thành public).

## 7. Chờ Toàn chốt trước khi đẩy kernel mmBERT

1. Temperature của mmBERT. Ô BGE-M3 ance dùng 0,05; hai checkpoint C1-mmBERT trong bảng hiện tại (`b64`, `b128`) dùng
   0,02. Chưa có lượt so hai giá trị trên khóa pipeline.
2. Chạy cả ba ô của lưới hay chỉ `real` và ô cùng tỉ lệ synthetic với P1 (lưới 2 x 2 cần hai backbone dùng cùng công thức
   dữ liệu).
3. Luật chọn C1-mmBERT giữa các ô mmBERT, ghi lại trước khi có lượt eval dev đầu tiên.
4. Chia sẻ `phctontrn/tlcn-p1-qsplit-v3-20261112` cho tài khoản Kaggle của Sáng.

## 8. Sau khi có checkpoint

- Đăng `best/` lên Hugging Face private bằng `artifacts/runs/expand/eval_p1_qsplit_2026-11-13/publish_model.py` (chạy
  local), dùng revision trong `model_publication.json`.
- Runner panel 143 câu `artifacts/runs/expand/eval_p1_qsplit_2026-11-13/kernel/run_p1_eval.py` hiện viết cho P1 (BGE-M3);
  chưa kiểm với mmBERT, cần Toàn duyệt bản cho C1-mmBERT trước khi chạy. Chấm bằng `score_replay.py --gold-overlay
  data/processed/expand/evaluation/label_rebinding_2026-11-11_v1/rebound_labels.jsonl --overlay-tiers TEXTUAL DATE`.
- Khi báo kết quả, nêu cùng bảng: thiết kế chọn checkpoint sửa sau khi đã xem kết quả cũ; dev 62 câu; tầng DATE là nhãn
  yếu; scorer chưa đóng băng; một seed; Điều gold của panel có thể là positive của câu train khác vì tách theo câu hỏi.
