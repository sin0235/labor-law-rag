# Cấu hình TLCN

## R9 dùng cho báo cáo

| Việc cần làm | Cấu hình và bằng chứng |
| --- | --- |
| Train P1 cho Q2 | [P1 r9ab](training/dense/p1_bge_m3_v2_r9ab_10ep.yaml) và [checkpoint bước 360](../result/checkpoint/README.md). |
| Train C1-mmBERT cho Q2 | [C1-mmBERT r9ab](training/dense/c1_mmbert_v2_r9ab_10ep.yaml) và [checkpoint bước 450](../result/checkpoint/README.md). |
| Chấm Q1/Q2 | [Quy trình đánh giá r9](../docs/EVAL_PROTOCOL.md) và [receipt, điểm đã dùng trong bảng](../result/README.md#nguồn-thực-nghiệm-của-báo-cáo). |
| Chạy Lexi với r9 | [Cấu hình backend Lexi](../artifacts/runs/expand/web_demo_2026-12-14/drive_release/lexi_backend_config.json) và [hướng dẫn chạy](../notebooks/serving/). |

Các YAML train có thể kế thừa [base.yaml](training/dense/base.yaml). Dùng đường dẫn cấu hình và checkpoint ghi trong receipt để dựng lại một lượt cụ thể. Các biến thể r9 khác được giữ cho đối chiếu lịch huấn luyện và thành phần tập train.

## Cấu hình dùng trong mã và lịch sử kiểm thử

- `acquisition/`, `reconciliation/` và `temporal/` lưu quyết định nguồn, cách nối định danh và các quy tắc đóng khoảng hiệu lực.
- [retrieval/c1_full.json](retrieval/c1_full.json) là đầu vào của trình đóng gói QA theo snapshot runtime. Web r9 dùng cấu hình backend riêng ở bảng trên.
- Các panel 143 câu trong `evaluation/` thuộc lượt đánh giá cũ. Test và protocol vẫn đọc một số cấu hình cohort nguồn ở thư mục này.
- Các YAML qsplit/ANCE còn lại dùng trong test so sánh công thức train giữa các biến thể. Giữ đường dẫn gốc để test và receipt còn mở được.

Sáu cấu hình discovery/cohort/đánh giá cũ đã được đưa vào [gói cấu hình lịch sử trên Drive](https://drive.google.com/file/d/1k9JWqFO8AegVW_hHV5YpSuSFcmQMJpW8/view). [Manifest](https://drive.google.com/file/d/105QlobpgvZQEHODWQb2QoUjz3XA5_d83/view) ghi từng đường dẫn và SHA-256 để phục hồi đúng bản. Gói cũng chứa bản sao hai lịch Luna thử nghiệm; các bản local của hai cấu hình này tiếp tục phục vụ test đối chiếu lịch và learning rate.
