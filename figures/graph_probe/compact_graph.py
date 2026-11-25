"""Doc graph_edges.jsonl dang stream, chi giu (edge_id, type, src, tgt, end_bound_state, normative_graph_eligible)."""

import json
import pickle
import sys
from collections import Counter

edges_path, nodes_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
E = []
with open(edges_path, encoding="utf-8") as fe:
    for line in fe:
        e = json.loads(line)
        E.append(
            (
                e["edge_id"],
                e["edge_type"],
                e["source_entity_type"],
                e["source_entity_id"],
                e["target_entity_type"],
                e["target_entity_id"],
                e.get("end_bound_state"),
                e.get("normative_graph_eligible"),
                e.get("relation_id"),
            )
        )
N = {}
with open(nodes_path, encoding="utf-8") as fn:
    for line in fn:
        n = json.loads(line)
        keep = {
            k: n.get(k)
            for k in (
                "entity_type",
                "official_number",
                "document_type",
                "title",
                "verification_status",
                "normative_graph_eligible",
            )
        }
        if n["entity_type"] == "PROVISION_IDENTITY" or n["entity_type"] == "PROVISION_VERSION":
            for k in (
                "path",
                "structural_path",
                "locator",
                "unit_kind",
                "provision_type",
                "document_id",
                "provision_identity_id",
                "valid_from",
                "valid_to",
                "end_bound_state",
            ):
                if k in n:
                    keep[k] = n[k]
        N[n["entity_id"]] = keep
with open(out, "wb") as fo:
    pickle.dump({"E": E, "N": N}, fo)
print(len(E), len(N), Counter(e[1] for e in E))
print(Counter(n["entity_type"] for n in N.values()))
