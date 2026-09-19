# Ánh xạ upstream sang `qa.v1`

**Điều chỉnh sau review:** allow-list interval phải tách theo unit. Danh sách `VERIFIED_BOUNDED*`/`OPEN_ENDED_VERIFIED` bên dưới áp dụng cho provision. `logical_units.py` nhánh relation sao chép trạng thái relation vào `temporal.legal_interval.verification_status`; interval bounded nhận `VERIFIED`/`VERIFIED_ACTION_BACKED_RELATION`. Fixture `relation_guidance` và test hồi quy kiểm tra cả hai trạng thái.

Relation open-ended chưa đáp ứng quy tắc chứng nhận mở khoảng v1: giữ từ chối và yêu cầu owner xác nhận ánh xạ, không đổi `VERIFIED` thành `OPEN_ENDED_VERIFIED`. Action vẫn xét effective date riêng.

Fixture `unknown_end_bound` cố ý giữ nguồn đủ điều kiện và chỉ làm interval chưa biết để cô lập ưu tiên TEMPORAL_UNCERTAIN. Đây là dữ liệu adapter mô phỏng, không tuyên bố upstream thực tế sẽ phát ra đúng tổ hợp eligibility này. `mixed_candidates` có unit nguồn UNKNOWN, không eligible và nội dung màu bìa không liên quan. `wrong_support_link` có reference trả lời trực tiếp, candidate sai đường amendment bị loại.

Nguồn kiểm kê: `src/labor_law_rag/chunking/logical_units.py` (hàm `_unit`, ba nhánh tạo unit, `_provenance`), `src/labor_law_rag/temporal/promotion.py`, `relation_intervals.py`, và `tests/integration/test_logical_units.py`. Không đọc artifact thật để dựng fixture.

| Trường đầu vào QA | Nguồn hiện có | Xử lý |
| --- | --- | --- |
| `unit_id`, `unit_type`, `source_entity_id`, `text_raw`, `retrieval_text`, `verification_status`, `normative_retrieval_eligible`, `snapshot_cutoff` | Cấp cao nhất của logical unit | Giữ nguyên, không nâng `UNKNOWN` thành verified. |
| `provenance.artifact_id`, `source_locator`, `official_source_url`, `artifact_sha256`, `source_span`, `content_origin` | `_provenance` từ artifact và entity | Sao chép khi có; URL có thể `null`, locator có thể thiếu ở candidate. Không bịa URL/locator. |
| `temporal.legal_interval` | Provision/relation có interval; action đặt `null` | Giữ `valid_from`, `valid_to`, bound states, verification status. |
| `temporal.closure_verified_through` | Nhánh provision open end của `logical_units.py` | Không dùng ngày vượt chứng nhận. |
| `temporal.event_date`, `effective_date`, `effective_date_bound_state` | Nhánh action | Dùng effective date cho thay đổi đã áp dụng, không ép action vào interval. |
| `normative_gold_eligible` | Logical unit ghi `false` | Giữ trong input fixture, không đưa vào evidence/response và không coi là nhãn gold. |
| `support_links` | Chưa có trên logical unit | Adapter tương lai phải ánh xạ quan hệ đã xác minh, không suy từ co-retrieval. |
| `evidence_id`, `citation_id`, `claim_id`, `answer`, `status` | Không có upstream | QA consumer tạo; giữ cross-reference chặt. |

Allow-list hiện dùng trong `validate.py` dựa trên giá trị mã nguồn có chứng cứ: version/action `VERIFIED_LEGISLATIVE_TRANSITION` trong `promotion.py`; relation `VERIFIED` hoặc `VERIFIED_ACTION_BACKED_RELATION` trong nhánh relation; interval `VERIFIED_BOUNDED`, `VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY`, `VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT`, `OPEN_ENDED_VERIFIED` trong `logical_units.py`. Mọi giá trị khác bị loại khỏi `ANSWERED` cho đến khi owner upstream kiểm tra. Việc version được giữ trong corpus dù `normative_retrieval_eligible=false`, và action không có interval, được kiểm bằng `test_logical_units.py`.

Fixture dùng ID `fixture:*`, text và `content_origin=SYNTHETIC` để không giả làm artifact chính thức. Payload chỉ giữ các trường upstream cần cho QA; không tự nhận là bản sao hoàn chỉnh của JSONL upstream. `source_locator` trong fixture trỏ vào nội dung mô phỏng, không phải đường dẫn pháp luật thật.
