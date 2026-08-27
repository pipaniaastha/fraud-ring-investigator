"""
Sanity tests for the deterministic rules engine (Day 2). These check that
the engine, run against the real dev_set.csv without ever reading its
ground-truth columns as input, recovers the embedded abuse patterns and
does NOT falsely flag the deliberately-embedded legitimate noise.

This is not the Day 7 evaluation harness -- it's a regression guard so a
future change to thresholds/clustering can't silently break what Day 2
already got working.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.rules_engine.pipeline import run_pipeline  # noqa: E402

DEV_SET = Path(__file__).resolve().parents[1] / "data" / "dev_set.csv"


@pytest.fixture(scope="module")
def result():
    return run_pipeline(str(DEV_SET))


def test_every_transaction_gets_a_verdict(result):
    txns = result["transactions"]
    assert txns["verdict"].notna().all()
    assert set(txns["verdict"].unique()) <= {"FRAUD_LIKELY", "CLEAN", "AMBIGUOUS", "INSUFFICIENT_DATA"}


def test_no_insufficient_data_on_the_real_dev_set(result):
    """
    Every real dev-set row has device_id/timestamp/customer_id/amount/status,
    so INSUFFICIENT_DATA should never fire here -- it's a defensive gate for
    malformed input, exercised deliberately in test_completeness.py, not a
    pattern the current dataset triggers on its own.
    """
    txns = result["transactions"]
    assert (txns["verdict"] != "INSUFFICIENT_DATA").all()


def test_recovers_all_embedded_rings(result):
    """Every injected ring_id should show up in at least one cluster type."""
    txns = result["transactions"]
    ring_ids = set(txns["ring_id"].dropna().unique())

    clustered_txn_ids = set()
    for key in ("device_ip_clusters", "device_only_clusters", "bin_burst_clusters"):
        for txn_ids in result[key]["txn_ids"]:
            clustered_txn_ids.update(txn_ids)
    for txn_ids in result["geo_anomalies"]["txn_ids"]:
        clustered_txn_ids.update(txn_ids)

    for ring_id in ring_ids:
        ring_txn_ids = set(txns.loc[txns["ring_id"] == ring_id, "txn_id"])
        assert ring_txn_ids & clustered_txn_ids, f"ring {ring_id} was never clustered"


def test_no_false_positives_among_resolved(result):
    """Rules should never confidently call a legitimate transaction fraud."""
    txns = result["transactions"]
    false_positives = txns[(txns["verdict"] == "FRAUD_LIKELY") & (~txns["is_fraud"].astype(bool))]
    assert len(false_positives) == 0, false_positives[["txn_id", "fired_rules"]].to_string()


def test_no_missed_fraud_among_resolved(result):
    """Rules should never confidently wave through a genuinely fraudulent transaction."""
    txns = result["transactions"]
    false_negatives = txns[(txns["verdict"] == "CLEAN") & (txns["is_fraud"].astype(bool))]
    assert len(false_negatives) == 0, false_negatives[["txn_id", "fraud_type"]].to_string()


def test_legit_noise_shared_ip_not_auto_flagged(result):
    """
    Shared IP with distinct devices (office/home wifi) must never alone
    resolve to FRAUD_LIKELY -- only a shared DEVICE is a ring signal.
    """
    ip_only = result["ip_only_reviewed"]
    assert len(ip_only) > 0, "expected the dataset's legit-noise IP groups to be reviewed"

    txns = result["transactions"]
    reviewed_ids = {tid for ids in ip_only["txn_ids"] for tid in ids}
    reviewed_txns = txns[txns["txn_id"].isin(reviewed_ids)]
    assert (reviewed_txns["verdict"] != "FRAUD_LIKELY").all()


def test_deliberately_ambiguous_cases_are_not_auto_resolved(result):
    """The dataset's genuinely-50/50 cases must not be confidently resolved either way."""
    txns = result["transactions"]
    ambiguous_ground_truth = txns[txns["ambiguous"].astype(bool)]
    assert (ambiguous_ground_truth["verdict"] == "AMBIGUOUS").all()


def test_majority_resolved_without_ai(result):
    """The deterministic layer's job is to resolve the obvious majority alone."""
    txns = result["transactions"]
    resolved_frac = (txns["verdict"] != "AMBIGUOUS").mean()
    assert resolved_frac > 0.75


def test_spike_detection_adapts_to_time_of_day(result):
    """Baseline should differ across hours of day, not be one flat number."""
    spike_buckets = result["spike_buckets"]
    hourly_means = spike_buckets.dropna(subset=["baseline_mean"]).groupby(
        spike_buckets.dropna(subset=["baseline_mean"]).index.hour
    )["baseline_mean"].mean()
    assert hourly_means.max() > hourly_means.min() * 1.5
