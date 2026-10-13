"""Explicit synthetic v2 producers for tests (never a runtime v1 migration)."""

import copy

from labor_law_rag.generation.support import SUPPORT_POLICY, project_support


def bind_v2(context, packet):
    value = project_support(context, packet["query_plan"])
    packet.update(
        schema_version=2,
        support_policy=SUPPORT_POLICY,
        generator_context=value,
        support_obligations=copy.deepcopy(value["support_obligations"]),
        answer_requirements=copy.deepcopy(value["answer_requirements"]),
        temporal_source_receipts=[],
    )
    return value


def atomic_output(context):
    """Produce distinct source/role/segment claims for controlled test assertions."""
    claims, groups = [], []
    for obligation in context["support_obligations"]:
        if not obligation["eligible_evidence_ids"]:
            continue
        eid = obligation["eligible_evidence_ids"][0]
        row = next(e for e in context["evidence"] if e["evidence_id"] == eid)
        related = [
            r
            for r in context["answer_requirements"]
            if r["issue_id"] == obligation["issue_id"]
            and r["temporal_scope"] == obligation["temporal_scope"]
            and r["target"]["version_id"] == row["citation"]["version_id"]
        ]
        kinds = ["RULE"] + (
            ["APPLICATION"] if any(r["kind"] == "APPLICATION" for r in related) else []
        )
        for claim_type in kinds:
            cid, gid = f"c-{len(claims)}", f"g-{len(groups)}"
            reqs = [
                r for r in related if (r["kind"] == "APPLICATION") == (claim_type == "APPLICATION")
            ]
            facts = sorted({f for r in reqs for f in r["required_fact_ids"]})
            claims.append(
                {
                    "claim_id": cid,
                    "claim_type": claim_type,
                    "text": row["text"],
                    "evidence_ids": [eid],
                    "case_fact_ids": facts,
                    "issue_ids": [obligation["issue_id"]],
                    "depends_on": [],
                    "temporal_scope": copy.deepcopy(obligation["temporal_scope"]),
                    "obligation_ids": [obligation["obligation_id"]],
                    "support_group_ids": [gid],
                    "answer_requirement_ids": [r["requirement_id"] for r in reqs],
                    "temporal_assertion": None,
                }
            )
            groups.append(
                {
                    "group_id": gid,
                    "claim_id": cid,
                    "issue_id": obligation["issue_id"],
                    "required_role": obligation["required_role"],
                    "temporal_scope": copy.deepcopy(obligation["temporal_scope"]),
                    "evidence_ids": [eid],
                    "dependency_claim_ids": [],
                    "mode": "ATOMIC",
                }
            )
    return {
        "schema_version": 2,
        "claims": claims,
        "support_groups": groups,
        "abstain_reason_code": None,
    }
