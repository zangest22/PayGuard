import json
import os
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import audit
from .alerts import build_message, can_self_approve
from .auth import Principal, create_api_key, require
from .config import Config
from .db import (AlertRecord, ApiKeyRecord, AuditRecord, Base, CaseRecord, SimChangeRecord, TransactionRecord, make_engine,
                 make_session_factory, replay_into)
from .engine import Engine
from .models import Decision, RuleHit, ScoreResult, SimChange, Transaction
from .ml import AnomalyModel
from .ratelimit import SlidingWindowLimiter
from .security import is_production
from .routes_ops import register_ops


class TransactionOut(BaseModel):
    tx_id: str
    account_id: str
    recipient_id: Optional[str]
    tx_type: str
    amount: float
    timestamp: datetime
    score: float
    decision: Decision
    reasons: list[RuleHit]


class CreateKey(BaseModel):
    name: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    role: Literal["provider", "analyst", "admin"]


def _reasons(rec: TransactionRecord) -> list[RuleHit]:
    return [RuleHit(**r) for r in json.loads(rec.reasons_json)]


def _to_result(rec: TransactionRecord) -> ScoreResult:
    return ScoreResult(tx_id=rec.tx_id, score=rec.score, decision=Decision(rec.decision), reasons=_reasons(rec))


def _to_out(rec: TransactionRecord) -> TransactionOut:
    return TransactionOut(tx_id=rec.tx_id, account_id=rec.account_id, recipient_id=rec.recipient_id,
                          tx_type=rec.tx_type, amount=rec.amount, timestamp=rec.timestamp, score=rec.score,
                          decision=Decision(rec.decision), reasons=_reasons(rec))


