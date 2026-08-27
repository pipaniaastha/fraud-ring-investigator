# Fraud-Spike / Abuse-Ring Investigator

Razorpay AI Buildathon 2026 · Track 2 (AI Risk Manager)

A defense-only fraud investigation tool: a deterministic rules engine
resolves the obvious majority of transactions with zero hallucination risk,
and a grounded AI investigation layer — with a hard "insufficient evidence"
path — handles only the genuinely ambiguous remainder. Nothing here
auto-blocks or auto-bans; every consequential decision routes to a human.
See `FEATURES.md` for the full feature list and `PROGRESS.md` for the
day-by-day build log.

## Quickstart

```bash
pip install -r requirements.txt
streamlit run app/app.py
```

Opens a multi-page dashboard: Dashboard, Investigation, Audit Trail,
Failure-Recovery Demo, Evaluation, Rule Dry-Run, and Network Graph. All of
it runs against the bundled `data/dev_set.csv` and `data/held_out_set.csv`
with **no API key required** — the app never calls the live model itself
(see `app/data.py`'s module docstring); it only reads pre-computed AI
investigation results already checked into `data/*.json`, falling back to
a deterministic mock model for anything not covered.

## Running the tests

```bash
pytest tests/ -q
```

## Regenerating AI investigations (optional, costs real API budget)

```bash
export ANTHROPIC_API_KEY=sk-ant-...
python -m src.ai_investigator.run data/dev_set.csv --limit 5   # smoke test first
```

See `src/ai_investigator/run.py`'s docstring for the full set of flags
(`--exclude-existing`, `--prioritize-clustered`, `--mock`, `--out`).

## Architecture

- `src/rules_engine/` — deterministic detection: rolling baseline, spike
  detection, clustering (device/IP/BIN/geography/timing), rule-based
  scoring. No AI. See `docs/guardrails_deterministic_layer.md`.
- `src/ai_investigator/` — AI investigation for ambiguous cases only:
  evidence-grounded structured output, retry-with-backoff, a hard
  insufficient-evidence rule. See `docs/guardrails_ai_investigation_layer.md`.
- `src/audit/` — the audit trail and the explicit ALLOW/REVIEW policy gate
  (never BLOCK — that's a human-recorded decision only).
- `src/evaluation/` — the evaluation harness: confusion matrix, precision/
  recall, a stated ₹ false-positive cost methodology, root-cause accuracy,
  throughput, unresolved rate.
- `src/network_graph.py` — builds the interactive network graph from the
  rules engine's own cluster output.
- `app/` — the Streamlit UI.

## Deployment (Streamlit Community Cloud)

1. Push this repo to GitHub.
2. On [share.streamlit.io](https://share.streamlit.io), create a new app
   pointing at this repo, branch `main`, main file path `app/app.py`.
3. No secrets are required — the deployed app never calls the live model.

## A note on the numbers

`data/held_out_set.csv` was investigated for only 90 of its 210 ambiguous
cases by the real AI model, due to a fixed budget — the remaining 120 are
honestly reported as unresolved, never mock-filled or excluded. See the
Evaluation page's "Held-out — official Day 7 result" view, or
`data/held_out_set_eval_report.json`, for the full coverage statement.
