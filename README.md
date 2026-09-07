# Fraud-Spike / Abuse-Ring Investigator

**Razorpay AI Buildathon 2026 · Track 2 (AI Risk Manager)**

A defense-only fraud investigation tool designed to answer a question that transaction-level fraud scoring often misses:

> Why did fraud activity suddenly spike, and is there evidence of a coordinated abuse ring behind it?

The system uses a deterministic rules engine to resolve the obvious majority of transactions without AI, eliminating hallucination risk and unnecessary API cost. A grounded AI investigation layer handles only the genuinely ambiguous remainder, with a hard `insufficient evidence` path when the available evidence is not strong enough.

Nothing in the system auto-blocks or auto-bans. Every consequential decision routes to a human reviewer.

See `FEATURES.md` for the full feature list and `PROGRESS.md` for the day-by-day build log.

## Live Demo

https://fraud-ring-investigator-razorpay.streamlit.app/

## What the System Does

```text
Transactions
     |
     v
Deterministic Rules Engine
     |
     |-- Clear cases --------------------> Resolve
     |
     v
Ambiguous cases only
     |
     v
Grounded AI Investigation
     |
     |-- Sufficient evidence -----------> Recommendation
     |
     |-- Insufficient evidence ----------> Human Review
     |
     v
Policy Gate
     |
     |-- ALLOW
     |-- REVIEW
     |
     v
Human Reviewer
     |
     v
Full Audit Trail
```

The deterministic layer handles:

* Fraud-spike detection
* Device clustering
* IP clustering
* Card BIN clustering
* Geography anomalies
* Timing patterns
* Cross-transaction relationships
* Rule-based scoring

The AI layer is used only for ambiguous cases that require investigation across partial or competing evidence.

## Key Results

### Development Dataset

| Metric                            | Result |
| --------------------------------- | -----: |
| Transactions processed            |  1,636 |
| Spikes flagged                    |     43 |
| Abuse-ring clusters               |     36 |
| Resolved without AI               |  87.3% |
| Deterministic precision           |   100% |
| Deterministic recall              |   100% |
| Deterministic false-positive cost |     ₹0 |

### Official Held-Out Evaluation

| Metric                 | Result |
| ---------------------- | -----: |
| Precision              |  0.994 |
| Recall                 |  1.000 |
| False-positive rate    |  0.001 |
| Ambiguous cases        |    210 |
| Real AI investigations |     90 |
| Unresolved cases       |    120 |

The held-out evaluation was conducted under a fixed $5 AI investigation budget. Only 90 of the 210 ambiguous cases were investigated by the real AI model.

The remaining 120 cases are explicitly counted as unresolved. They were not mock-filled, silently excluded, or treated as successful investigations.

## Why AI Is Not Used Everywhere

The deterministic layer handles problems that can be solved directly with arithmetic and explicit rules.

For example:

```text
Rolling baseline
      +
Transaction velocity
      +
Shared device
      +
Shared IP
      +
Shared BIN
      +
Geographic movement
      +
Timing relationships
      =
Deterministic investigation signal
```

There is no reason to use an LLM for this type of computation.

Keeping these decisions deterministic provides:

* Zero hallucination risk
* Reproducible results
* Lower cost
* Easier debugging
* Auditable reasoning
* Predictable behavior

AI is reserved for cases where the evidence is genuinely ambiguous and requires investigation rather than simple rule evaluation.

## AI Investigation Layer

The AI investigator receives structured evidence about an ambiguous case and produces an evidence-grounded investigation.

The model does not control the final confidence or policy decision.

Confidence is computed downstream from validated evidence.

The AI can:

* Synthesize provided evidence
* Compare competing explanations
* Identify supporting signals
* Explain relationships between transactions
* Recommend `ALLOW` or `REVIEW`
* Return `insufficient evidence`

The AI cannot:

* Invent evidence
* Set its own confidence
* Directly block a transaction
* Override the policy gate
* Bypass human review
* Convert incomplete evidence into a confident conclusion

## Hard Insufficient-Evidence Path

Uncertainty is treated as a valid system outcome.

When required evidence is missing or insufficient, the system does not ask the model to guess.

```text
Incomplete / insufficient evidence
              |
              v
       Do not fabricate
              |
              v
      Insufficient Evidence
              |
              v
         Human Review
```

This also prevents unnecessary API calls when required input data is incomplete.

## Human-in-the-Loop Policy Gate

The automated policy gate is structurally limited to:

```text
ALLOW
REVIEW
```

It cannot return:

```text
BLOCK
```

`BLOCK` exists only as a human-recorded decision and is logged separately from the automated recommendation.

This behavior is enforced by tests across the possible policy inputs rather than relying on convention.

The design principle is:

> AI investigates. Humans decide.

## Cross-Transaction Abuse-Ring Detection

The system does not evaluate transactions exclusively in isolation.

It searches for relationships across transactions using signals such as:

