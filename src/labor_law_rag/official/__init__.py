"""Pipeline corpus và truy hồi từ dữ liệu chính thức của VBPL và Chính sách Online."""

from pathlib import Path

# Giữ tên mô-đun cũ cho lệnh python -m, import và các lượt chạy đã lưu.
_package_dir = Path(__file__).parent
__path__.extend(
    str(_package_dir / group)
    for group in (
        "corpus",
        "legal_relations",
        "dataset",
        "retrieval",
        "evidence_selection",
        "evaluation",
    )
)
