"""
Synthetic transaction dataset generator for the Fraud-Spike / Abuse-Ring Investigator.

Generates a realistic transaction stream with:
  - a clean legitimate baseline (majority of records)
  - embedded coordinated abuse patterns (device/IP rings, card-testing bursts,
    geography anomalies, synchronized timing bursts, slow-burn fraud)
  - genuine noise: legitimate coincidental overlaps that LOOK suspicious but aren't
  - genuinely ambiguous/unresolvable cases, on purpose
  - ground-truth labels for every record, for precision/recall scoring

Two independently-seeded runs are produced: a DEV set (build and tune on this)
and a HELD-OUT set (never touched until final evaluation). This isn't just a
random split of one generation run -- it's two separate generations with
different seeds, so the system can't succeed by memorizing dev-set quirks.
"""

import random
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Optional
import pandas as pd
from faker import Faker


# ---------------------------------------------------------------------------
# Reference data pools
# ---------------------------------------------------------------------------

INDIAN_CITIES = [
    ("Mumbai", 19.0760, 72.8777), ("Delhi", 28.7041, 77.1025),
    ("Bengaluru", 12.9716, 77.5946), ("Hyderabad", 17.3850, 78.4867),
    ("Chennai", 13.0827, 80.2707), ("Kolkata", 22.5726, 88.3639),
    ("Pune", 18.5204, 73.8567), ("Ahmedabad", 23.0225, 72.5714),
    ("Jaipur", 26.9124, 75.7873), ("Lucknow", 26.8467, 80.9462),
    ("Shimla", 31.1048, 77.1734), ("Kochi", 9.9312, 76.2673),
    ("Chandigarh", 30.7333, 76.7794), ("Indore", 22.7196, 75.8577),
]

CARD_BINS = {
    "HDFC": ["481234", "481567", "481890"],
    "ICICI": ["414709", "414788", "414921"],
    "SBI": ["402312", "402455", "402678"],
    "AXIS": ["521345", "521678", "521901"],
    "KOTAK": ["556012", "556234", "556456"],
}
ALL_BINS = [b for bins in CARD_BINS.values() for b in bins]

MERCHANT_CATEGORIES = [
    "electronics", "fashion", "grocery", "food_delivery", "travel",
    "subscription_saas", "gaming", "pharmacy", "home_goods", "education",
]

PAYMENT_METHODS = ["upi", "card", "netbanking", "wallet"]

fake = Faker("en_IN")


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Transaction:
    txn_id: str
    timestamp: datetime
    merchant_id: str
    merchant_category: str
    customer_id: str
    amount: float
    payment_method: str
    card_bin: Optional[str]
    device_id: str
    ip_address: str
    city: str
    lat: float
    lon: float
    status: str  # success, failed
    # ground truth (never fed to the detection system, only used for scoring)
    is_fraud: bool = False
    fraud_type: Optional[str] = None
    ring_id: Optional[str] = None
    ambiguous: bool = False  # genuinely hard case, low-signal on purpose


def _rand_ip(rng: random.Random) -> str:
    return f"{rng.randint(1,223)}.{rng.randint(0,255)}.{rng.randint(0,255)}.{rng.randint(1,254)}"


def _rand_device(rng: random.Random) -> str:
    return f"dev_{rng.randint(10**7, 10**8 - 1)}"


def _pick_city(rng: random.Random):
    return rng.choice(INDIAN_CITIES)


def _jitter_latlon(lat, lon, rng: random.Random, spread=0.05):
    return lat + rng.uniform(-spread, spread), lon + rng.uniform(-spread, spread)


class TransactionFactory:
    """Builds pools of merchants/customers and emits legitimate transactions."""

    def __init__(self, rng: random.Random, n_merchants=25, n_customers=300):
        self.rng = rng
        self.merchants = [
            {
                "merchant_id": f"m_{i:03d}",
                "category": rng.choice(MERCHANT_CATEGORIES),
                "home_city": _pick_city(rng),
            }
            for i in range(n_merchants)
        ]
        self.customers = []
        for i in range(n_customers):
            city = _pick_city(rng)
            self.customers.append({
                "customer_id": f"c_{i:04d}",
                "home_city": city,
                "device_id": _rand_device(rng),
                "ip_address": _rand_ip(rng),
                "card_bin": rng.choice(ALL_BINS),
                "avg_amount": rng.uniform(200, 5000),
            })

    def legit_transaction(self, ts: datetime) -> Transaction:
        rng = self.rng
        cust = rng.choice(self.customers)
        merch = rng.choice(self.merchants)
        city, lat, lon = cust["home_city"]
        lat, lon = _jitter_latlon(lat, lon, rng)
        amount = max(50, round(rng.gauss(cust["avg_amount"], cust["avg_amount"] * 0.3), 2))
        return Transaction(
            txn_id=str(uuid.uuid4()),
            timestamp=ts,
            merchant_id=merch["merchant_id"],
            merchant_category=merch["category"],
            customer_id=cust["customer_id"],
            amount=amount,
            payment_method=rng.choice(PAYMENT_METHODS),
            card_bin=cust["card_bin"] if rng.random() > 0.3 else None,
            device_id=cust["device_id"],
            ip_address=cust["ip_address"],
            city=city, lat=lat, lon=lon,
            status="success" if rng.random() > 0.04 else "failed",
        )


