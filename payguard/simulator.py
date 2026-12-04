"""Synthetic mobile money traffic with injected fraud scenarios.

All data is simulated. Real mobile money data is not available, so the patterns here are modelled on
publicly reported scam types. Results on this data show whether the rules catch the scenarios they were
designed for. They are NOT an estimate of real-world performance.
"""
import math
import random
from datetime import datetime, timedelta
from typing import Optional, Union

from .models import SimChange, Transaction, TxType

START = datetime(2026, 10, 1)
Event = Union[SimChange, Transaction]


def _hour_weights() -> list[float]:
    # Local-time activity: quiet at night, busy during the day.
    return [0.15 if h < 6 else (1.0 if 7 <= h <= 20 else 0.5) for h in range(24)]


def generate(n_accounts: int = 300, days: int = 14, seed: int = 7,
             n_sim_swap: int = 15, n_rapid: int = 10, n_mule_bursts: int = 5,
             n_reversal: int = 12, n_fanout: int = 10) -> tuple[list[Event], dict[str, str]]:
    """Return (events sorted by time, labels) where labels maps tx_id -> fraud scenario name."""
    rng = random.Random(seed)
    accounts = [f"acc_{i:04d}" for i in range(n_accounts)]
    median = {a: rng.uniform(50, 400) for a in accounts}
    contacts = {a: rng.sample([x for x in accounts if x != a], rng.randint(3, 8)) for a in accounts}

    events: list[tuple[datetime, int, Event]] = []
    labels: dict[str, str] = {}
    counter = [0]

    def next_id() -> str:
        counter[0] += 1
        return f"tx_{counter[0]:06d}"

    def add(ev: Event, label: Optional[str] = None) -> None:
        events.append((ev.timestamp, 0 if isinstance(ev, SimChange) else 1, ev))
        if label and isinstance(ev, Transaction):
            labels[ev.tx_id] = label

    def tx(acct, recipient, kind, amount, ts, device=None) -> Transaction:
        return Transaction(tx_id=next_id(), account_id=acct, recipient_id=recipient, tx_type=kind,
                           amount=round(amount, 2), timestamp=ts, device_id=device or f"dev_{acct}_0")

    hour_w = _hour_weights()

    # ---- Normal behaviour (including some legitimate "hard negatives") ----
    for a in accounts:
        for _ in range(rng.randint(10, 30)):
            day = rng.randrange(days)
            local_hour = rng.choices(range(24), weights=hour_w)[0]
            ts = START + timedelta(days=day, hours=local_hour - 2, minutes=rng.uniform(0, 60))
            kind = rng.choices([TxType.transfer, TxType.cash_out, TxType.airtime], weights=[55, 35, 10])[0]
            amount = max(5.0, rng.lognormvariate(math.log(median[a]), 0.6))
            recipient = None
            if kind == TxType.transfer:
                if rng.random() < 0.03:                      # legitimate large payment to a new person
                    amount *= rng.uniform(4, 8)
                    recipient = rng.choice(accounts)
                elif rng.random() < 0.08:                    # occasional new contact
                    recipient = rng.choice(accounts)
                else:
                    recipient = rng.choice(contacts[a])
                if recipient == a:
                    recipient = contacts[a][0]
            elif kind == TxType.cash_out:
                recipient = f"agent_{rng.randint(1, 20):02d}"
            add(tx(a, recipient, kind, amount, ts))

        if rng.random() < 0.05:                              # legitimate SIM replacement (lost phone)
            ts = START + timedelta(days=rng.randint(2, days - 1), hours=rng.uniform(0, 24))
            add(SimChange(account_id=a, timestamp=ts, new_device_id=f"dev_{a}_1"))

    def fraud_time() -> datetime:
        return START + timedelta(days=rng.randint(3, days - 2), hours=rng.uniform(0, 24))

    # ---- Fraud scenario 1: SIM swap followed by large cash-outs ----
    for _ in range(n_sim_swap):
        v = rng.choice(accounts)
        t0 = fraud_time()
        add(SimChange(account_id=v, timestamp=t0, new_device_id=f"dev_{v}_swap"))
        t = t0
        for _ in range(rng.randint(1, 3)):
            t += timedelta(minutes=rng.uniform(10, 45))
            amount = max(800.0, median[v] * rng.uniform(8, 20))
            add(tx(v, f"agent_{rng.randint(1, 20):02d}", TxType.cash_out, amount, t, f"dev_{v}_swap"), "sim_swap_cashout")

    # ---- Fraud scenario 2: account takeover draining via rapid cash-outs (no SIM signal) ----
    for _ in range(n_rapid):
        v = rng.choice(accounts)
        t = fraud_time()
        for _ in range(5):
            t += timedelta(minutes=rng.uniform(1, 2))
            add(tx(v, f"agent_{rng.randint(1, 20):02d}", TxType.cash_out, max(300.0, median[v] * rng.uniform(3, 6)), t),
                "rapid_cashout")

    # ---- Fraud scenario 3: mule account receiving from many victims at once ----
    for k in range(n_mule_bursts):
        mule = f"mule_{k:02d}"
        t0 = fraud_time()
        for v in rng.sample(accounts, 8):
            add(tx(v, mule, TxType.transfer, rng.uniform(300, 1500), t0 + timedelta(minutes=rng.uniform(0, 25))),
                "mule_burst")

    # ---- Fraud scenario 4: "wrong number" reversal scam ----
    for k in range(n_reversal):
        scammer = f"scam_{k:02d}"
        v = rng.choice(accounts)
        t0 = fraud_time()
        credit = rng.uniform(200, 800)
        add(tx(scammer, v, TxType.transfer, credit, t0))     # the bait looks like a normal transfer
        add(tx(v, scammer, TxType.transfer, credit * rng.uniform(0.9, 1.0),
               t0 + timedelta(minutes=rng.uniform(3, 15))), "reversal_scam")

    # ---- Fraud scenario 5: account takeover fan-out. A burst of ordinary-sized transfers to many NEW
    # recipients. No hand-written rule covers this one: it exists to test whether the ML layer generalises.
    for _ in range(n_fanout):
        v = rng.choice(accounts)
        t = fraud_time()
        for target in rng.sample([x for x in accounts if x != v], 7):
            t += timedelta(minutes=rng.uniform(1, 3))
            add(tx(v, target, TxType.transfer, median[v] * rng.uniform(0.8, 2.0), t), "takeover_fanout")

    events.sort(key=lambda e: (e[0], e[1]))
    return [e[2] for e in events], labels
