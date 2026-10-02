# Tách kiểm chứng nội dung nguồn khỏi lịch sử phiên bản

## Quyết định

`provision_version` có thể có `source_content_verification.status = SOURCE_CONTENT_VERIFIED` khi output cấu trúc đã xác minh khóa được manifest artifact chính thức, raw artifact hiện vẫn khớp checksum và byte size của manifest, locator và các chỉ số phần tử nguồn hợp lệ, và checksum nội dung version khớp text thực tế. `logical_retrieval_unit` chỉ chuyển proof này khi artifact, checksum nguồn, locator và `sha256(text_raw)` khớp; `content_hash` của unit vẫn là checksum riêng của retrieval text có header.

Trường `verification_status` hiện tại vẫn giữ trạng thái Action/chuyển tiếp, ví dụ `CANDIDATE_TRANSITION_UNRESOLVED`. Kiểm chứng nội dung chỉ xác nhận text trong artifact tại snapshot; nó không xác minh Action tạo hoặc chấm dứt version, không chứng minh nội dung giữ nguyên suốt interval và không quyết định applicability cho một câu hỏi.

Biên lấy từ metadata hiệu lực của văn bản mang `bound_scope = DOCUMENT`; logical unit giữ trường này trong `temporal.legal_interval`. Metadata đó mô tả biên của văn bản; C1 chỉ dùng version khi temporal gate và quyết định applicability đã review cho đúng mục tiêu đều cho phép.

## Tương thích và tái tạo

Run đếm riêng `SOURCE_CONTENT_VERIFIED` và `SOURCE_CONTENT_PROOF_ABSENT`; thiếu proof mới tự nó không khẳng định nội dung sai và không phủ nhận một đường xác minh chuyển tiếp độc lập đã `VERIFIED`. Version còn mang nhãn ứng viên chỉ qua gate C1 nếu proof nội dung hợp lệ cùng temporal gate và applicability đã review; interval một mình không đủ. Cần dựng lại reconstruction và consumer phụ thuộc từ cùng snapshot `expand`; không sửa artifact cũ tại chỗ, không thay đổi quyết định Action, interval, `normative_snapshot_status` hay nhãn gold.

## Đối soát replay ngày 2026-10-01

Replay tạo 110.702 base versions và 110.702 intervals; các trường cũ khớp output trước đó, ngoài `bound_scope` mới. 112.659 identities, 520 Actions và 2.038 relations giữ nguyên. Logical build tạo 26.814 units; các trường cũ khớp, ngoài proof tùy chọn và `bound_scope`. Có 26.526 version units mang proof mới; 61 version đã được xác minh qua transition nhưng chưa có proof mới vẫn đi theo đường `VERIFIED` hiện hữu.

Hai bộ đếm proof thể hiện việc có proof trong lineage, không phải điểm chất lượng, trạng thái gold hay số record lỗi. Việc vắng proof không phủ nhận trạng thái transition đã được xác minh; `SOURCE_CONTENT_VERIFIED` cũng không phải chứng nhận gold.

## Gate applicability và tái sử dụng consumer

`SOURCE_CONTENT_VERIFIED` không tự đặt applicability thành `TRUE`. Chính sách review `COMPLETE` phải bao phủ đúng version đích và toàn bộ cửa sổ lịch sử được yêu cầu; chỉ bao phủ các nhánh parser không đủ.

Chỉ tái sử dụng output consumer đã đóng băng khi projection các trường liên quan cũ/mới bằng nhau và mỗi checksum input của artifact cũ khớp manifest đã khai báo cho artifact đó; proof ledger phải bind hash input mới của output mới. Phép so sánh này không yêu cầu hash vật lý JSON cũ/mới bằng nhau. Việc tái sử dụng scope dựa trên identity, nội dung và ngày hiệu lực hiện hữu không đổi; giữ nguyên proof ledger và không lấy mẫu lại manual packet. `reuse_provision_indexes` đối chiếu chính xác giá trị thứ tự dòng, ID, `retrieval_text`, `content_hash`, catalog, snapshot và model pin; ma trận dense cùng mapping phải giống byte-for-byte. Không yêu cầu mọi chuỗi path trong catalog có cùng biểu diễn byte. Metadata và BM25 được dựng lại; manifest dense mới bind proof tái sử dụng. `NOT_CERTIFIED` giữ nguyên.
