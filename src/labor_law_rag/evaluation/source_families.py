"""Đóng thêm family theo target gold; không gộp chỉ vì dùng chung nguồn xác minh."""

from __future__ import annotations

import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import cohort_sources, dataset
from .cohort_sources import canonical, digest, strict_json

_FAMILY_OUTPUTS = (
    "groups.jsonl",
    "query_roles.jsonl",
    "train_exclusions.jsonl",
    "gold_ledger.jsonl",
    "additional_edges.jsonl",
)
_PARENT_SNAPSHOTS = (
    "parent_manifest.json",
    "parent_groups.jsonl",
    "parent_train_exclusions.jsonl",
)


def derive_family_closure(groups, exclusions, labels, clauses, inventory, query_ids):
    """Giữ mọi liên kết cũ, chỉ thêm cạnh target có nhãn và lan exposure đã biết."""
    by_id = {row["query_id"]: row for row in exclusions}
    if (
        not by_id
        or len(by_id) != len(exclusions)
        or len(query_ids) != len(set(query_ids))
        or not set(query_ids) <= by_id.keys()
    ):
        raise ValueError("Inventory nguồn rỗng, trùng hoặc thiếu query")
    previous, seen_groups = {}, set()
    for group in groups:
        if (
            not group["record_ids"]
            or group["family_id"] in seen_groups
            or type(group["exposed"]) is not bool
        ):
            raise ValueError("Family cũ rỗng, trùng hoặc thiếu trạng thái exposure")
        seen_groups.add(group["family_id"])
        for rid in group["record_ids"]:
            if rid in previous or rid not in by_id or by_id[rid]["family_id"] != group["family_id"]:
                raise ValueError("Family cũ không phân hoạch đủ đúng nguồn")
            previous[rid] = group
    if previous.keys() != by_id.keys():
        raise ValueError("Family cũ thiếu record")
    if (
        not isinstance(inventory, dict)
        or type(inventory.get("complete")) is not bool
        or not isinstance(inventory.get("records"), list)
    ):
        raise ValueError("Inventory exposure sai schema")
    inventory_articles = defaultdict(list)
    inventory_spans = defaultdict(list)
    for index, row in enumerate(inventory["records"]):
        if row.get("role") not in {"TRAIN", "DEV", "TUNING", "MINING"}:
            raise ValueError("Inventory có role không hợp lệ")
        for article in row.get("article_keys", []):
            inventory_articles[article].append(index)
        for key in row.get("context_ids", []):
            if not isinstance(key, str) or not key.startswith("gold-span:"):
                continue
            match = re.fullmatch(r"gold-span:([a-f0-9]{64}):(\d+):(\d+)", key)
            if not match or int(match[2]) >= int(match[3]):
                raise ValueError("Inventory có source span không hợp lệ")
            inventory_spans[match[1]].append((int(match[2]), int(match[3]), index))
    union = dataset._DisjointSet(list(by_id))
    buckets = defaultdict(set)
    for group in groups:
        for rid in group["record_ids"][1:]:
            union.union(group["record_ids"][0], rid)
    for rid, row in by_id.items():
        for key in row["article_keys"]:
            buckets[key].add(rid)
    additions, ledger, gold_ids = defaultdict(set), [], set()
    fragments = defaultdict(set)
    for label in labels:
        rid = label["query_id"]
        if (
            rid in gold_ids
            or rid not in query_ids
            or label["case_checksum"] != by_id[rid]["case_checksum"]
        ):
            raise ValueError("Gold khác query/case checksum hoặc trùng ca")
        gold_ids.add(rid)
        target, proof = set(), set()
        for issue in label["issues"]:
            target.update(
                item["clause_id"]
                for branch in issue["alternative_evidence_sets"]
                for item in branch
            )
            for fact in issue["fact_requirements"]:
                target.update(fact["basis"])
                for branch in fact.get("branches", []):
                    target.update(branch["basis"])
            for check in issue["temporal_applicability_gold"]:
                target.add(check["candidate_clause_id"])
                proof.update(check["basis"])
        if not target or not target | proof <= clauses.keys():
            raise ValueError("Gold thiếu target hoặc căn cứ chưa grounding")
        task_keys = sorted(
            {clauses[key]["article_key"] for key in target if clauses[key]["article_key"]}
        )
        proof_keys = sorted(
            {clauses[key]["article_key"] for key in proof - target if clauses[key]["article_key"]}
            - set(task_keys)
        )
        fragment_keys = []
        for key in target:
            clause = clauses[key]
            if clause["article_key"] is not None:
                continue
            sha = clause["source"]["sha256"]
            start, end = clause["source_span"]["start"], clause["source_span"]["end"]
            if (
                not re.fullmatch(r"[a-f0-9]{64}", sha)
                or type(start) is not int
                or type(end) is not int
                or not 0 <= start < end
            ):
                raise ValueError("Target không có source span hợp lệ")
            fragments[sha].add((start, end, rid))
            fragment_keys.append(f"gold-span:{sha}:{start}:{end}")
        additions[rid].update(target | proof)
        ledger.append(
            {
                "query_id": rid,
                "target_article_keys": task_keys,
                "verification_only_article_keys": proof_keys,
                "unarticled_target_source_spans": sorted(set(fragment_keys)),
                "verification_source_urls": sorted(
                    {clauses[key]["source"]["source_url"] for key in target | proof}
                ),
                "source_urls_create_family_edges": False,
            }
        )
        for key in task_keys:
            buckets[key].add(rid)
    new_matches = defaultdict(list)
    edges = []
    for sha, spans in sorted(fragments.items()):
        frontier, right = None, -1
        for start, end, rid in sorted(spans):
            if frontier is not None and start < right and union.find(rid) != union.find(frontier):
                edges.append(
                    {
                        "left": frontier,
                        "right": rid,
                        "kind": "GOLD_TARGET_SOURCE_SPAN",
                        "source_sha256": sha,
                        "overlap": {"start": start, "end": min(right, end)},
                    }
                )
                union.union(frontier, rid)
            if start >= right or end > right:
                frontier, right = rid, end
            for left, stop, index in inventory_spans[sha]:
                if start < stop and left < end:
                    new_matches[rid].append(
                        {
                            "record_id": rid,
                            "inventory_index": index,
                            "role": inventory["records"][index]["role"],
                            "kind": "GOLD_TARGET_SOURCE_SPAN",
                            "source_sha256": sha,
                            "overlap": {"start": max(start, left), "end": min(end, stop)},
                        }
                    )
    for row in ledger:
        rid = row["query_id"]
        for key in row["target_article_keys"]:
            for other in sorted(buckets[key]):
                if union.find(rid) != union.find(other):
                    edges.append(
                        {
                            "left": rid,
                            "right": other,
                            "article_key": key,
                            "kind": "GOLD_TARGET_ARTICLE",
                        }
                    )
                    union.union(rid, other)
            for index in inventory_articles[key]:
                new_matches[rid].append(
                    {
                        "record_id": rid,
                        "inventory_index": index,
                        "role": inventory["records"][index]["role"],
                        "kind": "GOLD_TARGET_ARTICLE",
                        "article_key": key,
                    }
                )
    members, previous_groups = defaultdict(list), defaultdict(list)
    for rid in by_id:
        members[union.find(rid)].append(rid)
    for group in groups:
        previous_groups[union.find(group["record_ids"][0])].append(group)
    final_groups, assignments = [], {}
    for root, ids in members.items():
        ids.sort()
        family_id = "family:" + digest(canonical(ids))[:20]
        old = previous_groups[root]
        matches = [m for group in old for m in group["exposure_matches"]]
        matches += [m for rid in ids for m in new_matches[rid]]
        exposed = any(group["exposed"] for group in old) or bool(matches)
        final_groups.append(
            {
                "family_id": family_id,
                "record_ids": ids,
                "base_family_ids": sorted(g["family_id"] for g in old),
                "exposed": exposed,
                "exposure_matches": matches,
                "independence_status": "NOT_CERTIFIED",
            }
        )
        for rid in ids:
            assignments[rid] = (family_id, exposed)
    protected = []
    for row in exclusions:
        rid = row["query_id"]
        source_spans = {
            f"gold-span:{clauses[key]['source']['sha256']}:"
            f"{clauses[key]['source_span']['start']}:{clauses[key]['source_span']['end']}"
            for key in additions[rid]
        }
        protected.append(
            {
                **row,
                "family_id": assignments[rid][0],
                "article_keys": sorted(
                    set(row["article_keys"])
                    | {
                        clauses[key]["article_key"]
                        for key in additions[rid]
                        if clauses[key]["article_key"]
                    }
                ),
                "context_ids": sorted(set(row["context_ids"]) | source_spans),
            }
        )
    roles = [
        {
            "query_id": rid,
            "family_id": assignments[rid][0],
            "evaluation_role": "DEVELOPMENT_EXPOSED"
            if assignments[rid][1]
            else "NO_MATCH_DECLARED_INVENTORY",
            "previous_family_id": previous[rid]["family_id"],
            "previous_evaluation_role": "DEVELOPMENT_EXPOSED"
            if previous[rid]["exposed"]
            else "NO_MATCH_DECLARED_INVENTORY",
        }
        for rid in query_ids
    ]
    return {
        "groups.jsonl": sorted(final_groups, key=lambda row: row["family_id"]),
        "query_roles.jsonl": roles,
        "train_exclusions.jsonl": protected,
        "gold_ledger.jsonl": ledger,
        "additional_edges.jsonl": edges,
    }


