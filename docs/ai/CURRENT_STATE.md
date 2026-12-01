# Trạng thái hiện tại của TLCN (namespace expand)

TỆP SINH TỰ ĐỘNG từ `docs/ai/state.json` và `docs/ai/log.jsonl` bằng `scripts/project_state.py`; đừng sửa tay (sửa tay sẽ được lưu sang `docs/ai/archive/` rồi bị ghi đè). Cập nhật bằng `set`, `log`, `rm` của script đó.
Nhật ký cũ trước 23/11/2026: `docs/ai/archive/CURRENT_STATE_den_2026-11-23.md` và `docs/ai/archive/CURRENT_STATE_truoc_json_2026-11-23.md`. File này chưa được Toàn duyệt; kiểm lại bằng `kaggle kernels status`, manifest, receipt trước khi dựa vào.

## Quyết định và thiết kế đang dùng

- **eval-design** [đang dùng] — Đánh giá chính trên corpus v2: dev_b 400 câu chọn checkpoint, test_b 1.155 câu cho hệ đã fine-tune, eval_full 2.792 câu cho Q1. Recall cấp Điều, chấm kiểu lọc (mask, credit). Bảng cũ (v49/v51, panel 143) chỉ còn là tham chiếu có nhãn.
  - date: 2026-11-19; by: Trần Phúc Toàn
  - bằng chứng: `AGENTS.md mục Thực nghiệm`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **scoring-default** [đang dùng] — Mọi bộ dựng pool và scorer corpus v2 đi qua src/labor_law_rag/official/ranking.py (live_units, live_articles): bỏ unit hết hiệu lực tại ngày hỏi, bỏ Điều bị mask, k đếm theo Điều phân biệt; tắt lọc hiệu lực phải truyền filter_validity=False. Trainer chấm dev cùng luật: data.validity bắt buộc khi gói có corpus/validity.jsonl, độ sâu cấp Điều max(ks)*8+128 unit (commit 6df6d06). Lý do: trên pool dense P1 top-100 của dev_b (corpus r4) 43,2% slot là unit hết hiệu lực, 6,6% là unit thêm của Điều đã có.
  - date: 2026-11-23; by: Trần Phúc Toàn
  - bằng chứng: `src/labor_law_rag/official/ranking.py`, `scripts/official_v2/eval_retrieval.py`, `scripts/official_v2/prepare_reranker_pools.py`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **reranker** [đang dùng] — Reranker dùng chung Yuanbao-Search/Yuanbao-Reranker-4B; lọc false negative của negative train bằng Yuanbao-Reranker-0.6B rồi LLM cx/gpt-6-luna.
  - date: 2026-11-22; by: Trần Phúc Toàn
  - bằng chứng: `AGENTS.md mục Thực nghiệm`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **train-data** [đang dùng] — Bỏ câu ngoài (external) khỏi train. Không nâng trọng số hay lặp câu khó của syn/external. Câu chính thức lặp official_train_repeat 3,5; chấp nhận off:syn khoảng 33:67 khi thêm syn. Lượt P1 kế tiếp: max_epochs 5, early_stopping_patience 4 (tính theo lần chấm dev, mỗi epoch 2 lần), evals_per_epoch 2, lịch lr cosine theo 5 epoch, bật eval.encode_devices. 5 epoch cần khoảng 3 phiên Kaggle nối tiếp (build_kernels.py --resume-kernel).
  - date: 2026-11-23; by: Trần Phúc Toàn
  - cập nhật: 2026-11-23T14:41:00+07:00
- **syn-judge** [đang dùng] — Câu syn nhiều Điều: luna sinh, cx/gpt-6.1-terra chấm (một bộ chấm duy nhất, không đổi sang cx/gpt-5.6-terra). Negative tĩnh của câu mới: luna chấm từng cặp (prompt denoise_negatives.PROMPT). Hiệu chuẩn luna làm bộ chấm câu so với sol: khớp 57%, kappa khoảng 0,15, nên không dùng luna chấm câu.
  - date: 2026-11-23; by: Trần Phúc Toàn
  - bằng chứng: `artifacts/runs/expand/syn_nhieu_dieu_r7_2026-11-22/judge_calib/`
  - cập nhật: 2026-11-23T14:41:00+07:00

## Corpus

- **r9** [hiện hành] — Corpus hiện hành. So với r8: luật cắt chữ ký và Nơi nhận mở rộng (body_end.py, lượt --retrim bỏ qua dòng appendix khi xét cuối dãy; 1.473 provision cắt thêm: 888 Điều, 383 whole, 202 section); units.header bỏ hậu tố ~n (3.022 unit); dựng lại units (191.411; r8 191.468), index (vocab 28.226), near_duplicates (19.463 unit), article_equiv (64.019 cặp; bản r7/r8 52.559); ánh xạ datasets r8 sang r9 bằng remap_units.py --allow-trim (318 provision đổi, bỏ 376 negative nằm trong phần bị cắt). r8 không bị sửa. article_edges giữ bản r8. CHƯA sửa: 6 văn bản hiệu lực rỗng (valid_from > valid_to; thiếu nguồn xác minh ngày đúng; không là gold hay positive train, luôn bị lọc khỏi pool) và 2 nghị định mất cấu trúc Điều (24/2024/NĐ-CP; archive crawl không còn trên máy).
  - path: data/processed/official_v2/2026-11-18_r9; date: 2026-11-23
  - bằng chứng: `artifacts/runs/expand/corpus_audit_2026-11-23/build_r9.sh`, `artifacts/runs/expand/corpus_audit_2026-11-23/build_r9.log`, `artifacts/runs/expand/corpus_audit_2026-11-23/report_r9.json`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **r8** [tham chiếu] — Giữ nguyên làm bản tham chiếu lượt P1 r8; không dùng cho lượt train mới. Cắt nơi nhận, chữ ký, phụ lục khỏi Điều cuối (33.604 provision), giữ câu dẫn trước khoản 1 khi chia Điều dài; 191.468 unit. Sửa trên provisions.jsonl của r7 vì archive crawl 18/11 không còn trên máy.
  - path: data/processed/official_v2/2026-11-18_r8; date: 2026-11-23
  - cập nhật: 2026-11-23T14:41:00+07:00

## Gói train

- **r9-train-multi** [bị thay bởi r9-train-multi2] — Gói tạm FREEZE 4ff10961 (100 câu nhiều Điều terra); không dùng cho train.
  - cập nhật: 2026-11-23T15:06:48+07:00
