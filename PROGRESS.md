# Build Progress Log
Fraud-Spike / Abuse-Ring Investigator — Razorpay AI Buildathon 2026

Format: what got built, what got tested, any deviation from FEATURES.md and why.

---

## Day 1 — Synthetic Data Generator
Status: ✅ done

Built `src/data_generator.py`. Produces two independently-seeded datasets
(not a split of one run) so the held-out set can't be memorized:
  - `data/dev_set.csv`   — 1636 records, seed=42,  Aug 10-15
  - `data/held_out_set.csv` — 1636 records, seed=999, Aug 20-25
  - Zero txn_id overlap between the two, verified.

Fraud rate: 10.5-10.8%. Deliberately elevated vs. real-world (<1%) for a
bounded demo dataset -- documented here so it's an honest, stated choice,
not a hidden one that could inflate our precision/recall numbers unfairly.

Patterns embedded, with counts (dev set):
  - device_ip_ring:    90 txns (5 rings)   -- shared device+IP, distinct fake customer IDs
  - card_testing:      48 txns (4 bursts)  -- small amounts, same BIN family, rapid-fire
  - slow_burn_ring:    24 txns (3 rings)   -- spread over 2 days, evades short-window checks
  - geography_anomaly:  8 txns (4 pairs)   -- same customer, impossible travel time
  - ambiguous_signal:  ~2-3 txns           -- genuinely mixed ground truth, same features

Also built, both verified by spot-check:
  - Legit noise: shared IP but distinct devices per customer (e.g. office wifi) --
    confirms the system will need real device-vs-network distinction, not just
    "shared anything = suspicious"
  - 10 genuinely ambiguous cases: elevated amount + odd hour + new device, but
    ground truth splits ~50/50 on similar-looking inputs -- this is what should
    force the AI layer's "insufficient evidence" path in section 3 of FEATURES.md

Deviation from plan: none. Matches FEATURES.md section 1 in full, including
the SHOULD-HAVE items (noise, ambiguous cases, dev/held-out split).

Next: Day 2, deterministic rules engine (spike detection + clustering) against
`dev_set.csv`. Held-out set stays untouched until the Day 7 evaluation.

---

## Day 2 — Deterministic Rules Engine
Status: ✅ done

Built `src/rules_engine/` as a package, run via
`python -m src.rules_engine.pipeline data/dev_set.csv [--out <path>]`:
  - `config.py`       — every threshold in one place (feeds the Day 8 rule dry-run toggle)
  - `baseline.py`     — rolling baseline, bucketed (default 15 min), each bucket compared
                        only to the same clock-time bucket on prior days so it adapts to
                        time-of-day volume patterns instead of one flat average
  - `spike_detection.py` — flags a bucket only when it clears both a z-score threshold
                        (statistical significance) and a ratio threshold (practical size)
  - `clustering.py`   — four independent passes: device+IP pairing (rings/card-testing
                        bursts), device-only pairing (slow-burn rings that rotate IP),
                        card-BIN burst detection, and geography/impossible-travel pairs;
                        also an IP-only pass that is logged but never scored, so
                        shared-network noise is demonstrably reviewed and rejected
  - `anomaly_signals.py` — per-transaction weak signals (device changed for this customer
                        + odd hour or elevated amount) so an isolated odd transaction with
                        no cluster lands in AMBIGUOUS instead of silently CLEAN
  - `scoring.py`      — additive, per-rule-named point score; bands to FRAUD_LIKELY /
                        CLEAN / AMBIGUOUS (config.HIGH_CONFIDENCE_THRESHOLD /
                        CLEAN_THRESHOLD) — every point traces to one fired rule, nothing
                        self-reported
  - `pipeline.py`     — orchestrates the above, prints a run summary, and (dev-set only)
                        an informal sanity precision/recall against ground truth, clearly
                        labeled as NOT the Day 7 held-out evaluation

Dev-set result (`data/dev_set_scored.csv`, ground truth used only for this
sanity check, never as detection input):
  - 87.3% of transactions resolved by rules alone (no AI call)
  - Among resolved: precision = 1.000, recall = 1.000 (tp=170, fp=0, fn=0)
  - All 3 slow_burn_rings, all 4 geography_anomaly pairs, all device_ip_ring
    and card_testing bursts recovered
  - All 10 deliberately-ambiguous ground-truth rows correctly land in
    AMBIGUOUS, not force-resolved
  - The 14 legit-noise shared-IP groups are reviewed and logged
    (`ip_only_reviewed`) but never auto-flagged

Two real bugs found and fixed during build, worth recording:
  1. The slow-burn ring generator shares `device_id` but randomizes
    `ip_address` per transaction, so the initial device+IP clustering pass
    never saw it as a cluster (0/3 slow-burn rings caught). Fixed by adding
    `cluster_by_device_only`, a device-alone pass restricted to spans of 20+
    hours, so it can't accidentally swallow tight device+IP bursts that
    already have a stronger, more specific classification.
  2. A geo-anomaly rule scored 0 points due to a silent string-key mismatch
    (`"geo_anomaly"` in config vs. `"geography_anomaly"` in the cluster's
    subtype label) — all 8 embedded geography-anomaly rows were passing
    through clustering and then getting dropped in scoring. Fixed by
    aligning the key names to the dataset's own `fraud_type` vocabulary.
  3. (Design fix, not a bug) The first version of geo-anomaly detection had
    27 false positives, all from the *legit_noise* generator: a real
    customer's own device briefly placed in an unrelated shared-network
    city, adjacent in time to their normal-city transaction, looks like
    impossible travel by coincidence. Fixed by requiring the device_id to
    ALSO differ between the two legs for full-confidence scoring (the real
    account-takeover fingerprint); same-device pairs now score as a weak
    signal that lands in AMBIGUOUS instead of auto-resolving either way.

Also added:
  - `docs/guardrails_deterministic_layer.md` — the required written guardrail
    statement: what this layer handles and why AI is deliberately not used
    here (pitch material, referenced directly from FEATURES.md section 2)
  - `tests/test_rules_engine.py` (8 tests, all passing) — regression guard
    against dev_set.csv: every embedded ring is recovered, no false
    positives/negatives among resolved verdicts, legit noise is never
    auto-flagged, ambiguous ground truth is never force-resolved, majority
    resolved without AI, baseline genuinely varies by time of day
  - `requirements.txt`

Environment note: this machine had no Python, Node, or WSL installed at the
start of Day 2. Installed Python 3.12 via `winget` (user confirmed first)
plus pandas/numpy/pytest, and added it to the user PATH so it persists for
the rest of the 10-day build.

Deviation from plan: none functionally, but the rules engine required two
targeted design decisions beyond a literal reading of FEATURES.md section 2
(the device-only clustering pass, and the same-device-vs-different-device
split on geography anomalies) to correctly handle patterns the Day 1
generator embeds. Both are logged above with the reasoning.

