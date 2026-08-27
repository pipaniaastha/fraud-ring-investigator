"""
Failure-Recovery Demo -- FEATURES.md section 7.

Two deliberate, live demo moments, not things we hope nobody asks about:

  1. "Simulate AI Failure": forces the AI call to fail live, system retries
     with backoff, then falls back to human review.
  2. "Simulate Missing/Incomplete Data": forces a transaction's critical
     fields to be missing, and shows the system saying so explicitly --
     without even calling the model -- instead of guessing.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import load_all_bundles, load_rules_result  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.ai_investigator import mock_client  # noqa: E402
from src.ai_investigator.failure_simulation import simulate_failure_call_model  # noqa: E402
from src.ai_investigator.incomplete_data_simulation import investigate_with_missing_fields  # noqa: E402
from src.ai_investigator.investigator import investigate_case  # noqa: E402
from src.rules_engine.completeness import IDENTITY_FIELDS, REQUIRED_FIELDS  # noqa: E402

st.set_page_config(page_title="Failure Recovery — Fraud Ring Investigator", page_icon="🧯", layout="wide")

st.title("🧯 Failure-Recovery Demo")
st.caption(
    "Two planned demo moments (FEATURES.md section 7), not things we hope nobody asks about."
)

result = load_rules_result()
bundles = load_all_bundles()

tab_failure, tab_missing_data = st.tabs(["💥 Simulate AI Failure", "📄 Simulate Missing/Incomplete Data"])

# --------------------------------------------------------------------------
# Tab 1: Simulate AI Failure
# --------------------------------------------------------------------------
with tab_failure:
    st.caption(
        "Forces the AI call to fail live, watch retry-with-backoff happen, then watch the system "
        "fall back to human review -- shown, not hidden."
    )

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        txn_id = st.selectbox("Ambiguous transaction to investigate", options=list(bundles.keys()), key="fail_txn")
    with col2:
        max_attempts = st.slider("Max attempts", min_value=1, max_value=5, value=3, key="fail_attempts")
    with col3:
        simulate_failure = st.toggle("💥 Simulate AI failure", value=True, key="fail_toggle")

    st.caption(
        "With the toggle on, every attempt is forced to fail (`failure_simulation.simulate_failure_call_model`) "
        "so you can watch every attempt exhaust and the fallback happen. Turn it off to run the normal "
        "(mock) model instead -- same code path, no simulated failure."
    )

    if st.button("Run investigation", type="primary", key="fail_run"):
        call_model_fn = simulate_failure_call_model if simulate_failure else mock_client.call_model

        status = st.status("Calling the AI investigation layer...", expanded=True)

        def on_attempt(attempt_log):
            if attempt_log.succeeded:
                status.write(f"✅ Attempt {attempt_log.attempt}/{max_attempts} succeeded.")
            else:
                line = f"❌ Attempt {attempt_log.attempt}/{max_attempts} failed: {attempt_log.error}"
                if attempt_log.delay_before_next_seconds is not None:
                    line += f"  →  retrying in {attempt_log.delay_before_next_seconds:.0f}s..."
                status.write(line)

        inv = investigate_case(
            txn_id, result,
            call_model_fn=call_model_fn,
            max_attempts=max_attempts,
            on_attempt=on_attempt,
            sleep_fn=time.sleep,  # real delays -- this is the point of the demo
        )

        if inv.error:
            status.update(label="All attempts exhausted -- fell back to human review.", state="error", expanded=True)
        else:
            status.update(label="Investigation completed.", state="complete", expanded=False)

        st.divider()
        r1, r2, r3 = st.columns(3)
        r1.metric("Conclusion", inv.conclusion)
        r2.metric("Confidence", f"{inv.confidence:.2f}")
        r3.metric("Recommended action", inv.recommended_action)

        if inv.error:
            st.error(
                f"AI investigation failed after {len(inv.attempts)} attempt(s). "
                "The system did **not** guess -- it routed this case to human review instead:\n\n"
                f"> {inv.reasoning_summary}"
            )
        else:
            st.success(f"Resolved on attempt {len(inv.attempts)}/{max_attempts}: {inv.reasoning_summary}")

        with st.expander("Full attempt log", expanded=True):
            for a in inv.attempts:
                icon = "✅" if a["succeeded"] else "❌"
                delay = f" (waited {a['delay_before_next_seconds']:.0f}s before next attempt)" if a.get(
                    "delay_before_next_seconds"
                ) else ""
                st.write(f"{icon} Attempt {a['attempt']}: {'succeeded' if a['succeeded'] else a['error']}{delay}")

    st.divider()
    st.markdown(
        """
