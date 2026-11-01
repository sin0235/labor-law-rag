"""Create a local, reviewable M1 source/fixture bundle without Git or network access."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

SOURCE_SUFFIXES = {".py", ".md", ".json", ".jsonl"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def create_bundle(output: Path, fixtures: Path) -> dict:
    root = Path(__file__).resolve().parents[3]
    output = Path(output).resolve()
    fixtures = Path(fixtures).resolve()
    if not output.is_relative_to(root) or not fixtures.is_relative_to(root):
        raise ValueError("bundle and fixtures must stay inside the project")
    if not fixtures.is_dir():
        raise ValueError("fixture input directory does not exist")
    selected = [root / "KE_HOACH_GRAPH_EVIDENCE_EVALUATION.md"]
    selected += [
        root / "src" / "labor_law_rag" / "retrieval" / name
        for name in ("__init__.py", "graph.py", "evidence.py", "snapshot_validation.py")
    ]
    evaluation = root / "src" / "labor_law_rag" / "evaluation"
    selected += [
        path
        for path in evaluation.rglob("*")
        if path.is_file() and path.suffix in SOURCE_SUFFIXES and "__pycache__" not in path.parts
    ]
    selected += [path for path in fixtures.rglob("*") if path.is_file()]
    files: dict[str, bytes] = {}
    for path in selected:
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or resolved == output or not resolved.is_file():
            raise ValueError(f"invalid bundle member: {path}")
        name = resolved.relative_to(root).as_posix()
        files[name] = resolved.read_bytes()
    manifest = {
        "schema_version": "graph-evidence.local-handoff.v1",
        "scope": "M1 source, independent expected labels, synthetic fixture inputs",
        "git_or_network_used": False,
        "files": {name: _sha256(data) for name, data in sorted(files.items())},
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    sidecar = output.with_name(output.name + ".sha256")
    if output.exists() or sidecar.exists():
        raise FileExistsError(f"bundle already exists: {output}")
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for name, data in sorted({**files, "HANDOFF_MANIFEST.json": manifest_bytes}.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            bundle.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    digest = _sha256(output.read_bytes())
    sidecar.write_text(f"{digest}  {output.name}\n", encoding="utf-8")
    return {
        "bundle": str(output),
        "sha256": digest,
        "file_count": len(files),
        "sha256_file": str(sidecar),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(create_bundle(args.output, args.fixtures), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
