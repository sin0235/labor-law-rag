"""Dựng cohort có coverage, binding nguồn và gate theo từng phép đánh giá."""

from __future__ import annotations

import argparse
import copy
import math
import random
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import NormalDist
from urllib.parse import parse_qs, urlsplit

from . import dataset as legacy
from .cohort_sources import (
    article_rows,
    canonical,
    checked_file,
    digest,
    load_source,
    normalized,
    strict_json,
)

_FILES = (
    "articles.jsonl",
    "units.jsonl",
    "edges.jsonl",
    "reference_ledger.jsonl",
    "queries.jsonl",
    "labels.jsonl",
    "records.jsonl",
    "groups.jsonl",
    "train_exclusions.jsonl",
    "mapping.json",
    "coverage.json",
    "build_config.json",
    "source_bindings.json",
    "inventory.json",
)
_DERIVED = {
    "scope_status",
    "topic",
    "rule_ids",
    "scope_evidence",
    "reason_codes",
    "metric_membership",
    "family_id",
    "disposition",
    "alias_of",
    "mapping_status",
    "evaluation_role",
}
_CAPABILITIES = (
    "article_retrieval",
    "source_qa",
    "evidence_span",
    "evidence_completeness",
    "temporal",
    "transition",
    "clarification",
)
_POWER = {
    "status": "NOT_ESTIMATED",
    "reason": "NO_INDEPENDENT_DEVELOPMENT_VARIANCE",
    "family_independence": "NOT_CERTIFIED",
}


