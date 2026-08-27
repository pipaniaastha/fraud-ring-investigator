"""
Tests for the data-completeness gate (FEATURES.md section 7: missing/
incomplete data must make the system say so, never guess). Uses small
synthetic DataFrames -- deliberately corrupted, unlike the real dev set,
which is always complete (see test_rules_engine.py's companion test).
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.rules_engine.completeness import assess_completeness, missing_fields_for_row  # noqa: E402
from src.rules_engine.pipeline import run_pipeline  # noqa: E402

COMPLETE_ROW = {
    "txn_id": "t1", "timestamp": pd.Timestamp("2026-08-10 10:00:00"),
    "customer_id": "c1", "amount": 500.0, "status": "success",
    "device_id": "dev_1", "ip_address": "1.2.3.4", "card_bin": "123456",
}


def _row(**overrides):
    data = {**COMPLETE_ROW, **overrides}
    return pd.Series(data)


def test_complete_row_has_no_gaps():
    assert missing_fields_for_row(_row()) == []


def test_missing_required_field_is_flagged():
    row = _row(amount=None)
    gaps = missing_fields_for_row(row)
    assert "amount" in gaps


def test_missing_all_identity_fields_is_flagged():
    row = _row(device_id=None, ip_address=None, card_bin=None)
    gaps = missing_fields_for_row(row)
    assert any("device_id" in g for g in gaps)


def test_missing_only_some_identity_fields_is_fine():
    """Only card_bin missing (common in real data -- not everyone pays by card)
    is NOT a completeness failure, since device_id/ip_address are still present."""
    row = _row(card_bin=None)
    assert missing_fields_for_row(row) == []


def test_missing_timestamp_is_flagged():
    row = _row(timestamp=None)
    assert "timestamp" in missing_fields_for_row(row)


def test_assess_completeness_on_a_dataframe():
    df = pd.DataFrame([
        _row(),
        _row(txn_id="t2", amount=None),
        _row(txn_id="t3", device_id=None, ip_address=None, card_bin=None),
    ])
    result = assess_completeness(df)
    assert result.set_index("txn_id")["is_complete"].to_dict() == {"t1": True, "t2": False, "t3": False}


def test_pipeline_flags_incomplete_rows_as_insufficient_data(tmp_path):
    """
    End-to-end: run the real pipeline against a small CSV with one
    deliberately corrupted row (missing device_id, ip_address, and
    card_bin) and confirm it comes out INSUFFICIENT_DATA, not silently
    CLEAN just because no rule had anything to check.
    """
    csv_path = tmp_path / "mini.csv"
    rows = [
        {
            "txn_id": "good1", "timestamp": "2026-08-10 09:00:00", "merchant_id": "m_1",
            "merchant_category": "electronics", "customer_id": "c_1", "amount": 500.0,
            "payment_method": "upi", "card_bin": "123456", "device_id": "dev_1",
            "ip_address": "1.2.3.4", "city": "Mumbai", "lat": 19.0, "lon": 72.8,
            "status": "success", "is_fraud": False, "fraud_type": "", "ring_id": "", "ambiguous": False,
        },
        {
            "txn_id": "corrupt1", "timestamp": "2026-08-10 10:00:00", "merchant_id": "m_2",
            "merchant_category": "fashion", "customer_id": "c_2", "amount": 300.0,
            "payment_method": "card", "card_bin": "", "device_id": "",
            "ip_address": "", "city": "Delhi", "lat": 28.6, "lon": 77.2,
            "status": "success", "is_fraud": False, "fraud_type": "", "ring_id": "", "ambiguous": False,
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)

    result = run_pipeline(str(csv_path))
    txns = result["transactions"].set_index("txn_id")

    assert txns.loc["good1", "verdict"] != "INSUFFICIENT_DATA"
    assert txns.loc["corrupt1", "verdict"] == "INSUFFICIENT_DATA"
