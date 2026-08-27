"""
Retry-with-backoff around one model call, plus the failure-recovery
transparency FEATURES.md section 7 asks for: "shown, not hidden." Every
attempt is recorded -- success or failure, and the backoff delay before the
next one -- so a caller (the CLI, the UI's Failure-Recovery Demo page, the
audit trail) can display exactly what happened, not just the final outcome.

This sits above client.call_model / mock_client.call_model /
failure_simulation.simulate_failure_call_model -- any callable with the
CaseBundle -> ModelInvestigationOutput contract works here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from .client import AIInvestigationError
from .evidence import CaseBundle
from .schema import ModelInvestigationOutput


@dataclass
class AttemptLog:
    attempt: int
    succeeded: bool
    error: Optional[str] = None
    delay_before_next_seconds: Optional[float] = None


class AllAttemptsFailedError(Exception):
    def __init__(self, attempts: list[AttemptLog]):
        self.attempts = attempts
        super().__init__(f"all {len(attempts)} attempt(s) failed: {attempts[-1].error if attempts else 'n/a'}")


def call_with_retry(
    bundle: CaseBundle,
    call_model_fn: Callable[[CaseBundle], ModelInvestigationOutput],
    max_attempts: int = 3,
    base_delay_seconds: float = 1.0,
    max_delay_seconds: float = 8.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_attempt: Optional[Callable[[AttemptLog], None]] = None,
) -> tuple[ModelInvestigationOutput, list[AttemptLog]]:
    """
    Calls call_model_fn(bundle), retrying with exponential backoff on
    AIInvestigationError (covers API errors, rate limits, connection
    failures, and malformed/unparseable model output -- see client.py).
    Any other exception type is not retried; it propagates immediately,
    since it isn't a failure mode this layer knows how to recover from.
    """
    attempts: list[AttemptLog] = []
    for attempt_number in range(1, max_attempts + 1):
        try:
            output = call_model_fn(bundle)
        except AIInvestigationError as e:
            is_last = attempt_number == max_attempts
            delay = None if is_last else min(base_delay_seconds * (2 ** (attempt_number - 1)), max_delay_seconds)
            log = AttemptLog(attempt=attempt_number, succeeded=False, error=str(e), delay_before_next_seconds=delay)
            attempts.append(log)
            if on_attempt:
                on_attempt(log)
            if is_last:
                raise AllAttemptsFailedError(attempts) from e
            sleep_fn(delay)
            continue

        log = AttemptLog(attempt=attempt_number, succeeded=True)
        attempts.append(log)
        if on_attempt:
            on_attempt(log)
        return output, attempts

    raise AllAttemptsFailedError(attempts)  # unreachable given max_attempts >= 1, kept for type-checkers
