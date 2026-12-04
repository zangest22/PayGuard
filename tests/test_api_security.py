import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from payguard.api import create_app
from payguard.auth import create_api_key
from payguard.db import ApiKeyRecord


def new_key(app, name, role):
    with app.state.session_factory() as db:
        _, key = create_api_key(db, name, role, actor="test")
        db.commit()
    return key


def H(key):
    return {"X-API-Key": key}


def tx_body(tx_id, acct="alice", recipient="bob", kind="transfer", amount=100, ts="2026-10-08T10:00:00Z"):
    return {"tx_id": tx_id, "account_id": acct, "recipient_id": recipient, "tx_type": kind,
            "amount": amount, "timestamp": ts}


def warm_up(client, key, n=4):
    for i in range(n):
        r = client.post("/transactions/score", headers=H(key), json=tx_body(f"w{i}", ts=f"2026-10-08T10:0{i}:00Z"))
        assert r.status_code == 200 and r.json()["decision"] == "allow"


@pytest.fixture
def env():
    app = create_app(database_url="sqlite://", rate_limit_per_min=1000)
    with TestClient(app) as client:
        keys = {role: new_key(app, f"{role}-key", role) for role in ("provider", "analyst", "admin")}
        yield app, client, keys


# ------------------------------------------------------------------ authentication and roles
def test_health_is_public_but_everything_else_needs_a_key(env):
    _, client, _ = env
    assert client.get("/health").status_code == 200
    assert client.post("/transactions/score", json=tx_body("x")).status_code == 401
    assert client.get("/transactions").status_code == 401
    assert client.get("/transactions", headers=H("pg_not_a_real_key")).status_code == 401


def test_roles_are_enforced(env):
    _, client, keys = env
    assert client.post("/transactions/score", headers=H(keys["analyst"]), json=tx_body("a")).status_code == 403
    assert client.get("/transactions", headers=H(keys["provider"])).status_code == 403
    assert client.get("/audit/verify", headers=H(keys["analyst"])).status_code == 403
    assert client.post("/admin/keys", headers=H(keys["provider"]),
                       json={"name": "evil-key", "role": "admin"}).status_code == 403
    assert client.get("/audit/verify", headers=H(keys["admin"])).status_code == 200


def test_keys_are_stored_hashed(env):
    app, _, keys = env
    with app.state.session_factory() as db:
        rows = db.query(ApiKeyRecord).all()
    stored = {r.key_hash for r in rows} | {r.key_prefix + "x" for r in rows}
    assert all(k not in stored for k in keys.values())
    assert all(len(r.key_hash) == 64 for r in rows)


def test_admin_can_create_and_revoke_keys(env):
    _, client, keys = env
    r = client.post("/admin/keys", headers=H(keys["admin"]), json={"name": "zamtel-feed", "role": "provider"})
    assert r.status_code == 201
    new, new_id = r.json()["api_key"], r.json()["id"]
    assert client.post("/transactions/score", headers=H(new), json=tx_body("n1")).status_code == 200
    assert client.post("/admin/keys", headers=H(keys["admin"]),
                       json={"name": "zamtel-feed", "role": "provider"}).status_code == 409
    assert client.post(f"/admin/keys/{new_id}/revoke", headers=H(keys["admin"])).status_code == 200
    assert client.post("/transactions/score", headers=H(new), json=tx_body("n2")).status_code == 401
    listing = client.get("/admin/keys", headers=H(keys["admin"])).json()
    assert all("api_key" not in k and "key_hash" not in k for k in listing)


def test_cannot_revoke_last_admin(env):
    _, client, keys = env
    admin_id = next(k["id"] for k in client.get("/admin/keys", headers=H(keys["admin"])).json() if k["role"] == "admin")
    assert client.post(f"/admin/keys/{admin_id}/revoke", headers=H(keys["admin"])).status_code == 409


def test_brute_force_attempts_get_blocked():
    app = create_app(database_url="sqlite://", auth_fail_limit=5, rate_limit_per_min=1000)
    with TestClient(app) as client:
        good = new_key(app, "provider-key", "provider")
        codes = [client.get("/transactions", headers=H(f"pg_guess{i}")).status_code for i in range(5)]
        assert codes == [401] * 5
        blocked = client.post("/transactions/score", headers=H(good), json=tx_body("x"))
        assert blocked.status_code == 429 and "Retry-After" in blocked.headers


def test_rate_limit_returns_429_with_retry_after():
    app = create_app(database_url="sqlite://", rate_limit_per_min=3)
    with TestClient(app) as client:
        key = new_key(app, "provider-key", "provider")
        codes = [client.post("/transactions/score", headers=H(key), json=tx_body(f"r{i}")).status_code for i in range(4)]
        assert codes == [200, 200, 200, 429]
        r = client.post("/transactions/score", headers=H(key), json=tx_body("r9"))
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_invalid_payload_rejected(env):
    _, client, keys = env
    r = client.post("/transactions/score", headers=H(keys["provider"]), json=tx_body("bad", amount=-5))
    assert r.status_code == 422


