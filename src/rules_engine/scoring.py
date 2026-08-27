"""
Rule-based scoring: combine cluster membership, spike-window membership, and
isolated anomaly signals into one explainable score per transaction. Every
point is awarded because a named, auditable rule fired against observable
transaction fields -- there is no learned weight and nothing self-reported.

Score bands:
  >= HIGH_CONFIDENCE_THRESHOLD  -> resolved FRAUD_LIKELY by rules alone
  <= CLEAN_THRESHOLD            -> resolved CLEAN by rules alone
  otherwise                     -> AMBIGUOUS: rules were not confident enough
                                    to resolve it, routed to the AI
                                    investigation layer (Day 3)
"""

from __future__ import annotations

import pandas as pd

from . import config


def _add_cluster_evidence(
    txn_evidence: dict[str, list[dict]],
    cluster_df: pd.DataFrame,
    rule_key_col: str | None,
    rule_key: str | None,
    rule_points: dict[str, int],
) -> None:
    if cluster_df.empty:
        return
    for _, cluster in cluster_df.iterrows():
        key = cluster[rule_key_col] if rule_key_col else rule_key
        if key not in rule_points:
            continue
        points = rule_points[key]
        for tid in cluster["txn_ids"]:
            if tid in txn_evidence:
                txn_evidence[tid].append({
                    "rule": key,
                    "points": points,
                    "cluster_id": cluster["cluster_id"],
                })


def score_transactions(
    df: pd.DataFrame,
    device_ip_clusters: pd.DataFrame,
    bin_burst_clusters: pd.DataFrame,
    geo_anomalies: pd.DataFrame,
    spike_flags: pd.Series,
    isolated_anomaly_flags: pd.Series,
    rule_points: dict[str, int] | None = None,
    high_confidence_threshold: int | None = None,
    clean_threshold: int | None = None,
) -> pd.DataFrame:
    """
    rule_points/high_confidence_threshold/clean_threshold default to
    config.py's values; passing overrides is what powers the Day 8
    "rule dry-run toggle" (app/pages/5_Rule_Dry_Run.py) -- flip a rule's
    points to 0 and re-score, without touching the shared config module or
    re-running clustering/spike detection (neither depends on these values).
    """
    rule_points = rule_points if rule_points is not None else config.RULE_POINTS
    high_confidence_threshold = (
        high_confidence_threshold if high_confidence_threshold is not None else config.HIGH_CONFIDENCE_THRESHOLD
    )
    clean_threshold = clean_threshold if clean_threshold is not None else config.CLEAN_THRESHOLD

    txn_evidence: dict[str, list[dict]] = {tid: [] for tid in df["txn_id"]}

    _add_cluster_evidence(txn_evidence, device_ip_clusters, "subtype", None, rule_points)
    _add_cluster_evidence(txn_evidence, bin_burst_clusters, "subtype", None, rule_points)
    _add_cluster_evidence(txn_evidence, geo_anomalies, "subtype", None, rule_points)

    for tid, is_spike in zip(df["txn_id"], spike_flags):
        if is_spike and "spike_window" in rule_points:
            txn_evidence[tid].append({
                "rule": "spike_window",
                "points": rule_points["spike_window"],
                "cluster_id": None,
            })

    for tid, is_isolated in zip(df["txn_id"], isolated_anomaly_flags):
        if is_isolated and "isolated_anomaly" in rule_points:
            txn_evidence[tid].append({
                "rule": "isolated_anomaly",
                "points": rule_points["isolated_anomaly"],
                "cluster_id": None,
            })

    records = []
    for tid, evidence in txn_evidence.items():
        score = sum(e["points"] for e in evidence)
        if score >= high_confidence_threshold:
            verdict = "FRAUD_LIKELY"
        elif score <= clean_threshold:
            verdict = "CLEAN"
        else:
            verdict = "AMBIGUOUS"
        records.append({
            "txn_id": tid,
            "rule_score": score,
            "verdict": verdict,
            "fired_rules": [e["rule"] for e in evidence],
            "evidence": evidence,
        })
    return pd.DataFrame(records)