**What this demonstrates**
- **Retry with backoff**: a transient/malformed-output failure (`AIInvestigationError`, from
  `src/ai_investigator/client.py`) is retried with exponential backoff (`src/ai_investigator/retry.py`)
  before giving up.
- **Malformed AI output → rejected, retried**: `client.call_model` normalizes *any* failure to parse a
  valid structured response into the same `AIInvestigationError`, so it's retried exactly like an API
  error, not silently accepted as a bad answer.
- **Fall back to human review, never a guess**: when every attempt fails, the system does not force a
  fraud/clean conclusion -- it returns `INSUFFICIENT_EVIDENCE` + `RECOMMEND_REVIEW`, with the full
  attempt log preserved for the audit trail.
        """
    )

# --------------------------------------------------------------------------
# Tab 2: Simulate Missing/Incomplete Data
# --------------------------------------------------------------------------
with tab_missing_data:
    st.caption(
        "Forces one or more of a transaction's fields to go missing, and shows the system saying so "
        "explicitly -- without even calling the model -- instead of guessing a verdict."
    )

    # txn_id itself must never be blankable -- it's the lookup key investigate_with_missing_fields
    # uses to find the row in the first place.
    blankable_fields = sorted((set(REQUIRED_FIELDS) | set(IDENTITY_FIELDS)) - {"txn_id"})

    col1, col2 = st.columns([2, 2])
    with col1:
        data_txn_id = st.selectbox(
            "Ambiguous transaction to investigate", options=list(bundles.keys()), key="data_txn"
        )
    with col2:
        fields_to_blank = st.multiselect(
            "Fields to blank out (simulated data corruption)",
            options=blankable_fields,
            default=["device_id", "ip_address", "card_bin"],
            key="data_fields",
            help=(
                f"Required fields: {REQUIRED_FIELDS}. Identity fields (need at least ONE present): "
                f"{IDENTITY_FIELDS}. Blanking any single required field, or ALL THREE identity fields "
                "together, trips the completeness gate."
            ),
        )

    st.caption(
        "This never touches the real dataset -- `incomplete_data_simulation.investigate_with_missing_fields` "
        "runs against a throwaway copy of this one transaction's row."
    )

    if st.button("Run investigation with this data", type="primary", key="data_run"):
        model_called = {"value": False}

        def tracking_mock_call(bundle):
            model_called["value"] = True
            return mock_client.call_model(bundle)

        inv = investigate_with_missing_fields(
            data_txn_id, result, fields_to_blank=fields_to_blank, call_model_fn=tracking_mock_call
        )

        st.divider()
        if inv.missing_fields:
            st.error(
                f"**Completeness gate tripped** -- missing: {', '.join(inv.missing_fields)}. "
                f"Model called: **{model_called['value']}** (should be `False`)."
            )
        else:
            st.success(
                f"Data judged complete enough to investigate. Model called: **{model_called['value']}** "
                "(should be `True`)."
            )

        r1, r2, r3 = st.columns(3)
        r1.metric("Conclusion", inv.conclusion)
        r2.metric("Confidence", f"{inv.confidence:.2f}")
        r3.metric("Recommended action", inv.recommended_action)

        st.text_area("Reasoning summary", inv.reasoning_summary, disabled=True, key="data_reasoning")

    st.divider()
    st.markdown(
        """
**What this demonstrates**
- **The completeness gate runs before the model is ever called**
  (`src/rules_engine/completeness.py`, shared by the rules engine and
  `investigator.investigate_case`) -- no API cost is spent finding out a
  transaction can't be meaningfully assessed.
- **The same gate protects the deterministic layer too**: `src/rules_engine/pipeline.py`
  flags any transaction missing these fields as `INSUFFICIENT_DATA`, distinct from a
  `CLEAN` verdict -- "no signal found" and "nothing to check" are not the same claim.
- **Partial gaps don't over-trigger**: a single missing field like `card_bin` (normal for
  UPI/wallet payments) does *not* trip the gate -- only a required field, or *all three*
  identity fields together, does.
        """
    )
