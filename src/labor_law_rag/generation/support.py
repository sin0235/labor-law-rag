"""Server-owned C1 support obligations; model output cannot redefine completeness."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import date, timedelta
from itertools import pairwise

from labor_law_rag.indexing.metadata import normalize_reference_key

SUPPORT_POLICY = "c1-support-obligations-v2"
REQUIREMENT_POLICY = "c1-answer-requirements-v1"
V2_FIELDS = {"support_obligations", "answer_requirements", "temporal_sources"}


class SupportContractError(ValueError):
    """Invalid server contract, projection or generated support binding."""

    def __init__(self, message, *, stage="CLAIM_BINDING"):
        super().__init__(message)
        self.stage = stage


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


def exact(value, keys, field):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise SupportContractError(f"{field}: invalid exact schema", stage="CLAIM_SCHEMA")


def ids(value, field):
    if (
        not isinstance(value, list)
        or any(not isinstance(x, str) or not x.strip() for x in value)
        or len(value) != len(set(value))
    ):
        raise SupportContractError(f"{field}: invalid IDs")
    return value


def iso(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise SupportContractError("invalid ISO date")
    return value


def scope(value):
    if not isinstance(value, dict):
        raise SupportContractError("invalid temporal scope")
    if value.get("kind") == "POINT":
        exact(value, {"kind", "legal_as_of"}, "scope")
        iso(value["legal_as_of"])
    else:
        exact(value, {"kind", "start_inclusive", "end_exclusive"}, "scope")
        if value["kind"] != "INTERVAL" or iso(value["start_inclusive"]) >= iso(
            value["end_exclusive"]
        ):
            raise SupportContractError("invalid interval scope")
    return value


def span(value, text):
    exact(value, {"start", "end", "text"}, "span")
    if (
        type(value["start"]) is not int
        or type(value["end"]) is not int
        or not 0 <= value["start"] < value["end"] <= len(text)
        or text[value["start"] : value["end"]] != value["text"]
    ):
        raise SupportContractError("span does not match source")


def target(value):
    exact(value, {"document_number", "provision_path", "version_id"}, "target")
    ids(value["provision_path"], "target path")
    for field in ("document_number", "version_id"):
        if value[field] is not None and (
            not isinstance(value[field], str) or not value[field].strip()
        ):
            raise SupportContractError("invalid target identity")


def _statutory_boundary_subject(text, match):
    """Contract and permit validity asks for a rule, not a source's commencement."""
    validity_subject = r"hợp đồng|thỏa ước|thoả ước|thỏa thuận|thoả thuận|giấy phép|giấy chứng nhận"
    effect = re.search(r"hiệu lực", match.group(), re.IGNORECASE)
    subject_end = match.start() + effect.start() if effect else match.start()
    subjects = list(
        re.finditer(
            rf"(?P<validity>{validity_subject})|"
            r"\b(?:điều\s+\d+|khoản\s+\d+|bộ luật|luật|nghị định|thông tư|văn bản)\b",
            text[:subject_end],
            re.IGNORECASE,
        )
    )
    # An instrument mentioned as a provision's topic is not its effective-date subject.
    subjects = [
        s
        for s in subjects
        if not (s.group("validity") and re.search(r"\bvề\s*$", text[: s.start()], re.IGNORECASE))
    ]
    suffix = text[match.end() :]
    if re.match(rf"\s+của\s+(?:{validity_subject})\b", suffix, re.IGNORECASE):
        return False
    return not subjects or subjects[-1].group("validity") is None


def _request_spans(source):
    """Separate coordinated asks, keeping reference/noun lists together."""
    text, cursor = source["text"], 0
    bounds = []
    for connector in re.finditer(r"\s+(?:và|and|cũng như)\s+|[,;?]\s*", text, re.IGNORECASE):
        left = text[cursor : connector.start()]
        # An imperative before a comma may govern the whole reference list
        # ("Liệt kê ngày có hiệu lực của Điều 1, Điều 2").
        if connector.group().startswith(",") and not re.search(
            r"\b(?:gì|nào|ai|bao nhiêu|bao lâu|ra sao)\b", left, re.IGNORECASE
        ):
            continue
        if text[connector.end() :].strip() and re.search(
            r"\b(?:gì|nào|ai|bao nhiêu|bao lâu|ra sao|tóm tắt|giải thích|liệt kê|"
            r"rule content|effective start|effective end)\b",
            left,
            re.IGNORECASE,
        ):
            bounds.append((cursor, connector.start()))
            cursor = connector.end()
    bounds.append((cursor, len(text)))
    return [
        {"start": source["start"] + start, "end": source["start"] + end, "text": text[start:end]}
        for start, end in bounds
    ]


