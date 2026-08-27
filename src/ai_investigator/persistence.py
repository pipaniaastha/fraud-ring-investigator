"""
Disk persistence for a batch of Investigation results.

This exists specifically so a real (billed) run against the live model only
ever happens when explicitly requested -- via the CLI (src/ai_investigator/run.py)
or an explicit force-refresh -- never as a side effect of the UI restarting.
Streamlit's own @st.cache_resource only survives within one running process;
without a file on disk, every cold start of the app would silently re-run
all 207 cases against the real API. See app/data.py's load_investigations().
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .investigator import Investigation


def save_investigations(
    investigations: list[Investigation],
    path: str | Path,
    *,
    source_csv: str | None = None,
    used_mock: bool | None = None,
) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_csv": source_csv,
            "used_mock": used_mock,
            "count": len(investigations),
        },
        "investigations": [asdict(inv) for inv in investigations],
    }
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)


def load_investigations(path: str | Path) -> tuple[dict[str, Investigation], dict]:
    """
    Returns (investigations_by_txn_id, meta). Accepts both the wrapped
    {"meta": ..., "investigations": [...]} format this module writes and a
    bare JSON list (older/ad-hoc dumps, e.g. from a --limit smoke test),
    for which meta comes back empty.
    """
    path = Path(path)
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    if isinstance(payload, dict) and "investigations" in payload:
        records = payload["investigations"]
        meta = payload.get("meta", {})
    else:
        records = payload
        meta = {}

    return {r["txn_id"]: Investigation(**r) for r in records}, meta
