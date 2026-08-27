"""
Shared data loading/caching for the Streamlit UI.

Rules-engine data is REAL, computed live from data/dev_set.csv by the Day 2
pipeline.

AI investigation data is NEVER fetched live from inside this app -- there is
no code path here that can call the real Anthropic API, on purpose, with a
$5 total budget to protect. load_investigations() only ever does one of two
things:
  1. Load real results from SAMPLE_INVESTIGATIONS_PATH on disk, if it
     exists -- produced by an explicit, deliberate CLI run
     (python -m src.ai_investigator.run ... --out ...), never by the UI.
  2. Fall back to the deterministic mock model for cases that file doesn't
     cover (or for everything, if the file doesn't exist at all).
Restarting, reloading, or leaving this app open can never spend budget.
"""

from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ai_investigator import mock_client  # noqa: E402
from src.ai_investigator.evidence import build_case  # noqa: E402
from src.ai_investigator.investigator import investigate_all  # noqa: E402
from src.ai_investigator.persistence import load_investigations as load_cached_investigations  # noqa: E402
from src.audit.human_decisions import latest_decision_by_txn_id  # noqa: E402
from src.audit.log import build_audit_log, write_audit_log  # noqa: E402
from src.rules_engine.pipeline import run_pipeline  # noqa: E402

DEV_SET_PATH = ROOT / "data" / "dev_set.csv"
AUDIT_LOG_PATH = ROOT / "data" / "audit_log.jsonl"
SAMPLE_INVESTIGATIONS_PATH = ROOT / "data" / "dev_set_ai_investigations_sample.json"
HUMAN_DECISIONS_PATH = ROOT / "data" / "human_decisions.jsonl"

HELD_OUT_SET_PATH = ROOT / "data" / "held_out_set.csv"
HELD_OUT_INVESTIGATIONS_PATH = ROOT / "data" / "held_out_set_ai_investigations_sample.json"


@st.cache_resource(show_spinner="Running the deterministic rules engine...")
def load_rules_result():
    return run_pipeline(str(DEV_SET_PATH))


@st.cache_resource(show_spinner="Loading AI investigations...")
def load_investigations():
    """
    Real investigations for whichever ambiguous txn_ids are covered by
    SAMPLE_INVESTIGATIONS_PATH (a real, budget-spending CLI run someone ran
    deliberately); the deterministic mock model fills in every ambiguous
    case that file doesn't cover. No live API call happens in this
    function, ever -- see the module docstring.
    """
    result = load_rules_result()
    ambiguous_ids = result["transactions"].loc[
        result["transactions"]["verdict"] == "AMBIGUOUS", "txn_id"
    ].tolist()

    investigations: dict = {}
    if SAMPLE_INVESTIGATIONS_PATH.exists():
        cached, _meta = load_cached_investigations(SAMPLE_INVESTIGATIONS_PATH)
        investigations.update(cached)

    missing_ids = [tid for tid in ambiguous_ids if tid not in investigations]
    if missing_ids:
        # Mock only -- never the real client -- for whatever the cached
        # sample doesn't cover.
        for inv in investigate_all(result, call_model_fn=mock_client.call_model):
            if inv.txn_id in missing_ids:
                inv.is_mock = True
                investigations[inv.txn_id] = inv

    return investigations


def sample_coverage() -> tuple[int, int]:
    """(real_count, total_ambiguous_count) -- for the UI's "N of M are real" banner."""
    result = load_rules_result()
    total = int((result["transactions"]["verdict"] == "AMBIGUOUS").sum())
    real_count = 0
    if SAMPLE_INVESTIGATIONS_PATH.exists():
        cached, _meta = load_cached_investigations(SAMPLE_INVESTIGATIONS_PATH)
        real_count = len(cached)
    return real_count, total


@st.cache_resource(show_spinner="Measuring rules-engine throughput...")
def load_throughput() -> dict:
    from src.evaluation.metrics import measure_rules_engine_throughput

    _, throughput = measure_rules_engine_throughput(str(DEV_SET_PATH))
    return throughput


@st.cache_resource(show_spinner="Running the deterministic rules engine (held-out set)...")
def load_held_out_rules_result():
    return run_pipeline(str(HELD_OUT_SET_PATH))


@st.cache_resource(show_spinner="Loading real held-out AI investigations...")
def load_held_out_investigations() -> tuple[dict, dict]:
    """
    The OFFICIAL Day 7 result set: ONLY real, live-investigated cases --
    no mock fill for whatever the fixed-budget sample didn't reach. Cases
    not in this dict stay absent, so combine.build_predictions correctly
    counts them as UNRESOLVED rather than a guess. Returns
    (investigations_by_txn_id, meta).
    """
    if not HELD_OUT_INVESTIGATIONS_PATH.exists():
        return {}, {}
    return load_cached_investigations(HELD_OUT_INVESTIGATIONS_PATH)


@st.cache_resource(show_spinner="Measuring rules-engine throughput (held-out set)...")
def load_held_out_throughput() -> dict:
    from src.evaluation.metrics import measure_rules_engine_throughput

    _, throughput = measure_rules_engine_throughput(str(HELD_OUT_SET_PATH))
    return throughput


@st.cache_resource(show_spinner="Building evidence bundles for ambiguous cases...")
def load_all_bundles():
    result = load_rules_result()
    ambiguous_ids = result["transactions"].loc[
        result["transactions"]["verdict"] == "AMBIGUOUS", "txn_id"
    ].tolist()
    return {tid: build_case(tid, result) for tid in ambiguous_ids}


@st.cache_resource(show_spinner="Building the audit trail...")
def load_audit_trail() -> pd.DataFrame:
    """
    Builds one audit record per transaction (both layers), computes the
    ALLOW/REVIEW policy-gate decision for each (src/audit/policy_gate.py),
    merges in any recorded human decisions (src/audit/human_decisions.py --
    an append-only event log, never overwritten by this function), persists
    the result to data/audit_log.jsonl (overwritten as a fresh snapshot on
    each run -- see src/audit/log.py), and returns it as a DataFrame.

    Cached (@st.cache_resource); call load_audit_trail.clear() after
    recording a new human decision so the next read picks it up.
    """
    result = load_rules_result()
    investigations = load_investigations()
    human_decisions = latest_decision_by_txn_id(HUMAN_DECISIONS_PATH)
    records = build_audit_log(result, investigations, human_decisions=human_decisions)
    write_audit_log(records, AUDIT_LOG_PATH)
    return pd.DataFrame([asdict(r) for r in records])
