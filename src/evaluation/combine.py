"""
Combines the rules-engine verdict with the AI investigation layer's
conclusion (where one exists) into one final per-transaction prediction,
plus a best-effort inferred root cause -- for evaluation purposes only.
This is a read of what both layers already decided (mirroring
src/audit/log.py's own combination logic), never a new decision rule.
"""

from __future__ import annotations

from typing import Optional

import pandas as pd

from src.ai_investigator.investigator import Investigation

PREDICTED_FRAUD = "FRAUD"
PREDICTED_CLEAN = "CLEAN"
UNRESOLVED = "UNRESOLVED"

# Maps a fired rule name to the canonical fraud_type label the Day 1
# generator uses as ground truth (data_generator.py), so root-cause
# accuracy can be scored as a direct string match.
CANONICAL_ROOT_CAUSE = {
    "device_ip_ring": "device_ip_ring",
    "slow_burn_ring": "slow_burn_ring",
    "card_testing_device_ip": "card_testing",
    "card_testing_bin_burst": "card_testing",
    "geography_anomaly": "geography_anomaly",
    "geography_anomaly_same_device": "geography_anomaly",
    "isolated_anomaly": "ambiguous_signal",
    "spike_window": "ambiguous_signal",
}


def combine_prediction(rules_verdict: str, ai_conclusion: Optional[str]) -> str:
    if rules_verdict == "FRAUD_LIKELY":
        return PREDICTED_FRAUD
    if rules_verdict == "CLEAN":
        return PREDICTED_CLEAN
    if rules_verdict == "INSUFFICIENT_DATA":
        return UNRESOLVED
    if rules_verdict == "AMBIGUOUS":
        if ai_conclusion == "LIKELY_FRAUD":
            return PREDICTED_FRAUD
        if ai_conclusion == "LIKELY_LEGITIMATE":
            return PREDICTED_CLEAN
        return UNRESOLVED  # INSUFFICIENT_EVIDENCE, or no investigation available at all
    raise ValueError(f"unknown rules_verdict: {rules_verdict!r}")


def infer_root_cause(rule_evidence: list, ai_evidence: Optional[list]) -> Optional[str]:
    """
    Best-effort inferred cause of a FRAUD_LIKELY/LIKELY_FRAUD verdict: the
    fired rule that contributed the most points (the signal a human
    reviewer would look at first), mapped to the ground-truth vocabulary.
    Returns None when there's nothing to point to (CLEAN/UNRESOLVED cases).
    """
    if rule_evidence:
        top = max(rule_evidence, key=lambda e: e.get("points", 0))
        rule_name = top.get("rule")
        return CANONICAL_ROOT_CAUSE.get(rule_name, rule_name)
    if ai_evidence:
        for citation in ai_evidence:
            label = CANONICAL_ROOT_CAUSE.get(citation.get("signal"))
            if label:
                return label
    return None


def build_predictions(result: dict, investigations: dict[str, Investigation]) -> pd.DataFrame:
    """
    One row per transaction: txn_id, ground truth (is_fraud, fraud_type,
    if present), rule_score, rules_verdict, ai_conclusion, the combined
    `prediction` (FRAUD/CLEAN/UNRESOLVED), and an inferred `root_cause`.
    """
    txns = result["transactions"]
    rows = []
    for _, row in txns.iterrows():
        txn_id = row["txn_id"]
        rules_verdict = row["verdict"]
        rule_evidence = row["evidence"] if isinstance(row["evidence"], list) else []

        inv = investigations.get(txn_id) if rules_verdict == "AMBIGUOUS" else None
        ai_conclusion = inv.conclusion if inv is not None else None
        ai_evidence = inv.evidence if inv is not None else None

        prediction = combine_prediction(rules_verdict, ai_conclusion)
        root_cause = infer_root_cause(rule_evidence, ai_evidence) if prediction == PREDICTED_FRAUD else None

        rows.append({
            "txn_id": txn_id,
            "is_fraud": bool(row["is_fraud"]) if "is_fraud" in row.index and pd.notna(row["is_fraud"]) else None,
            "fraud_type": row["fraud_type"] if "fraud_type" in row.index and pd.notna(row["fraud_type"]) else None,
            "rule_score": int(row["rule_score"]),
            "rules_verdict": rules_verdict,
            "ai_conclusion": ai_conclusion,
            "prediction": prediction,
            "root_cause": root_cause,
        })
    return pd.DataFrame(rows)