* Device ID
* IP address
* Card BIN
* Geography
* Timing
* Transaction velocity
* Shared infrastructure

A simplified example:

```text
Transaction A ----\
Transaction B -----+---- Shared Device
Transaction C ----/
       |
       +---- Shared IP
       |
       +---- Related timing
       |
       +---- Related payment infrastructure
       |
       v
Potential coordinated abuse ring
```

A shared signal alone is not automatically treated as fraud.

The clustering logic combines signals and context to distinguish suspicious coordination from legitimate infrastructure sharing.

## Application Pages

### Dashboard

Provides a high-level view of the investigation pipeline:

* 1,636 transactions processed
* 43 spikes flagged
* 36 abuse-ring clusters identified
* 87.3% resolved without AI
* Deterministic precision and recall
* AI investigation coverage

The dashboard also clearly identifies which investigation results are real AI results versus deterministic/mock results.

### Investigation

Drills into any of the 207 ambiguous cases.

Each case provides:

* Transaction details
* Cluster information
* Supporting evidence
* Confidence
* Recommendation
* Investigation reasoning
* Real versus mock result status

### Audit Trail

Every transaction is logged before any downstream action.

The audit record captures:

* What happened
* Why it was flagged
* Supporting evidence
* Confidence
* Recommendation
* Cluster information
* Final human decision where applicable

The audit trail contains 1,636 records and can be filtered by date, verdict, action, or cluster ID.

### Failure-Recovery Demo

Demonstrates two deliberate failure scenarios.

#### AI Failure

The system can force an AI failure and demonstrate exponential backoff:

```text
1 second
    |
2 seconds
    |
4 seconds
    |
8 seconds
    |
Human Review
```

The system does not silently convert an AI failure into a successful investigation.

#### Missing / Incomplete Data

Required fields can be removed from an investigation.

The system detects incomplete input and avoids calling the model when the evidence is insufficient.

```text
Missing required data
        |
        v
Do not call AI
        |
        v
Avoid unnecessary API cost
        |
        v
Human Review
```

### Evaluation

The Evaluation page exposes the held-out evaluation methodology and results.

It includes:

* Confusion matrix
* Precision
* Recall
* False-positive rate
* False-positive cost
* Root-cause accuracy
* Throughput
* Unresolved rate
* AI coverage

A live threshold slider also shows how precision, recall, and investigation cost change together.

### Rule Dry-Run

Individual detection rules can be enabled or disabled and the pipeline can be re-run against the dataset.

This makes the impact of individual rules directly observable.

For example:

```text
Spike Detection       ON
Device Clustering     ON
IP Clustering         ON
BIN Clustering        ON
Geography Detection   OFF
Timing Detection      ON
```

The system then re-runs the pipeline so the effect of the rule can be measured rather than simply asserted.

### Network Graph

Visualizes the abuse-ring clusters produced by the rules engine.

Development dataset:

* 108 nodes
* 87 edges

The graph distinguishes suspicious relationships from reviewed legitimate shared-IP relationships.

This demonstrates that the system does not simply apply:

```text
Same IP = Fraud
```

Instead, shared infrastructure is evaluated alongside other evidence.

### Live Attack Simulation

Injects labeled attack patterns into a live run and executes the same detection pipeline used to generate the test data.

Examples include:

* Device/IP abuse rings
* Card-testing bursts

The simulation allows the detection behavior to be observed in real time.

## Failure-Recovery Findings

The project was developed with deliberate investigation of failure cases and implementation bugs.

### Rotating-IP Abuse Rings

Attackers initially bypassed the clustering logic by keeping the same device while changing IP addresses for every transaction.

The original device+IP clustering pass detected 0 of 3 embedded rings.

The system was fixed by adding a dedicated device-only clustering pass.

### Geography Scoring Key Mismatch

A silent scoring mismatch between:

```text
geo_anomaly
```

and:

```text
geography_anomaly
```

caused geography-anomaly detection scores to be zeroed out.

The issue was identified by comparing expected versus detected counts.

### Shared-Network False Positives

A legitimate customer using a shared office network initially appeared similar to impossible-travel fraud.

This resulted in 27 false positives.

The fix required geographic movement to be accompanied by a device change, providing a stronger account-takeover fingerprint than shared network infrastructure alone.

### Real API Failures

Two genuine paid-API failures occurred during development:

1. An invalid or truncated API key
2. A newer key type requiring a different request format

Both failures correctly triggered the retry-and-escalate path.

## Architecture

```text
src/
├── rules_engine/
│   ├── rolling baseline
│   ├── spike detection
│   ├── device clustering
│   ├── IP clustering
│   ├── BIN clustering
│   ├── geography analysis
│   ├── timing analysis
│   └── deterministic scoring
│
├── ai_investigator/
│   ├── evidence-grounded investigation
│   ├── structured output
│   ├── insufficient-evidence handling
│   └── retry with exponential backoff
│
├── audit/
│   ├── audit trail
│   └── ALLOW / REVIEW policy gate
│
├── evaluation/
│   ├── confusion matrix
│   ├── precision / recall
│   ├── false-positive cost
│   ├── root-cause accuracy
│   ├── throughput
│   └── unresolved-rate analysis
│
├── network_graph.py
│
└── ...
```

