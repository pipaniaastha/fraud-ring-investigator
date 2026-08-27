"""
Audit Trail -- FEATURES.md section 5.

Every detection this pipeline made, logged: what, why (fired rules / AI
evidence), confidence, and the recommended action -- searchable, filterable,
and exportable. Persisted to data/audit_log.jsonl on each pipeline run (see
src/audit/log.py); this page reads the in-memory copy built alongside it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import AUDIT_LOG_PATH, HUMAN_DECISIONS_PATH, load_audit_trail, sample_coverage  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.audit.human_decisions import append_human_decision, record_human_decision  # noqa: E402
from src.audit.policy_gate import ALLOW, BLOCK, REVIEW  # noqa: E402

st.set_page_config(page_title="Audit Trail — Fraud Ring Investigator", page_icon="🗂️", layout="wide")

st.title("🗂️ Audit Trail")
st.caption(
    "Every detection, logged before any downstream action: what, why, evidence, confidence, "
    "recommended action."
)

real_count, total_ambiguous = sample_coverage()
st.info(
    f"`ai_investigation` rows: {real_count} of {total_ambiguous} are **real** live-model results "
    f"(`ai_is_mock = False`); the rest are the mock model. `rules_engine`-sourced rows are always real.",
    icon="ℹ️",
)

log = load_audit_trail().copy()
log["date"] = pd.to_datetime(log["timestamp"]).dt.date

st.caption(f"Persisted to `{AUDIT_LOG_PATH.relative_to(AUDIT_LOG_PATH.parents[1])}` on every pipeline run.")

# --- Filters ---
f1, f2, f3, f4 = st.columns(4)
with f1:
    date_options = sorted(log["date"].unique())
    date_filter = st.multiselect("Date", options=date_options, default=date_options)
with f2:
    verdict_filter = st.multiselect(
        "Rules verdict", options=sorted(log["rules_verdict"].unique()),
        default=sorted(log["rules_verdict"].unique()),
    )
with f3:
    action_filter = st.multiselect(
        "Recommended action", options=sorted(log["recommended_action"].unique()),
        default=sorted(log["recommended_action"].unique()),
    )
with f4:
    cluster_search = st.text_input("Cluster ID contains", "")

filtered = log[
    log["date"].isin(date_filter)
    & log["rules_verdict"].isin(verdict_filter)
    & log["recommended_action"].isin(action_filter)
]
if cluster_search:
    filtered = filtered[filtered["cluster_ids"].apply(lambda ids: any(cluster_search in c for c in ids))]

st.write(f"**{len(filtered):,}** of {len(log):,} logged records match your filters.")

display_cols = [
    "txn_id", "timestamp", "source", "rules_verdict", "rule_score", "fired_rules",
    "cluster_ids", "ai_conclusion", "ai_confidence", "ai_overridden", "ai_is_mock",
    "recommended_action", "gate_decision", "human_decision", "human_reviewer",
]
st.dataframe(filtered[display_cols], width="stretch", height=420)
st.caption(
    "`gate_decision` (ALLOW/REVIEW) is the automated policy gate's output "
    "(`src/audit/policy_gate.py`) -- it can never be BLOCK. `human_decision` (ALLOW/REVIEW/BLOCK), "
    "when present, is what a reviewer actually recorded below, and is the real final call."
)

csv_bytes = filtered.to_csv(index=False).encode("utf-8")
st.download_button(
    "Export filtered rows as CSV", data=csv_bytes,
    file_name="audit_trail_export.csv", mime="text/csv",
)

st.divider()
st.subheader("Full chain for one record")
st.caption("Click any flagged item's txn_id below to see its complete 'why was this flagged?' chain.")
options = filtered["txn_id"].tolist()
if options:
    selected = st.selectbox("txn_id", options=options)
    row = log.loc[log["txn_id"] == selected].iloc[0]
    st.json(row.to_dict())

    st.divider()
    st.subheader("Record a human decision")
    st.caption(
        "This is the other half of the policy gate (FEATURES.md section 4): the automated gate above "
        "can only ever say ALLOW or REVIEW -- BLOCK is a decision only a human can make, recorded here "
        "and appended to an event log (`data/human_decisions.jsonl`), never overwritten by a later pipeline run."
    )
    with st.form("human_decision_form", clear_on_submit=True):
        dcol1, dcol2, dcol3 = st.columns([1, 1, 2])
        with dcol1:
            decision_choice = st.selectbox("Decision", options=[ALLOW, REVIEW, BLOCK])
        with dcol2:
            reviewer = st.text_input("Reviewer name")
        with dcol3:
            notes = st.text_input("Notes (optional)")
        submitted = st.form_submit_button("Record decision")

    if submitted:
        try:
            decision = record_human_decision(selected, decision_choice, reviewer=reviewer, notes=notes)
        except ValueError as e:
            st.error(str(e))
        else:
            append_human_decision(decision, HUMAN_DECISIONS_PATH)
            load_audit_trail.clear()  # so the table reflects this decision on the next read
            st.success(f"Recorded **{decision.decision}** for `{selected}` by {decision.reviewer}.")
            st.rerun()
else:
    st.info("No records match the current filters.")
