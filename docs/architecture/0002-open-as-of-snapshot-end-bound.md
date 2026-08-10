# ADR-0002: Tách `OPEN_AS_OF_SNAPSHOT` khỏi `UNKNOWN` cho biên kết thúc

- Trạng thái: ĐỀ XUẤT
- Ngày: 2026-08-10
- Ảnh chứng: relation-intervals `2026-08-04-v7`, domain-boundary `2026-08-04-v15`

## Bối cảnh

Graph quan hệ có chiều thời gian hiện chỉ có **7 cạnh** trên 5.775 quan hệ đã xác minh
nguồn. Đây không phải tồn đọng review mà là hệ quả cấu trúc của `_classify()` trong
`relation_intervals.py`:

```
5.775 quan hệ source-verified
  ├─ VERIFIED_ACTION_BACKED_RELATION →   910  ACTION_PATH_ONLY       (loại theo thiết kế)
  ├─ LEGAL_BASIS / CONSOLIDATES      → 2.881  NON_OPERATIVE          (loại theo thiết kế)
  ├─ AMENDS/REPEALS/REPLACES/CORRECTS→   329  NEEDS_ACTION_BINDING   (loại theo thiết kế)
  └─ REFERENCES + DETAILS_OR_GUIDES  → 1.655  ← chỉ nhóm này đủ tư cách
        ├─ NO_SOURCE_VERSION_BINDING     204
        ├─ SOURCE_VERSION_START_UNKNOWN  395
        ├─ SOURCE_VERSION_END_UNKNOWN  1.049  ← nghẽn chính
        └─ VERIFIED                        7
```

Để đủ tư cách vào graph, phiên bản nguồn phải có **cả hai** biên ở trạng thái `KNOWN`.
Nhưng `reconstruct` luôn ghi `end_bound_state: "UNKNOWN"` cho mọi interval mới
(1.278.017 interval ở trạng thái `PARTIAL_START_VERIFIED_END_UNKNOWN`). Biên kết thúc
chỉ đóng lại khi có một hành vi lập pháp sau đó được thăng hạng — mà tỷ lệ thăng hạng
hiện chỉ **3.941 / 29.060 (13,6%)**.

Đây là **phụ thuộc vòng**: graph quan hệ chờ chuỗi phiên bản; chuỗi phiên bản chờ
reparse cấu trúc và ngày hiệu lực. Không có đường thoát bằng cách review thêm.

Đường cứu hộ thủ công cũng bị khóa. `_load_reviews()` yêu cầu:

```python
or review.get("effectivity_status_value") != "Hết hiệu lực toàn bộ"
```

Reviewer chỉ có thể xác lập interval khi văn bản nguồn đã hết hiệu lực **toàn bộ**.
Với luật lao động — nơi văn bản chủ yếu bị sửa đổi từng phần — điều kiện này gần như
không bao giờ thỏa. Đó là lý do chỉ 2/27 dòng đã review đạt `REVIEWED_VERIFIED`.

## Quyết định

Hiện tại code gộp hai tình huống khác nhau về bản chất vào cùng một `UNKNOWN`:

| Tình huống | Ý nghĩa | Trạng thái hiện tại |
| --- | --- | --- |
| Không tìm thấy bằng chứng nào | Thật sự không biết | `UNKNOWN` |
| Không có hành vi bãi bỏ/thay thế nào được khẳng định tính tới snapshot cutoff | Điều khoản còn hiệu lực tại thời điểm cutoff | `UNKNOWN` |

Bổ sung trạng thái thứ ba: **`end_bound_state: "OPEN_AS_OF_SNAPSHOT"`**.

Điều kiện áp dụng (tất cả phải thỏa):

1. `start_bound_state == "KNOWN"`.
2. Văn bản chứa điều khoản có `document_effectivity.reconciliation_status ==
   "VERIFIED_UNIQUE_SOURCE_DATE"`.
3. Không tồn tại hành vi bãi bỏ/thay thế nào nhắm tới điều khoản hoặc văn bản đó
   với ngày hiệu lực `<= snapshot_cutoff`, trong tập hành vi đã đóng closure.
4. `snapshot_cutoff` đã đóng băng (hiện là `2026-08-04`).

Quy tắc bắt buộc:

- `OPEN_AS_OF_SNAPSHOT` **không** được nâng ngầm thành `KNOWN`, và `valid_to` vẫn là
  `null`. Nó là một trạng thái bằng chứng riêng, không phải một ngày.
- **Không** đủ tư cách gold benchmark: `normative_gold_eligible` giữ `false`.
- **Đủ** tư cách cho truy vấn as-of-date: một điều khoản `OPEN_AS_OF_SNAPSHOT` được coi
  là có hiệu lực với mọi ngày truy vấn trong `[valid_from, snapshot_cutoff]`.
- Mọi API truy vấn phải từ chối ngày truy vấn lớn hơn `snapshot_cutoff` thay vì suy diễn
  ra ngoài phạm vi ảnh chụp.

Đồng thời nới trần review: cho phép `_load_reviews()` chấp nhận trạng thái hết hiệu lực
**một phần** kèm locator trỏ tới đúng điều khoản, thay vì chỉ chuỗi `"Hết hiệu lực toàn bộ"`.

## Hệ quả

Tích cực:

- Phá vỡ phụ thuộc vòng nêu trên. Nhóm 1.049 `SOURCE_VERSION_END_UNKNOWN` và 3.712
  `BLOCKED_BASE_INTERVAL_NOT_KNOWN` có khả năng chuyển sang trạng thái dùng được.
- Cho phép xây dựng truy vấn as-of-date — đóng góp khoa học phân biệt của đề tài —
  mà không phải chờ đóng toàn bộ chuỗi phiên bản.
- Phản ánh đúng thực tế pháp lý: một điều khoản không bị bãi bỏ thì đang có hiệu lực.

Rủi ro:

- Nếu closure hành vi lập pháp chưa đầy đủ, điều kiện (3) có thể sai. Rủi ro này có thật:
  8.166/38.827 hành vi có `effective_date: UNKNOWN`, nên không thể so sánh với cutoff.
  **Giảm thiểu bắt buộc:** nếu tồn tại bất kỳ hành vi nào nhắm tới điều khoản mà ngày
  hiệu lực `UNKNOWN`, giữ nguyên `UNKNOWN`, không được gán `OPEN_AS_OF_SNAPSHOT`.
- Người dùng có thể hiểu nhầm là "đã xác minh". Tầng generation phải luôn hiển thị kèm
  ngày cutoff của ảnh chụp.

## Phương án đã cân nhắc

- **Giữ nguyên và tăng cường review thủ công.** Bị loại: hàng đợi 2.003 dòng cần quyết
  định của người dùng cũng không thay đổi được kết quả, vì rào cản là điều kiện
  `KNOWN` ở cả hai biên chứ không phải thiếu người review.
- **Coi mọi biên kết thúc chưa biết là mở.** Bị loại: xóa mất phân biệt giữa "không có
  bằng chứng" và "có bằng chứng là chưa bị bãi bỏ", vi phạm nguyên tắc fail-closed.

## Bước xác minh

Chạy lại `labor-law-build-relation-intervals` và đo `normative_domain_relations`
so với baseline **7**.
