"""Tests verifying the 61-document baseline dataset integrity and F-1.09 KK similar-name row-swap accuracy."""

from __future__ import annotations

import pytest

from scripts.evaluate_baseline_61 import (
    MANIFEST_PATH,
    evaluate_kk_f109_subset,
    evaluate_ktp_subset,
    verify_manifest_structure,
)


@pytest.mark.skipif(not MANIFEST_PATH.exists(), reason="Run scripts/prepare_baseline_61.py first")
def test_baseline_61_manifest_and_f109_kk_row_swap_integrity() -> None:
    manifest = verify_manifest_structure(MANIFEST_PATH)
    docs = manifest["documents"]

    kk_docs = [d for d in docs if d["category"] == "kk"]
    kk_metrics = evaluate_kk_f109_subset(kk_docs)
    assert kk_metrics["families_evaluated"] == 10
    assert kk_metrics["extracted_member_rows"] == kk_metrics["expected_member_rows"]
    assert kk_metrics["similar_name_pair_swaps"] == 0
    assert kk_metrics["row_association_errors"] == 0

    ktp_docs = [d for d in docs if d["category"] == "ktp"]
    ktp_sample = evaluate_ktp_subset(ktp_docs, limit=3)
    assert ktp_sample["evaluated_count"] == 3
    assert ktp_sample["nik_exact_match"] >= 0.66
