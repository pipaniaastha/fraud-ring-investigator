"""
Dashboard -- Day 4 UI skeleton (FEATURES.md section 8).

Rules-engine numbers below are REAL, computed live from data/dev_set.csv by
the Day 2 pipeline. AI-investigation numbers are real wherever
data/dev_set_ai_investigations_sample.json covers a case (a deliberate,
budget-bounded CLI run -- see app/data.py), and the deterministic mock model
elsewhere. This page never triggers a live API call itself.

Run with: streamlit run app/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data import load_investigations, load_rules_result, sample_coverage  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.evaluation import cost as cost_module  # noqa: E402

st.set_page_config(page_title="Fraud-Ring Investigator", page_icon="🕵️", layout="wide")

st.title("🕵️ Fraud-Spike / Abuse-Ring Investigator")
st.caption("Razorpay AI Buildathon 2026 · Track 2 · Dev-set dashboard")

real_count, total_ambiguous = sample_coverage()
if real_count == 0:
    st.warning(
        "AI-investigation numbers on this page are **entirely MOCK** "
        "(`src/ai_investigator/mock_client.py`) -- no live-investigated sample file found yet. "
        "Rules-engine numbers below are real, computed live from `data/dev_set.csv`.",
        icon="⚠️",
    )
else:
    st.info(
        f"AI-investigation numbers reflect **{real_count} real, live model results** "
        f"out of {total_ambiguous} ambiguous cases (a budget-bounded sample); the remaining "
        f"{total_ambiguous - real_count} use the mock model. Rules-engine numbers are always real.",
        icon="ℹ️",
    )

result = load_rules_result()
txns = result["transactions"]
investigations = load_investigations()

n = len(txns)
insufficient_data = int((txns["verdict"] == "INSUFFICIENT_DATA").sum())
# "Resolved" means a confident FRAUD_LIKELY/CLEAN verdict -- INSUFFICIENT_DATA
# is excluded deliberately: it's not a confident verdict, it's the system
# saying it couldn't assess the transaction at all (FEATURES.md section 7).
resolved = int(txns["verdict"].isin(["FRAUD_LIKELY", "CLEAN"]).sum())
ambiguous = int((txns["verdict"] == "AMBIGUOUS").sum())
n_clusters = (
    len(result["device_ip_clusters"])
    + len(result["device_only_clusters"])
    + len(result["bin_burst_clusters"])
    + len(result["geo_anomalies"])
)

st.subheader("Deterministic layer (real)")
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Transactions processed", f"{n:,}")
c2.metric("Spike buckets flagged", int(result["spike_buckets"]["is_spike"].sum()))
c3.metric("Clusters found", n_clusters)
c4.metric("Resolved without AI", f"{resolved / n * 100:.1f}%")
c5.metric("Routed to AI (ambiguous)", f"{ambiguous:,}")

if insufficient_data:
    st.caption(
        f"⚠️ {insufficient_data:,} transaction(s) flagged `INSUFFICIENT_DATA` -- missing fields "
        "deterministic detection needs. Not counted as resolved, not routed to AI, not guessed."
    )

if "is_fraud" in txns.columns:
    st.caption("Dev-set sanity check only -- NOT the Day 7 held-out evaluation.")
    gt_fraud = txns["is_fraud"].astype(bool)
    pred_fraud = txns["verdict"] == "FRAUD_LIKELY"
    pred_clean = txns["verdict"] == "CLEAN"
    tp = int((pred_fraud & gt_fraud).sum())
    fp = int((pred_fraud & ~gt_fraud).sum())
    fn = int((pred_clean & gt_fraud).sum())
    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    c1b, c2b, c3b, c4b = st.columns(4)
    c1b.metric("Precision (resolved)", f"{precision:.3f}")
    c2b.metric("Recall (resolved)", f"{recall:.3f}")
    c3b.metric("Unresolved rate", f"{ambiguous / n * 100:.1f}%")
    c4b.metric(
        "False-positive cost", f"₹{cost_module.total_false_positive_cost(fp):,.2f}",
        help=f"{fp} FP × {cost_module.AVG_REVIEW_MINUTES:.0f}min analyst review "
        f"@ ₹{cost_module.ANALYST_HOURLY_COST_INR:.0f}/hr — see the Evaluation page for the full "
        "methodology and a live cost-assumption slider.",
    )
    st.caption("📊 See the **Evaluation** page (sidebar) for the official held-out result and a live threshold slider.")

st.divider()
st.subheader("AI investigation layer" + (f" ({real_count} real + {total_ambiguous - real_count} mock)"))

inv_list = list(investigations.values())
conclusion_counts = pd.Series([inv.conclusion for inv in inv_list]).value_counts()
avg_confidence = sum(inv.confidence for inv in inv_list) / len(inv_list)
overridden = sum(1 for inv in inv_list if inv.overridden)
rejected_total = sum(len(inv.rejected_evidence) for inv in inv_list)

d1, d2, d3, d4 = st.columns(4)
d1.metric("Ambiguous cases investigated", len(inv_list))
d2.metric("Avg. computed confidence", f"{avg_confidence:.2f}")
d3.metric(
    "Hard-rule overrides", overridden,
    help="Conclusion forced to INSUFFICIENT_EVIDENCE because no cited evidence survived grounding.",
)
d4.metric(
    "Unsupported citations caught", rejected_total,
    help="Citations rejected because they weren't in the evidence bundle given to the model.",
)

st.bar_chart(conclusion_counts)

st.caption(
    "Open the **Investigation** page (sidebar) to drill into any individual ambiguous case: "
    "cluster → evidence → confidence → recommendation."
)
