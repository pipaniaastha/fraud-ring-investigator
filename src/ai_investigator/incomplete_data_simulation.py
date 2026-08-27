"""
Simulate missing/incomplete data reaching the AI investigation layer --
FEATURES.md section 7's companion to failure_simulation.py's "Simulate AI
Failure": a deliberate, visible way to show the system saying "not enough
data to investigate" instead of guessing, on demand, for a demo.
"""

from __future__ import annotations

from typing import Any

from .investigator import Investigation, investigate_case


def investigate_with_missing_fields(
    txn_id: str,
    result: dict,
    fields_to_blank: list[str],
    **investigate_kwargs: Any,
) -> Investigation:
    """
    Runs investigate_case against a COPY of `result` where the given fields
    on txn_id's row have been blanked out (set to None) -- the real dataset
    is never mutated. This exercises the exact same completeness gate
    investigate_case always runs (src/rules_engine/completeness.py), just
    against deliberately-corrupted input instead of waiting for real bad
    data to show up.
    """
    if "txn_id" in fields_to_blank:
        raise ValueError("txn_id can't be blanked -- it's the lookup key used to find the row")

    transactions = result["transactions"].copy()
    mask = transactions["txn_id"] == txn_id
    for field_name in fields_to_blank:
        transactions.loc[mask, field_name] = None
    modified_result = {**result, "transactions": transactions}
    return investigate_case(txn_id, modified_result, **investigate_kwargs)