# ---------------------------------------------------------------------------
# Abuse pattern injectors
# ---------------------------------------------------------------------------

def inject_device_ip_ring(rng: random.Random, factory: TransactionFactory,
                           start: datetime, ring_size=6, txn_per_member=3) -> list[Transaction]:
    """A cluster of distinct 'customers' funnel through the same device+IP."""
    shared_device = _rand_device(rng)
    shared_ip = _rand_ip(rng)
    merch = rng.choice(factory.merchants)
    city, lat, lon = merch["home_city"]
    ring_id = f"ring_{uuid.uuid4().hex[:8]}"
    txns = []
    for _ in range(ring_size):
        fake_customer_id = f"c_ring_{uuid.uuid4().hex[:6]}"
        for _ in range(txn_per_member):
            ts = start + timedelta(minutes=rng.uniform(0, 45))
            jlat, jlon = _jitter_latlon(lat, lon, rng, spread=0.01)
            txns.append(Transaction(
                txn_id=str(uuid.uuid4()), timestamp=ts,
                merchant_id=merch["merchant_id"], merchant_category=merch["category"],
                customer_id=fake_customer_id,
                amount=round(rng.uniform(300, 2500), 2),
                payment_method=rng.choice(["upi", "wallet"]),
                card_bin=None,
                device_id=shared_device, ip_address=shared_ip,
                city=city, lat=jlat, lon=jlon,
                status="success" if rng.random() > 0.15 else "failed",
                is_fraud=True, fraud_type="device_ip_ring", ring_id=ring_id,
            ))
    return txns


def inject_card_testing_burst(rng: random.Random, factory: TransactionFactory,
                               start: datetime, burst_size=12) -> list[Transaction]:
    """Rapid small-amount attempts across a card BIN family, mostly failing."""
    bin_family = rng.choice(list(CARD_BINS.values()))
    device = _rand_device(rng)
    ip = _rand_ip(rng)
    merch = rng.choice(factory.merchants)
    city, lat, lon = _pick_city(rng)
    ring_id = f"ring_{uuid.uuid4().hex[:8]}"
    txns = []
    for i in range(burst_size):
        ts = start + timedelta(seconds=rng.uniform(0, 180))
        txns.append(Transaction(
            txn_id=str(uuid.uuid4()), timestamp=ts,
            merchant_id=merch["merchant_id"], merchant_category=merch["category"],
            customer_id=f"c_cardtest_{uuid.uuid4().hex[:6]}",
            amount=round(rng.uniform(1, 50), 2),
            payment_method="card",
            card_bin=rng.choice(bin_family),
            device_id=device, ip_address=ip,
            city=city, lat=lat, lon=lon,
            status="success" if rng.random() > 0.85 else "failed",
            is_fraud=True, fraud_type="card_testing", ring_id=ring_id,
        ))
    return txns


