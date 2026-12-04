"""Customer alert text and the rule for when a customer may approve a flagged transaction by replying.

Why approval is restricted: after a SIM swap the fraudster controls the phone number, so a reply of "1" proves nothing.
Blocking ("2") is always safe to accept; approving is only accepted for plain step-up cases with no SIM-change signal.
"""
from .models import Decision, ScoreResult, Transaction

_KIND = {"transfer": "transfer", "cash_out": "cash-out", "airtime": "airtime purchase"}
_SIM_RULES = {"SIM_SWAP_24H", "SIM_SWAP_72H", "CASHOUT_AFTER_SWAP"}


def mask(recipient_id) -> str:
    return f"{recipient_id[:4]}***" if recipient_id else "your airtime"


def can_self_approve(result: ScoreResult) -> bool:
    return result.decision == Decision.step_up and not any(h.rule in _SIM_RULES for h in result.reasons)


def build_message(tx: Transaction, result: ScoreResult) -> str:
    what = f"{_KIND[tx.tx_type.value]} of K{tx.amount:,.0f} to {mask(tx.recipient_id)}"
    if can_self_approve(result):
        return f"PayGuard: A {what} is awaiting your confirmation. Reply 1 to approve, 2 to block."
    verb = "was put on hold for your safety" if result.decision == Decision.hold else "needs extra verification"
    return (f"PayGuard: A {what} {verb}. Reply 2 if this was NOT you. "
            f"To release it, contact customer support with your ID.")
