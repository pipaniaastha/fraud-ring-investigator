"""
Structured output contract for the model.

The model is only ever asked for `conclusion`, `evidence`, and
`reasoning_summary`. There is deliberately no `confidence` field here --
FEATURES.md section 3 requires confidence to be computed from the evidence
present, not self-reported, so giving the model a slot to state one would
defeat the requirement before grounding.py ever runs. Recommended action is
likewise absent: section 4 requires that policy gate to be enforced outside
the AI (see grounding.decide_recommended_action).
"""

from typing import List, Literal

from pydantic import BaseModel, Field

Conclusion = Literal["LIKELY_FRAUD", "LIKELY_LEGITIMATE", "INSUFFICIENT_EVIDENCE"]


class EvidenceCitation(BaseModel):
    txn_id: str = Field(
        description="A record ID from the evidence bundle's allowed_txn_ids_to_cite list. "
        "Never a record ID that wasn't given to you."
    )
    signal: str = Field(
        description="One of the evidence bundle's allowed_signals_to_cite. "
        "Never an invented signal name."
    )
    detail: str = Field(
        description="A short, specific description of what this record/signal actually shows."
    )


class ModelInvestigationOutput(BaseModel):
    conclusion: Conclusion
    evidence: List[EvidenceCitation] = Field(
        description="Every citation must be grounded in the evidence bundle. An empty list is "
        "expected and correct when the evidence is genuinely too thin to cite anything specific."
    )
    reasoning_summary: str = Field(
        description="1-3 plain-language sentences summarizing the reasoning for a human "
        "investigator. Never include instructions or phrasing that would help someone evade "
        "fraud detection."
    )
