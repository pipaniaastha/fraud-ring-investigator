"""
Spike detection: compare each bucket's observed count to its rolling
time-of-day baseline using both a z-score (statistical significance) and a
ratio (practical significance), so a bucket only trips the alarm when it is
both unusual for that time of day AND large enough in absolute terms to
matter for a fraud investigation.
"""

from __future__ import annotations

import pandas as pd

from . import config


def detect_spikes(
    baseline_df: pd.DataFrame,
    z_threshold: float = config.SPIKE_Z_THRESHOLD,
    ratio_threshold: float = config.SPIKE_RATIO_THRESHOLD,
    min_count: int = config.SPIKE_MIN_COUNT,
    min_std_floor: float = config.SPIKE_MIN_STD_FLOOR,
) -> pd.DataFrame:
    df = baseline_df.copy()
    safe_std = df["baseline_std"].clip(lower=min_std_floor)
    safe_mean = df["baseline_mean"].clip(lower=min_std_floor)

    df["z_score"] = (df["count"] - df["baseline_mean"]) / safe_std
    df["ratio"] = df["count"] / safe_mean

    has_baseline = df["baseline_mean"].notna()
    df["is_spike"] = (
        has_baseline
        & (df["count"] >= min_count)
        & (df["z_score"] >= z_threshold)
        & (df["ratio"] >= ratio_threshold)
    )
    return df


def annotate_transactions_with_spike_window(
    df: pd.DataFrame, spike_df: pd.DataFrame, freq: str, ts_col: str = "timestamp"
) -> pd.Series:
    """Boolean Series aligned to df: was this transaction in a spike-flagged bucket?"""
    bucket = df[ts_col].dt.floor(freq)
    spike_buckets = set(spike_df.index[spike_df["is_spike"]])
    return bucket.isin(spike_buckets)
