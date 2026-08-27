"""
End-to-end deterministic detection pipeline: load transactions -> rolling
baseline -> spike detection -> clustering by shared signals -> geo-anomaly
check -> isolated anomaly signals -> rule-based scoring -> per-transaction
verdicts.

Nothing in this file calls a model. See
docs/guardrails_deterministic_layer.md for why: every decision here must be
explainable as "rule X fired because Y", which is what lets this layer
resolve the majority of traffic without a human or an AI in the loop.
"""

from __future__ import annotations

import argparse

import pandas as pd

from . import anomaly_signals, baseline, clustering, completeness, config, scoring, spike_detection


def load_transactions(csv_path: str) -> pd.DataFrame:
    df = pd.read_csv(csv_path, dtype={"card_bin": "string"})
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df


def run_pipeline(
    csv_path: str,
    rule_points: dict[str, int] | None = None,
    high_confidence_threshold: int | None = None,
    clean_threshold: int | None = None,
) -> dict:
    """
    rule_points/high_confidence_threshold/clean_threshold default to
    config.py and are passed straight through to scoring.score_transactions
    -- see there for why (Day 8's rule dry-run toggle). Clustering/spike/
    baseline detection never depend on these, so re-running the whole
    pipeline with an override only changes the scoring/verdict step.
    """
    df = load_transactions(csv_path)

    counts = baseline.bucket_counts(df, freq=config.SPIKE_BUCKET_FREQ)
    baseline_df = baseline.rolling_time_of_day_baseline(
        counts,
        lookback_days=config.SPIKE_BASELINE_LOOKBACK_DAYS,
        min_periods=config.SPIKE_BASELINE_MIN_PERIODS,
    )
    spike_df = spike_detection.detect_spikes(baseline_df)
    spike_flags = spike_detection.annotate_transactions_with_spike_window(
        df, spike_df, freq=config.SPIKE_BUCKET_FREQ
    )

    device_ip_clusters = clustering.cluster_by_device_ip(df)
    device_only_clusters = clustering.cluster_by_device_only(df)
    ip_only_reviewed = clustering.cluster_by_ip_only(df)
    bin_burst_clusters = clustering.cluster_by_bin_burst(df)
    geo_anomalies = clustering.detect_geo_anomalies(df)

    isolated_anomaly_flags = anomaly_signals.flag_isolated_anomalies(df)

    all_device_clusters = pd.concat(
        [device_ip_clusters, device_only_clusters], ignore_index=True, sort=False
    )

    scored = scoring.score_transactions(
        df,
        all_device_clusters,
        bin_burst_clusters,
        geo_anomalies,
        spike_flags,
        isolated_anomaly_flags,
        rule_points=rule_points,
        high_confidence_threshold=high_confidence_threshold,
        clean_threshold=clean_threshold,
    )
    transactions = df.merge(scored, on="txn_id", how="left")

    # Data-completeness gate: a transaction missing the fields deterministic
    # detection needs is flagged INSUFFICIENT_DATA, overriding whatever
    # score it happened to get (usually 0, from no rule having anything to
    # check) -- "no signal found" and "nothing to check" are not the same
    # claim, and only a completeness check can tell them apart.
    completeness_df = completeness.assess_completeness(df)
    transactions = transactions.merge(completeness_df, on="txn_id", how="left")
    transactions.loc[~transactions["is_complete"], "verdict"] = "INSUFFICIENT_DATA"

    return {
        "transactions": transactions,
        "spike_buckets": spike_df,
        "device_ip_clusters": device_ip_clusters,
        "device_only_clusters": device_only_clusters,
        "ip_only_reviewed": ip_only_reviewed,
        "bin_burst_clusters": bin_burst_clusters,
        "geo_anomalies": geo_anomalies,
    }


def _summarize(result: dict) -> str:
    txns = result["transactions"]
    n = len(txns)
    verdict_counts = txns["verdict"].value_counts()
    resolved = verdict_counts.get("FRAUD_LIKELY", 0) + verdict_counts.get("CLEAN", 0)

    device_ip = result["device_ip_clusters"]
    device_only = result["device_only_clusters"]
    subtype_counts = device_ip["subtype"].value_counts().to_dict() if len(device_ip) else {}
    device_only_counts = device_only["subtype"].value_counts().to_dict() if len(device_only) else {}

    insufficient_data = int(verdict_counts.get("INSUFFICIENT_DATA", 0))

    lines = [
        f"Transactions scored: {n}",
        f"Spike buckets flagged: {int(result['spike_buckets']['is_spike'].sum())} "
        f"/ {len(result['spike_buckets'])}",
        f"Device+IP clusters: {len(device_ip)} {subtype_counts}",
        f"Device-only clusters (slow burn, IP rotated): {len(device_only)} {device_only_counts}",
        f"IP-only clusters reviewed, not flagged: {len(result['ip_only_reviewed'])}",
        f"BIN-burst clusters: {len(result['bin_burst_clusters'])}",
        f"Geo anomalies: {len(result['geo_anomalies'])}",
        "",
        "Verdicts:",
        f"  FRAUD_LIKELY     : {verdict_counts.get('FRAUD_LIKELY', 0)}",
        f"  CLEAN            : {verdict_counts.get('CLEAN', 0)}",
        f"  AMBIGUOUS        : {verdict_counts.get('AMBIGUOUS', 0)}  "
        f"(routed to the AI investigation layer, Day 3)",
        f"  INSUFFICIENT_DATA: {insufficient_data}  "
        f"(missing fields deterministic detection needs -- flagged, not guessed)",
        "",
        f"Resolved by rules alone: {resolved}/{n} ({resolved / n * 100:.1f}%)",
    ]

    if "is_fraud" in txns.columns:
        gt_fraud = txns["is_fraud"].astype(bool)
        pred_fraud = txns["verdict"] == "FRAUD_LIKELY"
        pred_clean = txns["verdict"] == "CLEAN"

        tp = int((pred_fraud & gt_fraud).sum())
        fp = int((pred_fraud & ~gt_fraud).sum())
        fn = int((pred_clean & gt_fraud).sum())
        precision = tp / (tp + fp) if (tp + fp) else float("nan")
        recall = tp / (tp + fn) if (tp + fn) else float("nan")

        gt_breakdown = txns.loc[gt_fraud, "verdict"].value_counts().to_dict()
        ambiguous_gt = txns["ambiguous"].astype(bool) if "ambiguous" in txns.columns else None

        lines += [
            "",
            "-- Dev-set sanity check only (NOT the Day 7 evaluation harness,",
            "   which runs against the untouched held-out set) --",
            f"  Among rule-resolved txns: precision={precision:.3f}, recall={recall:.3f} "
            f"(tp={tp}, fp={fp}, fn={fn})",
            f"  Ground-truth fraud verdict breakdown: {gt_breakdown}",
        ]
        if ambiguous_gt is not None:
            amb_breakdown = txns.loc[ambiguous_gt, "verdict"].value_counts().to_dict()
            lines.append(
                f"  Deliberately-ambiguous ground-truth rows, verdict breakdown: {amb_breakdown}"
            )

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Run the deterministic rules engine.")
    parser.add_argument("csv_path", nargs="?", default="data/dev_set.csv")
    parser.add_argument("--out", default=None, help="Optional path to write scored transactions CSV")
    args = parser.parse_args()

    result = run_pipeline(args.csv_path)
    print(_summarize(result))

    if args.out:
        out_df = result["transactions"].drop(columns=["evidence", "fired_rules"], errors="ignore")
        out_df.to_csv(args.out, index=False)
        print(f"\nWrote scored transactions to {args.out}")


if __name__ == "__main__":
    main()
