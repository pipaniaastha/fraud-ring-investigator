"""
Tests for the evaluation harness (FEATURES.md section 6): combine.py's
prediction/root-cause logic, metrics.py's confusion matrix/rates/sweep, and
cost.py's methodology. Everything here runs against small synthetic
DataFrames or the free-to-compute rules engine on data/dev_set.csv --
data/held_out_set.csv is never touched by this file.
"""

import math
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ai_investigator.investigator import Investigation  # noqa: E402
from src.evaluation import cost as cost_module  # noqa: E402
from src.evaluation.combine import (  # noqa: E402
    PREDICTED_CLEAN,
    PREDICTED_FRAUD,
    UNRESOLVED,
    build_predictions,
    combine_prediction,
    infer_root_cause,
)
from src.evaluation.metrics import (  # noqa: E402
    confusion_matrix,
    investigation_coverage,
    measure_rules_engine_throughput,
    root_cause_accuracy,
    sweep_thresholds,
    unresolved_rate,
)

DEV_SET = Path(__file__).resolve().parents[1] / "data" / "dev_set.csv"


# --- combine_prediction ---

def test_fraud_likely_is_predicted_fraud():
    assert combine_prediction("FRAUD_LIKELY", None) == PREDICTED_FRAUD


def test_clean_is_predicted_clean():
    assert combine_prediction("CLEAN", None) == PREDICTED_CLEAN


def test_insufficient_data_is_unresolved():
    assert combine_prediction("INSUFFICIENT_DATA", None) == UNRESOLVED


def test_ambiguous_with_likely_fraud_is_predicted_fraud():
    assert combine_prediction("AMBIGUOUS", "LIKELY_FRAUD") == PREDICTED_FRAUD


def test_ambiguous_with_likely_legitimate_is_predicted_clean():
    assert combine_prediction("AMBIGUOUS", "LIKELY_LEGITIMATE") == PREDICTED_CLEAN


def test_ambiguous_with_insufficient_evidence_is_unresolved():
    assert combine_prediction("AMBIGUOUS", "INSUFFICIENT_EVIDENCE") == UNRESOLVED


def test_ambiguous_with_no_investigation_at_all_is_unresolved():
    assert combine_prediction("AMBIGUOUS", None) == UNRESOLVED


def test_unknown_verdict_raises():
    with pytest.raises(ValueError):
        combine_prediction("SOMETHING_ELSE", None)


# --- infer_root_cause ---

def test_root_cause_from_highest_point_rule():
    evidence = [
        {"rule": "spike_window", "points": 15, "cluster_id": None},
        {"rule": "device_ip_ring", "points": 45, "cluster_id": "cl_1"},
    ]
    assert infer_root_cause(evidence, None) == "device_ip_ring"


def test_root_cause_maps_card_testing_variants_to_one_label():
    assert infer_root_cause([{"rule": "card_testing_bin_burst", "points": 40}], None) == "card_testing"
    assert infer_root_cause([{"rule": "card_testing_device_ip", "points": 45}], None) == "card_testing"


def test_root_cause_falls_back_to_ai_evidence_when_no_rule_evidence():
    ai_evidence = [{"txn_id": "t1", "signal": "transaction_field", "detail": "x"},
                   {"txn_id": "t1", "signal": "geography_anomaly", "detail": "y"}]
    assert infer_root_cause([], ai_evidence) == "geography_anomaly"


def test_root_cause_none_when_nothing_to_point_to():
    assert infer_root_cause([], None) is None
    assert infer_root_cause([], []) is None


# --- build_predictions ---

