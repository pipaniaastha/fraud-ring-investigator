"""Renders a CaseBundle into the user-turn prompt sent to the model."""

from __future__ import annotations

import json

from .evidence import CaseBundle


def render_prompt(bundle: CaseBundle) -> str:
    payload = {
        "subject_transaction": bundle.subject_transaction,
        "rule_engine_score": bundle.rule_score,
        "rule_engine_fired_rules": bundle.fired_rules,
        "cluster_context": bundle.cluster_context,
        "allowed_txn_ids_to_cite": sorted(bundle.known_txn_ids),
        "allowed_signals_to_cite": sorted(bundle.known_signals),
    }
    return (
        "Investigate this ambiguous transaction using ONLY the evidence below. "
        "The rules engine could not confidently resolve it on its own -- that's why "
        "it's here.\n\n" + json.dumps(payload, indent=2, default=str)
    )