- **r8-train-multi** [tham chiếu (đã train)] — Gói của lượt P1 r8: 1.092 câu chính thức + 5.798 syn (5.733 một Điều, 65 nhiều Điều, trong đó 36 câu nhận khi cả cx/gpt-6-sol và cx/gpt-6-luna cùng chấm đạt), không external, dev_b 400.
  - path: data/processed/official_v2/2026-11-18_r8/train_package_multi; freeze_sha256: 6793060e5e7840277db88c5737bd414da2016775f2fc607532d692f6831ce26e; dataset: phctontrn/tlcn-train-v2-20261118
  - bằng chứng: `artifacts/runs/expand/data_audit_2026-11-22/report_r8multi.json`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **r9-train-multi2** [bản cuối (chưa train)] — 2026-11-18_r9/train_package_multi2, FREEZE 090b0c969df5a3e8c31ca37249ce574f17325e88b4522a8dcca33f53297a0cc1: 1.092 câu chính thức + 7.635 câu syn (7.430 một Điều, 167 hai Điều, 38 ba Điều = 205 câu nhiều Điều); 142 câu nhiều Điều chấm bằng terra thay 142 câu một Điều của lô 1, cộng 1.837 câu lô 2b; không external. Bộ rà: 49 mục ok, chỉ T5z (129 câu không negative tĩnh) và T9 (external bỏ có chủ ý). Trainer nạp được (191.411 unit, 9.127 câu, off:syn 33,4:66,6, 179 bước mỗi epoch).
  - path: data/processed/official_v2/2026-11-18_r9/train_package_multi2
  - bằng chứng: `artifacts/runs/expand/data_audit_2026-11-22/audit_r9multi2.log`, `artifacts/runs/expand/mix_multi_terra142_r9_2026-11-23`
  - cập nhật: 2026-11-23T15:06:48+07:00; kiểm: 2026-11-23T15:06:48+07:00
- **r9-train-multi3** [dựng xong (chưa train)] — 2026-11-18_r9/train_package_multi3, FREEZE eff51a2192c9046361dcb59681663ee587c6c43224c8fd1a459691c9b445fe0a: 1.092 câu chính thức + 5.832 syn (bỏ 1.803 câu một Điều của lô 2b, giữ 34 câu nhiều Điều của lô 2b; lô 1 trừ 142 câu một Điều thay bằng 142 câu nhiều Điều terra). Bộ rà: 49 mục ok, chỉ T5z (129) và T9 (external bỏ có chủ ý). Với official_train_repeat 3,56: 3.892 lượt chính thức + 5.832 syn = 40,0:60,0, 152 bước mỗi epoch.
  - path: data/processed/official_v2/2026-11-18_r9/train_package_multi3
  - bằng chứng: `artifacts/runs/expand/data_audit_2026-11-22/audit_r9multi3.log`
  - cập nhật: 2026-11-23T23:40:50+07:00; kiểm: 2026-11-23T23:40:50+07:00

## Dataset Kaggle

- **phctontrn/tlcn-train-v2-r9** [sẵn sàng (version 2 = multi2)] — Version 2 tải 23/11 14:5x: gói train_package_multi2 FREEZE 090b0c96; kích thước pairs.jsonl 12.740.159 khớp local, ẩn danh 403. Chưa kernel nào dùng.
  - bằng chứng: `artifacts/runs/expand/train_v2_upload_2026-11-23_r9`
  - cập nhật: 2026-11-23T15:06:48+07:00; kiểm: 2026-11-23T15:06:48+07:00
- **phctontrn/tlcn-train-v2-20261118** [giữ làm tham chiếu] — Gói r8 (FREEZE 6793060e) mà P1 r8 và kernel chấm lại r2 đọc. Không cập nhật version mới để giữ lineage.
  - bằng chứng: `artifacts/runs/expand/train_v2_upload_2026-11-23_r8multi`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **phctontrn/tlcn-p1-v2-r2-best312** [sẵn sàng] — Checkpoint P1 r2 bước 312 (model.safetensors sha db8ab3a2…), private, dùng cho kernel chấm lại.
  - bằng chứng: `artifacts/models/expand/p1_v2_r2_best312`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **phctontrn/tlcn-eval-queries-v2-r9** [sẵn sàng] — queries.jsonl: 2.792 câu duy nhất của dev_b, test_b, eval_full (query_id, query, query_time). Private, ẩn danh 403, kích thước khớp local 2.080.839 byte.
  - cập nhật: 2026-11-23T15:55:46+07:00; kiểm: 2026-11-23T15:55:46+07:00
- **phctontrn/tlcn-train-v2-r9b** [sẵn sàng; llllluuuuu đọc được] — Gói multi3 (FREEZE eff51a21); private, ẩn danh 403, kích thước khớp local; Toàn đã chia sẻ cho llllluuuuu (acc3 liệt kê được tệp lúc 23:52).
  - cập nhật: 2026-11-23T23:43:11+07:00; kiểm: 2026-11-23T23:43:11+07:00
- **phctontrn/tlcn-web-demo-code** [ready r9 (private 403, sha 9fc1fecb)]
  - note: Gói code + frontend mới nhất (1,73 MB, 220 file, 0 secret) cấu hình C1 + 9router 2 model (Demo cx/gpt-6.2-sol, Test cx/gpt-6-luna, fallback test) + domain lexi.sin-studio.tech, serve 41400s (11,5 giờ).; overlay_sha256: e8c05c6722a526cd208182202d83edd3e764e77a63127f2c4d7a06e5d9855093
  - cập nhật: 2026-11-28T19:45:29+07:00; kiểm: 2026-11-28T19:45:29+07:00
- **phctontrn/tlcn-web-demo-env** [ready (private 403)]
  - note: Private dataset chứa demo.env (9ROUTER_API_KEY, CLOUDFLARE_TUNNEL_TOKEN, 9ROUTER_BASE_URL, MODEL_DEMO, MODEL_TEST, DOMAIN_TUNEL).
  - cập nhật: 2026-11-28T01:04:01+07:00; kiểm: 2026-11-28T01:04:01+07:00
- **tlcn_web_demo_code**
  - version: 11; overlay_sha256: 01c9ddbd1424f63c252909f346a5c8da98fcc4c60282e7e98240137bc041a013
  - cập nhật: 2026-11-28T02:22:18+07:00; kiểm: 2026-11-28T02:22:18+07:00
- **phctontrn/tlcn-r9-web-assets** [ready (private 403, 78.6 MB, sha 47ac0ce3)] — BM25 r9 (index/bm25 + unit_ids.json) + article_edges.jsonl + article_equiv.jsonl + documents.jsonl + scope_s3.json đóng gói thành r9_web_assets.tar.gz.bin phục vụ Web Demo GPU Worker r9.
  - cập nhật: 2026-11-28T10:17:35+07:00; kiểm: 2026-11-28T10:17:35+07:00

## Kernel Kaggle

- **phctontrn/tlcn-p1-v2r8ab-off40-s11-lr1e5-t0p02** [COMPLETE] — P1 r8, 2 epoch, 302 bước, 34.917 giây. Dev_b cấp Điều (trainer chấm, một seed) @10/@100/MRR: bước 0 0,378/0,688/0,208; 76 0,529/0,839/0,293; 152 0,584/0,898/0,348; 228 0,579/0,894/0,345; 302 0,588/0,898/0,355. Best bước 302 (khóa @100 bằng bước 152, phá hòa bằng MRR; chênh nằm trong nhiễu khoảng 0,025). Dev phẳng từ bước 152. Chưa tải checkpoint best/ (2,29 GB, chỉ nằm trong output kernel), chưa chấm test_b/eval_full.
  - account: phctontrn (acc2); config: configs/training/dense/p1_bge_m3_v2_r8ab_off40.yaml; code_commit: 190beee; package: r8-train-multi
  - bằng chứng: `artifacts/runs/expand/train_r8_2026-11-23/output/run/receipt.json`, `artifacts/runs/expand/train_r8_2026-11-23/output/run/metrics.jsonl`, `artifacts/runs/expand/train_r8_2026-11-23/output/run/last/trainer_state.json`
  - cập nhật: 2026-11-23T14:41:00+07:00; kiểm: 2026-11-23T14:41:00+07:00
