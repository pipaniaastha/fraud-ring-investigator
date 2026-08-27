"""
Tests for the explicit policy gate and human decision capture
(FEATURES.md section 4). The core claim under test: gate() can never
produce BLOCK under any input, and both "low confidence" and "high impact"
always route to REVIEW regardless of the other.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.audit.human_decisions import (  # noqa: E402
    load_human_decisions,
    latest_decision_by_txn_id,
    record_human_decision,
    append_human_decision,
)
from src.audit.policy_gate import ALLOW, BLOCK, HIGH_IMPACT_AMOUNT_THRESHOLD, REVIEW, gate  # noqa: E402


def test_confident_no_action_and_low_amount_is_allowed():
    assert gate(recommended_action="RECOMMEND_NO_ACTION", amount=500.0) == ALLOW


def test_low_confidence_monitor_always_reviewed_regardless_of_amount():
    assert gate(recommended_action="RECOMMEND_MONITOR", amount=1.0) == REVIEW


def test_recommend_review_always_reviewed():
    assert gate(recommended_action="RECOMMEND_REVIEW", amount=1.0) == REVIEW


def test_high_impact_amount_forces_review_even_when_confidently_clean():
    assert gate(recommended_action="RECOMMEND_NO_ACTION", amount=HIGH_IMPACT_AMOUNT_THRESHOLD) == REVIEW
    assert gate(recommended_action="RECOMMEND_NO_ACTION", amount=HIGH_IMPACT_AMOUNT_THRESHOLD + 1) == REVIEW


def test_amount_just_under_threshold_with_confident_clean_is_allowed():
    assert gate(recommended_action="RECOMMEND_NO_ACTION", amount=HIGH_IMPACT_AMOUNT_THRESHOLD - 1) == ALLOW


def test_unknown_amount_never_auto_allowed():
    assert gate(recommended_action="RECOMMEND_NO_ACTION", amount=None) == REVIEW


@pytest.mark.parametrize("recommended_action", ["RECOMMEND_REVIEW", "RECOMMEND_MONITOR", "RECOMMEND_NO_ACTION"])
@pytest.mark.parametrize("amount", [0.0, 500.0, HIGH_IMPACT_AMOUNT_THRESHOLD, 1_000_000.0, None])
def test_gate_never_returns_block_under_any_input(recommended_action, amount):
    assert gate(recommended_action=recommended_action, amount=amount) != BLOCK


def test_record_human_decision_requires_valid_decision():
    with pytest.raises(ValueError):
        record_human_decision("t1", "MAYBE", reviewer="alice")


def test_record_human_decision_requires_a_reviewer():
    with pytest.raises(ValueError):
        record_human_decision("t1", ALLOW, reviewer="   ")


def test_record_human_decision_can_be_block():
    """Unlike gate(), a human genuinely can record BLOCK -- that's the point."""
    decision = record_human_decision("t1", BLOCK, reviewer="alice", notes="confirmed fraud ring")
    assert decision.decision == BLOCK
    assert decision.reviewer == "alice"


def test_append_and_load_round_trips(tmp_path):
    path = tmp_path / "human_decisions.jsonl"
    d1 = record_human_decision("t1", REVIEW, reviewer="alice")
    d2 = record_human_decision("t2", BLOCK, reviewer="bob", notes="ring confirmed")
    append_human_decision(d1, path)
    append_human_decision(d2, path)

    loaded = load_human_decisions(path)
    assert len(loaded) == 2
    assert {d.txn_id for d in loaded} == {"t1", "t2"}


def test_load_human_decisions_on_missing_file_returns_empty():
    assert load_human_decisions("does/not/exist.jsonl") == []


def test_latest_decision_wins_on_repeated_review(tmp_path):
    path = tmp_path / "human_decisions.jsonl"
    append_human_decision(record_human_decision("t1", REVIEW, reviewer="alice", notes="first pass"), path)
    append_human_decision(record_human_decision("t1", BLOCK, reviewer="alice", notes="confirmed on recheck"), path)

    latest = latest_decision_by_txn_id(path)
    assert latest["t1"].decision == BLOCK
    assert latest["t1"].notes == "confirmed on recheck"
