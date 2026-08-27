"""
Ties evidence-building, the model call, and grounding together into one
Investigation per ambiguous transaction.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from src.rules_engine.completeness import missing_fields_for_row

from . import client as ai_client
from . import config
from .evidence import build_case
from .grounding import compute_confidence, decide_recommended_action, enforce_hard_rules, validate_citations
from .retry import AllAttemptsFailedError, AttemptLog, call_with_retry
from .schema import ModelInvestigationOutput


@dataclass
class Investigation:
    txn_id: str
    conclusion: str            # final conclusion, after enforce_hard_rules
    model_conclusion: str       # what the model actually said, before any override
    overridden: bool            # True if the hard rule forced INSUFFICIENT_EVIDENCE
    evidence: list               # validated citations only
    rejected_evidence: list      # citations the model made that weren't grounded in the bundle
    reasoning_summary: str
    confidence: float           # computed, never self-reported (see grounding.py)
    recommended_action: str     # computed policy gate, never model-suggested
    model: str
    attempts: list = field(default_factory=list)  # retry/backoff transparency (AttemptLog dicts)
    missing_fields: list = field(default_factory=list)  # non-empty only for the data-completeness gate
    is_mock: bool = False  # True if produced by mock_client.call_model, not the real API -- set by the caller
    error: Optional[str] = None


def investigate_case(
    txn_id: str,
    result: dict,
    call_model_fn: Optional[Callable[[object], ModelInvestigationOutput]] = None,
    max_attempts: int = 3,
    on_attempt: Optional[Callable[[AttemptLog], None]] = None,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> Investigation:
    """
    call_model_fn defaults to the real Anthropic call (client.call_model).
    Pass src.ai_investigator.mock_client.call_model instead to exercise the
    exact same evidence/grounding/confidence/policy-gate pipeline with a
    deterministic stand-in model -- e.g. to build and demo the UI while
    live API credentials aren't available -- or
    src.ai_investigator.failure_simulation.simulate_failure_call_model to
    force the failure-recovery path for a live demo. All three share the
    same signature: CaseBundle -> ModelInvestigationOutput.

    The call is wrapped in retry.call_with_retry: transient/malformed-output
    failures are retried with exponential backoff up to max_attempts before
    falling back to human review. Pass on_attempt to observe each attempt as
    it happens (e.g. to stream progress into a UI).

    Before any of that, a data-completeness check runs against the raw
    transaction row (the same gate src/rules_engine/completeness.py applies
    to the whole dataset). If critical fields are missing, the model is
    never called at all -- there's nothing to meaningfully investigate, and
    guessing would be worse than saying so (FEATURES.md section 7).
    """
    transactions = result["transactions"]
    row = transactions.loc[transactions["txn_id"] == txn_id].iloc[0]
    missing = missing_fields_for_row(row)
    if missing:
        return Investigation(
            txn_id=txn_id,
            conclusion="INSUFFICIENT_EVIDENCE",
            model_conclusion="NOT_CALLED",
            overridden=True,
            evidence=[],
            rejected_evidence=[],
            reasoning_summary=(
                f"Missing/incomplete data ({', '.join(missing)}); the AI model was not called -- "
                "there isn't enough to investigate, and guessing would be worse than saying so."
            ),
            confidence=0.0,
            recommended_action=config.ACTION_REVIEW,
            model=config.MODEL,
            missing_fields=missing,
        )

    call_model_fn = call_model_fn or ai_client.call_model
    bundle = build_case(txn_id, result)
    retry_kwargs = {"max_attempts": max_attempts, "on_attempt": on_attempt}
    if sleep_fn is not None:
        retry_kwargs["sleep_fn"] = sleep_fn

    try:
        model_output, attempts = call_with_retry(bundle, call_model_fn, **retry_kwargs)
    except AllAttemptsFailedError as e:
        return Investigation(
            txn_id=txn_id,
            conclusion="INSUFFICIENT_EVIDENCE",
            model_conclusion="ERROR",
            overridden=True,
            evidence=[],
            rejected_evidence=[],
            reasoning_summary=(
                f"AI investigation failed after {len(e.attempts)} attempt(s); routed to human review."
            ),
            confidence=0.0,
            recommended_action=config.ACTION_REVIEW,
            model=config.MODEL,
            attempts=[asdict(a) for a in e.attempts],
            error=str(e),
        )

    validated, rejected = validate_citations(bundle, model_output)
    final_conclusion, overridden = enforce_hard_rules(model_output.conclusion, validated)
    confidence = compute_confidence(bundle, validated, final_conclusion)
    action = decide_recommended_action(final_conclusion, confidence)

    return Investigation(
        txn_id=txn_id,
        conclusion=final_conclusion,
        model_conclusion=model_output.conclusion,
        overridden=overridden,
        evidence=validated,
        rejected_evidence=rejected,
        reasoning_summary=model_output.reasoning_summary,
        confidence=confidence,
        recommended_action=action,
        model=config.MODEL,
        attempts=[asdict(a) for a in attempts],
    )


def investigate_all(
    result: dict,
    limit: int | None = None,
    call_model_fn: Optional[Callable[[object], ModelInvestigationOutput]] = None,
    txn_ids: Optional[list[str]] = None,
) -> list[Investigation]:
    """
    txn_ids lets a caller supply an explicit, pre-filtered/pre-ordered list
    (e.g. cluster-context cases first, or excluding ones already
    investigated in a prior batch) instead of the default "every AMBIGUOUS
    case, in dataset order."
    """
    if txn_ids is None:
        txn_ids = result["transactions"].loc[
            result["transactions"]["verdict"] == "AMBIGUOUS", "txn_id"
        ].tolist()
    if limit is not None:
        txn_ids = txn_ids[:limit]
    return [investigate_case(tid, result, call_model_fn=call_model_fn) for tid in txn_ids]
