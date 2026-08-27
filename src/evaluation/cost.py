"""
False-positive Rs cost methodology -- FEATURES.md section 6 explicitly
requires this be a stated methodology, not an unexplained number.

A false positive here means: a transaction the system resolved as
FRAUD_LIKELY / LIKELY_FRAUD that ground truth says is legitimate. Per
FEATURES.md section 4, this never auto-blocks -- it routes to a human
reviewer via the policy gate (RECOMMEND_REVIEW / gate() -> REVIEW). The
cost modeled here is that reviewer's time -- the one component with a
defensible, statable basis:

    cost_per_false_positive = (AVG_REVIEW_MINUTES / 60) * ANALYST_HOURLY_COST_INR

This is a deliberate, conservative LOWER BOUND. It excludes harder-to-
justify costs like customer friction or transaction abandonment, since
those require a churn-rate assumption with no dev-set evidence to ground
it -- better to state a smaller, defensible number than a bigger,
unfounded one. Both inputs are named constants, not buried in a formula;
the evaluation UI exposes both as sliders so a viewer can see every
reported cost figure move with the assumption, live.
"""

from __future__ import annotations

AVG_REVIEW_MINUTES = 5.0  # time for a fraud analyst to read the flagged evidence bundle (cluster/device/IP context)
ANALYST_HOURLY_COST_INR = 500.0  # a stated, round assumption for a fraud-ops analyst's fully-loaded hourly cost


def cost_per_false_positive(
    avg_review_minutes: float = AVG_REVIEW_MINUTES,
    analyst_hourly_cost_inr: float = ANALYST_HOURLY_COST_INR,
) -> float:
    return (avg_review_minutes / 60.0) * analyst_hourly_cost_inr


def total_false_positive_cost(
    false_positive_count: int,
    avg_review_minutes: float = AVG_REVIEW_MINUTES,
    analyst_hourly_cost_inr: float = ANALYST_HOURLY_COST_INR,
) -> float:
    return false_positive_count * cost_per_false_positive(avg_review_minutes, analyst_hourly_cost_inr)
