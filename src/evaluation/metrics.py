"""
Evaluation metrics -- FEATURES.md section 6. Every number here is computed
from combine.build_predictions()'s output plus ground truth; nothing is
invented, and every function's docstring states exactly what it's computed
over (e.g. confusion_matrix explicitly excludes UNRESOLVED rows).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import pandas as pd

from . import cost as cost_module


@dataclass
class ConfusionMatrix:
    tp: int
    fp: int
    tn: int
    fn: int

    @property
    def total(self) -> int:
        return self.tp + self.fp + self.tn + self.fn

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp
        return self.tp / denom if denom else float("nan")

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else float("nan")

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        if pd.isna(p) or pd.isna(r) or (p + r) == 0:
            return float("nan")
        return 2 * p * r / (p + r)

    @property
    def false_positive_rate(self) -> float:
        denom = self.fp + self.tn
        return self.fp / denom if denom else float("nan")


def confusion_matrix(predictions: pd.DataFrame) -> ConfusionMatrix:
    """
    Computed ONLY over resolved predictions (FRAUD/CLEAN) -- UNRESOLVED
    rows are deliberately excluded (see unresolved_rate) since a system
    that honestly declines to guess must not be scored as if it guessed
    and got it wrong. Requires the `is_fraud` ground-truth column.
    """
    resolved = predictions[predictions["prediction"] != "UNRESOLVED"]
    gt_fraud = resolved["is_fraud"].astype(bool)
    pred_fraud = resolved["prediction"] == "FRAUD"
    return ConfusionMatrix(
        tp=int((pred_fraud & gt_fraud).sum()),
        fp=int((pred_fraud & ~gt_fraud).sum()),
        tn=int((~pred_fraud & ~gt_fraud).sum()),
        fn=int((~pred_fraud & gt_fraud).sum()),
    )


def investigation_coverage(total_ambiguous: int, n_investigated: int) -> dict:
    """
    How much of the AMBIGUOUS pool was actually sent to the real (non-mock)
    AI model. Every report that includes AI-derived numbers must surface
    this plainly -- a partial sample must never be presented as if it were
    full coverage. n_investigated must count only real investigations
    (never mock-filled ones) -- see run_eval.py's call site.
    """
    coverage_rate = n_investigated / total_ambiguous if total_ambiguous else float("nan")
    return {
        "total_ambiguous": total_ambiguous,
        "n_investigated": n_investigated,
        "n_uninvestigated": total_ambiguous - n_investigated,
        "coverage_rate": coverage_rate,
    }


def unresolved_rate(predictions: pd.DataFrame) -> float:
    """Fraction of ALL transactions (not just resolved ones) left UNRESOLVED
    -- INSUFFICIENT_DATA at the rules layer or INSUFFICIENT_EVIDENCE at the
    AI layer. Shown prominently: proof the system isn't guessing."""
    return float((predictions["prediction"] == "UNRESOLVED").mean())


def root_cause_accuracy(predictions: pd.DataFrame) -> dict:
    """
    Among true positives (correctly identified fraud) with both a
    ground-truth fraud_type and an inferred root_cause, what fraction
    match? An empty comparable set returns NaN with n=0 explicitly --
    never a silently-misleading 0.0.
    """
    gt_fraud = predictions["is_fraud"].astype(bool)
    pred_fraud = predictions["prediction"] == "FRAUD"
    tp = predictions[gt_fraud & pred_fraud]
    comparable = tp[tp["fraud_type"].notna() & tp["root_cause"].notna()]
    if len(comparable) == 0:
        return {"accuracy": float("nan"), "n": 0, "matches": 0}
    matches = int((comparable["fraud_type"] == comparable["root_cause"]).sum())
    return {"accuracy": matches / len(comparable), "n": len(comparable), "matches": matches}


def measure_rules_engine_throughput(csv_path: str) -> tuple[dict, dict]:
    """
    Wall-clock records/sec for the deterministic layer alone -- the AI
    layer's latency is per-call and API-bound, not a meaningful throughput
    claim, so it's reported separately (or not at all) rather than blended
    into one misleading number. Returns (result, throughput_dict) so a
    caller doesn't have to re-run the pipeline just to also get its output.
    """
    from src.rules_engine.pipeline import run_pipeline  # local import: avoid the cost when unused

    start = time.perf_counter()
    result = run_pipeline(csv_path)
    elapsed = time.perf_counter() - start
    n = len(result["transactions"])
    throughput = {
        "n_records": n,
        "elapsed_seconds": elapsed,
        "records_per_second": n / elapsed if elapsed > 0 else float("inf"),
    }
    return result, throughput


def sweep_thresholds(transactions: pd.DataFrame, thresholds: list[int], clean_threshold: int = 0) -> pd.DataFrame:
    """
    Re-derives the rules-engine-only verdict at each candidate
    HIGH_CONFIDENCE_THRESHOLD directly from the already-computed rule_score
    column -- no re-run of clustering/spike detection needed, since the
    score itself doesn't change, only where the CLEAN/AMBIGUOUS/
    FRAUD_LIKELY bands fall. Reports precision/recall/F1/FPR/resolved-rate/
    FP-cost at each threshold: the deterministic layer's own tradeoff.

    Scope note: this does NOT re-simulate what the AI layer would have said
    for transactions that would become newly-ambiguous (or newly-resolved)
    at a different threshold -- that's real model output this function
    doesn't have without spending more budget. It answers "how does the
    RULES ENGINE's own cutoff trade off precision against recall and cost",
    which is still a real, useful business lever on its own.
    """
    gt_fraud = transactions["is_fraud"].astype(bool)
    rows = []
    for threshold in thresholds:
        pred_fraud_all = transactions["rule_score"] >= threshold
        pred_clean_all = transactions["rule_score"] <= clean_threshold
        resolved = pred_fraud_all | pred_clean_all

        cm = ConfusionMatrix(
            tp=int((pred_fraud_all & gt_fraud & resolved).sum()),
            fp=int((pred_fraud_all & ~gt_fraud & resolved).sum()),
            tn=int((pred_clean_all & ~gt_fraud & resolved).sum()),
            fn=int((pred_clean_all & gt_fraud & resolved).sum()),
        )
        rows.append({
            "threshold": threshold,
            "precision": cm.precision,
            "recall": cm.recall,
            "f1": cm.f1,
            "false_positive_rate": cm.false_positive_rate,
            "resolved_rate": float(resolved.mean()),
            "tp": cm.tp, "fp": cm.fp, "tn": cm.tn, "fn": cm.fn,
            "fp_cost_inr": cost_module.total_false_positive_cost(cm.fp),
        })
    return pd.DataFrame(rows)