def requirement_specs(plan):
    """Derive asked units from issue spans/intent, before seeing generated claims.

    Boundary asks are conservative: ambiguous boundaries stay unresolved. A point
    applicability date alone does not request the effective start/end of a source.
    """
    question = plan["question"]
    result = []
    for issue in plan["issues"]:
        source = issue.get("source_span")
        if source is None:
            text = issue.get("text", question)
            start = question.find(text)
            if start < 0:
                start, text = 0, question
            source = {"start": start, "end": start + len(text), "text": text}
        span(source, question)
        issue_source = source
        patterns = {
            "EFFECTIVE_START": r"(?:hiệu lực\s+(?:từ|kể từ|bắt đầu)|bắt đầu\s+(?:có\s+)?hiệu lực|ngày\s+(?:có\s+)?hiệu lực|từ\s+(?:ngày|khi)\s+nào[^?;]*hiệu lực|hiệu lực\s+(?:khi nào|(?:vào\s+)?ngày nào)|effective start)",
            "EFFECTIVE_END": r"(?:hết hiệu lực|chấm dứt hiệu lực|kết thúc hiệu lực|hiệu lực\s+(?:đến|tới)|effective end)",
        }
        # Interval comparisons keep their shared segment scope. Point asks can
        # request different operations on different provisions within one issue.
        sources = [source] if issue.get("legal_interval") else _request_spans(source)
        for source in sources:
            text = source["text"]
            kinds = [
                kind
                for kind, pattern in patterns.items()
                if any(
                    _statutory_boundary_subject(issue_source["text"], match)
                    for match in re.compile(pattern, re.IGNORECASE).finditer(
                        issue_source["text"],
                        source["start"] - issue_source["start"],
                        source["end"] - issue_source["start"],
                    )
                )
            ]
            if issue.get("legal_interval"):
                kinds.append("HISTORY_SEGMENT")
                if re.search(r"thay đổi|khác nhau|so sánh|history change", text, re.IGNORECASE):
                    kinds.append("HISTORY_CHANGE")
            elif not kinds or re.search(
                r"quy định\s+(?:(?:những\s+)?gì|như thế nào|ra sao)|nội dung|rule content",
                text,
                re.IGNORECASE,
            ):
                kinds.append("RULE_CONTENT")
            if issue.get("case_fact_ids"):
                kinds.append("APPLICATION")
            for kind in kinds:
                result.append(
                    {
                        "issue_id": issue["issue_id"],
                        "kind": kind,
                        "question_span": copy.deepcopy(source),
                    }
                )
    return result


def build_obligations(context):
    result = []
    for issue in context["issues"]:
        issue_id = issue["issue_id"]
        rows = [r for r in context["evidence"] if issue_id in r.get("issue_ids", [])]
        interval = issue.get("legal_interval")
        if interval:
            start = iso(interval["start"])
            end = (date.fromisoformat(iso(interval["end"])) + timedelta(days=1)).isoformat()
            boundaries = {start, end}
            for row in rows:
                for seg in row.get("applicable_segments", []):
                    if seg["issue_id"] == issue_id:
                        boundaries.update(
                            x
                            for x in (seg["start_inclusive"], seg["end_exclusive"])
                            if start < x < end
                        )
            scopes = [
                {"kind": "INTERVAL", "start_inclusive": a, "end_exclusive": b}
                for a, b in pairwise(sorted(boundaries))
            ]
        else:
            scopes = [{"kind": "POINT", "legal_as_of": iso(issue["legal_as_of"])}]
        for current in scopes:
            for role in issue["required_evidence_roles"]:
                eligible = []
                for row in rows:
                    if role not in row.get("roles", []):
                        continue
                    if current["kind"] == "INTERVAL" and not any(
                        seg["issue_id"] == issue_id
                        and seg["start_inclusive"] <= current["start_inclusive"]
                        and current["end_exclusive"] <= seg["end_exclusive"]
                        for seg in row.get("applicable_segments", [])
                    ):
                        continue
                    eligible.append(row["evidence_id"])
                result.append(
                    {
                        "obligation_id": "o-" + digest([issue_id, role, current])[:24],
                        "issue_id": issue_id,
                        "required_role": role,
                        "temporal_scope": current,
                        "eligible_evidence_ids": eligible,
                    }
                )
    return result


def _row_target(row):
    citation = row["citation"]
    locator = citation["locator"]
    match = re.search(r"(?:Điều|Article)\s+(\d+[a-zđ]?)", locator, re.IGNORECASE)
    path = ["ARTICLE:" + match[1]] if match else [locator]
    clause = re.search(r"(?:khoản|clause)\s+(\d+)", locator, re.IGNORECASE)
    point = re.search(r"(?:điểm|point)\s+([a-zđ])\b", locator, re.IGNORECASE)
    if clause and match:
        path.append("CLAUSE:" + clause[1])
    if point and clause and match:
        path.append("POINT:" + point[1].casefold())
    native = re.findall(r"(?:ARTICLE|CLAUSE|POINT):[^\s>]+", locator)
    if native and native[0].startswith("ARTICLE:"):
        path = native
    return {
        "document_number": citation["document_number"],
        "provision_path": path,
        "version_id": citation["version_id"],
    }


def _requirement_refs(refs, spec, specs):
    """Bind an ask to its local references, inheriting an omitted shared subject."""
    if not refs or any("source_span" not in ref for ref in refs):
        return refs
    sources = [spec["question_span"]] + sorted(
        (
            other["question_span"]
            for other in specs
            if other["issue_id"] == spec["issue_id"]
            and other["question_span"]["end"] <= spec["question_span"]["start"]
        ),
        key=lambda source: source["start"],
        reverse=True,
    )
    for source in sources:
        local = [
            ref
            for ref in refs
            if source["start"] <= ref["source_span"]["start"]
            and ref["source_span"]["end"] <= source["end"]
        ]
        if local:
            return local
    # The compiler can also attach a shared reference from before the issue.
    inherited = [ref for ref in refs if ref["source_span"]["end"] <= sources[-1]["start"]]
    return inherited or [{"document_number": None, "path": []}]


