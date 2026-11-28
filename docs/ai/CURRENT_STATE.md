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
  - note: Gói code + frontend mới nhất (1,73 MB, 220 file, 0 secret) cấu hình C1 + 9router 2 model (Demo cx/gpt-6.2-sol, Test cx/gpt-6-luna, fallback test) + domain lexi.sin-studio.tech, serve 41400s (11,5 giờ).
  - cập nhật: 2026-11-28T12:07:03+07:00; kiểm: 2026-11-28T12:07:03+07:00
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
- **phctontrn/tlcn-web-demo-lexi-c1-9router** [RUNNING & LIVE v13 (gpu_worker_status=ready, overlay_sha 9fc1fecb, guardrails linh dong LLM Luna)]
  - cập nhật: 2026-11-28T12:16:24+07:00; kiểm: 2026-11-28T12:16:24+07:00
- **phctontrn/tlcn-p1-r9-step360-dense-index-2xt4-cache-once** [COMPLETE (191.411 unit r9, float16 392 MB, 1408s trên 2xT4)]
  - cập nhật: 2026-11-28T10:49:49+07:00; kiểm: 2026-11-28T10:49:49+07:00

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

- 2026-11-28T13:14:29+07:00 (codex, result, `20261128T131429-48ad`): Đặt query_planner=luna tường minh trong cấu hình đóng gói web QA r9, bm25_weight=1 và r9_context_token_budget=6144. Dựng release candidate local riêng, kiểm 228 file, overlay SHA f3dba43a2e0059ddcf38419a1f9cc26a579aa44e7cf5673c849ed5a53177b10a khớp manifest và notebook, metadata kernel private cùng các input đã đóng băng. Kaggle báo kernel web hiện RUNNING và health của worker đang phục vụ chưa có query_planner Luna. Cần version dataset code mới và chạy notebook web worker mới để kích hoạt; chưa upload hay push. Bằng chứng: `artifacts/runs/expand/web_demo_2026-11-28/luna_release_candidate/code_dataset/overlay_manifest.json`, `artifacts/runs/expand/web_demo_2026-11-28/luna_release_candidate/kernel/kernel-metadata.json`.
- 2026-11-28T13:12:01+07:00 (codex, result, `20261128T131201-bcc6`): Sửa web QA r9 đa ý, thêm planner Luna mặc định cho worker OpenAI-compatible, rules dự phòng, temporal theo issue, dẫn chiếu nội bộ làm ứng viên, cache theo runtime và không lưu PARTIAL, trình bày theo đoạn. Chọn RRF 3:8:1 k=60 từ dense_slot/study.json, so test_b 1.155 câu trước rerank: R@10 0,5721 so 0,5660 Exact+Dense. Giữ LEXI_BM25_WEIGHT=0 làm đối chiếu. Smoke local request Flash thật dùng Luna qua 9router (9,8 giây), BM25 và corpus/gói assets r9 đúng SHA, dense và reranker không chạy trong smoke: 5 ý, 14 căn cứ, đủ 9 Điều kiểm tra. 488 test liên quan pass, 2 skip, 2 xfail, Ruff và git diff --check đều qua. Suite test_qa_repair có 52 lỗi đã tái lập trên overlay đang deploy. Bản sửa ở workspace, chưa đẩy vào worker đang chạy, chưa đo QA GPU end-to-end. Bằng chứng: `src/labor_law_rag/retrieval/r9_pipeline.py`, `src/labor_law_rag/retrieval/luna_query_planner.py`, `artifacts/runs/expand/q2_2026-11-24/dense_slot/study.json`, `artifacts/runs/expand/web_demo_2026-11-28/code_dataset/overlay_manifest.json`.
- 2026-11-28T12:48:40+07:00 (codex, result, `20261128T124840-4b65`): Review pipeline Lexi r9 cho lượt Flash 28/11/2026 12:31 ICT. SQLite lưu PARTIAL, cache hit 0, rerank 29, context 8, trích 3. Tái lập query plan r9 trên fixture CPU và SHA-256 khớp receipt (8ff3abd403b2bed30e821ece30b183d49117d67de31931aae48851efcb7b1368). R9 lập một issue và lấy ngày mặc định 2026-11-18, trong khi compiler tách 4 issue; validity v2 loại Luật Việc làm 2013 ở mốc mặc định. Gói r9 assets không có cạnh 139264:42 đến 44 và 47. 21 test cục bộ pass; SQLite gateway chỉ giữ 4 nhãn đầu nên chưa quy được từng căn cứ không trích vào tầng rerank, context hoặc generation. Review và health check; không sửa code hay kích hoạt deploy. Bằng chứng: `src/labor_law_rag/retrieval/r9_pipeline.py`, `artifacts/runs/expand/web_demo_2026-11-28/code_dataset/overlay_manifest.json`, `artifacts/runs/expand/web_demo_2026-11-28/r9_assets_dataset/r9_assets_manifest.json`.
- 2026-11-28T12:07:03+07:00 (antigravity, action, `20261128T120703-b42b`): Chẩn đoán lỗi Kaggle v11 (HTTP 403 tại bước smoke do gửi model_profile='pro' đang bị tạm khóa); sửa build_demo_bundle.py sang model_profile='balance' và loại trừ frontend/admin khỏi gói worker; đẩy phctontrn/tlcn-web-demo-code (ready, ANON_HTTP=403, sha 9fc1fecbd5604cc0) và phctontrn/tlcn-web-demo-lexi-c1-9router version 13 (RUNNING). Bằng chứng: `artifacts/runs/expand/web_demo_2026-11-28/build_demo_bundle.py`.
- 2026-11-28T12:04:04+07:00 (antigravity, action, `20261128T120404-16ec`): Hoàn tất trang quản trị Admin Dashboard (tinh chỉnh từ Kiranism/next-shadcn-dashboard-starter tại admin_dashboard/, static export sang frontend/admin/, phục vụ tại /admin/dashboard/overview/) và gán role admin mặc định cho phuctoan235@gmail.com cùng các API /api/admin/*; 129/129 pytest và Ruff pass, LIVE ADMIN_PAGE_HTTP=200, ADMIN_API_ANON_HTTP=401. Bằng chứng: `admin_dashboard/src/app/dashboard/overview/page.tsx`.
- 2026-11-28T11:41:34+07:00 (antigravity, action, `20261128T114134-7cfc`): Đẩy kernel Kaggle phctontrn/tlcn-web-demo-lexi-c1-9router version 11 (QUEUED) sau khi v10 chuyển CANCEL_ACKNOWLEDGED, dùng dataset phctontrn/tlcn-web-demo-code sha a19f8f832ce1b77d (guardrails linh động LLM Luna, conversation context auto-compact 200k token, ftfy + confusable-homoglyphs). Bằng chứng: `artifacts/runs/expand/web_demo_2026-11-28/kernel/kernel-metadata.json`.
- 2026-11-28T11:41:01+07:00 (antigravity, action, `20261128T114101-512a`): Đóng gói và đẩy dataset phctontrn/tlcn-web-demo-code (ready, ANON_HTTP=403, overlay_sha256=a19f8f832ce1b77d, 225 file) kèm guardrails linh động LLM Luna, conversation context auto-compact 200k token, ftfy + confusable-homoglyphs; đã dựng sẵn kernel dir chờ dừng phiên cũ. Bằng chứng: `artifacts/runs/expand/web_demo_2026-11-28/code_dataset/overlay_manifest.json`.
- 2026-11-28T11:18:47+07:00 (antigravity, action, `20261128T111847-2170`): Sửa lỗi false-positive trong guardrails.py (bỏ cac/lon/buoi khỏi regex không dấu gây chặn nhầm 'các'/'lớn'/'buổi') và đổi nhãn compose_question_with_attachments -> Test 3 thực tế (bôi đen Điều 25 BLLĐ 2019 qua https://lexi.sin-studio.tech) đạt ANSWERED trong 19.9s với citation 45/2019/QH14 Điều 25 (/documents/139264); 36/36 test và Ruff pass. Bằng chứng: `src/labor_law_rag/api/guardrails.py`, `src/labor_law_rag/api/server.py`, `tests/unit/test_guardrails.py`.
- 2026-11-28T11:15:32+07:00 (antigravity, result, `20261128T111532-a59e`): Test thực end-to-end 100% corpus r9 qua https://lexi.sin-studio.tech -> https://gpu-lexi.sin-studio.tech (v10): /api/health ready (191.411 unit r9, P1 bước 360, Yuanbao-Reranker-4B cuda:1); Test 1 Pro 20.1s ANSWERED (114 narration, 115 draft, Luna auto-title, citations 45/2019/QH14 Điều 113 -> /documents/139264 & 145/2020/NĐ-CP Điều 67 -> /documents/152668); Test 2 Balance 17.6s ANSWERED (Điều 67 NĐ 145/2020); Test 4 Guardrails chặn Prompt Injection 0.3s BLOCKED_UNSAFE và ngoài phạm vi 4.5s OUT_OF_SCOPE. Bằng chứng: `src/labor_law_rag/retrieval/r9_pipeline.py`, `artifacts/runs/expand/web_demo_2026-11-28/p1_r9_index_manifest/p1_r9_manifest.json`.
- 2026-11-28T10:49:49+07:00 (antigravity, result, `20261128T104949-d980`): Hoàn tất mã hóa 1 lần duy nhất chỉ mục dense P1 bước 360 trên toàn bộ corpus r9 (191.411 unit, 1024-d float16, 392 MB, embeddings sha 1c122e1b..., 1408s trên 2xT4). Đã đẩy phctontrn/tlcn-web-demo-lexi-c1-9router version 7 (100% r9, nạp mmap <1s). Bằng chứng: `artifacts/runs/expand/web_demo_2026-11-28/p1_r9_index_manifest/p1_r9_manifest.json`.
- 2026-11-28T10:18:00+07:00 (antigravity, action, `20261128T101800-29e3`): Chuyển hoàn toàn Web Demo GPU Worker sang corpus r9 (bỏ v51): thêm R9RetrievalPipeline (BM25 r9 + Dense P1 bước 360 mmap fp16 + lọc hiệu lực official/ranking.py + article_edges/equiv + Yuanbao-Reranker-4B trên cuda:1), tạo private dataset phctontrn/tlcn-r9-web-assets (403, 78.6 MB, sha 47ac0ce3) và cập nhật phctontrn/tlcn-web-demo-code (403, sha 782f44d9); dry-run cục bộ 191.411 unit r9 nạp 3.99s, 34/34 test và Ruff pass. Kernel 2xT4 phctontrn/tlcn-p1-r9-step360-dense-index-2xt4-cache-once đang ở CANCEL_ACKNOWLEDGED. Bằng chứng: `src/labor_law_rag/retrieval/r9_pipeline.py`, `tests/unit/test_r9_pipeline.py`, `artifacts/runs/expand/web_demo_2026-11-28/build_demo_bundle.py`.
- 2026-11-28T08:58:45+07:00 (antigravity, action, `20261128T085845-57dd`): Đẩy gói phctontrn/tlcn-web-demo-code v26 (ready, ANON_HTTP=403, overlay_sha256=d6ff1b09afa7d577) và khởi chạy kernel GPU phctontrn/tlcn-web-demo-lexi-c1-9router version 1 (quota 30h đã hồi). Bằng chứng: `artifacts/runs/expand/web_demo_2026-11-28/code_dataset/overlay_manifest.json`.
- 2026-11-28T04:43:03+07:00 (antigravity, action, `20261128T044303-bec1`): Hoàn tất Popup Chatbot có Lịch sử SQLite + Trò chuyện mới trên cả trang chủ và trang xem văn bản, tích hợp cơ chế bôi đen văn bản tự trích span + cây cấu trúc Chương->Mục->Điều (tự rút gọn tiết kiệm token khi chọn dài >750 ký tự hoặc >=3 Điều) và context_attachments ở backend; đẩy Kaggle dataset phctontrn/tlcn-web-demo-code v25 (ready, ANON_HTTP=403, overlay_sha256=0ffdac865f429d28). Bằng chứng: `src/labor_law_rag/api/server.py`, `scripts/run_local_demo.py`, `frontend/static/js/document.js`, `frontend/static/js/home.js`, `frontend/static/css/document.css`, `frontend/static/css/workspace.css`.
- 2026-11-28T04:22:59+07:00 (antigravity, action, `20261128T042259-51ce`): Chỉnh trang đọc văn bản sang phong cách editorial phẳng (bỏ card nổi/bóng đổ, bỏ pill/badge tràn lan, bo góc gọn 4-5px, dùng xám đá dịu #2f3846 và hairline 1px phân cấp); đẩy Kaggle dataset phctontrn/tlcn-web-demo-code v24 (ready, ANON_HTTP=403). Bằng chứng: `frontend/static/css/document.css`, `frontend/document.html`, `frontend/static/js/document.js`.
- 2026-11-28T04:18:04+07:00 (antigravity, action, `20261128T041804-5c47`): Tổng nâng cấp toàn diện trang đọc văn bản (3 tab mở rộng 1560px phong cách đen trắng chủ đạo, tự động bôi xanh & gắn liên kết chéo cho 43.367 số hiệu văn bản, giải mã 100% mã CODE_* thành 12 loại quan hệ chuẩn trên SQLite v4, 32 passed, ruff sạch); đẩy Kaggle dataset phctontrn/tlcn-web-demo-code v23 (ready, ANON_HTTP=403, overlay_sha256=845fc1cd462bdf10). Bằng chứng: `src/labor_law_rag/api/official_v2_catalog.py`, `frontend/document.html`, `frontend/static/css/document.css`, `frontend/static/js/document.js`.
