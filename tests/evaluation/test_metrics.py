"""Evaluator unit tests: fictional KK ground truth against perturbed perfect predictions.

Numbers in comments refer to the mandatory test list of the evaluation specification (items 1-30).
"""

from __future__ import annotations

import copy
import json

import pytest

from scripts.evaluation import dataset as D
from scripts.evaluation import entities as E
from scripts.evaluation import fields as F
from scripts.evaluation import layout as LAY
from scripts.evaluation import report as REP
from scripts.evaluation import risk as K
from scripts.evaluation import tables as TB
from scripts.evaluation import text as T
from scripts.evaluation.records import (
    FAIL,
    INSUFFICIENT,
    NOT_EVALUATED,
    PASS,
    Metric,
    judge,
    not_evaluated,
    proportion,
    ratio,
    wilson,
)


def scores(truth: dict, pred: dict) -> tuple[dict, dict[str, Metric]]:
    ev = E.evaluate_document(truth, pred)
    found = {m.name: m for m in E.metrics([ev["document"]], ev["members"]) + F.metrics(ev["fields"])}
    return ev, found


def member(pred: dict, n: int) -> dict:
    return pred["members"][n - 1]


def row_box(truth: dict, row_id: str) -> list[float]:
    return next(r["bbox"] for t in truth["tables"] for r in t["rows"] if r["row_id"] == row_id)


def swap_b_rows(pred: dict, i: int, j: int) -> None:
    a, b = member(pred, i), member(pred, j)
    a["rows"]["B"], b["rows"]["B"] = b["rows"]["B"], a["rows"]["B"]
    for f in E.TABLE_B_FIELDS:
        a["fields"][f], b["fields"][f] = b["fields"][f], a["fields"][f]


# ---- 1-4: member counts and unused slots ------------------------------------------------------------

def test_valid_kk_with_three_members_scores_perfectly(kk):  # 1, 23
    truth, pred, _ = kk("members_3")
    ev, m = scores(truth, pred)
    doc = ev["document"]
    assert (doc["members_truth"], doc["member_tp"], doc["links_correct"]) == (3, 3, 3)
    assert doc["document_exact"] and doc["critical_document_exact"]
    assert m["field_exact_match"].score == 1.0 and m["linking_f1"].score == 1.0 and m["member_exact_match"].score == 1.0
    text = T.document_text(truth, pred)
    assert text["char_raw"]["S"] + text["char_raw"]["D"] + text["char_raw"]["I"] == 0


@pytest.mark.parametrize("scenario, count", [("members_1", 1), ("members_10", 10)])
def test_one_and_ten_member_cards(kk, scenario, count):  # 2, 3
    truth, pred, _ = kk(scenario)
    ev, m = scores(truth, pred)
    assert ev["document"]["members_truth"] == ev["document"]["member_tp"] == count
    assert m["member_count_accuracy"].score == 1.0 and m["member_recall"].score == 1.0


def test_unused_slots_cost_nothing_until_a_member_is_placed_on_one(kk):  # 4
    truth, pred, _ = kk("members_3")
    ev, m = scores(truth, pred)
    assert ev["document"]["empty_slots"] == 7
    assert m["member_precision"].score == m["member_recall"].score == 1.0
    ghost = copy.deepcopy(member(pred, 1))
    ghost.update(pred_id="P9", bbox=row_box(truth, "A6"), rows={"A": {"page": 1, "bbox": row_box(truth, "A6")}})
    pred["members"].append(ghost)
    ev, m = scores(truth, pred)
    assert ev["document"]["empty_row_members"] == 1
    assert m["empty_row_false_positive_rate"].score == pytest.approx(1 / 7)
    assert m["member_recall"].score == 1.0 and m["member_count_accuracy"].score == 0.0


# ---- 5-7: missing and malformed values ---------------------------------------------------------------

def test_missing_nik_is_a_missing_field_and_breaks_the_member(kk):  # 5
    truth, pred, _ = kk("members_3")
    member(pred, 2)["fields"]["nik"]["value"] = None
    ev, m = scores(truth, pred)
    assert m["missing_field_rate_nik"].numerator == 1
    assert m["member_exact_match"].score == pytest.approx(2 / 3)
    rows = K.hallucination_rows(truth, pred, ev["fields"])
    assert [r["cause"] for r in rows if r["owner"] == "M2" and r["field"] == "nik"] == ["missing"]