def inject_geography_anomaly(rng: random.Random, factory: TransactionFactory,
                              start: datetime) -> list[Transaction]:
    """Same customer, two far-apart cities, impossible travel time."""
    cust = rng.choice(factory.customers)
    city1, lat1, lon1 = cust["home_city"]
    other_cities = [c for c in INDIAN_CITIES if c[0] != city1]
    city2, lat2, lon2 = rng.choice(other_cities)
    merch1 = rng.choice(factory.merchants)
    merch2 = rng.choice(factory.merchants)
    ring_id = f"ring_{uuid.uuid4().hex[:8]}"
    gap_minutes = rng.uniform(5, 40)  # too short to physically travel between cities
    t1 = start
    t2 = start + timedelta(minutes=gap_minutes)
    return [
        Transaction(
            txn_id=str(uuid.uuid4()), timestamp=t1,
            merchant_id=merch1["merchant_id"], merchant_category=merch1["category"],
            customer_id=cust["customer_id"], amount=round(rng.uniform(500, 3000), 2),
            payment_method="card", card_bin=cust["card_bin"],
            device_id=_rand_device(rng), ip_address=_rand_ip(rng),
            city=city1, lat=lat1, lon=lon1, status="success",
            is_fraud=True, fraud_type="geography_anomaly", ring_id=ring_id,
        ),
        Transaction(
            txn_id=str(uuid.uuid4()), timestamp=t2,
            merchant_id=merch2["merchant_id"], merchant_category=merch2["category"],
            customer_id=cust["customer_id"], amount=round(rng.uniform(500, 3000), 2),
            payment_method="card", card_bin=cust["card_bin"],
            device_id=_rand_device(rng), ip_address=_rand_ip(rng),
            city=city2, lat=lat2, lon=lon2, status="success",
            is_fraud=True, fraud_type="geography_anomaly", ring_id=ring_id,
        ),
    ]


def inject_slow_burn_ring(rng: random.Random, factory: TransactionFactory,
                           start: datetime, days=2, hits_per_day=4) -> list[Transaction]:
    """Low-intensity coordinated abuse spread across days -- evades short-window
    velocity checks, only visible against a rolling multi-day baseline."""
    shared_device = _rand_device(rng)
    merch = rng.choice(factory.merchants)
    city, lat, lon = merch["home_city"]
    ring_id = f"ring_{uuid.uuid4().hex[:8]}"
    txns = []
    for d in range(days):
        day_start = start + timedelta(days=d)
        for _ in range(hits_per_day):
            ts = day_start + timedelta(hours=rng.uniform(0, 23))
            jlat, jlon = _jitter_latlon(lat, lon, rng, spread=0.02)
            txns.append(Transaction(
                txn_id=str(uuid.uuid4()), timestamp=ts,
                merchant_id=merch["merchant_id"], merchant_category=merch["category"],
                customer_id=f"c_slowburn_{uuid.uuid4().hex[:6]}",
                amount=round(rng.uniform(400, 1800), 2),
                payment_method=rng.choice(["upi", "wallet"]),
                card_bin=None,
                device_id=shared_device, ip_address=_rand_ip(rng),
                city=city, lat=jlat, lon=jlon,
                status="success" if rng.random() > 0.1 else "failed",
                is_fraud=True, fraud_type="slow_burn_ring", ring_id=ring_id,
            ))
    return txns


def inject_legit_noise(rng: random.Random, factory: TransactionFactory,
                        start: datetime, group_size=4) -> list[Transaction]:
    """LEGITIMATE shared IP -- e.g. an office or a family on one home network.
    This must exist so the system can't win just by flagging every shared IP."""
    shared_ip = _rand_ip(rng)
    city, lat, lon = _pick_city(rng)
    txns = []
    real_customers = rng.sample(factory.customers, k=min(group_size, len(factory.customers)))
    for cust in real_customers:
        merch = rng.choice(factory.merchants)
        ts = start + timedelta(minutes=rng.uniform(0, 720))  # spread across the day, not bursty
        jlat, jlon = _jitter_latlon(lat, lon, rng)
        txns.append(Transaction(
            txn_id=str(uuid.uuid4()), timestamp=ts,
            merchant_id=merch["merchant_id"], merchant_category=merch["category"],
            customer_id=cust["customer_id"],
            amount=max(50, round(rng.gauss(cust["avg_amount"], cust["avg_amount"] * 0.3), 2)),
            payment_method=rng.choice(PAYMENT_METHODS),
            card_bin=cust["card_bin"],
            device_id=cust["device_id"],  # each still has their OWN device
            ip_address=shared_ip,  # but they share a network (home/office wifi)
            city=city, lat=jlat, lon=jlon,
            status="success" if rng.random() > 0.05 else "failed",
            is_fraud=False, fraud_type=None,
        ))
    return txns


