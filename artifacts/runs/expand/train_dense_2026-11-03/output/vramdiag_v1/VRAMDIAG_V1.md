# Đo VRAM mmBERT (kernel `tlcn-mmbert-vramdiag` v1, 03/11/2026)

- Code commit `668cf0d`. Tesla T4. Kernel chạy 1.284 giây.
- Ô `c1_mmbert_dpr`, seed 11, ngân sách GradCache 8192.
- Trạng thái AdamW cấp sẵn như memprobe. Mỗi cách nạp model mới sau `torch._dynamo.reset()`.
- File gốc: `report.json`, `progress.jsonl`, `kaggle.log`.

## Kết quả: đỉnh VRAM pha encode lại có gradient (GB)

| # | `torch.compile` | Đánh giá dev trước | Batch nặng nhất | Batch trung vị | Batch nặng nhất (lần 2) | Giây/bước, trung vị |
|---|---|---|---|---|---|---|
| 1 | bật | không | 6,65 | 6,10 | 6,65 | 23,98 |
| 2 | bật | có | 6,61 | 6,07 | 6,61 | 26,19 |
| 3 | tắt | có | 6,66 | 6,16 | 6,67 | 26,93 |
| 4 | tắt | không | 6,71 | 6,20 | 6,71 | 26,68 |

Lượt train smoke 2 trên cùng batch nặng nhất (bước 116) đạt **13,05 GB**.

- Không cách nào trong 4 cách lên 13 GB. Vậy cả compile lẫn đánh giá dev trước đều **không** phải nguyên nhân.
- Tắt compile không làm chậm đáng kể. Bước trên batch nặng nhất (đo lại sau compile): bật 40,3–41,7 giây, tắt 42,5–42,7 giây.
- Bộ đếm dynamo không đổi ở cách 3 và 4, nên compile đã tắt thật.

## Nguyên nhân (kiểm ở máy local, sentence-transformers 5.7.0, transformers 4.57.6)

Lượt train còn một bước mà kernel đo không có: sau lần đánh giá dev ở bước 0, trainer gọi `save_best` → `model.save()`.

Chuỗi gọi trong sentence-transformers:
1. `SentenceTransformer.save` tạo model card (`base/model.py:703`).
2. Model gốc không có model card sentence-transformers, nên thư viện sinh card mới (`base/model.py:778-783`).
3. Lúc sinh card, thư viện chạy `model.encode(...)` trên 3 câu mẫu (`sentence_transformer/model_card.py:123`).
4. `encode` gọi `self.eval()` (`sentence_transformer/model.py:642`) và không trả model về chế độ train.

Từ bước 1 trở đi model ở chế độ eval. Trong transformers, gradient checkpointing chỉ chạy khi `self.training` là True, nên checkpointing bị tắt suốt lượt train.

Thử trên CPU bằng model nhỏ, đếm byte activation lưu cho backward:

| | ModernBERT | XLM-R |
|---|---|---|
| train, checkpointing bật | 80.960 | 88.064 |
| sau `model.save()` | **592.576** (`training=False`) | **536.192** (`training=False`) |
| train, không checkpointing | 592.576 | 666.752 |

**Vì sao BGE-M3 không bị:** repo `BAAI/bge-m3` có sẵn model card sentence-transformers. Thư viện dùng lại card đó, không gọi `encode`, nên model vẫn ở chế độ train. Bằng chứng: `best/README.md` của BGE-M3 không có kết quả `similarities`, còn của mmBERT có dòng `# tensor([[1.0000, 0.7606, ...`.

## Hệ quả với smoke 2 của mmBERT

- Bước 1–120 chạy ở chế độ eval, không có gradient checkpointing, nên VRAM lên 13 GB.
- Mọi tỉ lệ dropout của mmBERT đều bằng 0 (`attention_dropout`, `embedding_dropout`, `mlp_dropout`). Gradient checkpointing chỉ tính lại activation, không đổi gradient. Vì vậy phép tính train không đổi, loss và recall của smoke 2 vẫn dùng được.
- BGE-M3 có dropout 0,1. Nếu BGE-M3 cũng bị chuyển sang eval thì dropout sẽ mất, nhưng ở smoke 2 BGE-M3 không bị.
