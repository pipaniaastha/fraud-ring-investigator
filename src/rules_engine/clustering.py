"""
Clustering by shared infrastructure signals: device ID, IP address, card BIN
family, geography, and timing window. Four independent passes feed the
scorer:

  1. cluster_by_device_ip -- the strongest signal. Distinct "customers"
     funneling through the same device+IP pair is the core abuse-ring
     fingerprint. device_ip_ring and card_testing both have this shape as
     a tight burst; only the transaction profile (amount, failure rate)
     tells them apart.
  2. cluster_by_device_only -- for slow-burn rings that keep the same
     device but rotate IP per transaction, spread across 20+ hours. This is
     what makes the multi-day rolling baseline necessary: a short-window
     device+IP check alone would never see it.
  3. cluster_by_bin_burst -- a corroborating signal for card testing that
     doesn't require a shared device+IP, since a real attacker can rotate
     device fingerprints while reusing one stolen BIN list.
  4. detect_geo_anomalies -- per customer, consecutive transactions whose
     implied travel speed is physically impossible.

Shared IP alone is deliberately NOT a clustering key: that would flag
ordinary shared-network noise (office wifi, a family on one home connection)
as fraud. cluster_by_device_ip requires the device to match too, which is
exactly the signal that's absent in that legitimate case.
"""

from __future__ import annotations

import uuid

import numpy as np
import pandas as pd

from . import config

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = map(np.radians, [lat1, lon1, lat2, lon2])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return float(2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a)))


def _new_cluster_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def cluster_by_device_ip(df: pd.DataFrame) -> pd.DataFrame:
    """
    Group by (device_id, ip_address). Flag groups with enough distinct
    customer_ids to look like a coordinated ring, then classify the
    cluster's likely subtype from its shape:
      - spread across 20+ hours  -> slow_burn_ring (evades short-window checks)
      - tight burst, tiny amounts, mostly failing -> card_testing_device_ip
      - tight burst otherwise -> device_ip_ring
    """
    valid = df.dropna(subset=["device_id", "ip_address"])
    rows = []
    for (device_id, ip), grp in valid.groupby(["device_id", "ip_address"]):
        distinct_customers = grp["customer_id"].nunique()
        if distinct_customers < config.RING_MIN_DISTINCT_CUSTOMERS:
            continue

        span_hours = (grp["timestamp"].max() - grp["timestamp"].min()).total_seconds() / 3600
        avg_amount = grp["amount"].mean()
        fail_rate = (grp["status"] == "failed").mean()

        if span_hours >= config.SLOW_BURN_MIN_SPAN_HOURS:
            subtype = "slow_burn_ring"
        elif (
            span_hours <= config.RING_BURST_SPAN_HOURS
            and avg_amount <= config.CARD_TESTING_MAX_AVG_AMOUNT
            and fail_rate >= config.CARD_TESTING_MIN_FAIL_RATE
        ):
            subtype = "card_testing_device_ip"
        elif span_hours <= config.RING_BURST_SPAN_HOURS:
            subtype = "device_ip_ring"
        else:
            subtype = "device_ip_cluster_other"

        rows.append({
            "cluster_id": _new_cluster_id("cl"),
            "cluster_type": "device_ip",
            "subtype": subtype,
            "device_id": device_id,
            "ip_address": ip,
            "txn_ids": list(grp["txn_id"]),
            "txn_count": len(grp),
            "distinct_customers": distinct_customers,
            "span_hours": round(span_hours, 2),
            "avg_amount": round(float(avg_amount), 2),
            "fail_rate": round(float(fail_rate), 3),
        })
    return pd.DataFrame(rows)


def cluster_by_device_only(df: pd.DataFrame) -> pd.DataFrame:
    """
    Group by device_id alone (ignoring IP), for slow-burn rings that keep
    the same device but rotate IP address per transaction. Only flags spans
    long enough (>= SLOW_BURN_MIN_SPAN_HOURS) that a device+IP burst check
    would miss -- tight bursts are left to cluster_by_device_ip, which also
    requires the IP to match and so is a stronger, more specific signal.
    """
    valid = df.dropna(subset=["device_id"])
    rows = []
    for device_id, grp in valid.groupby("device_id"):
        distinct_customers = grp["customer_id"].nunique()
        if distinct_customers < config.RING_MIN_DISTINCT_CUSTOMERS:
            continue
        span_hours = (grp["timestamp"].max() - grp["timestamp"].min()).total_seconds() / 3600
        if span_hours < config.SLOW_BURN_MIN_SPAN_HOURS:
            continue
        rows.append({
            "cluster_id": _new_cluster_id("cl"),
            "cluster_type": "device_only",
            "subtype": "slow_burn_ring",
            "device_id": device_id,
            "txn_ids": list(grp["txn_id"]),
            "txn_count": len(grp),
            "distinct_customers": distinct_customers,
            "span_hours": round(span_hours, 2),
            "avg_amount": round(float(grp["amount"].mean()), 2),
            "fail_rate": round(float((grp["status"] == "failed").mean()), 3),
        })
    return pd.DataFrame(rows)


