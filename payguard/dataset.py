"""Turn simulated event streams into feature matrices, using the same state the live engine uses."""
from datetime import timedelta

import numpy as np

from .config import Config
from .engine import Engine
from .features import extract
from .models import SimChange
from .simulator import START

# A larger simulation than the default, with more fraud, so train and test periods both contain every scenario.
SIM_LARGE = dict(n_accounts=600, days=21, n_sim_swap=40, n_rapid=25, n_mule_bursts=12, n_reversal=30, n_fanout=25)
CALIB_DAY = 10          # days 0-9: train the forest
SPLIT_DAY = 14          # days 10-13: calibrate the percentile map; days 14-20: test


def collect_features(events, labels, cfg=None):
    """One pass through a rules-only engine. Returns X, y (0/1), scenario names, timestamps, rule scores.
    Features are computed BEFORE each transaction is committed, exactly as they are online."""
    cfg = cfg or Config()
    eng = Engine(cfg)
    X, y, scen, ts, rule_scores = [], [], [], [], []
    for ev in events:
        if isinstance(ev, SimChange):
            eng.record_sim_change(ev)
            continue
        acct = eng.accounts[ev.account_id]
        recip = eng.recipients[ev.recipient_id] if ev.recipient_id else None
        X.append(extract(ev, acct, recip, cfg))
        y.append(1 if ev.tx_id in labels else 0)
        scen.append(labels.get(ev.tx_id))
        ts.append(ev.timestamp)
        rule_scores.append(eng.score(ev).score)             # commits using the rule decision
    return np.array(X), np.array(y), scen, ts, np.array(rule_scores)


def split_time(days: int = SPLIT_DAY):
    return START + timedelta(days=days)
