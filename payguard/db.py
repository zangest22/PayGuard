"""Database layer. SQLite by default; set DATABASE_URL for PostgreSQL (see README)."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from .engine import Engine
from .models import Decision, SimChange, Transaction


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class TransactionRecord(Base):
    __tablename__ = "transactions"
    tx_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(128), index=True)
    recipient_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tx_type: Mapped[str] = mapped_column(String(16))
    amount: Mapped[float] = mapped_column(Float)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    device_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    score: Mapped[float] = mapped_column(Float)
    decision: Mapped[str] = mapped_column(String(16), index=True)
    reasons_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SimChangeRecord(Base):
    __tablename__ = "sim_changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(String(128), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    new_device_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApiKeyRecord(Base):
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)   # SHA-256 of the key; plaintext is never stored
    key_prefix: Mapped[str] = mapped_column(String(12))              # for identifying a key in lists
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CaseRecord(Base):
    """One review case per flagged transaction (created automatically)."""
    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tx_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    priority: Mapped[str] = mapped_column(String(8))                    # high (held) | medium (step-up)
    status: Mapped[str] = mapped_column(String(16), index=True)         # open | in_review | resolved
    outcome: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)   # confirmed_fraud | false_positive
    assigned_to: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AlertRecord(Base):
    """The simulated SMS/USSD message sent to the account holder about a flagged transaction."""
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tx_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    account_id: Mapped[str] = mapped_column(String(128), index=True)
    channel: Mapped[str] = mapped_column(String(8), default="sms")
    message: Mapped[str] = mapped_column(Text)
    can_self_approve: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), index=True)         # pending | approved | blocked
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AuditRecord(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(Text)            # canonical JSON string
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


def make_engine(url: str):
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool         # one shared in-memory database (tests)
    return create_engine(url, **kwargs)


def make_session_factory(db_engine) -> sessionmaker:
    return sessionmaker(db_engine, expire_on_commit=False)


def replay_into(engine: Engine, db: Session) -> int:
    """Rebuild the in-memory scoring state from stored events, using the decisions that were stored."""
    items = []
    for r in db.scalars(select(SimChangeRecord)):
        items.append((r.timestamp, 0, r.id, r))
    for r in db.scalars(select(TransactionRecord)):
        items.append((r.timestamp, 1, r.tx_id, r))
    items.sort(key=lambda x: (x[0], x[1], str(x[2])))
    for _, kind, _, r in items:
        if kind == 0:
            engine.record_sim_change(SimChange(account_id=r.account_id, timestamp=r.timestamp,
                                               new_device_id=r.new_device_id))
        else:
            engine.commit(Transaction(tx_id=r.tx_id, account_id=r.account_id, recipient_id=r.recipient_id,
                                      tx_type=r.tx_type, amount=r.amount, timestamp=r.timestamp,
                                      device_id=r.device_id), Decision(r.decision))
    return len(items)
