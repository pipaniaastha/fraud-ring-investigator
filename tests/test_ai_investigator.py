"""
Tests for the AI investigation layer's deterministic guardrail logic --
citation grounding, evidence-derived confidence, the hard insufficient-
evidence rule, and the recommended-action policy gate. These run with no
ANTHROPIC_API_KEY and make no network calls: everything under test here is
plain Python that runs regardless of what the model says, plus one
end-to-end test with the model call replaced by a canned response.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ai_investigator import client as ai_client  # noqa: E402
from src.ai_investigator import config as ai_config  # noqa: E402
from src.ai_investigator.evidence import CaseBundle  # noqa: E402
from src.ai_investigator.grounding import (  # noqa: E402
    compute_confidence,
    decide_recommended_action,
    enforce_hard_rules,
    validate_citations,
)
from src.ai_investigator.incomplete_data_simulation import investigate_with_missing_fields  # noqa: E402
from src.ai_investigator.investigator import investigate_all, investigate_case  # noqa: E402
from src.ai_investigator.schema import EvidenceCitation, ModelInvestigationOutput  # noqa: E402


def make_bundle(rule_score=20):
    return CaseBundle(
        subject_txn_id="t1",
        subject_transaction={"txn_id": "t1", "amount": 500},
        rule_score=rule_score,
        fired_rules=["isolated_anomaly"],
        cluster_context=[],
        known_txn_ids={"t1", "t2"},
        known_signals={"transaction_field", "isolated_anomaly"},
    )


def test_validate_citations_drops_unknown_txn_id():
    bundle = make_bundle()
    output = ModelInvestigationOutput(
        conclusion="LIKELY_FRAUD",
        evidence=[
            EvidenceCitation(txn_id="t1", signal="isolated_anomaly", detail="grounded"),
            EvidenceCitation(txn_id="t999_never_given", signal="isolated_anomaly", detail="hallucinated"),
        ],
        reasoning_summary="test",
    )
    validated, rejected = validate_citations(bundle, output)
    assert len(validated) == 1
    assert len(rejected) == 1
    assert rejected[0]["txn_id"] == "t999_never_given"


def test_validate_citations_drops_unknown_signal():
    bundle = make_bundle()
    output = ModelInvestigationOutput(
        conclusion="LIKELY_FRAUD",
        evidence=[EvidenceCitation(txn_id="t1", signal="made_up_signal", detail="hallucinated")],
        reasoning_summary="test",
    )
    validated, rejected = validate_citations(bundle, output)
    assert len(validated) == 0
    assert len(rejected) == 1


def test_hard_rule_forces_insufficient_evidence_when_ungrounded():
    conclusion, overridden = enforce_hard_rules("LIKELY_FRAUD", validated_evidence=[])
    assert conclusion == "INSUFFICIENT_EVIDENCE"
    assert overridden is True


def test_hard_rule_leaves_grounded_conclusion_alone():
    conclusion, overridden = enforce_hard_rules("LIKELY_FRAUD", validated_evidence=[{"txn_id": "t1"}])
    assert conclusion == "LIKELY_FRAUD"
    assert overridden is False


def test_confidence_increases_with_more_grounded_evidence_and_rule_strength():
    weak = compute_confidence(make_bundle(rule_score=5), validated_evidence=[], conclusion="LIKELY_FRAUD")
    strong = compute_confidence(
        make_bundle(rule_score=45), validated_evidence=[{}, {}, {}], conclusion="LIKELY_FRAUD"
    )
    assert 0.0 <= weak < strong <= 1.0


def test_insufficient_evidence_confidence_is_capped():
    conf = compute_confidence(
        make_bundle(rule_score=45), validated_evidence=[{}, {}, {}], conclusion="INSUFFICIENT_EVIDENCE"
    )
    assert conf <= ai_config.INSUFFICIENT_EVIDENCE_CONFIDENCE_CAP


def test_recommended_action_always_review_for_fraud_and_insufficient_evidence():
    assert decide_recommended_action("LIKELY_FRAUD", 0.9) == ai_config.ACTION_REVIEW
    assert decide_recommended_action("LIKELY_FRAUD", 0.1) == ai_config.ACTION_REVIEW
    assert decide_recommended_action("INSUFFICIENT_EVIDENCE", 0.9) == ai_config.ACTION_REVIEW


def test_recommended_action_never_a_block_or_ban():
    all_actions = {ai_config.ACTION_REVIEW, ai_config.ACTION_MONITOR, ai_config.ACTION_NO_ACTION}
    assert not any("BLOCK" in a or "BAN" in a for a in all_actions)


def test_recommended_action_no_action_only_for_confident_legitimate():
    assert decide_recommended_action("LIKELY_LEGITIMATE", 0.9) == ai_config.ACTION_NO_ACTION
    assert decide_recommended_action("LIKELY_LEGITIMATE", 0.1) == ai_config.ACTION_MONITOR


def _fake_result():
    transactions = pd.DataFrame([
        {
            "txn_id": "t1", "timestamp": pd.Timestamp("2026-08-10 10:00:00"), "customer_id": "c_001",
            "merchant_id": "m_001", "merchant_category": "electronics", "amount": 500.0,
            "payment_method": "upi", "card_bin": None, "device_id": "dev_1", "ip_address": "1.2.3.4",
            "city": "Mumbai", "status": "success",
            "rule_score": 25, "verdict": "AMBIGUOUS", "fired_rules": ["isolated_anomaly"],
            "evidence": [{"rule": "isolated_anomaly", "points": 25, "cluster_id": None}],
        },
    ])
    empty = pd.DataFrame(columns=["cluster_id", "txn_ids", "subtype"])
    return {
        "transactions": transactions,
        "device_ip_clusters": empty,
        "device_only_clusters": empty,
        "bin_burst_clusters": empty,
        "geo_anomalies": empty,
        "ip_only_reviewed": empty,
    }


def test_investigate_case_end_to_end_with_mocked_model(monkeypatch):
    def fake_call_model(prompt):
        return ModelInvestigationOutput(
            conclusion="LIKELY_FRAUD",
            evidence=[EvidenceCitation(txn_id="t1", signal="isolated_anomaly", detail="odd hour + new device")],
            reasoning_summary="Customer's device changed at an unusual hour.",
        )

    monkeypatch.setattr(ai_client, "call_model", fake_call_model)
    inv = investigate_case("t1", _fake_result())

    assert inv.conclusion == "LIKELY_FRAUD"
    assert inv.overridden is False
    assert len(inv.evidence) == 1
    assert inv.confidence > 0
    assert inv.recommended_action == ai_config.ACTION_REVIEW
    assert inv.error is None


def test_investigate_case_falls_back_to_review_on_api_failure(monkeypatch):
    def failing_call_model(bundle):
        raise ai_client.AIInvestigationError("simulated API failure")

    monkeypatch.setattr(ai_client, "call_model", failing_call_model)
    # max_attempts=1 -- this test is about the fallback shape, not retry timing (see test_retry.py)
    inv = investigate_case("t1", _fake_result(), max_attempts=1)

    assert inv.conclusion == "INSUFFICIENT_EVIDENCE"
    assert inv.recommended_action == ai_config.ACTION_REVIEW
    assert inv.error is not None
    assert len(inv.attempts) == 1
    assert inv.attempts[0]["succeeded"] is False


def test_investigate_case_retries_before_falling_back(monkeypatch):
    call_count = {"n": 0}

    def flaky_call_model(bundle):
        call_count["n"] += 1
        if call_count["n"] < 3:
            raise ai_client.AIInvestigationError(f"transient failure #{call_count['n']}")
        return ModelInvestigationOutput(
            conclusion="LIKELY_FRAUD",
            evidence=[EvidenceCitation(txn_id="t1", signal="isolated_anomaly", detail="ok")],
            reasoning_summary="succeeded on attempt 3",
        )

    monkeypatch.setattr(ai_client, "call_model", flaky_call_model)
    inv = investigate_case(
        "t1", _fake_result(), max_attempts=3,
        call_model_fn=flaky_call_model, sleep_fn=lambda seconds: None,
    )

    assert call_count["n"] == 3
    assert inv.conclusion == "LIKELY_FRAUD"
    assert inv.error is None
    assert len(inv.attempts) == 3
    assert [a["succeeded"] for a in inv.attempts] == [False, False, True]


def test_investigate_case_rejects_hallucinated_citation_and_overrides(monkeypatch):
    def fake_call_model(prompt):
        return ModelInvestigationOutput(
            conclusion="LIKELY_FRAUD",
            evidence=[EvidenceCitation(txn_id="t1", signal="a_signal_not_in_the_bundle", detail="made up")],
            reasoning_summary="fabricated reasoning",
        )

    monkeypatch.setattr(ai_client, "call_model", fake_call_model)
    inv = investigate_case("t1", _fake_result())

    assert inv.overridden is True
    assert inv.conclusion == "INSUFFICIENT_EVIDENCE"
    assert len(inv.evidence) == 0
    assert len(inv.rejected_evidence) == 1


def test_incomplete_data_short_circuits_before_calling_the_model(monkeypatch):
    """FEATURES.md section 7: missing/incomplete data must make the system
    say so, never guess -- and never spend an API call finding that out."""
    model_was_called = {"value": False}

    def fake_call_model(bundle):
        model_was_called["value"] = True
        return ModelInvestigationOutput(conclusion="LIKELY_FRAUD", evidence=[], reasoning_summary="should not run")

    monkeypatch.setattr(ai_client, "call_model", fake_call_model)
    inv = investigate_with_missing_fields(
        "t1", _fake_result(), fields_to_blank=["device_id", "ip_address", "card_bin"]
    )

    assert model_was_called["value"] is False
    assert inv.conclusion == "INSUFFICIENT_EVIDENCE"
    assert inv.model_conclusion == "NOT_CALLED"
    assert inv.recommended_action == ai_config.ACTION_REVIEW
    assert any("device_id" in f for f in inv.missing_fields)
    assert inv.error is None  # this is a data problem, not an API failure


def test_partial_missing_data_still_calls_the_model(monkeypatch):
    """Only card_bin missing (common, e.g. UPI/wallet payments) must NOT
    trip the completeness gate -- device_id/ip_address are still present."""
    model_was_called = {"value": False}

    def fake_call_model(bundle):
        model_was_called["value"] = True
        return ModelInvestigationOutput(
            conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="ran normally"
        )

    monkeypatch.setattr(ai_client, "call_model", fake_call_model)
    inv = investigate_with_missing_fields("t1", _fake_result(), fields_to_blank=["card_bin"])

    assert model_was_called["value"] is True
    assert inv.missing_fields == []


def test_incomplete_data_simulation_does_not_mutate_the_real_dataset():
    def fail_if_called(bundle):
        raise AssertionError("model should not be called when data is incomplete")

    result = _fake_result()
    original_device_id = result["transactions"].loc[
        result["transactions"]["txn_id"] == "t1", "device_id"
    ].iloc[0]

    investigate_with_missing_fields(
        "t1", result, fields_to_blank=["device_id", "ip_address", "card_bin"], call_model_fn=fail_if_called
    )

    assert original_device_id is not None
    assert result["transactions"].loc[result["transactions"]["txn_id"] == "t1", "device_id"].iloc[0] == original_device_id


def _multi_row_result():
    base = _fake_result()["transactions"].iloc[0].to_dict()
    rows = []
    for tid in ["a", "b", "c"]:
        row = dict(base)
        row["txn_id"] = tid
        rows.append(row)
    return {**_fake_result(), "transactions": pd.DataFrame(rows)}


def test_investigate_all_respects_explicit_txn_ids_order(monkeypatch):
    def fake_call_model(bundle):
        return ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x")

    monkeypatch.setattr(ai_client, "call_model", fake_call_model)
    result = _multi_row_result()

    investigations = investigate_all(result, txn_ids=["c", "a"])
    assert [inv.txn_id for inv in investigations] == ["c", "a"]


def test_investigate_all_limit_applies_after_explicit_txn_ids():
    result = _multi_row_result()
    investigations = investigate_all(
        result, txn_ids=["c", "a", "b"], limit=2, call_model_fn=lambda b: ModelInvestigationOutput(
            conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x"
        ),
    )
    assert [inv.txn_id for inv in investigations] == ["c", "a"]


def test_investigate_all_defaults_to_every_ambiguous_txn_id_when_none_given():
    result = _multi_row_result()
    investigations = investigate_all(
        result, call_model_fn=lambda b: ModelInvestigationOutput(
            conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x"
        ),
    )
    assert {inv.txn_id for inv in investigations} == {"a", "b", "c"}


def test_incomplete_data_simulation_refuses_to_blank_txn_id():
    with pytest.raises(ValueError):
        investigate_with_missing_fields("t1", _fake_result(), fields_to_blank=["txn_id"])
