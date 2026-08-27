"""
Per-transaction weak anomaly signals -- not cluster-based. A transaction can
have no shared-infrastructure cluster and no volume spike, yet still look
individually odd (a customer's device suddenly changes, at an odd hour, for
an unusually large amount). These signals exist so that case lands in
AMBIGUOUS instead of being silently waved through as CLEAN; on their own
they never award enough points to resolve a case either way.
"""

from __future__ import annotations

import pandas as pd

from . import config


def customer_primary_device(df: pd.DataFrame) -> pd.Series:
    """Each customer's most frequently used device_id."""
    return (
        df.dropna(subset=["device_id"])
        .groupby("customer_id")["device_id"]
        .agg(lambda s: s.value_counts().idxmax())
    )


def flag_isolated_anomalies(df: pd.DataFrame) -> pd.Series:
    """
    Boolean Series aligned to df: device changed for this customer AND
    (an odd hour OR an amount well above that customer's own average).
    Device drift alone is common (new phone) and amount/hour drift alone is
    common (a late-night big purchase) -- only the combination is unusual
    enough to defer to AI review.
    """
    primary_device = customer_primary_device(df)
    expected_device = df["customer_id"].map(primary_device)
    device_changed = df["device_id"].notna() & (df["device_id"] != expected_device)

    avg_amount = df.groupby("customer_id")["amount"].transform("mean")
    elevated_amount = df["amount"] >= avg_amount * config.ELEVATED_AMOUNT_MULTIPLIER

    odd_hour = df["timestamp"].dt.hour.isin(config.ODD_HOURS)

    return device_changed & (elevated_amount | odd_hour)
