"""
A stand-in for client.call_model with the exact same contract
(CaseBundle -> ModelInvestigationOutput), so the UI and the rest of the
pipeline can be built and demoed with realistic-looking investigations
before live API credentials/billing are sorted out.

This is NOT a fraud model. It's a deterministic heuristic over the same
evidence bundle the real model would see, used only to exercise
evidence.py / grounding.py / the UI with data of the correct shape.
Everything downstream of the model call -- citation validation, computed
confidence, the hard insufficient-evidence rule, the recommended-action
policy gate -- runs unmodified against this output, exactly as it would
against a real response. Swapping back to the real client.call_model is the
only change needed once live credentials work: pass it as
investigate_case(..., call_model_fn=client.call_model), or omit the
argument entirely, since that's the default.

To keep the UI honest about what "rejected evidence" looks like even before
a live model is available, this occasionally (about 1 in 7 fraud-leaning
cases) cites a signal that was never in the bundle -- the same shape a real
hallucination would take -- so grounding.validate_citations has something
real to catch and the UI's "rejected as unsupported" panel isn't empty air.
"""

from __future__ import annotations

import hashlib

from .evidence import CaseBundle
from .schema import EvidenceCitation, ModelInvestigationOutput

MOCK_PREFIX = "(MOCK — placeholder, no live model call was made) "


def _stable_fraction(seed: str) -> float:
    """Deterministic pseudo-random value in [0, 1) from a stable seed, so the
    same txn_id always produces the same mock output across reruns."""
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF


def call_model(bundle: CaseBundle) -> ModelInvestigationOutput:
    fraction = _stable_fraction(bundle.subject_txn_id)

    if bundle.rule_score >= 30 or bundle.cluster_context:
        conclusion = "LIKELY_FRAUD"
        evidence = [
            EvidenceCitation(
                txn_id=bundle.subject_txn_id,
                signal=bundle.fired_rules[0] if bundle.fired_rules else "transaction_field",
                detail="Rule engine signal present on this transaction.",
            )
        ]
        if bundle.cluster_context:
            cluster = bundle.cluster_context[0]
            siblings = cluster["member_transactions"]
            if siblings:
                evidence.append(EvidenceCitation(
                    txn_id=siblings[0]["txn_id"],
                    signal=cluster["subtype"],
                    detail=f"Shares a {cluster['subtype']} cluster with the subject transaction.",
                ))
        if fraction < (1 / 7):
            evidence.append(EvidenceCitation(
                txn_id=bundle.subject_txn_id,
                signal="unverified_external_blocklist_hit",
                detail="(intentionally unsupported -- demonstrates the rejection path)",
            ))
        summary = MOCK_PREFIX + "Shared-infrastructure signal present but below the rules engine's auto-resolve threshold."
    elif bundle.rule_score > 0:
        conclusion = "INSUFFICIENT_EVIDENCE"
        evidence = []
        summary = MOCK_PREFIX + "Only a weak, isolated signal -- not enough on its own to conclude either way."
    else:
        conclusion = "LIKELY_LEGITIMATE"
        evidence = [EvidenceCitation(
            txn_id=bundle.subject_txn_id,
            signal="transaction_field",
            detail="No rule-engine signal fired on this transaction.",
        )]
        summary = MOCK_PREFIX + "No corroborating signal found."

    return ModelInvestigationOutput(conclusion=conclusion, evidence=evidence, reasoning_summary=summary)