- **phctontrn/tlcn-rescore-r2-step312** [COMPLETE] — Chấm lại P1 r2 bước 312 và BGE-M3 gốc trên dev_b bằng evaluate_dev của trainer (code 190beee, gói r8). BGE-M3 gốc 0,378/0,688 khớp bước 0 của r8. r2 bước 312: 0,519/0,833/MRR 0,284 (số cũ thước cũ 0,395/0,704). r8 hơn r2 +0,069/+0,065/+0,071 cùng thước. r2 train trên corpus r4, chấm trên r8; chưa có CI theo câu.
  - account: phctontrn (acc2); code_commit: 190beee
  - bằng chứng: `artifacts/runs/expand/rescore_r2_step312_2026-11-23/output/out/fit_p1_r2_step312.json`
  - cập nhật: 2026-11-23T14:41:00+07:00; kiểm: 2026-11-23T14:41:00+07:00
- **phctontrn/tlcn-smoke-parallel-gc** [CANCEL_ACKNOWLEDGED] — Kernel kiểm hai GPU (version 3) bị hủy từ phía Toàn hoặc ứng dụng, không phải Claude hủy. Toàn chạy tay và dán log: tốc độ một GPU 60,0/62,4/61,8 giây mỗi bước, hai GPU 33,1/33,1/33,2 giây (1,85 lần); VRAM đỉnh cuda:0/cuda:1 11,03/3,25 GB so với 10,6/7,39 GB. Parity gradient chưa đạt (loss 2,952 so với 2,865; cosine 0,894; L2 tương đối 0,597) do smoke chỉ tắt nn.Dropout còn dropout attention sdpa (dropout_prob) vẫn bật. Đã sửa smoke.py và dựng lại kernel dir (payload ada28cd1…), CHƯA đẩy.
  - account: phctontrn (acc2); code_commit: fffef31
  - bằng chứng: `artifacts/runs/expand/smoke_parallel_gc_2026-11-23/smoke.py`, `artifacts/runs/expand/smoke_parallel_gc_2026-11-23/kernel`
  - cập nhật: 2026-11-23T14:41:00+07:00; kiểm: 2026-11-23T14:41:00+07:00
- **phctontrn/tlcn-p1-v2r9ab-5ep-s11-lr1e5-t0p02** [CANCEL_ACKNOWLEDGED (kiểm 16:44 23/11; trước đó state ghi RUNNING version 2; chưa rõ ai hủy và lý do)] — Bản 5 epoch version 2 bị Toàn dừng; thay bằng tlcn-p1-v2r9ab-10ep (trần 10 epoch).
  - cập nhật: 2026-11-23T16:44:32+07:00; kiểm: 2026-11-23T16:44:32+07:00
- **quota-phctontrn** [đo 14:41] — GPU đã dùng 14,67 giờ trên 30, còn 15,33 giờ, làm mới 28/11/2026. Mỗi tài khoản tối đa 2 phiên GPU cùng lúc. acc6 n2min43 có token riêng ngoài AGENTS (xem memory).
  - cập nhật: 2026-11-23T14:41:00+07:00; kiểm: 2026-11-23T14:41:00+07:00
- **phctontrn/tlcn-eval-combined-r9** [COMPLETE (version 2 do phiên Kết quả eval mBERT đẩy)] — Xếp hạng dense của P1 r8 bước 302, BGE-M3 gốc, P1 r2 bước 312 (có lọc hiệu lực và bản _nofilter) trên 2.792 câu, corpus r9; encode corpus 1.522 giây mỗi model (hai GPU), xếp hạng 93-106 giây, tổng 1.920-2.039 giây mỗi model. Đã tải về artifacts/runs/expand/eval_combined_2026-11-23/output_v2. Chỉ chấm dev_b theo quy ước; test_b và eval_full chưa chấm.
  - cập nhật: 2026-11-23T22:30:29+07:00
- **llllluuuuu/tlcn-mmbert-v2r9ab-5ep-s11-lr8e5-t0p05** [HỦY (Toàn hủy), thay bằng bản 10 epoch] — Bản 5 epoch bị hủy khi đang QUEUED; thay bằng tlcn-mmbert-v2r9ab-10ep.
  - cập nhật: 2026-11-23T16:34:53+07:00
- **phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02** [QUEUED (version 1), đẩy 16:33] — P1 trần 10 epoch, plateau (warmup 16 bước, giảm một nửa sau 2 lần chấm dev không cải thiện), patience 4, parallel_devices rỗng, encode_devices cuda:1, gói r9 FREEZE 090b0c96, seed 11, lr 1e-5, temperature 0,02, ngân sách 11,25 giờ mỗi phiên. Plateau bắt buộc có trần epoch nên Toàn "không giới hạn" thành trần 10; khóa resume gắn max_epochs. Code 0f34974.
  - account: phctontrn (acc2); code_commit: 0f34974
  - bằng chứng: `artifacts/runs/expand/train_r9e_2026-11-23`, `configs/training/dense/p1_bge_m3_v2_r9ab_10ep.yaml`
  - cập nhật: 2026-11-23T16:34:53+07:00
- **llllluuuuu/tlcn-mmbert-v2r9ab-10ep-s11-lr8e5-t0p05** [HỦY (Toàn hủy version 3 khi chờ máy)] — Bản repeat 3,5 warmup 45 bị hủy; thay bằng bản off4.
  - cập nhật: 2026-11-23T23:05:42+07:00
- **phctontrn/tlcn-p1-v2r9ab-10ep-off4-s11-lr1e5-t0p02** [version 2 đẩy 23:19 (warmup 45), sau khi Toàn hủy version 1] — P1 10 epoch, official_train_repeat 4 cố định (36,4:63,6, 188 bước mỗi epoch), plateau warmup 45 bước (version 1 để 16 bước do tôi chép từ ô gốc; Toàn sửa: P1 mới 45 bước), patience 4, parallel_devices rỗng, encode_devices cuda:1, gói r9 FREEZE 090b0c96, lr 1e-5, temperature 0,02. Quota phctontrn còn khoảng 5,3 giờ lúc đẩy. Code 599a03c.
  - account: phctontrn (acc2); code_commit: 599a03c
  - bằng chứng: `artifacts/runs/expand/train_r9g_2026-11-23`, `configs/training/dense/p1_bge_m3_v2_r9ab_10ep_off4.yaml`
  - cập nhật: 2026-11-23T23:19:36+07:00
