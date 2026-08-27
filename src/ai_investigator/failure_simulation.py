"""
The "Simulate AI Failure" mechanism -- FEATURES.md section 7. This is a
first-class demo feature, not test scaffolding: a deliberate, visible way to
force the AI call to fail so retry-with-backoff and the human-review
fallback can be shown happening live, instead of only existing in code
nobody ever watches run.
"""

from __future__ import annotations

from .client import AIInvestigationError
from .evidence import CaseBundle
from .schema import ModelInvestigationOutput


class SimulatedAIFailure(AIInvestigationError):
    """Raised by simulate_failure_call_model -- a deliberately-triggered
    failure, not a real API problem, but handled through the exact same
    AIInvestigationError path retry.py and investigator.py already have."""


def simulate_failure_call_model(bundle: CaseBundle) -> ModelInvestigationOutput:
    raise SimulatedAIFailure(
        "simulated AI failure (user-triggered demo) -- the real model was never called"
    )
