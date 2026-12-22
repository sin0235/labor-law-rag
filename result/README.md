# Kết quả TLCN

Thư mục này tập trung bản báo cáo đối chiếu, bản sửa theo nhận xét, checkpoint và các kết quả đã chấm dùng trong báo cáo.

| Mở | Nội dung |
|---|---|
| [Báo cáo Word đối chiếu 02/12](bao_cao/report_tlcn_trimmed_a_2026-12-02.docx) | Bản local tương ứng với bản Word dùng làm mốc đối chiếu bảng. |
| [Bản sửa theo nhận xét](bao_cao/Toan_Sang_TLCN_sua_theo_nhan_xet.docx) | Bản chỉnh ngày 21/12, còn mục 4.6 dành cho phần Astra. |
| [Tài liệu corpus r9](../docs/reports/TLCN-bao-cao-thu-thap-va-xu-ly-corpus-v2-r9.md) · [Tài liệu dữ liệu QA](../docs/reports/TLCN-bao-cao-du-lieu-cau-hoi-QA-v2-r9.md) | Chi tiết provenance và các bước dựng dữ liệu. |
| [Checkpoint dùng trong báo cáo](checkpoint/README.md) | P1 bước 360 và C1-mmBERT bước 450, kèm nguồn và checksum. |
| [Lịch sử bản chính thức](CHANGELOG.md) | Ghi nguồn và người duyệt khi có bản nộp mới. |

## Nguồn thực nghiệm của báo cáo

Bản đối chiếu là `report_tlcn.docx` trên OneDrive, cập nhật ngày 02/12/2026 theo giờ Việt Nam. Bản cục bộ tương ứng nằm trong [báo cáo Word đối chiếu](bao_cao/report_tlcn_trimmed_a_2026-12-02.docx).

| Bảng trong báo cáo | Kết quả đã chấm trong `result/ket_qua/` |
| --- | --- |
| Q1, B0 và C1 trên `eval_full`, Bảng 4.1–4.3 | [results.json](ket_qua/rerank_2026-11-24/score_eval_full_2026-11-26/results.json). Truy hồi trước khi xếp hạng lại tra thêm [results.json](ket_qua/q1_2026-11-24/q1_exact/results.json) và receipt Q1. |
| Q2 trên `test_b`, P1 bước 360 và mmBERT bước 450, Bảng 4.8–4.11 và 4.17–4.22 | [results.json](ket_qua/q2_2026-11-24/with_mmbert/results.json) cho đơn kênh. [results.json](ket_qua/rerank_2026-11-24/score_test_b_2026-11-26/results.json) cho kết quả hợp nhất trước và sau xếp hạng lại. |
| Gold mở rộng, Bảng 4.23–4.24 | [results_ext_metrics_2026-11-28.json](ket_qua/rerank_2026-11-24/score_maxpool_2026-11-26/results_ext_metrics_2026-11-28.json). Đối chiếu gold gốc trong `results.json` cùng thư mục. [Phiếu 206 mục đã chấm](ket_qua/ra-nhan-thu-cong-206/) · [Notebook phân tích](../notebooks/analysis/r9/08-phan-tich-ra-nhan-thu-cong-r9.ipynb). |
| Lưới RRF, Bảng 4.25 và Hình 4.7 | [final_results_mega.json](ket_qua/rrf_large_grid_2026-12-01/final_results_mega.json), `plan_mega.json` và 30 [receipt từng shard](../artifacts/runs/expand/rrf_large_grid_2026-12-01/outputs_mega/). Bản gốc của plan, gói đầu vào và 240 tệp `.npz` nằm trong `runs-expand.tar.zst`. |
| ALQAC và VMTEB ngoài miền, Bảng 4.26 | [results.json](ket_qua/external_alqac_eval_2026-11-26_mmbert/results.json) và [results.json](ket_qua/external_vmteb_eval_2026-11-25/results.json). Gộp ALQAC theo số câu của sáu tập con để khớp 1.328 câu trong báo cáo. |

Đường dẫn output cũ trong `artifacts/runs/expand/` trỏ tới cùng tệp điểm và receipt trong `result/ket_qua/`. Gói Drive gốc giữ nguyên đường dẫn đã dùng ở thời điểm chạy.

Một bản clone cần thêm corpus r9, split, gold, ranking và điểm xếp hạng lại để chấm lại bằng mã trong [`scripts/official_v2/`](../scripts/official_v2/). Lấy corpus và split từ `official-v2-r9-va-dataset.tar.zst`, ranking từ `runs-expand.tar.zst`, pool và điểm từ `runs-rerank-va-vmteb.tar.zst`. Đường dẫn từng đầu vào theo lượt chấm nằm trong `TRACE.md` trong [gói bàn giao đã lưu trên Drive](https://drive.google.com/file/d/1gaTVvZaypE08jYYO1Q0tUhjIgYMH4Qmv/view). [Kho thực nghiệm trên Drive](https://drive.google.com/drive/folders/12S8R-VGLIJqqIQk3nI6eM9N5CUBPLHdx)

Ở Bảng 4.25, cận dưới CI 95% của chênh lệch R@10 cho mmBERT là `−0,003463…` trong JSON. Làm tròn ba chữ số thập phân cho `−0,003`. Bản Word ngày 02/12 ghi `−0,004`. Khoảng tin cậy vẫn chứa 0.

Xem [quy trình dữ liệu, train và eval](../notebooks/) và [hướng dẫn vận hành web Lexi](../notebooks/serving/). [Kho thử nghiệm cũ và bản nháp](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)

Nếu cần dựng lại báo cáo Word từ Markdown, mã xuất Word và hình gốc, tải [gói nguồn dựng báo cáo](https://drive.google.com/file/d/1VeSekxJNaukSJhI58VmowQSq3iDsyOx0/view). Gói giữ nguyên cây `docs/drafts/` và đường dẫn nguồn liên quan.