def cluster_by_ip_only(df: pd.DataFrame) -> pd.DataFrame:
    """
    Informational only, never scored: groups sharing an IP but NOT a device.
    Exists so the audit trail can show the system explicitly looked at
    shared-network traffic and chose not to flag it, rather than never
    having considered it.
    """
    valid = df.dropna(subset=["ip_address"])
    rows = []
    for ip, grp in valid.groupby("ip_address"):
        distinct_devices = grp["device_id"].nunique(dropna=True)
        distinct_customers = grp["customer_id"].nunique()
        if distinct_devices < 2 or distinct_customers < config.RING_MIN_DISTINCT_CUSTOMERS:
            continue
        rows.append({
            "cluster_id": _new_cluster_id("ipinfo"),
            "cluster_type": "ip_only_reviewed_not_flagged",
            "ip_address": ip,
            "txn_ids": list(grp["txn_id"]),
            "txn_count": len(grp),
            "distinct_customers": distinct_customers,
            "distinct_devices": int(distinct_devices),
        })
    return pd.DataFrame(rows)


def cluster_by_bin_burst(df: pd.DataFrame) -> pd.DataFrame:
    """
    Group by card BIN, split into bursts wherever the gap between consecutive
    transactions exceeds BIN_BURST_MAX_GAP, and flag bursts with many
    distinct customers, small amounts, and a high failure rate -- card
    testing, even when device/IP fingerprints were rotated.
    """
    valid = df.dropna(subset=["card_bin"]).sort_values("timestamp")
    gap = pd.Timedelta(config.BIN_BURST_MAX_GAP)
    rows = []
    for bin_value, grp in valid.groupby("card_bin"):
        grp = grp.sort_values("timestamp")
        burst_id = (grp["timestamp"].diff() > gap).cumsum()
        for _, burst in grp.groupby(burst_id):
            distinct_customers = burst["customer_id"].nunique()
            if distinct_customers < config.BIN_BURST_MIN_DISTINCT_CUSTOMERS:
                continue
            fail_rate = (burst["status"] == "failed").mean()
            avg_amount = burst["amount"].mean()
            if (
                fail_rate < config.BIN_BURST_MIN_FAIL_RATE
                or avg_amount > config.BIN_BURST_MAX_AVG_AMOUNT
            ):
                continue
            rows.append({
                "cluster_id": _new_cluster_id("bin"),
                "cluster_type": "bin_burst",
                "subtype": "card_testing_bin_burst",
                "card_bin": bin_value,
                "txn_ids": list(burst["txn_id"]),
                "txn_count": len(burst),
                "distinct_customers": distinct_customers,
                "span_hours": round(
                    (burst["timestamp"].max() - burst["timestamp"].min()).total_seconds() / 3600, 3
                ),
                "avg_amount": round(float(avg_amount), 2),
                "fail_rate": round(float(fail_rate), 3),
            })
    return pd.DataFrame(rows)


def detect_geo_anomalies(df: pd.DataFrame) -> pd.DataFrame:
    """
    Per customer, walk consecutive transactions in time order and flag pairs
    whose implied travel speed is physically impossible -- the same customer
    can't be in two far-apart cities minutes apart.

    A pair also using two different device_ids is the account-takeover
    fingerprint (a hijacked session doesn't carry the victim's real device)
    and is scored at full confidence. A pair on the SAME device_id is scored
    as a weaker signal only: this is also the shape produced by pure
    coincidence -- e.g. a customer's device briefly appearing in an unrelated
    shared-network location (see cluster_by_ip_only) shortly before/after
    their own normal-city transaction -- so it's deferred to AI review rather
    than auto-resolved as fraud.
    """
    rows = []
    for customer_id, grp in df.groupby("customer_id"):
        grp = grp.sort_values("timestamp")
        if len(grp) < 2:
            continue
        prev = None
        for _, row in grp.iterrows():
            if prev is not None:
                dt_hours = (row["timestamp"] - prev["timestamp"]).total_seconds() / 3600
                if dt_hours > 0:
                    dist_km = haversine_km(prev["lat"], prev["lon"], row["lat"], row["lon"])
                    if dist_km >= config.GEO_MIN_DISTANCE_KM:
                        speed = dist_km / dt_hours
                        if speed >= config.IMPOSSIBLE_SPEED_KMH:
                            device_changed = (
                                pd.notna(prev["device_id"])
                                and pd.notna(row["device_id"])
                                and prev["device_id"] != row["device_id"]
                            )
                            subtype = (
                                "geography_anomaly"
                                if device_changed
                                else "geography_anomaly_same_device"
                            )
                            rows.append({
                                "cluster_id": _new_cluster_id("geo"),
                                "cluster_type": "geo_anomaly",
                                "subtype": subtype,
                                "customer_id": customer_id,
                                "txn_ids": [prev["txn_id"], row["txn_id"]],
                                "txn_count": 2,
                                "distance_km": round(dist_km, 1),
                                "time_gap_minutes": round(dt_hours * 60, 1),
                                "implied_speed_kmh": round(speed, 1),
                            })
            prev = row
    return pd.DataFrame(rows)