def inject_ambiguous_case(rng: random.Random, factory: TransactionFactory,
                           start: datetime) -> list[Transaction]:
    """Genuinely hard: SOME suspicious signal, not enough to confidently resolve
    either way. This feeds the required 'insufficient evidence' output path."""
    cust = rng.choice(factory.customers)
    merch = rng.choice(factory.merchants)
    city, lat, lon = cust["home_city"]
    lat, lon = _jitter_latlon(lat, lon, rng, spread=0.15)  # a bit off, not clearly anomalous
    # slightly elevated amount, slightly odd hour, but nothing damning on its own
    ts = start.replace(hour=rng.choice([2, 3, 4]))
    txn = Transaction(
        txn_id=str(uuid.uuid4()), timestamp=ts,
        merchant_id=merch["merchant_id"], merchant_category=merch["category"],
        customer_id=cust["customer_id"],
        amount=round(cust["avg_amount"] * rng.uniform(2.0, 3.5), 2),  # elevated, not extreme
        payment_method=rng.choice(PAYMENT_METHODS),
        card_bin=cust["card_bin"],
        device_id=_rand_device(rng),  # new device -- could be a new phone, could be theft
        ip_address=_rand_ip(rng),
        city=city, lat=lat, lon=lon,
        status="success",
        is_fraud=rng.random() > 0.5,  # genuinely coin-flip in ground truth too
        fraud_type="ambiguous_signal" if rng.random() > 0.5 else None,
        ambiguous=True,
    )
    return [txn]


# ---------------------------------------------------------------------------
# Full dataset assembly
# ---------------------------------------------------------------------------

def generate_dataset(seed: int, n_baseline: int = 1400, base_date: str = "2026-08-10") -> pd.DataFrame:
    rng = random.Random(seed)
    factory = TransactionFactory(rng)
    start_date = datetime.fromisoformat(base_date)

    all_txns: list[Transaction] = []

    # 1. Clean legitimate baseline, spread across ~5 days
    for _ in range(n_baseline):
        ts = start_date + timedelta(
            days=rng.uniform(0, 5),
            hours=rng.uniform(0, 23),
            minutes=rng.uniform(0, 59),
        )
        all_txns.append(factory.legit_transaction(ts))

    # 2. Embedded abuse patterns -- enough instances to be statistically meaningful,
    #    not so many that detection becomes trivial
    for _ in range(5):
        t = start_date + timedelta(days=rng.uniform(0, 4), hours=rng.uniform(0, 23))
        all_txns += inject_device_ip_ring(rng, factory, t)

    for _ in range(4):
        t = start_date + timedelta(days=rng.uniform(0, 4), hours=rng.uniform(0, 23))
        all_txns += inject_card_testing_burst(rng, factory, t)

    for _ in range(4):
        t = start_date + timedelta(days=rng.uniform(0, 4), hours=rng.uniform(6, 20))
        all_txns += inject_geography_anomaly(rng, factory, t)

    for _ in range(3):
        t = start_date + timedelta(days=rng.uniform(0, 2))
        all_txns += inject_slow_burn_ring(rng, factory, t)

    # 3. Genuine noise -- legit shared infrastructure, must NOT be flaggable as fraud
    for _ in range(14):
        t = start_date + timedelta(days=rng.uniform(0, 5))
        all_txns += inject_legit_noise(rng, factory, t)

    # 4. Genuinely ambiguous cases -- system must be able to say "insufficient evidence"
    for _ in range(10):
        t = start_date + timedelta(days=rng.uniform(0, 5))
        all_txns += inject_ambiguous_case(rng, factory, t)

    rng.shuffle(all_txns)
    df = pd.DataFrame([asdict(t) for t in all_txns])
    df = df.sort_values("timestamp").reset_index(drop=True)
    return df


if __name__ == "__main__":
    import os
    os.makedirs("/home/claude/fraud-ring-investigator/data", exist_ok=True)

    dev_df = generate_dataset(seed=42, base_date="2026-08-10")
    held_out_df = generate_dataset(seed=999, base_date="2026-08-20")  # different seed AND different period

    dev_df.to_csv("/home/claude/fraud-ring-investigator/data/dev_set.csv", index=False)
    held_out_df.to_csv("/home/claude/fraud-ring-investigator/data/held_out_set.csv", index=False)

    print(f"DEV SET:       {len(dev_df)} records | fraud={dev_df.is_fraud.sum()} "
          f"({dev_df.is_fraud.mean()*100:.1f}%) | ambiguous={dev_df.ambiguous.sum()}")
    print(f"HELD-OUT SET:  {len(held_out_df)} records | fraud={held_out_df.is_fraud.sum()} "
          f"({held_out_df.is_fraud.mean()*100:.1f}%) | ambiguous={held_out_df.ambiguous.sum()}")
    print()
    print("Fraud type breakdown (dev set):")
    print(dev_df[dev_df.is_fraud].fraud_type.value_counts())
