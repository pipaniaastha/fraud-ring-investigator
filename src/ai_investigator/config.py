"""
Configuration for the AI investigation layer: one model, called directly, no
agent framework. The default follows Anthropic's current guidance (Claude
Opus 5); override via env vars for your own cost/latency tradeoff on a
207-case dev-set run -- that's a build decision for you to make deliberately,
not something this code should quietly decide by downgrading models.
"""

import os

MODEL = os.environ.get("AI_INVESTIGATOR_MODEL", "claude-opus-5")
EFFORT = os.environ.get("AI_INVESTIGATOR_EFFORT", "high")  # low|medium|high|xhigh|max
MAX_TOKENS = int(os.environ.get("AI_INVESTIGATOR_MAX_TOKENS", "2048"))

# Confidence is computed from evidence that survived grounding (grounding.py),
# never taken from the model's own words -- the model's output schema
# (schema.py) has no field for it to self-report a confidence number at all.
CONFIDENCE_GROUNDEDNESS_WEIGHT = 0.5
CONFIDENCE_RULE_STRENGTH_WEIGHT = 0.5
CONFIDENCE_FULLY_GROUNDED_CITATIONS = 3  # this many validated citations counts as "fully grounded"
INSUFFICIENT_EVIDENCE_CONFIDENCE_CAP = 0.3

# Recommended action is a fixed (conclusion, confidence) -> action mapping,
# not a model suggestion -- FEATURES.md section 4 requires this policy gate
# be enforced OUTSIDE the AI, and never resolves to a block/ban.
ACTION_REVIEW = "RECOMMEND_REVIEW"
ACTION_MONITOR = "RECOMMEND_MONITOR"
ACTION_NO_ACTION = "RECOMMEND_NO_ACTION"
CONFIDENCE_ACTION_THRESHOLD = 0.6
