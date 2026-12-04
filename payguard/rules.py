"""Explainable fraud rules. Each rule returns a RuleHit (with a human-readable reason) or None."""
from datetime import timedelta
from typing import Callable, Optional

from .config import Config
from .models import RuleHit, Transaction, TxType
from .state import AccountState, RecipientState

Rule = Callable[[Transaction, AccountState, Optional[RecipientState], Config], Optional[RuleHit]]


def _typical(tx: Transaction, a: AccountState, cfg: Config) -> float:
    return a.typical_amount(cfg.default_typical_amount, cfg.min_history_for_profile)


def sim_swap_recent(tx, a, r, cfg):
    """SIM-swap indicator: the SIM or device changed shortly before this transaction."""
    if a.last_sim_change is None:
        return None
    age = tx.timestamp - a.last_sim_change
    if age < timedelta(0):
        return None
    if age <= timedelta(hours=cfg.sim_swap_strong_hours):
        return RuleHit(rule="SIM_SWAP_24H", weight=0.30,
                       message=f"SIM was changed {int(age.total_seconds() // 60)} minutes ago")
    if age <= timedelta(hours=cfg.sim_swap_weak_hours):
        return RuleHit(rule="SIM_SWAP_72H", weight=0.15,
                       message=f"SIM was changed {int(age.total_seconds() // 3600)} hours ago")
    return None


def cashout_after_swap(tx, a, r, cfg):
    """Large cash-out soon after a SIM change: the classic account-takeover pattern."""
    if tx.tx_type != TxType.cash_out or a.last_sim_change is None:
        return None
    age = tx.timestamp - a.last_sim_change
    if not (timedelta(0) <= age <= timedelta(hours=cfg.sim_swap_weak_hours)):
        return None
    limit = max(cfg.large_cashout_min, 3 * _typical(tx, a, cfg))
    if tx.amount >= limit:
        return RuleHit(rule="CASHOUT_AFTER_SWAP", weight=0.40,
                       message=f"Large cash-out of K{tx.amount:,.0f} after a SIM change")
    return None


def rapid_cashout(tx, a, r, cfg):
    """Several cash-outs in a short window (draining the wallet)."""
    if tx.tx_type != TxType.cash_out:
        return None
    window = timedelta(minutes=cfg.rapid_cashout_window_min)
    prior = sum(1 for t, _ in a.cashout_times if timedelta(0) <= tx.timestamp - t <= window)
    if prior + 1 >= cfg.rapid_cashout_count:
        return RuleHit(rule="RAPID_CASHOUT", weight=0.30,
                       message=f"{prior + 1} cash-outs within {cfg.rapid_cashout_window_min} minutes")
    return None


def cashout_value_burst(tx, a, r, cfg):
    """Total cash-out value in the last hour is far above what this account normally moves."""
    if tx.tx_type != TxType.cash_out:
        return None
    window = timedelta(minutes=cfg.cashout_value_window_min)
    total = tx.amount + sum(amt for t, amt in a.cashout_times if timedelta(0) <= tx.timestamp - t <= window)
    limit = max(cfg.cashout_value_min, cfg.cashout_value_multiple * _typical(tx, a, cfg))
    if total >= limit and total > tx.amount:   # needs earlier cash-outs, so a single big one is not double-counted
        return RuleHit(rule="CASHOUT_VALUE_BURST", weight=0.20,
                       message=f"K{total:,.0f} cashed out within {cfg.cashout_value_window_min} minutes")
    return None


def new_recipient_large(tx, a, r, cfg):
    """Large transfer to someone this account has never paid before."""
    if tx.tx_type != TxType.transfer or not tx.recipient_id or tx.recipient_id in a.known_recipients:
        return None
    typical = _typical(tx, a, cfg)
    if tx.amount >= cfg.new_recipient_multiple * typical and tx.amount >= cfg.new_recipient_min_amount:
        return RuleHit(rule="NEW_RECIPIENT_LARGE", weight=0.20,
                       message=f"K{tx.amount:,.0f} to a new recipient ({tx.amount / typical:.1f}x the usual amount)")
    return None


def amount_anomaly(tx, a, r, cfg):
    """Amount far above this account's normal behaviour."""
    typical = _typical(tx, a, cfg)
    if tx.amount >= cfg.anomaly_multiple * typical and tx.amount >= cfg.anomaly_min_amount:
        return RuleHit(rule="AMOUNT_ANOMALY", weight=0.15,
                       message=f"Amount is {tx.amount / typical:.1f}x this account's usual amount")
    return None


def mule_fan_in(tx, a, r, cfg):
    """Many different senders paying one new recipient in a short window (mule account)."""
    if tx.tx_type != TxType.transfer or r is None or tx.recipient_id in a.known_recipients:
        return None
    window = timedelta(minutes=cfg.mule_window_min)
    others = {s for t, s in r.senders if timedelta(0) <= tx.timestamp - t <= window and s != tx.account_id}
    if len(others) >= cfg.mule_distinct_senders:
        return RuleHit(rule="MULE_FAN_IN", weight=0.40,
                       message=f"Recipient received money from {len(others) + 1} different senders "
                               f"in {cfg.mule_window_min} minutes")
    return None


def return_of_recent_credit(tx, a, r, cfg):
    """'Wrong number' scam: sending back money that just arrived from a stranger."""
    if tx.tx_type != TxType.transfer or not tx.recipient_id or tx.recipient_id in a.known_recipients:
        return None
    window = timedelta(minutes=cfg.reversal_window_min)
    for t, sender, amount in a.recent_credits:
        if (sender == tx.recipient_id and timedelta(0) <= tx.timestamp - t <= window
                and tx.amount >= cfg.reversal_fraction * amount):
            return RuleHit(rule="RETURN_OF_RECENT_CREDIT", weight=0.50,
                           message="Sending back money that just arrived from an unknown sender")
    return None


def odd_hour(tx, a, r, cfg):
    """Very small signal: transactions in the middle of the night (local time)."""
    local_hour = (tx.timestamp.hour + cfg.local_utc_offset_hours) % 24
    if local_hour < 5:
        return RuleHit(rule="ODD_HOUR", weight=0.05, message=f"Transaction at {local_hour:02d}:00 local time")
    return None


RULES: list[Rule] = [
    sim_swap_recent, cashout_after_swap, rapid_cashout, cashout_value_burst, new_recipient_large,
    amount_anomaly, mule_fan_in, return_of_recent_credit, odd_hour,
]