def test_wrong_nik_length_is_invalid_and_never_a_fuzzy_match(kk):  # 6
    truth, pred, _ = kk("members_3")
    nik = member(pred, 1)["fields"]["nik"]
    nik["value"] = nik["value"][:-1]
    _, m = scores(truth, pred)
    assert m["field_exact_match_nik"].numerator == 2
    assert m["invalid_field_rate_nik"].numerator == 1
    assert m["identity_one_digit_error_rate_nik"].numerator == 1
    assert not F.is_correct("nik", "3201010101010001", "320101010101000l")


def test_missing_name_is_reported_per_field(kk):  # 7
    truth, pred, _ = kk("members_3")
    member(pred, 3)["fields"]["nama_lengkap"]["value"] = None
    _, m = scores(truth, pred)
    assert m["missing_field_rate_nama_lengkap"].numerator == 1
    assert m["field_recall_nama_lengkap"].score == pytest.approx(2 / 3)


# ---- 8-13: rows and links -----------------------------------------------------------------------------

def test_missing_table_b_row_is_right_only_without_an_invented_link(kk):  # 8
    truth, pred, _ = kk("missing_table_b_row")
    orphan = next(m for m in truth["members"] if m["rows"]["B"] is None)
    ev, _ = scores(truth, pred)
    assert next(r for r in ev["members"] if r["member_id"] == orphan["member_id"])["link_correct"]
    invented = next(p for p in pred["members"] if not p["rows"].get("B"))
    invented["rows"]["B"] = copy.deepcopy(next(p for p in pred["members"] if p["rows"].get("B"))["rows"]["B"])
    ev, _ = scores(truth, pred)
    assert not next(r for r in ev["members"] if r["member_id"] == orphan["member_id"])["link_correct"]
    assert ev["document"]["links_ambiguous"] == 2


def test_duplicate_printed_row_numbers_do_not_change_geometry_matching(kk):  # 9
    truth, pred, _ = kk("duplicate_row_number")
    printed = [r["printed_number"] for r in truth["tables"][0]["rows"] if not r["empty"]]
    assert len(printed) != len(set(printed))
    ev, _ = scores(truth, pred)
    assert ev["document"]["member_tp"] == ev["document"]["members_truth"] and ev["document"]["links_correct"] == 4


def test_incorrect_row_association_is_a_wrong_link(kk):  # 10
    truth, pred, _ = kk("members_3")
    member(pred, 1)["rows"]["B"] = copy.deepcopy(member(pred, 3)["rows"]["B"])
    ev, m = scores(truth, pred)
    assert ev["document"]["links_wrong"] == 1 and ev["document"]["links_ambiguous"] == 2
    assert m["linking_precision"].score == pytest.approx(2 / 3)


def test_swapped_father_and_mother_break_relationship_fields_only(kk):  # 11
    truth, pred, _ = kk("members_3")
    f = member(pred, 3)["fields"]
    f["nama_ayah"], f["nama_ibu"] = f["nama_ibu"], f["nama_ayah"]
    ev, m = scores(truth, pred)
    row = next(r for r in ev["members"] if r["member_id"] == "M3")
    assert row["link_correct"] and not row["relationship_ok"] and not row["member_exact"]
    assert m["linking_f1"].score == 1.0 and m["field_exact_match_nama_ayah"].numerator == 2


def test_swapped_member_identities_get_no_credit(kk):  # 12
    truth, pred, _ = kk("members_3")
    a, b = member(pred, 1), member(pred, 2)
    a["fields"], b["fields"] = b["fields"], a["fields"]
    ev, m = scores(truth, pred)
    assert m["member_exact_match"].score == pytest.approx(1 / 3)
    assert ev["document"]["contaminated"] == 2
    assert m["cross_member_contamination_rate"].score == pytest.approx(2 / 3)
    assert not ev["document"]["document_exact"]


