"""Operations endpoints used by the analyst dashboard: cases, customer alerts, mule suspects, summary stats.

Every state change is written to the hash-chained audit log, so who reviewed what is tamper-evident.
"""
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from . import audit
from .auth import Principal, require
from .db import AlertRecord, CaseRecord, TransactionRecord, utcnow
from .models import Decision, RuleHit


class CaseOut(BaseModel):
    id: int
    tx_id: str
    priority: str
    status: str
    outcome: Optional[str]
    assigned_to: Optional[str]
    note: Optional[str]
    created_at: datetime
    account_id: str
    recipient_id: Optional[str]
    tx_type: str
    amount: float
    tx_time: datetime
    score: float
    decision: Decision
    reasons: list[RuleHit]


class AlertOut(BaseModel):
    id: int
    tx_id: str
    account_id: str
    channel: str
    message: str
    can_self_approve: bool
    status: str
    created_at: datetime
    responded_at: Optional[datetime]


class ResolveBody(BaseModel):
    outcome: Literal["confirmed_fraud", "false_positive"]
    note: Optional[str] = Field(default=None, max_length=500)


class ReplyBody(BaseModel):
    reply: Literal["1", "2"]
    account_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")   # who the gateway says replied; must own the alert


class MuleSuspect(BaseModel):
    recipient_id: str
    new_senders: int                  # first-time payers in the whole window
    burst_senders: int                # most first-time payers inside any single burst_minutes span
    share_new_senders: float          # new senders / all senders in the window (high for mules, also for busy shops)
    total_amount: float
    first_seen: datetime
    last_seen: datetime
    flagged_payments: int
    unflagged_payments: int           # victims whose payment went through: the ones a one-at-a-time score missed
    unflagged_amount: float
    sender_ids: list[str]


def _append_note(rec: CaseRecord, text: str) -> None:
    rec.note = f"{rec.note} | {text}" if rec.note else text


def _case_out(c: CaseRecord, t: TransactionRecord) -> CaseOut:
    return CaseOut(id=c.id, tx_id=c.tx_id, priority=c.priority, status=c.status, outcome=c.outcome,
                   assigned_to=c.assigned_to, note=c.note, created_at=c.created_at, account_id=t.account_id,
                   recipient_id=t.recipient_id, tx_type=t.tx_type, amount=t.amount, tx_time=t.timestamp,
                   score=t.score, decision=Decision(t.decision),
                   reasons=[RuleHit(**r) for r in json.loads(t.reasons_json)])


def _max_distinct_in_span(events: list, minutes: int) -> int:
    """events: [(time, sender)] sorted by time. Most distinct senders inside any sliding span of `minutes`."""
    span, best, j, counts = timedelta(minutes=minutes), 0, 0, Counter()
    for t, sender in events:
        counts[sender] += 1
        while t - events[j][0] > span:
            counts[events[j][1]] -= 1
            if counts[events[j][1]] == 0:
                del counts[events[j][1]]
            j += 1
        best = max(best, len(counts))
    return best


