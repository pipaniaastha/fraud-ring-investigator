"""
The explicit policy gate -- FEATURES.md section 4.

This is the single place that turns a computed recommendation (from either
the rules engine or the AI investigation layer) plus the transaction's
amount into one of exactly two automated dispositions: ALLOW or REVIEW.
BLOCK exists as a value only a human can set (see record_human_decision) --
nothing upstream of this gate, and nothing in this module, can ever
produce it. That is what "AI recommends only, never auto-blocks" means in
code: the gate() function is structurally incapable of returning BLOCK.

Two rules are enforced here, deliberately outside both src/rules_engine and
src/ai_investigator -- neither the deterministic rules nor the AI model
gets a vote on the FINAL gate output, only on what's fed into it:

  1. Anything other than a confidently-clean recommendation always goes to
     REVIEW. RECOMMEND_REVIEW obviously does; RECOMMEND_MONITOR (a
     low-confidence "probably legitimate" call) does too -- FEATURES.md
     section 4 requires low-confidence cases to always route to a human,
     and MONITOR is precisely the low-confidence case.
  2. A high-impact transaction is never auto-ALLOWed, no matter how
     confident either layer was. HIGH_IMPACT_AMOUNT_THRESHOLD is set at
     the dev set's ~99th percentile transaction amount (~Rs 7,024) --
     rounded to Rs 7,500 -- so the top ~1% of transactions by value always
     get a second look, independent of the fraud/clean call.
"""

from __future__ import annotations

from typing import Optional

ALLOW = "ALLOW"
REVIEW = "REVIEW"
BLOCK = "BLOCK"  # never returned by gate() -- only ever set by a human, see record_human_decision

HIGH_IMPACT_AMOUNT_THRESHOLD = 7500.0  # Rs -- ~99th percentile of dev-set transaction amounts

# Recommendations that mean "not a confident, clean case" -- always gated to REVIEW,
# independent of amount. Only RECOMMEND_NO_ACTION can ever reach ALLOW.
_ALWAYS_REVIEW_RECOMMENDATIONS = {"RECOMMEND_REVIEW", "RECOMMEND_MONITOR"}


def gate(*, recommended_action: str, amount: Optional[float]) -> str:
    """
    recommended_action: whatever src.ai_investigator.grounding.decide_recommended_action
    or src.audit.log's rules-engine-only mapping already produced
    (RECOMMEND_REVIEW / RECOMMEND_MONITOR / RECOMMEND_NO_ACTION).
    amount: the transaction's amount, for the high-impact override. None is
    treated as "unknown amount" -- never auto-ALLOWed either, since an
    amount the system couldn't even read is not a case to wave through.
    """
    if recommended_action in _ALWAYS_REVIEW_RECOMMENDATIONS:
        return REVIEW
    if amount is None or amount >= HIGH_IMPACT_AMOUNT_THRESHOLD:
        return REVIEW
    return ALLOW
