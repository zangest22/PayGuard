from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

# Identifiers: short, plain characters only. Stops oversized payloads, log/SMS injection and odd Unicode look-alikes.
ID_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"
MAX_AMOUNT = 10_000_000          # ZMW; far above any real mobile-money limit, but finite


def _to_naive_utc(value: datetime) -> datetime:
    """Internally all timestamps are naive UTC so they can be compared safely."""
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


class TxType(str, Enum):
    transfer = "transfer"
    cash_out = "cash_out"
    airtime = "airtime"


class Decision(str, Enum):
    allow = "allow"
    step_up = "step_up"
    hold = "hold"


class Transaction(BaseModel):
    tx_id: str = Field(pattern=ID_PATTERN)
    account_id: str = Field(pattern=ID_PATTERN)                         # hashed MSISDN in production (see security.py)
    recipient_id: Optional[str] = Field(default=None, pattern=ID_PATTERN)  # another account, or an agent id
    tx_type: TxType
    amount: float = Field(gt=0, le=MAX_AMOUNT, allow_inf_nan=False)     # ZMW
    timestamp: datetime
    device_id: Optional[str] = Field(default=None, pattern=ID_PATTERN)

    @field_validator("timestamp")
    @classmethod
    def _normalise_ts(cls, v: datetime) -> datetime:
        return _to_naive_utc(v)


class SimChange(BaseModel):
    account_id: str = Field(pattern=ID_PATTERN)
    timestamp: datetime
    new_device_id: Optional[str] = Field(default=None, pattern=ID_PATTERN)

    @field_validator("timestamp")
    @classmethod
    def _normalise_ts(cls, v: datetime) -> datetime:
        return _to_naive_utc(v)


class RuleHit(BaseModel):
    rule: str
    weight: float
    message: str


class ScoreResult(BaseModel):
    tx_id: str
    score: float
    decision: Decision
    reasons: list[RuleHit]
    ml_risk: Optional[float] = None   # anomaly percentile (0..1) when a model is loaded
