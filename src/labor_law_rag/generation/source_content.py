"""Context và đáp án đọc nội dung từ retriever native, không chứng nhận hiệu lực."""

from __future__ import annotations

from collections import defaultdict

from .context import source_quote_text, validate_generator_context
from .snapshot import decode_snapshot_output


def select_content_context(engine, system, question, result, generator, *, token_budget=4096):
    """Giữ context phẳng B0; C1 giữ ancestor cùng nguồn và chọn target theo rank."""
    selected = {}
    provenance = {}
    omitted = []

    def count(rows):
        context = validate_generator_context(
            {
                "schema_version": 1,
                "system": system,
                "task_mode": "SNAPSHOT_QA",
                "question": question,
                "evidence": list(rows.values()),
            }
        )
        value = generator.count_evidence_tokens(context)
        if type(value) is not int or value < 0:
            raise ValueError("generator trả số token context không hợp lệ")
        return value

    if system == "B0":
        context = result["context"]
        source = {row["evidence_id"]: row for row in context["selected_windows"]}
        groups = [
            [(row["evidence_id"], row["text"], source[row["evidence_id"]]["unit_id"])]
            for row in context["generator_context"]["evidence"]
        ]
    elif system == "C1" and result.get("task_mode") == "SNAPSHOT_QA":
        from labor_law_rag.retrieval.c1_content import _content_units

        graph = engine._load_content_graph()
        units = _content_units(engine)
        versions = defaultdict(list)
        for source_id in units:
            node = graph.nodes.get(("PROVISION_VERSION", source_id), {})
            versions[node.get("provision_id")].append(source_id)
        groups = []
        for row in result["reranked_candidates"]:
            group = []
            source_id = row["source_entity_id"]
            unit = units[source_id]
            node = graph.nodes.get(("PROVISION_VERSION", source_id), {})
            identity = graph.nodes.get(("PROVISION_IDENTITY", node.get("provision_id")), {})
            visited = set()
            while identity.get("parent_id") and identity["parent_id"] not in visited:
                parent_id = identity["parent_id"]
                visited.add(parent_id)
                candidates = [
                    units[value]
                    for value in versions.get(parent_id, ())
                    if units[value]["provenance"]["artifact_id"]
                    == unit["provenance"]["artifact_id"]
                ]
                # Nhiều version cùng artifact không được tùy ý chọn làm ancestor.
                if len(candidates) != 1:
                    break
                parent = candidates[0]
                group.append((parent["unit_id"], parent["retrieval_text"], parent["unit_id"]))
                identity = graph.nodes.get(("PROVISION_IDENTITY", parent_id), {})
            group.append((unit["unit_id"], unit["retrieval_text"], unit["unit_id"]))
            groups.append(group)
    else:
        raise ValueError("context nội dung cần B0 hoặc C1 với task SNAPSHOT_QA")
    for group in groups:
        additions = {eid: {"evidence_id": eid, "text": text} for eid, text, _uid in group}
        candidate = {**selected, **additions}
        if count(candidate) > token_budget:
            omitted.append({"evidence_ids": list(additions), "reason": "GROUP_OVER_BUDGET"})
            continue
        selected = candidate
        for eid, text, uid in group:
            unit = engine.units_by_id[uid]
            body = source_quote_text({"text": text}, system) if system == "B0" else unit["text_raw"]
            if not isinstance(body, str) or not body.strip():
                raise ValueError("nguồn trích nội dung thiếu text_raw")
            provenance[eid] = {
                "unit_id": uid,
                "provenance": unit["provenance"],
                "source_text": body,
            }
    return {
        "context": {
            "schema_version": 1,
            "system": system,
            "task_mode": "SNAPSHOT_QA",
            "question": question,
            "evidence": list(selected.values()),
        },
        "token_count": count(selected),
        "token_budget": token_budget,
        "citation_sources": provenance,
        "omissions": omitted,
        "normative_answer_verified": False,
    }


def generate_content_answer(selection, generator):
    """Model chọn ID; nội dung hiển thị lấy nguyên văn giống pipeline native."""
    context = validate_generator_context(selection["context"])
    raw = generator.generate(context)
    parsed = decode_snapshot_output(raw, [row["evidence_id"] for row in context["evidence"]])
    evidence = {row["evidence_id"]: row for row in context["evidence"]}
    quotes = []
    for eid in parsed["evidence_ids"]:
        body = selection["citation_sources"][eid]["source_text"]
        source = evidence[eid]["text"]
        expected = (
            source_quote_text(evidence[eid], "B0")
            if context["system"] == "B0"
            else source.partition("\n[TEXT] ")[2]
            if "\n[TEXT] " in source
            else source
        )
        if not isinstance(body, str) or not body.strip() or body != expected:
            raise ValueError("câu trích khác nguyên văn đã gửi model")
        quotes.append({"evidence_id": eid, "text": body})
    parsed = {**parsed, "answer": "\n\n".join(row["text"] for row in quotes), "explanation": ""}
    return {
        "task_mode": "SNAPSHOT_QA",
        "normative_answer_verified": False,
        "output_format": "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1",
        "quotes": quotes,
        "answer": parsed,
        "raw_output": raw,
        "citations": [
            {"evidence_id": eid, **selection["citation_sources"][eid]}
            for eid in parsed["evidence_ids"]
        ],
    }
