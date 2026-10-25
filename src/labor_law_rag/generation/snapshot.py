"""Kiểm cú pháp và ràng buộc citation cho đầu ra SNAPSHOT_QA."""

from __future__ import annotations

from labor_law_rag.generation.qa import InvalidGeneratorJSON, _decode_generator_json


class SnapshotGenerationError(ValueError):
    """Đầu ra SNAPSHOT_QA sai JSON, schema hoặc phạm vi evidence."""


def decode_snapshot_output(raw_output: object, evidence_ids: list[str]) -> dict:
    """Dùng decoder JSON nghiêm ngặt chung rồi kiểm schema và ID nguồn thật."""
    if not isinstance(raw_output, str):
        raise SnapshotGenerationError("generator không trả chuỗi JSON")
    if (
        not isinstance(evidence_ids, list)
        or any(not isinstance(value, str) or not value for value in evidence_ids)
        or len(evidence_ids) != len(set(evidence_ids))
    ):
        raise SnapshotGenerationError("evidence IDs đầu vào sai schema")
    try:
        value = _decode_generator_json(raw_output)
    except InvalidGeneratorJSON as error:
        raise SnapshotGenerationError(str(error)) from error
    fields = {"answer", "explanation", "evidence_ids", "abstained"}
    if not isinstance(value, dict) or set(value) != fields:
        raise SnapshotGenerationError("generator trả schema SNAPSHOT_QA sai")
    if not isinstance(value["answer"], str) or not isinstance(value["explanation"], str):
        raise SnapshotGenerationError("answer và explanation phải là chuỗi")
    selected_ids = value["evidence_ids"]
    if (
        not isinstance(selected_ids, list)
        or any(not isinstance(item, str) or not item for item in selected_ids)
        or len(selected_ids) != len(set(selected_ids))
        or not set(selected_ids) <= set(evidence_ids)
    ):
        raise SnapshotGenerationError("generator trả evidence ID trùng hoặc ngoài corpus")
    if not isinstance(value["abstained"], bool):
        raise SnapshotGenerationError("abstained phải là boolean")
    if value["abstained"]:
        if value["answer"].strip() or selected_ids:
            raise SnapshotGenerationError("abstention phải có answer và evidence IDs rỗng")
    elif not value["answer"].strip() or not selected_ids:
        raise SnapshotGenerationError("câu trả lời cần answer và evidence IDs")
    return value
