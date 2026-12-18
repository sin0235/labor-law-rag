# Quy trình eval panel Q1/Q2 (soạn 14/11/2026, chưa được Trần Phúc Toàn duyệt)

Quy trình dưới đây dành cho panel 143 câu lịch sử. Báo cáo hiện hành dùng [các lượt corpus v2](../final/README.md#nguồn-thực-nghiệm-của-báo-cáo). Khi tái lập panel cũ, lấy mã và tệp cấu hình theo đường dẫn gốc trong `thu-nghiem-v49-v51.tar.zst` hoặc `kernel-phu-va-script-ban-nhap.tar.zst`. [Kho thử nghiệm cũ](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)

Mục tiêu: mọi lượt eval mới chạy đủ câu, đúng lineage, chấm đủ metric và đúng cách, không lặp các lỗi đã gặp. Nguồn chuẩn
của panel là `configs/evaluation/panel_unified_143_2026-11-13.json`; scorer là `scripts/score_panel.py` (module
`src/labor_law_rag/evaluation/panel_scoring.py`, test `tests/test_panel_scoring.py`).

## 1. Trước khi đẩy kernel
- Danh sách câu: đúng 143 query ID của config (mốc chấm `legal_as_of` từng câu nằm trong config; runtime đọc
  `q2_asof.json` của gói hỗ trợ v51, phải trùng). Chia shard chỉ khi thiếu thời gian phiên; khóa danh sách từng shard
  trước khi chạy, không chạy lại câu đã có.
- Gói và lineage: gói `phctontrn/vn-labor-law-rag-c1-v49` kiểm theo `FREEZE.json`; gói hỗ trợ theo `V51_MANIFEST.json`
  (sha `1fd55650…`). Không thu hẹp `input_hashes` (lượt 01/11 mất 25.648 edge `HAS_VERSION` mà không báo lỗi). Runner phải
  dừng khi thiếu input lineage.
- Kiểm end-to-end trên đúng gói và code sẽ chạy: parity 3 câu SMOKE của C1 v49 với chữ ký đóng băng (có sẵn trong
  `eval_p1_qsplit_2026-11-13/kernel/run_p1_eval.py`), metadata dựng lại trùng sha v49, `max_seq_length` của model đúng.
- Model: checkpoint đăng HF private bằng `publish_model.py` (receipt `VERIFIED`, sha từng file); kernel bind theo sha,
  không theo tên. Runner lấy thư mục `best/` trong `/kaggle/input`; nếu kernel train ở tài khoản khác thì đẩy `best/` thành
  dataset private trên `phctontrn` (giữ tên thư mục `best/`, kiểm ẩn danh 403).
- Kaggle: kiểm `kaggle quota` và số phiên đang chạy; không dùng minh0810 khi Toàn chưa đồng ý; slug tối đa 50 ký tự;
  không đưa credential vào notebook, log, output.
- Đĩa: kernel eval chỉ ghi `results.jsonl`, receipt, progress, heartbeat vào output; không chép checkpoint vào
  `/kaggle/working` (lượt v4-754 mất kết quả vì tải output đầy đĩa).

## 2. Trong khi chạy
- Mỗi lượt ghi ngay một dòng `results.jsonl`; lỗi giữ thành `RUN_FAILURE`, không bỏ câu. Có heartbeat và progress.
- Không chạy full để thử sửa lỗi; lỗi thì chẩn đoán từ log, sửa, kiểm lại bằng SMOKE.

## 3. Sau khi chạy
1. Chỉ tải file cần:
   `kaggle kernels output owner/slug -p <dir> --file-pattern '<regex tên file>'` (chọn `results.jsonl`,
   `completion_receipt.json`, `query_manifest.json`, `replay_asof.json`, receipt preflight). Kiểm sha từng file với
   `completion_receipt.json` (`files`), `status` = `FINISHED`, số lượt bằng số câu nhân số hệ thống.
2. Lưu kết quả ở `artifacts/runs/expand/<lượt>/` kèm `SHA256SUMS`; không để bản duy nhất ở `tmp/`, `~/.cache` hay thư mục
   tải về (kết quả mmBERT từng chỉ nằm ở `~/.cache`, nay đã chép sang `artifacts/runs/expand/eval_q2_mmbert_2026-11-11/`).
3. Chấm:
   ```
   uv run --no-sync python scripts/score_panel.py score \
     --config configs/evaluation/panel_unified_143_2026-11-13.json \
     --results <mọi results.jsonl của các lượt @pub> \
     --require <mọi hệ thống sẽ lên bảng> --system-ci \
     --out artifacts/reports/expand/<lượt>/panel_143.json
   ```
   Scorer dừng khi thiếu câu, trùng lượt, lẫn phiên bản model/units/graph, `legal_as_of` lệch, input lệch sha. Không vượt
   qua bằng cách sửa config hay bỏ câu; tìm nguyên nhân ở lượt chạy.
   Tham chiếu hiện có: `artifacts/runs/expand/eval_luna_2026-11-09/replay_a29/output_new`, `replay_pub/output_new`
   (C1, P1 v3-812), `q2_pub/bm25/output`, `q2_pub/aiteamvn/output`, `eval_q2_mmbert_2026-11-11/*`. B0 lấy từ lượt đóng
   băng theo config.
4. Kiểm độ vững: `--overlay-exclude` (bỏ Điều P1 đã thấy khi train khỏi gold bổ sung) và `--train-seen` (tách gold đã
   thấy/chưa thấy) khi P1 train trên corpus dùng chung.

## 4. Metric và cách báo cáo
- Cấp Điều, gold = gold gốc + overlay TEXTUAL và DATE (`label_rebinding_2026-11-11_v1`, sha `3e99c3af…`, 211 lên 325
  cặp), mọi hệ thống như nhau; gold bổ sung chỉ nhận khi qua cổng `temporal_validity` tại mốc.
- Cột chính Q2 là `pre_rerank`; `post_rerank` cùng bảng; `dense_only` là chẩn đoán kênh dense.
- Metric: `recall10` (chính), `mrr10`, `complete50`, `recall100` (độ phủ pool 100 unit, thêm sau khi xem kết quả, ghi
  post hoc), `temporal_invalid10` (ENDED + NOT_YET; không so với `wrong_version_at_10` đóng băng), `ended10`,
  `not_yet10`, `unverified10`.
- CI: so cặp với C1@pub (và C1@pub so B0, P1 so C1-AITeamVN), bootstrap 10.000 lần, hạt giống 7, bốn kiểu cụm. Trên
  panel 143 với gold có overlay, `split_family_id` (9 cụm) và `gold_component` (một cụm chứa 130/143 câu) suy biến (xem
  `cluster_diagnostics` trong report), nên báo CI theo câu và ghi rõ là mức lạc quan vì các câu chung Điều gold không độc
  lập; `gold_article` (44 cụm, gom theo Điều gold nhỏ nhất) là độ nhạy. Không có kiểu gom nào thay được phân tích cỡ mẫu
  hiệu dụng; nêu giới hạn này cùng bảng.
- Không viết "P1 hơn" khi CI chứa 0. Nêu: scorer chưa đóng băng, tầng DATE là nhãn yếu, bộ trích nhãn sửa sau khi xem kết
  quả, panel chọn bằng cổng của C1, 20/30 câu CURRENT_VERIFIED là DEVELOPMENT_EXPOSED, mmBERT chạy với bước kiểm checksum bị
  bỏ qua theo quyết định của Toàn.

## 4b. Luật mặc định khi dựng pool và xếp hạng trên corpus v2 (23/11/2026, Toàn: "set eval mặc định để không nhầm nữa")
- Đo trên pool dense P1 top-100 unit của dev_b (corpus r4): 43,2% slot là unit hết hiệu lực tại ngày hỏi, 6,6% là unit
  thêm của Điều đã có, 5% là phần corpus đã cắt/loại ở r7/r8. Pool không lọc như vậy làm sai cả @10 lẫn @100.
- Mọi bộ dựng pool, scorer và runner mới dùng `labor_law_rag.official.ranking` (`live_units`, `live_articles`): bỏ unit
  hết hiệu lực tại `query_time`, bỏ Điều bị `mask`, `k` đếm theo Điều phân biệt (pool "100" là đủ 100 Điều, giữ mọi unit
  của các Điều đó). Lấy dư unit trước khi lọc (`eval_retrieval.py` và `prepare_reranker_pools.py` dùng 2.000 unit).
- Tắt lọc hiệu lực chỉ khi hệ thống không có bộ lọc thời gian theo định nghĩa (B0), bằng `filter_validity=False` tường
  minh và ghi trong receipt.
- Trainer: gói có `corpus/validity.jsonl` thì `data.validity` bắt buộc (trainer từ chối nếu để null); dev cấp Điều lấy
  `max(ks)*8 + 128` unit trước khi gộp Điều và ghi `dev_rankings_step{N}.jsonl`.
- Không dùng corpus trước r8 cho lượt mới: r7 trở về trước còn phần nơi nhận, chữ ký, phụ lục dồn vào Điều cuối và mất câu
  dẫn của Điều dài khi chia unit.

## 5. Đối chiếu scorer mới với bảng chính thức
`score_panel.py score --legacy-gold-article-ci` trên đúng input của `eval_unified_2026-11-11/multi_textual_date.json`
tái lập mọi số trung bình (đủ hệ thống, ba stage, tám metric, ba panel) và mọi mục so cặp; không dùng cờ này thì kiểu cụm
thứ ba là `gold_component` như `score_replay.py` hiện hành. Report đối chiếu:
`artifacts/reports/expand/eval_hardening_2026-11-14/`.

## 6. Lỗi đã gặp và chỗ chặn
| Lỗi | Chặn ở |
|---|---|
| Thu hẹp `input_hashes`, mất edge `HAS_VERSION` (01/11) | runner dừng khi thiếu lineage; scorer kiểm `graph_binding` cùng một manifest cho mọi lượt |
| Tải output đầy đĩa, mất kết quả v4-754 (09/11) | chỉ ghi và tải file kết quả (`--file-pattern`) |
| Kết quả chính thức chỉ nằm ở cache (mmBERT) | lưu `artifacts/runs` kèm `SHA256SUMS` |
| Shard chạy trùng câu, dòng sau đè dòng trước | `merge_results` báo trùng |
| Hệ thống thiếu câu, mẫu số âm thầm nhỏ đi | `check_completeness` |
| Câu lỗi bị bỏ khỏi trung bình | `RUN_FAILURE` tính 0 |
| Ghép lượt của hai phiên bản model/C1 | `check_lineage` |
| Chạy sai mốc thời gian | `check_legal_as_of` |
| Định nghĩa panel trôi theo lượt chạy | config ghim danh sách câu, mốc và sha input |