Next: Day 3, AI investigation layer -- fires only on the 207 AMBIGUOUS
transactions from this run, structured output (Conclusion / Evidence /
Confidence / Recommended action), with an honest insufficient-evidence path.

---

## Day 3 — AI Investigation Layer
Status: ✅ built and unit-tested; ⏳ not yet run live against all 207 cases
(no ANTHROPIC_API_KEY configured on this machine yet -- see note below)

Built `src/ai_investigator/` as a package, run via
`python -m src.ai_investigator.run data/dev_set.csv [--limit N] [--out <path>]`:
  - `config.py`   — model (`claude-opus-5` default, env-overridable), effort,
                    max_tokens, and the weights/thresholds behind confidence
                    and the recommended-action policy gate
  - `schema.py`   — the model's structured output contract: `conclusion`,
                    `evidence` (cited txn_id + signal + detail), and
                    `reasoning_summary`. Deliberately has NO `confidence`
                    field and NO `recommended_action` field -- the model is
                    never given a slot to self-report either
  - `evidence.py` — builds the per-transaction evidence bundle handed to the
                    model: its own observable fields, every rule the rules
                    engine already fired for it, and full context of any
                    cluster it belongs to (including clusters that scored
                    too low to resolve it, and shared-IP groups reviewed and
                    explicitly rejected as a ring signal). Ground-truth
                    columns are never included in the bundle
  - `prompt.py`   — renders a bundle into the user-turn prompt
  - `client.py`   — the only place that calls Anthropic directly
                    (`anthropic.Anthropic().messages.parse(...)`, structured
                    output via `output_format=ModelInvestigationOutput`); no
                    agent framework, no LangChain
  - `grounding.py` — the actual guardrail: `validate_citations` drops any
                    citation whose txn_id or signal wasn't in the bundle;
                    `compute_confidence` derives a number from validated-
                    citation count + the rules engine's own rule_score
                    (never from the model's words); `enforce_hard_rules`
                    forces `INSUFFICIENT_EVIDENCE` whenever a FRAUD/
                    LEGITIMATE conclusion has zero grounded evidence;
                    `decide_recommended_action` is a fixed
                    (conclusion, confidence) -> action table that can never
                    produce a block/ban (Section 4's policy gate, enforced
                    outside the AI, as required)
  - `investigator.py` — ties the above into one `Investigation` record per
                    case; an API/parse failure degrades to
                    `INSUFFICIENT_EVIDENCE` + `RECOMMEND_REVIEW` rather than
                    crashing a batch run (full retry/backoff demo is Day 6)
  - `run.py`      — CLI: runs the Day 2 pipeline, investigates whatever it
                    left AMBIGUOUS, prints a summary, optional JSON export

Also added:
  - `docs/guardrails_ai_investigation_layer.md` — the required "why AI IS
    needed here" guardrail statement, the direct counterpart to Day 2's
    "why AI is NOT used" statement
  - `tests/test_ai_investigator.py` (12 tests, all passing, zero network
    calls / no API key required): citation grounding drops unknown txn_ids
    and unknown signal names; the hard rule forces
    `INSUFFICIENT_EVIDENCE` when a conclusion has no grounded evidence and
    leaves it alone when it does; confidence rises with more validated
    evidence and higher rule_score and is capped low whenever the
    conclusion is `INSUFFICIENT_EVIDENCE`; recommended action is always
    `RECOMMEND_REVIEW` for fraud and insufficient-evidence conclusions and
    is never a block/ban; three end-to-end tests with the model call
    mocked out cover the happy path, an API-failure fallback, and a
    hallucinated-citation override
  - Verified `evidence.py`/`prompt.py` build correct, real bundles against
    the actual 207 dev-set AMBIGUOUS cases (isolated_anomaly-only,
    spike_window-only, and geography_anomaly_same_device-with-cluster-
    context cases all inspected) -- no live model call needed for this
  - `anthropic>=1.1` and `pydantic>=2.0` added to `requirements.txt`

Environment note: this machine has no `ANTHROPIC_API_KEY` and no `ant` CLI
profile configured, so `src/ai_investigator/run.py` has not yet been
exercised against a real model call. Everything downstream of the model
call (grounding, confidence, the hard rule, the policy gate) is verified
with a mocked model response instead, which is also why the tests can
double as a guardrail regression suite independent of model behavior later.
Running the real 207-case dev-set investigation is the first thing to do
once a key is available -- ask the user before spending real API budget on
a full run; a `--limit N` smoke test is the cheap way to sanity-check
against a live model first.

Deviation from plan: none functionally. One deliberate design choice beyond
a literal reading of FEATURES.md section 3: `recommended_action` is fully
computed in `grounding.py`, not model-suggested at all (only `conclusion`,
`evidence`, and `reasoning_summary` come from the model). This follows
Section 4's requirement that the ALLOW/REVIEW/BLOCK-style policy gate be
"enforced outside the AI" -- treating it as model output and then
overriding it would be less honest than never asking the model for it.

Next: Day 4, UI skeleton -- dashboard + investigation screen layout.

---

## Day 4 — UI Skeleton
Status: ✅ done (mocked AI data, per plan -- see Day 3 note on API billing)

Built a Streamlit app under `app/`, run via `streamlit run app/app.py`:
  - `app/data.py` — shared, cached data loading. `load_rules_result()` runs
    the real Day 2 pipeline against `data/dev_set.csv`. `load_investigations()`
    runs the real Day 3 `investigate_all()` pipeline (evidence bundling,
    grounding, computed confidence, the policy gate -- all unmodified) but
    with `call_model_fn=mock_client.call_model` instead of a live API call,
    via the dependency-injection seam added to `investigator.investigate_case`
    /`investigate_all` for exactly this purpose. `USING_MOCK_AI = True` is
    the single flag to flip once the API key issue is resolved.
  - `app/app.py` — Dashboard: real rules-engine metrics (transactions
    processed, spike buckets flagged, clusters found, % resolved without AI,
    dev-set sanity precision/recall/unresolved-rate) plus a clearly-labeled
    MOCK section for AI-investigation metrics (conclusion breakdown, avg.
    computed confidence, hard-rule-override count, unsupported-citations-
    caught count). Every mock number is under an explicit on-page warning
    banner naming the mock module, so nobody mistakes it for real output.
  - `app/pages/1_Investigation.py` — the required single investigation
    screen: cluster → evidence → confidence → recommendation, plus filters
    (by AI conclusion, by whether the case has cluster context), the
    rejected/unsupported-citations panel, the hard-rule-override notice
    when applicable, and a raw-evidence-bundle audit-trail expander.

Added `src/ai_investigator/mock_client.py`: a stand-in for `client.call_model`
with the identical `CaseBundle -> ModelInvestigationOutput` contract, so the
mock investigations are produced by the exact same evidence/grounding/
confidence/policy-gate code the real model will use -- only the model call
itself is replaced. It deterministically classifies each ambiguous case from
its real rule_score/cluster_context (seeded by a hash of the txn_id, so
results are stable across reruns) and, for about 1-in-7 fraud-leaning cases,
deliberately cites one signal that was never in the bundle -- the same shape
a real hallucination would take -- so the UI's "rejected as unsupported"
panel and the grounding mechanism have something real to demonstrate instead
of always sitting empty.

Small refactor to support this cleanly: `client.call_model` and
`investigator.investigate_case`/`investigate_all` now take/pass a `CaseBundle`
object instead of a pre-rendered prompt string (rendering moved inside
`client.call_model` itself), and `investigate_case`/`investigate_all` gained
an optional `call_model_fn` parameter defaulting to the real client. Added a
`--mock` flag to `src/ai_investigator/run.py` for the same reason from the
CLI. All 20 existing tests still pass unmodified after the refactor.

Verified (no browser needed): `streamlit.testing.v1.AppTest` run against
both `app/app.py` and `app/pages/1_Investigation.py` -- no exceptions on
initial load, no exceptions after selecting a transaction, and specifically
checked the cluster-membership rendering path (selected a case with both a
`geography_anomaly_same_device` cluster and an `ip_only_reviewed_not_flagged`
cluster attached, confirming the "checked shared IP and rejected it" story
renders correctly). Also confirmed live via a headless `streamlit run` that
the server actually starts and serves. Found and fixed one deprecation
(`use_container_width` → `width="stretch"`) surfaced by the AppTest run.

Environment note: `anthropic` API key set by the user turned out to be
rejected by the API (401 `authentication_error`) when smoke-tested in Day 3
-- likely a copy/format issue, still unresolved. Rather than block on that,
this session proceeded with Day 4 using the mock model as instructed. Once
a working key is confirmed, flip `USING_MOCK_AI = False` in `app/data.py`
(and optionally re-run `python -m src.ai_investigator.run` without `--mock`)
-- no other code changes needed to go live.

Deviation from plan: none functionally. `streamlit` chosen as the UI
framework (added to `requirements.txt`) -- not specified in FEATURES.md.
Reasoning: this machine has no Node.js/npm installed, Streamlit needs only
the Python stack already in place, and it's a strong fit for a
metrics-dashboard-plus-drill-down tool like this one. It's also an easy
foundation for Day 8's network graph and rule dry-run toggle, and deploys
to Render/HuggingFace Spaces directly for Day 10's live link -- so it
shouldn't need to be replaced later.

Next: Day 5, backend/frontend integration -- once the API key issue is
sorted, wire live AI investigation data into this same UI (swap
`USING_MOCK_AI` to `False`) and confirm the whole pipeline runs end-to-end
against real model output, not just the mock.

---

## Day 5 — Integration (Audit Trail) + Day 6 groundwork (Failure Recovery)
Status: ✅ done (still on `USING_MOCK_AI = True` -- API billing not yet
confirmed working; user is funding it separately)

Since the UI is Streamlit talking directly to `src/` (no separate backend
service), "integration" for Day 5 meant: making the full pipeline -- rules
engine → AI investigation → a genuine persisted audit trail -- flow as one
connected system, not three independently-cached in-memory functions. Built
`src/audit/` for that:
  - `models.py` — `AuditRecord`: one record per transaction, covering both
    layers. Rules-engine-only cases (the 87.3% resolved without AI) carry
    `rules_verdict` / `rule_score` / `fired_rules` / `cluster_ids` and a
    `recommended_action` (`RECOMMEND_REVIEW` for `FRAUD_LIKELY`,
    `RECOMMEND_NO_ACTION` for `CLEAN` -- reusing the exact same action
    vocabulary as the AI layer for consistency). AMBIGUOUS cases that were
    investigated additionally carry the full AI chain: conclusion,
    validated + rejected evidence, confidence, overridden flag, attempt log,
    error.
  - `log.py` — `build_audit_log()` builds the full 1,636-record set from the
    already-computed rules-engine output + investigations dict (nothing
    recomputed, nothing invented); `write_audit_log()` persists it to
    `data/audit_log.jsonl`, one JSON object per line. This snapshot-per-run
    design is called out explicitly as a deliberate simplification for a
    static dev-set batch (`append_audit_log` is provided for a live-stream
    version later, not used yet).
  - `app/pages/2_Audit_Trail.py` — the searchable/filterable/exportable UI:
    filter by date, rules verdict, recommended action, or cluster-ID
    substring; CSV export button; select any txn_id to see its complete raw
    audit record (the "why was this flagged?" chain, satisfying that bullet
    together with the existing Investigation page's per-case drill-down).

Day 6 groundwork -- built now, ahead of schedule, at the user's request,
since it directly extends Day 3's `client.py`:
  - `src/ai_investigator/retry.py` — `call_with_retry()`: wraps any
    `CaseBundle -> ModelInvestigationOutput` callable with exponential
    backoff (capped delay), records an `AttemptLog` (attempt number,
    success/failure, delay before the next try) for every attempt --
    "shown, not hidden" is a data structure, not just a demo script -- and
    supports an `on_attempt` callback so a UI can stream progress live as
    each attempt happens, not just show the final result.
  - `src/ai_investigator/client.py` — hardened: every failure mode (API
    error, rate limit, connection failure, or a response that fails to
    parse into valid structured output for any reason) is now normalized to
    one `AIInvestigationError`, so `retry.py`'s catch clause is the single
    place that has to know about retryable failures.
  - `src/ai_investigator/failure_simulation.py` — `simulate_failure_call_model`:
    a `call_model_fn` that always raises, wired through the exact same
    `AIInvestigationError` path a real failure would take. This is the
    engine behind the "Simulate AI Failure" button, not a separate mocked-up
    code path.
  - `src/ai_investigator/investigator.py` — `investigate_case` now routes
    every model call through `call_with_retry` (default `max_attempts=3`),
    gained `on_attempt` and `sleep_fn` passthrough parameters (the latter
    for fast, sleep-free tests), and `Investigation` gained an `attempts`
    field so the full retry history rides along into the audit trail
    automatically -- a failed-then-recovered (or failed-then-fell-back)
    case shows its whole story in one place.
  - `app/pages/3_Failure_Recovery_Demo.py` — the literal "Simulate AI
    Failure" button: pick a transaction, a max-attempt count, and toggle
    simulated failure on; the page streams each attempt live via
    `st.status()` with real backoff delays (`time.sleep`, not sped up --
    the point is to actually show the wait), then displays the final
    conclusion/confidence/action and, on total failure, the honest
    "routed to human review" outcome rather than a forced guess.

Tests added (all passing, no network calls, no real sleeping in the test
suite -- `sleep_fn`/`call_model_fn` are stubbed):
  - `tests/test_retry.py` (8 tests): succeeds-first-try takes no delay;
    backoff delays double each retry; delay is capped at `max_delay_seconds`;
    `AllAttemptsFailedError` carries the full attempt log; `on_attempt`
    fires for every attempt; a non-`AIInvestigationError` exception is not
    retried (fails fast, as it should for a bug rather than a transient
    fault); `simulate_failure_call_model` always raises and is retried like
    a real failure.
  - `tests/test_audit_log.py` (6 tests): exactly one record per transaction;
    rules-only records carry no AI fields; an AMBIGUOUS record without a
    matching investigation still degrades cleanly; a record with an
    investigation carries the full AI chain; no record's recommended action
    is ever a block/ban; write-then-reload round-trips through real JSONL.
  - Updated `tests/test_ai_investigator.py`'s failure-fallback test to use
    `max_attempts=1` (it's testing the fallback shape, not retry timing) and
    added a 3-attempts-then-succeeds retry integration test.
  - Full suite: 35 passed.

Verified via `streamlit.testing.v1.AppTest`: all four pages (Dashboard,
Investigation, Audit Trail, Failure-Recovery Demo) load with no exceptions;
confirmed the Audit Trail page's txn_id drill-down works; confirmed the
Failure-Recovery Demo's "Run investigation" button actually executes
`investigate_case` end-to-end with `simulate_failure=True`, producing
`INSUFFICIENT_EVIDENCE` / `RECOMMEND_REVIEW` after exhausting 2 real,
backed-off attempts -- and confirmed `data/audit_log.jsonl` is genuinely
written to disk (inspected the file directly, not just the in-memory
DataFrame).

Deviation from plan: none functionally. Two items still open, flagged in
FEATURES.md section 7 rather than silently left out: "missing/incomplete
data → system says so, never guesses" doesn't yet have its own deliberate
demo path (today's work covered the AI-failure moment specifically); and the
false-positive ₹ cost figure on the Dashboard still needs Day 7's evaluation
harness.

Next: flip `USING_MOCK_AI = False` in `app/data.py` once the API key is
confirmed working (smoke-test with `python -m src.ai_investigator.run
data/dev_set.csv --limit 5` first, per the Day 3 note), then Day 7's
evaluation harness against the held-out set.

---

## Day 6 close-out — Missing/Incomplete Data Failure-Recovery Moment
Status: ✅ done

Closed the one item left open from the Day 5/6 session: FEATURES.md
section 7's "missing/incomplete data → system says so, never guesses,"
built as a real companion mechanism to the AI-failure simulation, not just
a second UI panel.

  - `src/rules_engine/completeness.py` — `missing_fields_for_row()` /
    `assess_completeness()`: a transaction is "incomplete" if any of
    `txn_id`/`timestamp`/`customer_id`/`amount`/`status` is missing, or if
    ALL THREE of `device_id`/`ip_address`/`card_bin` are missing (losing
    every identity signal clustering needs). A single missing `card_bin`
    (normal for UPI/wallet) does NOT trip it -- only tested and confirmed.
  - `src/rules_engine/pipeline.py` — runs the gate after scoring and
    overrides the verdict to a new `INSUFFICIENT_DATA` value regardless of
    what score the row happened to get (usually 0, from no rule having
    anything to check -- which is exactly the silent-guess failure mode
    this closes: "no signal found" and "nothing to check" were previously
    indistinguishable). Reported separately in the CLI summary, never
    folded into "resolved."
  - `src/ai_investigator/investigator.py` — `investigate_case` now runs the
    same gate against the raw row BEFORE calling the model at all. An
    incomplete transaction gets `INSUFFICIENT_EVIDENCE` +
    `RECOMMEND_REVIEW` + a `missing_fields` list on `Investigation`, with
    zero API cost spent finding that out.
  - `src/ai_investigator/incomplete_data_simulation.py` —
    `investigate_with_missing_fields()`: the demo mechanism, symmetric to
    Day 6's `failure_simulation.py` -- runs `investigate_case` against a
    throwaway COPY of one transaction's row with chosen fields blanked,
    never touching the real dataset. Refuses to blank `txn_id` itself
    (that's the lookup key) with a clear `ValueError` rather than a
    confusing downstream crash.
  - `app/pages/3_Failure_Recovery_Demo.py` — restructured into two tabs:
    "💥 Simulate AI Failure" (unchanged from Day 5/6) and "📄 Simulate
    Missing/Incomplete Data" (new) -- pick a transaction, pick which fields
    to blank (multiselect, defaults to the three identity fields), run it,
    and see whether the completeness gate tripped and whether the model was
    actually called (tracked and displayed explicitly, so the "zero API
    cost" claim is demonstrated, not just asserted).
  - `src/audit/models.py` / `log.py` — `AuditRecord` gained a
    `missing_fields` field; `INSUFFICIENT_DATA` and `FRAUD_LIKELY` both map
    to `RECOMMEND_REVIEW` (a missing-data row is unassessed, not clean --
    only a rules-confirmed `CLEAN` gets `RECOMMEND_NO_ACTION`).
  - `app/app.py` — Dashboard's "Resolved without AI" metric now explicitly
    excludes `INSUFFICIENT_DATA` from "resolved" (it's a real 3-way split:
    resolved / ambiguous-routed-to-AI / insufficient-data now, not 2-way),
    with a conditional caption that only appears when the count is nonzero.

Found one real bug while wiring the demo UI: `sorted(set(REQUIRED_FIELDS) |
set(IDENTITY_FIELDS) - {"txn_id"})` doesn't do what it looks like -- `-`
binds tighter than `|` in Python, so `txn_id` was never actually excluded
from the blankable-fields multiselect. If a judge picked `txn_id` to blank
during a demo, the row would vanish from lookups mid-flow and crash. Fixed
the expression (parenthesized the union first) and added the `ValueError`
guard in `incomplete_data_simulation.py` as defense in depth against the
same mistake happening again some other way.

Tests added: `tests/test_completeness.py` (7 tests -- gap detection on
synthetic rows, a DataFrame-level check, and one full pipeline run against
a 2-row CSV with one deliberately corrupted row, confirming it comes out
`INSUFFICIENT_DATA` and the clean row doesn't); 5 new tests in
`tests/test_ai_investigator.py` (completeness gate short-circuits before
the model is called; a partial gap like `card_bin` alone does NOT
short-circuit; the simulation helper doesn't mutate the real dataset; it
refuses to blank `txn_id`); `test_no_insufficient_data_on_the_real_dev_set`
added to `tests/test_rules_engine.py` (the gate exists and is tested, but
the real dev set is always complete, so it should never fire there). Full
suite: 47 passed. Verified all four Streamlit pages via
`streamlit.testing.v1.AppTest`, including clicking through both tabs of the
Failure-Recovery Demo page (default fields → gate trips, model not called;
`card_bin`-only → gate doesn't trip, model runs normally).

Deviation from plan: none. FEATURES.md section 7 is now fully checked off.

Next: flip `USING_MOCK_AI = False` in `app/data.py` the moment the API key
is confirmed funded (smoke-test with `python -m src.ai_investigator.run
data/dev_set.csv --limit 5` first), then Day 7's evaluation harness against
the held-out set -- including the false-positive ₹ cost figure the
Dashboard is still missing.

---

## Going Live — First Real Model Calls, and a Disk-Cache Safety Net
Status: ✅ done

The Anthropic API key was funded ($5). First attempt used a truncated/
placeholder key value (27 chars, `sk-ant-` + 20 -- real keys run 100+
chars) that the API correctly rejected with `401 authentication_error`;
the retry-with-backoff logic handled this exactly as designed (3 attempts,
honest fallback, no forced guess) even though it was a real failure, not a
simulated one. Once the user re-set the full key (108 chars,
`sk-ant-api03-...`), a `--limit 5` smoke test against live `claude-opus-5`
succeeded cleanly: 5/5 first-attempt successes, 0 hallucinated citations,
conclusions and reasoning that read like genuine investigator notes (e.g.
correctly landing on `INSUFFICIENT_EVIDENCE` for single-weak-signal cases
with well-reasoned justifications, confidence capped at 0.3 as designed).

Before spending more budget, closed a real gap the user caught: nothing
stopped the Streamlit app itself from silently re-running all 207 ambiguous
cases against the live model on every cold start (`@st.cache_resource` only
survives within one running process, not across restarts). Fixed by adding
a disk-persistence layer and restructuring `app/data.py` so **no code path
in the UI can ever call the real API**:
  - `src/ai_investigator/persistence.py` -- `save_investigations()` /
    `load_investigations()`: a wrapped `{"meta": ..., "investigations": [...]}`
    JSON format (falls back to reading a bare list for older ad-hoc dumps),
    with `meta` recording `generated_at`, `source_csv`, `used_mock`, `count`.
  - `Investigation` gained an `is_mock: bool` field, set explicitly by
    whichever caller knows which model function actually ran (`run.py` for
    `--mock`, `app/data.py`'s fallback fill) -- never inferred.
  - `app/data.py`'s `load_investigations()` now: loads real results from
    `data/dev_set_ai_investigations_sample.json` if present, and fills in
    every ambiguous case that file doesn't cover using **only the mock
    model** -- there is no branch anywhere in this module that can reach
    `ai_investigator.client.call_model`. Added `sample_coverage()` for the
    UI's "N of 207 are real" banner.
  - All three UI pages updated: Dashboard and Investigation page show real
    vs. mock coverage counts; the Investigation page tags each case with a
    🟢 REAL / 🟡 MOCK badge and gained an "only real cases" filter; the
    Audit Trail's `AuditRecord` gained `ai_is_mock` and displays it as a
    column.
  - `src/ai_investigator/run.py` now uses the shared `save_investigations()`
    instead of ad-hoc `json.dump`, so every CLI-produced file has consistent
    provenance metadata.

Ran the approved-scope batch: `python -m src.ai_investigator.run
data/dev_set.csv --limit 40 --out data/dev_set_ai_investigations_sample.json`
against the live model (well under budget; the full 207-case dev-set run
and the held-out set remain completely untouched, per explicit instruction).
Result: 37/40 succeeded on the first attempt (avg confidence 0.30, 79
validated citations, **zero** rejected/hallucinated citations -- the model
stayed grounded across the whole batch); 3/40 hit genuine
`connection error` failures, each retried 3 times with real backoff before
honestly falling back to `INSUFFICIENT_EVIDENCE` + `RECOMMEND_REVIEW` --
the failure-recovery path working on a real failure, not the simulated one,
which is itself a useful demo data point. All 40 conclusions came back
`INSUFFICIENT_EVIDENCE`, which matches expectation: a `--limit 40` slice
taken in chronological order lands entirely within the isolated_anomaly-
and spike_window-only cases early in the dev set, before any of the
cluster-context AMBIGUOUS cases later in the timeline.

Found and fixed one self-inflicted bug while restructuring `app/data.py`:
an edit accidentally deleted the `load_rules_result()` function entirely
(replaced by the new `load_investigations()` without noticing the deletion).
`AppTest` caught it immediately as an ImportError across all three UI pages
that depend on it -- restored, re-verified, no other regressions.

Tests added: `tests/test_persistence.py` (5 tests -- round-trip preserves
every field including `is_mock`, meta records provenance, backward-
compatible bare-list loading, multiple investigations keyed correctly,
parent directories created). Full suite: 52 passed. Re-verified all four
Streamlit pages via `AppTest` after wiring the real sample in, and
confirmed the Dashboard's real/mock split banner shows accurate counts
(40 real / 167 mock) with the 3 real overrides reflected in "Hard-rule
overrides."

Deviation from plan: none against the (revised, budget-conscious) plan.
The original plan to flip `USING_MOCK_AI` as a simple boolean was replaced
mid-session with the disk-cache design above, at the user's explicit
request, once the "UI silently re-spends on every restart" risk was
identified -- a strictly safer design, kept.

Next: Day 7's evaluation harness against the held-out set. The full
207-case dev-set run and the held-out set are both still completely
untouched -- neither happens without a separate, explicit decision to
spend that budget.

---

## Section 4 Close-out — Human-in-the-loop / Bounded Action
Status: ✅ done

A recap of FEATURES.md sections 4-6 (requested before moving to Day 7)
surfaced that section 4 was substantively half-true but not honestly
checkable: no auto-block was genuinely guaranteed (tested), but there was
no high-impact escalation rule and no actual mechanism for a human to
record a final decision -- the audit trail logged the system's
*recommendation*, never a reviewer's *decision*. Closed both gaps:

  - `src/audit/policy_gate.py` -- the explicit policy gate the section asks
    for by name. `gate(recommended_action, amount) -> "ALLOW" | "REVIEW"`:
    a structurally-incapable-of-BLOCK pure function. Two rules, both
    enforced here rather than upstream: (1) anything other than a
    confidently-clean recommendation (`RECOMMEND_REVIEW` or the
    low-confidence `RECOMMEND_MONITOR`) always gates to REVIEW; (2) amount
    ≥ `HIGH_IMPACT_AMOUNT_THRESHOLD` (₹7,500, chosen as the dev set's
    ~99th-percentile transaction amount -- checked directly against
    `data/dev_set.csv`, not guessed) always gates to REVIEW regardless of
    confidence.
  - `src/audit/human_decisions.py` -- `record_human_decision()` /
    `append_human_decision()` / `load_human_decisions()` /
    `latest_decision_by_txn_id()`: the actual decision-capture mechanism.
    BLOCK only ever originates here, never from `gate()`. Decisions are
    appended to `data/human_decisions.jsonl` as a genuine event log (never
    overwritten by a pipeline re-run, unlike the audit trail's per-run
    snapshot), attributed to a named reviewer, with optional notes and a
    timestamp; the latest decision per txn_id wins if a reviewer revisits a
    case.
  - `AuditRecord` gained `gate_decision`, `human_decision`, `human_reviewer`,
    `human_notes`, `human_decided_at`; `build_audit_log()` now computes the
    gate decision for every record (both rules-engine-only and AI-
    investigated) and merges in any recorded human decision.
  - Audit Trail page: `gate_decision` and `human_decision` columns added to
    the table; a "Record a human decision" form under the per-record detail
    view lets a reviewer pick ALLOW/REVIEW/BLOCK, enter their name and
    optional notes, and submit -- appends to the event log and clears the
    cached audit trail so the table reflects it immediately.

Tests added: `tests/test_policy_gate.py` (13 tests, including a
parametrized sweep over every `(recommended_action, amount)` combination
confirming `gate()` can never return BLOCK under any input) and 4 new
tests in `tests/test_audit_log.py` (gate decision present and never BLOCK
on every record; a confidently-clean low-amount case gates to ALLOW; a
high-impact amount overrides a confident-clean verdict to REVIEW; a
recorded human decision merges into the matching record without touching
the automated gate's own output). Full suite: 83 passed. Verified the
Audit Trail page's new form end-to-end via `streamlit.testing.v1.AppTest`
(selected a txn_id, filled Decision/Reviewer/Notes, submitted, confirmed no
exceptions and that `data/human_decisions.jsonl` received the record) --
then deleted that test artifact so it doesn't sit in the real data folder
looking like a genuine review.

Deviation from plan: none. This closes every remaining item in FEATURES.md
sections 1-5 and 7; only section 6 (Evaluation Harness) and the later-day
items (network graph, dry-run toggle, live deploy link, pitch assets) remain.

Next: Day 7's evaluation harness against the held-out set -- the full
207-case dev-set run and the held-out set remain untouched.

---

## Day 7 — Evaluation Harness (built + tested; held-out run pending)
Status: ✅ harness done and verified; ⏳ held-out run awaiting explicit go-ahead

Built `src/evaluation/` per FEATURES.md section 6, and tested it thoroughly
against `data/dev_set.csv` before touching `data/held_out_set.csv` at all,
per explicit instruction -- the held-out set remains completely untouched.

  - `combine.py` -- `build_predictions()`: reads the rules-engine verdict
    and (for AMBIGUOUS cases) the AI investigation conclusion for every
    transaction and combines them into one final `FRAUD` / `CLEAN` /
    `UNRESOLVED` prediction -- a read of what both layers already decided
    (mirrors `src/audit/log.py`'s own combination), not a new decision rule.
    Also infers a best-effort `root_cause` for predicted-fraud cases from
    whichever fired rule (or, for AI cases, cited signal) contributed the
    most points, mapped to the Day 1 generator's own fraud_type vocabulary
    (`device_ip_ring`, `slow_burn_ring`, `card_testing`, `geography_anomaly`,
    `ambiguous_signal`) for a direct string-match comparison against ground
    truth.
  - `metrics.py` -- `confusion_matrix()` (computed ONLY over resolved
    FRAUD/CLEAN predictions -- UNRESOLVED rows are excluded on principle: a
    system that honestly declines to guess must not be scored as a wrong
    guess), `unresolved_rate()` (over ALL transactions, reported
    prominently), `root_cause_accuracy()` (with an explicit NaN/n=0 for an
    empty comparable set, never a misleading 0.0), `measure_rules_engine_
    throughput()` (wall-clock records/sec for the deterministic layer only
    -- the AI layer's per-call API latency isn't a meaningful throughput
    claim and is reported separately), and `sweep_thresholds()` (re-derives
    the rules-engine-only verdict at any candidate
    `HIGH_CONFIDENCE_THRESHOLD` straight from the already-computed
    `rule_score` column -- no re-run of clustering needed -- with an
    explicit scope note that it does not re-simulate AI output for
    newly-ambiguous cases at a different threshold, since that's real model
    output not available without spending more budget).
  - `cost.py` -- the ₹ false-positive cost methodology, stated as named
    constants rather than a buried formula: `cost_per_fp = (review_minutes
    / 60) × analyst_hourly_cost`. Documented as a deliberate, conservative
    lower bound (excludes customer-friction/churn cost, which would need an
    ungrounded churn-rate assumption). Both inputs are adjustable, not
    hardcoded into the report.
  - `run_eval.py` -- CLI (`python -m src.evaluation.run_eval <csv> --investigations
    <file> [--mock-fill] [--out <report.json>]`). Like the AI investigator's
    own CLI, this **never calls the live model itself** -- it only reads a
    pre-computed `--investigations` file (or fills gaps with the free mock
    model via `--mock-fill`); producing a real investigations file is a
    separate, deliberate step.
  - `app/pages/4_Evaluation.py` -- confusion matrix, unresolved rate,
    root-cause accuracy, a live cost-assumption slider pair, and a live
    `HIGH_CONFIDENCE_THRESHOLD` slider with a precision/recall/FPR line
    chart and full sweep table, plus throughput. Runs against the same
    dev-set data as the Dashboard, with an explicit on-page warning that
    this is a harness demonstration, not the official held-out evaluation.

Tests: `tests/test_evaluation.py` (25 tests) -- every `combine_prediction`
branch, root-cause inference (highest-point-rule wins; card_testing
variants map to one label; falls back to AI-cited signals; None when
nothing to point to), `build_predictions` end-to-end on a 7-row synthetic
fixture covering TP/FP/TN/FN/unresolved-by-data/unresolved-by-AI/no-
investigation cases, confusion-matrix exclusion of UNRESOLVED rows and its
derived rates, unresolved rate computed over all rows (not just resolved),
root-cause accuracy counting and its empty-set NaN case, the cost
formula and its parameter overrides, the threshold sweep's shape and
monotonicity and its FP-cost consistency with `cost.py`, and a real
`measure_rules_engine_throughput()` run against the actual 1,636-row
`data/dev_set.csv`. Full suite: 108 passed.

Ran the CLI end-to-end against `data/dev_set.csv` (safe: reuses the
already-paid-for 40-case real sample, `--mock-fill` for the other 167 --
zero new spend) to `data/dev_set_eval_report_TESTONLY.json`. Result was a
strong internal-consistency check: at the actual operating threshold (45),
the rules-engine-only sweep shows **precision=1.000, recall=1.000** --
exactly matching Day 2's original finding -- while the combined (mock-
filled) precision was 0.847, which is expected and correct: the mock model
is a crude deterministic stand-in, not a real classifier, so it gets some
of the 167 mock-filled ambiguous cases wrong against ground truth. This
confirms the harness math is right; it does not reflect on the real AI
layer's accuracy, which is unknown outside the small 5+40 real-sample runs
until held-out investigation happens.

Verified `app/pages/4_Evaluation.py` via `streamlit.testing.v1.AppTest`:
loads with no exceptions, headline metrics match the CLI's output exactly,
and both the threshold slider and cost sliders update all dependent numbers
live with no exceptions (moving the threshold from 45 to 30 correctly
dropped precision to 0.972 and raised FP cost to ₹208.33, matching the
CLI's own sweep table for that row). Found and fixed one bug during this
verification: the page's `sys.path` insert used `.parent` (correct for
`app/app.py`, one directory up from the script) instead of `.parents[1]`
(needed for a script inside `app/pages/`, two directories up) --
`AppTest` caught the resulting `ImportError` immediately, before it reached
the user.

Deviation from plan: none. Precision/recall/FPR/cost/root-cause-accuracy/
throughput/unresolved-rate are all built, tested, and demonstrated working
end-to-end -- against dev-set data only, exactly as instructed. The held-out
run (`data/held_out_set.csv`, needed to produce the actual numbers FEATURES.md
section 6 asks for) has not happened and awaits an explicit go-ahead: it
requires investigating held-out set's AMBIGUOUS cases with the real AI
layer, which costs real budget, same as the earlier dev-set sample did.

Next: get explicit sign-off on running the held-out set (deterministic
pipeline is free; the AI investigation portion is the paid part -- likely
similar cost to the 40-case dev-set sample, scaled to however many
AMBIGUOUS cases the held-out set produces), then re-run
`src/evaluation/run_eval.py` against it for the real section 6 numbers.

---

## Day 7 close-out — Held-out run, staged and stopped by design
Status: ✅ done -- final, official section 6 numbers produced

Before spending anything against `data/held_out_set.csv`, added real usage
instrumentation to `src/ai_investigator/client.py` (`get_usage_totals()` /
`reset_usage_totals()`) -- prior cost figures had been guesses; this project
runs on a fixed, small budget, and a guess isn't good enough to make a
spend decision on. Every successful call's real `input_tokens`/
`output_tokens` are accumulated and priced at `config.MODEL`'s published
rate (a small table in `client.py`; an unlisted model reports cost as
`None`, never a guessed number). 7 tests in `tests/test_usage_tracking.py`
cover accumulation, reset, per-model pricing, an unlisted-model model
returning `None`, and that a failed call adds zero usage.

Ran the held-out set in two staged, budget-gated batches, stopping for
explicit sign-off between each, exactly as instructed:

1. **First 40 (chronological order).** All 40 succeeded; real cost
   **$0.9405** (71,179 input + 23,386 output tokens -- $0.0235/call).
   All 40 landed on `INSUFFICIENT_EVIDENCE` (this slice happened to be
   entirely isolated-signal/spike-only cases, same pattern as the dev-set
   sample).
2. Before the second batch, extended `investigator.investigate_all()` with
   an optional explicit `txn_ids` parameter (backward compatible -- falls
   back to "every AMBIGUOUS case" when omitted), and `src/ai_investigator/run.py`
   with `--exclude-existing <file>` (skip txn_ids already investigated, merge
   their results back into `--out` instead of overwriting them) and
   `--prioritize-clustered` (investigate cluster-context cases -- device/IP
   rings, geography anomalies, BIN bursts -- before isolated-signal-only
   ones). Free dry-run first: of the 170 remaining held-out ambiguous cases,
   only **17** actually have cluster context (10 `geography_anomaly_same_device`,
   12 `ip_only_reviewed_not_flagged` -- the *strong* cluster types like
   device/IP rings already resolve to `FRAUD_LIKELY` outright, so only the
   *weak/borderline* ones ever show up still-`AMBIGUOUS`). Reported this
   before running so the actual sample composition was known up front, not
   discovered after spending.
3. **Second batch, 50 more (all 17 cluster-context cases + 33 isolated,
   prioritized).** All 50 succeeded; real cost **$1.4134** (98,767 input +
   36,784 output tokens -- $0.0283/call, higher than batch 1 as predicted,
   since cluster-context evidence bundles are larger). All 50 *also* came
   back `INSUFFICIENT_EVIDENCE` -- checked why, rather than assuming it was
   fine: of these 90 real-investigated cases, only **2** are actually fraud
   in ground truth, and both are `ambiguous_signal` rows -- Day 1's
   deliberately-unresolvable, genuinely-50/50-by-construction cases (see
   Day 1's PROGRESS.md entry). An honest investigator declining to guess on
   a case engineered to be indistinguishable from legitimate activity is the
   *designed-correct* behavior, not a miss -- confirmed this wasn't the AI
   systematically failing to catch real fraud in its covered sample.
4. Merged file: `data/held_out_set_ai_investigations_sample.json`, 90 total
   (40 + 50), each tagged with real usage-derived provenance.

**Total real spend across both batches: $2.3539** (measured, not
estimated). Combined with the ~$1.93 estimated for the earlier dev-set
work, against a confirmed $3.08 balance checked mid-session, further live
runs were explicitly ruled out -- stopped at 90/210 (42.9%) by deliberate
decision, not because the budget ran out.

### Final section 6 report

Built the honesty requirement directly into the harness rather than
trusting a human to remember it: `metrics.investigation_coverage()`
computes `(n_investigated, total_ambiguous, coverage_rate)` from *real*
(non-mock) investigations only, and `run_eval.py` prints an unmissable
banner -- "READ THIS BEFORE THE NUMBERS BELOW" -- ahead of every other
section, repeats the caveat next to unresolved rate and root-cause
accuracy specifically (the two metrics most affected by partial coverage),
and includes both the structured `ai_investigation_coverage` dict and a
plain-English `coverage_statement` string in the JSON report. 3 new tests
in `tests/test_evaluation.py` cover partial/full/zero-ambiguous coverage
math.

Ran `python -m src.evaluation.run_eval data/held_out_set.csv
--investigations data/held_out_set_ai_investigations_sample.json --out
data/held_out_set_eval_report.json` -- deliberately WITHOUT `--mock-fill`,
so the 120 uninvestigated cases fall through to `UNRESOLVED` via
`combine.combine_prediction`'s existing "no investigation available"
branch, exactly as instructed (not mock-filled, not excluded). Results:

  - **Coverage: 90/210 (42.9%)** ambiguous cases live-investigated --
    stated first, in every section that depends on it.
  - **Precision 0.994, Recall 1.000** (TP=170, FP=1, TN=1255, FN=0,
    n_resolved=1426). Worth being precise about: since all 90 real AI
    investigations returned `INSUFFICIENT_EVIDENCE` (see above), every one
    of these 170 TPs and the 1 FP comes from the **deterministic layer
    alone** -- these numbers are close to, and independently corroborated
    by, the free rules-engine-only check run before any spend (170 TP/1 FP
    there too). The AI layer's contribution in this partial sample was
    correctly declining to resolve genuinely thin/ambiguous cases, not
    adding net-new correct fraud catches -- an honest, expected outcome
    given only 2 of the 90 sampled cases were actually fraud, both
    by-design unresolvable ones.
  - **False-positive rate 0.001**; **cost ₹41.67** (1 FP × 5min × ₹500/hr).
  - **Unresolved rate 12.8%** (210/1,636) -- of which 120 are the
    budget-constrained gap, stated explicitly, not folded in silently.
  - **Root-cause accuracy 170/170 (100%)** on the real-investigated
    subset -- again, effectively the deterministic layer's own accuracy,
    since the AI-investigated cases contributed no FRAUD conclusions here.
  - **Throughput: 773.8 records/sec**, deterministic layer, measured
    against the real 1,636-row held-out set (not the dev set).
  - **Threshold sweep**: at the actual operating threshold (45),
    precision=0.994/recall=1.000, closely tracking the dev-set sweep's
    shape -- another sign the deterministic layer generalizes.

Deviation from plan: none. This is the deliberately partial, explicitly
labeled official Day 7 result -- not a placeholder, not rounded up. If a
full 210-case held-out run is ever funded, the exact same command
re-produces a complete report with zero code changes.

Also added the held-out result to `app/pages/4_Evaluation.py` itself, not
just the JSON file -- a `st.radio` toggle between "Held-out — official Day
7 result" (default) and "Dev-set — harness demo", backed by two new cached
loaders in `app/data.py` (`load_held_out_rules_result`,
`load_held_out_investigations` -- the latter loads ONLY the real 90, no
mock fill, ever). Verified via `AppTest`: headline numbers in both views
match the CLI report exactly, and switching between views works with no
exceptions.

Next: FEATURES.md section 8 remainder -- network graph, rule dry-run
toggle, live deployment link. No further AI API spend needed for any of it.

---

## Section 8 close-out — Dry-Run Toggle, Dashboard Cost, Network Graph
Status: ✅ done except live deployment (needs the user's own accounts)

  - **Rule dry-run toggle** (`app/pages/5_Rule_Dry_Run.py`). Parameterized
    `scoring.score_transactions()` and `pipeline.run_pipeline()` with
    optional `rule_points` / `high_confidence_threshold` / `clean_threshold`
    overrides (default to `config.py`'s values -- fully backward
    compatible, verified: a call with no overrides produces byte-identical
    verdicts/scores to the un-parameterized path). The page: one checkbox
    per named rule + a threshold slider, re-running the pipeline live
    (clustering/spike detection are untouched by these overrides, so this
    only changes the scoring step). Shows a baseline-vs-dry-run verdict
    count table, a list of every transaction whose verdict changed, and a
    side-by-side before/after inspector for any one of them. Verified live:
    disabling `device_ip_ring` changed exactly 90 dev-set verdicts from
    `FRAUD_LIKELY` to `AMBIGUOUS` (score dropped 60 → 15, the residual
    `isolated_anomaly` points). 6 new tests in `tests/test_rule_dry_run.py`
    (default-call equivalence, disabling a rule strictly shrinks the
    FRAUD_LIKELY set, removing every rule makes everything CLEAN, raising/
    lowering the threshold can only move counts in the expected direction,
    clustering output is untouched by score overrides).
  - **Dashboard false-positive cost** (`app/app.py`) -- the one open item
    from Day 4's skeleton, now trivial since Day 7 built the methodology:
    added a 4th metric next to the existing dev-set sanity precision/
    recall/unresolved-rate row, reusing `src/evaluation/cost.py` directly
    (no duplicated formula), plus a pointer to the Evaluation page for the
    official held-out numbers and the live cost-assumption sliders.
  - **Interactive network graph** (`app/pages/6_Network_Graph.py`).
    `src/network_graph.py` builds nodes (device/IP/card-BIN/merchant) and
    edges (a shared signal already found by `src/rules_engine/clustering.py`
    -- nothing new inferred) from the rules engine's own cluster tables:
    device+IP clusters, BIN-burst clusters (BIN → each distinct device),
    geography anomalies (device ↔ device via the shared customer),
    device-only slow-burn clusters, and IP-only reviewed-not-flagged
    groups (kept as their own gray, lower-opacity edge type -- the "checked
    a shared network and did NOT call it a ring" story, visible rather than
    hidden). On the real dev set: 108 nodes, 87 edges. Rendered with
    `networkx` (spring layout) + `plotly` (interactive zoom/pan/hover,
    `st.plotly_chart`) -- both newly added to `requirements.txt`, no system
    Graphviz binary needed. An edge-type multiselect lets a viewer toggle
    whole categories (e.g. hide `ip_only_reviewed_not_flagged` to focus on
    actual abuse-ring signals). 7 new tests in `tests/test_network_graph.py`
    (non-empty graph on real data, node types match the documented four,
    every edge endpoint is a known node, no duplicate node ids, plus
    per-cluster-type edge-shape checks on synthetic fixtures).

Full suite after all of section 8: **134 tests passed.** All six Streamlit
pages (Dashboard, Investigation, Audit Trail, Failure-Recovery Demo,
Evaluation, Rule Dry-Run, Network Graph) re-verified via
`streamlit.testing.v1.AppTest`.

**Live deployment link -- not done, and not something I can do alone.**
Checked: this project has no git repository yet (`git status` →
`fatal: not a git repository`), and there's no `gh` CLI / GitHub
authentication available in this environment. Render, HuggingFace Spaces,
Streamlit Community Cloud, and Vercel all require deploying from a pushed
git remote on an account that belongs to the user, not me -- I can prepare
everything code-side (git init, `.gitignore`, platform config files, a
deploy README) but the actual "create the remote, connect the platform,
click deploy" steps need the user's own accounts. Asking how they want to
proceed before doing the preparatory git work, since `git init` in a
directory that isn't already a repo is a one-way structural change worth
flagging first.

Next: get the user's direction on deployment platform/repo host, then
Section 9 (pitch/narrative assets) -- architecture diagram, the "why AI"
answer, headline numbers, video script, README.

