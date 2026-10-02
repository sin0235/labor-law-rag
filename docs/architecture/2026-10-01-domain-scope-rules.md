# Sửa rule domain và nối lại C1

Ngày: 01/10/2026. Namespace `expand`, snapshot `2026-09-04`; giữ ba cụm nghiên cứu và định nghĩa B0/C1/P1.

## Nguyên nhân và thay đổi

Sau lượt phân loại metadata đầu tiên còn 4.925 provision `UNKNOWN`. Rule nhận diện tiêu đề BHTN bỏ sót cách viết “Luật BHXH … về BHTN”; HDLD bỏ sót “lao động hợp đồng” và một số nghĩa vụ trả lương theo hợp đồng. Kế thừa domain phụ thuộc whitelist tiêu đề toàn văn bản nên bỏ sót child có ancestor đã được chứng minh ngay trong nội dung. Ngược lại, tên “Luật Việc làm” trong văn bản về chứng chỉ kỹ năng nghề và các từ chung như “hồ sơ” làm phát sinh nhãn BHTN sai.

Sửa tại `cross_document/domain_scope.py`: nhận diện các trường hợp cụ thể trên; chỉ kế thừa ngoài whitelist khi ancestor gần nhất có nội dung nguồn và một domain nhất quán; không vượt barrier ngoài scope. Chủ đề chứng chỉ kỹ năng nghề và tổ chức bộ máy được nhận diện riêng. Nội dung trực tiếp liên quan ba cụm được ưu tiên; không gán domain chỉ vì văn bản do Bộ LĐTBXH ban hành. Guard BHXH không được phủ quyết nhánh Luật BHYT chỉ do nhắc tên cơ quan BHXH.

Đây là sửa classifier truy hồi, không phải quyết định hiệu lực, promotion Action hay benchmark gold. Nội dung rỗng, tín hiệu chưa rõ và xung đột tiếp tục bị loại khỏi tập eligible; không yêu cầu review thủ công toàn bộ.

## Replay và bảo toàn quyết định

Đối chiếu toàn bộ 112.659 ID bằng hai replay: giữ reconstruction cũ để cô lập thay đổi rule và dùng reconstruction `official_metadata_2026-10-01` để nối consumer. Bảy output scope giữa hai replay cuối khớp byte-for-byte.

| Quyết định | Sau lượt metadata đầu | Sau sửa rule |
| --- | ---: | ---: |
| `OUT_OF_SCOPE` | 80.569 | 82.019 |
| `UNKNOWN` | 4.925 | 4.106 |
| Ba cụm trong scope | 27.165 | 26.534 |

Trong 4.106 `UNKNOWN`, có 3.842 provision có nội dung và 264 nút không có nội dung (231 nút cấu trúc, 33 Điều). Có 255 ID mới eligible và 886 ID bị loại khỏi tập eligible; 865 version thuộc nhóm bị loại từng có trong index C1 cũ. Không có chuyển `OUT_OF_SCOPE → UNKNOWN`. Việc giảm tổng trong scope phản ánh sửa false positive, không thu hẹp ba domain: 639 trong 741 dòng `BHTN → OUT_OF_SCOPE` thuộc chứng chỉ kỹ năng nghề, phần còn lại là quản lý điện tử, thanh tra và tài chính.

Promotion cũ khai báo checksum reconstruction trước lần sửa metadata, nên gate relation-interval chặn đúng khi ghép với reconstruction mới. Rebuild transitions và promotion bằng adjudication/queue đã đóng băng, không thêm review: 350 quyết định, 325 Action, 284 version và 578 interval giữ nguyên byte-for-byte; chỉ lineage của run được cập nhật theo input mới. Các artifact cũ và reviewer A/B được bảo toàn.

## Consumer và dense refresh

Chuỗi phụ thuộc được dựng bằng API hiện có, kiểm tra checksum ở mỗi stage; không sửa tay hash hoặc bỏ qua gate. Dense refresh dùng `unit_id` ổn định, kiểm tra source entity/type, tái sử dụng đúng nội dung window và giữ thứ tự row của target. Chỉ encode window mới hoặc đổi nội dung; ID bị loại không còn vector trong target. Giữ model BGE-M3 và reranker đã khóa, budget 100.

B0 đóng băng chưa được rebuild trong lượt sửa này. Trước khi dùng so sánh chính thức B0/C1 phải dựng B0 với cùng tập nguồn đã sửa; không áp filter provision của C1 vào windows cấp Điều của B0. Bundle C1 vẫn `NOT_CERTIFIED`; smoke retrieval không xác nhận QA cuối hoặc benchmark gold.

Kiểm chứng code trước nối bundle: 926 test toàn repository đạt; `ruff check .` và format các file code/test thay đổi đạt. Báo cáo diff đầy đủ và baseline 69 checksum được lưu dưới `tmp/scope_rules_fix_2026-10-01/` (artifact cục bộ, không commit dataset).

Chuỗi active dùng revision `scope_rules_current_v2_2026-10-01` dưới các stage `transitions`, `promotion`, `domain_scope`, `domain_relations`, `domain_boundary`, `relation_intervals` và `logical_units`. Logical units SHA `111f64123499630218e82136008939add37abc413036b2b26e68c5038747135c`: 26.203 unit, gồm 25.977 provision, 63 Action và 163 relation summary. So với bundle trước, thêm 255 provision, loại 865 provision và một relation summary; 25.948 unit chung giữ nguyên mọi field. Không có base provision ngoài scope trong logical mới.

Bundle `artifacts/indexes/expand/2026-09-04/c1/scope-rules-2026-10-01` có ba channel `SUCCEEDED`, SHA manifest `5c01b959a964839e3cd38f1da2be1f2ebfa2ec7e4575c56d1d736bc47bd879f5`. Dense gồm 26.212 vector, tái sử dụng 25.957 vector khớp byte-for-byte, encode 255 windows mới và loại 866 windows cũ. Vector float32, hữu hạn, L2 chuẩn hóa; row mapping phủ đủ 26.203 unit. Cả 15 file index nguồn và 69 file trong baseline bảo toàn đều giữ nguyên SHA. Lượt refresh dở khi phiên bị ngắt vẫn được giữ trong staging cũ, không được công bố làm bundle active.

Smoke applicability tại snapshot trên 26.203 unit không dùng policy ngoài: 9.852 `TRUE` (6.455 từ metadata chính thức, 3.397 từ interval), 11.958 `FALSE`, 4.393 `UNKNOWN`. Không có `MISSING_APPLICABILITY_POLICY`. Đây là kết quả temporal theo một query cụ thể, khác với 4.106 `UNKNOWN` domain của toàn corpus.

C1 default và ví dụ query đã chuyển sang bundle mới. Truy vấn thực về Điều 35 Bộ luật Lao động 45/2019/QH14 tại `2026-09-04` đạt `RETRIEVAL_COMPLETE` ở `RERANKER`: ba kênh mỗi kênh 100 hit, fusion 100 và reranker 100 candidate, applicability `AUTO_ORDINARY`; không hit nào vượt eligibility mask. Giữ đúng dense/reranker revision đã khóa. Thời gian CPU 182,63 giây. Sau query, 69 checksum bảo toàn vẫn khớp. Test C1 sau đổi default: 22/22; test scope và index: 63/63; Ruff toàn repository đạt.
