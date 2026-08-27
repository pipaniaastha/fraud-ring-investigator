"""
Rule Dry-Run -- FEATURES.md section 8: "flip a rule on/off, watch the
cluster decision change live."

Toggles each named rule (src/rules_engine/config.py's RULE_POINTS) on/off
and lets the HIGH_CONFIDENCE_THRESHOLD slide, re-running the deterministic
pipeline's scoring step live (scoring.score_transactions' rule_points/
threshold overrides -- clustering and spike detection are untouched, since
neither depends on these, so only the verdict step changes). Runs against
data/dev_set.csv; no AI call anywhere on this page.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import DEV_SET_PATH, load_rules_result  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.rules_engine import config as rules_config  # noqa: E402
from src.rules_engine.pipeline import run_pipeline  # noqa: E402

st.set_page_config(page_title="Rule Dry-Run — Fraud Ring Investigator", page_icon="🧪", layout="wide")

st.title("🧪 Rule Dry-Run")
st.caption(
    "Flip a rule on/off, slide the auto-resolve threshold, and watch verdicts change live -- "
    "against data/dev_set.csv, deterministic layer only, no AI call."
)

baseline_result = load_rules_result()
baseline_txns = baseline_result["transactions"]

st.subheader("Rules")
rule_names = list(rules_config.RULE_POINTS.keys())
cols = st.columns(4)
enabled = {}
for i, rule in enumerate(rule_names):
    with cols[i % 4]:
        enabled[rule] = st.checkbox(f"{rule} ({rules_config.RULE_POINTS[rule]} pts)", value=True, key=f"rule_{rule}")

threshold = st.slider(
    "HIGH_CONFIDENCE_THRESHOLD", min_value=5, max_value=100,
    value=rules_config.HIGH_CONFIDENCE_THRESHOLD, step=5,
)

active_rule_points = {rule: points for rule, points in rules_config.RULE_POINTS.items() if enabled[rule]}
disabled_rules = [rule for rule in rule_names if not enabled[rule]]

dry_run_result = run_pipeline(str(DEV_SET_PATH), rule_points=active_rule_points, high_confidence_threshold=threshold)
dry_run_txns = dry_run_result["transactions"]

if disabled_rules:
    st.warning(f"Disabled: {', '.join(disabled_rules)}", icon="🚫")
if threshold != rules_config.HIGH_CONFIDENCE_THRESHOLD:
    st.warning(
        f"Threshold changed: {rules_config.HIGH_CONFIDENCE_THRESHOLD} → {threshold}",
        icon="🎚️",
    )

st.divider()
st.subheader("Verdict counts: baseline vs. this dry-run")
baseline_counts = baseline_txns["verdict"].value_counts()
dry_run_counts = dry_run_txns["verdict"].value_counts()
compare_df = pd.DataFrame({"baseline": baseline_counts, "dry-run": dry_run_counts}).fillna(0).astype(int)
compare_df["change"] = compare_df["dry-run"] - compare_df["baseline"]
st.table(compare_df)

merged = baseline_txns[["txn_id", "verdict", "rule_score"]].merge(
    dry_run_txns[["txn_id", "verdict", "rule_score"]], on="txn_id", suffixes=("_baseline", "_dry_run")
)
changed = merged[merged["verdict_baseline"] != merged["verdict_dry_run"]]

st.metric("Transactions whose verdict changed", f"{len(changed):,}")

st.divider()
st.subheader("Changed transactions")
if changed.empty:
    st.info("No verdicts changed with the current toggles -- try disabling a rule with real weight (45+ pts).")
else:
    st.dataframe(changed, width="stretch", height=300)

    st.subheader("Inspect one transaction")
    selected_txn_id = st.selectbox("txn_id", options=changed["txn_id"].tolist())

    baseline_row = baseline_txns.loc[baseline_txns["txn_id"] == selected_txn_id].iloc[0]
    dry_run_row = dry_run_txns.loc[dry_run_txns["txn_id"] == selected_txn_id].iloc[0]

    b_col, d_col = st.columns(2)
    with b_col:
        st.markdown("**Baseline (all rules, default threshold)**")
        st.metric("Verdict", baseline_row["verdict"])
        st.metric("Score", int(baseline_row["rule_score"]))
        st.json({"fired_rules": baseline_row["fired_rules"], "evidence": baseline_row["evidence"]})
    with d_col:
        st.markdown("**This dry-run**")
        st.metric("Verdict", dry_run_row["verdict"])
        st.metric("Score", int(dry_run_row["rule_score"]))
        st.json({"fired_rules": dry_run_row["fired_rules"], "evidence": dry_run_row["evidence"]})
