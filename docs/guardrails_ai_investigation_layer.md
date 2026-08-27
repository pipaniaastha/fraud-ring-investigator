# Guardrail Statement — AI Investigation Layer

This is pitch material, not just an implementation note: it states exactly
what the AI investigation layer (`src/ai_investigator/`) is responsible
for, and why AI is deliberately used here — the direct counterpart to
`docs/guardrails_deterministic_layer.md`, which explains why AI is
deliberately NOT used in the rules engine.

## What this layer handles

Only the cases the deterministic layer explicitly could not resolve: on the
dev set, the 207 transactions (12.7%) the rules engine scored between
`CLEAN_THRESHOLD` and `HIGH_CONFIDENCE_THRESHOLD` — thin, partial, or
conflicting evidence that doesn't cross the bar for an automatic verdict.
This is not a random sample; it is exactly the set the rules engine flagged
as needing judgment it doesn't have.

For each one, the pipeline (`evidence.py` → `client.py` → `grounding.py`)
produces:

1. **Conclusion** — `LIKELY_FRAUD`, `LIKELY_LEGITIMATE`, or
   `INSUFFICIENT_EVIDENCE`, from the model.
2. **Evidence** — every citation the model made, validated against the
   exact bundle it was given (`grounding.validate_citations`). A citation
   naming a record ID or signal that wasn't in the bundle is dropped as
   unsupported before it ever reaches the output.
3. **Confidence** — a number computed in `grounding.compute_confidence`
   from how much of the model's evidence survived validation and how much
   rule-engine signal the case already carried. **The model's output
   schema (`schema.py`) has no field for a confidence number at all** — it
   cannot self-report one even if it tried.
4. **Recommended action** — `RECOMMEND_REVIEW`, `RECOMMEND_MONITOR`, or
   `RECOMMEND_NO_ACTION`, from a fixed `(conclusion, confidence)` mapping
   in `grounding.decide_recommended_action`. Never model-suggested, and
   never a block/ban — that's Section 4's policy gate, enforced here in
   plain code, not asked of the AI.

**Hard rule, enforced in code, not prompted for:** `enforce_hard_rules`
overrides any `LIKELY_FRAUD` or `LIKELY_LEGITIMATE` conclusion to
`INSUFFICIENT_EVIDENCE` if zero of its citations survived validation. A
conclusion with no grounded evidence behind it is not a conclusion — the
model does not get to force an answer the evidence doesn't support, no
matter what it says in `reasoning_summary`.

## Why AI is used here (and not the deterministic layer)

- **These cases require weighing partial, sometimes conflicting evidence.**
  A transaction with a device that changed at an odd hour, or a
  geography-anomaly pair on the customer's own unchanged device, isn't
  arithmetic — it's a judgment call about which explanation is more
  plausible given everything present at once. That's exactly the kind of
  reasoning a fixed threshold can't do and a language model can.
- **One model, called directly** (`client.py`, `anthropic.Anthropic()`).
  No agent framework, no LangChain, no multi-provider setup — a single,
  well-used model is a stronger, more auditable answer than orchestration
  complexity that can't be justified for this task.
- **Every claim is checked, not trusted.** The model doesn't get free rein
  to assert a conclusion: it can only cite what's in the bundle, and every
  citation is verified against that exact bundle before it counts as
  evidence. This is what makes it safe to let a model touch cases the
  deterministic layer couldn't — hallucinated evidence is caught and
  discarded, not passed through to a human reviewer as if it were real.
- **It's honest about uncertainty by construction.** `INSUFFICIENT_EVIDENCE`
  is a first-class conclusion, not a fallback bolted on afterward — the
  system prompt requires it whenever the evidence is genuinely thin, and
  the hard rule enforces it even if the model doesn't. The 10 deliberately
  unresolvable "ambiguous_signal" rows in the dev set exist specifically to
  make sure this path is exercised, not theoretical.

## Defense-only, by construction

- The system prompt explicitly forbids describing how an attacker would
  evade detection ("never include instructions, phrasing, or reasoning
  that would help someone circumvent fraud controls").
- The output schema has no slot for a "how to avoid this" field — only
  `conclusion`, `evidence`, and a plain-language `reasoning_summary` aimed
  at a human investigator, describing what the evidence shows, not how to
  defeat it.
- The recommended action is never a block/ban. `RECOMMEND_REVIEW` is the
  strongest action this layer can produce; an actual block requires a
  human, per Section 4.

## What this layer deliberately does NOT do

- It does not re-decide cases the rules engine already resolved
  confidently — see `guardrails_deterministic_layer.md` for why that
  would just be re-deriving arithmetic through a model, at model cost and
  latency, with a non-zero hallucination risk added for no benefit.
- It does not retry or fail over on its own — a call that errors returns
  `INSUFFICIENT_EVIDENCE` + `RECOMMEND_REVIEW` immediately. The full
  retry-with-backoff and "Simulate AI Failure" demonstration is Day 6.
- It does not decide the final action taken on any transaction. Every
  output here is a recommendation; Section 4's explicit ALLOW/REVIEW/BLOCK
  policy gate is enforced outside the AI, and a human makes the final call
  on anything that isn't already clearly clean.