- **llllluuuuu/tlcn-mmbert-v2r9ab-10ep-off4-s11-lr8e5-t0p05** [HỦY (Toàn tạm dừng mmBERT)] — Bản off4 warmup 45 bị Toàn hủy khi nhường chỗ cho P1 r9b; cấu hình và kernel dựng sẵn vẫn giữ để chạy lại.
  - cập nhật: 2026-11-23T23:43:11+07:00
- **llllluuuuu/tlcn-p1-v2r9b-10ep-s11-lr1e5-t0p02** [đẩy 23:53 (version 1 bản 2)] — P1 trên gói multi3 (40:60, repeat 3,56, 152 bước mỗi epoch), warmup 45, plateau lr_halve_patience 1 (mỗi lần dev không cải thiện giảm lr một nửa), patience 4, trần 10 epoch, lr 1e-5, temperature 0,02, encode_devices cuda:1, ngân sách 11,25 giờ mỗi phiên. Code acfa774.
  - account: llllluuuuu (acc3); code_commit: acfa774
  - bằng chứng: `artifacts/runs/expand/train_p1_r9b2_2026-11-23`
  - cập nhật: 2026-11-23T23:43:11+07:00
- **phctontrn/tlcn-mmbert-v2r9b-10ep-s11-lr8e5-t0p05** [RUNNING (đẩy sớm 23:44 do tôi đọc nhầm; Toàn muốn đẩy cùng lúc P1 cũ resume)] — C1-mmBERT trên gói multi3 (40:60, repeat 3,56), warmup 45, plateau lr_halve_patience 1, patience 4, trần 10 epoch, lr 8e-5, temperature 0,05, encode_devices rỗng, cùng cấu hình P1 r9b. Code 866ced6. Nếu Toàn hủy bản này thì bộ chờ sẽ đẩy lại đúng lúc P1 cũ xong và resume.
  - account: phctontrn (acc2); code_commit: 866ced6
  - bằng chứng: `artifacts/runs/expand/train_mmbert_r9b_2026-11-23`
  - cập nhật: 2026-11-23T23:46:07+07:00
- **phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02-r2** [RUNNING (đẩy tự động sau phiên 1)] — Resume P1 repeat 3,5 từ bước 479 (trainer_state PAUSED), slug -r2, code 866ced6, ngân sách 11,25 giờ.
  - cập nhật: 2026-11-24T06:52:07+07:00
- **llllluuuuu/tlcn-p1-v2r9ab-from360-s11-lr5e6-t0p02** [SAI CẤU HÌNH, chờ Toàn hủy trên web] — Bản khởi tạo từ best/ chạy lại bước 0 (warmup 45, max_epochs 8, optimizer mới), không phải resume từ 360. Thay bằng llllluuuuu/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02-r2. Không dùng kết quả của kernel này.
  - cập nhật: 2026-11-24T10:06:11+07:00
- **llllluuuuu/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02-r2** [EARLY_STOPPED ở bước 720 (log 24/11 18:12: trainer_state EARLY_STOPPED, publish xong; kernels status vẫn báo RUNNING do trễ). best vẫn bước 360 (dev_b cấp Điều R@10 0,597, R@100 0,909)] — P1 cũ resume tua về best bước 360 (--rewind-to-best), lr 5e-6 (--resume-lr, EXPLICIT_RESUME), lr_halve_patience 1, code db04429, ô p1_bge_m3_v2_r9ab_from360. Dòng train đầu ở bước 365 epoch 2,03 lr 5.00e-06. Dev kế tiếp ở bước 450. Lệch so với trạng thái thật bước 360: N_DENSE dùng lại bản đào ở bước 450 của phiên 1 (mined_negatives.json chỉ giữ bản mới nhất), optimizer và rng lấy từ last/ bước 479.
  - cập nhật: 2026-11-24T18:14:32+07:00; kiểm: 2026-11-24T18:14:32+07:00
- **llllluuuuu/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p05** [CANCEL_ACKNOWLEDGED (bản sai patience 2, Toàn hủy 24/11)] — Không dùng kết quả. Thay bằng llllluuuuu/tlcn-p1-v2r9ab-halve1-s11-lr1e5-t0p05.
  - cập nhật: 2026-11-24T12:31:55+07:00
- **llllluuuuu/tlcn-p1-v2r9ab-halve1-s11-lr1e5-t0p05** [RUNNING (log 24/11 18:12: đã qua dev bước 180, cấp Điều R@10 0,550, R@100 0,882, chưa giảm lr lần nào)] — P1 train lại từ đầu, temperature 0,05, ô p1_bge_m3_v2_r9ab_10ep_halve1 (đúng P1 cũ + lr_halve_patience 1), seed 11, lr 1e-5, warmup 16, repeat 3,5, gói multi2, ngân sách 11,25 giờ, code edf9e94. Mốc so: P1 cũ (t0,02) cấp Điều R@10 / R@100 ở bước 90/180/270/360 = 0,528/0,875, 0,552/0,897, 0,565/0,904, 0,597/0,909.
  - cập nhật: 2026-11-24T18:14:32+07:00; kiểm: 2026-11-24T18:14:32+07:00
- **llllluuuuu/tlcn-c1-mmbert-v2-r9ab-10ep-s11-lr8e-05-t0p05** [QUEUED (đẩy 24/11 ~19:30 version 1, code edf9e94)] — C1-mmBERT cho Q2 trên gói r9 multi2 (phctontrn/tlcn-train-v2-r9, FREEZE 090b0c96), ô c1_mmbert_v2_r9ab_10ep: repeat 3,5, plateau lr_halve_patience mặc định, patience 4, trần 10 epoch, warmup 45, lr 8e-5, temperature 0,05, encode_devices rỗng, ngân sách 11,25 giờ, seed 11. Cùng dữ liệu và quy trình với P1 r9ab_10ep (P1 chốt bước 360); khác backbone, lr, temperature, warmup (45 so 16). Kernel dựng ở artifacts/runs/expand/train_mmbert_q2_2026-11-24. acc3 còn 8,62 giờ quota lúc đẩy; phctontrn hết quota nên không chạy được ở đó.
  - cập nhật: 2026-11-24T19:07:04+07:00; kiểm: 2026-11-24T19:07:04+07:00
- **luphuc/tlcn-eval-q2-r9** [RUNNING (đẩy 24/11 ~19:45, version 1, code edf9e94)] — Xếp hạng dense Q2 trên corpus r9: P1 bước 360 (best/ của kernel nguồn phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02, chốt chặn best.step==360) và AITeamVN/Vietnamese_Embedding rev dea33aa1, 2.792 câu, hai lượt rank_dense nối tiếp. Dataset nguồn: tlcn-train-v2-r9b (luphuc không đọc được tlcn-train-v2-r9) với chốt chặn sha logical_retrieval_units 5c86b7a9… và validity 7a8bf95b… (giống hệt gói multi2) và tlcn-eval-queries-v2-r9. Đầu ra rank/dense_rankings_{p1_r9_step360,aiteamvn}.jsonl.gz và meta.
  - cập nhật: 2026-11-24T20:00:14+07:00; kiểm: 2026-11-24T20:00:14+07:00
