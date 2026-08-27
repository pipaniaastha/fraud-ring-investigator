"""
Tests for the audit trail builder (FEATURES.md section 5): every
transaction gets exactly one record, rules-only cases never carry AI
fields, AI-investigated cases carry the full evidence chain, and the
recommended action is never a block/ban regardless of source.
"""

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ai_investigator import config as ai_config  # noqa: E402
from src.ai_investigator.investigator import Investigation  # noqa: E402
from src.audit.human_decisions import record_human_decision  # noqa: E402
from src.audit.log import build_audit_log, load_audit_log_lines, write_audit_log  # noqa: E402
from src.audit.policy_gate import ALLOW, BLOCK, HIGH_IMPACT_AMOUNT_THRESHOLD, REVIEW  # noqa: E402


def _fake_result(clean_amount=500.0):
    transactions = pd.DataFrame([
        {
            "txn_id": "clean1", "timestamp": pd.Timestamp("2026-08-10 09:00:00"), "amount": clean_amount,
            "verdict": "CLEAN", "rule_score": 0, "fired_rules": [], "evidence": [],
        },
        {
            "txn_id": "fraud1", "timestamp": pd.Timestamp("2026-08-10 10:00:00"), "amount": 1200.0,
            "verdict": "FRAUD_LIKELY", "rule_score": 45, "fired_rules": ["device_ip_ring"],
            "evidence": [{"rule": "device_ip_ring", "points": 45, "cluster_id": "cl_abc123"}],
        },
        {
            "txn_id": "ambig1", "timestamp": pd.Timestamp("2026-08-10 11:00:00"), "amount": 900.0,
            "verdict": "AMBIGUOUS", "rule_score": 25, "fired_rules": ["isolated_anomaly"],
            "evidence": [{"rule": "isolated_anomaly", "points": 25, "cluster_id": None}],
        },
    ])
    return {"transactions": transactions}


def _fake_investigation():
    return Investigation(
        txn_id="ambig1", conclusion="LIKELY_FRAUD", model_conclusion="LIKELY_FRAUD",
        overridden=False, evidence=[{"txn_id": "ambig1", "signal": "isolated_anomaly", "detail": "x"}],
        rejected_evidence=[], reasoning_summary="test", confidence=0.5,
        recommended_action=ai_config.ACTION_REVIEW, model="claude-opus-5", attempts=[{"attempt": 1, "succeeded": True}],
    )


def test_one_record_per_transaction():
    records = build_audit_log(_fake_result(), {})
    assert len(records) == 3
    assert {r.txn_id for r in records} == {"clean1", "fraud1", "ambig1"}


def test_rules_only_records_have_no_ai_fields():
    records = build_audit_log(_fake_result(), {})
    clean_record = next(r for r in records if r.txn_id == "clean1")
    fraud_record = next(r for r in records if r.txn_id == "fraud1")

    assert clean_record.source == "rules_engine"
    assert clean_record.ai_conclusion is None
    assert clean_record.recommended_action == ai_config.ACTION_NO_ACTION

    assert fraud_record.source == "rules_engine"
    assert fraud_record.ai_conclusion is None
    assert fraud_record.recommended_action == ai_config.ACTION_REVIEW
    assert fraud_record.cluster_ids == ["cl_abc123"]


def test_ambiguous_record_without_investigation_has_no_ai_fields():
    records = build_audit_log(_fake_result(), {})
    ambig_record = next(r for r in records if r.txn_id == "ambig1")
    assert ambig_record.source == "rules_engine"
    assert ambig_record.ai_conclusion is None


def test_ambiguous_record_with_investigation_carries_full_ai_chain():
    investigations = {"ambig1": _fake_investigation()}
    records = build_audit_log(_fake_result(), investigations)
    ambig_record = next(r for r in records if r.txn_id == "ambig1")

    assert ambig_record.source == "ai_investigation"
    assert ambig_record.ai_conclusion == "LIKELY_FRAUD"
    assert ambig_record.ai_confidence == 0.5
    assert len(ambig_record.ai_evidence) == 1
    assert ambig_record.recommended_action == ai_config.ACTION_REVIEW


def test_no_record_ever_recommends_a_block_or_ban():
    investigations = {"ambig1": _fake_investigation()}
    records = build_audit_log(_fake_result(), investigations)
    for r in records:
        assert "BLOCK" not in r.recommended_action
        assert "BAN" not in r.recommended_action


def test_write_and_reload_round_trips(tmp_path):
    records = build_audit_log(_fake_result(), {"ambig1": _fake_investigation()})
    out_path = tmp_path / "audit_log.jsonl"
    write_audit_log(records, out_path)

    loaded = load_audit_log_lines(out_path)
    assert len(loaded) == 3
    assert {r["txn_id"] for r in loaded} == {"clean1", "fraud1", "ambig1"}

    # sanity: it's genuinely one JSON object per line, not one big blob
    lines = out_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    for line in lines:
        json.loads(line)  # must not raise


def test_gate_decision_present_on_every_record_and_never_block():
    records = build_audit_log(_fake_result(), {"ambig1": _fake_investigation()})
    for r in records:
        assert r.gate_decision in (ALLOW, REVIEW)
        assert r.gate_decision != BLOCK


def test_confidently_clean_low_amount_is_gated_to_allow():
    records = build_audit_log(_fake_result(clean_amount=500.0), {})
    clean_record = next(r for r in records if r.txn_id == "clean1")
    assert clean_record.gate_decision == ALLOW


def test_high_impact_amount_overrides_a_confident_clean_verdict():
    records = build_audit_log(_fake_result(clean_amount=HIGH_IMPACT_AMOUNT_THRESHOLD + 1), {})
    clean_record = next(r for r in records if r.txn_id == "clean1")
    assert clean_record.rules_verdict == "CLEAN"
    assert clean_record.gate_decision == REVIEW


def test_human_decision_is_merged_into_the_matching_record():
    decision = record_human_decision("clean1", BLOCK, reviewer="alice", notes="confirmed via out-of-band check")
    records = build_audit_log(_fake_result(), {}, human_decisions={"clean1": decision})

    clean_record = next(r for r in records if r.txn_id == "clean1")
    other_record = next(r for r in records if r.txn_id == "fraud1")

    assert clean_record.human_decision == BLOCK
    assert clean_record.human_reviewer == "alice"
    assert clean_record.human_notes == "confirmed via out-of-band check"
    assert clean_record.gate_decision == ALLOW  # the automated gate output is untouched by the human override
    assert other_record.human_decision is None