def _fake_result():
    transactions = pd.DataFrame([
        {  # true positive: rules-engine resolved, correctly fraud
            "txn_id": "tp1", "verdict": "FRAUD_LIKELY", "rule_score": 45,
            "evidence": [{"rule": "device_ip_ring", "points": 45, "cluster_id": "c1"}],
            "is_fraud": True, "fraud_type": "device_ip_ring",
        },
        {  # false positive: rules-engine resolved fraud, actually legit
            "txn_id": "fp1", "verdict": "FRAUD_LIKELY", "rule_score": 45,
            "evidence": [{"rule": "device_ip_ring", "points": 45, "cluster_id": "c2"}],
            "is_fraud": False, "fraud_type": None,
        },
        {  # true negative
            "txn_id": "tn1", "verdict": "CLEAN", "rule_score": 0, "evidence": [],
            "is_fraud": False, "fraud_type": None,
        },
        {  # false negative
            "txn_id": "fn1", "verdict": "CLEAN", "rule_score": 0, "evidence": [],
            "is_fraud": True, "fraud_type": "card_testing",
        },
        {  # unresolved: insufficient data
            "txn_id": "insuff1", "verdict": "INSUFFICIENT_DATA", "rule_score": 0, "evidence": [],
            "is_fraud": False, "fraud_type": None,
        },
        {  # ambiguous, AI says fraud -- true positive via AI
            "txn_id": "ambig_fraud", "verdict": "AMBIGUOUS", "rule_score": 25,
            "evidence": [{"rule": "isolated_anomaly", "points": 25, "cluster_id": None}],
            "is_fraud": True, "fraud_type": "ambiguous_signal",
        },
        {  # ambiguous, no investigation available -- unresolved
            "txn_id": "ambig_noinv", "verdict": "AMBIGUOUS", "rule_score": 15,
            "evidence": [{"rule": "spike_window", "points": 15, "cluster_id": None}],
            "is_fraud": False, "fraud_type": None,
        },
    ])
    return {"transactions": transactions}


def _fake_investigation(txn_id, conclusion, evidence=None):
    return Investigation(
        txn_id=txn_id, conclusion=conclusion, model_conclusion=conclusion, overridden=False,
        evidence=evidence or [], rejected_evidence=[], reasoning_summary="test",
        confidence=0.5, recommended_action="RECOMMEND_REVIEW", model="claude-opus-5",
    )


def test_build_predictions_shapes_and_values():
    investigations = {
        "ambig_fraud": _fake_investigation(
            "ambig_fraud", "LIKELY_FRAUD",
            evidence=[{"txn_id": "ambig_fraud", "signal": "isolated_anomaly", "detail": "x"}],
        ),
    }
    predictions = build_predictions(_fake_result(), investigations)
    by_id = predictions.set_index("txn_id")

    assert by_id.loc["tp1", "prediction"] == PREDICTED_FRAUD
    assert by_id.loc["tp1", "root_cause"] == "device_ip_ring"
    assert by_id.loc["fp1", "prediction"] == PREDICTED_FRAUD
    assert by_id.loc["tn1", "prediction"] == PREDICTED_CLEAN
    assert by_id.loc["fn1", "prediction"] == PREDICTED_CLEAN
    assert by_id.loc["insuff1", "prediction"] == UNRESOLVED
    assert by_id.loc["ambig_fraud", "prediction"] == PREDICTED_FRAUD
    assert by_id.loc["ambig_fraud", "root_cause"] == "ambiguous_signal"
    assert by_id.loc["ambig_noinv", "prediction"] == UNRESOLVED


# --- confusion_matrix / unresolved_rate / root_cause_accuracy ---

def _predictions_fixture():
    investigations = {
        "ambig_fraud": _fake_investigation(
            "ambig_fraud", "LIKELY_FRAUD",
            evidence=[{"txn_id": "ambig_fraud", "signal": "isolated_anomaly", "detail": "x"}],
        ),
    }
    return build_predictions(_fake_result(), investigations)


def test_confusion_matrix_excludes_unresolved():
    cm = confusion_matrix(_predictions_fixture())
    # tp1 + ambig_fraud are TP, fp1 is FP, tn1 is TN, fn1 is FN;
    # insuff1 and ambig_noinv are UNRESOLVED and must not appear anywhere.
    assert cm.tp == 2
    assert cm.fp == 1
    assert cm.tn == 1
    assert cm.fn == 1
    assert cm.total == 5  # 7 total rows minus 2 unresolved


def test_confusion_matrix_derived_rates():
    cm = confusion_matrix(_predictions_fixture())
    assert cm.precision == pytest.approx(2 / 3)
    assert cm.recall == pytest.approx(2 / 3)
    assert cm.false_positive_rate == pytest.approx(1 / 2)


def test_unresolved_rate_is_over_all_rows_not_just_resolved():
    ur = unresolved_rate(_predictions_fixture())
    assert ur == pytest.approx(2 / 7)