def register_ops(app: FastAPI) -> None:
    # ------------------------------------------------------------------ cases
    @app.get("/cases", response_model=list[CaseOut])
    def list_cases(request: Request, status: Optional[Literal["open", "in_review", "resolved"]] = None,
                   limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                   _: Principal = Depends(require("analyst"))) -> list[CaseOut]:
        """Newest first, held (high priority) cases before step-up ones."""
        q = (select(CaseRecord, TransactionRecord).join(TransactionRecord, TransactionRecord.tx_id == CaseRecord.tx_id)
             .order_by(case((CaseRecord.priority == "high", 0), else_=1), CaseRecord.created_at.desc(), CaseRecord.id.desc()))
        if status:
            q = q.where(CaseRecord.status == status)
        with request.app.state.session_factory() as db:
            return [_case_out(c, t) for c, t in db.execute(q.limit(limit).offset(offset))]

    @app.post("/cases/{case_id}/claim", response_model=CaseOut)
    def claim_case(case_id: int, request: Request, who: Principal = Depends(require("analyst"))) -> CaseOut:
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            c = db.get(CaseRecord, case_id)
            if not c:
                raise HTTPException(404, "Case not found")
            if c.status != "open":
                raise HTTPException(409, f"Case is already {c.status}")
            c.status, c.assigned_to, c.updated_at = "in_review", who.name, utcnow()
            audit.append(db, who.name, "case_claimed", {"case_id": c.id, "tx_id": c.tx_id})
            db.commit()
            return _case_out(c, db.get(TransactionRecord, c.tx_id))

    @app.post("/cases/{case_id}/resolve", response_model=CaseOut)
    def resolve_case(case_id: int, body: ResolveBody, request: Request,
                     who: Principal = Depends(require("analyst"))) -> CaseOut:
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            c = db.get(CaseRecord, case_id)
            if not c:
                raise HTTPException(404, "Case not found")
            if c.status == "resolved":
                raise HTTPException(409, "Case is already resolved")
            if c.status == "in_review" and c.assigned_to != who.name and who.role != "admin":
                # someone else is working it: no silent overrides of a colleague's review
                raise HTTPException(409, f"Case is being reviewed by {c.assigned_to}")
            c.status, c.outcome, c.assigned_to, c.updated_at = "resolved", body.outcome, who.name, utcnow()
            if body.note:
                _append_note(c, body.note)
            audit.append(db, who.name, "case_resolved", {"case_id": c.id, "tx_id": c.tx_id, "outcome": body.outcome})
            db.commit()
            return _case_out(c, db.get(TransactionRecord, c.tx_id))

    # ------------------------------------------------------------------ alerts (simulated SMS / USSD)
    @app.get("/alerts", response_model=list[AlertOut])
    def list_alerts(request: Request, status: Optional[Literal["pending", "approved", "blocked"]] = None,
                    limit: int = Query(50, ge=1, le=500), _: Principal = Depends(require("analyst"))) -> list[AlertOut]:
        q = select(AlertRecord).order_by(AlertRecord.id.desc()).limit(limit)
        if status:
            q = q.where(AlertRecord.status == status)
        with request.app.state.session_factory() as db:
            return [AlertOut(id=a.id, tx_id=a.tx_id, account_id=a.account_id, channel=a.channel, message=a.message,
                             can_self_approve=a.can_self_approve, status=a.status, created_at=a.created_at,
                             responded_at=a.responded_at) for a in db.scalars(q)]

    @app.post("/alerts/{alert_id}/respond")
    def respond_to_alert(alert_id: int, body: ReplyBody, request: Request,
                         who: Principal = Depends(require("provider"))) -> dict:
        """The provider's SMS/USSD gateway relays the customer's reply here.
        "2" (block) is always accepted. "1" (approve) is accepted only for plain step-up alerts: after a SIM change
        the reply could come from a fraudster, so approval needs support verification instead."""
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            a = db.get(AlertRecord, alert_id)
            if not a:
                raise HTTPException(404, "Alert not found")
            if a.account_id != body.account_id:
                # The reply must come from the customer the alert was sent to. Same 404 as a missing alert,
                # so a caller cannot probe which alert ids belong to which accounts.
                audit.append(db, who.name, "alert_reply_wrong_account", {"alert_id": alert_id})
                db.commit()
                raise HTTPException(404, "Alert not found")
            if a.status != "pending":
                raise HTTPException(409, f"Alert already {a.status}")
            c = db.scalars(select(CaseRecord).where(CaseRecord.tx_id == a.tx_id)).first()

            if body.reply == "2":
                a.status, a.responded_at = "blocked", utcnow()
                if c and c.status != "resolved":
                    c.status, c.outcome, c.assigned_to, c.updated_at = "resolved", "confirmed_fraud", "customer-reply", utcnow()
                    _append_note(c, "Customer denied the transaction by reply")
                audit.append(db, who.name, "alert_blocked", {"alert_id": a.id, "tx_id": a.tx_id})
                db.commit()
                return {"status": "blocked", "message": "Thank you. The transaction has been blocked."}

            if not a.can_self_approve:
                audit.append(db, who.name, "alert_approval_refused", {"alert_id": a.id, "tx_id": a.tx_id})
                db.commit()
                return {"status": "pending",
                        "message": "This transaction needs verification by customer support before it can be released."}

            a.status, a.responded_at = "approved", utcnow()
            if c:
                _append_note(c, "Customer approved by reply (case left open for analyst review)")
            audit.append(db, who.name, "alert_approved", {"alert_id": a.id, "tx_id": a.tx_id})
            db.commit()
            return {"status": "approved", "message": "Thank you. The transaction has been approved."}

    # ------------------------------------------------------------------ retrospective mule detection
    @app.get("/mule-suspects", response_model=list[MuleSuspect])
    def mule_suspects(request: Request, hours: int = Query(24, ge=1, le=720), min_senders: int = Query(4, ge=2, le=100),
                      burst_minutes: int = Query(60, ge=1, le=1440),
                      _: Principal = Depends(require("analyst"))) -> list[MuleSuspect]:
        """Recipients that at least `min_senders` people paid for the first time within one `burst_minutes` span.

        The live rule can only flag the later payers; this looks back and finds the earlier victims too.
        The window ends at the newest stored transaction, so replayed or simulated data works.
        A busy shop also receives many first-time payers: check share_new_senders and the sender list before acting."""
        with request.app.state.session_factory() as db:
            ref = db.scalar(select(func.max(TransactionRecord.timestamp)))
            if ref is None:
                return []
            cutoff = ref - timedelta(hours=hours)
            in_window = db.execute(
                select(TransactionRecord.recipient_id, TransactionRecord.account_id, TransactionRecord.timestamp,
                       TransactionRecord.amount, TransactionRecord.decision)
                .where(TransactionRecord.tx_type == "transfer", TransactionRecord.recipient_id.is_not(None),
                       TransactionRecord.timestamp >= cutoff)).all()
            first_paid = {(a, r): t for a, r, t in db.execute(
                select(TransactionRecord.account_id, TransactionRecord.recipient_id, func.min(TransactionRecord.timestamp))
                .where(TransactionRecord.tx_type == "transfer", TransactionRecord.recipient_id.is_not(None))
                .group_by(TransactionRecord.account_id, TransactionRecord.recipient_id))}

        by_recipient = defaultdict(lambda: {"all": set(), "new": defaultdict(list)})
        for recipient, sender, ts, amount, decision in in_window:
            by_recipient[recipient]["all"].add(sender)
            if first_paid[(sender, recipient)] >= cutoff:          # this sender had never paid them before the window
                by_recipient[recipient]["new"][sender].append((ts, amount, decision))

        out = []
        for recipient, d in by_recipient.items():
            if len(d["new"]) < min_senders:
                continue
            first_payments = sorted((min(p[0] for p in plist), sender) for sender, plist in d["new"].items())
            burst = _max_distinct_in_span(first_payments, burst_minutes)
            if burst < min_senders:                        # first-time payers spread over days: ordinary popularity
                continue
            payments = [p for plist in d["new"].values() for p in plist]
            flagged = [p for p in payments if p[2] != "allow"]
            unflagged = [p for p in payments if p[2] == "allow"]
            out.append(MuleSuspect(
                recipient_id=recipient, new_senders=len(d["new"]), burst_senders=burst,
                share_new_senders=round(len(d["new"]) / len(d["all"]), 2),
                total_amount=round(sum(p[1] for p in payments), 2),
                first_seen=min(p[0] for p in payments), last_seen=max(p[0] for p in payments),
                flagged_payments=len(flagged), unflagged_payments=len(unflagged),
                unflagged_amount=round(sum(p[1] for p in unflagged), 2), sender_ids=sorted(d["new"])[:10]))
        out.sort(key=lambda m: (-m.burst_senders, -m.total_amount))
        return out

    # ------------------------------------------------------------------ summary numbers for the dashboard
    @app.get("/stats/summary")
    def stats_summary(request: Request, _: Principal = Depends(require("analyst"))) -> dict:
        with request.app.state.session_factory() as db:
            total = db.scalar(select(func.count()).select_from(TransactionRecord)) or 0
            by_decision = dict(db.execute(select(TransactionRecord.decision, func.count())
                                          .group_by(TransactionRecord.decision)).all())
            by_status = dict(db.execute(select(CaseRecord.status, func.count()).group_by(CaseRecord.status)).all())
            by_outcome = dict(db.execute(select(CaseRecord.outcome, func.count())
                                         .where(CaseRecord.outcome.is_not(None)).group_by(CaseRecord.outcome)).all())
            by_alert = dict(db.execute(select(AlertRecord.status, func.count()).group_by(AlertRecord.status)).all())
            flagged_rows = db.execute(select(TransactionRecord.timestamp, TransactionRecord.decision,
                                             TransactionRecord.reasons_json)
                                      .where(TransactionRecord.decision != "allow")
                                      .order_by(TransactionRecord.timestamp.desc()).limit(20000)).all()

        rules, per_day = Counter(), defaultdict(lambda: {"step_up": 0, "hold": 0})
        for ts, decision, reasons in flagged_rows:
            per_day[ts.date().isoformat()][decision] += 1
            rules.update(r["rule"] for r in json.loads(reasons))
        confirmed, false_pos = by_outcome.get("confirmed_fraud", 0), by_outcome.get("false_positive", 0)
        flagged = by_decision.get("step_up", 0) + by_decision.get("hold", 0)
        return {
            "total_transactions": total,
            "flagged": {"step_up": by_decision.get("step_up", 0), "hold": by_decision.get("hold", 0)},
            "flag_rate": round(flagged / total, 4) if total else 0.0,
            "cases": {"open": by_status.get("open", 0), "in_review": by_status.get("in_review", 0),
                      "resolved": by_status.get("resolved", 0)},
            "reviewed": {"confirmed_fraud": confirmed, "false_positive": false_pos},
            "reviewed_precision": round(confirmed / (confirmed + false_pos), 3) if confirmed + false_pos else None,
            "alerts": {k: by_alert.get(k, 0) for k in ("pending", "approved", "blocked")},
            "top_rules": [{"rule": r, "count": n} for r, n in rules.most_common(10)],
            "flagged_by_day": [{"day": d, **v} for d, v in sorted(per_day.items())],
        }
