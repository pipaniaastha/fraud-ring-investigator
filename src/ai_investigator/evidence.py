"""
Builds the evidence bundle handed to the model for one ambiguous transaction:
its own observable fields, every rule that already fired for it in the
rules engine, and the full context of any cluster it belongs to -- including
clusters that didn't score high enough to resolve it, and shared-IP groups
that were reviewed and explicitly rejected as a ring signal.

The model is only ever shown, and only ever allowed to cite, what's in this
bundle (`known_txn_ids`, `known_signals`); anything else it claims is
rejected as unsupported in grounding.py. Ground-truth columns (is_fraud,
fraud_type, ring_id, ambiguous) are never included -- feeding the model the
answer would defeat the entire point of the evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

TXN_FIELDS = [
    "txn_id", "timestamp", "merchant_id", "merchant_category", "amount",
    "payment_method", "card_bin", "device_id", "ip_address", "city", "status",
]

CLUSTER_STAT_EXCLUDE = {"cluster_id", "txn_ids", "subtype", "cluster_type"}


@dataclass
class CaseBundle:
    subject_txn_id: str
    subject_transaction: dict
    rule_score: int
    fired_rules: list
    cluster_context: list  # every cluster (scored or not) this txn belongs to
    known_txn_ids: set
    known_signals: set


def _cell(value):
    if isinstance(value, pd.Timestamp):
        return str(value)
    if pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def _row_to_dict(row: pd.Series) -> dict:
    return {k: _cell(row[k]) for k in TXN_FIELDS if k in row}


def _find_cluster_memberships(txn_id: str, transactions: pd.DataFrame, cluster_tables: dict) -> list[dict]:
    memberships = []
    for source, table in cluster_tables.items():
        if table is None or table.empty:
            continue
        for _, cluster in table.iterrows():
            if txn_id not in cluster["txn_ids"]:
                continue
            sibling_ids = [t for t in cluster["txn_ids"] if t != txn_id]
            siblings = transactions[transactions["txn_id"].isin(sibling_ids)]
            memberships.append({
                "source": source,
                "cluster_id": cluster["cluster_id"],
                "subtype": cluster.get("subtype", source),
                "stats": {k: _cell(cluster[k]) for k in cluster.index if k not in CLUSTER_STAT_EXCLUDE},
                "member_transactions": [_row_to_dict(r) for _, r in siblings.iterrows()],
            })
    return memberships


def build_case(txn_id: str, result: dict) -> CaseBundle:
    transactions = result["transactions"]
    row = transactions.loc[transactions["txn_id"] == txn_id].iloc[0]

    cluster_tables = {
        "device_ip_cluster": result.get("device_ip_clusters"),
        "device_only_cluster": result.get("device_only_clusters"),
        "bin_burst_cluster": result.get("bin_burst_clusters"),
        "geo_anomaly": result.get("geo_anomalies"),
        "ip_only_reviewed_not_flagged": result.get("ip_only_reviewed"),
    }
    memberships = _find_cluster_memberships(txn_id, transactions, cluster_tables)

    known_txn_ids = {txn_id}
    known_signals = {"transaction_field"}
    for m in memberships:
        known_txn_ids.update(t["txn_id"] for t in m["member_transactions"])
        known_signals.add(m["subtype"])
        known_signals.add(m["source"])

    fired_rules = row["fired_rules"] if isinstance(row["fired_rules"], list) else []
    known_signals.update(fired_rules)

    return CaseBundle(
        subject_txn_id=txn_id,
        subject_transaction=_row_to_dict(row),
        rule_score=int(row["rule_score"]),
        fired_rules=list(fired_rules),
        cluster_context=memberships,
        known_txn_ids=known_txn_ids,
        known_signals=known_signals,
    )