def build_requirements(plan, context, obligations):
    specs = requirement_specs(plan)
    if "answer_requirements" in plan and (
        plan.get("answer_requirement_policy") != REQUIREMENT_POLICY
        or plan["answer_requirements"] != specs
    ):
        raise SupportContractError("QueryPlan requirements differ from server derivation")
    result = []
    issues = {i["issue_id"]: i for i in context["issues"]}
    evidence = {r["evidence_id"]: r for r in context["evidence"]}
    for spec in specs:
        issue_id, kind = spec["issue_id"], spec["kind"]
        slots = [o for o in obligations if o["issue_id"] == issue_id]
        if kind in {"APPLICATION", "EFFECTIVE_START", "EFFECTIVE_END", "HISTORY_CHANGE"}:
            slots = [o for o in slots if o["required_role"] == "DIRECT_RULE"]
        if kind == "HISTORY_CHANGE" and len(slots) > 1:
            # One comparison per adjacent pair; its scope is the latter segment.
            slots = slots[1:]
        for obligation in slots:
            candidates = [evidence[e] for e in obligation["eligible_evidence_ids"]]
            # Keep an unresolved target instead of inventing a version from dates.
            bound_target = (
                _row_target(candidates[0])
                if candidates
                else {"document_number": None, "provision_path": [], "version_id": None}
            )
            refs = next(
                (
                    i.get("explicit_provision_refs", [])
                    for i in plan["issues"]
                    if i["issue_id"] == issue_id
                ),
                [],
            )
            refs = _requirement_refs(refs, spec, specs)
            targets = [bound_target]
            if refs and obligation["required_role"] == "DIRECT_RULE":
                targets = []
                for ref in refs:
                    path = ref.get("path", ref.get("provision_path"))
                    number = ref.get("document_number")
                    candidate_targets = [
                        _row_target(c)
                        for c in candidates
                        if number is None
                        or normalize_reference_key(c["citation"]["document_number"])
                        == normalize_reference_key(number)
                    ]
                    matching = [t for t in candidate_targets if t["provision_path"] == path] or [
                        t
                        for t in candidate_targets
                        if path and t["provision_path"][: len(path)] == path
                    ]
                    unique = {digest(t): t for t in matching}
                    targets.append(
                        next(iter(unique.values()))
                        if len(unique) == 1
                        else {
                            "document_number": number,
                            "provision_path": path or [],
                            "version_id": None,
                        }
                    )
            elif kind in {"EFFECTIVE_START", "EFFECTIVE_END"}:
                unique = {digest(_row_target(c)): _row_target(c) for c in candidates}
                if len(unique) != 1:
                    targets = [{"document_number": None, "provision_path": [], "version_id": None}]
            # Repeated/overlapping references can resolve to the same selected provision.
            for bound_target in {digest(t): t for t in targets}.values():
                result.append(
                    {
                        "requirement_id": "r-"
                        + digest([spec, obligation["obligation_id"], bound_target])[:24],
                        "issue_id": issue_id,
                        "kind": kind,
                        "temporal_scope": copy.deepcopy(obligation["temporal_scope"]),
                        "target": bound_target,
                        "question_span": copy.deepcopy(spec["question_span"]),
                        "required_fact_ids": list(issues[issue_id]["case_fact_ids"])
                        if kind == "APPLICATION"
                        else [],
                    }
                )
    return result


def project_support(context, plan):
    """Build v2 projection without projecting unverified validity metadata."""
    result = copy.deepcopy(context)
    result["schema_version"] = 2
    result["support_obligations"] = build_obligations(result)
    result["answer_requirements"] = build_requirements(plan, result, result["support_obligations"])
    result["temporal_sources"] = []
    return result


def validate_support_context(context):
    issues = {i["issue_id"]: i for i in context["issues"]}
    evidence = {e["evidence_id"]: e for e in context["evidence"]}
    schemas = {
        "support_obligations": {
            "obligation_id",
            "issue_id",
            "required_role",
            "temporal_scope",
            "eligible_evidence_ids",
        },
        "answer_requirements": {
            "requirement_id",
            "issue_id",
            "kind",
            "temporal_scope",
            "target",
            "question_span",
            "required_fact_ids",
        },
        "temporal_sources": {
            "temporal_source_id",
            "evidence_id",
            "target_version_id",
            "target_document_number",
            "target_provision_path",
            "boundary",
            "date",
            "source_span",
        },
    }
    for field, keys in schemas.items():
        rows = context[field]
        if not isinstance(rows, list):
            raise SupportContractError(f"{field} must be list")
        id_key = {
            "support_obligations": "obligation_id",
            "answer_requirements": "requirement_id",
            "temporal_sources": "temporal_source_id",
        }[field]
        seen = []
        for row in rows:
            exact(row, keys, field)
            seen.append(row[id_key])
            if field == "temporal_sources":
                if row["evidence_id"] not in evidence or row["boundary"] not in {"START", "END"}:
                    raise SupportContractError("invalid temporal source")
                iso(row["date"])
                target(
                    {
                        "document_number": row["target_document_number"],
                        "provision_path": row["target_provision_path"],
                        "version_id": row["target_version_id"],
                    }
                )
                if (
                    not row["target_version_id"]
                    or not row["target_document_number"]
                    or not row["target_provision_path"]
                ):
                    raise SupportContractError("unresolved temporal source target")
                span(row["source_span"], evidence[row["evidence_id"]]["text"])
                if row["date"] not in row["source_span"]["text"]:
                    raise SupportContractError("date absent from temporal source span")
                continue
            if row["issue_id"] not in issues:
                raise SupportContractError("unknown issue")
            scope(row["temporal_scope"])
            if field == "support_obligations":
                ids(row["eligible_evidence_ids"], field)
                if row["required_role"] not in issues[row["issue_id"]][
                    "required_evidence_roles"
                ] or not set(row["eligible_evidence_ids"]) <= set(evidence):
                    raise SupportContractError("invalid obligation")
            else:
                if row["kind"] not in {
                    "RULE_CONTENT",
                    "APPLICATION",
                    "EFFECTIVE_START",
                    "EFFECTIVE_END",
                    "HISTORY_SEGMENT",
                    "HISTORY_CHANGE",
                }:
                    raise SupportContractError("unknown answer requirement kind")
                target(row["target"])
                span(row["question_span"], context["question"])
                if not set(ids(row["required_fact_ids"], field)) <= set(
                    issues[row["issue_id"]]["case_fact_ids"]
                ):
                    raise SupportContractError("requirement uses another issue's facts")
        ids(seen, field)