def _checked(folder, kind, names):
    folder = Path(folder)
    paths = [folder, folder / "manifest.json", *(folder / name for name in names)]
    if any(path.is_symlink() or "baseline" in path.resolve().parts for path in paths):
        raise ValueError("Chỉ nhận artifact expand, không nhận symlink/baseline")
    raw = (folder / "manifest.json").read_bytes()
    manifest = strict_json(raw)
    if manifest.get("namespace") != "expand" or manifest.get("artifact_kind") != kind:
        raise ValueError("Artifact family khác namespace/kind")
    payloads = {}
    for name in names:
        content = (folder / name).read_bytes()
        if digest(content) != manifest["files_sha256"][name]:
            raise ValueError("Input family sai checksum")
        payloads[name] = content
    return manifest, digest(raw), payloads


def family_inputs(dataset_dir: Path, gold_dir: Path):
    """Chỉ đọc nguồn đã đóng băng; không tái tạo hoặc chứng nhận ngữ nghĩa gold."""
    source, source_hash, payloads = _checked(
        dataset_dir,
        "AUTO_SOURCE_EVIDENCE_COHORT",
        ("groups.jsonl", "train_exclusions.jsonl", "queries.jsonl", "exposure_inventory.json"),
    )
    gold, gold_hash, gold_payloads = _checked(
        gold_dir, "SOURCE_GROUNDED_GOLD_SUPPLEMENT", ("labels.jsonl", "clauses.json")
    )
    if gold["source_manifest_sha256"] != source_hash:
        raise ValueError("Gold không thuộc cohort cha")
    rows = lambda raw: [strict_json(line) for line in raw.splitlines()]
    args = (
        rows(payloads["groups.jsonl"]),
        rows(payloads["train_exclusions.jsonl"]),
        rows(gold_payloads["labels.jsonl"]),
        strict_json(gold_payloads["clauses.json"]),
        strict_json(payloads["exposure_inventory.json"]),
        [q["query_id"] for q in rows(payloads["queries.jsonl"])],
    )
    lineage = {
        "source_manifest_sha256": source_hash,
        "gold_manifest_sha256": gold_hash,
        "source_input_sha256": {name: digest(raw) for name, raw in payloads.items()},
        "gold_input_sha256": {name: digest(raw) for name, raw in gold_payloads.items()},
    }
    if len(args[-1]) != source["counts"]["queries"] or len(args[2]) != gold["counts"]["queries"]:
        raise ValueError("Số query/gold khác manifest")
    return args, lineage


