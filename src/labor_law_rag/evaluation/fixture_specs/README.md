# Oracle fixture v1

`expected.jsonl` được viết độc lập với output pipeline. Case `fixture:legal_state` yêu cầu hai provision version tổng hợp, roles `DIRECT_RULE` và `GUIDANCE`, và một path incoming qua `fixture:e_guidance`. Case `fixture:unsupported_history` yêu cầu `UNSUPPORTED_PROFILE`; nó được báo `SKIPPED_UNSUPPORTED` ngoài mẫu số PASS nghiệp vụ.

Các tên `fixture:*`, text và URL `fixture://` chỉ là dữ liệu tổng hợp. Đổi expected để thử evaluator không được đổi packet consumer; đổi nội dung fixture phải tạo version output mới.