def validate_support_binding(context, packet):
    if packet.get("schema_version") != 2 or packet.get("support_policy") != SUPPORT_POLICY:
        raise SupportContractError("C1 v1 is LEGACY_DIAGNOSTIC, not certified for ANSWERED")
    expected = project_support(context, packet["query_plan"])
    for field in ("support_obligations", "answer_requirements"):
        if context[field] != expected[field] or packet.get(field) != expected[field]:
            raise SupportContractError(f"server-derived {field} binding mismatch")
    if "issue_packets" in packet:
        _validate_path_projection(context, packet)
    receipts = packet.get("temporal_source_receipts", [])
    if not isinstance(receipts, list) or len(receipts) != len(context["temporal_sources"]):
        raise SupportContractError("missing temporal source receipts")
    nodes = packet.get("selected_evidence", [])
    for source, receipt in zip(context["temporal_sources"], receipts, strict=True):
        exact(
            receipt,
            {
                "record",
                "record_sha256",
                "content_hash",
                "provenance",
                "verification_basis",
                "target_binding",
            },
            "temporal receipt",
        )
        if (
            receipt["record"] != source
            or receipt["record_sha256"] != digest(source)
            or receipt["verification_basis"] not in {"REVIEWED_SOURCE_SPAN", "VERIFIED_SOURCE_SPAN"}
            or receipt["target_binding"] != "VERIFIED"
        ):
            raise SupportContractError("unverified temporal target/span receipt")
        matches = [n for n in nodes if n.get("generator_evidence_id") == source["evidence_id"]]
        if not matches or any(
            receipt["content_hash"] != n["content_hash"] or receipt["provenance"] != n["provenance"]
            for n in matches
        ):
            raise SupportContractError("temporal receipt differs from bound source")
        targets = [
            e
            for e in context["evidence"]
            if e["citation"]["version_id"] == source["target_version_id"]
        ]
        if not targets or any(
            _row_target(e)
            != {
                "document_number": source["target_document_number"],
                "provision_path": source["target_provision_path"],
                "version_id": source["target_version_id"],
            }
            for e in targets
        ):
            raise SupportContractError(
                "temporal receipt target differs from selected version identity"
            )


def _validate_path_projection(context, packet):
    """Bind projected paths to the upstream packets already replayed by retrieval."""
    upstream = {p["issue_id"]: p for p in packet["issue_packets"]}
    selected = packet.get("selected_paths", [])
    projected = []
    nodes = packet["selected_evidence"]
    for row in selected:
        issue_id, path = row["issue_id"], row["path"]
        if issue_id not in upstream or path not in upstream[issue_id].get("paths", []):
            raise SupportContractError("selected path differs from validated upstream packet")
        version_ids = [
            r["entity_id"] for r in path["node_refs"] if r["entity_type"] == "PROVISION_VERSION"
        ]
        endpoints = []
        for version_id in version_ids:
            matching = [
                n
                for n in nodes
                if n["issue_id"] == issue_id and n["source_entity_id"] == version_id
            ]
            if len(matching) != 1:
                raise SupportContractError("path endpoint not bound to exactly one selected source")
            endpoints.append(matching[0])
        # The selector orders endpoint keys by (issue_id, upstream evidence_id).
        evidence_ids = [
            n["generator_evidence_id"]
            for n in sorted(endpoints, key=lambda n: (n["issue_id"], n["base_evidence_id"]))
        ]
        projected.append(
            {
                "path_id": f"{issue_id}:{path['path_id']}",
                "issue_ids": [issue_id],
                "evidence_ids": evidence_ids,
                "edge_ids": [s["edge_id"] for s in path["steps"]],
                "relation_types": [s["edge_type"] for s in path["steps"]],
            }
        )
    if projected != context["evidence_path"]:
        raise SupportContractError("context path projection differs from selected upstream paths")