def _statistics(args, outputs):
    roles = outputs["query_roles.jsonl"]
    return {
        "counts": {
            "records": len(args[1]),
            "families": len(outputs["groups.jsonl"]),
            "queries": len(roles),
            "gold_queries": len(args[2]),
            "selected_families": len({r["family_id"] for r in roles}),
            "additional_group_edges": len(outputs["additional_edges.jsonl"]),
            "newly_exposed_queries": sum(
                r["evaluation_role"] != r["previous_evaluation_role"] for r in roles
            ),
        },
        "evaluation_roles": dict(Counter(r["evaluation_role"] for r in roles)),
        "exposure_inventory_complete": args[4]["complete"],
    }


def _parent_data(manifest_raw, group_raw, exclusion_raw):
    manifest = strict_json(manifest_raw)
    if (
        not isinstance(manifest, dict)
        or manifest.get("namespace") != "expand"
        or manifest.get("artifact_kind") != "SOURCE_GOLD_FAMILY_AUDIT"
        or manifest.get("status") != "FAMILY_CLOSURE_AUDITED"
        or manifest.get("family_independence") != "NOT_CERTIFIED"
        or manifest.get("comprehensive_evaluation_ready") is not False
    ):
        raise ValueError("Parent không phải family audit chưa chứng nhận")
    payloads = {"groups.jsonl": group_raw, "train_exclusions.jsonl": exclusion_raw}
    hashes = manifest.get("files_sha256")
    if not isinstance(hashes, dict) or any(
        digest(raw) != hashes.get(name) for name, raw in payloads.items()
    ):
        raise ValueError("Snapshot parent sai checksum nội bộ")
    groups = [strict_json(line) for line in group_raw.splitlines()]
    exclusions = [strict_json(line) for line in exclusion_raw.splitlines()]
    return manifest, groups, exclusions


