"""
Data-completeness gate, shared by the rules engine and the AI investigation
layer (src/ai_investigator/investigator.py imports missing_fields_for_row
directly). FEATURES.md section 7: missing/incomplete data must make the
system say so explicitly, never silently resolve to a guess. A transaction
with nothing to go on that happens to score 0 rule points would otherwise
be indistinguishable from a transaction that was actually evaluated and
found clean -- those are not the same claim, and only one of them is true
when the required fields are missing.
"""

from __future__ import annotations

import pandas as pd

# A transaction missing any of these can't be meaningfully timed, scored,
# or attributed to a customer at all.
REQUIRED_FIELDS = ["txn_id", "timestamp", "customer_id", "amount", "status"]

# At least one of these must be present -- these are the only signals
# clustering (device+IP, device-only, BIN-burst) has to work with. All
# three missing means no shared-infrastructure rule could ever fire, for
# lack of anything to compare.
IDENTITY_FIELDS = ["device_id", "ip_address", "card_bin"]
IDENTITY_LABEL = "device_id/ip_address/card_bin (all missing)"


def missing_fields_for_row(row: pd.Series) -> list[str]:
    """List of field labels missing from this transaction that deterministic
    detection needs to mean anything. Empty list = complete enough to assess."""
    gaps = [f for f in REQUIRED_FIELDS if f not in row.index or pd.isna(row[f])]
    has_any_identity = any(f in row.index and pd.notna(row[f]) for f in IDENTITY_FIELDS)
    if not has_any_identity:
        gaps.append(IDENTITY_LABEL)
    return gaps


def assess_completeness(df: pd.DataFrame) -> pd.DataFrame:
    """Per-row completeness assessment for a whole DataFrame. Returns a
    DataFrame with txn_id, is_complete, and missing_fields, aligned for a
    merge back onto the original (not positional -- always join on txn_id)."""
    rows = []
    for _, row in df.iterrows():
        gaps = missing_fields_for_row(row)
        rows.append({"txn_id": row["txn_id"], "is_complete": len(gaps) == 0, "missing_fields": gaps})
    return pd.DataFrame(rows)
