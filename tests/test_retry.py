"""
Tests for the retry-with-backoff wrapper (FEATURES.md section 7) and the
"Simulate AI Failure" mechanism. No network calls, no real sleeping --
sleep_fn is stubbed everywhere here so the suite stays fast.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ai_investigator.client import AIInvestigationError  # noqa: E402
from src.ai_investigator.failure_simulation import SimulatedAIFailure, simulate_failure_call_model  # noqa: E402
from src.ai_investigator.retry import AllAttemptsFailedError, call_with_retry  # noqa: E402
from src.ai_investigator.schema import ModelInvestigationOutput  # noqa: E402

SUCCESS_OUTPUT = ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="ok")


def test_succeeds_on_first_attempt_no_delay():
    sleeps = []
    output, attempts = call_with_retry(
        bundle=None, call_model_fn=lambda b: SUCCESS_OUTPUT, sleep_fn=sleeps.append
    )
    assert output is SUCCESS_OUTPUT
    assert len(attempts) == 1
    assert attempts[0].succeeded is True
    assert sleeps == []


def test_retries_with_increasing_backoff_then_succeeds():
    calls = {"n": 0}
    sleeps = []

    def flaky(bundle):
        calls["n"] += 1
        if calls["n"] < 3:
            raise AIInvestigationError(f"fail #{calls['n']}")
        return SUCCESS_OUTPUT

    output, attempts = call_with_retry(
        bundle=None, call_model_fn=flaky, max_attempts=5,
        base_delay_seconds=1.0, max_delay_seconds=100.0, sleep_fn=sleeps.append,
    )

    assert output is SUCCESS_OUTPUT
    assert calls["n"] == 3
    assert [a.succeeded for a in attempts] == [False, False, True]
    assert sleeps == [1.0, 2.0]  # exponential backoff: 1, 2, ... before attempts 2 and 3


def test_backoff_is_capped_at_max_delay():
    sleeps = []

    def always_fails(bundle):
        raise AIInvestigationError("nope")

    with pytest.raises(AllAttemptsFailedError):
        call_with_retry(
            bundle=None, call_model_fn=always_fails, max_attempts=4,
            base_delay_seconds=1.0, max_delay_seconds=3.0, sleep_fn=sleeps.append,
        )

    # uncapped would be [1, 2, 4]; capped at 3.0 -> [1, 2, 3]
    assert sleeps == [1.0, 2.0, 3.0]


def test_all_attempts_failed_raises_with_full_attempt_log():
    def always_fails(bundle):
        raise AIInvestigationError("persistent failure")

    with pytest.raises(AllAttemptsFailedError) as exc_info:
        call_with_retry(bundle=None, call_model_fn=always_fails, max_attempts=3, sleep_fn=lambda s: None)

    attempts = exc_info.value.attempts
    assert len(attempts) == 3
    assert all(a.succeeded is False for a in attempts)
    assert attempts[-1].delay_before_next_seconds is None  # no delay scheduled after the last attempt


def test_on_attempt_callback_fires_for_every_attempt():
    seen = []

    def flaky(bundle):
        if len(seen) < 2:
            raise AIInvestigationError("fail")
        return SUCCESS_OUTPUT

    call_with_retry(
        bundle=None, call_model_fn=flaky, max_attempts=5,
        sleep_fn=lambda s: None, on_attempt=lambda log: seen.append(log.succeeded),
    )
    assert seen == [False, False, True]


def test_non_ai_investigation_error_is_not_retried():
    def raises_value_error(bundle):
        raise ValueError("not an AIInvestigationError")

    with pytest.raises(ValueError):
        call_with_retry(bundle=None, call_model_fn=raises_value_error, max_attempts=3, sleep_fn=lambda s: None)


def test_simulate_failure_call_model_always_raises():
    with pytest.raises(SimulatedAIFailure):
        simulate_failure_call_model(bundle=None)


def test_simulated_failure_is_retried_like_a_real_one():
    sleeps = []
    with pytest.raises(AllAttemptsFailedError) as exc_info:
        call_with_retry(
            bundle=None, call_model_fn=simulate_failure_call_model, max_attempts=3, sleep_fn=sleeps.append
        )
    assert len(exc_info.value.attempts) == 3
    assert len(sleeps) == 2