def _validate_parent_partition(
    source_groups, source_exclusions, query_ids, groups, exclusions, source_hash, parent
):
    if (
        not isinstance(query_ids, list)
        or any(not isinstance(rid, str) for rid in query_ids)
        or len(query_ids) != len(set(query_ids))
        or any(
            not isinstance(row, dict) or not isinstance(row.get("query_id"), str)
            for row in source_exclusions + exclusions
        )
        or any(not isinstance(group, dict) for group in groups)
    ):
        raise ValueError("Parent/source partition sai schema")
    source_by_id = {row["query_id"]: row for row in source_exclusions}
    parent_by_id = {row["query_id"]: row for row in exclusions}
    expected_ids = set(source_by_id)
    if (
        parent.get("source_manifest_sha256") != source_hash
        or len(source_by_id) != len(source_exclusions)
        or len(parent_by_id) != len(exclusions)
        or not set(query_ids) <= expected_ids
        or parent_by_id.keys() != expected_ids
    ):
        raise ValueError("Parent khác nguồn hoặc thiếu/trùng query")
    assigned, seen_groups = {}, set()
    for group in groups:
        family_id, record_ids = group.get("family_id"), group.get("record_ids")
        if (
            not isinstance(family_id, str)
            or not family_id
            or family_id in seen_groups
            or not isinstance(record_ids, list)
            or not record_ids
            or any(not isinstance(rid, str) for rid in record_ids)
            or type(group.get("exposed")) is not bool
            or not isinstance(group.get("exposure_matches"), list)
        ):
            raise ValueError("Parent partition sai schema")
        seen_groups.add(family_id)
        for rid in record_ids:
            if (
                rid in assigned
                or rid not in parent_by_id
                or parent_by_id[rid].get("family_id") != family_id
            ):
                raise ValueError("Parent partition không đầy đủ hoặc không khớp exclusions")
            assigned[rid] = group
    if assigned.keys() != expected_ids:
        raise ValueError("Parent partition bị thiếu record")
    source_assigned = set()
    for group in source_groups:
        record_ids = group.get("record_ids")
        if (
            not isinstance(record_ids, list)
            or not record_ids
            or type(group.get("exposed")) is not bool
            or any(rid not in expected_ids or rid in source_assigned for rid in record_ids)
        ):
            raise ValueError("SOURCE partition sai schema hoặc trùng record")
        source_assigned.update(record_ids)
        parent_families = {assigned[rid]["family_id"] for rid in record_ids}
        if len(parent_families) != 1:
            raise ValueError("Parent chia nhỏ một SOURCE family")
        parent_group = assigned[record_ids[0]]
        if group["exposed"] and not parent_group["exposed"]:
            raise ValueError("Parent hạ exposure của SOURCE family")
    if source_assigned != expected_ids:
        raise ValueError("SOURCE partition bị thiếu record")
    for rid, base in source_by_id.items():
        row = parent_by_id[rid]
        if row.get("case_checksum") != base.get("case_checksum") or row.get("role") != base.get(
            "role"
        ):
            raise ValueError("Parent đổi case checksum hoặc protected role")
        for key in ("article_keys", "context_ids"):
            base_values, parent_values = base.get(key), row.get(key)
            if (
                not isinstance(base_values, list)
                or not isinstance(parent_values, list)
                or any(not isinstance(value, str) for value in base_values + parent_values)
                or not set(base_values) <= set(parent_values)
            ):
                raise ValueError("Parent làm mất article/context protection")