def create_app(database_url: Optional[str] = None, rate_limit_per_min: Optional[int] = None,
               auth_fail_limit: Optional[int] = None, config: Optional[Config] = None,
               anomaly_model: Optional[AnomalyModel] = None, model_path: Optional[str] = None) -> FastAPI:
    database_url = database_url or os.environ.get("DATABASE_URL", "sqlite:///./payguard.db")
    rate = rate_limit_per_min or int(os.environ.get("PAYGUARD_RATE_LIMIT_PER_MIN", "120"))
    fail_limit = auth_fail_limit or int(os.environ.get("PAYGUARD_AUTH_FAIL_LIMIT", "10"))

    db_engine = make_engine(database_url)

    # Optional ML layer: pass a model, or set PAYGUARD_MODEL (and PAYGUARD_MODEL_SHA256 to pin the file).
    model_path = model_path or os.environ.get("PAYGUARD_MODEL")
    if anomaly_model is None and model_path:
        anomaly_model = AnomalyModel.load(model_path, os.environ.get("PAYGUARD_MODEL_SHA256"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(db_engine)
        with app.state.session_factory() as db:
            replay_into(app.state.engine, db)
        yield

    production = is_production()
    max_future = timedelta(hours=float(os.environ.get("PAYGUARD_MAX_FUTURE_HOURS", "24")))
    app = FastAPI(title="PayGuard", version="0.6.0", lifespan=lifespan,
                  docs_url=None if production else "/docs", redoc_url=None,
                  openapi_url=None if production else "/openapi.json",
                  description="Real-time mobile money fraud scoring prototype (synthetic data only). "
                              "Send the API key in the X-API-Key header.")
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")                    # no clickjacking of the dashboard
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith("/app"):
            # Only our own scripts and styles; the API key in sessionStorage is the main thing XSS would steal.
            h.setdefault("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        elif not request.url.path.startswith("/docs"):
            h.setdefault("Cache-Control", "no-store")                # fraud data must not sit in shared caches
        return response

    def check_not_future(ts: datetime) -> None:
        # A far-future timestamp would poison the per-account time windows for every later transaction.
        if max_future.total_seconds() > 0 and ts > datetime.now(timezone.utc).replace(tzinfo=None) + max_future:
            raise HTTPException(422, "timestamp is too far in the future")

    st = app.state
    st.engine = Engine(config, anomaly_model=anomaly_model)
    st.session_factory = make_session_factory(db_engine)
    st.write_lock = Lock()                       # serialises writes so scoring state and the audit chain stay consistent
    st.limiter = SlidingWindowLimiter(rate, 60.0)
    st.fail_limiter = SlidingWindowLimiter(fail_limit, 60.0)

    # ---------------------------------------------------------------- public
    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/me")
    def me(who: Principal = Depends(require("provider", "analyst"))) -> dict:
        """Who this key belongs to. The web dashboard uses it to check a key at sign-in."""
        return {"name": who.name, "role": who.role}

    # ---------------------------------------------------------------- provider
    @app.post("/transactions/score", response_model=ScoreResult)
    def score_transaction(tx: Transaction, request: Request,
                          who: Principal = Depends(require("provider"))) -> ScoreResult:
        """Score one transaction. Re-sending the same tx_id returns the stored result (idempotent).
        Send transactions in time order per account."""
        check_not_future(tx.timestamp)
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            existing = db.get(TransactionRecord, tx.tx_id)
            if existing:
                same = (existing.account_id, existing.recipient_id, existing.tx_type, round(existing.amount, 2),
                        existing.timestamp) == (tx.account_id, tx.recipient_id, tx.tx_type.value, round(tx.amount, 2),
                                                tx.timestamp)
                if not same:   # a reused id with different details is a bug or a replay attempt: never return the old verdict
                    audit.append(db, who.name, "tx_id_conflict", {"tx_id": tx.tx_id})
                    db.commit()
                    raise HTTPException(409, "tx_id already used for a different transaction")
                return _to_result(existing)

            result = s.engine.score(tx, commit=False)
            db.add(TransactionRecord(
                tx_id=tx.tx_id, account_id=tx.account_id, recipient_id=tx.recipient_id, tx_type=tx.tx_type.value,
                amount=tx.amount, timestamp=tx.timestamp, device_id=tx.device_id, score=result.score,
                decision=result.decision.value, reasons_json=json.dumps([h.model_dump() for h in result.reasons])))
            if result.decision != Decision.allow:
                audit.append(db, who.name, "tx_flagged", {
                    "tx_id": tx.tx_id, "decision": result.decision.value, "score": result.score,
                    "rules": [h.rule for h in result.reasons]})
                db.add(CaseRecord(tx_id=tx.tx_id, status="open",
                                  priority="high" if result.decision == Decision.hold else "medium"))
                db.add(AlertRecord(tx_id=tx.tx_id, account_id=tx.account_id, channel="sms", status="pending",
                                   message=build_message(tx, result), can_self_approve=can_self_approve(result)))
            db.commit()
            s.engine.commit(tx, result.decision)     # state changes only after the database write succeeded
            return result

    @app.post("/events/sim-change")
    def sim_change(ev: SimChange, request: Request, who: Principal = Depends(require("provider"))) -> dict:
        """The provider reports that an account's SIM or device changed."""
        check_not_future(ev.timestamp)
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            db.add(SimChangeRecord(account_id=ev.account_id, timestamp=ev.timestamp, new_device_id=ev.new_device_id))
            audit.append(db, who.name, "sim_change", {"account_id": ev.account_id, "at": ev.timestamp.isoformat()})
            db.commit()
            s.engine.record_sim_change(ev)
        return {"status": "recorded"}

    # ---------------------------------------------------------------- analyst
    @app.get("/transactions", response_model=list[TransactionOut])
    def list_transactions(request: Request, decision: Optional[Decision] = None, flagged: bool = False,
                          account_id: Optional[str] = None,
                          limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                          _: Principal = Depends(require("analyst"))) -> list[TransactionOut]:
        q = select(TransactionRecord).order_by(TransactionRecord.timestamp.desc())
        if decision:
            q = q.where(TransactionRecord.decision == decision.value)
        elif flagged:                                   # step_up or hold, filtered in the database
            q = q.where(TransactionRecord.decision != Decision.allow.value)
        if account_id:
            q = q.where(TransactionRecord.account_id == account_id)
        with request.app.state.session_factory() as db:
            return [_to_out(r) for r in db.scalars(q.limit(limit).offset(offset))]

    @app.get("/transactions/{tx_id}", response_model=TransactionOut)
    def get_transaction(tx_id: str, request: Request, _: Principal = Depends(require("analyst"))) -> TransactionOut:
        with request.app.state.session_factory() as db:
            rec = db.get(TransactionRecord, tx_id)
            if not rec:
                raise HTTPException(404, "Transaction not found")
            return _to_out(rec)

    @app.get("/audit")
    def list_audit(request: Request, limit: int = Query(100, ge=1, le=500),
                   _: Principal = Depends(require("analyst"))) -> list[dict]:
        with request.app.state.session_factory() as db:
            rows = db.scalars(select(AuditRecord).order_by(AuditRecord.id.desc()).limit(limit))
            return [{"id": r.id, "ts": r.ts, "actor": r.actor, "action": r.action,
                     "detail": json.loads(r.detail), "hash": r.hash} for r in rows]

    # ---------------------------------------------------------------- admin
    @app.get("/audit/verify")
    def verify_audit(request: Request, _: Principal = Depends(require("admin"))) -> dict:
        with request.app.state.session_factory() as db:
            return audit.verify(db)

    @app.post("/admin/keys", status_code=201)
    def create_key(body: CreateKey, request: Request, who: Principal = Depends(require("admin"))) -> dict:
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            if db.scalars(select(ApiKeyRecord).where(ApiKeyRecord.name == body.name)).first():
                raise HTTPException(409, "A key with this name already exists")
            rec, key = create_api_key(db, body.name, body.role, actor=who.name)
            db.commit()
            return {"id": rec.id, "name": rec.name, "role": rec.role, "api_key": key,
                    "note": "Store this key now. It cannot be shown again."}

    @app.get("/admin/keys")
    def list_keys(request: Request, _: Principal = Depends(require("admin"))) -> list[dict]:
        with request.app.state.session_factory() as db:
            return [{"id": k.id, "name": k.name, "role": k.role, "prefix": k.key_prefix, "active": k.active}
                    for k in db.scalars(select(ApiKeyRecord).order_by(ApiKeyRecord.id))]

    @app.post("/admin/keys/{key_id}/revoke")
    def revoke_key(key_id: int, request: Request, who: Principal = Depends(require("admin"))) -> dict:
        s = request.app.state
        with s.write_lock, s.session_factory() as db:
            rec = db.get(ApiKeyRecord, key_id)
            if not rec:
                raise HTTPException(404, "Key not found")
            if rec.role == "admin" and rec.active:
                active_admins = db.scalar(select(func.count()).select_from(ApiKeyRecord)
                                          .where(ApiKeyRecord.role == "admin", ApiKeyRecord.active.is_(True)))
                if active_admins <= 1:
                    raise HTTPException(409, "Cannot revoke the last active admin key")
            rec.active = False
            audit.append(db, who.name, "key_revoked", {"key_id": rec.id, "name": rec.name})
            db.commit()
        return {"status": "revoked"}

    register_ops(app)

    # The React dashboard (web/), once built with `npm run build`, is served from the same address at /app.
    web_dist = Path(__file__).resolve().parent.parent / "web" / "dist"
    if web_dist.is_dir():
        app.mount("/app", StaticFiles(directory=web_dist, html=True), name="web")

        @app.get("/", include_in_schema=False)
        def root():
            return RedirectResponse("/app/")
    return app


app = create_app()