The Streamlit application is located in:

```text
app/
└── app.py
```

## Quickstart

```bash
git clone https://github.com/pipaniaastha/fraud-ring-investigator.git
cd fraud-ring-investigator

pip install -r requirements.txt

streamlit run app/app.py
```

The application opens a multi-page dashboard containing:

* Dashboard
* Investigation
* Audit Trail
* Failure-Recovery Demo
* Evaluation
* Rule Dry-Run
* Network Graph
* Live Attack Simulation

All pages run against the bundled:

```text
data/dev_set.csv
data/held_out_set.csv
```

No API key is required to run the deployed application.

The deployed application never calls the live model. It reads pre-computed AI investigation results checked into `data/*.json` and falls back to a deterministic mock model for cases not covered by those results.

See `app/data.py` for the implementation details.

## Running the Tests

```bash
pytest tests/ -q
```

The test suite includes guardrail tests for the policy gate and critical system behavior.

In particular, the policy gate is tested to ensure that the automated layer cannot return `BLOCK`.

## Regenerating AI Investigations

Optional. This uses a real API and may incur API costs.

```bash
export ANTHROPIC_API_KEY=sk-ant-...
python -m src.ai_investigator.run data/dev_set.csv --limit 5
```

Start with the smoke test above before running larger batches.

See `src/ai_investigator/run.py` for the complete set of options:

```text
--exclude-existing
--prioritize-clustered
--mock
--out
```

## Deployment

The application is deployed using Streamlit Community Cloud.

To deploy:

1. Push the repository to GitHub.
2. Create a new application on Streamlit Community Cloud.
3. Select the repository.
4. Select branch `main`.
5. Set the main file path to `app/app.py`.
6. Deploy.

No secrets are required for the deployed demo because the application uses pre-computed investigation results rather than making live model calls.

## Repository Structure

```text
fraud-ring-investigator/
│
├── app/
│   └── app.py
│
├── data/
│   ├── dev_set.csv
│   ├── held_out_set.csv
│   ├── *.json
│   └── held_out_set_eval_report.json
│
├── docs/
│   ├── guardrails_deterministic_layer.md
│   └── guardrails_ai_investigation_layer.md
│
├── src/
│   ├── rules_engine/
│   ├── ai_investigator/
│   ├── audit/
│   ├── evaluation/
│   └── network_graph.py
│
├── tests/
│
├── FEATURES.md
├── PROGRESS.md
├── requirements.txt
└── README.md
```

## Documentation

`FEATURES.md` contains the complete feature list.

`PROGRESS.md` contains the day-by-day development log, including bugs, failures, experiments, and fixes.

`docs/guardrails_deterministic_layer.md` documents the deterministic detection layer and explains why AI is intentionally excluded from it.

`docs/guardrails_ai_investigation_layer.md` documents the AI investigation layer, evidence grounding, uncertainty handling, and policy constraints.

## Evaluation Methodology Note

The official held-out evaluation was performed under a fixed AI investigation budget.

`data/held_out_set.csv` contains 210 ambiguous cases.

Of these, 90 were investigated by the real AI model.

The remaining 120 were not investigated because of the fixed budget.

They are reported as unresolved.

They were not:

* Mock-filled
* Silently excluded
* Converted into successful predictions
* Used to artificially improve the reported metrics

The full coverage statement is available on the Evaluation page under:

```text
Held-out — official Day 7 result
```

and in:

```text
data/held_out_set_eval_report.json
```

## Design Principle

The system is built around a simple principle:

> Automate what can be proven. Investigate what requires judgment. Escalate what cannot be established.

The deterministic engine provides scalable, auditable detection.

The AI layer provides investigation only where deterministic rules are insufficient.

The uncertainty path prevents the model from being forced into a false conclusion.

The policy gate prevents automated blocking.

The human reviewer retains control over consequential decisions.

The audit trail records the reasoning and decision path.

## Project Summary

Fraud-Spike / Abuse-Ring Investigator is a defense-only fraud investigation system for identifying coordinated transaction abuse.

It combines:

* Deterministic anomaly detection
* Cross-transaction clustering
* Abuse-ring discovery
* Evidence-grounded AI investigation
* Hard insufficient-evidence handling
* Failure recovery
* Cost-aware AI usage
* Human-in-the-loop decision making
* Full auditability

The core architectural constraint is intentional:

```text
Rules resolve the obvious cases.
AI investigates the ambiguous cases.
Insufficient evidence remains unresolved.
Humans make consequential decisions.
```

This keeps AI useful without allowing it to become an unaccountable enforcement mechanism.
