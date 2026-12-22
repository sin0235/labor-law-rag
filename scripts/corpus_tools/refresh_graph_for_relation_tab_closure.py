"""Làm mới graph C1 v49 theo logical units v50 (chứng nhận đóng), không chạy lại materialize.

Materialize chép nguyên văn `unit.temporal` vào `source_temporal` và `unit.content_hash` vào
`retrieval_content_hash` của node PROVISION_VERSION (đã kiểm: 25.623/25.623 node v49 khớp unit v49).
Phương án B chỉ đổi các trường đó ở 3.910 unit. Edge quan hệ chỉ dùng temporal của unit qua
`closure_verified_through` và blocker; script dừng nếu có edge quan hệ nguồn từ version đã vá hoặc nếu
node chưa vá lệch unit. Graph v49 không có đủ lineage stage để materialize lại trong gói dữ liệu, nên đây
là bản làm mới có kiểm chứng, không phải chạy lại builder. Manifest graph cũng thay hai mục input_hashes
(units, run.json) bằng sha v50 và giữ sha v49 trong `relation_tab_closure_refresh.replaced_input_hashes_v49`.
"""

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

DUMP = {"sort_keys": True, "separators": (",", ":"), "ensure_ascii": False}
KEEP = (
    "graph_edges.jsonl",
    "adjacency_by_source.jsonl",
    "adjacency_by_target.jsonl",
    "rejected_and_unresolved_ledger.jsonl",
)


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def refresh(
    graph_dir, old_units, new_units, output_dir, manifest_key="relation_tab_closure_refresh"
):
    graph_dir, output_dir = Path(graph_dir), Path(output_dir)
    old_units, new_units = Path(old_units), Path(new_units)
    manifest = json.loads((graph_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest["logical_units_sha256"] != sha_file(old_units):
        raise ValueError("graph v49 không gắn với units v49 đã đưa vào")
    for name, digest in manifest["output_sha256"].items():
        if sha_file(graph_dir / name) != digest:
            raise ValueError(f"graph lệch checksum: {name}")
    old = {}
    for line in old_units.open(encoding="utf-8"):
        unit = json.loads(line)
        old[unit["unit_id"]] = line
    patched = {}  # source_entity_id -> unit v50
    unchanged = {}
    for line in new_units.open(encoding="utf-8"):
        unit = json.loads(line)
        if unit["unit_type"] != "PROVISION_VERSION":
            continue
        (patched if old[unit["unit_id"]] != line else unchanged)[unit["source_entity_id"]] = unit
    for line in (graph_dir / "graph_edges.jsonl").open(encoding="utf-8"):
        edge = json.loads(line)
        # Edge tham chiếu Điều/Khoản (end_bound NOT_APPLICABLE) không đọc temporal của unit.
        if edge.get("end_bound_state") in {"KNOWN", "OPEN_ENDED_VERIFIED"} and (
            edge.get("source_version_id") in patched
        ):
            raise ValueError("edge quan hệ nguồn từ version đã vá: cần materialize lại")
    output_dir.mkdir(parents=True)
    counts = {"patched": 0, "unchanged_checked": 0, "no_unit": 0}
    with (
        (graph_dir / "graph_nodes.jsonl").open(encoding="utf-8") as source,
        (output_dir / "graph_nodes.jsonl").open("w", encoding="utf-8") as target,
    ):
        for line in source:
            node = json.loads(line)
            unit = None
            if node.get("entity_type") == "PROVISION_VERSION":
                unit = patched.get(node["entity_id"]) or unchanged.get(node["entity_id"])
            if unit is None:
                counts["no_unit"] += node.get("entity_type") == "PROVISION_VERSION"
                target.write(line)
                continue
            if node["entity_id"] in patched:
                node["source_temporal"] = unit["temporal"]
                node["retrieval_content_hash"] = unit["content_hash"]
                counts["patched"] += 1
            elif (
                node["source_temporal"] != unit["temporal"]
                or node["retrieval_content_hash"] != unit["content_hash"]
            ):
                raise ValueError(f"node chưa vá lệch unit: {node['entity_id']}")
            else:
                counts["unchanged_checked"] += 1
            target.write(json.dumps(node, **DUMP) + "\n")
    if counts["patched"] != len(patched):
        raise ValueError("không đủ node cho các unit đã vá")
    for name in KEEP:
        shutil.copyfile(graph_dir / name, output_dir / name)
    manifest["logical_units_sha256"] = sha_file(new_units)
    # GraphStore.load đối chiếu input_hashes với file thật: units và run.json của v50 phải thay mục v49.
    replaced = {}
    for suffix, old_path, new_path in (
        ("logical_units/logical_retrieval_units.jsonl", old_units, new_units),
        ("logical_units/run.json", old_units.parent / "run.json", new_units.parent / "run.json"),
    ):
        keys = [k for k in manifest["input_hashes"] if k.endswith("/" + suffix)]
        if len(keys) != 1 or manifest["input_hashes"][keys[0]] != sha_file(old_path):
            raise ValueError(f"input_hashes không có đúng một mục v49 cho {suffix}")
        replaced[keys[0]] = manifest["input_hashes"][keys[0]]
        manifest["input_hashes"][keys[0]] = sha_file(new_path)
    manifest["output_sha256"]["graph_nodes.jsonl"] = sha_file(output_dir / "graph_nodes.jsonl")
    manifest[manifest_key] = {
        "input_graph_manifest_sha256": sha_file(graph_dir / "manifest.json"),
        "input_units_sha256": sha_file(old_units),
        "replaced_input_hashes_v49": replaced,
        "output_units_sha256": sha_file(new_units),
        "script_sha256": sha_file(__file__),
        "nodes_patched": counts["patched"],
        "nodes_unchanged_checked": counts["unchanged_checked"],
        "refreshed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "responsible_person": "Trần Phúc Toàn",
    }
    text = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    for name in ("manifest.json", "run.json"):
        (output_dir / name).write_text(text, encoding="utf-8")
    return manifest[manifest_key]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph-dir", required=True)
    parser.add_argument("--old-units", required=True)
    parser.add_argument("--new-units", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--manifest-key",
        default="relation_tab_closure_refresh",
        help="khóa lineage trong manifest graph; overlay khác v50 (vd v51) đặt tên riêng",
    )
    args = parser.parse_args()
    result = refresh(
        args.graph_dir, args.old_units, args.new_units, args.output_dir, args.manifest_key
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
