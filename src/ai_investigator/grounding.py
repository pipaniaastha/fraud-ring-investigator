"""
Anti-hallucination grounding, evidence-derived confidence, and the section-4
policy gate. None of these are the model's job:

  - validate_citations: drop any evidence citation whose txn_id or signal
    wasn't actually in the bundle we gave the model. A citation that doesn't
    check out is not evidence -- it's an unsupported claim, and FEATURES.md
    section 3 requires those to never stand.
  - compute_confidence: derived from how much of the model's evidence
    survived validation and how much rule-engine signal the case already
    carried. The model is never asked for a confidence number (see
    schema.py) -- this is the only place a confidence value is produced.
  - enforce_hard_rules: a FRAUD/LEGITIMATE conclusion with zero grounded
    evidence gets overridden to INSUFFICIENT_EVIDENCE. The model does not
    get to force an answer the evidence doesn't support.
  - decide_recommended_action: a fixed (conclusion, confidence) -> action
    mapping. Section 4 requires this policy gate be enforced OUTSIDE the AI,
    and it never resolves to a block/ban -- only a recommendation to review,
    monitor, or take no action.
"""

from __future__ import annotations

from src.rules_engine import config as rules_config

from . import config
from .evidence import CaseBundle
from .schema import ModelInvestigationOutput


def validate_citations(bundle: CaseBundle, output: ModelInvestigationOutput) -> tuple[list, list]:
    validated, rejected = [], []
    for citation in output.evidence:
        grounded = citation.txn_id in bundle.known_txn_ids and citation.signal in bundle.known_signals
        (validated if grounded else rejected).append(citation.model_dump())
    return validated, rejected


def compute_confidence(bundle: CaseBundle, validated_evidence: list, conclusion: str) -> float:
    groundedness = min(len(validated_evidence) / config.CONFIDENCE_FULLY_GROUNDED_CITATIONS, 1.0)
    rule_strength = min(bundle.rule_score / rules_config.HIGH_CONFIDENCE_THRESHOLD, 1.0)
    score = (
        config.CONFIDENCE_GROUNDEDNESS_WEIGHT * groundedness
        + config.CONFIDENCE_RULE_STRENGTH_WEIGHT * rule_strength
    )
    if conclusion == "INSUFFICIENT_EVIDENCE":
        score = min(score, config.INSUFFICIENT_EVIDENCE_CONFIDENCE_CAP)
    return round(score, 3)


def enforce_hard_rules(conclusion: str, validated_evidence: list) -> tuple[str, bool]:
    if conclusion in ("LIKELY_FRAUD", "LIKELY_LEGITIMATE") and not validated_evidence:
        return "INSUFFICIENT_EVIDENCE", True
    return conclusion, False


def decide_recommended_action(conclusion: str, confidence: float) -> str:
    if conclusion in ("LIKELY_FRAUD", "INSUFFICIENT_EVIDENCE"):
        return config.ACTION_REVIEW
    if conclusion == "LIKELY_LEGITIMATE" and confidence >= config.CONFIDENCE_ACTION_THRESHOLD:
        return config.ACTION_NO_ACTION
    return config.ACTION_MONITOR
