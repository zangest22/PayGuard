from collections import defaultdict
from datetime import timedelta
from threading import Lock
from typing import Optional

from .config import Config
from .features import extract
from .models import Decision, RuleHit, ScoreResult, SimChange, Transaction, TxType
from .rules import RULES
from .state import AccountState, RecipientState

_KEEP = timedelta(hours=1)


def ml_weight(risk: float, cfg: Config) -> float:
    """Turn the model's percentile risk (0..1) into a rule-style weight.

    Zero below ml_floor, ramping to ml_max_weight at ml_full. ml_max_weight equals the step-up threshold,
    so the model alone can ask for extra confirmation but can never hold a transaction: only explainable
    rules can do that.
    """
    if risk <= cfg.ml_floor:
        return 0.0
    ramp = min(1.0, (risk - cfg.ml_floor) / (cfg.ml_full - cfg.ml_floor))
    return cfg.ml_max_weight * ramp


def _prune(dq, now):
    """Drop entries older than the retention window. Entries are tuples with the time first."""
    while dq and now - dq[0][0] > _KEEP:
        dq.popleft()


class Engine:
    """Scores transactions one at a time, in time order, keeping small in-memory state per account."""

    def __init__(self, config: Optional[Config] = None, anomaly_model=None):
        self.cfg = config or Config()
        self.anomaly_model = anomaly_model          # optional payguard.ml.AnomalyModel
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        self.accounts = defaultdict(AccountState)
        self.recipients = defaultdict(RecipientState)

    def record_sim_change(self, ev: SimChange) -> None:
        with self._lock:
            self.accounts[ev.account_id].last_sim_change = ev.timestamp

    def score(self, tx: Transaction, commit: bool = True) -> ScoreResult:
        with self._lock:
            acct = self.accounts[tx.account_id]
            recip = self.recipients[tx.recipient_id] if tx.recipient_id else None

            hits = [h for rule in RULES if (h := rule(tx, acct, recip, self.cfg))]

            ml_risk = None
            if self.anomaly_model is not None:
                x = extract(tx, acct, recip, self.cfg)
                ml_risk = round(self.anomaly_model.risk(x), 4)
                weight = ml_weight(ml_risk, self.cfg)
                if weight > 0:
                    hits.append(RuleHit(rule="ML_ANOMALY", weight=round(weight, 3),
                                        message=self.anomaly_model.explain(x, ml_risk)))

            score = round(min(1.0, sum(h.weight for h in hits)), 3)

            if score >= self.cfg.hold_threshold:
                decision = Decision.hold
            elif score >= self.cfg.step_up_threshold:
                decision = Decision.step_up
            else:
                decision = Decision.allow

            if commit:
                self._commit(tx, acct, recip, decision)

            return ScoreResult(tx_id=tx.tx_id, score=score, decision=decision, reasons=hits, ml_risk=ml_risk)

    def commit(self, tx: Transaction, decision: Decision) -> None:
        """Apply a transaction's effects to the state. Used after a successful database write, and on replay."""
        with self._lock:
            acct = self.accounts[tx.account_id]
            recip = self.recipients[tx.recipient_id] if tx.recipient_id else None
            self._commit(tx, acct, recip, decision)

    def _commit(self, tx: Transaction, acct: AccountState, recip: Optional[RecipientState],
                decision: Decision) -> None:
        # Velocity and context: always recorded, even for flagged attempts.
        to_new = bool(tx.recipient_id) and tx.recipient_id not in acct.known_recipients
        acct.recent_tx.append((tx.timestamp, to_new))
        _prune(acct.recent_tx, tx.timestamp)
        if tx.tx_type == TxType.cash_out:
            acct.cashout_times.append((tx.timestamp, tx.amount))
            _prune(acct.cashout_times, tx.timestamp)
        if tx.tx_type == TxType.transfer and tx.recipient_id:
            recip.senders.append((tx.timestamp, tx.account_id))
            _prune(recip.senders, tx.timestamp)
            credits = self.accounts[tx.recipient_id].recent_credits
            credits.append((tx.timestamp, tx.account_id, tx.amount))
            _prune(credits, tx.timestamp)

        # Behaviour profile: learned only from allowed transactions.
        if decision == Decision.allow:
            acct.mean_amount = (acct.mean_amount * acct.n + tx.amount) / (acct.n + 1)
            acct.n += 1
            if tx.recipient_id:
                acct.known_recipients.add(tx.recipient_id)