def test_root_cause_accuracy_counts_matches_among_true_positives():
    rc = root_cause_accuracy(_predictions_fixture())
    # TPs: tp1 (root_cause=device_ip_ring, fraud_type=device_ip_ring -> match)
    #      ambig_fraud (root_cause=ambiguous_signal, fraud_type=ambiguous_signal -> match)
    assert rc["n"] == 2
    assert rc["matches"] == 2
    assert rc["accuracy"] == pytest.approx(1.0)


def test_root_cause_accuracy_empty_case_returns_nan_not_zero():
    empty = pd.DataFrame({"is_fraud": [], "prediction": [], "fraud_type": [], "root_cause": []})
    rc = root_cause_accuracy(empty)
    assert rc["n"] == 0
    assert math.isnan(rc["accuracy"])


# --- cost ---

def test_cost_per_false_positive_matches_stated_formula():
    expected = (cost_module.AVG_REVIEW_MINUTES / 60.0) * cost_module.ANALYST_HOURLY_COST_INR
    assert cost_module.cost_per_false_positive() == pytest.approx(expected)


def test_total_cost_scales_linearly_with_fp_count():
    per_fp = cost_module.cost_per_false_positive()
    assert cost_module.total_false_positive_cost(10) == pytest.approx(per_fp * 10)
    assert cost_module.total_false_positive_cost(0) == 0


def test_cost_overrides_change_the_result():
    default = cost_module.cost_per_false_positive()
    custom = cost_module.cost_per_false_positive(avg_review_minutes=10.0, analyst_hourly_cost_inr=1000.0)
    assert custom != default
    assert custom == pytest.approx((10.0 / 60.0) * 1000.0)


# --- sweep_thresholds ---

def test_sweep_thresholds_returns_one_row_per_threshold():
    transactions = pd.DataFrame({
        "rule_score": [0, 10, 50, 60, 0, 50],
        "is_fraud": [False, False, True, True, False, False],
    })
    sweep = sweep_thresholds(transactions, thresholds=[45, 55])
    assert list(sweep["threshold"]) == [45, 55]


def test_sweep_thresholds_higher_bar_can_only_reduce_or_hold_fraud_flags():
    transactions = pd.DataFrame({
        "rule_score": [10, 30, 46, 50, 70],
        "is_fraud": [False, False, True, True, True],
    })
    sweep = sweep_thresholds(transactions, thresholds=[45, 60])
    row_45 = sweep[sweep["threshold"] == 45].iloc[0]
    row_60 = sweep[sweep["threshold"] == 60].iloc[0]
    assert row_45["tp"] + row_45["fp"] >= row_60["tp"] + row_60["fp"]


def test_sweep_thresholds_fp_cost_matches_cost_module():
    transactions = pd.DataFrame({"rule_score": [50, 50], "is_fraud": [False, False]})
    sweep = sweep_thresholds(transactions, thresholds=[45])
    row = sweep.iloc[0]
    assert row["fp"] == 2
    assert row["fp_cost_inr"] == pytest.approx(cost_module.total_false_positive_cost(2))


# --- throughput (real dev_set.csv -- free, deterministic layer only) ---

# --- investigation_coverage ---

def test_investigation_coverage_partial_sample():
    cov = investigation_coverage(total_ambiguous=210, n_investigated=90)
    assert cov["total_ambiguous"] == 210
    assert cov["n_investigated"] == 90
    assert cov["n_uninvestigated"] == 120
    assert cov["coverage_rate"] == pytest.approx(90 / 210)


def test_investigation_coverage_full_sample():
    cov = investigation_coverage(total_ambiguous=207, n_investigated=207)
    assert cov["n_uninvestigated"] == 0
    assert cov["coverage_rate"] == pytest.approx(1.0)


def test_investigation_coverage_zero_ambiguous_is_nan_not_div_by_zero():
    cov = investigation_coverage(total_ambiguous=0, n_investigated=0)
    assert math.isnan(cov["coverage_rate"])


def test_throughput_measurement_against_real_dev_set():
    result, throughput = measure_rules_engine_throughput(str(DEV_SET))
    assert throughput["n_records"] == len(result["transactions"])
    assert throughput["n_records"] > 1000  # sanity: this is the real ~1636-row dev set
    assert throughput["elapsed_seconds"] > 0
    assert throughput["records_per_second"] > 0
