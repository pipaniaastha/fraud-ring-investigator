"""
CLI entry point: run the deterministic rules engine, then the AI
investigation layer on whatever it left AMBIGUOUS.

    python -m src.ai_investigator.run data/dev_set.csv --limit 10
    python -m src.ai_investigator.run data/dev_set.csv --out data/dev_set_ai_investigations.json

For staged/incremental batches against a large set (e.g. growing a held-out
sample without re-paying for cases already investigated):

    python -m src.ai_investigator.run data/held_out_set.csv --limit 50 \\
        --exclude-existing data/held_out_set_ai_investigations_sample.json \\
        --prioritize-clustered \\
        --out data/held_out_set_ai_investigations_sample.json

--exclude-existing skips txn_ids already covered by a prior saved batch (and
merges its results back into --out, so the file accumulates across staged
runs instead of shrinking to just the new batch). --prioritize-clustered
investigates cluster-context cases (device/IP rings, geography anomalies,
BIN bursts) before isolated-signal-only ones, so a small --limit sample
isn't just whichever cases happen to sort first chronologically.

Requires ANTHROPIC_API_KEY (or an `ant auth login` profile) to actually call
the model -- see config.py for the model/effort env var overrides.
"""

from __future__ import annotations

import argparse

from src.rules_engine.pipeline import run_pipeline

from . import client as ai_client
from . import config
from . import mock_client
from .evidence import build_case
from .investigator import investigate_all
from .persistence import load_investigations, save_investigations


def main():
    parser = argparse.ArgumentParser(description="Run the AI investigation layer on AMBIGUOUS transactions.")
    parser.add_argument("csv_path", nargs="?", default="data/dev_set.csv")
    parser.add_argument("--limit", type=int, default=None, help="Investigate only the first N ambiguous cases")
    parser.add_argument("--out", default=None, help="Path to write investigations as JSON")
    parser.add_argument(
        "--mock", action="store_true",
        help="Use the deterministic mock model (no API call, no cost) instead of the real one",
    )
    parser.add_argument(
        "--exclude-existing", default=None,
        help="Path to a saved investigations JSON; txn_ids already covered there are skipped and merged back into --out",
    )
    parser.add_argument(
        "--prioritize-clustered", action="store_true",
        help="Investigate cluster-context cases (device/IP rings, geo anomalies, BIN bursts) before isolated-signal-only ones",
    )
    args = parser.parse_args()

    result = run_pipeline(args.csv_path)
    total_ambiguous = int((result["transactions"]["verdict"] == "AMBIGUOUS").sum())
    print(f"AMBIGUOUS transactions from the rules engine: {total_ambiguous}")

    candidate_ids = result["transactions"].loc[
        result["transactions"]["verdict"] == "AMBIGUOUS", "txn_id"
    ].tolist()

    existing_investigations = {}
    if args.exclude_existing:
        existing_investigations, existing_meta = load_investigations(args.exclude_existing)
        before = len(candidate_ids)
        candidate_ids = [tid for tid in candidate_ids if tid not in existing_investigations]
        print(
            f"Excluding {before - len(candidate_ids)} already-investigated case(s) from "
            f"{args.exclude_existing} (meta: {existing_meta})"
        )

    if args.prioritize_clustered:
        clustered_ids = [tid for tid in candidate_ids if build_case(tid, result).cluster_context]
        clustered_set = set(clustered_ids)
        other_ids = [tid for tid in candidate_ids if tid not in clustered_set]
        candidate_ids = clustered_ids + other_ids
        print(
            f"Prioritizing {len(clustered_ids)} cluster-context case(s) "
            f"out of {len(candidate_ids)} remaining candidates"
        )

    call_model_fn = mock_client.call_model if args.mock else None
    if not args.mock:
        ai_client.reset_usage_totals()
    investigations = investigate_all(result, limit=args.limit, call_model_fn=call_model_fn, txn_ids=candidate_ids)
    if args.mock:
        for inv in investigations:
            inv.is_mock = True
    print(f"Investigated: {len(investigations)}")

    conclusions: dict[str, int] = {}
    for inv in investigations:
        conclusions[inv.conclusion] = conclusions.get(inv.conclusion, 0) + 1
    print(f"Conclusions: {conclusions}")

    overridden = sum(1 for inv in investigations if inv.overridden)
    errors = sum(1 for inv in investigations if inv.error)
    print(f"Hard-rule overrides (model forced to INSUFFICIENT_EVIDENCE): {overridden}")
    print(f"Errors (fell back to human review): {errors}")

    if not args.mock:
        usage = ai_client.get_usage_totals()
        cost = usage["estimated_cost_usd"]
        cost_str = f"${cost:.4f}" if cost is not None else "unknown (model not in pricing table)"
        print(
            f"\nReal API usage this run: {usage['calls']} successful call(s), "
            f"{usage['input_tokens']:,} input tokens, {usage['output_tokens']:,} output tokens"
        )
        print(f"Estimated cost this run ({config.MODEL} rates): {cost_str}")

    if args.out:
        combined = dict(existing_investigations)
        for inv in investigations:
            combined[inv.txn_id] = inv
        save_investigations(list(combined.values()), args.out, source_csv=args.csv_path, used_mock=args.mock)
        print(
            f"Wrote {len(combined)} total investigations "
            f"({len(existing_investigations)} pre-existing + {len(investigations)} new) to {args.out}"
        )


if __name__ == "__main__":
    main()
