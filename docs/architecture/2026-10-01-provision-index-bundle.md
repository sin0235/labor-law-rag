# Bundle index logical units cấp provision

## Phạm vi

Bundle này tạo metadata/exact-reference, BM25 và dense trên toàn bộ logical retrieval units
trong namespace `expand`. `PROVISION_VERSION` giữ nguyên từng unit theo provision version;
`LEGISLATIVE_ACTION` và `RELATION_SUMMARY` được giữ nếu có trong input. Không collapse theo Điều,
không loại record theo `normative_retrieval_eligible`, và không sửa `UNKNOWN`/`CONFLICT`.

Input được khóa bằng `run.json`, SHA-256 của `logical_retrieval_units.jsonl`, catalog SHA-256 và
`snapshot_cutoff`. Builder từ chối input B0 có trường window, ID `b0-window:*`, hoặc
`verification_status=B0_SOURCE_BOUND_CONTENT`. Chỉ nhận đầu ra mới dưới
`artifacts/indexes/expand/2026-09-04/c1/<run-id>` để các primitive không thể xóa thư mục nguồn,
đầu vào hoặc bundle B0 khi publish từng channel.

## Các pha dựng

`prepare_provision_indexes` tạo `metadata/` và `sparse/`, kiểm tra lineage, checksum, type/count,
và ghi `provision_manifest.json` với `status=PREPARED`. Ở pha này chưa có dense artifact.

`complete_provision_indexes` chỉ nhận bundle PREPARED có cùng source SHA, catalog SHA và model
revision. Nó dựng dense bằng BAAI/bge-m3 revision
`5617a9f61b028005a4858fdac845db406aefb181`, kiểm tra lại channel manifests/checksums và row/vector
mapping, xác nhận vector là float32 1024 chiều, hữu hạn, khác zero và đã chuẩn hóa L2. Sau đó nó
nạp exact, BM25 và dense retriever, chạy truy vấn nhỏ với mask một row, rồi mới cập nhật bundle
sang `status=SUCCEEDED`. Manifest ghi `embedding_dtype=float32`; cùng model revision khóa weights,
nhưng không khẳng định precision trùng với dense B0 FP16.

`build_provision_indexes` gọi lần lượt hai pha. CLI `labor-law-build-provision-indexes` mặc định
dựng đủ ba channel; `--prepare-only` và `--finalize-only` cho phép tách metadata/BM25 khỏi bước
dense tốn tài nguyên. Mỗi lần chuẩn bị cần một run directory mới. Finalize có thể tiếp tục bundle
PREPARED còn metadata/sparse hợp lệ và dense chưa xuất hiện; dense dở dang phải được giữ để kiểm
tra hoặc dùng run directory mới.

## Ý nghĩa trạng thái

`SUCCEEDED` chỉ xác nhận bundle content index và các channel chạy được trên row space hiện tại.
Manifest luôn ghi `scope=CONTENT_INDEX` và `normative_snapshot_status=NOT_CERTIFIED`; trạng thái
này không xác nhận C1, temporal eligibility cho một query, graph/evidence flow hay normative
readiness. Eligibility được mask khi truy vấn, sau bước temporal eligibility của caller.