def _load_parent_family(parent_dir, args, source_hash):
    parent, parent_hash, payloads = _checked(
        parent_dir, "SOURCE_GOLD_FAMILY_AUDIT", ("groups.jsonl", "train_exclusions.jsonl")
    )
    manifest_raw = (Path(parent_dir) / "manifest.json").read_bytes()
    if digest(manifest_raw) != parent_hash:
        raise ValueError("Parent manifest thay đổi khi đọc")
    parent, groups, exclusions = _parent_data(
        manifest_raw, payloads["groups.jsonl"], payloads["train_exclusions.jsonl"]
    )
    _validate_parent_partition(args[0], args[1], args[-1], groups, exclusions, source_hash, parent)
    snapshots = {
        "parent_manifest.json": manifest_raw,
        "parent_groups.jsonl": payloads["groups.jsonl"],
        "parent_train_exclusions.jsonl": payloads["train_exclusions.jsonl"],
    }
    return groups, exclusions, parent_hash, snapshots


def _derive_with_parent(args, groups, parent_exclusions):
    family_by_id = {rid: group["family_id"] for group in groups for rid in group["record_ids"]}
    base_exclusions = [{**row, "family_id": family_by_id[row["query_id"]]} for row in args[1]]
    closure_args = (groups, base_exclusions, *args[2:])
    outputs = derive_family_closure(*closure_args)
    parent_by_id = {row["query_id"]: row for row in parent_exclusions}
    for row in outputs["train_exclusions.jsonl"]:
        parent = parent_by_id[row["query_id"]]
        for key in ("article_keys", "context_ids"):
            row[key] = sorted(set(row[key]) | set(parent[key]))
    return closure_args, outputs


def build_family_audit(
    dataset_dir: Path, gold_dir: Path, output_dir: Path, *, parent_family_dir: Path | None = None
):
    """Audit toàn inventory trên Kaggle; không chạy model hoặc đổi query/cohort."""
    args, lineage = family_inputs(dataset_dir, gold_dir)
    snapshots = {}
    parent_hash = None
    parent_groups = parent_exclusions = None
    if parent_family_dir is not None:
        parent_groups, parent_exclusions, parent_hash, snapshots = _load_parent_family(
            parent_family_dir, args, lineage["source_manifest_sha256"]
        )
    if parent_groups is None:
        outputs = derive_family_closure(*args)
    else:
        args, outputs = _derive_with_parent(args, parent_groups, parent_exclusions)
    output = Path(output_dir)
    if output.is_symlink() or "baseline" in output.resolve().parts:
        raise ValueError("Output family phải thuộc expand")
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, rows in outputs.items():
        raw = b"".join(canonical(row) for row in rows)
        with (output / name).open("xb") as stream:
            stream.write(raw)
        files[name] = digest(raw)
    for name, raw in snapshots.items():
        with (output / name).open("xb") as stream:
            stream.write(raw)
        files[name] = digest(raw)
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "SOURCE_GOLD_FAMILY_AUDIT",
        "status": "FAMILY_CLOSURE_AUDITED",
        **lineage,
        "files_sha256": files,
        "code_sha256": digest(Path(__file__).read_bytes()),
        "dependency_sha256": {
            "dataset.py": digest(Path(dataset.__file__).read_bytes()),
            "cohort_sources.py": digest(Path(cohort_sources.__file__).read_bytes()),
        },
        **_statistics(args, outputs),
        "family_independence": "NOT_CERTIFIED",
        "manual_review_required": False,
        "comprehensive_evaluation_ready": False,
        "benchmark_executed": False,
        "grouping_scope": "PRESERVE_OLD_PARTITION_ADD_GOLD_TASK_TARGETS_ONLY",
        "responsible_person": "Trần Phúc Toàn",
    }
    if parent_hash is not None:
        manifest["parent_family_manifest_sha256"] = parent_hash
        manifest["parent_input_sha256"] = {
            "groups.jsonl": files["parent_groups.jsonl"],
            "train_exclusions.jsonl": files["parent_train_exclusions.jsonl"],
        }
    with (output / "manifest.json").open("xb") as stream:
        stream.write(canonical(manifest))
    return manifest


