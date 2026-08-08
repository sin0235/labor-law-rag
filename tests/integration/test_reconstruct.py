from labor_law_rag.temporal.reconstruct import _summarize_effectivity


def test_effectivity_summary_never_promotes_partial_or_conflicting_dates():
    verified = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "REJECTED"],
            "verified_dates": {"2026-05-16"},
        }
    )
    partial = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "NEEDS_SOURCE"],
            "verified_dates": {"2026-05-16"},
        }
    )
    conflict = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "VERIFIED"],
            "verified_dates": {"2026-05-16", "2026-06-01"},
        }
    )

    assert verified["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE"
    assert partial["reconciliation_status"] == "PARTIAL_VERIFIED_SOURCE_DATE"
    assert conflict["reconciliation_status"] == "CONFLICT_MULTIPLE_VERIFIED_DATES"
