"""Kiểm kê mọi file trên đĩa, gồm hidden/ignored; không đọc nội dung credential."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def inventory(root: Path) -> list[dict]:
    """Liệt kê metadata theo filesystem, không dựa vào gitignore hoặc theo symlink."""
    rows = []
    for current, directories, files in os.walk(root, followlinks=False):
        directories[:] = sorted(name for name in directories if name != ".git")
        for name in sorted(
            files + [name for name in directories if (Path(current) / name).is_symlink()]
        ):
            path = Path(current) / name
            info = path.lstat()
            rows.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "bytes": info.st_size,
                    "symlink": path.is_symlink(),
                }
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    rows = inventory(root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({"root": str(root), "files": rows}, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {"root": str(root), "files": len(rows), "bytes": sum(row["bytes"] for row in rows)}
        )
    )


if __name__ == "__main__":
    main()
