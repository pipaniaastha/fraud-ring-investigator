"""
Investigation screen -- Day 4 UI skeleton (FEATURES.md section 8).

One clear investigation flow for a single ambiguous case:
cluster -> evidence -> confidence -> recommendation.

AI fields are real wherever data/dev_set_ai_investigations_sample.json
covers a case (a deliberate, budget-bounded CLI run), and mock elsewhere --
each case's `is_mock` flag says which. This page never triggers a live call.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import load_all_bundles, load_investigations, sample_coverage  # noqa: E402

st.set_page_config(page_title="Investigation — Fraud Ring Investigator", page_icon="🔎", layout="wide")

st.title("🔎 Investigation")
st.caption("Cluster → Evidence → Confidence → Recommendation, for one ambiguous case at a time.")

real_count, total_ambiguous = sample_coverage()
st.info(
    f"{real_count} of {total_ambiguous} ambiguous cases have **real** live-model results "
    f"(from a budget-bounded sample run); the rest show the **mock** model instead. Each case below "
    "is labeled. The cluster context is always real, from the deterministic rules engine.",
    icon="ℹ️",
)

bundles = load_all_bundles()
investigations = load_investigations()

ACTION_ICON = {
    "RECOMMEND_REVIEW": "🔴",
    "RECOMMEND_MONITOR": "🟡",
    "RECOMMEND_NO_ACTION": "🟢",
}

# --- Filters ---
filter_col1, filter_col2, filter_col3 = st.columns([2, 1, 1])
with filter_col1:
    conclusion_filter = st.multiselect(
        "Filter by AI conclusion",
        options=["LIKELY_FRAUD", "INSUFFICIENT_EVIDENCE", "LIKELY_LEGITIMATE"],
        default=["LIKELY_FRAUD", "INSUFFICIENT_EVIDENCE", "LIKELY_LEGITIMATE"],
    )
with filter_col2:
    only_clustered = st.checkbox("Only cases with cluster context", value=False)
with filter_col3:
    only_real = st.checkbox("Only real (live-model) cases", value=False)

filtered_ids = [
    tid for tid in bundles
    if investigations[tid].conclusion in conclusion_filter
    and (not only_clustered or bundles[tid].cluster_context)
    and (not only_real or not investigations[tid].is_mock)
]

st.write(f"**{len(filtered_ids)}** case(s) match your filters (of {len(bundles)} total ambiguous cases).")

if not filtered_ids:
    st.info("No cases match the current filters.")
    st.stop()

selected_txn_id = st.selectbox("Select a transaction to investigate", options=filtered_ids)

bundle = bundles[selected_txn_id]
inv = investigations[selected_txn_id]

st.divider()
badge = "🟡 MOCK result" if inv.is_mock else "🟢 REAL live-model result"
st.subheader(f"Transaction `{selected_txn_id}`  —  {badge}")
st.json(bundle.subject_transaction, expanded=False)
st.caption(f"Rule engine score: **{bundle.rule_score}** · Fired rules: {bundle.fired_rules or 'none'}")

st.subheader("1. Cluster")
if bundle.cluster_context:
    for cluster in bundle.cluster_context:
        with st.expander(f"{cluster['subtype']}  ·  {cluster['source']}  ·  {cluster['cluster_id']}", expanded=True):
            st.write(cluster["stats"])
            if cluster["member_transactions"]:
                st.caption("Other transactions in this cluster:")
                st.dataframe(pd.DataFrame(cluster["member_transactions"]), width="stretch")
            else:
                st.caption("No other member transactions in this cluster.")
else:
    st.info("No cluster membership -- this is an isolated transaction with only a weak, per-transaction signal.")

st.subheader("2. Evidence")
if inv.evidence:
    st.dataframe(pd.DataFrame(inv.evidence), width="stretch")
else:
    st.info("No validated evidence cited -- the expected shape for an INSUFFICIENT_EVIDENCE conclusion.")

if inv.rejected_evidence:
    with st.expander(f"⚠️ {len(inv.rejected_evidence)} citation(s) rejected as unsupported", expanded=False):
        st.caption(
            "These were claimed by the model but weren't in the evidence bundle it was given -- "
            "dropped before they could count as evidence. Nothing unsupported reaches the numbers above."
        )
        st.dataframe(pd.DataFrame(inv.rejected_evidence), width="stretch")

st.subheader("3. Confidence")
conf_col1, conf_col2 = st.columns([1, 3])
conf_col1.metric("Computed confidence", f"{inv.confidence:.2f}")
with conf_col2:
    st.progress(inv.confidence)
    st.caption("Computed from validated evidence + rule strength -- never self-reported by the model (see schema.py).")

st.subheader("4. Recommendation")
st.markdown(f"### {ACTION_ICON.get(inv.recommended_action, '')} {inv.recommended_action}")
st.caption(
    "Advisory only, from a fixed (conclusion, confidence) policy table -- never an auto-block. "
    "A human makes the final ALLOW / REVIEW / BLOCK call (FEATURES.md section 4)."
)

if inv.overridden:
    st.error(
        f"The model's raw conclusion was **{inv.model_conclusion}**, but it was overridden to "
        f"**{inv.conclusion}** because no cited evidence survived grounding."
    )

if inv.error:
    st.error(f"AI call failed and fell back to human review: {inv.error}")

st.text_area("Reasoning summary", inv.reasoning_summary, disabled=True)

with st.expander("Raw evidence bundle sent to the model (audit trail)"):
    st.json({
        "subject_transaction": bundle.subject_transaction,
        "rule_engine_score": bundle.rule_score,
        "rule_engine_fired_rules": bundle.fired_rules,
        "cluster_context": bundle.cluster_context,
        "allowed_txn_ids_to_cite": sorted(bundle.known_txn_ids),
        "allowed_signals_to_cite": sorted(bundle.known_signals),
    })
