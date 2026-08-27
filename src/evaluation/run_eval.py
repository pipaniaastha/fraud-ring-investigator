"""
CLI: the full evaluation report (FEATURES.md section 6).

    python -m src.evaluation.run_eval data/dev_set.csv \\
        --investigations data/dev_set_ai_investigations_sample.json --mock-fill

    python -m src.evaluation.run_eval data/held_out_set.csv \\
        --investigations data/held_out_set_ai_investigations.json

This NEVER calls the live model. It only reads pre-computed investigation
results from --investigations (src.ai_investigator.persistence format) and,
if --mock-fill is passed, fills any AMBIGUOUS case that file doesn't cover
with the deterministic mock (free, no API call). Without --mock-fill,
uncovered AMBIGUOUS cases are simply counted as UNRESOLVED. Producing a
real --investigations file is a separate, deliberate step
(src/ai_investigator/run.py) that happens before this, never as a side
effect of running this report.
"""

from __future__ import annotations

import argparse
import json

from src.ai_investigator import mock_client
from src.ai_investigator.investigator import investigate_all
from src.ai_investigator.persistence import load_investigations

from . import cost as cost_module
from .combine import build_predictions
from .metrics import (
    confusion_matrix,
    investigation_coverage,
    measure_rules_engine_throughput,
    root_cause_accuracy,
    sweep_thresholds,
    unresolved_rate,
)


