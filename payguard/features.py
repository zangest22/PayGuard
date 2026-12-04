"""Features for the anomaly model, computed from the same state the rules use (before a transaction is committed).

The same function runs online (in the engine) and offline (training and evaluation), so they cannot drift apart.
"""
import math
from datetime import timedelta

from .config import Config
from .models import Transaction, TxType
from .state import AccountState, RecipientState

FEATURE_NAMES = [
    "log_amount", "amount_ratio", "to_new_recipient", "is_cash_out", "is_transfer", "hour_sin", "hour_cos",
    "hours_since_sim_change", "sim_changed_72h", "cashouts_last_10min", "cashout_value_ratio_60min",
    "recipient_fan_in_30min", "returns_recent_credit", "tx_count_last_10min", "new_recipients_last_30min",
    "cold_start",
]

# Plain-language names used in explanations.
_LABELS = {
    "log_amount": "the amount", "amount_ratio": "the amount compared with this account's usual",
    "to_new_recipient": "paying a new recipient", "is_cash_out": "cash-out", "is_transfer": "transfer",
    "hour_sin": "the time of day", "hour_cos": "the time of day",
    "hours_since_sim_change": "time since a SIM change", "sim_changed_72h": "a recent SIM change",
    "cashouts_last_10min": "cash-outs in the last 10 minutes",
    "cashout_value_ratio_60min": "total cashed out in the last hour",
    "recipient_fan_in_30min": "senders paying the same recipient", "returns_recent_credit": "returning money just received",
    "tx_count_last_10min": "transactions in the last 10 minutes",
    "new_recipients_last_30min": "new recipients paid in the last 30 minutes",
    "cold_start": "the account having little history",
}


def label(name: str) -> str:
    return _LABELS.get(name, name)


def extract(tx: Transaction, a: AccountState, r: RecipientState | None, cfg: Config) -> list[float]:
    now = tx.timestamp
    typical = max(1.0, a.typical_amount(cfg.default_typical_amount, cfg.min_history_for_profile))
    local_hour = (now.hour + now.minute / 60 + cfg.local_utc_offset_hours) % 24
    to_new = 1.0 if (tx.recipient_id and tx.recipient_id not in a.known_recipients) else 0.0

    if a.last_sim_change is not None and now >= a.last_sim_change:
        sim_hours = min(168.0, (now - a.last_sim_change).total_seconds() / 3600)
    else:
        sim_hours = 168.0

    cash_10 = sum(1 for t, _ in a.cashout_times if timedelta(0) <= now - t <= timedelta(minutes=10))
    cash_value = tx.amount if tx.tx_type == TxType.cash_out else 0.0
    cash_value += sum(amt for t, amt in a.cashout_times if timedelta(0) <= now - t <= timedelta(minutes=60))

    fan_in = 0
    if r is not None and tx.tx_type == TxType.transfer:
        fan_in = len({s for t, s in r.senders
                      if timedelta(0) <= now - t <= timedelta(minutes=30) and s != tx.account_id})

    returns = 0.0
    if tx.tx_type == TxType.transfer and tx.recipient_id:
        for t, sender, amount in a.recent_credits:
            if sender == tx.recipient_id and timedelta(0) <= now - t <= timedelta(minutes=30):
                returns = 1.0

    tx_10 = sum(1 for t, _ in a.recent_tx if timedelta(0) <= now - t <= timedelta(minutes=10))
    new_30 = sum(1 for t, new in a.recent_tx if new and timedelta(0) <= now - t <= timedelta(minutes=30)) + to_new

    return [
        math.log1p(tx.amount), min(50.0, tx.amount / typical), to_new,
        1.0 if tx.tx_type == TxType.cash_out else 0.0, 1.0 if tx.tx_type == TxType.transfer else 0.0,
        math.sin(2 * math.pi * local_hour / 24), math.cos(2 * math.pi * local_hour / 24),
        sim_hours, 1.0 if sim_hours <= 72 else 0.0, float(cash_10), min(50.0, cash_value / typical),
        float(fan_in), returns, float(tx_10), float(new_30), 1.0 if a.n < cfg.min_history_for_profile else 0.0,
    ]