def test_shifted_relationship_rows_are_row_shift_errors(kk):  # 13
    truth, pred, _ = kk("members_3")
    b_rows = [copy.deepcopy(member(pred, k)["rows"]["B"]) for k in (1, 2, 3)]
    for k, src in ((1, 2), (2, 3), (3, 1)):
        member(pred, k)["rows"]["B"] = b_rows[src - 1]
    ev, m = scores(truth, pred)
    assert ev["document"]["links_correct"] == 0 and ev["document"]["links_row_shift"] == 2
    assert m["row_shift_error_rate"].score == pytest.approx(2 / 3)


# ---- 16-19: confidence and recovery ---------------------------------------------------------------------

def test_low_confidence_wrong_document_goes_to_review_not_to_release(kk):  # 16
    truth, pred, _ = kk("members_3")
    bad = copy.deepcopy(pred)
    bad["document_id"] = "bad"
    member(bad, 1)["fields"]["nik"]["value"] = "3201010101019999"
    bad["status"], bad["confidence"] = "needs_review", 0.31
    docs = [E.evaluate_document(truth, pred)["document"], {**E.evaluate_document(truth, bad)["document"], "document_id": "bad"}]
    found = {m.name: m for m in K.business_metrics(docs)[0]}
    assert found["straight_through_processing"].score == 0.5
    assert found["false_acceptance_rate"].score == 0.0 and found["critical_false_acceptance_rate"].score == 0.0
    curve = K.risk_coverage(docs)
    assert next(p for p in curve if p["threshold"] == 0.99)["risk"] == 0.0
    assert next(p for p in curve if p["threshold"] == 0.0)["risk"] == 0.5


def _recovery(kk, before: str | None, after: str | None, retries: int = 1):
    truth, pred, _ = kk("members_3")
    base, final = copy.deepcopy(pred), copy.deepcopy(pred)
    if before is not None:
        member(base, 1)["fields"]["nik"]["value"] = before
    if after is not None:
        member(final, 1)["fields"]["nik"]["value"] = after
    final["recovery"] = {"targeted": ["nik"], "retries": retries, "vlm_calls": 0}
    a, b = E.evaluate_document(truth, base)["fields"], E.evaluate_document(truth, final)["fields"]
    did = truth["document_id"]
    metrics, _ = K.recovery_metrics(a, b, {did: base}, {did: final}, "E", "F")
    return {m.name.split("[")[0]: m for m in metrics}, truth


def test_recovery_that_fixes_a_wrong_value_is_a_success(kk):  # 17
    m, _ = _recovery(kk, before="3201010101019999", after=None)
    assert m["recovery_success_rate"].score == 1.0 and m["absolute_accuracy_improvement"].score > 0


def test_recovery_that_breaks_a_right_value_is_a_regression(kk):  # 18
    m, _ = _recovery(kk, before=None, after="3201010101019999")
    assert m["correct_to_incorrect_regression_rate"].score == pytest.approx(1 / 3)
    assert m["destructive_correction_rate"].score == 1.0 and m["absolute_accuracy_improvement"].score < 0


def test_retry_counts_come_from_the_recovery_record(kk):  # 19 (the bound itself: tests/agentic/test_graph.py)
    m, _ = _recovery(kk, before=None, after=None, retries=3)
    assert m["average_retries_per_document"].score == 3 and m["average_retries_per_field"].score == 1.0


# ---- 22-25: masking, arithmetic, empty denominators, leakage --------------------------------------------

def test_reports_mask_identity_numbers_and_names_by_default(tmp_path):  # 22
    assert REP.mask("nik", "3201010101010001") == "*" * 14 + "01"
    assert REP.mask("nama_lengkap", "SARI KUSUMA") == "S*** K*****"
    row = {"field": "nik", "truth": REP.mask("nik", "3201010101010001"), "pred": REP.mask("nik", "3201010101010002")}
    REP.write_run(tmp_path, config={}, manifest={"data_kind": "synthetic", "documents": []}, metrics={},
                  tables={"error_analysis": [row]}, targets=[], charts=[], summary_md="")
    assert "3201010101010001" not in (tmp_path / "error_analysis.csv").read_text(encoding="utf-8")


