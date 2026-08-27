"""
Rolling, time-of-day-aware volume baseline.

Builds an expected transaction-count-per-bucket baseline that adapts to
time-of-day patterns (3am is quiet, 8pm is busy) by comparing each bucket
only against the same clock-time bucket on prior days, instead of a single
flat rolling average. That distinction matters: a flat average computed
across a full day would treat every normal daytime rush as a "spike"
relative to the quiet overnight hours it's blended with.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def bucket_counts(df: pd.DataFrame, freq: str, ts_col: str = "timestamp") -> pd.Series:
    """Transaction counts per fixed-width time bucket."""
    return df.set_index(ts_col).resample(freq).size().rename("count")


def rolling_time_of_day_baseline(
    counts: pd.Series,
    lookback_days: int,
    min_periods: int,
) -> pd.DataFrame:
    """
    For each bucket, compute mean/std from the same clock-time bucket on
    previous days within `lookback_days`. Falls back to all prior buckets
    (any time of day) when there isn't yet enough same-time-of-day history --
    this only matters for the first day or so of the dataset, before the
    time-of-day baseline has accumulated samples.
    """
    idx = counts.index
    tod_arr = np.asarray(idx.strftime("%H:%M"))
    values = counts.to_numpy(dtype=float)
    n = len(counts)

    means = np.full(n, np.nan)
    stds = np.full(n, np.nan)
    sample_sizes = np.zeros(n, dtype=int)
    used_fallback = np.zeros(n, dtype=bool)

    lookback = pd.Timedelta(days=lookback_days)
    for i, ts in enumerate(idx):
        prior_mask = (idx < ts) & (idx >= ts - lookback)
        same_tod_mask = prior_mask & (tod_arr == tod_arr[i])
        history = values[same_tod_mask]

        if len(history) >= min_periods:
            means[i] = history.mean()
            stds[i] = history.std(ddof=0)
            sample_sizes[i] = len(history)
        else:
            fallback = values[prior_mask]
            if len(fallback) >= min_periods:
                means[i] = fallback.mean()
                stds[i] = fallback.std(ddof=0)
                sample_sizes[i] = len(fallback)
                used_fallback[i] = True

    return pd.DataFrame(
        {
            "count": values,
            "baseline_mean": means,
            "baseline_std": stds,
            "baseline_samples": sample_sizes,
            "used_fallback_baseline": used_fallback,
        },
        index=idx,
    )
