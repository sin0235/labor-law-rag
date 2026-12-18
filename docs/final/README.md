# Tài liệu chính thức TLCN/NCKH

Chỉ để bản đã được Trần Phúc Toàn duyệt. Bản nháp, tài liệu do AI sinh chưa duyệt ở `docs/{drafts,reports,architecture,plans,ai}/` (vùng ignore, xem `.gitignore`); không chép bản nháp vào đây.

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

Bản đối chiếu là `report_tlcn.docx` trên OneDrive, cập nhật ngày 02/12/2026 theo giờ Việt Nam. Bản cục bộ `docs/drafts/build/report_tlcn_trimmed_a_2026-12-02.docx` có cùng nội dung byte. Giữ bản Word trong kho tài liệu và phần dữ liệu thực nghiệm trong kho riêng của TLCN.

| Mục trong Chương 4 | Nguồn đối chiếu |
| --- | --- |
| Q1, B0 và C1 trên `eval_full` | `artifacts/runs/expand/q1_2026-11-24/q1_exact/results.json` và `receipt.json` của lượt Q1. |
| Q2, P1 bước 360 và mmBERT bước 450 trên `test_b` | `artifacts/runs/expand/q2_2026-11-24/with_mmbert/results.json` và `receipt.json` của lượt Q2. |
| Xếp hạng lại và bộ gold mở rộng | `artifacts/runs/expand/rerank_2026-11-24/` và các mục tương ứng trong `gold_ext_2026-11-25/`, `gold_ext_2026-11-26_fill/`. |
| Siêu lưới RRF, Bảng 4.25 và Hình 4.7 | `artifacts/runs/expand/rrf_large_grid_2026-12-01/final_results_mega.json` và 30 receipt shard trong `outputs_mega/`. `plan_mega.json` chưa có trong checkout đang kiểm. |
| ALQAC và VMTEB ngoài miền | Các lượt `external_alqac_eval_*` và `external_vmteb_eval_2026-11-25` dưới `artifacts/runs/expand/`. Tra đúng phần tập và biến thể trong artifact của Bảng 4.26. |

Mã xử lý và chấm hiện hành ở [`scripts/official_v2/`](../../scripts/official_v2/). Corpus, split, gold và lineage của các lượt r9 tra theo kho đã lưu cùng `docs/reports/ban-giao-sang-2026-12-12/TRACE.md` trên đĩa TLCN. [Kho gói chính thức và trace](https://drive.google.com/drive/folders/12S8R-VGLIJqqIQk3nI6eM9N5CUBPLHdx)

Các notebook và kernel panel cũ nằm trong kho lịch sử với đường dẫn gốc. Demo chính của báo cáo phụ thuộc vào [gói và điểm vào Lexi](../../web/lexi/). [Kho thử nghiệm cũ và bản nháp](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)