# ------------------------------------------------------------------ scoring, storage, idempotency
def test_sim_swap_cashout_flow_is_stored_and_visible_to_analysts(env):
    _, client, keys = env
    p, a = keys["provider"], keys["analyst"]
    warm_up(client, p)
    assert client.post("/events/sim-change", headers=H(p),
                       json={"account_id": "alice", "timestamp": "2026-10-10T10:00:00Z"}).status_code == 200
    r = client.post("/transactions/score", headers=H(p),
                    json=tx_body("big", recipient="agent_01", kind="cash_out", amount=3000, ts="2026-10-10T10:20:00Z"))
    assert r.json()["decision"] == "hold"
    held = client.get("/transactions?decision=hold", headers=H(a)).json()
    assert [t["tx_id"] for t in held] == ["big"]
    assert any(x["rule"] == "CASHOUT_AFTER_SWAP" for x in held[0]["reasons"])
    assert client.get("/transactions/big", headers=H(a)).json()["decision"] == "hold"
    assert client.get("/transactions/nope", headers=H(a)).status_code == 404


def test_duplicate_tx_id_is_idempotent(env):
    app, client, keys = env
    p = keys["provider"]
    warm_up(client, p)
    n_before = app.state.engine.accounts["alice"].n
    first = client.post("/transactions/score", headers=H(p), json=tx_body("dup", ts="2026-10-09T10:00:00Z")).json()
    again = client.post("/transactions/score", headers=H(p), json=tx_body("dup", ts="2026-10-09T10:00:00Z")).json()
    assert first == again
    assert app.state.engine.accounts["alice"].n == n_before + 1     # counted once, not twice


def test_state_survives_restart_by_replaying_stored_events(tmp_path):
    url = f"sqlite:///{tmp_path / 'pg.db'}"
    app1 = create_app(database_url=url, rate_limit_per_min=1000)
    with TestClient(app1) as c1:
        key = new_key(app1, "provider-key", "provider")
        warm_up(c1, key)
        c1.post("/events/sim-change", headers=H(key), json={"account_id": "alice", "timestamp": "2026-10-10T10:00:00Z"})

    app2 = create_app(database_url=url, rate_limit_per_min=1000)       # "restart": new process, same database
    with TestClient(app2) as c2:
        assert app2.state.engine.accounts["alice"].n == 4
        r = c2.post("/transactions/score", headers=H(key),
                    json=tx_body("after", recipient="agent_01", kind="cash_out", amount=3000, ts="2026-10-10T10:30:00Z"))
        assert r.json()["decision"] == "hold"


# ------------------------------------------------------------------ audit log
def test_audit_chain_verifies_and_detects_tampering(env):
    app, client, keys = env
    p, adm = keys["provider"], keys["admin"]
    warm_up(client, p)
    client.post("/events/sim-change", headers=H(p), json={"account_id": "alice", "timestamp": "2026-10-10T10:00:00Z"})
    client.post("/transactions/score", headers=H(p),
                json=tx_body("big", recipient="agent_01", kind="cash_out", amount=3000, ts="2026-10-10T10:20:00Z"))

    ok = client.get("/audit/verify", headers=H(adm)).json()
    assert ok["ok"] is True and ok["entries"] >= 5 and ok["first_bad_id"] is None

    actions = [e["action"] for e in client.get("/audit", headers=H(keys["analyst"])).json()]
    assert {"key_created", "sim_change", "tx_flagged"} <= set(actions)

    with app.state.session_factory() as db:                    # an attacker edits history directly in the database
        db.execute(text("UPDATE audit_log SET detail = '{}' WHERE id = 2"))
        db.commit()
    bad = client.get("/audit/verify", headers=H(adm)).json()
    assert bad["ok"] is False and bad["first_bad_id"] == 2


def test_me_reports_name_and_role_and_rejects_bad_keys():
    from fastapi.testclient import TestClient
    from payguard.api import create_app
    from payguard.auth import create_api_key
    app = create_app(database_url="sqlite://", rate_limit_per_min=1000)
    with TestClient(app) as client:
        with app.state.session_factory() as db:
            _, key = create_api_key(db, "ana", "analyst", actor="test")
            db.commit()
        assert client.get("/me", headers={"X-API-Key": key}).json() == {"name": "ana", "role": "analyst"}
        assert client.get("/me", headers={"X-API-Key": "pg_wrong"}).status_code == 401