def _single_segment_no_change(context, claim):
    """Only a no-change conclusion may use the sole full-interval predecessor."""
    scopes = {
        digest(o["temporal_scope"])
        for o in context["support_obligations"]
        if o["issue_id"] == claim["issue_ids"][0] and o["required_role"] == "DIRECT_RULE"
    }
    return (
        claim["temporal_scope"]["kind"] == "INTERVAL"
        and scopes == {digest(claim["temporal_scope"])}
        and bool(
            re.search(
                r"\b(?:không (?:có (?:sự )?)?thay đổi|không đổi|giữ nguyên|unchanged|no change)\b",
                claim["text"],
                re.IGNORECASE,
            )
        )
    )


def validate_output(value, context):
    exact(value, {"schema_version", "claims", "support_groups", "abstain_reason_code"}, "output")
    if type(value["schema_version"]) is not int or value["schema_version"] != 2:
        raise SupportContractError("unsupported output version")
    claims, groups = value["claims"], value["support_groups"]
    if not isinstance(claims, list) or not isinstance(groups, list):
        raise SupportContractError("claims/groups must be lists")
    if not claims:
        if groups or value["abstain_reason_code"] != "INSUFFICIENT_EVIDENCE":
            raise SupportContractError("invalid abstention")
        return [], []
    if value["abstain_reason_code"] is not None:
        raise SupportContractError("claims mixed with abstention")
    claim_keys = {
        "claim_id",
        "claim_type",
        "text",
        "evidence_ids",
        "case_fact_ids",
        "issue_ids",
        "depends_on",
        "temporal_scope",
        "obligation_ids",
        "support_group_ids",
        "answer_requirement_ids",
        "temporal_assertion",
    }
    group_keys = {
        "group_id",
        "claim_id",
        "issue_id",
        "required_role",
        "temporal_scope",
        "evidence_ids",
        "dependency_claim_ids",
        "mode",
    }
    obligations = {o["obligation_id"]: o for o in context["support_obligations"]}
    requirements = {r["requirement_id"]: r for r in context["answer_requirements"]}
    issues = {i["issue_id"]: i for i in context["issues"]}
    sources = {s["temporal_source_id"]: s for s in context["temporal_sources"]}
    for claim in claims:
        exact(claim, claim_keys, "claim")
        if (
            claim["claim_type"] not in {"RULE", "APPLICATION", "CONCLUSION", "LIMITATION"}
            or not isinstance(claim["text"], str)
            or not claim["text"].strip()
        ):
            raise SupportContractError("invalid claim text/type")
        for field in (
            "evidence_ids",
            "case_fact_ids",
            "issue_ids",
            "depends_on",
            "obligation_ids",
            "support_group_ids",
            "answer_requirement_ids",
        ):
            ids(claim[field], field)
        if len(claim["issue_ids"]) != 1 or claim["issue_ids"][0] not in issues:
            raise SupportContractError("claim must belong to exactly one issue")
        issue_id = claim["issue_ids"][0]
        scope(claim["temporal_scope"])
        if (
            not claim["obligation_ids"]
            or not claim["support_group_ids"]
            or not claim["evidence_ids"]
            or not set(claim["case_fact_ids"]) <= set(issues[issue_id]["case_fact_ids"])
        ):
            raise SupportContractError("missing bindings or cross-issue facts")
        if claim["claim_type"] in {"RULE", "LIMITATION"} and claim["case_fact_ids"]:
            raise SupportContractError("caller facts cannot prove legal rules")
        if claim["claim_type"] == "APPLICATION" and not claim["case_fact_ids"]:
            raise SupportContractError("application missing caller facts")
        roles = set()
        for oid in claim["obligation_ids"]:
            o = obligations.get(oid)
            if not o or o["issue_id"] != issue_id or o["temporal_scope"] != claim["temporal_scope"]:
                raise SupportContractError("claim obligation scope/issue mismatch")
            roles.add(o["required_role"])
        if len(roles) != 1:
            raise SupportContractError("claim mixes obligation roles")
        for rid in claim["answer_requirement_ids"]:
            r = requirements.get(rid)
            if not r or r["issue_id"] != issue_id or r["temporal_scope"] != claim["temporal_scope"]:
                raise SupportContractError("claim requirement scope/issue mismatch")
        assertion = claim["temporal_assertion"]
        # Every asserted statutory boundary needs a receipt, even for content-only asks.
        if assertion is None and any(
            _is_statutory_boundary_clause(clause) for clause in _claim_clauses(claim["text"])
        ):
            raise SupportContractError("statutory boundary claim missing temporal assertion")
        if assertion is not None:
            exact(
                assertion,
                {"temporal_source_id", "target_version_id", "boundary", "date"},
                "assertion",
            )
            source = sources.get(assertion["temporal_source_id"])
            if (
                not source
                or any(assertion[k] != source[k] for k in assertion)
                or source["evidence_id"] not in claim["evidence_ids"]
                or set(re.findall(r"\d{4}-\d{2}-\d{2}", claim["text"])) != {source["date"]}
            ):
                raise SupportContractError("temporal assertion differs from verified date/source")
    ids([c["claim_id"] for c in claims], "claims")
    by_claim = {c["claim_id"]: c for c in claims}
    for group in groups:
        exact(group, group_keys, "group")
        ids(group["evidence_ids"], "group evidence")
        ids(group["dependency_claim_ids"], "group dependencies")
        claim = by_claim.get(group["claim_id"])
        if (
            not claim
            or group["group_id"] not in claim["support_group_ids"]
            or group["issue_id"] != claim["issue_ids"][0]
            or group["temporal_scope"] != claim["temporal_scope"]
        ):
            raise SupportContractError("orphan or mismatched group")
        eligible = set.intersection(
            *(set(obligations[o]["eligible_evidence_ids"]) for o in claim["obligation_ids"])
        )
        if (
            group["required_role"] != obligations[claim["obligation_ids"][0]]["required_role"]
            or not group["evidence_ids"]
            or not set(group["evidence_ids"]) <= eligible
            or not set(group["evidence_ids"]) <= set(claim["evidence_ids"])
        ):
            raise SupportContractError("group role/evidence mismatch")
        if claim["temporal_assertion"] is not None:
            temporal_source = sources[claim["temporal_assertion"]["temporal_source_id"]]
            if temporal_source["evidence_id"] not in group["evidence_ids"]:
                raise SupportContractError("temporal proof group does not contain asserted source")
        if group["mode"] == "ATOMIC":
            if len(group["evidence_ids"]) != 1 or group["dependency_claim_ids"]:
                raise SupportContractError("ATOMIC requires one source and no dependencies")
        elif (
            group["mode"] != "JOINT"
            or len(group["evidence_ids"]) + len(group["dependency_claim_ids"]) < 2
        ):
            raise SupportContractError("invalid support mode")
    ids([g["group_id"] for g in groups], "groups")
    by_group = {g["group_id"]: g for g in groups}
    for claim in claims:
        selected = [by_group.get(g) for g in claim["support_group_ids"]]
        if any(g is None or g["claim_id"] != claim["claim_id"] for g in selected):
            raise SupportContractError("claim references missing/foreign group")
        if {e for g in selected for e in g["evidence_ids"]} != set(claim["evidence_ids"]) or {
            d for g in selected for d in g["dependency_claim_ids"]
        } != set(claim["depends_on"]):
            raise SupportContractError("group unions differ from claim")
        for dependency in claim["depends_on"]:
            previous = by_claim.get(dependency)
            if not previous or previous["issue_ids"] != claim["issue_ids"]:
                raise SupportContractError(
                    "missing/cross-issue dependency", stage="DEPENDENCY_BINDING"
                )
            if (
                obligations[previous["obligation_ids"][0]]["required_role"]
                != obligations[claim["obligation_ids"][0]]["required_role"]
            ):
                raise SupportContractError("cross-role dependency", stage="DEPENDENCY_BINDING")
            if previous["temporal_scope"] != claim["temporal_scope"]:
                # Cross-segment dependencies are only admitted for verified history comparisons.
                kinds = {requirements[r]["kind"] for r in claim["answer_requirement_ids"]}
                if "HISTORY_CHANGE" not in kinds:
                    raise SupportContractError("cross-scope dependency", stage="DEPENDENCY_BINDING")
        if any(
            requirements[r]["kind"] == "HISTORY_CHANGE" for r in claim["answer_requirement_ids"]
        ):
            deps = [by_claim[d] for d in claim["depends_on"]]
            single = _single_segment_no_change(context, claim)
            if len(deps) != (1 if single else 2) or any(
                d["temporal_scope"]["kind"] != "INTERVAL"
                or not any(
                    requirements[r]["kind"] == "HISTORY_SEGMENT"
                    for r in d["answer_requirement_ids"]
                )
                for d in deps
            ):
                raise SupportContractError(
                    "history comparison needs supported segment predecessors",
                    stage="DEPENDENCY_BINDING",
                )
            ordered = sorted(deps, key=lambda d: d["temporal_scope"]["start_inclusive"])
            if (
                (
                    not single
                    and ordered[0]["temporal_scope"]["end_exclusive"]
                    != ordered[1]["temporal_scope"]["start_inclusive"]
                )
                or ordered[-1]["temporal_scope"] != claim["temporal_scope"]
                or claim["claim_type"] != "CONCLUSION"
            ):
                raise SupportContractError(
                    "history comparison scopes must be adjacent", stage="DEPENDENCY_BINDING"
                )
    visiting, visited = set(), set()
    fact_dependent = {}

    def visit(cid):
        if cid in visiting:
            raise SupportContractError("dependency cycle", stage="DEPENDENCY_BINDING")
        if cid in visited:
            return fact_dependent[cid]
        visiting.add(cid)
        uses_facts = bool(by_claim[cid]["case_fact_ids"])
        for dep in by_claim[cid]["depends_on"]:
            uses_facts |= visit(dep)
        if by_claim[cid]["claim_type"] in {"RULE", "LIMITATION"} and uses_facts:
            raise SupportContractError(
                "caller facts in dependency cannot prove legal rule", stage="DEPENDENCY_BINDING"
            )
        visiting.remove(cid)
        visited.add(cid)
        fact_dependent[cid] = uses_facts
        return uses_facts

    for cid in by_claim:
        visit(cid)
    return copy.deepcopy(claims), copy.deepcopy(groups)


