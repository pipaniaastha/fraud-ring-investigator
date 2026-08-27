# Guardrail Statement — Deterministic Detection Layer

This is pitch material, not just an implementation note: it states exactly
what the deterministic layer (`src/rules_engine/`) is responsible for, and
why AI is deliberately not used here.

## What this layer handles

Everything that can be resolved from **observable, structured transaction
fields** using **fixed, auditable arithmetic** — no model, no prompt, no
learned weight:

1. **Rolling, time-of-day-aware baseline** (`baseline.py`) — expected
   transaction volume per time bucket, computed from the same clock-time
   bucket on prior days, so a normal daytime rush is never compared against
   a quiet-overnight average.
2. **Spike detection** (`spike_detection.py`) — current bucket count vs. that
   baseline, gated on both a z-score (statistical significance) and a ratio
   (practical significance), so a bucket only trips the alarm when it is
   both unusual for that time of day and large enough to matter.
3. **Clustering by shared infrastructure** (`clustering.py`) — device ID +
   IP pairing, device-only pairing (for slow-burn rings that rotate IP),
   card BIN burst detection, and geography (impossible-travel) checks.
4. **Rule-based scoring** (`scoring.py`) — every point on a transaction's
   score is attributable to one named rule that fired against one of the
   above. The score bands (`config.py`) resolve the obvious majority as
   `FRAUD_LIKELY` or `CLEAN` without ever calling a model.

On the dev set, this layer resolves **87.3%** of transactions
(`FRAUD_LIKELY` or `CLEAN`) with **100% precision and 100% recall** among
those it resolves — it does not guess on the remainder; it defers them.

## Why AI is deliberately NOT used here

- **No hallucination risk on the majority case.** A ring of six fake
  customers funneling through one device+IP pair in a 45-minute window is
  not a judgment call — it's arithmetic. Asking a model to "decide" this
  would add latency, cost, and a non-zero chance of an ungrounded answer to
  a question that already has a deterministic answer.
- **Every decision is reproducible and explainable before it reaches a
  human.** `fired_rules` on every transaction names the exact rule(s) that
  produced its score. An auditor doesn't need to trust a model's stated
  reasoning — they can re-run the same arithmetic and get the same answer.
- **It defines the AI layer's actual job.** By construction, this layer
  passes to AI investigation (Day 3) only the cases it could not confidently
  resolve — clusters with partial, conflicting, or thin evidence, plus
  transactions that look individually odd (device changed for this
  customer, at an unusual hour or for an unusually large amount) but have no
  corroborating shared-infrastructure signal. That is exactly where a model's
  judgment adds value instead of being asked to re-derive a plain rule.
- **It's cheap to run at scale.** No API call, no rate limit, no per-record
  cost — every transaction gets scored, not just a sampled subset.

## What this layer deliberately does NOT try to resolve

- A single geography-anomaly pair on the customer's **own, unchanged**
  device (`geography_anomaly_same_device`, worth partial score only) — this
  shape is also produced by pure coincidence (e.g. a customer's device
  briefly appearing in an unrelated shared-network location shortly before
  or after their normal-city transaction). Full-confidence scoring is
  reserved for pairs where the device ALSO changed between legs — the
  account-takeover fingerprint.
- Shared IP address **alone**. `cluster_by_ip_only` explicitly looks for
  these groups and logs them to the audit trail as reviewed-not-flagged,
  precisely so office/home-network noise isn't mistaken for a ring; only a
  shared **device** on top of a shared IP is treated as a ring signal.
- Any transaction whose only signal is a single weak, isolated anomaly
  (`isolated_anomaly`, worth 25 of the 45 points needed to auto-resolve) —
  on its own this only pushes a case into `AMBIGUOUS`, never resolves it.

These are the cases the AI investigation layer exists for.