def near_duplicate_pairs(texts: list[str]):
    """Jaccard char-trigram >= 0,90; prefix filter giữ đủ cặp đạt ngưỡng."""
    grams = [{text[i : i + 3] for i in range(max(1, len(text) - 2))} for text in texts]
    frequencies = Counter(token for tokens in grams for token in tokens)
    index = defaultdict(list)
    for i in sorted(range(len(texts)), key=lambda n: (len(grams[n]), n)):
        tokens = sorted(grams[i], key=lambda token: (frequencies[token], token))
        prefix = tokens[: len(tokens) - (9 * len(tokens) + 9) // 10 + 1]
        candidates = {j for token in prefix for j in index[token]}
        for j in sorted(candidates):
            if 10 * min(len(grams[i]), len(grams[j])) < 9 * max(len(grams[i]), len(grams[j])):
                continue
            union = grams[i] | grams[j]
            if union and 10 * len(grams[i] & grams[j]) >= 9 * len(union):
                yield min(i, j), max(i, j)
        for token in prefix:
            index[token].append(i)


def required_families(sigma: float, delta: float) -> int:
    """Sensitivity cho family means độc lập, alpha 0,0125 và power 80%."""
    if (
        isinstance(sigma, bool)
        or isinstance(delta, bool)
        or not math.isfinite(sigma)
        or not math.isfinite(delta)
        or sigma <= 0
        or delta <= 0
    ):
        raise ValueError("sigma và delta phải hữu hạn, dương")
    z = NormalDist().inv_cdf(1 - 0.0125 / 2) + NormalDist().inv_cdf(0.8)
    return math.ceil((z * sigma / delta) ** 2)


def _validate_config(config):
    if (
        not isinstance(config, dict)
        or config.get("schema_version") != 1
        or config.get("namespace") != "expand"
    ):
        raise ValueError("Config phải có schema_version=1, namespace=expand")
    allowed = {
        "schema_version",
        "namespace",
        "corpus_source_id",
        "sources",
        "scope",
        "sampling",
        "setting",
        "corpus",
        "training_inventory",
    }
    if set(config) - allowed:
        raise ValueError("Config có trường ngoài schema")
    sources = config.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("Config thiếu sources")
    ids = set()
    for source in sources:
        if not isinstance(source, dict):
            raise TypeError("Source sai schema")
        if set(source) - {
            "source_id",
            "format",
            "revision",
            "original_split",
            "questions",
            "laws",
            "contexts",
        }:
            raise ValueError("Source có trường ngoài schema")
        source_id = source.get("source_id")
        if (
            not isinstance(source_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", source_id)
            or source_id in ids
        ):
            raise ValueError("source_id không hợp lệ hoặc trùng")
        ids.add(source_id)
        if "contexts" in source and not isinstance(source["contexts"], dict):
            raise TypeError("Source contexts phải là object theo filename")
        if (
            source.get("format") not in {"alqac_2022", "vilegalexperts"}
            or not isinstance(source.get("revision"), str)
            or not source["revision"]
            or source.get("original_split") not in {"train", "dev", "test"}
        ):
            raise ValueError("Source thiếu format/revision/original_split hợp lệ")
    descriptors = [
        source[key] for source in sources for key in ("questions", "laws") if key in source
    ]
    descriptors += [
        descriptor for source in sources for descriptor in source.get("contexts", {}).values()
    ]
    descriptors += [config[key] for key in ("corpus", "training_inventory") if key in config]
    for descriptor in descriptors:
        if not isinstance(descriptor, dict) or set(descriptor) - {
            "path",
            "sha256",
            "source_url",
            "revision",
            "checked_at",
            "locator",
        }:
            raise ValueError("Descriptor có trường ngoài schema")
        if isinstance(descriptor, dict) and isinstance(descriptor.get("source_url"), str):
            url = urlsplit(descriptor["source_url"])
            if (
                url.username
                or url.password
                or {"token", "access_token", "api_key", "key", "authorization"}
                & {key.casefold() for key in parse_qs(url.query)}
            ):
                raise ValueError("Config nguồn không được chứa credential")
    if config.get("corpus_source_id") not in ids:
        raise ValueError("corpus_source_id không tồn tại")
    scope = config.get("scope")
    if (
        not isinstance(scope, dict)
        or not isinstance(scope.get("rules"), list)
        or not scope["rules"]
        or not isinstance(scope.get("discovery_instruments"), list)
        or any(not isinstance(x, str) or not x for x in scope["discovery_instruments"])
    ):
        raise ValueError("Config thiếu scope rules/discovery_instruments")
    rule_ids = set()
    for rule in scope["rules"]:
        if (
            not isinstance(rule, dict)
            or not isinstance(rule.get("id"), str)
            or not rule["id"]
            or rule["id"] in rule_ids
            or rule.get("decision") not in {"IN_SCOPE", "OUT_OF_SCOPE"}
            or not isinstance(rule.get("topic"), str)
            or not rule["topic"]
            or not isinstance(rule.get("pattern"), str)
            or not rule["pattern"]
            or not isinstance(rule.get("instruments"), list)
            or any(not isinstance(x, str) or not x for x in rule["instruments"])
        ):
            raise ValueError("Scope rule sai schema hoặc trùng ID")
        rule_ids.add(rule["id"])
        try:
            re.compile(rule["pattern"], re.IGNORECASE)
        except re.error as error:
            raise ValueError(f"Regex scope sai: {rule['id']}") from error
    if config.get("setting", "SNAPSHOT") not in {"SNAPSHOT", "COVERAGE_STUDY"}:
        raise ValueError("Setting không được hỗ trợ")
    sampling = config.get("sampling", {})
    if not isinstance(sampling, dict):
        raise TypeError("sampling sai schema")
    for key in ("seed", "max_families", "challenge_families"):
        if key in sampling and (type(sampling[key]) is not int or sampling[key] < 0):
            raise ValueError(f"sampling.{key} phải là số nguyên không âm")


def _scope(row, config):
    matches, evidence = [], []
    text = normalized(row["question"])
    for rule in config["scope"]["rules"]:
        match = re.search(rule["pattern"], text, re.IGNORECASE)
        if match and (
            not rule["instruments"]
            or not row["instrument_ids"]
            or set(rule["instruments"]) & set(row["instrument_ids"])
        ):
            matches.append(rule)
            evidence.append(
                {
                    "rule_id": rule["id"],
                    "field": "question",
                    "normalization": "NFC_CASEFOLD_WHITESPACE",
                    "start": match.start(),
                    "end": match.end(),
                    "text": match.group(),
                }
            )
    decisions = {rule["decision"] for rule in matches}
    row["rule_ids"] = sorted(rule["id"] for rule in matches)
    row["scope_evidence"] = evidence
    row["topic"] = min((rule["topic"] for rule in matches), default="UNRESOLVED")
    if len(decisions) > 1:
        return "CANDIDATE"
    if decisions:
        return "IN_SCOPE_BY_RULE" if decisions == {"IN_SCOPE"} else "OUT_OF_SCOPE_BY_RULE"
    if set(row["instrument_ids"]) & set(config["scope"]["discovery_instruments"]):
        return "CANDIDATE"
    return "NOT_SELECTED"


def _groups(records, inventory):
    ids = [row["record_id"] for row in records]
    disjoint = legacy._DisjointSet(ids)
    buckets = defaultdict(list)
    for row in records:
        rid = row["record_id"]
        if row["question"]:
            buckets[("EXACT_QUERY", normalized(row["question"]))].append(rid)
        for kind, values in (
            ("SOURCE_CONTEXT", row["context_ids"]),
            ("ARTICLE_FAMILY", row["article_keys"]),
        ):
            for value in values:
                buckets[(kind, value)].append(rid)
    edges = []
    for (kind, key), members in sorted(buckets.items()):
        for rid in members[1:]:
            disjoint.union(members[0], rid)
            edges.append({"kind": kind, "key": key, "left": members[0], "right": rid})
    texts = [normalized(row["question"]) for row in records]
    inventory_rows = inventory.get("records", [])
    external_texts = [normalized(row.get("question", "")) for row in inventory_rows]
    exposure_matches = defaultdict(list)
    nonempty = [(i, text) for i, text in enumerate(texts + external_texts) if text]
    for left, right in near_duplicate_pairs([text for _, text in nonempty]):
        i, j = nonempty[left][0], nonempty[right][0]
        if i < len(records) and j < len(records):
            disjoint.union(ids[i], ids[j])
            edges.append({"kind": "NEAR_DUPLICATE", "left": ids[i], "right": ids[j]})
        elif i < len(records):
            exposure_matches[ids[i]].append(
                {
                    "record_id": ids[i],
                    "inventory_index": j - len(records),
                    "role": inventory_rows[j - len(records)]["role"],
                    "kind": "NEAR_DUPLICATE",
                }
            )
    inventory_keys = defaultdict(list)
    for i, row in enumerate(inventory_rows):
        values = [
            ("RECORD_ID", row.get("record_id")),
            ("EXACT_QUERY", normalized(row.get("question", ""))),
        ]
        values += [("SOURCE_CONTEXT", v) for v in row.get("context_ids", [])]
        values += [("ARTICLE_FAMILY", v) for v in row.get("article_keys", [])]
        for kind, key in values:
            if key:
                inventory_keys[(kind, key)].append(i)
    for row in records:
        values = [("RECORD_ID", row["record_id"]), ("EXACT_QUERY", normalized(row["question"]))]
        values += [("SOURCE_CONTEXT", v) for v in row["context_ids"]]
        values += [("ARTICLE_FAMILY", v) for v in row["article_keys"]]
        for kind, key in values:
            for i in inventory_keys[(kind, key)]:
                exposure_matches[row["record_id"]].append(
                    {
                        "record_id": row["record_id"],
                        "inventory_index": i,
                        "role": inventory_rows[i]["role"],
                        "kind": kind,
                    }
                )
    members = defaultdict(list)
    for row in records:
        members[disjoint.find(row["record_id"])].append(row)
    groups = []
    for component in members.values():
        group_ids = sorted(row["record_id"] for row in component)
        family_id = "family:" + digest(canonical(group_ids))[:20]
        for row in component:
            row["family_id"] = family_id
        groups.append(
            {
                "family_id": family_id,
                "record_ids": group_ids,
                "exposed": any(exposure_matches[rid] for rid in group_ids),
                "exposure_matches": [match for rid in group_ids for match in exposure_matches[rid]],
                "article_keys": sorted({k for row in component for k in row["article_keys"]}),
                "context_ids": sorted({k for row in component for k in row["context_ids"]}),
                "independence_status": "NOT_CERTIFIED",
            }
        )
    return sorted(groups, key=lambda row: row["family_id"]), edges


def _labels_and_aliases(records, source_bindings):
    exact = defaultdict(list)
    for row in records:
        if row["disposition"] == "CONTINUE":
            # Chỉ đối chiếu nhãn khi bản nội dung nguồn thực sự tương đương.
            binding = sorted(
                canonical(source_bindings.get(key, {"unbound": key}))
                for key in row["corpus_binding_ids"]
            )
            exact[(normalized(row["question"]), tuple(binding))].append(row)
    for component in exact.values():
        for metric, field in (("QA", "references"), ("RETRIEVAL", "article_keys")):
            values = {
                canonical(sorted(normalized(v) for v in row[field]))
                for row in component
                if metric in row["metric_membership"]
            }
            if len(values) > 1:
                for row in component:
                    row["metric_membership"] = [m for m in row["metric_membership"] if m != metric]
                    row["reason_codes"].append(f"{metric}_LABEL_DISAGREEMENT")
        aliases = {}
        for row in sorted(
            component,
            key=lambda r: ({"test": 0, "dev": 1, "train": 2}[r["original_split"]], r["record_id"]),
        ):
            if not row["metric_membership"]:
                row["disposition"] = "QUARANTINED"
                continue
            signature = canonical(
                [
                    row["metric_membership"],
                    sorted(normalized(v) for v in row["references"])
                    if "QA" in row["metric_membership"]
                    else [],
                    row["article_keys"] if "RETRIEVAL" in row["metric_membership"] else [],
                ]
            )
            if signature in aliases:
                row["alias_of"] = aliases[signature]
                row["disposition"] = "ALIAS"
                row["reason_codes"].append("EXACT_EQUIVALENT_LABELS")
            else:
                aliases[signature] = row["record_id"]


def _sample(records, groups, config):
    by_family = defaultdict(list)
    for row in records:
        if row["disposition"] == "CONTINUE":
            by_family[row["family_id"]].append(row)
    strata = defaultdict(list)
    for family_id, rows in by_family.items():
        strata[min(row["topic"] for row in rows)].append(family_id)
    total = len(by_family)
    requested = config.get("sampling", {}).get("max_families", total)
    limit = min(requested, total)
    quotas = {
        topic: (limit * len(families) // total if total else 0)
        for topic, families in strata.items()
    }
    remainder = sorted(strata, key=lambda topic: (-(limit * len(strata[topic]) % total), topic))
    for topic in remainder[: limit - sum(quotas.values())]:
        quotas[topic] += 1
    rng = random.Random(config.get("sampling", {}).get("seed", 17))
    selected, statistics = set(), []
    for topic, families in sorted(strata.items()):
        shuffled = sorted(families)
        rng.shuffle(shuffled)
        selected.update(shuffled[: quotas[topic]])
        statistics.append(
            {
                "topic": topic,
                "population_families": len(families),
                "sampled_families": quotas[topic],
                "inclusion_probability": quotas[topic] / len(families),
            }
        )
    for row in records:
        if row["disposition"] == "CONTINUE" and row["family_id"] not in selected:
            row["disposition"] = "NOT_SELECTED"
            row["reason_codes"].append("FAMILY_NOT_SAMPLED")
    return {
        "seed": config.get("sampling", {}).get("seed", 17),
        "population_family_count": total,
        "selected_family_count": len(selected),
        "strata": statistics,
        "estimand": "MACRO_ON_FROZEN_SELECTED_QUERIES",
        "population_weighting_applied": False,
    }


def _facets(row):
    count = len(row["source_references"])
    facets = {
        "NO_REFERENCE"
        if count == 0
        else "SINGLE_REFERENCE"
        if count == 1
        else "MULTIPLE_REFERENCES",
        "TOPIC:" + row["topic"],
    }
    if len(row["instrument_ids"]) > 1:
        facets.add("MULTIPLE_INSTRUMENTS")
    text = normalized(row["question"])
    for name, pattern in (
        ("DATE_TEXT", r"\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\b(?:ngày|tháng|năm)\s+\d"),
        ("NEGATION_TEXT", r"\b(?:không|chưa|chẳng)\b"),
        ("CONDITION_TEXT", r"\b(?:nếu|trường hợp|ngoại trừ|điều kiện)\b"),
    ):
        if re.search(pattern, text):
            facets.add(name)
    return facets


def _derive(raw_records, corpus, config, source_bindings, inventory):
    records = [
        {k: copy.deepcopy(v) for k, v in row.items() if k not in _DERIVED} for row in raw_records
    ]
    corpus_hashes = {a["article_key"]: a["text_sha256"] for a in corpus}
    mapping = {}
    for row in records:
        row["reason_codes"] = list(row["label_issues"])
        row["evaluation_role"] = {
            "test": "ORIGINAL_TEST",
            "train": "TRAIN_DERIVED_EXPLORATORY",
            "dev": "DEV_DERIVED_EXPLORATORY",
        }[row["original_split"]]
        row["scope_status"] = _scope(row, config)
        row["metric_membership"] = []
        for metric, valid in (
            ("QA", bool(row["references"]) and "INVALID_QA_LABEL" not in row["label_issues"]),
            (
                "RETRIEVAL",
                bool(row["source_references"])
                and not {"INVALID_RETRIEVAL_LABEL", "DANGLING_SOURCE_REFERENCE"}
                & set(row["label_issues"]),
            ),
        ):
            if valid:
                row["metric_membership"].append(metric)
        for ref in row["source_references"]:
            mapping[ref["key"]] = (
                ref["article_key"]
                if ref["text_sha256"] is not None
                and corpus_hashes.get(ref["article_key"]) == ref["text_sha256"]
                else None
            )
        missing = any(mapping[ref["key"]] is None for ref in row["source_references"])
        row["mapping_status"] = "MISSING_OR_CONTENT_MISMATCH" if missing else "CONTENT_BOUND"
        bound = row["content_available"] and all(
            binding in source_bindings
            and source_bindings[binding]
            and all(corpus_hashes.get(k) == v for k, v in source_bindings[binding].items())
            for binding in row["corpus_binding_ids"]
        )
        if "INVALID_QUESTION" in row["label_issues"]:
            row["disposition"] = "QUARANTINED"
        elif row["scope_status"] in {"NOT_SELECTED", "OUT_OF_SCOPE_BY_RULE"}:
            row["disposition"] = "NOT_SELECTED"
            row["reason_codes"].append(row["scope_status"])
        elif row["scope_status"] == "CANDIDATE":
            row["disposition"] = "QUARANTINED"
            row["reason_codes"].append("UNRESOLVED_SCOPE")
        elif not row["content_available"] or not corpus:
            row["disposition"] = "QUARANTINED"
            row["reason_codes"].append("BLOCKED_CORPUS")
        elif config.get("setting", "SNAPSHOT") == "SNAPSHOT" and (
            not bound or (missing and "RETRIEVAL" in row["metric_membership"])
        ):
            row["disposition"] = "QUARANTINED"
            row["reason_codes"].append("BLOCKED_MAPPING")
        elif not row["metric_membership"]:
            row["disposition"] = "QUARANTINED"
            row["reason_codes"].append("NO_VALID_TASK_LABEL")
        else:
            row["disposition"] = "CONTINUE"
    groups, edges = _groups(records, inventory)
    exposed = {group["family_id"] for group in groups if group["exposed"]}
    for row in records:
        if row["family_id"] in exposed and row["disposition"] == "CONTINUE":
            row["disposition"] = "QUARANTINED"
            row["reason_codes"].append("EXPOSED_FAMILY")
    _labels_and_aliases(records, source_bindings)
    sampling = _sample(records, groups, config)
    selected = [row for row in records if row["disposition"] == "CONTINUE"]
    queries = [
        {"query_id": row["record_id"], "question": row["question"], "task_mode": "SNAPSHOT_QA"}
        for row in selected
    ]
    labels = [
        {
            "query_id": row["record_id"],
            "references": row["references"] if "QA" in row["metric_membership"] else [],
            "relevant_articles": [ref["key"] for ref in row["source_references"]]
            if "RETRIEVAL" in row["metric_membership"]
            else [],
            "metric_membership": row["metric_membership"],
        }
        for row in selected
    ]
    exclusions = []
    selected_groups = {row["family_id"] for row in selected}
    for group in groups:
        if group["family_id"] in selected_groups:
            exclusions.append({**group, "reason_code": "EVALUATION_FAMILY_PROTECTED"})
    for row in records:
        row["reason_codes"] = sorted(set(row["reason_codes"]))
    coverage = {
        "dispositions": dict(sorted(Counter(row["disposition"] for row in records).items())),
        "sources": {},
        "topics": {},
        "facets": {},
        "facet_status": "OBSERVABLE_FEATURES_NOT_REASONING_GOLD",
        "capabilities": {k: "NOT_MEASURED" for k in _CAPABILITIES},
    }
    for field, key in (("source_id", "sources"), ("topic", "topics")):
        for value in sorted({row[field] for row in records}):
            cohort = [row for row in records if row[field] == value]
            kept = [row for row in cohort if row["disposition"] == "CONTINUE"]
            keys = {ref["key"] for row in kept for ref in row["source_references"]}
            coverage[key][value] = {
                "records": len(cohort),
                "candidates": sum(
                    r["scope_status"] not in {"NOT_SELECTED", "OUT_OF_SCOPE_BY_RULE"}
                    for r in cohort
                ),
                "queries": len(kept),
                "families": len({r["family_id"] for r in kept}),
                "qa_labels": sum("QA" in r["metric_membership"] for r in kept),
                "retrieval_labels": sum("RETRIEVAL" in r["metric_membership"] for r in kept),
                "qa_labels_available": sum("QA" in r["metric_membership"] for r in cohort),
                "retrieval_labels_available": sum(
                    "RETRIEVAL" in r["metric_membership"] for r in cohort
                ),
                "reference_keys_total": len(keys),
                "reference_keys_mapped": sum(mapping[k] is not None for k in keys),
                "missing_reference_mappings": sum(
                    mapping[r["key"]] is None for row in kept for r in row["source_references"]
                ),
                "reason_counts": dict(
                    sorted(
                        Counter(reason for row in cohort for reason in row["reason_codes"]).items()
                    )
                ),
            }
    for metric, capability in (("QA", "source_qa"), ("RETRIEVAL", "article_retrieval")):
        if any(metric in row["metric_membership"] for row in selected):
            coverage["capabilities"][capability] = "SOURCE_LABELS_ONLY"
    for facet in sorted({f for row in records for f in _facets(row)}):
        members = [row for row in records if facet in _facets(row)]
        kept = [row for row in members if row["disposition"] == "CONTINUE"]
        coverage["facets"][facet] = {
            "records": len(members),
            "queries": len(kept),
            "families": len({row["family_id"] for row in kept}),
            "qa_labels": sum("QA" in row["metric_membership"] for row in kept),
            "retrieval_labels": sum("RETRIEVAL" in row["metric_membership"] for row in kept),
        }
    challenge_limit = config.get("sampling", {}).get("challenge_families", 0)
    remaining = {
        group["family_id"]: {
            facet
            for row in selected
            if row["family_id"] == group["family_id"]
            for facet in _facets(row)
        }
        for group in groups
        if group["family_id"] in selected_groups
    }
    challenge, covered = [], set()
    while remaining and len(challenge) < challenge_limit:
        chosen = min(remaining, key=lambda key: (-len(remaining[key] - covered), key))
        covered |= remaining.pop(chosen)
        challenge.append(chosen)
    coverage["challenge_subset"] = {"family_ids": challenge, "independent_observations_added": 0}
    return records, groups, edges, queries, labels, mapping, coverage, exclusions, sampling


def _inventory(config, base):
    if "training_inventory" not in config:
        return {"complete": False, "records": []}, None
    inventory, descriptor = checked_file(config["training_inventory"], base)
    if (
        not isinstance(inventory, dict)
        or inventory.get("schema_version") != 1
        or inventory.get("namespace") != "expand"
        or type(inventory.get("complete")) is not bool
        or not isinstance(inventory.get("records"), list)
    ):
        raise ValueError("Training inventory sai schema")
    for row in inventory["records"]:
        if (
            not isinstance(row, dict)
            or row.get("role") not in {"TRAIN", "DEV", "MINING", "TUNING"}
            or not any(
                row.get(key) for key in ("question", "record_id", "context_ids", "article_keys")
            )
        ):
            raise ValueError("Inventory thiếu role hoặc định danh exposure")
        if "question" in row and not isinstance(row["question"], str):
            raise ValueError("Question inventory sai kiểu")
        if "record_id" in row and (
            not isinstance(row["record_id"], str) or not row["record_id"].strip()
        ):
            raise ValueError("Record ID inventory sai kiểu")
        for key in ("context_ids", "article_keys"):
            if key in row and (
                not isinstance(row[key], list)
                or any(not isinstance(v, str) or not v for v in row[key])
            ):
                raise ValueError("Inventory context/article IDs sai kiểu")
    return inventory, descriptor


def _code_hashes():
    return {
        name: digest((Path(__file__).parent / name).read_bytes())
        for name in ("cohort.py", "cohort_sources.py", "dataset.py")
    }


def _jsonl(rows):
    return b"".join(canonical(row) for row in rows)


def _source_readiness(rows, info, config):
    if not info["inputs"]:
        return "BLOCKED_SOURCE"
    if any(row["disposition"] == "CONTINUE" for row in rows):
        return (
            "READY_COVERAGE_STUDY"
            if config.get("setting") == "COVERAGE_STUDY"
            else "READY_SNAPSHOT"
        )
    for reason in ("BLOCKED_CORPUS", "BLOCKED_MAPPING"):
        if any(reason in row["reason_codes"] for row in rows):
            return reason
    return "NO_SELECTED_QUERIES"


def build_cohort(config_path: Path, output_dir: Path) -> dict:
    """Xuất cohort mới; không đổi bộ cũ, gold hoặc pointer runtime."""
    config_path, output_dir = Path(config_path), Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(f"Không ghi đè output: {output_dir}")
    if "baseline" in output_dir.resolve().parts:
        raise ValueError("Chỉ ghi namespace expand")
    config = strict_json(config_path.read_bytes())
    _validate_config(config)
    loaded, sources, records, bindings = {}, {}, [], {}
    for spec in config["sources"]:
        source_id = spec["source_id"]
        try:
            source = load_source(spec, config_path.parent)
            loaded[source_id] = source
            records.extend(source["records"])
            bindings.update(source["corpora"])
            sources[source_id] = {
                "inputs": source["inputs"],
                "readiness": "SOURCE_VERIFIED",
                "context_errors": source["context_errors"],
            }
        except (OSError, ValueError, TypeError, KeyError) as error:
            sources[source_id] = {
                "inputs": [],
                "readiness": "BLOCKED_SOURCE",
                "reason": str(error),
                "declared_source": spec,
            }
    corpus = loaded.get(config["corpus_source_id"], {}).get("corpus", [])
    corpus_source = None
    if "corpus" in config:
        body, descriptor = checked_file(config["corpus"], config_path.parent)
        corpus = article_rows(body, descriptor)
        corpus_source = descriptor
    inventory, inventory_source = _inventory(config, config_path.parent)
    records.sort(key=lambda row: row["record_id"])
    derived = _derive(records, corpus, config, bindings, inventory)
    records, groups, group_edges, queries, labels, mapping, coverage, exclusions, sampling = derived
    for source_id, info in sources.items():
        rows = [row for row in records if row["source_id"] == source_id]
        info["readiness"] = _source_readiness(rows, info, config)
    units, edges = legacy._build_units(corpus)
    ledger = legacy._build_references(corpus, units, edges)
    payloads = {
        name: _jsonl(rows)
        for name, rows in (
            ("articles.jsonl", corpus),
            ("units.jsonl", units),
            ("edges.jsonl", edges),
            ("reference_ledger.jsonl", ledger),
            ("queries.jsonl", queries),
            ("labels.jsonl", labels),
            ("records.jsonl", records),
            ("groups.jsonl", [{"groups": groups, "edges": group_edges}]),
            ("train_exclusions.jsonl", exclusions),
        )
    }
    payloads.update(
        {
            "mapping.json": canonical(mapping),
            "coverage.json": canonical(coverage),
            "build_config.json": canonical(config),
            "source_bindings.json": canonical(bindings),
            "inventory.json": canonical(inventory),
        }
    )
    hashes = {name: digest(raw) for name, raw in payloads.items()}
    ready = bool(queries) and bool(corpus)
    readiness = (
        "READY_COVERAGE_STUDY" if config.get("setting") == "COVERAGE_STUDY" else "READY_SNAPSHOT"
    )
    manifest = {
        "schema_version": 2,
        "namespace": "expand",
        "dataset_kind": "EVALUATION_COHORT",
        "task_mode": "SNAPSHOT_QA",
        "status": "FROZEN_DATASET_VERIFIED" if ready else "COHORT_DEFINED",
        "scope": "SOURCE_LABEL_EVALUATION_NOT_NORMATIVE_CERTIFICATION",
        "setting": config.get("setting", "SNAPSHOT"),
        "corpus_snapshot_id": "expand:cohort:" + hashes["articles.jsonl"],
        "build_id": digest(canonical({"outputs": hashes, "code": _code_hashes()})),
        "code_sha256": _code_hashes(),
        "config_sha256": hashes["build_config.json"],
        "protocol_sha256": digest(legacy._protocol_path().read_bytes()),
        "sources": sources,
        "corpus_source": corpus_source,
        "inventory_source": inventory_source,
        "counts": {
            "records": len(records),
            "queries": len(queries),
            "labels": len(labels),
            "articles": len(corpus),
            "units": len(units),
            "edges": len(edges),
            "families": len(groups),
        },
        "run_readiness": {
            "B0": readiness if ready else "BLOCKED_COHORT",
            "C1": readiness if ready else "BLOCKED_COHORT",
            "P1": "INVENTORY_AUDITED" if inventory["complete"] else "BLOCKED_LEAKAGE",
        },
        "capabilities": coverage["capabilities"],
        "sampling": sampling,
        "power": _POWER,
        "exposure": {
            "inventory_complete": inventory["complete"],
            "source_train_records": sum(row["original_split"] == "train" for row in records),
            "unseen_pretraining": "UNKNOWN",
        },
        "output_sha256": hashes,
        "runtime_inputs": {
            name: hashes[name]
            for name in ("articles.jsonl", "units.jsonl", "edges.jsonl", "queries.jsonl")
        },
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=output_dir.parent))
    reserved = False
    try:
        for name, raw in payloads.items():
            (staging / name).write_bytes(raw)
        (staging / "manifest.json").write_bytes(canonical(manifest))
        verify_cohort(staging)
        # mkdir là reservation nguyên tử; rename đơn thuần có thể đè thư mục rỗng của job khác.
        output_dir.mkdir()
        reserved = True
        for name in (*_FILES, "manifest.json"):
            (staging / name).rename(output_dir / name)
    except BaseException:
        if reserved:
            shutil.rmtree(output_dir)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return manifest


def verify_cohort(output_dir: Path, *, require_ready: bool = False) -> dict:
    """Kiểm payload và tái lập quyết định từ nhãn nguồn đã giữ trong records."""
    root = Path(output_dir)
    if root.is_symlink() or (root / "manifest.json").is_symlink():
        raise ValueError("Dataset không được là symlink")
    manifest = strict_json((root / "manifest.json").read_bytes())
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 2
        or manifest.get("namespace") != "expand"
        or manifest.get("dataset_kind") != "EVALUATION_COHORT"
        or manifest.get("task_mode") != "SNAPSHOT_QA"
        or manifest.get("benchmark_executed") is not False
        or manifest.get("responsible_person") != "Trần Phúc Toàn"
    ):
        raise ValueError("Manifest cohort sai schema/scope")
    if manifest.get("code_sha256") != _code_hashes() or manifest.get("protocol_sha256") != digest(
        legacy._protocol_path().read_bytes()
    ):
        raise ValueError("Code hoặc protocol khác hash đã khóa")
    if set(manifest.get("output_sha256", {})) != set(_FILES):
        raise ValueError("Manifest thiếu output hash")
    contents = {}
    for name in _FILES:
        path = root / name
        if path.is_symlink():
            raise ValueError("Output không được là symlink")
        raw = path.read_bytes()
        if digest(raw) != manifest["output_sha256"][name]:
            raise ValueError(f"Output checksum/hash không khớp: {name}")
        contents[name] = (
            [strict_json(line) for line in raw.splitlines()]
            if name.endswith("jsonl")
            else strict_json(raw)
        )
    config = contents["build_config.json"]
    _validate_config(config)
    corpus = contents["articles.jsonl"]
    for row in corpus:
        if digest(row["text"].encode()) != row["text_sha256"]:
            raise ValueError("Hash nội dung Điều không khớp")
    units, edges = legacy._build_units(corpus)
    ledger = legacy._build_references(corpus, units, edges)
    if units != contents["units.jsonl"] or edges != contents["edges.jsonl"]:
        raise ValueError("Span/cấu trúc corpus không khớp")
    if ledger != contents["reference_ledger.jsonl"]:
        raise ValueError("Reference ledger không khớp")
    result = _derive(
        contents["records.jsonl"],
        corpus,
        config,
        contents["source_bindings.json"],
        contents["inventory.json"],
    )
    records, groups, group_edges, queries, labels, mapping, coverage, exclusions, sampling = result
    expected = {
        "records.jsonl": records,
        "groups.jsonl": [{"groups": groups, "edges": group_edges}],
        "queries.jsonl": queries,
        "labels.jsonl": labels,
        "mapping.json": mapping,
        "coverage.json": coverage,
        "train_exclusions.jsonl": exclusions,
    }
    if any(contents[name] != value for name, value in expected.items()):
        raise ValueError("Cohort/membership/mapping/ledger khác quyết định đã khóa")
    counts = {
        "records": len(records),
        "queries": len(queries),
        "labels": len(labels),
        "articles": len(corpus),
        "units": len(units),
        "edges": len(edges),
        "families": len(groups),
    }
    if (
        manifest.get("counts") != counts
        or manifest.get("sampling") != sampling
        or manifest.get("capabilities") != coverage["capabilities"]
    ):
        raise ValueError("Counts/coverage/sampling manifest không khớp")
    ready = bool(queries) and bool(corpus)
    if manifest.get("status") != ("FROZEN_DATASET_VERIFIED" if ready else "COHORT_DEFINED"):
        raise ValueError("Trạng thái cohort không khớp")
    readiness = (
        "READY_COVERAGE_STUDY" if config.get("setting") == "COVERAGE_STUDY" else "READY_SNAPSHOT"
    )
    expected_readiness = {
        "B0": readiness if ready else "BLOCKED_COHORT",
        "C1": readiness if ready else "BLOCKED_COHORT",
        "P1": "INVENTORY_AUDITED" if contents["inventory.json"]["complete"] else "BLOCKED_LEAKAGE",
    }
    if manifest.get("run_readiness") != expected_readiness:
        raise ValueError("Readiness khác inventory/setting đã khóa")
    if (
        manifest.get("setting") != config.get("setting", "SNAPSHOT")
        or manifest.get("scope") != "SOURCE_LABEL_EVALUATION_NOT_NORMATIVE_CERTIFICATION"
        or manifest.get("corpus_snapshot_id")
        != "expand:cohort:" + manifest["output_sha256"]["articles.jsonl"]
        or manifest.get("power") != _POWER
        or manifest.get("exposure")
        != {
            "inventory_complete": contents["inventory.json"]["complete"],
            "source_train_records": sum(row["original_split"] == "train" for row in records),
            "unseen_pretraining": "UNKNOWN",
        }
    ):
        raise ValueError("Setting/scope/lineage/power/exposure khác dữ liệu đã khóa")
    sources = manifest.get("sources", {})
    if set(sources) != {source["source_id"] for source in config["sources"]}:
        raise ValueError("Sources khác config đã khóa")
    for source_id, info in sources.items():
        rows = [row for row in records if row["source_id"] == source_id]
        if info.get("readiness") != _source_readiness(rows, info, config):
            raise ValueError("Readiness nguồn khác record đã khóa")
    if require_ready and not ready:
        raise ValueError("Cohort chưa sẵn sàng chạy/chấm")
    runtime_names = {"articles.jsonl", "units.jsonl", "edges.jsonl", "queries.jsonl"}
    if manifest.get("runtime_inputs") != {
        name: manifest["output_sha256"][name] for name in runtime_names
    }:
        raise ValueError("Runtime inputs lẫn metadata gold hoặc sai hash")
    if manifest.get("config_sha256") != manifest["output_sha256"]["build_config.json"]:
        raise ValueError("Hash config không khớp")
    if manifest.get("build_id") != digest(
        canonical({"outputs": manifest["output_sha256"], "code": _code_hashes()})
    ):
        raise ValueError("build_id không khớp")
    return {"valid": True, "counts": counts, "run_readiness": manifest["run_readiness"]}


def main(argv=None) -> int:
    """CLI build/verify cohort schema 2 trong namespace expand."""
    parser = argparse.ArgumentParser(description="Dựng cohort đánh giá có provenance và coverage.")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--config", type=Path, required=True)
    build.add_argument("--output-dir", type=Path, required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("dataset_dir", type=Path)
    verify.add_argument("--require-ready", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = (
            build_cohort(args.config, args.output_dir)
            if args.command == "build"
            else verify_cohort(args.dataset_dir, require_ready=args.require_ready)
        )
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Lỗi cohort: {error}", file=sys.stderr)
        return 2
    print(canonical(result).decode(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
