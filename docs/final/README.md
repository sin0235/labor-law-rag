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