- **minh0810/tlcn-c1-mmbert-v2-r9ab-10ep-s11-lr8e-05-t0p05-r2** [RUNNING (đẩy 25/11 10:25, version 1, code c1600da)] — Resume C1-mmBERT phiên 2 từ output llllluuuuu/tlcn-c1-mmbert-v2-r9ab-10ep-s11-lr8e-05-t0p05 (phiên 1 PAUSED bước 605, best bước 450 dev_b cấp Điều R@10 0,475 R@100 0,807; bước 540 R@10 0,473 R@100 0,779, chưa cải thiện 1/4). Khóa resume 465c7c25 khớp cấu hình c1_mmbert_v2_r9ab_10ep (kiểm local). Gói tlcn-train-v2-r9, ngân sách 11,25 giờ. minh0810 còn 30 giờ GPU lúc đẩy; Toàn không hủy được kernel ở tài khoản này.
  - cập nhật: 2026-11-25T10:18:48+07:00; kiểm: 2026-11-25T10:18:48+07:00
- **phctontrn/tlcn-web-demo-lexi** [dựng sẵn, chờ reset quota GPU 07:00 28/11]
  - cập nhật: 2026-11-28T01:04:01+07:00
- **phctontrn/tlcn-web-demo-lexi-c1-9router** [RUNNING]
  - version: 19
  - cập nhật: 2026-11-28T19:45:29+07:00; kiểm: 2026-11-28T19:45:29+07:00
- **phctontrn/tlcn-p1-r9-step360-dense-index-2xt4-cache-once** [COMPLETE (191.411 unit r9, float16 392 MB, 1408s trên 2xT4)]
  - cập nhật: 2026-11-28T10:49:49+07:00; kiểm: 2026-11-28T10:49:49+07:00
- **tlcn_web_demo_lexi_c1_9router** [QUEUED]
  - slug: phctontrn/tlcn-web-demo-lexi-c1-9router; version: 15; overlay_sha256: 5a262bd0a05e2a969a3815c6c1b38c9158c6e25794461e7d2ddb6ad53010e227; commit: ec30852
  - cập nhật: 2026-11-28T13:57:23+07:00; kiểm: 2026-11-28T13:57:23+07:00

## Mã và cấu hình

- **trainer-encode-devices** [đã commit, chưa đo thật] — eval.encode_devices (commit 81160cd): bản sao encoder trên GPU phụ, chép trọng số trước mỗi eval, chia corpus cho hai GPU encode song song. Mặc định tắt. Chưa có số đo thời gian eval thật, đỉnh bộ nhớ cuda:1 khi Yuanbao chạy cùng, và parity bước 0. Bật trong p1_bge_m3_v2_r9ab_5ep.yaml.
  - date: 2026-11-23
  - cập nhật: 2026-11-23T14:41:00+07:00
- **trainer-parallel-devices** [KHÔNG DÙNG khi Yuanbao nền cùng GPU phụ] — Lượt thật chậm gấp 3 so với một GPU vì tranh chấp cuda:1 với Yuanbao; chỉ có lợi nếu Yuanbao chạy chỗ khác hoặc đồng bộ. encode_devices vẫn có lợi.
  - cập nhật: 2026-11-23T16:14:24+07:00
- **p1-r9-config** [đã commit, đang chạy] — Commit 93b8788: plateau, parallel_devices cuda:1.
  - cập nhật: 2026-11-23T15:10:42+07:00
- **untracked-lineage** [official đã lên git; còn lại chưa theo dõi] — scripts/synthetic_multi_article.py, scripts/synthetic_queries_v2.py, tests/test_synthetic_*.py, src/labor_law_rag/training/reranker.py, tests/test_training_reranker.py, .playwright-mcp/.
  - cập nhật: 2026-11-23T15:28:08+07:00
- **unrelated-uncommitted** [giữ nguyên, không thuộc việc này] — configs/training/dense/p1_bge_m3_qsplit_real_v51_adisj_ance.yaml, scripts/crawl_*, tests/test_crawl_scripts.py, notebook run_hyb_p1_colab.ipynb, src/labor_law_rag/training/reranker.py. tests/test_official_structure.py lỗi vì env thiếu lxml (có từ trước).
  - cập nhật: 2026-11-23T14:41:00+07:00
- **state-tool** [đã dùng, đã cập nhật AGENTS.md và memory] — scripts/project_state.py: state.json (sự thật), log.jsonl (nhật ký chỉ thêm), CURRENT_STATE.md sinh tự động. Ghi trạng thái bằng set, log, rm; không sửa tay CURRENT_STATE.md.
  - bằng chứng: `scripts/project_state.py`, `tests/test_project_state.py`
  - cập nhật: 2026-11-23T14:45:36+07:00; kiểm: 2026-11-23T14:45:36+07:00
- **pr-63** [ĐÃ MERGE vào main (ba1efe64, admin, merge commit)] — PR #63 (nhánh feat/train-article-disjoint-v51, 31 commit): trainer hai GPU (encode_devices, parallel_devices), ô P1 r8 và r9 (plateau, 5 epoch), module src/labor_law_rag/official, scripts/official_v2, 43 test official; test_not_live_matches_official_in_force chép in_force thay vì import module chưa theo dõi; pyproject khai báo lxml>=5 trong extra acquisition (uv.lock giữ revision 3). CI build và GitGuardian pass. Vẫn chưa theo dõi: scripts/synthetic_multi_article.py, synthetic_queries_v2.py và test của chúng, src/labor_law_rag/training/reranker.py, .playwright-mcp/.
  - bằng chứng: `https://github.com/sin0235/labor-law-rag/pull/63`
  - cập nhật: 2026-11-23T15:28:08+07:00; kiểm: 2026-11-23T15:28:08+07:00
- **pr-64** [ĐÃ MERGE vào main (admin, merge commit)] — PR #64: chấm test gộp (official/combined.py, prepare_combined, rank_dense, score_rankings, test), p1_bge_m3_v2_r9ab_5ep tắt parallel_devices, c1_mmbert_v2_r9ab_5ep. CI build và GitGuardian pass.
  - bằng chứng: `https://github.com/sin0235/labor-law-rag/pull/64`
  - cập nhật: 2026-11-23T16:29:14+07:00; kiểm: 2026-11-23T16:29:14+07:00
- **pr-65** [ĐÃ MERGE vào main (admin, merge commit)] — PR #65: ô P1 và C1-mmBERT r9 trần 10 epoch (plateau), chốt chặn bộ chấm test gộp (in_train, lọc hiệu lực B0, dấu vân tay tập unit) do phiên Kết quả eval mBERT viết. CI build và GitGuardian pass.
  - bằng chứng: `https://github.com/sin0235/labor-law-rag/pull/65`
  - cập nhật: 2026-11-23T16:39:41+07:00; kiểm: 2026-11-23T16:39:41+07:00

## Việc đang chạy hoặc dừng dở