def _claim_clauses(text):
    return re.split(r"[;.!?]\s*|\n+|\s+(?:và|and)\s+", text, flags=re.IGNORECASE)


def _is_statutory_boundary_clause(clause):
    # Validity durations and applicability ("hiệu lực tối đa/đối với ...")
    # express rule content; a boundary needs a commencement/expiry cue.
    boundary = re.search(
        r"(?:ngày\s+(?:có\s+)?|hết\s+|chấm dứt\s+|kết thúc\s+)hiệu lực|"
        r"hiệu lực\s+(?:từ|kể từ|bắt đầu|đến|tới|vào|ngày|sau|trước)\b|"
        r"hiệu lực\s+(?=\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})|"
        r"\b(?:effective|commencement|expiry|expiration|verified)\s+date\b|"
        r"\beffective\s+(?:start|end|from|on|until)\b|\b(?:takes? effect|"
        r"comes? into force|enters? into force|expires?)\b",
        clause,
        re.IGNORECASE,
    )
    return bool(boundary and _statutory_boundary_subject(clause, boundary))


def _has_rule_content(text):
    """Require a substantive clause beyond a source's commencement/expiry.

    This is a conservative completeness guard, independent of model labels and
    bindings. Entailment still checks the remaining claim's evidentiary support.
    Contract-effect rules retain their substantive meaning.
    """
    for clause in _claim_clauses(text):
        if _is_statutory_boundary_clause(clause):
            continue
        # A bare date (possibly with a provision/date label) is not rule content.
        remainder = re.sub(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}", "", clause)
        remainder = re.sub(
            r"\b(?:điều|article|khoản|clause)\s+\d+[a-zđ]?\b|\b(?:ngày|date)\b",
            "",
            remainder,
            flags=re.IGNORECASE,
        )
        if any(c.isalpha() for c in remainder):
            return True
    return False