def main():
    parser = argparse.ArgumentParser(description="Run the evaluation harness (FEATURES.md section 6).")
    parser.add_argument("csv_path")
    parser.add_argument(
        "--investigations", default=None,
        help="Path to a saved investigations JSON (src.ai_investigator.persistence format)",
    )
    parser.add_argument(
        "--mock-fill", action="store_true",
        help="Fill any AMBIGUOUS case not covered by --investigations with the mock model (free, no live call)",
    )
    parser.add_argument("--out", default=None, help="Path to write the full report as JSON")
    args = parser.parse_args()

    print(f"Running the deterministic pipeline against {args.csv_path} ...")
    result, throughput = measure_rules_engine_throughput(args.csv_path)
    print(
        f"Rules engine throughput: {throughput['records_per_second']:.1f} records/sec "
        f"({throughput['n_records']} records in {throughput['elapsed_seconds']:.3f}s)"
    )

    investigations = {}
    meta = {}
    if args.investigations:
        investigations, meta = load_investigations(args.investigations)
        print(f"Loaded {len(investigations)} saved investigations (meta: {meta})")

    ambiguous_ids = result["transactions"].loc[result["transactions"]["verdict"] == "AMBIGUOUS", "txn_id"].tolist()
    missing = [tid for tid in ambiguous_ids if tid not in investigations]
    if missing and args.mock_fill:
        print(f"Filling {len(missing)} AMBIGUOUS case(s) not covered by --investigations with the mock model...")
        for inv in investigate_all(result, call_model_fn=mock_client.call_model):
            if inv.txn_id in missing:
                inv.is_mock = True
                investigations[inv.txn_id] = inv
    elif missing:
        print(
            f"NOTE: {len(missing)} AMBIGUOUS case(s) have no investigation and --mock-fill was not passed; "
            f"they will count as UNRESOLVED."
        )

    predictions = build_predictions(result, investigations)

    if predictions["is_fraud"].isna().all():
        print("No ground truth (is_fraud) column found -- skipping accuracy metrics.")
        return

    n_investigated_real = sum(
        1 for tid in ambiguous_ids if tid in investigations and not investigations[tid].is_mock
    )
    coverage = investigation_coverage(len(ambiguous_ids), n_investigated_real)

    cm = confusion_matrix(predictions)
    ur = unresolved_rate(predictions)
    rc = root_cause_accuracy(predictions)

    print("\n" + "=" * 78)
    print("=== AI INVESTIGATION COVERAGE -- READ THIS BEFORE THE NUMBERS BELOW ===")
    print("=" * 78)
    print(
        f"  {coverage['n_investigated']}/{coverage['total_ambiguous']} ambiguous cases "
        f"({coverage['coverage_rate'] * 100:.1f}%) were LIVE-INVESTIGATED with the real model."
    )
    if coverage["n_uninvestigated"] > 0:
        print(
            f"  The remaining {coverage['n_uninvestigated']} were due to a FIXED BUDGET CONSTRAINT --"
        )
        print(
            "  they are counted as UNRESOLVED below, not mock-filled and not silently excluded."
        )
        print(
            "  Every metric below that depends on AI-investigated cases is computed on the real "
            f"{coverage['n_investigated']}-case subset only, not the full {coverage['total_ambiguous']}."
        )
    print("=" * 78)

    print("\n=== Confusion matrix (resolved predictions only) ===")
    print(f"  TP={cm.tp}  FP={cm.fp}  TN={cm.tn}  FN={cm.fn}  (n_resolved={cm.total})")
    print(f"  Precision: {cm.precision:.3f}   Recall: {cm.recall:.3f}   F1: {cm.f1:.3f}")
    print(f"  False positive rate: {cm.false_positive_rate:.3f}")

    print("\n=== Unresolved rate (shown prominently, not buried) ===")
    n_unresolved = int(round(ur * len(predictions)))
    print(
        f"  {ur * 100:.1f}% of all transactions ({n_unresolved}/{len(predictions)}) were "
        f"INSUFFICIENT_DATA or INSUFFICIENT_EVIDENCE -- not guessed, flagged as unresolved."
    )
    if coverage["n_uninvestigated"] > 0:
        print(
            f"  ({coverage['n_uninvestigated']} of those are ambiguous cases the budget-constrained "
            f"sample didn't reach -- honestly UNRESOLVED, not a model judgment.)"
        )

    print("\n=== False-positive cost ===")
    per_fp = cost_module.cost_per_false_positive()
    print(
        f"  Methodology: {cost_module.AVG_REVIEW_MINUTES:.0f} min analyst review @ "
        f"Rs {cost_module.ANALYST_HOURLY_COST_INR:.0f}/hr = Rs {per_fp:.2f} per false positive"
    )
    print(f"  Total: {cm.fp} FP(s) x Rs {per_fp:.2f} = Rs {cost_module.total_false_positive_cost(cm.fp):,.2f}")

    print("\n=== Root-cause / cluster-type classification accuracy ===")
    print(f"  (computed on the {coverage['n_investigated']}-case real-investigated subset, same caveat as above)")
    if rc["n"] == 0:
        print("  No comparable true-positive cases (need both a ground-truth fraud_type and an inferred root cause).")
    else:
        print(
            f"  {rc['matches']}/{rc['n']} true positives ({rc['accuracy'] * 100:.1f}%) had a root cause "
            f"matching the ground-truth fraud_type."
        )

    print("\n=== Threshold sweep (deterministic layer only -- rule_score vs ground truth) ===")
    sweep = sweep_thresholds(result["transactions"], thresholds=[20, 30, 40, 45, 50, 60, 70])
    print(sweep.to_string(index=False))

    if args.out:
        report = {
            "source_csv": args.csv_path,
            "ai_investigation_coverage": coverage,
            "coverage_statement": (
                f"{coverage['n_investigated']}/{coverage['total_ambiguous']} ambiguous cases "
                f"({coverage['coverage_rate'] * 100:.1f}%) were live-investigated with the real model "
                f"due to a fixed budget constraint. All AI-dependent metrics in this report are computed "
                f"on that real subset; the remaining {coverage['n_uninvestigated']} case(s) are counted "
                f"as UNRESOLVED, never mock-filled or silently excluded."
            ),
            "investigations_meta": meta,
            "n_transactions": len(predictions),
            "confusion_matrix": {
                "tp": cm.tp, "fp": cm.fp, "tn": cm.tn, "fn": cm.fn,
                "precision": cm.precision, "recall": cm.recall, "f1": cm.f1,
                "false_positive_rate": cm.false_positive_rate,
            },
            "unresolved_rate": ur,
            "false_positive_cost": {
                "per_fp_inr": per_fp,
                "total_inr": cost_module.total_false_positive_cost(cm.fp),
                "avg_review_minutes": cost_module.AVG_REVIEW_MINUTES,
                "analyst_hourly_cost_inr": cost_module.ANALYST_HOURLY_COST_INR,
            },
            "root_cause_accuracy": rc,
            "throughput": throughput,
            "threshold_sweep": sweep.to_dict(orient="records"),
        }
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str)
        print(f"\nWrote full report to {args.out}")


if __name__ == "__main__":
    main()
