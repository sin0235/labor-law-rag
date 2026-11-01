"""Cấu hình pytest dùng chung cho toàn bộ test."""

import pytest

# Test của các tính năng C1 sau v48 đã bị rollback theo quyết định chọn C1 v49
# (data/manifests/expand/c1_primary_configuration_decision_2026-10-28.json).
# Receipt rollback giữ lại các test này (later_version_tests_retained) và preimage
# code nằm ở artifacts/runs/expand/c1_rollback_2026-10-28/before/. strict=True để
# khi khôi phục tính năng, test pass sẽ báo XPASS và buộc gỡ khỏi danh sách.
_ROLLED_BACK_C1_POST_V48 = frozenset(
    {
        "tests/integration/test_c1_content.py::test_graph_query_support_keeps_each_provisions_channel_support",
        "tests/integration/test_c1_content.py::test_unit_channels_keep_budget_without_collapsing_source_namespaces",
        "tests/integration/test_c1_content.py::test_unit_fusion_does_not_assign_one_provisions_support_to_another",
        "tests/integration/test_c1_evidence.py::test_selector_preserves_source_bound_chapeau_in_the_actual_projection",
        "tests/integration/test_claim_dependencies.py::test_bound_context_accepts_the_pinned_frame_but_quotes_only_its_source_body",
        "tests/integration/test_metadata_index.py::test_metadata_preserves_multiword_structure_labels_and_distinct_appendices",
        "tests/test_c1_admission_priority.py::test_admission_preserves_a_direct_whole_target_before_filling_relevance_slots",
        "tests/test_c1_admission_priority.py::test_admission_uses_seed_relevance_before_path_id_at_the_candidate_budget",
        "tests/test_c1_content_reranking.py::test_canonical_article_in_attachment_keeps_its_source_scope",
        "tests/test_c1_content_unit_contract.py::test_reranker_cannot_borrow_a_siblings_body_from_its_article",
        "tests/test_c1_focused_context.py::test_form_context_does_not_include_other_forms_appendix_body",
        "tests/test_c1_focused_context.py::test_reranker_keeps_source_bound_context_once_without_parent_passage",
        "tests/test_c1_focused_context.py::test_reranker_preserves_source_context_when_graph_parent_is_missing",
        "tests/test_c1_metadata_refresh.py::test_refresh_preserves_vectors_and_source_while_rebuilding_multiword_paths",
        "tests/test_c1_snapshot_selection.py::test_snapshot_admits_a_proved_path_group_without_requiring_target_top100",
        "tests/test_c1_snapshot_selection.py::test_snapshot_cannot_replace_requested_whole_article_with_a_child",
        "tests/test_c1_snapshot_selection.py::test_snapshot_keeps_ambiguous_locator_scoped_and_does_not_treat_it_as_time_clarification",
        "tests/test_c1_snapshot_selection.py::test_snapshot_reuses_backtracking_to_keep_both_requested_targets",
        "tests/test_c1_source_flow_invariants.py::test_article_frame_keeps_source_bound_conditions_outside_its_body",
        "tests/test_c1_source_flow_invariants.py::test_locator_ambiguity_does_not_delete_proved_source_candidates",
        "tests/test_c1_source_flow_invariants.py::test_no_graph_or_locator_constraint_keeps_the_fused_seed_ranking",
        "tests/test_c1_source_flow_invariants.py::test_resolved_document_scope_is_applied_before_channel_cutoff",
        "tests/test_c1_source_owner_projection.py::test_channels_join_child_signals_on_actual_owner_and_keep_the_raw_graph_tail",
        "tests/test_c1_source_owner_projection.py::test_form_fields_cannot_borrow_a_different_forms_source_owner",
        "tests/test_c1_source_owner_projection.py::test_missing_source_ownership_proof_never_lends_the_parent_signal",
        "tests/test_c1_source_owner_projection.py::test_only_proved_containing_owner_within_the_resolved_locator_can_be_used",
        "tests/test_c1_source_owner_projection.py::test_source_owner_matches_the_existing_physical_source_groups",
        "tests/test_c1_source_owner_projection.py::test_source_search_keeps_the_articles_own_signal_without_relaxing_normative_scope",
        "tests/test_c1_unit_scope.py::test_content_applies_unit_scope_before_scoring_and_preserves_source_units",
        "tests/test_source_content_generation.py::test_context_selector_rejects_graph_paths_without_proof",
        "tests/test_source_content_generation.py::test_reranker_keeps_the_indexed_owner_instead_of_the_article_context",
        "tests/test_structural_source_context.py::test_form_does_not_inherit_another_forms_body_from_appendix",
        "tests/test_structural_source_context.py::test_numbered_heading_does_not_repeat_body_but_keeps_child_chapeau",
        "tests/test_structural_source_context.py::test_refresh_cannot_drop_missing_ancestor_when_other_context_survives",
        "tests/test_structural_source_context.py::test_refresh_can_remove_last_redundant_heading_only_with_its_source_binding",
    }
)


def pytest_collection_modifyitems(items):
    for item in items:
        if item.nodeid.split("[", 1)[0] in _ROLLED_BACK_C1_POST_V48:
            item.add_marker(
                pytest.mark.xfail(
                    strict=True,
                    reason="Tính năng C1 sau v48 đã rollback ngày 28/10/2026 (chọn C1 v49)",
                )
            )
