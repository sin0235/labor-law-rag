# Kế hoạch triển khai

1. **Kiểm tra VnCoreNLP/RDRSegmenter trên Kaggle**
   Kiểm xem có chạy được không. Làm việc này đầu tiên vì kết quả có thể đổi hướng các bước sau.

2. **Thêm bước tách từ vào manifest và spec của khe dense**
   Runtime từ chối khi hai bên lệch nhau.

3. **Viết trainer InfoNCE**
   - Trung bình trên các positive
   - Mask theo query
   - Chọn checkpoint bằng dev
   - Không đọc test

4. **Smoke train trên Kaggle cho cả mmBERT và BGE-M3**
   - Đẩy checkpoint lên HF
   - Dựng index
   - Nạp qua `C1Pipeline(dense_model=...)`

5. **Viết scorer hai tầng**
   Chấm điểm trước và sau rerank.

6. **Chuẩn bị code train chung cho P1/C1 + PhoBERT**

7. **config nhận từ file yaml và không được gán cứng**

8. **Làm phần C1 + dense bằng phobert" - Tập trung vào phần này, ngâm cứu kỹ từ đầu tới cuối, từ hyperparameter tới luôn, chọn kỹ và xây dựng thật cẩn thận**

9. **(chuẩn bị hết code trainer, logger thì Toàn viết rồi, còn mấy kỹ thuật trong train như earlystopping, scheduler,... thì phải viết đủ cả nha, dự trù lưu last checkpoint + hyper tại thời điểm đó + cơ chế resume để tránh 12 tiếng train trong 1 save version mà chưa xong nha, thực hiện đủ với 2 pipeline nha)**