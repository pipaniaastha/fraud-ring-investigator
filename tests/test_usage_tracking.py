"""
Tests for src/ai_investigator/client.py's real token-usage/cost tracking.
This exists so a batch run can report an exact $ figure instead of a guess
-- on a small fixed budget, "roughly a few cents a call" isn't good enough
to make a spend decision on. No network calls: the Anthropic client is
replaced with a fake that returns a canned response with a known `.usage`.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ai_investigator import client as ai_client  # noqa: E402
from src.ai_investigator.evidence import CaseBundle  # noqa: E402
from src.ai_investigator.schema import ModelInvestigationOutput  # noqa: E402


def _fake_bundle():
    return CaseBundle(
        subject_txn_id="t1", subject_transaction={"txn_id": "t1"}, rule_score=25,
        fired_rules=["isolated_anomaly"], cluster_context=[],
        known_txn_ids={"t1"}, known_signals={"transaction_field", "isolated_anomaly"},
    )


def _fake_response(input_tokens, output_tokens, parsed_output):
    return SimpleNamespace(
        parsed_output=parsed_output,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class _FakeMessages:
    def __init__(self, responses):
        self._responses = list(responses)

    def parse(self, **kwargs):
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, responses):
        self.messages = _FakeMessages(responses)


@pytest.fixture(autouse=True)
def reset_usage():
    ai_client.reset_usage_totals()
    yield
    ai_client.reset_usage_totals()


def test_usage_totals_start_at_zero():
    totals = ai_client.get_usage_totals()
    assert totals["calls"] == 0
    assert totals["input_tokens"] == 0
    assert totals["output_tokens"] == 0


def test_successful_call_accumulates_real_usage(monkeypatch):
    output = ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x")
    fake = _FakeClient([_fake_response(800, 350, output)])
    monkeypatch.setattr(ai_client, "_get_client", lambda: fake)

    ai_client.call_model(_fake_bundle())

    totals = ai_client.get_usage_totals()
    assert totals["calls"] == 1
    assert totals["input_tokens"] == 800
    assert totals["output_tokens"] == 350


def test_usage_accumulates_across_multiple_calls(monkeypatch):
    output = ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x")
    fake = _FakeClient([_fake_response(800, 350, output), _fake_response(700, 300, output)])
    monkeypatch.setattr(ai_client, "_get_client", lambda: fake)

    ai_client.call_model(_fake_bundle())
    ai_client.call_model(_fake_bundle())

    totals = ai_client.get_usage_totals()
    assert totals["calls"] == 2
    assert totals["input_tokens"] == 1500
    assert totals["output_tokens"] == 650


def test_cost_computed_at_configured_model_rate(monkeypatch):
    monkeypatch.setattr(ai_client.config, "MODEL", "claude-opus-5")
    output = ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x")
    fake = _FakeClient([_fake_response(1_000_000, 1_000_000, output)])
    monkeypatch.setattr(ai_client, "_get_client", lambda: fake)

    ai_client.call_model(_fake_bundle())

    totals = ai_client.get_usage_totals()
    # 1M input tokens @ $5/MTok + 1M output tokens @ $25/MTok = $30
    assert totals["estimated_cost_usd"] == pytest.approx(30.0)


def test_cost_is_none_for_an_unlisted_model_never_guessed(monkeypatch):
    monkeypatch.setattr(ai_client.config, "MODEL", "some-future-model-not-in-the-table")
    output = ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x")
    fake = _FakeClient([_fake_response(100, 100, output)])
    monkeypatch.setattr(ai_client, "_get_client", lambda: fake)

    ai_client.call_model(_fake_bundle())

    assert ai_client.get_usage_totals()["estimated_cost_usd"] is None


def test_reset_usage_totals_clears_everything(monkeypatch):
    output = ModelInvestigationOutput(conclusion="INSUFFICIENT_EVIDENCE", evidence=[], reasoning_summary="x")
    fake = _FakeClient([_fake_response(500, 500, output)])
    monkeypatch.setattr(ai_client, "_get_client", lambda: fake)

    ai_client.call_model(_fake_bundle())
    assert ai_client.get_usage_totals()["calls"] == 1

    ai_client.reset_usage_totals()
    totals = ai_client.get_usage_totals()
    assert totals["calls"] == 0
    assert totals["input_tokens"] == 0
    assert totals["output_tokens"] == 0


def test_failed_call_does_not_add_usage(monkeypatch):
    class _RaisingMessages:
        def parse(self, **kwargs):
            raise ai_client.AIInvestigationError("simulated failure, never billed")

    fake = SimpleNamespace(messages=_RaisingMessages())
    monkeypatch.setattr(ai_client, "_get_client", lambda: fake)

    with pytest.raises(ai_client.AIInvestigationError):
        ai_client.call_model(_fake_bundle())

    totals = ai_client.get_usage_totals()
    assert totals["calls"] == 0