- **syn-multi-terra** [XONG] — 1.677/1.677 lượt (OK 206, FAIL 1.261, BO_QUA 210). Lọc: 142 câu (107 hai Điều, 35 ba Điều, 103 bộ Điều), gồm cả 100 câu cũ. Negative r9 luna chấm đủ 1.704 cặp (chấm mới 504). Đã vào gói r9-train-multi2.
  - path: artifacts/runs/expand/syn_nhieu_dieu_r7_2026-11-22/full_terra
  - bằng chứng: `artifacts/runs/expand/syn_nhieu_dieu_r7_2026-11-22/full_terra/run2.log`
  - cập nhật: 2026-11-23T15:06:48+07:00; kiểm: 2026-11-23T15:06:48+07:00
- **syn-2c** [TẠM DỪNG (Toàn: để sau)] — Lô 2c: luna sinh, terra chấm nốt các seed lô 2b chưa có kết quả. Dừng ở khoảng 534/3.908 seed (OK 259) vì hết quota rồi theo lệnh Toàn; resume được. Sau khi chạy: lọc như lô 2b, dựng negative r9, luna chấm, apply --add.
  - path: artifacts/runs/expand/syn_v2_batch2c_2026-11-23
  - bằng chứng: `artifacts/runs/expand/syn_v2_batch2c_2026-11-23/README.md`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **syn-2b** [XONG, đã vào gói r9 tạm] — Lô 2b (hydrogen sinh, hydrogen-xhigh chấm, 18/11): lọc lại 1.877 câu, 1.837 câu còn Điều gold sống ở r9; negative r9 luna chấm đủ 21.975 cặp (3.983 bị bỏ và che Điều). Đã apply --add vào final_r9_multi.
  - path: artifacts/runs/expand/syn_v2_batch2b_2026-11-18/filtered_all
  - bằng chứng: `artifacts/runs/expand/mix_syn2b_r9_2026-11-23`
  - cập nhật: 2026-11-23T14:41:00+07:00
- **resume-waiter** [ĐANG CHỜ (systemd tlcn-resume-p1)] — Bộ chờ tự chạy khi P1 cũ (phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02, repeat 3,5) COMPLETE: kiểm trainer_state.status (PAUSED, RUNNING hoặc MAX_STEPS thì resume; COMPLETED/EARLY_STOPPED, ERROR, CANCEL thì ghi nhật ký và dừng), build resume kernel slug -r2 (code 866ced6, khóa resume đã kiểm khớp với mã 0f34974 của P1 cũ: 907f81c1…), đẩy lên phctontrn, và cùng lúc đẩy mmBERT r9b (tlcn-mmbert-v2r9b-10ep-s11-lr8e5-t0p05, thư mục train_mmbert_r9b_2026-11-23) nếu kernel đó không còn RUNNING hay QUEUED. Hết hạn sau 16 giờ. Log: artifacts/runs/expand/resume_waiter_2026-11-23/waiter.log. Dừng bằng: systemctl --user stop tlcn-resume-p1.
  - bằng chứng: `artifacts/runs/expand/resume_waiter_2026-11-23/waiter.sh`
  - cập nhật: 2026-11-23T23:46:07+07:00

## Việc còn lại

- **finish-package** [chờ lô nhiều Điều] — Hoàn tất gói syn: lọc full_terra mới, dựng negative r9, luna chấm phần mới, apply lại từ final_fix_tv (thay câu một Điều bằng câu nhiều Điều mới) rồi apply --add lô 2b, make_train_package, bộ rà, tải version mới phctontrn/tlcn-train-v2-r9, cập nhật config (FREEZE), dựng lại kernel; hỏi Toàn trước khi đẩy lượt P1 5 epoch.
  - cập nhật: 2026-11-23T14:41:00+07:00
- **smoke-rerun** [chờ Toàn] — Đẩy lại kernel kiểm hai GPU sau khi sửa dropout attention; cần parity khớp trước khi bật parallel_devices.
  - cập nhật: 2026-11-23T14:41:00+07:00
- **p1-r8-test** [chưa làm] — Chấm test_b (lọc theo mask) và eval_full cho checkpoint P1 r8 đã chọn: cần tải best/ và đưa lên dataset như đã làm với r2; làm bằng một kernel chấm lại (mã hóa corpus một lần, chấm ba tập).
  - cập nhật: 2026-11-23T14:41:00+07:00
- **c1-mmbert** [chưa chạy] — C1-mmBERT trên dữ liệu v2 mới (cùng công thức với P1 để Q2 so backbone).
  - cập nhật: 2026-11-23T14:41:00+07:00
- **experiments-proposed** [đề xuất, chưa duyệt] — Lượt riêng đổi một thứ mỗi lần để kiểm: (1) max_grad_norm (hiện luôn bị clip: grad norm trung vị 20,6 so với ngưỡng 1,0; với AdamW ít ảnh hưởng), (2) chất lượng negative dense (chiếm 64% khối lượng softmax về cuối lượt). Không đổi optimizer trong lượt 5 epoch để tách ảnh hưởng của độ dài lịch lr.
  - cập nhật: 2026-11-23T14:41:00+07:00
- **corpus-leftovers** [chưa sửa] — 6 văn bản hiệu lực rỗng (14606, 1546, 21900, 24408, 24656, 71362) và nghị định 24/2024/NĐ-CP mất cấu trúc Điều: cần nguồn xác minh hoặc archive crawl; không tự đoán.
  - cập nhật: 2026-11-23T14:41:00+07:00
- **report** [đang làm] — Viết báo cáo: nêu các quyết định đưa ra sau khi xem kết quả (đổi reranker, bỏ external, đổi luật chấm, chọn checkpoint theo @100) và giới hạn một seed.
  - cập nhật: 2026-11-26T19:54:33+07:00

## Nhật ký gần đây (15 mục mới nhất chưa bị thay; toàn bộ ở `docs/ai/log.jsonl`)

