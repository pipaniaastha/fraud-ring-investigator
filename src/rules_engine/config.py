"""
Tunable thresholds for the deterministic rules engine, centralized so the
Day 8 "rule dry-run toggle" has one place to flip a value and watch cluster
decisions change live.
"""

# --- spike detection ---
SPIKE_BUCKET_FREQ = "15min"
SPIKE_BASELINE_LOOKBACK_DAYS = 5
SPIKE_BASELINE_MIN_PERIODS = 2
SPIKE_Z_THRESHOLD = 3.0
SPIKE_RATIO_THRESHOLD = 2.0
SPIKE_MIN_COUNT = 3          # ignore buckets too small for the stats to be meaningful
SPIKE_MIN_STD_FLOOR = 0.5    # floor so a near-zero historical std doesn't blow up the z-score

# --- clustering: shared device+IP ---
RING_MIN_DISTINCT_CUSTOMERS = 3
RING_BURST_SPAN_HOURS = 2
SLOW_BURN_MIN_SPAN_HOURS = 20
CARD_TESTING_MAX_AVG_AMOUNT = 100.0
CARD_TESTING_MIN_FAIL_RATE = 0.5

# --- clustering: shared card BIN burst (catches card testing even without a
# shared device+IP, since a real attacker can rotate fingerprints while
# reusing one stolen BIN list) ---
BIN_BURST_MAX_GAP = "10min"
BIN_BURST_MIN_DISTINCT_CUSTOMERS = 4
BIN_BURST_MIN_FAIL_RATE = 0.5
BIN_BURST_MAX_AVG_AMOUNT = 100.0

# --- geography anomaly (impossible travel) ---
IMPOSSIBLE_SPEED_KMH = 500.0
GEO_MIN_DISTANCE_KM = 100.0  # ignore short hops where GPS jitter could look fast

# --- per-transaction weak anomaly signals (not cluster-based) ---
ODD_HOURS = {1, 2, 3, 4}
ELEVATED_AMOUNT_MULTIPLIER = 2.0

# --- rule-based scoring ---
RULE_POINTS = {
    "device_ip_ring": 45,
    "slow_burn_ring": 45,
    "card_testing_device_ip": 45,
    "card_testing_bin_burst": 40,
    "geography_anomaly": 50,
    "geography_anomaly_same_device": 20,
    "spike_window": 15,
    "isolated_anomaly": 25,
}

# >= this: rules resolve it as fraud, alone, no AI needed
HIGH_CONFIDENCE_THRESHOLD = 45
# <= this: rules resolve it as clean, alone, no AI needed
CLEAN_THRESHOLD = 0
# strictly between the two: AMBIGUOUS -- rules aren't confident either way,
# routed to the AI investigation layer (Day 3)
