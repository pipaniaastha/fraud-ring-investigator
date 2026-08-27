"""
Tests for src/ai_investigator/persistence.py -- the disk cache that exists
specifically so the UI never has to call the live model on its own. A
round-trip bug here would mean "load from cache" silently falls through to
"call the API again", which is exactly the failure mode this module exists
to prevent on a $5 budget.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ai_investigator.investigator import Investigation  # noqa: E402
from src.ai_investigator.persistence import load_investigations, save_investigations  # noqa: E402


def _sample_investigation(txn_id="t1", is_mock=False):
    return Investigation(
        txn_id=txn_id, conclusion="LIKELY_FRAUD", model_conclusion="LIKELY_FRAUD",
        overridden=False, evidence=[{"txn_id": txn_id, "signal": "isolated_anomaly", "detail": "x"}],
        rejected_evidence=[], reasoning_summary="test reasoning", confidence=0.7,
        recommended_action="RECOMMEND_REVIEW", model="claude-opus-5",
        attempts=[{"attempt": 1, "succeeded": True, "error": None, "delay_before_next_seconds": None}],
        missing_fields=[], is_mock=is_mock, error=None,
    )


def test_round_trip_preserves_every_field(tmp_path):
    original = _sample_investigation()
    path = tmp_path / "investigations.json"
    save_investigations([original], path, source_csv="data/dev_set.csv", used_mock=False)

    loaded, meta = load_investigations(path)

    assert set(loaded.keys()) == {"t1"}
    restored = loaded["t1"]
    assert restored == original  # dataclass equality -- every field must match exactly


def test_meta_records_provenance(tmp_path):
    path = tmp_path / "investigations.json"
    save_investigations([_sample_investigation()], path, source_csv="data/dev_set.csv", used_mock=False)

    _loaded, meta = load_investigations(path)
    assert meta["used_mock"] is False
    assert meta["source_csv"] == "data/dev_set.csv"
    assert meta["count"] == 1
    assert "generated_at" in meta


def test_loads_a_bare_list_for_backward_compatibility(tmp_path):
    """Older/ad-hoc dumps (e.g. a --limit smoke test before this module
    existed) were a bare JSON list, not the wrapped {"meta", "investigations"}
    format -- these must still load."""
    import json
    from dataclasses import asdict

    path = tmp_path / "bare_list.json"
    path.write_text(json.dumps([asdict(_sample_investigation())]), encoding="utf-8")

    loaded, meta = load_investigations(path)
    assert set(loaded.keys()) == {"t1"}
    assert meta == {}


def test_multiple_investigations_round_trip_by_txn_id(tmp_path):
    originals = [_sample_investigation("t1"), _sample_investigation("t2", is_mock=True)]
    path = tmp_path / "investigations.json"
    save_investigations(originals, path)

    loaded, _meta = load_investigations(path)
    assert set(loaded.keys()) == {"t1", "t2"}
    assert loaded["t1"].is_mock is False
    assert loaded["t2"].is_mock is True


def test_save_creates_parent_directories(tmp_path):
    path = tmp_path / "nested" / "dir" / "investigations.json"
    save_investigations([_sample_investigation()], path)
    assert path.exists()