def verify_family_audit(output_dir: Path, dataset_dir: Path, gold_dir: Path):
    manifest, _hash, _ = _checked(output_dir, "SOURCE_GOLD_FAMILY_AUDIT", ())
    has_parent = "parent_family_manifest_sha256" in manifest or "parent_input_sha256" in manifest
    names = _FAMILY_OUTPUTS + (_PARENT_SNAPSHOTS if has_parent else ())
    manifest, _hash, payloads = _checked(output_dir, "SOURCE_GOLD_FAMILY_AUDIT", names)
    if set(manifest.get("files_sha256", {})) != set(names):
        raise ValueError("Manifest family thiếu hoặc thừa output")
    args, lineage = family_inputs(dataset_dir, gold_dir)
    parent_groups = parent_exclusions = None
    if has_parent:
        parent, groups, exclusions = _parent_data(
            payloads["parent_manifest.json"],
            payloads["parent_groups.jsonl"],
            payloads["parent_train_exclusions.jsonl"],
        )
        parent_hash = digest(payloads["parent_manifest.json"])
        parent_inputs = {
            "groups.jsonl": digest(payloads["parent_groups.jsonl"]),
            "train_exclusions.jsonl": digest(payloads["parent_train_exclusions.jsonl"]),
        }
        if (
            manifest.get("parent_family_manifest_sha256") != parent_hash
            or manifest.get("parent_input_sha256") != parent_inputs
        ):
            raise ValueError("Snapshot parent khác lineage family")
        _validate_parent_partition(
            args[0],
            args[1],
            args[-1],
            groups,
            exclusions,
            lineage["source_manifest_sha256"],
            parent,
        )
        parent_groups, parent_exclusions = groups, exclusions
    elif any(name in manifest.get("files_sha256", {}) for name in _PARENT_SNAPSHOTS):
        raise ValueError("Manifest family có snapshot parent nhưng thiếu lineage")
    if (
        any(manifest.get(key) != value for key, value in lineage.items())
        or manifest.get("code_sha256") != digest(Path(__file__).read_bytes())
        or manifest.get("comprehensive_evaluation_ready") is not False
        or manifest.get("family_independence") != "NOT_CERTIFIED"
    ):
        raise ValueError("Receipt family khác input/code hoặc tự nâng readiness")
    if parent_groups is None:
        expected = derive_family_closure(*args)
    else:
        args, expected = _derive_with_parent(args, parent_groups, parent_exclusions)
    if any(manifest.get(key) != value for key, value in _statistics(args, expected).items()):
        raise ValueError("Thống kê family khác closure đã tái tạo")
    if any(
        payloads[name] != b"".join(canonical(row) for row in expected[name])
        for name in _FAMILY_OUTPUTS
    ):
        raise ValueError("Không tái tạo được closure family")
    return {"valid": True, "queries": len(args[-1]), "records": len(args[1])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    result = (
        build_family_audit(args.dataset, args.gold_dir, args.output_dir)
        if args.action == "build"
        else verify_family_audit(args.output_dir, args.dataset, args.gold_dir)
    )
    print(canonical(result).decode().strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
