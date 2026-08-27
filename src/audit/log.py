"""
Builds and persists the audit trail: one record per transaction, covering
both layers -- what the rules engine decided, and, for AMBIGUOUS cases,
what the AI investigation layer concluded, with its full evidence chain and
final recommended action. Every field here traces back to something already
computed by src/rules_engine or src/ai_investigator; nothing is invented in
this module.

Persistence note: write_audit_log overwrites data/audit_log.jsonl with a
full snapshot of the current pipeline run. That fits a static, reproducible
dev-set batch run, where "the current run" is the meaningful unit. A
production system ingesting a live transaction stream would append one
record per event instead -- append_audit_log is provided for that case, for
whenever this moves off a static dev set.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from src.ai_investigator import config as ai_config
from src.ai_investigator.investigator import Investigation

from .human_decisions import HumanDecision
from .models import AuditRecord
from .policy_gate import gate


def _cluster_ids(evidence: list) -> list:
    if not isinstance(evidence, list):
        return []
    return sorted({e["cluster_id"] for e in evidence if e.get("cluster_id")})


def build_audit_log(
    result: dict,
    investigations: dict[str, Investigation],
    human_decisions: dict[str, HumanDecision] | None = None,
) -> list[AuditRecord]:
    now = datetime.now(timezone.utc).isoformat()
    human_decisions = human_decisions or {}
    records = []
    for _, row in result["transactions"].iterrows():
        txn_id = row["txn_id"]
        rules_verdict = row["verdict"]
        amount = row["amount"] if "amount" in row.index else None
        fired_rules = row["fired_rules"] if isinstance(row["fired_rules"], list) else []
        evidence = row["evidence"] if isinstance(row["evidence"], list) else []
        cluster_ids = _cluster_ids(evidence)

        missing_fields = row["missing_fields"] if "missing_fields" in row.index and isinstance(
            row["missing_fields"], list
        ) else []

        inv = investigations.get(txn_id) if rules_verdict == "AMBIGUOUS" else None
        if inv is not None:
            recommended_action = inv.recommended_action
            record = AuditRecord(
                txn_id=txn_id, logged_at=now, timestamp=str(row["timestamp"]),
                source="ai_investigation", rules_verdict=rules_verdict,
                rule_score=int(row["rule_score"]), recommended_action=recommended_action,
                gate_decision=gate(recommended_action=recommended_action, amount=amount),
                fired_rules=fired_rules, cluster_ids=cluster_ids, missing_fields=inv.missing_fields,
                ai_conclusion=inv.conclusion, ai_confidence=inv.confidence,
                ai_evidence=inv.evidence, ai_rejected_evidence=inv.rejected_evidence,
                ai_overridden=inv.overridden, ai_attempts=inv.attempts,
                ai_error=inv.error, ai_model=inv.model, ai_is_mock=inv.is_mock,
            )
        else:
            # FRAUD_LIKELY and INSUFFICIENT_DATA both warrant a human look --
            # a missing-data row is not "clean", it's unassessed. Only a
            # rules-confirmed CLEAN verdict gets NO_ACTION.
            recommended_action = (
                ai_config.ACTION_NO_ACTION if rules_verdict == "CLEAN" else ai_config.ACTION_REVIEW
            )
            record = AuditRecord(
                txn_id=txn_id, logged_at=now, timestamp=str(row["timestamp"]),
                source="rules_engine", rules_verdict=rules_verdict,
                rule_score=int(row["rule_score"]), recommended_action=recommended_action,
                gate_decision=gate(recommended_action=recommended_action, amount=amount),
                fired_rules=fired_rules, cluster_ids=cluster_ids, missing_fields=missing_fields,
            )

        decision = human_decisions.get(txn_id)
        if decision is not None:
            record.human_decision = decision.decision
            record.human_reviewer = decision.reviewer
            record.human_notes = decision.notes
            record.human_decided_at = decision.decided_at

        records.append(record)
    return records


def write_audit_log(records: list[AuditRecord], path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(asdict(r), default=str) + "\n")


def append_audit_log(records: list[AuditRecord], path: str | Path) -> None:
    """For a live/streaming system: append one line per new record instead
    of overwriting the snapshot -- not used by the current dev-set demo."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(asdict(r), default=str) + "\n")


def load_audit_log_lines(path: str | Path) -> list[dict]:
    path = Path(path)
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