def test_specification_examples_are_computed_exactly(kk):  # 23
    truth, pred, _ = kk("members_5")
    pred["members"].pop()
    _, m = scores(truth, pred)  # ground truth 5 members, 4 correct predicted
    assert m["member_count_accuracy"].score == 0
    assert m["member_precision"].score == 1.0 and m["member_recall"].score == 0.8
    assert m["member_f1"].score == pytest.approx(0.8889, abs=1e-4) and m["missing_member_rate"].numerator == 1
    truth, pred, _ = kk("members_3")
    b_rows = [copy.deepcopy(member(pred, k)["rows"]["B"]) for k in (1, 2, 3)]
    member(pred, 2)["rows"]["B"], member(pred, 3)["rows"]["B"] = b_rows[2], b_rows[1]  # A1-B1, A2-B3, A3-B2
    _, m = scores(truth, pred)
    assert m["linking_precision"].score == pytest.approx(1 / 3)
    truth, pred, _ = kk("long_name")  # 4 members: 2 has a wrong NIK, 4 a wrong relationship
    member(pred, 2)["fields"]["nik"]["value"] = "3201010101019999"
    member(pred, 4)["fields"]["status_hubungan"]["value"] = "FAMILI LAIN"
    _, m = scores(truth, pred)
    assert m["member_exact_match"].score == 0.5
    assert T.error_rate("KARTU", "KARTA") == {"S": 1, "D": 0, "I": 0, "N": 5, "errors": 1, "rate": 0.2}
    assert T.error_rate(["NIK", "SAYA"], ["NIK"])["rate"] == 0.5


def test_empty_denominators_are_not_applicable_never_zero_or_one():  # 24
    assert ratio(0, 0) is None and wilson(0, 0) == (None, None)
    m = proportion("x", "L", "d", 0, 0, 0)
    assert m.score is None and judge(m, ">=", 0.9) == NOT_EVALUATED
    assert T.error_rate("", "")["rate"] is None and T.error_rate("", "ABC")["I"] == 3
    assert judge(not_evaluated("y", "L", "d", "reason"), ">=", 0.5) == NOT_EVALUATED
    assert REP.fmt(None) == "N/A"


def test_targets_need_the_whole_interval_on_one_side():  # 24, 40
    all_right_small = proportion("f", "L", "d", 13, 13, 13, unit="field", clusters=[(1, 1)] * 13)
    assert all_right_small.ci_low < 0.995 and judge(all_right_small, ">=", 0.995) == INSUFFICIENT
    assert judge(proportion("f", "L", "d", 10, 100, 100), ">=", 0.9) == FAIL
    assert judge(proportion("f", "L", "d", 0, 5000, 5000), "<=", 0.001) == PASS


def test_dataset_splits_keep_households_together_and_lock_the_test_set(tmp_path):  # 25
    assert all(D.split_of(h) == D.split_of(h) for h in ("h1", "h2"))
    truth = D.render_source("kk-a", "members_3", "kk-2016", 0)[1]
    gt = tmp_path / "ground_truth"
    gt.mkdir()
    (gt / "a.json").write_text(json.dumps(truth), encoding="utf-8")
    (gt / "b.json").write_text(json.dumps(truth), encoding="utf-8")
    docs = [{"document_id": d, "household_id": truth["household_id"], "source_document_id": truth["source_document_id"],
             "split": s, "ground_truth": f"ground_truth/{d}.json", "sha256_ground_truth": d}
            for d, s in (("a", "train"), ("b", "test"))]
    problems = D.leakage(docs, tmp_path)
    assert any(p.startswith("household") for p in problems) and any(p.startswith("nik") for p in problems)
    (tmp_path / "metadata").mkdir()
    D._check_lock(tmp_path, docs, relock=False)
    with pytest.raises(ValueError, match="frozen test ground truth changed"):
        D._check_lock(tmp_path, [{**docs[1], "sha256_ground_truth": "edited"}], relock=False)


# ---- 27-30: pairing, duplicates, unmatched rows, linking despite perfect text ----------------------------

