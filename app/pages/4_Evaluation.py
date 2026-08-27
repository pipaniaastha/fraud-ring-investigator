"""
Evaluation -- FEATURES.md section 6.

Confusion matrix, precision/recall/F1/false-positive-rate, a stated ₹
false-positive cost, root-cause/cluster-type classification accuracy,
throughput, and the unresolved rate -- shown prominently. A live threshold
slider shows the deterministic layer's own precision/recall/cost tradeoff.

Two views, selectable below:
  - Dev-set demo: data/dev_set.csv, mixed real + mock AI results (same as
    the Dashboard) -- a harness demonstration, not an official result.
  - Held-out official (Day 7): data/held_out_set.csv, ONLY real
    live-investigated cases -- 90/210 (42.9%) ambiguous cases, a fixed
    budget constraint. The other 120 are UNRESOLVED here, never mock-filled,
    never silently excluded. This is the actual FEATURES.md section 6 result.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import (  # noqa: E402
    load_held_out_investigations,
    load_held_out_rules_result,
    load_held_out_throughput,
    load_investigations,
    load_rules_result,
    load_throughput,
    sample_coverage,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.evaluation import cost as cost_module  # noqa: E402
from src.evaluation.combine import build_predictions  # noqa: E402
from src.evaluation.metrics import (  # noqa: E402
    confusion_matrix,
    investigation_coverage,
    root_cause_accuracy,
    sweep_thresholds,
    unresolved_rate,
)

st.set_page_config(page_title="Evaluation — Fraud Ring Investigator", page_icon="📊", layout="wide")

st.title("📊 Evaluation")

view = st.radio(
    "Dataset",
    options=["Held-out — official Day 7 result", "Dev-set — harness demo"],
    horizontal=True,
)

if view.startswith("Held-out"):
    result = load_held_out_rules_result()
    investigations, held_out_meta = load_held_out_investigations()
    total_ambiguous_held_out = int((result["transactions"]["verdict"] == "AMBIGUOUS").sum())
    coverage = investigation_coverage(total_ambiguous_held_out, len(investigations))
    st.error(
        f"**OFFICIAL Day 7 result** — only **{coverage['n_investigated']}/{coverage['total_ambiguous']}** "
        f"({coverage['coverage_rate'] * 100:.1f}%) ambiguous cases were live-investigated, due to a fixed "
        f"$5 budget. The remaining {coverage['n_uninvestigated']} are counted as **UNRESOLVED** below — "
        "not mock-filled, not excluded. Every AI-dependent number here reflects that partial coverage.",
        icon="🔒",
    )
    throughput_loader = load_held_out_throughput
else:
    result = load_rules_result()
    investigations = load_investigations()
    st.warning(
        "Harness demonstration only — mixed real + mock AI results (same data as the Dashboard), "
        "**not** the official result. Switch to the held-out view above for that.",
        icon="⚠️",
    )
    real_count, total_ambiguous = sample_coverage()
    st.caption(
        f"AI-investigated cases: {real_count} real / {total_ambiguous - real_count} mock "
        f"(of {total_ambiguous} ambiguous)."
    )
    throughput_loader = load_throughput

predictions = build_predictions(result, investigations)

# --- Headline metrics ---
cm = confusion_matrix(predictions)
ur = unresolved_rate(predictions)
rc = root_cause_accuracy(predictions)

st.subheader("Confusion matrix (resolved predictions only)")
st.caption(
    "Computed over FRAUD/CLEAN predictions only -- UNRESOLVED cases are excluded here and reported "
    "separately below, since a system that honestly declines to guess must not be scored as a wrong guess."
)
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Precision", f"{cm.precision:.3f}")
m2.metric("Recall", f"{cm.recall:.3f}")
m3.metric("F1", f"{cm.f1:.3f}")
m4.metric("False positive rate", f"{cm.false_positive_rate:.3f}")
m5.metric("Resolved", f"{cm.total:,}")

cm_df = pd.DataFrame(
    [[cm.tp, cm.fn], [cm.fp, cm.tn]],
    index=["Actually fraud", "Actually legitimate"],
    columns=["Predicted FRAUD", "Predicted CLEAN"],
)
st.table(cm_df)

st.divider()
st.subheader("Unresolved rate — shown prominently, not buried")
n_unresolved = int(round(ur * len(predictions)))
st.metric(
    "Unresolved (INSUFFICIENT_DATA / INSUFFICIENT_EVIDENCE)",
    f"{ur * 100:.1f}%  ({n_unresolved:,} / {len(predictions):,})",
)
st.caption("These are never forced into a FRAUD/CLEAN guess -- proof the system isn't guessing.")

st.divider()
st.subheader("Root-cause / cluster-type classification accuracy")
if view.startswith("Held-out"):
    st.caption(f"Computed on the {len(investigations)}-case real-investigated subset (same coverage caveat as above).")
if rc["n"] == 0:
    st.info("No comparable true-positive cases (need both a ground-truth fraud_type and an inferred root cause).")
else:
    st.metric(
        "Root cause matches ground truth",
        f"{rc['accuracy'] * 100:.1f}%  ({rc['matches']}/{rc['n']} true positives)",
    )

st.divider()
st.subheader("False-positive cost")
cost_col1, cost_col2, cost_col3 = st.columns(3)
with cost_col1:
    avg_minutes = st.slider("Avg. analyst review time (minutes)", 1.0, 30.0, cost_module.AVG_REVIEW_MINUTES, 0.5)
with cost_col2:
    hourly_cost = st.slider("Analyst hourly cost (₹)", 100.0, 2000.0, cost_module.ANALYST_HOURLY_COST_INR, 25.0)
with cost_col3:
    per_fp = cost_module.cost_per_false_positive(avg_minutes, hourly_cost)
    st.metric("Cost per false positive", f"₹{per_fp:,.2f}")

total_cost = cost_module.total_false_positive_cost(cm.fp, avg_minutes, hourly_cost)
st.metric(f"Total cost — {cm.fp} false positive(s) at the current mix", f"₹{total_cost:,.2f}")
st.caption(
    "Methodology: cost_per_fp = (review minutes / 60) × analyst hourly cost. A conservative lower bound -- "
    "it deliberately excludes harder-to-justify costs like customer friction/churn, which need a churn-rate "
    "assumption this dataset can't ground. Adjust the sliders to see every downstream number move with it."
)

st.divider()
st.subheader("Threshold sweep — deterministic layer's own tradeoff")
st.caption(
    "Re-derives the rules-engine-only verdict directly from each transaction's already-computed rule_score "
    "at a candidate cutoff (no re-run of clustering/spike detection, and no re-simulated AI output for "
    "cases that would become newly ambiguous at a different threshold -- that's real model output this "
    "sweep doesn't have without spending more budget)."
)
threshold = st.slider("HIGH_CONFIDENCE_THRESHOLD", min_value=5, max_value=90, value=45, step=5)
sweep_range = sorted(set([5, 15, 25, 35, 45, 55, 65, 75, 85, threshold]))
sweep = sweep_thresholds(result["transactions"], thresholds=sweep_range)

current = sweep[sweep["threshold"] == threshold].iloc[0]
s1, s2, s3, s4 = st.columns(4)
s1.metric("Precision @ threshold", f"{current['precision']:.3f}")
s2.metric("Recall @ threshold", f"{current['recall']:.3f}")
s3.metric("Resolved rate @ threshold", f"{current['resolved_rate'] * 100:.1f}%")
s4.metric("FP cost @ threshold", f"₹{cost_module.total_false_positive_cost(int(current['fp']), avg_minutes, hourly_cost):,.2f}")

chart_data = sweep.set_index("threshold")[["precision", "recall", "false_positive_rate"]]
st.line_chart(chart_data)
st.dataframe(sweep, width="stretch")

st.divider()
st.subheader("Throughput")
st.caption(
    "Deterministic layer only -- the AI layer's latency is per-call and API-bound, not a meaningful "
    "throughput claim, so it's reported separately rather than blended into one number."
)
throughput = throughput_loader()
t1, t2 = st.columns(2)
t1.metric("Records/sec (rules engine)", f"{throughput['records_per_second']:,.1f}")
t2.metric(
    "Measured run",
    f"{throughput['n_records']:,} records in {throughput['elapsed_seconds']:.2f}s",
)
