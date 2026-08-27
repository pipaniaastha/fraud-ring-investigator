"""Audit trail data model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class AuditRecord:
    txn_id: str
    logged_at: str          # when this audit record was produced (ISO, UTC)
    timestamp: str           # the transaction's own timestamp (for date filtering)
    source: str               # "rules_engine" | "ai_investigation"
    rules_verdict: str        # CLEAN | FRAUD_LIKELY | AMBIGUOUS | INSUFFICIENT_DATA
    rule_score: int
    recommended_action: str   # granular recommendation, unified across both layers -- never a block/ban
    gate_decision: str = ""   # ALLOW | REVIEW -- the automated policy gate's output (policy_gate.gate); never BLOCK
    human_decision: Optional[str] = None    # ALLOW | REVIEW | BLOCK, if a reviewer recorded one -- overrides gate_decision
    human_reviewer: Optional[str] = None
    human_notes: Optional[str] = None
    human_decided_at: Optional[str] = None
    fired_rules: list = field(default_factory=list)
    cluster_ids: list = field(default_factory=list)
    missing_fields: list = field(default_factory=list)  # non-empty only for INSUFFICIENT_DATA rows
    ai_conclusion: Optional[str] = None
    ai_confidence: Optional[float] = None
    ai_evidence: Optional[list] = None
    ai_rejected_evidence: Optional[list] = None
    ai_overridden: Optional[bool] = None
    ai_attempts: Optional[list] = None
    ai_error: Optional[str] = None
    ai_model: Optional[str] = None
    ai_is_mock: Optional[bool] = None
