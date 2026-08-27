"""
Human decision capture -- the other half of FEATURES.md section 4's policy
gate. gate() (policy_gate.py) produces an automated ALLOW/REVIEW
disposition; this module is where an actual human closes the loop by
recording their own final decision -- including BLOCK, which the automated
gate can never produce on its own.

Decisions are a genuine event log (who decided what, when, and why), so
unlike the audit trail's per-run snapshot (src/audit/log.py), this file is
appended to, never overwritten -- a re-run of the pipeline must not erase
a reviewer's prior decisions.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .policy_gate import ALLOW, BLOCK, REVIEW

VALID_DECISIONS = {ALLOW, REVIEW, BLOCK}


@dataclass
class HumanDecision:
    txn_id: str
    decision: str        # ALLOW | REVIEW | BLOCK -- BLOCK only ever appears here, never from gate()
    reviewer: str
    notes: str
    decided_at: str


def record_human_decision(txn_id: str, decision: str, reviewer: str, notes: str = "") -> HumanDecision:
    if decision not in VALID_DECISIONS:
        raise ValueError(f"decision must be one of {sorted(VALID_DECISIONS)}, got {decision!r}")
    if not reviewer.strip():
        raise ValueError("reviewer name is required -- a decision must be attributable to someone")
    return HumanDecision(
        txn_id=txn_id,
        decision=decision,
        reviewer=reviewer.strip(),
        notes=notes.strip(),
        decided_at=datetime.now(timezone.utc).isoformat(),
    )


def append_human_decision(decision: HumanDecision, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(decision)) + "\n")


def load_human_decisions(path: str | Path) -> list[HumanDecision]:
    path = Path(path)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return [HumanDecision(**json.loads(line)) for line in f if line.strip()]


def latest_decision_by_txn_id(path: str | Path) -> dict[str, HumanDecision]:
    """The most recent decision per txn_id, in case a reviewer changed their mind."""
    latest: dict[str, HumanDecision] = {}
    for d in load_human_decisions(path):
        latest[d.txn_id] = d  # later entries in the file overwrite earlier ones
    return latest