def test_multi_page_tables_pair_across_pages(kk):  # 27
    truth, pred, _ = kk("multi_page")
    assert {t["table_id"]: t["page"] for t in truth["tables"]} == {"A": 1, "B": 2}
    ev, m = scores(truth, pred)
    assert ev["document"]["links_correct"] == ev["document"]["links_truth"] == 6 and m["linking_f1"].score == 1.0


def test_two_predictions_on_one_row_are_a_duplicate_member(kk):  # 28
    truth, pred, _ = kk("members_3")
    pred["members"].append({**copy.deepcopy(member(pred, 2)), "pred_id": "P9"})
    ev, m = scores(truth, pred)
    assert ev["document"]["duplicates"] == 1 and m["duplicate_member_rate"].score == 0.25
    assert m["member_recall"].score == 1.0 and m["member_count_accuracy"].score == 0.0


def test_unmatched_rows_and_their_values_are_kept_and_counted(kk):  # 29
    truth, pred, _ = kk("members_3")
    stray = copy.deepcopy(member(pred, 1))
    stray.update(pred_id="P9", bbox=[0.03, 0.9, 0.97, 0.92], rows={"A": {"page": 1, "bbox": [0.03, 0.9, 0.97, 0.92]},
                                                                  "B": None})
    pred["members"].append(stray)
    member(pred, 3)["rows"]["B"] = {"page": 1, "bbox": [0.03, 0.95, 0.97, 0.97]}
    ev, m = scores(truth, pred)
    assert ev["document"]["false_members"] == 1 and ev["document"]["links_unmatched"] == 1
    assert m["spurious_field_rate"].numerator >= 1 and m["unmatched_entity_rate"].numerator == 1


def test_swapped_relationship_rows_fail_despite_perfect_text(kk):  # 30, mandatory regression
    truth, pred, _ = kk("members_3")
    swap_b_rows(pred, 2, 3)
    text = T.metrics([T.document_text(truth, pred)])
    found = {x.name: x.score for x in text}
    assert found["char_error_rate_raw"] == 0 and found["word_error_rate_raw"] == 0
    ev, m = scores(truth, pred)
    assert ev["document"]["links_wrong"] == 2 and m["linking_f1"].score == pytest.approx(1 / 3)
    assert m["member_exact_match"].score == pytest.approx(1 / 3)
    assert m["cross_member_contamination_rate"].score == pytest.approx(2 / 3)
    assert not ev["document"]["document_exact"] and not ev["document"]["relationship_table_exact"]
    assert ev["document"]["identity_table_exact"]


# ---- levels 2 and 3 on the oracle -------------------------------------------------------------------------

def test_layout_and_table_structure_are_perfect_on_the_oracle_and_not_scored_without_a_detector(kk):
    truth, pred, _ = kk("members_3")
    layout = {m.name: m for m in LAY.metrics([(truth, pred)])}
    assert layout["layout_identity_table_f1"].score == 1.0 and layout["layout_map_50"].score == pytest.approx(1.0)
    tables = {m.name: m for m in TB.metrics([TB.document_tables(truth, pred)])}
    assert tables["table_detection_accuracy"].score == 1.0 and tables["teds"].score == pytest.approx(1.0)
    assert tables["row_detection_f1"].score == 1.0 and tables["cell_content_exact_match"].score == 1.0
    for t in pred["tables"]:
        t["detected"] = False
    pred["regions"], pred["region_classes"] = [], []
    tables = {m.name: m for m in TB.metrics([TB.document_tables(truth, pred)])}
    assert tables["table_detection_accuracy"].score is None
    assert {m.name: m for m in LAY.metrics([(truth, pred)])}["layout_map_50"].score is None


def test_teds_counts_structure_and_content_apart():
    rows = [["1", "ANDI"], ["2", "BUDI"]]
    assert TB.teds(rows, rows) == 1.0
    assert TB.teds(rows, [["1", "ANDI"], ["2", "BUDl"]]) < 1.0
    assert TB.teds(rows, [["1", "ANDI"], ["2", "BUDl"]], structure_only=True) == 1.0
    assert TB.teds(rows, [["1", "ANDI"]], structure_only=True) < 1.0
