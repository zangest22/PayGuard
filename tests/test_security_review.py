"""Regression tests for the Sprint 5 security review findings (see SECURITY.md)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from payguard import audit
from payguard.api import create_app
from payguard.auth import create_api_key
from payguard.db import AuditRecord
from tests.test_ops import H, body, env, make_hold, make_step_up, warm_up  # noqa: F401  (fixtures)


@pytest.mark.parametrize("field,value", [
    ("tx_id", "x" * 65), ("account_id", "alice<script>"), ("account_id", "alice\nFAKE LOG LINE"),
    ("recipient_id", "bob bob"), ("amount", 1e12), ("amount", 0), ("amount", -5),
])
def test_malformed_or_oversized_input_is_rejected(env, field, value):
    _, client, k = env
    b = body("t1")
    b[field] = value
    assert client.post("/transactions/score", headers=H(k["provider"]), json=b).status_code == 422


def test_far_future_timestamps_are_rejected(env):
    _, client, k = env
    r = client.post("/transactions/score", headers=H(k["provider"]), json=body("f1", ts="2099-01-01T00:00:00Z"))
    assert r.status_code == 422
    r = client.post("/events/sim-change", headers=H(k["provider"]), json={"account_id": "a", "timestamp": "2099-01-01T00:00:00Z"})
    assert r.status_code == 422


def test_reused_tx_id_with_different_details_is_refused_not_answered_from_cache(env):
    _, client, k = env
    p = H(k["provider"])
    first = client.post("/transactions/score", headers=p, json=body("dup", amount=100)).json()
    assert client.post("/transactions/score", headers=p, json=body("dup", amount=100)).json() == first   # true retry
    assert client.post("/transactions/score", headers=p, json=body("dup", amount=9000)).status_code == 409


def test_analyst_cannot_resolve_a_case_another_analyst_is_reviewing(env):
    app, client, k = env
    with app.state.session_factory() as db:
        _, other = create_api_key(db, "analyst-2", "analyst", actor="test")
        db.commit()
    make_hold(client, k["provider"])
    case = client.get("/cases", headers=H(k["analyst"])).json()[0]
    assert client.post(f"/cases/{case['id']}/claim", headers=H(k["analyst"])).status_code == 200
    r = client.post(f"/cases/{case['id']}/resolve", headers=H(other), json={"outcome": "false_positive"})
    assert r.status_code == 409
    # the reviewer and an admin can
    assert client.post(f"/cases/{case['id']}/resolve", headers=H(k["admin"]), json={"outcome": "confirmed_fraud"}).status_code == 200


def test_alert_reply_must_come_from_the_account_it_was_sent_to(env):
    _, client, k = env
    make_step_up(client, k["provider"])
    alert = client.get("/alerts", headers=H(k["analyst"])).json()[0]
    wrong = client.post(f"/alerts/{alert['id']}/respond", headers=H(k["provider"]), json={"reply": "1", "account_id": "mallory"})
    assert wrong.status_code == 404                                          # indistinguishable from a missing alert
    assert client.get("/alerts", headers=H(k["analyst"])).json()[0]["status"] == "pending"


def test_security_headers(env):
    _, client, k = env
    h = client.get("/me", headers=H(k["analyst"])).headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["cache-control"] == "no-store" and h["referrer-policy"] == "no-referrer"


def test_docs_are_off_in_production(monkeypatch):
    monkeypatch.setenv("PAYGUARD_ENV", "production")
    monkeypatch.setenv("PAYGUARD_HASH_SECRET", "s" * 40)
    with TestClient(create_app(database_url="sqlite://")) as client:
        assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_default_hash_secret_refused_in_production(monkeypatch):
    from payguard.security import hash_msisdn
    monkeypatch.setenv("PAYGUARD_ENV", "production")
    monkeypatch.delenv("PAYGUARD_HASH_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        hash_msisdn("+260971234567")
    monkeypatch.setenv("PAYGUARD_HASH_SECRET", "short")
    with pytest.raises(RuntimeError):
        hash_msisdn("+260971234567")


def test_audit_checkpoint_detects_deleted_newest_entries(env):
    app, client, k = env
    make_hold(client, k["provider"])
    with app.state.session_factory() as db:
        v = audit.verify(db)
        checkpoint = (v["entries"], v["head_hash"])
        assert audit.verify(db, checkpoint)["ok"]
        newest = db.scalars(select(AuditRecord.id).order_by(AuditRecord.id.desc()).limit(1)).first()
        db.execute(delete(AuditRecord).where(AuditRecord.id == newest))         # attacker trims the tail
        db.commit()
        assert audit.verify(db)["ok"]                                           # the chain alone can't tell...
        assert not audit.verify(db, checkpoint)["ok"]                           # ...the external checkpoint can