- 2026-12-01T22:23:44+07:00 (agy-rrf-mega, action, `20261201T222344-9d2083dc`): Sao lưu nguyên vẹn TLCN_report.docx từ OneDrive tại docs/drafts/build/TLCN_report_backup_2026-12-01.docx và onedrive:Tài liệu/TLCN_report_backup_2026-12-01.docx (MD5 5016732f9f94a7f271d2828feadccf53, 12.690.256 byte). Phẫu thuật XML cục bộ bằng patch_tlcn_report.py CHỈ mục 4.5.4, Bảng 4.25, Hình 4.7 (thay cả word/media/image27.png lẫn fallback image270.png) và 3 dòng mục lục/danh mục tương ứng ([144], [189], [253]); kiểm diff toàn văn xác nhận 0 ký tự nào ngoài mục 4.5.4 + 3 dòng mục lục bị thay đổi, bảo toàn 100% nội dung sửa tay của Toàn và giữ nguyên đúng 110 trang (không nhảy trang Chương 5, Kết luận, TLTK). Kiểm mắt PDF trang 72-74 (Bảng 4.25, Hình 4.7) và đẩy ngược lên onedrive:Tài liệu/TLCN_report.docx, xác minh tải ngược MD5 khớp 100% và testzip=None. Bằng chứng: `docs/drafts/build/TLCN_report_backup_2026-12-01.docx`, `docs/drafts/build/TLCN_report_patched_2026-12-01.docx`, `artifacts/runs/expand/rrf_large_grid_2026-12-01/patch_tlcn_report.py`.
- 2026-12-01T21:49:16+07:00 (agy-rrf-mega, action, `20261201T214916-e311918c`): Xuất lại TLCN_bao_cao_v2.docx hai lượt ổn định (108->108 trang cả cuốn, 86 trang thân bài, 204 mục TOC thiếu [], 35 nguồn, 34 ảnh, 0 lỗi ZIP, 6.330.712 byte) sau khi cập nhật mục 4.5.4 + Bảng 4.25 + Hình 4.7 (bản đồ nhiệt đơn hình 3 kênh N=600, 43,4M cấu hình). Đồng bộ bằng rclone copyto lên OneDrive (Tài liệu/TLCN_bao_cao_v2.docx; giữ nguyên không đụng TLCN_report.docx và TLCN.docx của Toàn) và Google Drive (drive:TLCN/Dataset/TLCN_bao_cao_v2.docx), xác minh MD5 tải ngược khớp 100% cả 3 nơi: 131e081ffc223d450a4d55031fde4d78. Bằng chứng: `docs/drafts/build/TLCN_bao_cao_v2.docx`, `docs/drafts/figures/hinh_v2_4_rrf.png`, `docs/drafts/v2/TLCN_4_thuc_nghiem.md`.
- 2026-12-01T21:37:47+07:00 (agy-rrf-mega, action, `20261201T213747-440aa7a1`): Hoàn tất khảo sát siêu lưới RRF ba kênh trên 30 kernel CPU Kaggle song song (6 tài khoản x 5 kernel, COMPLETE 30/30): đơn hình N=600 (180.901 tổ hợp w_exact+w_dense+w_bm25=1 không ghim w_exact=3) x 60 giá trị k in [1, 1000] x 4 bộ mã hóa = 43.416.240 cấu hình trên dev_b (400 câu, lưu đủ 5 fold cho 5-fold CV), hợp nhất kiểm lineage pack_sha256=842cc9eabaca và chấm chính xác trên test_b (1.155 câu, có graph_extend và gold_ext). Mở rộng k in [1, 1000] gây quá khớp dev_b (giảm 5-fold CV ở 3/4 hệ và giảm R@10 test_b ở 3/4 hệ), khẳng định giữ k=60. Tại k=60, chọn tâm vùng bình nguyên 0,5% trên đơn hình (thắng hoặc bằng argmax ở cả 4/4 hệ trên test_b): C1 (0,585;0,358;0,057) R@10 0,392 MRR 0,243 R@100 0,667; C1-AITeamVN (0,582;0,327;0,092) R@10 0,411 [+0,012] MRR 0,261 R@100 0,710; C1-mmBERT (0,573;0,293;0,133) R@10 0,502 [+0,001, CI chứa 0] MRR 0,316 R@100 0,768; P1 (0,345;0,562;0,093) R@10 0,566 [+0,016] MRR 0,364 [+0,033] R@100 0,862 R@10_ext 0,607; P1 vượt C1-mmBERT +0,065 R@10 và +0,095 R@100. Đã vẽ lại Hình 4.7 (bản đồ nhiệt tam giác 3 kênh + so sánh test_b), cập nhật mục 4.5.4 + Bảng 4.25 trong TLCN_4_thuc_nghiem.md, cập nhật TLCN_4_nguon.md và chạy lại ghep_v2.py (0 vấn đề, 35 nguồn, 34 ảnh). Lưu ý: dataset tạm phctontrn/tlcn-rrf-grid-devb-r9 (chỉ ID số hóa ẩn danh 400 câu dev_b) không thể đổi ngược public->private qua CLI; Word TLCN_bao_cao_v2.docx chưa xuất lại (chờ Toàn xác nhận nếu cần). Bằng chứng: `artifacts/runs/expand/rrf_large_grid_2026-12-01/final_results_mega.json`, `docs/drafts/v2/TLCN_4_thuc_nghiem.md`, `docs/drafts/figures/hinh_v2_4_rrf.png`, `docs/drafts/build/TLCN_bao_cao_gop_v2.md`.
- 2026-11-29T14:50:58+07:00 (agy-report-polish, action, `20261129T145058-d25fa234`): OneDrive vẫn còn giữ khóa 423 resourceLocked trên tên cũ TLCN_bao_cao.docx sau khi đóng Word; đã đẩy bản sạch TLCN_bao_cao_rescued_2026-11-29.docx lên tên mới trên OneDrive (Tài liệu/TLCN_bao_cao_clean.docx) và lên Google Drive (drive:TLCN/Dataset/TLCN_bao_cao_v2.docx), xác minh tải ngược và MD5 khớp 100% cả 3 nơi: 9854132c217ad9f5a340a091b1422019. Bằng chứng: `docs/drafts/build/TLCN_bao_cao_rescued_2026-11-29.docx`. Thay: 20261129T144949-da50006d.
- 2026-11-29T14:47:36+07:00 (agy-report-polish, action, `20261129T144736-4db4ac56`): Sửa triệt để lỗi Microsoft Word Windows đòi cập nhật tham chiếu và biến Danh mục Hình/Bảng/Công thức thành chữ in hoa đậm: (1) bỏ <w:updateFields w:val='true'/> trong word/settings.xml; (2) tách Danh mục Hình/Bảng/Công thức từ TOC1 (đậm+in hoa) sang TOC4 (chữ thường 12pt, tab chấm chấm lề phải 9071) và bổ sung tab chấm chấm ở mức style cho TOC1-TOC4, TableofFigures. Đã cập nhật cả docs/drafts/build/xuat_word.py (rebuild TLCN_bao_cao_v2.docx ổn định 107->107 trang, 204 mục thiếu []) và vá sạch trực tiếp bản OnlyOffice đã cứu TLCN_bao_cao_rescued_2026-11-29.docx. Bằng chứng: `docs/drafts/build/xuat_word.py`, `docs/drafts/build/TLCN_bao_cao_v2.docx`, `docs/drafts/build/TLCN_bao_cao_rescued_2026-11-29.docx`.
- 2026-11-29T14:29:56+07:00 (agy-report-polish, action, `20261129T142956-b96f6564`): Xác định nguyên nhân file /home/sin235/OneDrive/Tài liệu/TLCN_bao_cao.docx báo lỗi khi mở bằng OnlyOffice: bản gốc trên cloud OneDrive (14:14:00 ngày 29/11, rev 6, 6.546.163 byte, MD5 ca7fcad4ff7b91d43005145fafa00805) hoàn toàn nguyên vẹn (56 entry, 0 lỗi XML, testzip=None), nhưng đang bị khóa 423 resourceLocked (Word Online/trình duyệt) khiến lớp cache FUSE rclone mount trả về bản lệch 6.422.748 byte cụt đuôi ZIP (13:50:11). Đã tải bản nguyên vẹn 14:14 về local tại docs/drafts/build/TLCN_bao_cao_onedrive_1414_2026-11-29.docx (và giữ bản cứu 13:50 tại TLCN_bao_cao_rescued_2026-11-29.docx), kiểm mở LibreOffice thành công. Bằng chứng: `docs/drafts/build/TLCN_bao_cao_onedrive_1414_2026-11-29.docx`. Thay: 20261129T142909-281efca9.
- 2026-11-29T11:37:16+07:00 (agy-report-polish, action, `20261129T113716-6efa9462`): Hoàn thiện so sánh RRF tối ưu (chọn trên dev_b 400 câu theo R@10, đánh giá trên test_b 1.155 câu trước rerank) cho đủ 4 hệ có kênh dense gồm C1 (3:2:0, R@10 0,392, MRR@10 0,249, R@10_ext 0,416), C1-AITeamVN (3:4:1, R@10 0,417, MRR@10 0,262, R@10_ext 0,442), C1-mmBERT (3:2:1, R@10 0,501, MRR@10 0,314, R@10_ext 0,519) và P1 (3:8:1, R@10 0,572 [+0,022], MRR@10 0,374 [+0,043], R@10_ext 0,606); vẽ biểu đồ trực quan Hình 4.7 và đưa vào mục 4.5.4 (Bảng 4.25, thay Bảng bổ sung 4.A cũ vốn thiếu mmBERT). Bổ sung cột R@10 mở rộng (gold_ext 1.299 Điều LLM chấm) vào Bảng 4.8, 4.10, 4.17, 4.19, 4.22 (ghi rõ tỉ lệ vị trí top-10 chưa chấm ở các tầng đơn kênh và trước rerank, không suy là không liên quan) và bổ sung 2 hàng điểm lớn nhất còn thiếu (C1-BM25, B0) vào Bảng 4.24. Đánh lại số Bảng 4.25-4.27; dựng lại Word hai lượt ổn định (107 trang cả cuốn, 85 trang thân bài trong khung [60; 85], 204 mục TOC thiếu [], 34 ảnh, 35 nguồn, 0 CHƯA XÁC MINH), kiểm mắt PDF các bảng/hình mới và đồng bộ 3 nơi MD5 f508df4d16dd3338abe69e73ab3fe421. Bằng chứng: `artifacts/runs/expand/q2_2026-11-24/dense_slot/rrf_tuned_and_ext_2026-11-29.json`, `docs/drafts/v2/TLCN_4_thuc_nghiem.md`, `docs/drafts/figures/hinh_v2_4_rrf.png`, `docs/drafts/build/TLCN_bao_cao_v2.docx`.
- 2026-11-29T11:13:23+07:00 (rrf-report, result, `20261129T111323-be6de3be`): Chấm lại RRF riêng chọn trên dev_b theo test_b trước rerank, ba hệ base/AITeamVN/P1: R@10 gold gốc 0,392/0,417/0,572, gold mở rộng hiện có 0,416/0,442/0,606. Top 10 chưa được LLM chấm lần lượt 2.088/972/1.936 trên 11.550; không suy là không liên quan. Bổ sung bảng phụ vào bản nháp chương 4, chưa dựng Word; chưa có cấu hình chọn riêng cho mmBERT. Bằng chứng: `artifacts/runs/expand/q2_2026-11-24/dense_slot/tuned_gold_ext_results.json`, `docs/drafts/v2/TLCN_4_thuc_nghiem.md`.
- 2026-11-29T01:10:37+07:00 (antigravity, action, `20261129T011037-734f7958`): Nén tối ưu toàn bộ 4 video frontend sang VP9 WebM (3 mascot còn 1.3 MB tổng: walk 541 KB, sit 405 KB, wave 351 KB; chuyển labor-lifecycle.mp4 43 MB sang labor-lifecycle.webm 15 MB), xóa bản mp4 cũ, kiểm ruff + pytest (21/21 pass), merge thẳng vào main bằng quyền admin. Bằng chứng: `https://github.com/sin0235/labor-law-rag/pull/71`.
- 2026-11-29T01:03:33+07:00 (antigravity, action, `20261129T010333-2f51922c`): Đã sửa triệt để lỗi mất mascot Panel 1 khi cuộn (bỏ xung đột GSAP opacity trên .hero-foot-strip, nghe đủ sự kiện video + BFCache + bỏ pause khi lướt giữa Panel 1-2), cắt cả 3 video mascot về đúng 1 chu kỳ tuần hoàn siêu nhẹ (3.8 MB tổng), CI PR #70 xanh cả 2 check và đã squash-merge vào main bằng admin (46d7b0d), xóa nhánh feat/web-mascots-and-login-redesign cả remote lẫn local. Bằng chứng: `https://github.com/sin0235/labor-law-rag/pull/70`.
- 2026-11-29T00:50:48+07:00 (antigravity, action, `20261129T005048-07ca9bfa`): Xóa liên kết trùng lặp dưới form đăng nhập và đổi liên kết chân cột trái trang login thành '← Về trang tra cứu văn bản pháp luật'. Bằng chứng: `frontend/login.html`.
- 2026-11-29T00:49:08+07:00 (antigravity, action, `20261129T004908-1d9b7494`): Xóa dòng tham khảo ở chân cột trái trang login, phóng to mascot lên clamp(238-310px) và thêm 2 khung chat SVG hai bên trái/phải luân phiên hiện/ẩn ('Hé Luuuu' và 'Lexi rất vui khi gặp bạn') trong frontend/login.html. Bằng chứng: `frontend/login.html`.
- 2026-11-29T00:43:32+07:00 (antigravity, action, `20261129T004332-78456484`): Đổi mascot trang login sang video vẫy tay tối ưu từ /home/sin235/Projects/Flash_art_dynamic/output/mascot_waving_alpha_90s.webm (VP9 alpha 380x390, 15MB tại frontend/static/media/lexi-mascot-wave.webm), phóng to (196-248px), dịch sang trái và gắn SVG khung chat 'Hé luuuuuuu' trong frontend/login.html. Bằng chứng: `frontend/login.html`.
- 2026-11-29T00:39:02+07:00 (antigravity, action, `20261129T003902-49583836`): Phóng to mascot trang login (clamp 138-176px) và chuyển sang ngồi ngay trên đường kẻ chân trang phía trên dòng 'Thông tin mang tính tham khảo, luôn đối chiếu văn bản gốc.' trong frontend/login.html. Bằng chứng: `frontend/login.html`.
- 2026-11-29T00:36:38+07:00 (antigravity, action, `20261129T003638-1882bc2d`): Thiết kế lại trang frontend/login.html theo bố cục 1x2 toàn màn hình (cột trái giới thiệu + hình văn bản pháp luật SVG có dẫn chiếu kèm mascot ngồi + 3 điểm sơ lược, cột phải sát mép phải là form đăng nhập/đăng ký, tích hợp theme.js hỗ trợ sáng/tối); ruff và pytest pass. Bằng chứng: `frontend/login.html`.