def verify_support(claims, groups, context, nli):
    # Import lazily: the legacy verifier delegates here only for explicit v2 input.
    from labor_law_rag.generation.verifier import (
        _THRESHOLD_POLICY,
        NLIUnavailable,
        _validated_nli_windows,
    )

    evidence = {e["evidence_id"]: e for e in context["evidence"]}
    facts = {f["fact_id"]: f["text"] for f in context["case_facts"]}
    requirements = {r["requirement_id"]: r for r in context["answer_requirements"]}
    by_claim = {c["claim_id"]: c for c in claims}
    by_group = {g["group_id"]: g for g in groups}
    results, group_results = {}, []
    resolved_obligations, resolved_requirements = set(), set()

    def verify(cid):
        if cid in results:
            return
        claim = by_claim[cid]
        for dep in claim["depends_on"]:
            verify(dep)
        supported = False
        for gid in claim["support_group_ids"]:
            group = by_group[gid]
            if any(results[d]["verdict"] != "SUPPORTED" for d in claim["depends_on"]):
                group_results.append(
                    {
                        "group_id": gid,
                        "claim_id": cid,
                        "verdict": "UNSUPPORTED",
                        "diagnostic": "DEPENDENCY_UNSUPPORTED",
                    }
                )
                continue
            parts, mapping, offset = [], [], 0
            for eid in group["evidence_ids"]:
                text = evidence[eid]["text"]
                assertion = claim["temporal_assertion"]
                if assertion:
                    source = next(
                        s
                        for s in context["temporal_sources"]
                        if s["temporal_source_id"] == assertion["temporal_source_id"]
                    )
                    if source["evidence_id"] == eid:
                        text = source["source_span"]["text"]
                parts.append(text)
                mapping.append(
                    {"evidence_id": eid, "char_start": offset, "char_end": offset + len(text)}
                )
                offset += len(text) + 2
            for dep in group["dependency_claim_ids"]:
                text = by_claim[dep]["text"]
                parts.append(text)
                mapping.append(
                    {
                        "dependency_claim_id": dep,
                        "char_start": offset,
                        "char_end": offset + len(text),
                    }
                )
                offset += len(text) + 2
            premise = "\n\n".join(parts)
            info = [
                "Caller fact (not a legal source): " + f + ": " + facts[f]
                for f in claim["case_fact_ids"]
            ]
            for eid in group["evidence_ids"]:
                c = evidence[eid]["citation"]
                info.append(
                    "Corpus citation metadata (identity only): "
                    + "; ".join(
                        f"{k}={c[k]}" for k in ("document_number", "title", "locator", "version_id")
                    )
                )
            current = claim["temporal_scope"]
            info.append(
                "Verified applicability scope: "
                + (
                    f"[{current['start_inclusive']}, {current['end_exclusive']})"
                    if current["kind"] == "INTERVAL"
                    else current["legal_as_of"]
                )
            )
            if claim["temporal_assertion"]:
                a = claim["temporal_assertion"]
                source = next(
                    s
                    for s in context["temporal_sources"]
                    if s["temporal_source_id"] == a["temporal_source_id"]
                )
                info.append(
                    "Verified temporal target (identity only): "
                    + json.dumps(
                        {
                            k: source[k]
                            for k in (
                                "target_version_id",
                                "target_document_number",
                                "target_provision_path",
                                "boundary",
                            )
                        },
                        ensure_ascii=False,
                    )
                )
            verdict = nli.score(premise, claim["text"], context="\n\n".join(info))
            windows = _validated_nli_windows(verdict)
            if group["mode"] == "JOINT":
                for w in windows:
                    if (
                        type(w.get("char_start")) is not int
                        or type(w.get("char_end")) is not int
                        or not 0 <= w["char_start"] < w["char_end"] <= len(premise)
                    ):
                        raise NLIUnavailable("JOINT backend missing source/window mapping")
            contradiction = any(
                w["scores"]["contradiction"] >= _THRESHOLD_POLICY["contradiction_max"]
                for w in windows
            )
            joint_ok = (
                group["mode"] == "ATOMIC"
                or any(
                    w["token_start"] == 0
                    and w["token_end"] == verdict.coverage["token_count"]
                    # Tokenizer offsets may exclude outer whitespace, but no source content.
                    and not premise[: w["char_start"]].strip()
                    and not premise[w["char_end"] :].strip()
                    and w["scores"]["entailment"] >= _THRESHOLD_POLICY["entailment_min"]
                    for w in windows
                )
            )
            passed = (
                joint_ok
                and not contradiction
                and any(
                    w["scores"]["entailment"] >= _THRESHOLD_POLICY["entailment_min"]
                    for w in windows
                )
            )
            group_results.append(
                {
                    "group_id": gid,
                    "claim_id": cid,
                    "verdict": "SUPPORTED" if passed else "UNSUPPORTED",
                    "diagnostic": "CONTRADICTED_SUPPORT"
                    if contradiction
                    else "JOINT_SUPPORT_UNVERIFIED"
                    if not joint_ok
                    else None,
                    "premise": premise,
                    "hypothesis": claim["text"],
                    "context": "\n\n".join(info),
                    "source_ranges": mapping,
                    "coverage": verdict.coverage,
                    "windows": windows,
                }
            )
            supported |= passed
        # Contradiction veto applies across alternative groups, not just the chosen proof.
        if any(
            g.get("diagnostic") == "CONTRADICTED_SUPPORT"
            for g in group_results
            if g.get("claim_id") == cid
        ):
            supported = False
        results[cid] = {"claim_id": cid, "verdict": "SUPPORTED" if supported else "UNSUPPORTED"}
        if not supported:
            return
        resolved_obligations.update(claim["obligation_ids"])
        for rid in claim["answer_requirement_ids"]:
            r = requirements[rid]
            proved_ids = {
                eid
                for g in group_results
                if g.get("claim_id") == cid and g["verdict"] == "SUPPORTED"
                for eid in by_group[g["group_id"]]["evidence_ids"]
            }
            relevant = [evidence[e] for e in proved_ids]
            if r["target"]["version_id"] is None:
                continue
            if r["kind"] in {"EFFECTIVE_START", "EFFECTIVE_END"}:
                a = claim["temporal_assertion"]
                boundary = "START" if r["kind"] == "EFFECTIVE_START" else "END"
                if (
                    not a
                    or a["boundary"] != boundary
                    or a["target_version_id"] != r["target"]["version_id"]
                ):
                    continue
                source = next(
                    s
                    for s in context["temporal_sources"]
                    if s["temporal_source_id"] == a["temporal_source_id"]
                )
                if (
                    source["target_document_number"] != r["target"]["document_number"]
                    or source["target_provision_path"] != r["target"]["provision_path"]
                ):
                    continue
            elif not any(_row_target(e) == r["target"] for e in relevant):
                continue
            if r["kind"] == "APPLICATION" and (
                claim["claim_type"] != "APPLICATION"
                or not set(r["required_fact_ids"]) <= set(claim["case_fact_ids"])
            ):
                continue
            if r["kind"] in {"RULE_CONTENT", "HISTORY_SEGMENT"} and (
                claim["claim_type"] not in {"RULE", "LIMITATION"}
                or not _has_rule_content(claim["text"])
            ):
                continue
            if r["kind"] == "HISTORY_CHANGE":
                deps = [by_claim[d] for d in claim["depends_on"]]
                single = _single_segment_no_change(context, claim)
                if claim["claim_type"] != "CONCLUSION" or len(deps) != (1 if single else 2):
                    continue
                ordered = sorted(deps, key=lambda d: d["temporal_scope"].get("start_inclusive", ""))
                if any(
                    d["temporal_scope"]["kind"] != "INTERVAL"
                    or not any(
                        requirements[x]["kind"] == "HISTORY_SEGMENT"
                        and x in resolved_requirements
                        and (not single or requirements[x]["target"] == r["target"])
                        for x in d["answer_requirement_ids"]
                    )
                    for d in ordered
                ) or (
                    not single
                    and ordered[0]["temporal_scope"]["end_exclusive"]
                    != ordered[1]["temporal_scope"]["start_inclusive"]
                ):
                    continue
            resolved_requirements.add(rid)

    for cid in by_claim:
        verify(cid)
    missing_o = [
        o["obligation_id"]
        for o in context["support_obligations"]
        if o["obligation_id"] not in resolved_obligations
    ]
    missing_r = [
        r["requirement_id"]
        for r in context["answer_requirements"]
        if r["requirement_id"] not in resolved_requirements
    ]
    passed = (
        bool(claims)
        and not missing_o
        and not missing_r
        and all(r["verdict"] == "SUPPORTED" for r in results.values())
    )
    return {
        "verdict": "PASS" if passed else "FAIL",
        "support_policy": SUPPORT_POLICY,
        "policy": dict(_THRESHOLD_POLICY),
        "model": nli.model_info,
        "claims": [results[c["claim_id"]] for c in claims],
        "support_groups": group_results,
        "resolved_obligation_ids": sorted(resolved_obligations),
        "missing_obligation_ids": missing_o,
        "resolved_requirement_ids": sorted(resolved_requirements),
        "missing_requirement_ids": missing_r,
        "diagnostics": (["MISSING_SUPPORT_OBLIGATION"] if missing_o else [])
        + (["MISSING_ANSWER_REQUIREMENT"] if missing_r else []),
    }
