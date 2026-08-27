"""
Tests for the rule dry-run overrides (FEATURES.md section 8: "flip a rule
on/off, watch the cluster decision change live") -- scoring.score_transactions'
rule_points/threshold parameters and pipeline.run_pipeline's passthrough.
Run against the real data/dev_set.csv (free, deterministic layer only).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.rules_engine import config as rules_config  # noqa: E402
from src.rules_engine.pipeline import run_pipeline  # noqa: E402

DEV_SET = Path(__file__).resolve().parents[1] / "data" / "dev_set.csv"


@pytest.fixture(scope="module")
def baseline_result():
    return run_pipeline(str(DEV_SET))


def test_default_call_matches_config_exactly(baseline_result):
    overridden = run_pipeline(str(DEV_SET), rule_points=dict(rules_config.RULE_POINTS))
    assert list(overridden["transactions"]["verdict"]) == list(baseline_result["transactions"]["verdict"])
    assert list(overridden["transactions"]["rule_score"]) == list(baseline_result["transactions"]["rule_score"])


def test_disabling_device_ip_ring_changes_some_verdicts(baseline_result):
    baseline_fraud = set(
        baseline_result["transactions"].loc[baseline_result["transactions"]["verdict"] == "FRAUD_LIKELY", "txn_id"]
    )
    disabled = {k: v for k, v in rules_config.RULE_POINTS.items() if k != "device_ip_ring"}
    result = run_pipeline(str(DEV_SET), rule_points=disabled)
    disabled_fraud = set(
        result["transactions"].loc[result["transactions"]["verdict"] == "FRAUD_LIKELY", "txn_id"]
    )
    # some txns that were FRAUD_LIKELY purely on device_ip_ring's 45 points
    # must no longer be, since that rule can no longer fire at all
    assert disabled_fraud < baseline_fraud
    assert len(disabled_fraud) < len(baseline_fraud)


def test_removing_every_rule_makes_everything_clean(baseline_result):
    result = run_pipeline(str(DEV_SET), rule_points={})
    verdicts = set(result["transactions"]["verdict"].unique())
    assert verdicts <= {"CLEAN", "INSUFFICIENT_DATA"}
    assert (result["transactions"]["rule_score"] == 0).all()


def test_raising_the_threshold_can_only_reduce_fraud_flags(baseline_result):
    baseline_fraud_count = int((baseline_result["transactions"]["verdict"] == "FRAUD_LIKELY").sum())
    stricter = run_pipeline(str(DEV_SET), high_confidence_threshold=100)
    stricter_fraud_count = int((stricter["transactions"]["verdict"] == "FRAUD_LIKELY").sum())
    assert stricter_fraud_count <= baseline_fraud_count


def test_lowering_the_threshold_can_only_increase_fraud_flags(baseline_result):
    baseline_fraud_count = int((baseline_result["transactions"]["verdict"] == "FRAUD_LIKELY").sum())
    looser = run_pipeline(str(DEV_SET), high_confidence_threshold=5)
    looser_fraud_count = int((looser["transactions"]["verdict"] == "FRAUD_LIKELY").sum())
    assert looser_fraud_count >= baseline_fraud_count


def test_clustering_is_unaffected_by_rule_point_overrides(baseline_result):
    """The expensive part (clustering/spike detection) must not silently
    re-run differently -- only scoring should change."""
    result = run_pipeline(str(DEV_SET), rule_points={})
    assert len(result["device_ip_clusters"]) == len(baseline_result["device_ip_clusters"])
    assert len(result["geo_anomalies"]) == len(baseline_result["geo_anomalies"])
