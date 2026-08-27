"""
Direct Anthropic API call -- one model, called through the official SDK,
no agent framework, no LangChain.

Every failure mode here -- API errors, rate limits, connection failures, and
a malformed/unparseable structured response -- is normalized to a single
AIInvestigationError. That's what retry.call_with_retry catches to drive
the visible retry-with-backoff behavior (FEATURES.md section 7); this
module's only job is to make sure nothing escapes as some other exception
type, and nothing here silently fabricates a result on a bad response.

Every successful call's real token usage is accumulated (get_usage_totals),
so a batch run can report an exact $ cost instead of a guess -- this
project runs on a small, fixed budget, and "roughly a few cents a call" is
not good enough to make a spend decision on. Only successful calls are
counted, since a 401/connection-error attempt isn't billed.
"""

from __future__ import annotations

import anthropic

from . import config
from .evidence import CaseBundle
from .prompt import render_prompt
from .schema import ModelInvestigationOutput

# Rs/USD pricing table is out of scope here -- these are USD per Anthropic's
# published per-model rates. Update PRICING_PER_MTOK_USD if config.MODEL changes
# to a model not listed (an unlisted model reports cost as None, never a guess).
PRICING_PER_MTOK_USD = {
    "claude-opus-5": {"input": 5.00, "output": 25.00},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00},
}

_usage_totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}


def reset_usage_totals() -> None:
    global _usage_totals
    _usage_totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}


def get_usage_totals() -> dict:
    """Cumulative real token usage across every successful call_model() call
    since the last reset_usage_totals(), plus the exact $ cost at
    config.MODEL's published rate (None if that model isn't in the pricing
    table -- never a guessed number)."""
    totals = dict(_usage_totals)
    pricing = PRICING_PER_MTOK_USD.get(config.MODEL)
    if pricing is None:
        totals["estimated_cost_usd"] = None
    else:
        totals["estimated_cost_usd"] = (
            totals["input_tokens"] / 1_000_000 * pricing["input"]
            + totals["output_tokens"] / 1_000_000 * pricing["output"]
        )
    return totals

SYSTEM_PROMPT = """You are a fraud investigation assistant for a payments risk team.

You are given ONE ambiguous transaction that a deterministic rules engine could
NOT confidently resolve as fraud or clean, plus every signal the rules engine
found for it -- including clusters it partially matches and shared-network
groups that were checked and explicitly NOT treated as a ring.

Rules, strictly enforced:
1. Cite ONLY txn_ids from allowed_txn_ids_to_cite and signals from
   allowed_signals_to_cite. Never invent a record ID, a signal name, or a
   fact that isn't in the evidence bundle you were given.
2. If the evidence is genuinely thin, conflicting, or just as explainable as
   coincidence, your conclusion MUST be INSUFFICIENT_EVIDENCE. Do not force
   a fraud or clean conclusion to look more decisive than the evidence
   supports -- an empty evidence list under INSUFFICIENT_EVIDENCE is the
   correct, expected shape for a genuinely unresolvable case.
3. This is a defensive tool for a risk team, not a guide for evading
   detection. Never include instructions, phrasing, or reasoning that would
   help someone circumvent fraud controls. Describe only what the evidence
   shows and what an investigator should look at next.
4. Do not report a confidence score or recommend a block/ban action --
   those are computed and gated outside of you.
"""

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


class AIInvestigationError(Exception):
    """Raised when the model call or structured parse fails."""


def call_model(bundle: CaseBundle) -> ModelInvestigationOutput:
    client = _get_client()
    try:
        response = client.messages.parse(
            model=config.MODEL,
            max_tokens=config.MAX_TOKENS,
            system=SYSTEM_PROMPT,
            output_config={"effort": config.EFFORT},
            messages=[{"role": "user", "content": render_prompt(bundle)}],
            output_format=ModelInvestigationOutput,
        )
    except anthropic.RateLimitError as e:
        raise AIInvestigationError(f"rate limited: {e.message}") from e
    except anthropic.APIStatusError as e:
        raise AIInvestigationError(f"API error ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise AIInvestigationError(f"connection error: {e}") from e
    except AIInvestigationError:
        raise
    except Exception as e:
        # Anything else -- e.g. a malformed response that fails structured
        # parsing in some way client.messages.parse's own error handling
        # didn't already cover -- is still a failure this layer must recover
        # from, not crash on. Normalize it the same way.
        raise AIInvestigationError(f"malformed AI response: {e}") from e

    if response.parsed_output is None:
        raise AIInvestigationError("model did not return a valid structured output")

    if response.usage is not None:
        _usage_totals["calls"] += 1
        _usage_totals["input_tokens"] += response.usage.input_tokens
        _usage_totals["output_tokens"] += response.usage.output_tokens

    return response.parsed_output
