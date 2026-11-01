"""Hồi quy consumer khi danh sách tác động còn văn bản ngoài snapshot hop 1."""

from labor_law_rag.cross_document.source_verification import _action_consumers


def test_missing_document_in_action_list_remains_pending_with_known_target_mapped():
    row = _action_consumers(
        {
            "asserting_node_candidate_id": "source",
            "number_matches": [{"match_status": "NO_SNAPSHOT_DOCUMENT_NUMBER"}],
        },
        {"decision": "VERIFIED"},
        [
            {
                "target_document_id": "target",
                "resolution_status": "EXACT_UNIQUE",
                "parsed_references": [{"source_node_candidate_ids": ["target-node"]}],
                "addition_anchors": [],
            }
        ],
        {"source": set(), "target-node": set()},
    )
    assert row["consumer_resolution_status"] == "UNKNOWN"
    assert row["processing_required"]
