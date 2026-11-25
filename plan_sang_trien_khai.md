# Kế hoạch triển khai phần model (Sáng)

Trạng thái: bản v3.2, ngày 02/11/2026. Đã có ý kiến của Trần Phúc Toàn (`quyet_dinh_toan_2026-11-02.md`), ghi ở mục 10.
Sáng giao Claude chốt các câu còn mở theo căn cứ (ghi "chốt 02/11, theo đề xuất"). Tài liệu này cụ thể hóa
8 bước trong `plan_cong_viec.md`. Trọng tâm là bước 8 (C1-PhoBERT), nằm ở mục 8.

Nguồn yêu cầu:
- `docs/TRAIN_PAIRS_CONTRACT.md`
- `docs/team/sang/NHIEM_VU_TIEP_THEO.md`
- `docs/proposal/Research_Proposal_04_p1.md` (mục 2.4.4, 2.4.5)

Quy ước:
- Làm trên nhánh `main`.
- Đường dẫn và số dòng lấy trên `origin/main` `60a059d` (PR #26, 01/11/2026 23:24).
- **[đã kiểm]**: có bằng chứng, nguồn ghi ngay tại chỗ.
- **[chưa kiểm]**: chưa có bằng chứng; phải kiểm trước khi dựa vào.
- **[chưa đo]**: cần số đo trên Kaggle.
- **[T]**: việc cần Toàn duyệt.

## Thay đổi so với bản v2

| Điểm | Bản v2 | Thực tế ngày 02/11 |
|---|---|---|
| Nhánh chore | Chưa vào `main` | Đã merge vào `origin/main` (PR #25) |
| Loss, logger | Sáng viết | Toàn đã viết (PR #26): `training/losses.py`, `training/metrics_log.py`, `scripts/plot_training_curves.py`, extra `train` trong `pyproject.toml`. Sáng chỉ nối vào trainer |
| Câu không có hard negative | Bỏ khỏi loss | **Vẫn train** bằng in-batch negative. Chỉ câu không còn negative nào (`valid=False`) bị bỏ. Hai file dùng cùng 14.605 câu train (hợp đồng, mục "Luật loss") |
| Temperature | Chọn trên dev | Lưới {0,02; 0,05} cho cả hai backbone (hợp đồng, proposal 2.4.5) |
| `max_seq_length` PhoBERT | Nghĩ là 256 | Sentence-transformers trả **258**, model chỉ nhận **256**. Đây là lỗi thật, xem mục 2.4 |
| Bước 7, 8 | Chưa có | Mục 7 (cấu hình YAML), mục 8 (C1-PhoBERT) |

---

## 0. Chuẩn bị trên `main`

Hiện trạng [đã kiểm]:
- `main` local ở `8410024`, chậm hơn `origin/main` 25 commit, fast-forward được.
- `origin/main` đã có đủ:
  - khe `dense_model` (`3b1cd60`);
  - `train_mining.py`;
  - loss và logger;
  - scorer `--systems`, `--group`, `--frozen`;
  - kernel mẫu `artifacts/runs/expand/eval_runtime_2026-11-01/`;
  - hợp đồng bản mới nhất.
- Commit `3204001` (sửa lỗi review, sửa `retrieval/c1_pipeline.py` 78 dòng) vẫn chỉ nằm trên `merge/b0-c1-review-tmp-brch`.

Việc cần làm:
- [x] Backup (ghi lại SHA `84100246ce13a2dea5b97b6d3eeed2a1a8318cd1`), rồi fast-forward `main` lên `origin/main` `60a059d` (02/11). `3204001` không nằm trong `main`.
- [x] Toàn chốt: **không** đưa `3204001` vào `main`. Sáng sửa `c1_pipeline.py` trên `origin/main`. Số dòng trong plan này giữ nguyên.
- [x] Quyền đọc gói `phctontrn/vn-labor-law-rag-c1-v49` (Kaggle): tài khoản `sangphanwpgg` đọc được (02/11).
  Gói có 232 file: `corpus/` 27, `train/` 18 (có `pairs.jsonl`, `pairs_dpr.jsonl`, `receipt.json`), `eval/` 9, `runtime/` 176, `FREEZE.json`, `README.md`.
- [x] Môi trường local (02/11): `uv 0.13.6`; `uv sync --locked --extra train --extra dev`.
  - Phiên bản: Python 3.13.0, torch 2.14.0+cpu, transformers **4.57.6**, sentence-transformers 5.7.0, pyyaml 6.0.3.
  - Bằng chứng ở mục 2.2 và 2.4 được kiểm trên transformers 4.51.3, nên phải kiểm lại trên 4.57.6.
  - Test training: 22 qua, 1 lỗi. Test lỗi là `test_receipt_records_input_hash_seed_dev_curve_and_metrics_hash`, chỉ lỗi trên Windows:
    `write_text("x\n")` ghi ra `x\r\n` (đã kiểm hash khớp `b"x\r\n"`). Logger không có lỗi. Báo Toàn.
- Không push GitHub, không sửa dataset, chỉ chạy kernel khi Sáng yêu cầu.

## 1. Kiểm VnCoreNLP/RDRSegmenter trên Kaggle (bước 1, mốc M2)

Đã kiểm:
- README VnCoreNLP: điều kiện bắt buộc là "`Java 1.8+`"; `pip3 install py_vncorenlp`.
  Mẫu dùng: `py_vncorenlp.download_model(save_dir='/absolute/path/to/vncorenlp')`, rồi
  `VnCoreNLP(annotators=["wseg"], save_dir=...)`, rồi `word_segment(text)`. Repo có `VnCoreNLP-1.2.jar` (27MB) và `models` (115MB).
- README PhoBERT-base-v2: dữ liệu pretrain được tách bằng RDRSegmenter, và khuyến nghị dùng đúng bộ đó cho downstream.
- Paper [30] (Pham và cộng sự 2022, tr. 4-5): tách từ bằng VnCoreNLP. Mức từ tốt hơn mức âm tiết:
  SPhoBERT-base recall@20 0,954 so với 0,944.
- `py_vncorenlp` chưa có trong `pyproject.toml`.

Ý kiến Toàn (02/11): VnCoreNLP đã chạy và kiểm trên Kaggle, chạy được. Repo chưa có log hay kernel của lần chạy này (đã kiểm bằng `git grep -i vncorenlp origin/main`: chỉ có trong tài liệu tham khảo).
Vì vậy không cần chọn bộ tách thay thế. Kernel ở mục này vẫn cần, để có các con số mà chuỗi `preprocessing` và mục 2.4 dùng. Nếu Toàn có log thì xin để dùng lại.

Việc cần làm (kernel smoke chỉ đọc `corpus/` và `train/`, không đọc `eval/`):
- [x] `java -version`, cài `py_vncorenlp`, tải model. Toàn báo là chạy được; ghi lại phiên bản Java.
- [x] Ghi phiên bản `py_vncorenlp` và sha256 của jar cùng file model wseg. Đây là chuỗi `preprocessing` ở mục 2.
- [x] Đo thời gian tách 26.103 `retrieval_text` (header và body riêng) và 15.732 query.
- [x] Sau khi tách từ, đo số token PhoBERT:
  - unit: tỷ lệ unit > 256 token, số window mỗi unit. Con số 16,4% trong proposal đếm theo âm tiết trên văn bản thô, không phải token sau tách từ;
  - query dev: phân bố độ dài, số câu > 256.
- [x] Ghi `word_segment` trả gì với văn bản nhiều câu và nhiều dòng (danh sách câu? ký tự `\n` có bị mất không). Lý do ở mục 2.2.
- [x] Report JSON đủ thì M2 xong. Kết quả ở mục 1.1. **M2 lộ một lỗi chặn mới (mục 2.6)**.
- [ ] Thêm `py_vncorenlp` vào extra `train` và `dense` (Toàn đồng ý). Làm ở bước 2, cùng lúc với module tách từ. Lưu ý: VnCoreNLP là GPL-3.0.

### 1.1. Kết quả M2 (kernel `sangphanwpgg/tlcn-m2-wseg-check` v1, 02/11) [đã đo]

Code: `artifacts/runs/expand/wseg_check_2026-11-02/check_wseg.py`, commit `a8ad4b3`, nhánh `sang/m2-wseg-check`.
Output: `artifacts/runs/expand/wseg_check_2026-11-02/output/` (`report.json`, `progress.jsonl`). Kernel chỉ đọc `corpus/` và `train/`.

- Môi trường Kaggle: Python 3.13.15, OpenJDK 21.0.12, torch 2.11.0+cpu (không phải 2.14.0 như `uv.lock`; không ảnh hưởng phép đo này).
  Pip báo xung đột của `gradio` và `diffusers` với huggingface-hub 0.36.2. Kernel không dùng hai gói này.
- Đầu vào khớp `FREEZE.json` (`repo_commit 832ca49`): units `03e73f25…bbed`, `pairs.jsonl` `19f1f3d2…bcd3`, `pairs_dpr.jsonl` `4741e49d…33c1`.
- `preprocessing_id`: `vncorenlp-wseg@py_vncorenlp-0.1.4+VnCoreNLP-1.2+62bbc58;header/body segmented separately;sentences joined by single space`.
  sha256 jar `9e2811cd…7793`, `vi-vocab` `0a47c5b5…eaa5`, `wordsegmenter.rdr` `9e62f96b…7fa06`.
- Thời gian trên CPU Kaggle: tách 26.103 unit mất 235,5 s; 15.732 query mất 15,7 s; đếm token PhoBERT toàn corpus mất 291,4 s. Cả kernel mất 698,7 s.
- `word_segment` bỏ toàn bộ `"\n"` và tách nhãn (`[UNIT_TYPE]` thành `[ UNIT _ TYPE ]`). Không có văn bản nào bị mất chữ (`lossy` = 0).
  Chỉ có đổi vị trí dấu thanh (`thỏa` thành `thoả`): 1.256 header, 4.198 body, 1.140 query. Corpus và query đi qua cùng hàm nên vẫn nhất quán.
- Unit sau tách từ (đếm theo tokenizer PhoBERT):
  - Toàn văn: p50 250, p90 403, max 8.921 token. Có 12.029/26.103 unit (46,1%) dài hơn 256 token.
  - Prefix `header + "\n[TEXT] "`: p50 194, p90 261, max 1.405 token.
  - Chia window bằng `_unit_windows` bản sao (sha khớp `indexing/dense.py`): có **8.835 unit báo lỗi**, gồm 8.778 "context_header quá dài" và 57 "không tiến qua overlap". Còn 17.268 unit chia được: 3.194 unit (18,5%) ra nhiều window, tổng 59.049 window, không window nào > 256.
  - `<unk>` mỗi window: 58.915 window có 1, 132 window có 2, 2 window có 3.
    `<unk>` cố định là `"\n"` trước `[TEXT]`; phần còn lại đến từ 12 từ lạ trong body (`Trù_dập`, `Tử_tuất`, `⁄`, `∑`, `92/2009/NĐ-СР` có chữ Kirin…).
  - 82 window bị dính từ khi decode, ở 18 unit, do `skip_special_tokens` bỏ `<unk>` (mục 2.2).
- Query sau tách từ (`<unk>` tính trong số câu):

  | split/origin | n | p50 | max | > 256 | có `<unk>` |
  |---|---|---|---|---|---|
  | dev/OFFICIAL_QA | 41 | 62 | 321 | **1** (`official-qa:7fc6371b64b1a7e91c56`) | 2 |
  | dev/SYNTHETIC | 1.086 | 26 | 54 | 0 | 15 |
  | train/OFFICIAL_QA | 142 | 73 | 497 | **3** | 3 |
  | train/SYNTHETIC | 14.463 | 25 | 70 | 0 | 27 |

- Giới hạn model trên Kaggle (transformers 4.57.6) khớp mục 2.4: ST `max_seq_length` 258; forward 256 token chạy được, 257 và 258 lỗi `IndexError: index out of range in self`.

## 2. Bước tách từ và giới hạn độ dài trong khe dense (bước 2)

File sửa: `indexing/dense.py`, `retrieval/dense.py`, `retrieval/c1_pipeline.py`, `indexing/provision.py`, cùng module tách từ mới.

### 2.1. Hiện trạng [đã kiểm]

- Encoder nạp bằng `SentenceTransformer(model_name, revision=revision)` (`indexing/dense.py:60-63`).
- Có hai chỗ encode, nên bước tách từ phải chèn vào cả hai:
  - dựng index: `build_dense_index` → `_unit_windows` (`indexing/dense.py:93-129`);
  - truy vấn: `DenseRetriever.score_rows` (`retrieval/dense.py:322-366`).
- `C1Pipeline` truyền nguyên `question` (`c1_pipeline.py:1363`).
- `DenseRetriever` đọc model từ dense manifest, nên `preprocessing` cũng phải đọc từ manifest.

### 2.2. Tách header và body; ký tự xuống dòng

- `_unit_windows` đòi `retrieval_text` bắt đầu bằng `context_header + "\n[TEXT] "`.
  RDRSegmenter đổi khoảng trắng quanh dấu câu (README PhoBERT: `'nghiên_cứu_viên .'`), nên phải tách riêng:
  `seg(header) + "\n[TEXT] " + seg(body)`.
- [đã kiểm, transformers 4.51.3, `vinai/phobert-base-v2@86cd7fd4`] Tokenizer PhoBERT:
  - map `"\n"` thành `<unk>` (id 3, trùng `unk_token_id`);
  - tách `[TEXT]` thành 4 token `[@@ TE@@ XT@@ ]`.
  - Hệ quả: mỗi window có ít nhất một `<unk>` ở chỗ nối header và body.
  - Điểm này nhất quán giữa train, index và query, nên không làm lệch kết quả. Nhưng là nhiễu đầu vào.
- Ý kiến Toàn (02/11): chưa biết, cần nghiên cứu thêm. Đã nghiên cứu, kết quả dưới đây.
- Bằng chứng [đã kiểm 02/11]:
  1. `_unit_windows` đưa cả prefix `context_header + "\n[TEXT] "` vào **mọi window** (`window = prefix + body`, `indexing/dense.py:93-129`). Phần prefix được encode thẳng (`prefix_ids`), không qua decode.
  2. Header có nhiều dòng. Trên corpus local bản v37 (`.scratch/review/ctx/.../review_repair_v37/c1_units.jsonl`, 20.850 unit): 20.850/20.850 header có `"\n"`, mỗi header 7 dòng
     (`[DOCUMENT]`, `[STRUCTURE]`, `[UNIT_TYPE]`, `[VALID_FROM]`, `[VALID_TO]`, `[START_BOUND_STATE]`, `[END_BOUND_STATE]`). Body: 0 unit có `"\n"`.
     Vậy mỗi window PhoBERT có **7 `<unk>`** (6 trong header, 1 trước `[TEXT]`). Mỗi `<unk>` tốn một token trong 256.
  3. Thử tokenizer PhoBERT (transformers 4.51.3): `"Phạm_vi\na ) ..."`, `decode(..., skip_special_tokens=True)` cho ra `"Phạm_via ) ..."`.
     `<unk>` bị bỏ và hai từ bị **dính vào nhau**. `_unit_windows` decode phần body đúng theo cách này. Vì vậy, nếu body bản v49 có `"\n"` thì window bị chia sẽ sai chữ.
     Với bản v37 thì chưa xảy ra vì body không có `"\n"`.
- [x] Chốt 02/11, theo đề xuất: trong bước `preprocessing` của PhoBERT, sau khi tách từ, đổi mọi `"\n"` **bên trong** header và body thành `" "`.
  Giữ đúng một `"\n"` trong `"\n[TEXT] "` để `_unit_windows` không phải sửa.
  - Kết quả: mỗi window còn 1 `<unk>` cố định thay vì 7, tiết kiệm 6 token, và không còn lỗi dính từ khi decode.
  - Các nhãn `[DOCUMENT]`, `[STRUCTURE]`... vẫn phân tách các trường, nên mất `"\n"` không làm mất thông tin.
  - Query đi qua cùng hàm. Ghi trong chuỗi `preprocessing` (ví dụ `vncorenlp-wseg@<ver>+nl2space`). BGE-M3 và AITeamVN giữ `null`, không đổi.
- [x] Kiểm lại trên corpus v49 trong kernel M2: số `"\n"` trong header và body. Đếm `<unk>` mỗi window sau khi áp dụng; nếu còn `<unk>` khác `"\n"` thì báo.
  - Kết quả (mục 1.1): header v49 có 262.197 `"\n"`, trung bình 10 dòng (nhiều trường hơn v37, có thêm `[STRUCTURAL_CONTEXT]` và một số trường khác). Body có 0 `"\n"`.
  - `word_segment` tự bỏ mọi `"\n"`, nên tách header và body riêng là đủ đáp ứng quyết định ở trên, không cần bước đổi riêng. Mỗi window còn 1 `<unk>` cố định.
  - Vẫn còn `<unk>` khác `"\n"` ở 134 window, do 12 từ lạ trong body. Hệ quả là 82 window bị dính từ khi decode (18 unit).
    Lỗi này đến từ `skip_special_tokens=True` trong `_unit_windows`, không đến từ `"\n"`. Cần sửa ở bước 2, ví dụ cắt window trên chuỗi đã tách từ thay vì decode, rồi test.
  - [x] **Đã sửa 02/11, commit `cadc429`**: body của window là đoạn cắt nguyên văn giữa các khoảng trắng, không decode.
    Cách gộp tham khảo `TextSplitter._merge_splits` của LangChain. `TokenTextSplitter` của LangChain cũng cắt token rồi decode như code cũ.
    PhoBERT tách BPE theo `\S+` (`tokenization_phobert.py:279-282`), nên số token cộng dồn đúng theo từ. Tokenizer khác vẫn được kiểm lại bằng cách đếm cả window.
    Manifest ghi `encoding.window_boundary = "whitespace_word"`; manifest cũ không có khóa này.
  - Kiểm trên v49 đã tách từ (M2), tokenizer PhoBERT thật:
    - lỗi "không tiến qua overlap": 57 → 0;
    - mọi window là đoạn con của body; window dài nhất 256;
    - 17.268 unit chia được ở cả hai bản: 59.049 → 58.774 window. 158 unit đổi số window (154 giảm, 4 tăng 1-2);
    - 57 unit trước lỗi nay ra 8.754 window, khoảng 154 window/unit. Header các unit này sát 190 token nên mỗi window chỉ tiến vài token. Hết khi gọn header (câu 11).
  - Từ dài nhất trong body v49: 18 token (`CỘNG_HOÀ_XÃ_HỘI_CHỦ_NGHĨA_VIỆT_NAM`). Từ dài hơn capacity thì báo lỗi `không thể tạo cửa sổ`.
- Ghi chú cho Toàn **[chưa kiểm]**: lỗi decode dính từ là của `_unit_windows`, không riêng PhoBERT. Chưa thử tokenizer BGE-M3/AITeamVN, nên chưa biết index hiện có bị ảnh hưởng không. Nếu body v49 không có `"\n"` thì không bị.
- [đã kiểm] Văn bản chưa tách từ bị cắt sai: `"lao động."` thành `lao`, `độ@@`, `ng.`.
  Văn bản đã tách từ thì đúng: `hợp_đồng`, `lao_động` là một token.

### 2.3. Chỗ lưu trường mới

- `C1Pipeline` đòi `set(dense_model) == {"name", "revision"}` (`c1_pipeline.py:191-198`).
- So sánh nguyên dict `model` ở ba chỗ:
  - bundle (`c1_pipeline.py:267`);
  - dense manifest (`c1_pipeline.py:289`);
  - `_load_prepared_bundle` (`provision.py:342-343`).
- [ ] Giữ `model = {name, revision}`. Thêm `encoding.preprocessing` vào dense manifest (`indexing/dense.py:259-270`).
- [ ] Spec `{name, revision, preprocessing?}`. So sánh riêng với manifest; lệch thì báo lỗi.
  Trường thiếu thì hiểu là `null`; BGE-M3 và AITeamVN giữ `null`.
- [ ] Nạp bộ tách từ một lần qua cache, giống `@lru_cache(maxsize=1)` ở `retrieval/dense.py:28-29`, vì JVM khởi động chậm.
- [ ] Truyền `preprocessing` qua `prepare_provision_indexes`, `complete_provision_indexes` và CLI
  `labor-law-build-provision-indexes`. Đưa vào `_models()["dense"]`.

### 2.4. Lỗi `max_seq_length` của PhoBERT (phải sửa trước khi dựng index) [đã kiểm]

Chuỗi bằng chứng:
1. `vinai/phobert-base-v2` không có `tokenizer_config.json` (HTTP 404).
   Với transformers 4.51.3, `model_max_length` ≈ 1e30, và tokenizer là `PhobertTokenizer` (bản chậm, `is_fast=False`, kể cả khi `use_fast=True`).
2. `config.json` có `max_position_embeddings: 258`, `pad_token_id: 1`.
3. sentence-transformers 5.7.0 (`base/modules/transformer.py:676-686`) gán
   `model_max_length = min(model_max_length, max_position_embeddings)`, tức **258**.
   Sau đó `max_seq_length` trả giá trị này (dòng 867-873).
4. transformers `create_position_ids_from_input_ids` (`roberta/modeling_roberta.py:1684-1686`) đánh vị trí từ
   `padding_idx + 1 = 2`. Chuỗi L token dùng vị trí 2…L+1, mà bảng chỉ có 258 dòng (chỉ số 0…257), nên **L tối đa 256**.
5. Hệ quả với code hiện tại:
   - `indexing/dense.py:172` lấy `model.max_seq_length = 258` để chia window, nên có thể tạo window 257-258 token, gây lỗi chỉ số vị trí trên GPU;
   - `retrieval/dense.py:331-335` cho query 257-258 token đi qua;
   - test `_PHOBERT_SLOT` dùng `_ShortEncoder` giả nên không bắt được lỗi này.
   - Với BGE-M3 (`max_position_embeddings` 8194, pad 1) giới hạn đúng là 8194 − 2 = 8192, khớp giá trị đang dùng.

Việc cần làm:
- [x] Sau khi nạp model, chặn `max_seq_length` ở `max_position_embeddings − (pad_token_id + 1)` cho model
  thuộc họ RoBERTa (có `padding_idx` và bảng position học được). Áp dụng ở cả `indexing/dense.py` và trainer.
  Ghi giá trị thật vào manifest.
  - Đã làm 02/11: hàm `cap_max_seq_length` trong `indexing/dense.py`, gọi trong `build_dense_index` và `DenseRetriever.__init__`.
    Trainer (bước 3) sẽ gọi cùng hàm. Cách nhận diện module lấy theo sentence-transformers 5.7 `Transformer._infer_flatten_position_offset`.
    Lấy số dòng thật của bảng `position_embeddings`, không lấy từ config. BGE-M3/AITeamVN: 8194 − 2 = 8192, không đổi, nên index đã dựng vẫn nạp được.
- [x] Test với stub có `max_position_embeddings = 258`: không window nào và không query nào vượt 256.
  `tests/test_dense_max_seq_length.py` dùng RoBERTa tí hon thật (forward 256 chạy, 257 lỗi `IndexError`). `test_c1_phobert_slot_caps_windows_and_queries_at_256` đi hết đường dựng index và truy vấn; khi bỏ phần sửa thì test này lỗi (`258 == 256`).
- [x] Overlap theo `indexing/dense.py` = `min(256, 256 // 4) = 64` (test trên kiểm `window_overlap_tokens == 64`).
- [x] Query > 256 token sau tách từ: **từ chối** (chốt 02/11, theo đề xuất bên dưới). Đo số câu dev > 256 ở mục 1.
  Nếu số đo khác 0 thì báo Toàn trước khi train.
  - **Số đo M2 khác 0**: dev có 1 câu (`official-qa:7fc6371b64b1a7e91c56`, 321 token), train có 3 câu (`official-qa:1e434987f89810e6ef93`, `…3488bb02e8b718cdfdac`, `…56c78715615af3ccdf4e`, max 497). Cả 4 câu đều là OFFICIAL_QA.
    Nếu giữ luật từ chối như `retrieval/dense.py:331-335` thì câu dev này không chấm được.
  - **Chốt 02/11 (Sáng): giữ luật từ chối, không cắt query.** Cách áp dụng:
    - Chấm chính thức: script của Toàn (`artifacts/runs/expand/eval_runtime_2026-11-01/eval_full/run_eval.py:219-227`) bắt lỗi từng query, ghi `RUN_FAILURE` và **giữ câu đó trong mẫu số** (hit rỗng). Không cần sửa gì.
    - Chọn checkpoint trên dev (mục 3.4): làm giống script trên, câu 321 token tính là trượt, mẫu số vẫn 41. Câu này trượt ở mọi checkpoint nên không đổi thứ hạng giữa các checkpoint. Log số câu bị từ chối.
    - Train: bỏ 3 câu train > 256 token khỏi tập train của PhoBERT, ghi `query_id` và số lượng vào receipt. Không áp dụng cho BGE-M3/AITeamVN (giới hạn 8192).
  - Ý kiến Toàn (02/11): "dùng 2 nhân GPU nên query đó chạy được". **Câu này chưa trả lời được câu hỏi.**
    Giới hạn 256 đến từ bảng position embedding có 258 dòng (mục 2.4, bước 2-4), không đến từ VRAM.
    Hai GPU chia batch ra hai máy, không làm dài thêm chuỗi tối đa một lần encode. Câu hỏi vẫn còn mở.
  - Hiện trạng [đã kiểm]: `retrieval/dense.py:331-335` đang **từ chối** (raise `DenseRetrievalError`, rồi thành `C1PipelineError`).
  - Đề xuất: giữ hành vi từ chối như hiện có, đo số câu dev > 256 ở mục 1. Nếu bằng 0 thì không cần thêm luật cắt.
    Nếu cần biết số câu eval vượt 256 thì Toàn đếm, vì Sáng không đọc `eval/`.

### 2.6. Header quá dài so với 256 token: lỗi chặn mới từ M2 [đã đo, chưa chốt cách sửa]

Bằng chứng:
- `_unit_windows` báo lỗi khi `capacity = 256 − 2 − len(prefix) ≤ 64`, tức prefix ≥ 190 token (`indexing/dense.py:105-107`).
  Vòng lặp trong `build_dense_index` (`indexing/dense.py:180-183`) không bắt lỗi này, nên **unit lỗi đầu tiên làm dừng cả lần dựng index**.
- M2 trên v49: 8.835/26.103 unit (33,8%) báo lỗi. Riêng 14.114 unit có prefix ≥ 190; trong đó 8.778 unit có toàn văn > 256 nên phải chia window và báo lỗi.
- Phân rã token header (`artifacts/runs/expand/wseg_check_2026-11-02/output/header_analysis_v1.json`, script `../analyze_header.py`, chạy local trên `seg_units.jsonl` của kernel):
  - Riêng các nhãn `[ DOCUMENT ]`, `[ UNIT _ TYPE ]`… đã tốn p50 **70 token**/unit.
  - Theo trường (tính cả nhãn), p50:
    - `STRUCTURAL_CONTEXT`: 56 trên toàn corpus, 79 ở nhóm prefix ≥ 190; max 1.254;
    - `DOCUMENT` 30, `STRUCTURE` 28;
    - năm trường `UNIT_TYPE`, `VALID_FROM`, `VALID_TO`, `START_BOUND_STATE`, `END_BOUND_STATE` cộng lại khoảng 71.
- Hệ quả: với header hiện tại thì **không dựng được index C1-PhoBERT**, kể cả khi đã sửa mục 2.4.
  Chưa đo prefix trên văn bản thô. Vì vậy chưa biết tách từ (ví dụ `[UNIT_TYPE]` thành `[ UNIT _ TYPE ]`) làm prefix thay đổi bao nhiêu.
- [đã kiểm một phần] C1 có đường lọc thời gian riêng: trường `temporal` trong metadata và module `temporal/` (`c1_pipeline.py:55-62, 317`).
  Chưa kiểm hết xem có chỗ nào đọc chữ `VALID_*` trong header không.

Các hướng (chưa chọn; header là dữ liệu của Toàn nên cần Toàn quyết):
1. Header gọn **chỉ cho PhoBERT**, trong bước `preprocessing`: bỏ hoặc rút nhãn, bỏ các trường thời gian/trạng thái, cắt `STRUCTURAL_CONTEXT` theo ngân sách token.
   Áp dụng như nhau cho train, index và query, ghi vào chuỗi `preprocessing`. Cần đo lại số unit lỗi sau khi đổi.
2. Cắt prefix ở một ngân sách cố định (ví dụ ≤ 128 token) trong `_unit_windows`, áp dụng cho mọi model. Cách này đổi cả index BGE-M3 và AITeamVN.
3. Chỉ đưa header vào window đầu. Cách này đổi định nghĩa window trong hợp đồng.

Đề xuất: hướng 1. Hướng này không đụng tới BGE-M3/AITeamVN, và căn cứ là các trường thời gian đã có đường lọc riêng qua metadata.
Nhưng nó làm `retrieval_text` của PhoBERT khác hai model kia. Toàn cần xác nhận rằng như vậy vẫn được coi là so sánh công bằng (proposal và hợp đồng train_pairs).

### 2.5. Test

- [ ] Lệch `preprocessing` thì bị từ chối. Manifest cũ được hiểu là `null`, bundle BGE-M3 cũ vẫn nạp được.
- [ ] Header và body tách riêng, prefix khớp, window ≤ 256.
- [ ] Query ở runtime đi qua cùng bước tách từ.
- [ ] Dùng lại `_ShortEncoder`, `_PHOBERT_SLOT` (`tests/integration/test_c1_pipeline.py:674`); mock bộ tách từ để không cần Java.

## 3. Trainer (bước 3)

File mới: `src/labor_law_rag/training/dense.py` (cùng `training/config.py` ở mục 7), kèm test.

### 3.1. Phần đã có, chỉ nối vào [đã kiểm, `training/losses.py`]

- `masked_infonce(scores, positive_mask, neg_type, temperature, sample_weight=None)`:
  - InfoNCE trung bình trên positive;
  - mẫu số chỉ gồm negative của chính câu;
  - trả `loss`, `per_query`, `valid`, `stats`.
- `build_neg_type(unit_ids, positives, hard, masked)`: dựng ma trận 0-4.
  `masked` là `partial(train_mining.in_batch_masked, view)`. Hàm này đòi `unit_ids` không trùng.
- `aggregate_windows(window_scores, window_unit, num_units)`: điểm unit = max qua window.
- `cosine_scores`, `window_stats`, `group_mean`.
- `MetricsLogger`: ghi `metrics.jsonl`, `config.json`, `receipt.json`. Dừng chạy khi gặp NaN hoặc inf.
- `NHIEM_VU_TIEP_THEO.md` ghi rõ: không dùng `MultipleNegativesRankingLoss` vì nó không hỗ trợ mask theo cặp.

### 3.2. Vòng train: tự viết, không dùng `SentenceTransformerTrainer`

Lý do: mỗi unit có số window khác nhau, và mask phụ thuộc cả batch. Định dạng cột cố định của trainer có sẵn không chứa được.
- [ ] Vòng PyTorch thuần:
  - nạp `SentenceTransformer` làm encoder (mean pooling, xem mục 8.2);
  - AdamW, scheduler tuyến tính có warmup;
  - AMP fp16, `GradScaler`, clip grad;
  - mọi tham số lấy từ YAML (mục 7).
- [ ] Mỗi bước:
  1. lấy batch câu `split=train`;
  2. gom pool unit gồm positive và hard negative của cả batch (không trùng);
  3. tách từ (nếu cần) và chia window bằng đúng hàm của index (mục 2), tính sẵn một lần cho toàn corpus;
  4. encode query và window;
  5. `cosine_scores` → `aggregate_windows` → `build_neg_type` → `masked_infonce`.
- [ ] Log mỗi bước:
  - `result.stats`, `lr`, `grad_norm`, `step_time_s`, `temperature`;
  - loss theo `origin` qua `group_mean`;
  - `window_stats`, `inbatch_masked_frac`.
- [ ] Encode query nguyên văn: không prefix, không `query_time`, không task mode (hợp đồng; `c1_pipeline.py:1363`).

### 3.3. GradCache để có batch lớn trên T4

- [đã kiểm] sentence-transformers 5.7.0 có `base/losses/gradcache.py`. `CachedLossMixin` làm GradCache 3 bước:
  1. embed không gradient;
  2. tính loss và backward tới embedding để lấy cache gradient;
  3. embed lại có gradient, nối cache vào.
  - `RandContext` phát lại trạng thái RNG nên dropout giống hệt giữa lượt 1 và lượt 3.
  - Mixin chỉ đòi lớp con viết `calculate_loss(reps, labels, with_backward)`, nên cách làm không phụ thuộc loss.
- [ ] Viết GradCache trong vòng train riêng theo đúng 3 bước trên. Dùng lại `RandContext` (đã pin 5.7.0).
  - Mini-batch theo số window, lấy từ YAML.
  - Loss là `masked_infonce` trên toàn batch.
- [ ] Test CPU: gradient khi có GradCache bằng gradient khi không có (sai số fp32 nhỏ), trên model nhỏ.
- Có cần GradCache không phụ thuộc VRAM **[chưa đo]**. Batch 64 câu tạo pool khoảng 64 × (1 + 3,8) unit
  (số trung bình 3,8 hard negative lấy từ hợp đồng), cộng window. Đo ở mục 4. Nếu batch vừa VRAM thì tắt bằng YAML.

### 3.4. Đánh giá dev và chọn checkpoint

- [ ] Encode toàn corpus (theo window, max về unit), truy xuất dense-only cho câu `split=dev`.
  Tính `recall@k` và `mrr`, báo riêng `OFFICIAL_QA` (41 câu) và `SYNTHETIC` (1.086 câu).
- [ ] Chọn checkpoint theo dev `OFFICIAL_QA`, cùng một luật cho mọi lượt. Ghi `selected=1`.
  - Toàn chốt (02/11): chỉ số chính là **`recall@10`**.
  - Toàn hỏi con số 100 lấy từ đâu. Đó là đề xuất cũ của Sáng, có hai căn cứ [đã kiểm]:
    1. kênh dense của C1 chỉ trả 100 ứng viên: `dense.retrieve(question, eligible_row_ids=..., limit=100)` (`c1_pipeline.py:1363-1365`);
    2. `B_pre=100` (`Research_Proposal_02_pipeline_b0.md` dòng 7, 35, 279: "Mỗi kênh giữ tối đa 100 source entity phân biệt sau gộp cửa sổ").
    `recall@100` đo kênh dense có đưa được bằng chứng vào pool trước reranker không. `recall@10` đo thứ hạng ở đầu danh sách. Theo luật Toàn chốt, `recall@100` vẫn được log để đối chiếu nhưng không dùng để chọn.
  - Luật chọn, chốt 02/11 theo đề xuất. So lần lượt, khóa trước khi chạy:
    1. `recall@10` dev `OFFICIAL_QA` cao hơn;
    2. bằng nhau thì `MRR` dev `OFFICIAL_QA`;
    3. vẫn bằng nhau thì `recall@10` dev `SYNTHETIC`;
    4. vẫn bằng nhau thì chọn checkpoint ít bước hơn.
  - Lý do: 41 câu cho ít mức điểm, nên hòa xảy ra thật. Luật so lần lượt cho kết quả xác định và không phụ thuộc cách tính khoảng tin cậy.
    Khoảng tin cậy (bootstrap trên câu) vẫn được báo, nhưng không dùng để chọn.
- Chỉ số dev là dense trên toàn corpus. Runtime lọc theo eligibility trước, nên dev là chỉ số đại diện, không trùng số eval.
- [ ] Chi phí một lần đánh giá **[chưa đo]**: quyết định số lần đánh giá trong một epoch.

### 3.5. Đầu vào và test

- [ ] Đọc `train/pairs.jsonl` hoặc `train/pairs_dpr.jsonl`, kiểm sha256 theo `FREEZE.json`.
- [ ] Dựng `CorpusView` bằng `build_view(units, metadata, edges)` (`train_mining.py:56-81`; cần cạnh `HAS_VERSION`, `REFERENCES`).
  Path metadata và edges trong `corpus/`: **[chưa kiểm]**, đọc `FREEZE.json` để xác định.
- [ ] Path trỏ vào `eval/` hoặc split khác thì báo lỗi.
- [ ] Test CPU với fixture đúng schema:
  - nối loss đúng (mask, max qua window);
  - câu chỉ có in-batch negative vẫn tham gia loss;
  - GradCache khớp gradient;
  - receipt đủ trường;
  - đọc `eval/` thì bị từ chối;
  - loss giảm sau vài bước.

## 4. Smoke train trên Kaggle (bước 4)

- [ ] Kernel train smoke cho PhoBERT và BGE-M3: vài trăm bước trên một phần nhỏ `train/pairs.jsonl`. Đo:
  - [ ] VRAM đỉnh và thời gian một bước, khi bật và khi tắt GradCache, ở batch 64;
  - [ ] VRAM khi full fine-tune BGE-M3: quyết full hay LoRA theo proposal 2.4.5;
  - [ ] `torch.cuda.is_bf16_supported()` trên GPU Kaggle, để quyết fp16 hay bf16;
  - [ ] thời gian một lần đánh giá dev;
  - [ ] tỷ lệ unit bị chia window cho từng backbone.
- [ ] Lưu checkpoint bằng `SentenceTransformer.save`:
  - `sentence_bert_config.json` phải ghi `max_seq_length: 256`, để model nạp lại không quay về 258;
  - `modules.json` có Pooling mean.
  - Push HF private, lấy commit SHA.
- [ ] Dựng index từ bản sao `build_c1_dense_aiteamvn/build.py`: prepare lại, đổi `MODEL`, thêm `preprocessing`.
  Kernel mẫu chép nguồn tới đúng path tuyệt đối trong manifest và kiểm sha256 (`stage_sources`). Không nới phép kiểm path.
- [ ] Nạp `C1Pipeline(dense_model=...)` theo mẫu `eval_q2_notrain/run_eval.py`, chỉ trên vài câu dev.
- [ ] Đưa HF token vào kernel: Toàn giao Sáng tự thêm (02/11). Cách làm **[chưa kiểm]**.
  `scripts/kaggle_provision_index.py` đã bỏ Kaggle Secrets, chuyển sang đọc `gh.env` (`e6bf43e`). Đọc cách làm đó trước khi chọn.
  Không đưa credential vào notebook, log hay output.
- [ ] Chỉ push hoặc chạy kernel khi Sáng yêu cầu.

## 5. Scorer hai tầng (bước 5): đã có

- [đã kiểm] `scripts/score_version_panels.py` có `STAGES = ("pre_rerank", "post_rerank")`, `--systems`, `--frozen`, `--frozen-set`.
  `score_paired_by_query.py --group` có trên `origin/main`. Không viết lại.
- [ ] Thêm test cho tên mốc mới (`C1-PhoBERT`...) nếu test hiện có chưa phủ.
- [x] Toàn chốt (02/11): **Toàn chạy scorer trên `eval/`**. Sáng giao spec `dense_model` và bundle; Sáng không đọc gold.
  `NHIEM_VU_TIEP_THEO.md` còn ghi giao Sáng; **Toàn sửa** file này cho khớp (Sáng báo 02/11). Sáng không sửa.

## 6. Code train chung cho lưới 2 × 2 (bước 6)

| | `pairs_dpr.jsonl` (in-batch + 3 `N_LEX`) | `pairs.jsonl` (trung bình 3,8 hard negative) |
|---|---|---|
| PhoBERT | **C1-PhoBERT** | C1-PhoBERT + dữ liệu đề xuất |
| BGE-M3 | P1 − dữ liệu đề xuất | P1 |

- [ ] Một trainer cho cả bốn ô. Khác nhau chỉ ở YAML: backbone, revision, `preprocessing`, file dữ liệu.
- [ ] Giữ chung cho mọi ô: luật mask, luật window, luật chọn checkpoint, chế độ full/LoRA, số lượt thử, 3 seed (proposal 2.4.5).
- [ ] Một kernel train tham số hóa bằng đường dẫn YAML cộng seed.
- [ ] Script tổng hợp 3 seed: trung bình và độ lệch chuẩn của chỉ số dev.
- [ ] Bước sau train: dựng index và sinh spec `dense_model`.
- [ ] Batch: Toàn chốt (02/11) là chạy trên Kaggle, bắt đầu từ batch lớn nhất rồi hạ dần nếu tràn VRAM. Chi tiết ở mục 8.3, dòng Batch.
- [x] Số lượt thử: **bằng nhau cho cả 4 ô** (chốt 02/11). Căn cứ: `Research_Proposal_04_p1.md` dòng 152-155: "C1-PhoBERT và P1 chỉnh learning rate, temperature (lưới {0,02; 0,05}) và số epoch với cùng số lượt thử, cùng 3 seed".
  Mỗi ô 4 cấu hình × 1 seed + 2 seed thêm = 6 lượt, tổng 24 lượt.
- [ ] Ngân sách GPU: không chốt được trước khi có số đo. Sau smoke (mục 4), tính thời gian một lượt × 24, so với quota GPU Kaggle của tài khoản chạy, rồi báo Toàn.
  Nếu không đủ thì giảm như nhau ở cả 4 ô (ví dụ bớt một giá trị lr), không giảm riêng một ô.

## 7. Cấu hình bằng YAML, không gán cứng (bước 7)

Hiện trạng [đã kiểm]:
- `configs/` của repo đang dùng JSON (ví dụ `configs/retrieval/c1_full.json`). Code `src/` và `scripts/` chưa dùng YAML.
- `pyyaml` chưa khai báo trong `pyproject.toml`, nhưng là dependency của `transformers` 4.51.3 và `huggingface-hub` 0.30.2 (`pip show`), nên có sẵn trong extra `train`.
- Kernel mẫu hiện gán cứng `MODEL`, `PACKAGES`, `INDEX`, `CORPUS` ngay đầu file.

Việc cần làm:
- [x] Khai báo `pyyaml` vào extra `train` (Toàn đồng ý 02/11). Thêm cả `pydantic` vì `config.py` import trực tiếp.
  `uv.lock` chỉ thêm 4 dòng; giữ `revision = 3` (uv 0.13.6 ghi 5), `uv lock --check` vẫn qua.
- [x] `src/labor_law_rag/training/config.py` (02/11). **Đổi so với plan: dùng pydantic v2 thay cho dataclass** (Sáng đồng ý 02/11).
  - So sánh trước khi làm: `HfArgumentParser.parse_yaml_file` báo khóa lạ nhưng chỉ nhận cấu trúc phẳng và không kiểm kiểu. OmegaConf/Hydra thêm dependency mới.
    pydantic đã có qua fastapi: `extra="forbid"`, `frozen`, `strict`, ràng buộc miền bằng `Field`.
  - `yaml.safe_load`, báo lỗi khi thiếu khóa hoặc có khóa lạ, không có giá trị mặc định trong code;
  - kiểm kiểu và miền giá trị: lr, temperature > 0; revision là SHA 40 ký tự hex; `ks` tăng dần và có 10; đường dẫn tương đối, không `..`, không `eval/`; `pairs` phải trong `train/`;
  - `"???"` là giá trị chưa điền (quy ước MISSING của OmegaConf). Còn `"???"` thì báo lỗi kèm danh sách khóa.
  - Chuỗi số không có dấu chấm như `1e-5` bị PyYAML đọc thành chuỗi, và strict mode từ chối thay vì tự ép kiểu (có test).
- [x] Ghi config đã phân giải, `resolved_sha256` và sha256 từng file YAML: `resolve_run` trả bản ghi để đưa vào `config.json` và `receipt.json` (test với `MetricsLogger`).
- [x] Ghi đè từ CLI. **Đổi so với plan**: ngoài `seed` và `output_dir`, CLI chọn thêm `lr` và `temperature`.
  Cả ba giá trị phải nằm trong `seeds`, `search.lr`, `search.temperature` khai ở `base.yaml`, nên bốn ô có cùng lưới và cùng số lượt thử. Mọi ghi đè được ghi vào receipt.
- [x] Bố cục: mỗi ô một file có `extends: base.yaml`. File ô chỉ được ghi đè khóa đã có trong base.
  BGE-M3 dùng `pooling: cls` (`1_Pooling/config.json` tại `5617a9f6…`), `max_seq_length: 8192`.
  `data.root` = `/kaggle/input/datasets/phctontrn/vn-labor-law-rag-c1-v49` (log M2). Đường dẫn units, metadata, graph_edges lấy từ `FREEZE.json`, nên mục 3.5 không còn "chưa kiểm".
  Còn `"???"`: `model.preprocessing` (PhoBERT), `train.gradcache_mini_batch_windows`, `eval.every_steps`, `seeds`.
  ```
  configs/training/dense/
    base.yaml                # luật chung cho mọi ô
    c1_phobert_dpr.yaml      # C1-PhoBERT
    c1_phobert_proposed.yaml
    p1_bge_m3_dpr.yaml
    p1_bge_m3_proposed.yaml
  ```
- [x] Kernel Kaggle đọc YAML (03/11, commit 603c607): khối `runtime` trong `base.yaml` gồm `packages`
  (test kiểm khớp `uv.lock`) và `kaggle_dataset`. `build_kernels.py` phân giải YAML trong payload, chép gói vào `RUN`
  và ghi `dataset_sources`. Model và tham số train trainer đọc thẳng từ YAML.
  `kernel-metadata.json` vẫn là JSON, nhưng được sinh từ YAML. Owner Kaggle là `--owner` bắt buộc, vì đổi theo người chạy chứ không theo thí nghiệm.
  **Lệch plan:** runner tìm gói dữ liệu trong `/kaggle/input` bằng `FREEZE.json` rồi ghi đè `data.root`, vì đường dẫn mount đổi giữa các phiên.
  Dữ liệu vẫn kiểm sha256 theo `FREEZE.json`, và giá trị ghi đè có trong receipt.
- [x] Optimizer, lịch lr, luật chọn checkpoint trong YAML (03/11, commit 603c607):
  - `train.adam_beta1/adam_beta2/adam_epsilon` và `train.lr_scheduler_type` (qua `transformers.get_scheduler`), giữ giá trị cũ;
  - `eval.select_by` thay `select_metric`/`select_origin`. Trước đó hai khóa này chỉ được ghi lại, trainer không đọc;
  - `eval.mrr_cutoff` thay hằng trong code.
  - Còn trong code: thứ tự phá hòa cuối cùng là "ít bước hơn", danh sách origin dev (`OFFICIAL_QA`, `SYNTHETIC`, theo hợp đồng train_pairs), công thức xáo thứ tự epoch theo seed.
  - Tham số của các kernel chẩn đoán đã chạy xong (`check`, `memprobe`, `vramdiag`) vẫn nằm trong `build_kernels.py`.
- [x] Test: thiếu khóa hoặc thừa khóa thì lỗi; cùng YAML thì cùng sha256; giá trị ghi đè có trong receipt (`tests/test_training_config.py`, 37 test).
- [x] Kernel đọc danh sách package từ YAML: xem mục trên.

Mẫu `c1_phobert_dpr.yaml` (giá trị lấy theo mục 8.3):
```yaml
model:
  name: vinai/phobert-base-v2
  revision: 86cd7fd4c148980922ac11a2cf5e257f2ba639e1
  pooling: mean
  max_seq_length: 256
  preprocessing: vncorenlp-wseg@<điền sau M2>
data:
  pairs: train/pairs_dpr.jsonl
  freeze: FREEZE.json
train:
  batch_queries: 64
  gradcache_mini_batch_windows: <điền sau mục 4>
  lr: 2.0e-5
  temperature: 0.05
  warmup_ratio: 0.1
  weight_decay: 0.01
  max_grad_norm: 1.0
  max_epochs: 5
  precision: fp16
eval:
  every_steps: <điền sau mục 4>
  select_metric: recall@10        # Toàn chốt 02/11
  select_origin: OFFICIAL_QA
  ks: [10, 50, 100]               # @50, @100 chỉ log để đối chiếu
seeds: [<chốt trước khi chạy>]
```

## 8. C1-PhoBERT từ đầu tới cuối (bước 8, trọng tâm)

Định nghĩa (proposal, bảng mốc ở `Research_Proposal_04_p1.md`):
- C1-PhoBERT là bi-encoder PhoBERT-base, mean pooling. Query và corpus cùng tách từ bằng RDRSegmenter.
- Bắt buộc fine-tune theo công thức SBERT/DPR: in-batch negative cộng `N_LEX`.
- Trong lưới 2 × 2, ô này dùng `pairs_dpr.jsonl`. Ô "C1-PhoBERT + dữ liệu đề xuất" dùng cùng code và cùng YAML base, chỉ khác file dữ liệu.

### 8.1. Khảo sát nguồn mở và tài liệu (theo CLAUDE.md)

| Nguồn | Cấu hình đã kiểm | Áp dụng |
|---|---|---|
| `bkai-foundation-models/vietnamese-bi-encoder` (model card) | PhoBERT-base-v2; MNRL `scale=20` (bằng τ=0,05), cos_sim; batch 32; AdamW lr 2e-5; WarmupLinear 1000 bước; weight_decay 0.01; max_grad_norm 1; 15 epoch; max_seq_length 256; mean pooling. Dữ liệu MS MARCO, SQuAD v2 (bản dịch) và 80% Zalo 2021. Acc@10 93,59 trên 20% Zalo còn lại. Không ghi bộ tách từ | Mốc tham số chính cho PhoBERT. Không dùng làm backbone, vì proposal yêu cầu fine-tune từ PhoBERT trên dữ liệu đề tài |
| Son và cộng sự 2024, paper [31] (`docs/references/papers/markdown/EN/12_...md`) | Bi-encoder PhoBERT-base-v2; 1 positive + 7 hard negative (mine bằng BGE-M3) + in-batch; batch 64; AdamW lr 2e-5; 5 epoch; InfoNCE tích vô hướng với **τ = 1**; chia passage theo 256 token; tách từ bằng Underthesea | Batch 64, lr 2e-5, số epoch. τ = 1 trên tích vô hướng không chuyển sang được cosine, nên không dùng |
| Pham và cộng sự 2022, paper [30] (PDF arXiv 2209.14494) | VnCoreNLP tách từ; mức từ tốt hơn mức âm tiết; sentence-transformer 3 vòng (35, 20, 15 negative); batch 8, 4 epoch, lr 1e-5; contrastive loss dạng cặp; MLM tiếp trên corpus luật trước | Căn cứ cho RDRSegmenter và lr 1e-5. Không làm MLM thêm (mục 8.5) |
| `CuongNN218/zalo_ltr_2021` (lời giải Zalo, được [30] trích) | PhoBERT-large + MLM 20 epoch + Condenser/coCondenser; `ContrastiveLoss`; batch 32; lr 1e-5 gán cứng; warmup 1000 bước; max_seq_length 256; 2 vòng hard negative (BM25 rồi model). Script công bố có lỗi (`if round == 1` dùng hàm builtin). README không ghi điểm | Tham khảo lr 1e-5 và `warmup_ratio 0.1` của bước Condenser. Không chép code |
| sentence-transformers 5.7.0 (mã nguồn wheel) | MNRL mặc định `scale=20.0`, `cos_sim`; GradCache trong `base/losses/gradcache.py`; model HF thuần thì tự thêm Pooling `"mean"` (`sentence_transformer/model.py:1076-1086`); lỗi `max_seq_length` 258 (mục 2.4) | Pooling mean; viết GradCache theo mixin; sửa `max_seq_length` |

### 8.2. Kiến trúc đã chốt theo căn cứ

- **Backbone `vinai/phobert-base-v2` @ `86cd7fd4c148980922ac11a2cf5e257f2ba639e1`** (SHA của `main` trên HF, kiểm ngày 02/11).
  - Căn cứ: bkai và [31] dùng v2; test `_PHOBERT_SLOT` của repo dùng v2. v2 pretrain trên 20GB + 120GB OSCAR-2301 (README).
  - Proposal chỉ ghi "PhoBERT-base".
  - Ý kiến Toàn (02/11): dùng v2 làm thử, chạy smoke (mục 4) xem có ổn không rồi mới chốt.
  - "Ổn" nghĩa là đạt đủ các tiêu chí sau trong smoke (chốt 02/11, theo đề xuất):
    1. không có NaN hoặc inf;
    2. loss giảm;
    3. không window hay query nào vượt 256 token;
    4. `recall@10` dev `OFFICIAL_QA` sau smoke không thấp hơn PhoBERT-v2 chưa train trên cùng tập dev.
  - Không đạt thì báo Toàn kèm log trước khi chạy lưới. Nếu đổi backbone thì đổi trước khi chạy lưới, vì revision nằm trong YAML và manifest.
- **Pooling mean, chuẩn hóa L2, cosine.** Căn cứ: proposal, mặc định của sentence-transformers, `cosine_scores` của loss, `normalize_embeddings=True` của index.
- **`max_seq_length = 256` gán tường minh**: mục 2.4.
- **Tách từ RDRSegmenter (VnCoreNLP wseg)**, header và body riêng, áp dụng như nhau cho train, index và query.
- **Tokenizer bản chậm `PhobertTokenizer`** (transformers 4.51.3 không có bản nhanh). Tách từ và chia window cho toàn corpus nên làm **một lần** rồi cache kèm sha256. Không làm lại ở mỗi bước train. Thời gian **[chưa đo]**.

### 8.3. Hyperparameter: giá trị đề xuất và căn cứ

| Tham số | Đề xuất | Căn cứ / ghi chú |
|---|---|---|
| Loss | `masked_infonce` | Hợp đồng; Toàn đã cài |
| Temperature | lưới {0,02; 0,05} | Hợp đồng. 0,05 bằng MNRL `scale=20` (bkai, docstring ST) |
| Learning rate | lưới {1e-5; 2e-5} | 2e-5: bkai, [31]. 1e-5: [30], Zalo. Proposal yêu cầu chỉnh lr. Số lượt thử bằng nhau ở cả 4 ô (mục 6) |
| Optimizer | AdamW, weight_decay 0.01 | bkai |
| Clip grad | max_grad_norm 1.0 | bkai |
| Scheduler | tuyến tính, warmup 10% tổng bước | bkai dùng 1000 bước cố định (khoảng 0,4% của 263.760 bước), Zalo/Condenser dùng `warmup_ratio 0.1`. Tập này chỉ khoảng 229 bước/epoch nên tỷ lệ hợp hơn số bước cố định. Đây là lựa chọn, ghi trong YAML |
| Batch | Lớn nhất mà Kaggle chạy được, hạ dần nếu tràn VRAM (Toàn chốt 02/11). Mốc tham khảo 64 | 64 lấy từ [31]. Toàn đã đo mask trên batch 64 (khoảng 279 in-batch negative, khoảng 3,5 hard negative mỗi câu). Hai ràng buộc khi hạ: (1) số in-batch negative phụ thuộc batch, nên batch logic phải **bằng nhau ở cả 4 ô**; BGE-M3 lớn hơn PhoBERT nên BGE-M3 quyết định mức chung; (2) khi tràn VRAM, hạ mini-batch của GradCache trước, giữ batch logic. Chỉ hạ batch logic khi GradCache vẫn không đủ, và hạ cho cả 4 ô. Đo ở mục 4 |
| Chọn checkpoint | dev `OFFICIAL_QA` recall@10 (Toàn chốt 02/11) | Mục 3.4. Phá hòa: MRR OFFICIAL, rồi recall@10 SYNTHETIC, rồi ít bước hơn |
| Hard negative | toàn bộ trong file (DPR: 3 `N_LEX`) | Hợp đồng. Trainer không tự mine |
| Epoch tối đa | 5, chọn checkpoint bằng dev | [31] 5 epoch. 14.605 câu / 64 ≈ 229 bước/epoch |
| Precision | fp16 AMP | bf16 tùy GPU: đo `is_bf16_supported()` ở mục 4 |
| Dropout | 0,1 (giữ config gốc) | Không chỉnh, để không thêm chiều thử |
| Seed | 3 seed cố định | Proposal 2.4.5; báo trung bình ± độ lệch |

Quy trình chỉnh (giữ "cùng số lượt thử" với P1):
1. Lưới 2 lr × 2 τ = 4 cấu hình. Mỗi cấu hình chạy 1 seed, chọn checkpoint bằng early stopping trên dev.
2. Chọn cấu hình bằng đúng luật so lần lượt ở mục 3.4. Khoảng tin cậy chỉ báo, không dùng để chọn.
3. Chạy thêm 2 seed với cấu hình đã chọn, tổng 3 seed.
4. Áp dụng y hệt cho ô "C1-PhoBERT + dữ liệu đề xuất" và hai ô BGE-M3.

Chi phí là 4 + 2 = 6 lượt cho mỗi ô; thời gian mỗi lượt **[chưa đo]**.

### 8.4. Luồng đầu-cuối của C1-PhoBERT

1. **Tách từ** (Kaggle CPU hoặc GPU): corpus và query, kèm cache và sha256, chuỗi `preprocessing`.
2. **Train** theo YAML: 6 lượt cho mỗi ô, `MetricsLogger`, vẽ bằng `scripts/plot_training_curves.py`.
3. **Lưu checkpoint đã chọn**: kiểm `max_seq_length: 256` và Pooling mean, push HF private, lấy SHA.
4. **Dựng index**: prepare lại (bundle gắn với model), complete dense với `{name, revision, preprocessing}`. Ghi tỷ lệ unit bị chia window.
5. **Nạp kiểm**: `C1Pipeline(dense_model={name, revision, preprocessing})` trên vài câu dev.
6. **Eval** (Toàn chạy, theo ý kiến 02/11; Sáng giao spec và bundle): mẫu nhỏ trước, rồi full 2 shard; `score_version_panels.py --systems ... --frozen ...`;
   `score_paired_by_query.py --group CURRENT`; báo hai tầng `pre_rerank`/`post_rerank`.

### 8.5. Ngoài phạm vi (cần [T] nếu muốn làm)

- MLM tiếp trên corpus luật, hoặc Condenser ([30], Zalo). Làm vậy là đổi định nghĩa mốc "SBERT/DPR", và phải làm tương ứng cho P1.
- PhoBERT-large: proposal ghi PhoBERT-base.
- Đặt trọng số loss theo `origin`: hợp đồng ghi không đặt; muốn thì Toàn quyết trước.

### 8.6. Rủi ro đã biết

| Rủi ro | Căn cứ | Cách xử lý |
|---|---|---|
| Window hoặc query 257-258 token làm lỗi chỉ số vị trí | Mục 2.4 | Sửa trước khi dựng index, có test |
| `\n` thành `<unk>`, decode làm dính từ | Mục 2.2 | `word_segment` tự bỏ `"\n"` (M2). 82 window dính từ do `<unk>`: đã sửa (`cadc429`), window cắt theo ranh giới từ |
| Header ≥ 190 token, 33,8% unit không chia được window | Mục 2.6 (M2) | **Chặn bước 2 và 8**. Chờ Toàn chọn hướng |
| 4 query OFFICIAL_QA > 256 token (1 dev, 3 train) | Mục 2.4 (M2) | Đã chốt 02/11: từ chối. Dev tính trượt (mẫu số 41), train bỏ 3 câu và ghi receipt |
| Không có Java hoặc VnCoreNLP trên Kaggle | Mục 1 | Toàn báo đã chạy được; vẫn ghi phiên bản trong M2 |
| Tokenizer chậm | Mục 8.2 | Cache window một lần |
| Dev chính thức chỉ 41 câu | Hợp đồng | Báo khoảng tin cậy; luật chọn khóa trước |
| Max qua window: gradient chỉ qua window cao nhất | Hợp đồng, mục "Luật loss" | Log `windows_per_unit`, `split_unit_frac` |
| 99% câu train là SYNTHETIC | Hợp đồng | Báo mọi chỉ số theo `origin` |

## 9. Thứ tự

| Bước | Việc | Phụ thuộc |
|---|---|---|
| 0 | Fast-forward `main` (không lấy `3204001`) | không |
| 1 | Kernel kiểm tách từ (M2) | quyền đọc gói |
| 7 | `training/config.py` và YAML | không; làm song song với 1 |
| 2 | `preprocessing` và sửa `max_seq_length` | M2 (sửa `max_seq_length` làm ngay được) |
| 3 | Trainer, GradCache, test CPU | 2, 7 |
| 4 | Smoke Kaggle, đo VRAM và thời gian | 3 |
| 8 | Lưới tham số C1-PhoBERT, 3 seed, index | 4; Toàn khóa ngân sách |
| 6 | Ba ô còn lại dùng cùng code | 8 |
| 5 | Test scorer cho mốc mới | lúc nào cũng được |

## 10. Câu hỏi cho Toàn và ý kiến ngày 02/11

Bản gốc: `quyet_dinh_toan_2026-11-02.md`.

| # | Câu hỏi | Ý kiến Toàn | Trạng thái | Ghi ở |
|---|---|---|---|---|
| 1 | Đưa `3204001` vào `main`? | Không đưa | Đã chốt | Mục 0 |
| 2 | Bộ tách từ thay thế nếu VnCoreNLP lỗi | Đã chạy và kiểm, chạy được | Đã chốt. Repo chưa có log; M2 vẫn ghi phiên bản và sha256 | Mục 1 |
| 3 | Query > 256 token: cắt hay từ chối | "Dùng 2 nhân GPU nên query đó chạy được" | Chốt theo đề xuất: **từ chối**, như code hiện tại. Giới hạn đến từ position embedding, không đến từ GPU. Đo dev ở M2 | Mục 2.4 |
| 4 | `\n` thành `<unk>` | Chưa biết, cần nghiên cứu | Đã nghiên cứu. Chốt theo đề xuất: đổi `"\n"` trong header/body thành `" "`, giữ `"\n[TEXT] "`. Kiểm lại trên v49 ở M2 | Mục 2.2 |
| 5 | Xác nhận `phobert-base-v2` | Làm thử, xem ổn mới chốt | Tạm dùng v2. Chốt sau smoke theo 4 tiêu chí | Mục 8.2 |
| 6 | Lưới lr × τ, số lượt thử cho P1, ngân sách GPU | Chạy trên Kaggle, thử cái lớn nhất rồi hạ dần nếu tràn VRAM | Hiểu là batch lớn nhất, bằng nhau ở 4 ô. Số lượt thử bằng nhau (proposal dòng 152-155), 24 lượt. Ngân sách: tính sau smoke | Mục 6, 8.3 |
| 7 | Chỉ số chọn checkpoint | `recall@10`, không phải `recall@100`; hỏi căn cứ của 100 | `recall@10`; phá hòa MRR → recall@10 SYNTHETIC → ít bước hơn. Khoảng tin cậy chỉ báo | Mục 3.4, 7, 8.3 |
| 8 | HF token vào kernel | Sáng tự thêm | Đã chốt | Mục 4 |
| 9 | Ai chạy scorer trên `eval/` | Toàn | Đã chốt. Toàn sửa `NHIEM_VU_TIEP_THEO.md` | Mục 5 |
| 10 | Thêm `pyyaml`, `py_vncorenlp` vào `pyproject.toml` | Thêm | Đã chốt | Mục 1, 7 |

Điểm "chốt theo đề xuất" là Sáng giao Claude quyết (02/11), nên báo lại Toàn để biết:
- câu 3 (từ chối, và lý do GPU không đổi giới hạn);
- câu 4 (lỗi decode dính từ trong `_unit_windows`; với BGE-M3/AITeamVN chưa kiểm);
- câu 6 (cách hiểu "cái bự nhất");
- câu 7 (luật phá hòa).

Việc còn chờ số đo: tiêu chí "ổn" của v2 (smoke), ngân sách GPU (smoke).

Kết quả M2 (02/11, mục 1.1) mở lại hai câu và thêm một câu, cần Toàn trả lời trước bước 2/3:
- Câu 3: dev có 1 query > 256 token, train có 3 (đều OFFICIAL_QA). **Sáng chốt 02/11: giữ luật từ chối** (cách áp dụng ở mục 2.4). Báo Toàn để biết.
- Câu 4: đã tự giải quyết vì `word_segment` bỏ `"\n"`. Còn lỗi dính từ do `<unk>` (82 window), Sáng sửa ở bước 2.
- **Câu mới 11**: header ≥ 190 token làm 8.835 unit (33,8%) không chia được window, nên index C1-PhoBERT dừng ngay. Chọn hướng nào ở mục 2.6?
- Báo thêm: VnCoreNLP là GPL-3.0; test `test_training_metrics_log.py::test_receipt_records_input_hash_seed_dev_curve_and_metrics_hash` lỗi riêng trên Windows (CRLF).

## Nguồn

Trong repo:
- `docs/TRAIN_PAIRS_CONTRACT.md`
- `docs/team/sang/NHIEM_VU_TIEP_THEO.md`
- `docs/proposal/Research_Proposal_04_p1.md`
- `src/labor_law_rag/training/losses.py`
- `docs/references/papers/markdown/EN/12_Vietnamese_Legal_Retrieval_Synthetic_Data.md`

Bên ngoài:
- [PhoBERT-base-v2 README](https://huggingface.co/vinai/phobert-base-v2/raw/main/README.md)
- [PhoBERT-base-v2 config.json](https://huggingface.co/vinai/phobert-base-v2/raw/main/config.json)
- [vietnamese-bi-encoder README](https://huggingface.co/bkai-foundation-models/vietnamese-bi-encoder/raw/main/README.md)
- [VnCoreNLP](https://github.com/vncorenlp/VnCoreNLP)
- [PhoBERT GitHub](https://github.com/VinAIResearch/PhoBERT)
- [Pham và cộng sự 2022, arXiv 2209.14494](https://arxiv.org/abs/2209.14494)
- [Son và cộng sự 2024, arXiv 2412.00657](https://arxiv.org/abs/2412.00657)
- [Lời giải Zalo LTR 2021](https://github.com/CuongNN218/zalo_ltr_2021)
- [sentence-transformers: MNRL](https://raw.githubusercontent.com/huggingface/sentence-transformers/main/sentence_transformers/sentence_transformer/losses/multiple_negatives_ranking.py)
- [sentence-transformers: CachedMNRL](https://raw.githubusercontent.com/huggingface/sentence-transformers/main/sentence_transformers/sentence_transformer/losses/cached_multiple_negatives_ranking.py)
- Mã nguồn wheel `sentence-transformers==5.7.0` và `transformers==4.51.3`: đọc trong venv tạm, không cài vào dự án.
