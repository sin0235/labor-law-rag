# Tài liệu chính thức TLCN/NCKH

Thư mục này dành cho tài liệu đã được Trần Phúc Toàn duyệt. Bản nháp và tài liệu chờ duyệt nằm trong `docs/{drafts,reports,architecture,plans,ai}/`.

| Thư mục | Nội dung | Định dạng |
|---|---|---|
| `bao_cao/` | Báo cáo TLCN, báo cáo NCKH, báo cáo gửi giảng viên hướng dẫn | `.docx`, `.pdf` |
| `de_cuong/` | Đề cương và bản chỉnh sửa theo mẫu của Khoa | `.docx`, `.pdf` |
| `slide/` | Slide bảo vệ, slide báo cáo tiến độ | `.pptx`, `.pdf` |
| `hinh_bang/` | Hình và bảng bản cuối dùng trong tài liệu (vector `.pdf`/`.svg`, kèm dữ liệu nguồn `.csv`) | `.pdf`, `.svg`, `.png`, `.csv` |
| `ke_hoach/` | Kế hoạch, bảng phân công, tiến độ | `.xlsx`, `.pdf` |

Quy ước
- Tên file: `<loai>_<noi_dung>_<YYYY-MM-DD>_v<N>.<ext>`, ví dụ `bao_cao_TLCN_2026-11-20_v1.docx`. Bản mới là file mới, không ghi đè bản đã nộp.
- Mỗi tài liệu có bản nguồn (`.md` hoặc script dựng) ở `docs/drafts/` hoặc `docs/proposal/`; ghi đường dẫn nguồn và commit trong dòng đầu của `CHANGELOG.md` cùng thư mục.
- Số liệu thực nghiệm dẫn đúng artifact/manifest/receipt theo AGENTS.md; trích dẫn IEEE đã đối soát, điểm chưa xác minh ghi `CHƯA XÁC MINH`.
- Không đặt dữ liệu thật, credential, kết quả chạy lớn hay model ở đây.

## Nguồn thực nghiệm của báo cáo

Bản đối chiếu là `report_tlcn.docx` trên OneDrive, cập nhật ngày 02/12/2026 theo giờ Việt Nam. Bản cục bộ tương ứng là `docs/drafts/build/report_tlcn_trimmed_a_2026-12-02.docx`.

| Bảng trong báo cáo | Kết quả đã chấm, dưới `artifacts/runs/expand/` |
| --- | --- |
| Q1, B0 và C1 trên `eval_full`, Bảng 4.1–4.3 | `rerank_2026-11-24/score_eval_full_2026-11-26/results.json`. Truy hồi trước khi xếp hạng lại tra thêm `q1_2026-11-24/q1_exact/results.json` và receipt Q1. |
| Q2 trên `test_b`, P1 bước 360 và mmBERT bước 450, Bảng 4.8–4.11 và 4.17–4.22 | `q2_2026-11-24/with_mmbert/results.json` cho đơn kênh. `rerank_2026-11-24/score_test_b_2026-11-26/results.json` cho kết quả hợp nhất trước và sau xếp hạng lại. |
| Gold mở rộng, Bảng 4.23–4.24 | `rerank_2026-11-24/score_maxpool_2026-11-26/results_ext_metrics_2026-11-28.json`. Đối chiếu gold gốc trong `results.json` cùng thư mục. |
| Lưới RRF, Bảng 4.25 và Hình 4.7 | `rrf_large_grid_2026-12-01/final_results_mega.json`, `plan_mega.json` và 30 receipt trong `outputs_mega/`. Bản gốc của plan, gói đầu vào và 240 tệp `.npz` nằm trong `runs-expand.tar.zst`. |
| ALQAC và VMTEB ngoài miền, Bảng 4.26 | `external_alqac_eval_2026-11-26_mmbert/results.json` và `external_vmteb_eval_2026-11-25/results.json`. Gộp ALQAC theo số câu của sáu tập con để khớp 1.328 câu trong báo cáo. |

Một bản clone cần thêm corpus r9, split, gold, ranking và điểm xếp hạng lại để chấm lại bằng mã trong [`scripts/official_v2/`](../../scripts/official_v2/). Lấy corpus và split từ `official-v2-r9-va-dataset.tar.zst`, ranking từ `runs-expand.tar.zst`, pool và điểm từ `runs-rerank-va-vmteb.tar.zst`. Đường dẫn từng đầu vào theo lượt chấm nằm trong `docs/reports/ban-giao-sang-2026-12-12/TRACE.md` trên đĩa TLCN. [Kho thực nghiệm trên Drive](https://drive.google.com/drive/folders/12S8R-VGLIJqqIQk3nI6eM9N5CUBPLHdx)

Ở Bảng 4.25, cận dưới CI 95% của chênh lệch R@10 cho mmBERT là `−0,003463…` trong JSON. Làm tròn ba chữ số thập phân cho `−0,003`. Bản Word ngày 02/12 ghi `−0,004`. Khoảng tin cậy vẫn chứa 0.

Xem [quy trình dữ liệu, train và eval](../../notebooks/) và [điểm vào demo Lexi](../../web/lexi/). [Kho thử nghiệm cũ và bản nháp](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)
