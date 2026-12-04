from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class AccountState:
    # Behaviour profile, updated only from transactions that were allowed
    # (so fraud does not teach the system that fraud is normal).
    n: int = 0
    mean_amount: float = 0.0
    known_recipients: set = field(default_factory=set)

    # Velocity and context, updated from every attempt.
    last_sim_change: Optional[datetime] = None
    cashout_times: deque = field(default_factory=deque)     # (time, amount)
    recent_credits: deque = field(default_factory=deque)    # (time, sender_id, amount)
    recent_tx: deque = field(default_factory=deque)         # (time, to_new_recipient: bool), any transaction type

    def typical_amount(self, default: float, min_history: int) -> float:
        return self.mean_amount if self.n >= min_history else default


@dataclass
class RecipientState:
    senders: deque = field(default_factory=deque)           # (time, sender_id)
