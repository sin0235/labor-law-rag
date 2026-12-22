---
pretty_name: VN Labor Law RAG - C1 v49 corpus, train and eval
language:
  - vi
license: other
license_name: pending-review
task_categories:
  - text-retrieval
  - sentence-similarity
tags:
  - legal
  - vietnamese
  - labor-law
  - rag
  - temporal-validity
  - hard-negatives
size_categories:
  - 10K<n<100K
configs:
  - config_name: train_pairs
    data_files: train/pairs.jsonl
  - config_name: train_pairs_dpr
    data_files: train/pairs_dpr.jsonl
  - config_name: eval_primary
    data_files: eval/primary_official_qa/queries.jsonl
---

# VN Labor Law RAG: corpus C1 v49, train và eval

Thẻ này mô tả gói v49 đã đóng băng. Các script dựng pool và dense v49 được giữ theo đường dẫn gốc trong [gói mã lịch sử](https://drive.google.com/file/d/1qhUIZbrGUuf935dwIRnqjt-5UvMcwhay/view).

Dữ liệu của tiểu luận chuyên ngành "Nghiên cứu và xây dựng hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG hỗ trợ phân tích cấu trúc, liên văn bản và hiệu lực thời gian". Tác giả: Trần Phúc Toàn (23110344), Phan Đình Sáng (23110303). Giảng viên hướng dẫn: ThS. Đoàn Minh Trí. Người chịu trách nhiệm dữ liệu: Trần Phúc Toàn. Trạng thái: chốt (freeze) ngày 01/11/2026, đang để private, chưa quyết định giấy phép công bố.

English summary: a frozen snapshot (cutoff 2026-09-04) of 26,103 retrieval units built from Vietnamese labor-law documents, plus 15,732 weakly supervised query-to-unit training pairs (official Q&A and LLM-generated questions) with BM25-lexical, structural and temporal hard negatives, in two negative recipes for a 2 x 2 comparison of bi-encoder backbones and data recipes, plus a frozen evaluation set (487 questions in three sets, with gold Articles and temporal panels). The package contains evaluation gold, so it is private; drop `eval/` before any public release.

## Cấu trúc thư mục

| Đường dẫn | Nội dung |
|---|---|
| `FREEZE.json` | sha256 và kích thước mọi file, revision code, số liệu chốt, tên cũ của file đã đổi tên |
| `corpus/` | snapshot C1 v49: units, catalog, metadata, sparse BM25, graph, ba file mapping version của graph (`reconstruction/provision_versions.jsonl`, `promotion/normative_provision_versions.jsonl`, `structure/structure_candidates.jsonl`); `corpus/MANIFEST.json` |
| `runtime/` | code theo commit, index C1 đủ dense, index B0 và nguồn B0, cấu hình graph C1 để chạy eval |
| `train/pairs.jsonl` | train pairs, công thức đề xuất (N_LEX, N_STRUCT, N_TEMP đã lọc false negative) |
| `train/pairs_dpr.jsonl` | cùng câu và positive, công thức "DPR có mask" (3 N_LEX, không lọc, in-batch negative vẫn qua mask) |
| `train/receipt.json` | receipt bước lọc false negative (sha256 đầu vào và đầu ra; tên file trong receipt là tên cũ, xem `FREEZE.json`) |
| `train/inputs/` | `candidates.jsonl` (negative ứng viên trước lọc), `queries_synthetic.jsonl`, `queries_official.jsonl` |
| `train/seeds/` | seed sinh câu hỏi tổng hợp (`seeds.jsonl` 15.845 seed, `seeds_ntemp.jsonl` 162 seed, `sample_ids.json`); đủ để chạy lại kernel sinh câu |
| `train/lineage/` | manifest và receipt của từng bước tạo dữ liệu; `fnfilter.py` là đúng file code đã chạy (sha256 khớp `code_sha256` trong `train/receipt.json`) |
| `eval/primary_official_qa/` | bộ chính: 178 câu Q&A chính thức (`queries.jsonl`, `labels.jsonl`) |
| `eval/legacy_fair_v32/`, `eval/legacy_holdout_v1/` | hai panel cũ (176 và 133 câu), chỉ báo phụ |
| `eval/panels.jsonl` | panel từng câu (CURRENT, CURRENT_VERIFIED, CURRENT_UNVERIFIED, MIXED, STALE) tại mốc 2026-09-04 |
| `eval/manifest.json`, `eval/mde_proxy.json` | manifest đóng băng và MDE ước lượng |

## Corpus (`corpus/`)

- Snapshot thời điểm 2026-09-04, khớp snapshot C1 v49. `corpus/MANIFEST.json` ghi sha256 từng file; units sha256 `03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed`, metadata sha256 `8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b`.
- 26.103 unit: 25.623 `PROVISION_VERSION` (một phiên bản của một Điều/Khoản/Điểm), 273 `LEGISLATIVE_ACTION`, 207 `RELATION_SUMMARY`. Các unit trỏ tới 380 URL nguồn (`provenance.official_source_url`). `catalog/expanded.json` liệt kê 11 nguồn (vbpl, congbao, vanban.chinhphu, moit, phapdien, baohiemxahoi và các nguồn phụ, trong đó có một nguồn thứ cấp `ts24_secondary`); cả 11 nguồn đều ghi `license: not_declared`.
- Mỗi unit có `retrieval_text` (có ngữ cảnh cấu trúc), `text_raw`, `temporal.legal_interval`, `verification_status`, `provenance` (URL nguồn, checksum artifact). Trạng thái xác minh: `CANDIDATE_TRANSITION_UNRESOLVED` 25.447, `VERIFIED_LEGISLATIVE_TRANSITION` 449, `SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED` 207.
- Hiệu lực: 13.525 phiên bản có `valid_to`, 12.098 phiên bản chưa có `valid_to` (không suy thành còn hiệu lực đã xác minh). `valid_from` từ 1961-11-23 đến 2026-07-01.
- Chỉ 167 identity (cùng Điều) có hơn một phiên bản, tất cả khác văn bản; đây là nguồn của negative thời gian.
- Phạm vi: lao động theo hợp đồng và vòng đời hợp đồng. Cụm lao động nước ngoài (Nghị định 152/2020, 70/2023, 219/2025) chưa được thu thập đầy đủ vào corpus; việc mở rộng đã hoãn. Lương hưu nằm ngoài phạm vi.
- `corpus/` giữ bundle C1 ở trạng thái PREPARED (metadata và sparse BM25, chưa có dense). Bundle đầy đủ (thêm dense BGE-M3 revision `5617a9f6...`, 26.107 vector) nằm ở `runtime/c1_index/`. Manifest các index giữ path tuyệt đối `/kaggle/temp/fair_eval_v30_provision_scope/project/...`; trên Kaggle phải chép `corpus/` rồi phủ `runtime/` vào đúng cây đó (xem `artifacts/runs/expand/eval_runtime_2026-11-01/eval_full/run_eval.py`).
- `runtime/`: `code/` là snapshot `src` theo commit trong `FREEZE.json`; `c1_index/` là index C1 đủ ba channel; `b0_index/` là index B0 (cửa sổ structure-blind cấp Điều, 4.060 Điều, 4.994 cửa sổ) cùng `b0_src/` (units, run, coverage của B0); `config/c1_full.json` là cấu hình graph C1. Chạy lại stage3 từ đầu ra stage2 v48 với code commit `42551529` tái tạo đúng sha units B0 (`6afdf8a9...`); units C1 tái tạo cùng 26.103 `unit_id` nhưng 5.768 unit khác `retrieval_text`, nên bản trong gói là bản đóng băng.

## Train pairs (`train/`)

Mỗi dòng là một câu hỏi:

```json
{"query_id": "str", "query": "str", "query_time": "YYYY-MM-DD hoặc null", "split": "train | dev",
 "family_id": "str", "origin": "OFFICIAL_QA | SYNTHETIC", "positives": ["unit_id"],
 "negatives": [{"unit_id": "str", "type": "N_LEX | N_STRUCT | N_TEMP"}]}
```

Văn bản unit lấy theo `unit_id` từ `corpus/`. Hợp đồng chi tiết nằm trong `docs/TRAIN_PAIRS_CONTRACT.md` của repo mã nguồn. Tên file cũ: `train_pairs.jsonl` thành `pairs.jsonl`, `train_pairs_dpr.jsonl` thành `pairs_dpr.jsonl`.

| Nhóm | Số câu |
|---|---|
| train, OFFICIAL_QA | 142 |
| dev, OFFICIAL_QA | 41 |
| train, SYNTHETIC | 14.463 |
| dev, SYNTHETIC | 1.086 |
| Tổng mỗi file | 15.732 |

- `pairs.jsonl`: negative N_LEX 37.531, N_STRUCT 20.539, N_TEMP 1.028 (trên 1.017 câu train); 861 câu không còn negative sau lọc, các câu này không tham gia loss. `pairs_dpr.jsonl`: cùng câu, cùng positive, cùng split; mỗi câu 3 N_LEX đầu bảng BM25 sau mask, không lọc false negative (cột "DPR có mask" của lưới 2 x 2).
- Positive là nhãn yếu (`WEAK_TRAIN_LABEL`). Q&A chính thức: unit của Điều được đáp án viện dẫn, chọn bằng đoạn trích nguyên văn (`QUOTE_ANCHOR`) hoặc độ phủ trigram của đáp án (`ANSWER_OVERLAP`), cộng mọi unit cùng văn bản. Câu tổng hợp: Qwen3-14B-AWQ (revision `31c69efc29464b6bb0aee1398b5a7b50a99340c3`, vLLM 0.32.0, T4 x2, temperature 0,7) sinh một câu cho mỗi văn bản unit duy nhất (15.845 seed, prompt sha256 `26f498c8...`), cộng 8 câu cho mỗi trong 162 seed có thể sinh N_TEMP. Sau lọc còn 15.710 câu tổng hợp (loại: trích dẫn số Điều/số hiệu, chép seed, trùng, độ dài, bị cắt, gần trùng câu eval hoặc dev).
- Negative: `N_LEX` (BM25 cao nhất ngoài mask), `N_STRUCT` (cùng văn bản và cùng Chương với positive, khác Điều, không có quan hệ cấu trúc hoặc dẫn chiếu với positive, xếp theo BM25), `N_TEMP` (cùng identity với positive, khác văn bản, không có hiệu lực tại `query_time`; `query_time` đặt bằng `valid_from` của positive khi sinh được N_TEMP). Mask loại cùng Điều, văn bản trùng chuẩn hóa, quan hệ cấu trúc hoặc dẫn chiếu đã xác minh với positive.
- Lọc false negative: BGE-M3 zero-shot (revision `5617a9f61b028005a4858fdac845db406aefb181`), loại negative có cosine lớn hơn hoặc bằng 0,95 lần cosine lớn nhất của positive; N_TEMP được miễn vì cố ý gần trùng chữ. Giữ tối đa 3 N_LEX, 2 N_STRUCT, 2 N_TEMP.
- Chia dev: Q&A chính thức tách theo Điều rời nhau (mục tiêu 20%); dev phụ tổng hợp chọn khoảng 5% Điều bằng hash cố định, tách rời Điều với train. Báo cáo hai chỉ số dev riêng, không gộp.

## Bộ eval (`eval/`)

- Bộ chính `primary_official_qa`: 178 câu Q&A chính thức thuộc EVAL của split v2, tách rời Điều với train. Hai panel cũ `legacy_fair_v32` (176 câu) và `legacy_holdout_v1` (133 câu) đã lộ cho phát triển C1 nên chỉ báo phụ. Mỗi thư mục có `queries.jsonl` (`query_id`, `question`, `task_mode`) và `labels.jsonl` (nhãn nguồn: `source_article_keys`, `source_quotes`, mốc thời gian nêu trong câu...).
- Panel tính tại mốc 2026-09-04 từ interval của corpus, độc lập với output của mọi hệ thống: CURRENT khi không Điều gold nào ENDED, STALE khi mọi Điều gold ENDED, còn lại MIXED; một Điều ENDED khi mọi phiên bản (`PROVISION_VERSION`) có `valid_to` đến mốc tra cứu, `valid_to` rỗng được coi là chưa kết thúc, dòng `LEGISLATIVE_ACTION` không tính. CURRENT tách thành CURRENT_VERIFIED (mọi Điều gold có version mà `temporal_validity` trả TRUE) và CURRENT_UNVERIFIED.
- Bộ chính: CURRENT 50 (30 VERIFIED, 20 UNVERIFIED), MIXED 11, STALE 117. Bảng chính báo CURRENT kèm hai phần; STALE và MIXED là panel phụ. Bản đóng băng v1 (01/11/2026) tính cả dòng `LEGISLATIVE_ACTION` vào ENDED nên xếp sai Điều 1 của `61/2020/NĐ-CP` (CURRENT 51, MIXED 12, STALE 115); bản v2 (02/11/2026) sửa quy tắc và đổi nhãn 27 câu, danh sách trong `eval/manifest.json` (`supersedes.changed_queries`). Trong CURRENT_UNVERIFIED của bộ chính, 16 câu có mọi Điều gold với interval `end_bound=UNKNOWN`, nên C1 không thể truy xuất được theo `Eligible=TRUE`.
- Gold ở cấp Điều. Câu không có gold hoặc có Điều gold ngoài corpus bị loại khỏi bộ đóng băng (25 và 17 câu của panel fair cũ); danh sách nằm trong `eval/manifest.json`.
- MDE ước lượng (`eval/mde_proxy.json`, từ phương sai ghép cặp C1 trừ B0 của lượt chạy cũ, power 80%, alpha 0,05): khoảng 0,09 đến 0,14 Recall@10 với 50 câu CURRENT, 0,12 đến 0,18 với 30 câu VERIFIED, 0,09 đến 0,10 với cả 178 câu (phương sai toàn panel lớn hơn phương sai riêng CURRENT); chênh nhỏ hơn mức này giữa các mốc Q2 gần nhau chưa chắc phát hiện được.
- `eval/` chứa gold nên không được dùng để train, mining hay chọn checkpoint. Khi dựng gói, script dừng nếu `query_id` hoặc văn bản câu eval trùng câu train/dev.

## Kiểm soát rò rỉ

- Các Điều của bộ đánh giá và của dev được bảo vệ ở cấp văn bản: positive train không chạm unit trùng văn bản với Điều eval hoặc dev, câu train gần trùng (Jaccard trigram ký tự từ 0,90) câu eval hoặc dev bị bỏ. Script dựng dừng bằng assert nếu vi phạm. Giao giữa Điều gold của eval (126 Điều) và Điều positive train là 0.
- Danh sách Điều bảo vệ riêng (`protected_articles.json`) không nằm trong gói vì Điều gold đã có trong `eval/`.
- Cả 178 câu bộ chính nằm trong Điều của hai panel cũ (Điều bị ép về eval để không rò sang train): câu hỏi mới nhưng Điều đã lộ cho phát triển C1, nên bộ chính không hoàn toàn độc lập với việc tinh chỉnh C1.

## Giới hạn

- Nhãn yếu (distant supervision), không phải nhãn người xác minh từng cặp.
- Dev chính thức chỉ 41 câu; dev phụ tổng hợp do mô hình sinh nên có thiên lệch theo văn phong mô hình.
- N_TEMP chỉ tồn tại ở khoảng 160 unit vì corpus có ít identity nhiều phiên bản; kết luận về tác dụng của N_TEMP cần nêu thận trọng.
- 12.098 phiên bản chưa có `valid_to`: hiệu lực chưa xác minh, không được dùng như open-ended.
- Q&A chính thức lấy từ chinhsachonline.chinhphu.vn (252 câu phía train, `source_url` trong `official_pairs.jsonl`); giấy phép tái phân phối của nguồn này chưa được xác nhận. Vì vậy gói để private.

## Giấy phép và nguồn

Cả 11 nguồn trong catalog ghi `license: not_declared`; chưa có đánh giá pháp lý về tái phân phối. Câu hỏi Q&A chính thức giữ `source_url`. Câu tổng hợp do Qwen3-14B-AWQ sinh. Giấy phép tổng thể chờ Trần Phúc Toàn quyết định trước khi công khai.

## Tái lập

Mã dựng gói v49: `scripts/build_training_release.py`, `scripts/freeze_eval_set.py` và `scripts/mde_proxy.py` trong [gói script lịch sử](https://drive.google.com/file/d/12X5B5YKw9ItgeN9H-DomcOI9gyjOi860/view). Mã tạo dữ liệu nằm trong repo mã nguồn của đề tài (nhánh `chore/on-dinh-2026-11-01`, commit ghi trong `FREEZE.json`): `artifacts/runs/expand/official_qa_pool_2026-11-01/`, `artifacts/runs/expand/synthetic_qa_2026-11-01/`, `src/labor_law_rag/evaluation/train_mining.py`.

- Lineage graph C1: `graph/manifest.json` khai 67 file đầu vào stage3; gói chỉ giữ 6 file (units, run, c1_derivation_receipt và ba file mapping version). Ba file mapping bắt buộc phải có vì binding của edge `HAS_VERSION` đối chiếu sha của chúng; thiếu thì cả 25.648 edge bị loại và C1 mất bước mở rộng identity sang version mà không báo lỗi (đã kiểm: 25.648/25.648 edge qua proof khi có đủ ba file). Runner thu hẹp `input_hashes` về file có mặt và dừng nếu thiếu một trong ba file này.
