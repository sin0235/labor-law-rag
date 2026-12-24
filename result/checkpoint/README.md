# Checkpoint dùng trong báo cáo

| Cấu hình | Trọng số local | Nguồn tải |
|---|---|---|
| P1, BGE-M3 fine-tune, bước 360 | [p1-step360](p1-step360/) | [Gói GPU Lexi](https://drive.google.com/file/d/1Vj9QhR0kG09E83uRxnrEIzFM8-DeFYyG/view), thành viên `p1_checkpoint/`. |
| C1-mmBERT fine-tune, bước 450 | [mmbert-step450](mmbert-step450/) | [Output Kaggle của phiên resume](https://www.kaggle.com/code/minh0810/tlcn-c1-mmbert-v2-r9ab-10ep-s11-lr8e-05-t0p05-r2/output), thư mục `run/best/`. |

Hai file `model.safetensors` có SHA-256 khớp với định danh checkpoint trong [mã đóng gói đánh giá ngoài](../../scripts/official_v2/external/kaggle_cpu_shards.py) và [manifest checkpoint](manifest.json). Các thư mục chỉ chứa checkpoint dùng để truy hồi, kèm tokenizer và cấu hình. Dense index, optimizer state và log train nằm ở kho artifact tương ứng.
