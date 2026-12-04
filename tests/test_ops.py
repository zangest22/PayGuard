import pytest
from fastapi.testclient import TestClient

from payguard.api import create_app
from payguard.auth import create_api_key


def H(key):
    return {"X-API-Key": key}


def body(tx_id, acct="alice", recipient="bob", kind="transfer", amount=100, ts="2026-10-08T10:00:00Z"):
    return {"tx_id": tx_id, "account_id": acct, "recipient_id": recipient, "tx_type": kind, "amount": amount, "timestamp": ts}


@pytest.fixture
def env():
    app = create_app(database_url="sqlite://", rate_limit_per_min=100000)
    with TestClient(app) as client:
        keys = {}
        for role in ("provider", "analyst", "admin"):
            with app.state.session_factory() as db:
                _, keys[role] = create_api_key(db, f"{role}-key", role, actor="test")
                db.commit()
        yield app, client, keys


def warm_up(client, p, acct="alice", n=4):
    for i in range(n):
        assert client.post("/transactions/score", headers=H(p),
                           json=body(f"{acct}-w{i}", acct=acct, ts=f"2026-10-08T10:0{i}:00Z")).json()["decision"] == "allow"


def make_hold(client, p, acct="alice", tx_id="hold1"):
    """SIM swap then a big cash-out: a held transaction (not self-approvable)."""
    warm_up(client, p, acct)
    client.post("/events/sim-change", headers=H(p), json={"account_id": acct, "timestamp": "2026-10-10T10:00:00Z"})
    r = client.post("/transactions/score", headers=H(p), json=body(
        tx_id, acct=acct, recipient="agent_01", kind="cash_out", amount=3000, ts="2026-10-10T10:20:00Z")).json()
    assert r["decision"] == "hold"


def make_step_up(client, p, acct="carol", tx_id="stepup1"):
    """'Wrong number' reversal of a modest amount: a step-up with no SIM signal (self-approvable).
    (A larger amount also trips NEW_RECIPIENT_LARGE and becomes a hold.)"""
    warm_up(client, p, acct)
    client.post("/transactions/score", headers=H(p), json=body(
        f"{tx_id}-bait", acct="scammer", recipient=acct, amount=250, ts="2026-10-10T10:00:00Z"))
    r = client.post("/transactions/score", headers=H(p), json=body(
        tx_id, acct=acct, recipient="scammer", amount=240, ts="2026-10-10T10:08:00Z")).json()
    assert r["decision"] == "step_up"


# ------------------------------------------------------------------ cases
def test_flagged_transactions_create_cases_and_alerts_automatically(env):
    _, client, k = env
    make_hold(client, k["provider"])
    make_step_up(client, k["provider"])
    cases = client.get("/cases", headers=H(k["analyst"])).json()
    assert [c["priority"] for c in cases] == ["high", "medium"]           # held cases first
    assert {c["status"] for c in cases} == {"open"}
    assert cases[0]["reasons"] and cases[0]["amount"] == 3000
    alerts = {a["tx_id"]: a for a in client.get("/alerts", headers=H(k["analyst"])).json()}
    assert alerts["hold1"]["can_self_approve"] is False and "on hold" in alerts["hold1"]["message"]
    assert alerts["stepup1"]["can_self_approve"] is True and "Reply 1 to approve" in alerts["stepup1"]["message"]
    assert "agent_01" not in alerts["hold1"]["message"]                    # recipient is masked


def test_case_claim_and_resolve_lifecycle_is_audited(env):
    _, client, k = env
    make_hold(client, k["provider"])
    case_id = client.get("/cases", headers=H(k["analyst"])).json()[0]["id"]
    claimed = client.post(f"/cases/{case_id}/claim", headers=H(k["analyst"])).json()
    assert claimed["status"] == "in_review" and claimed["assigned_to"] == "analyst-key"
    assert client.post(f"/cases/{case_id}/claim", headers=H(k["analyst"])).status_code == 409
    assert client.post(f"/cases/{case_id}/resolve", headers=H(k["analyst"]),
                       json={"outcome": "maybe"}).status_code == 422
    done = client.post(f"/cases/{case_id}/resolve", headers=H(k["analyst"]),
                       json={"outcome": "confirmed_fraud", "note": "Called customer"}).json()
    assert done["status"] == "resolved" and done["outcome"] == "confirmed_fraud" and done["note"] == "Called customer"
    assert client.post(f"/cases/{case_id}/resolve", headers=H(k["analyst"]),
                       json={"outcome": "false_positive"}).status_code == 409
    assert client.get("/cases?status=open", headers=H(k["analyst"])).json() == []
    actions = [e["action"] for e in client.get("/audit", headers=H(k["analyst"])).json()]
    assert {"case_claimed", "case_resolved"} <= set(actions)
    assert client.get("/audit/verify", headers=H(k["admin"])).json()["ok"] is True
    assert client.post("/cases/9999/claim", headers=H(k["analyst"])).status_code == 404


def test_roles_on_new_endpoints(env):
    _, client, k = env
    make_hold(client, k["provider"])
    assert client.get("/cases", headers=H(k["provider"])).status_code == 403
    assert client.get("/mule-suspects", headers=H(k["provider"])).status_code == 403
    assert client.get("/stats/summary", headers=H(k["provider"])).status_code == 403
    assert client.get("/cases").status_code == 401
    alert_id = client.get("/alerts", headers=H(k["analyst"])).json()[0]["id"]
    assert client.post(f"/alerts/{alert_id}/respond", headers=H(k["analyst"]), json={"reply": "2", "account_id": "alice"}).status_code == 403


# ------------------------------------------------------------------ customer replies
def test_customer_block_reply_resolves_the_case_as_fraud(env):
    _, client, k = env
    make_hold(client, k["provider"])
    alert = client.get("/alerts", headers=H(k["analyst"])).json()[0]
    r = client.post(f"/alerts/{alert['id']}/respond", headers=H(k["provider"]), json={"reply": "2", "account_id": "alice"}).json()
    assert r["status"] == "blocked"
    case = client.get("/cases", headers=H(k["analyst"])).json()[0]
    assert case["status"] == "resolved" and case["outcome"] == "confirmed_fraud" and case["assigned_to"] == "customer-reply"
    assert client.post(f"/alerts/{alert['id']}/respond", headers=H(k["provider"]), json={"reply": "2", "account_id": "alice"}).status_code == 409


def test_approval_is_refused_after_a_sim_change(env):
    """After a SIM swap the reply may come from the fraudster, so 'approve' must not release the transaction."""
    _, client, k = env
    make_hold(client, k["provider"])
    alert = client.get("/alerts", headers=H(k["analyst"])).json()[0]
    r = client.post(f"/alerts/{alert['id']}/respond", headers=H(k["provider"]), json={"reply": "1", "account_id": "alice"}).json()
    assert r["status"] == "pending" and "customer support" in r["message"]
    assert client.get("/alerts?status=pending", headers=H(k["analyst"])).json()[0]["id"] == alert["id"]
    assert client.get("/cases", headers=H(k["analyst"])).json()[0]["status"] == "open"
    assert "alert_approval_refused" in [e["action"] for e in client.get("/audit", headers=H(k["analyst"])).json()]


def test_approval_accepted_for_plain_step_up_but_case_stays_open(env):
    _, client, k = env
    make_step_up(client, k["provider"])
    alert = client.get("/alerts", headers=H(k["analyst"])).json()[0]
    r = client.post(f"/alerts/{alert['id']}/respond", headers=H(k["provider"]), json={"reply": "1", "account_id": "carol"}).json()
    assert r["status"] == "approved"
    case = client.get("/cases", headers=H(k["analyst"])).json()[0]
    assert case["status"] == "open" and "approved by reply" in case["note"]


def test_invalid_reply_rejected(env):
    _, client, k = env
    make_hold(client, k["provider"])
    alert_id = client.get("/alerts", headers=H(k["analyst"])).json()[0]["id"]
    assert client.post(f"/alerts/{alert_id}/respond", headers=H(k["provider"]), json={"reply": "9", "account_id": "alice"}).status_code == 422


# ------------------------------------------------------------------ mule suspects
def test_mule_suspects_finds_earlier_victims_the_live_rule_missed(env):
    _, client, k = env
    p = k["provider"]
    # A regular customer who has paid this shop before: must NOT count as a new sender.
    client.post("/transactions/score", headers=H(p), json=body("reg0", acct="regular", recipient="mule", ts="2026-10-07T09:00:00Z"))
    for i in range(6):
        r = client.post("/transactions/score", headers=H(p), json=body(
            f"v{i}", acct=f"victim{i}", recipient="mule", amount=300, ts=f"2026-10-10T10:{i:02d}:00Z"))
    client.post("/transactions/score", headers=H(p), json=body("reg1", acct="regular", recipient="mule", ts="2026-10-10T10:30:00Z"))

    suspects = client.get("/mule-suspects?hours=24&min_senders=4", headers=H(k["analyst"])).json()
    assert [s["recipient_id"] for s in suspects] == ["mule"]
    m = suspects[0]
    assert m["new_senders"] == 6 and "regular" not in m["sender_ids"]
    assert m["unflagged_payments"] >= 4 and m["unflagged_amount"] >= 1200       # the first victims went through
    assert m["flagged_payments"] >= 1                                           # later ones were caught live
    assert client.get("/mule-suspects?min_senders=7", headers=H(k["analyst"])).json() == []


def test_mule_suspects_empty_on_empty_database(env):
    _, client, k = env
    assert client.get("/mule-suspects", headers=H(k["analyst"])).json() == []


# ------------------------------------------------------------------ stats
def test_stats_summary_is_coherent(env):
    _, client, k = env
    make_hold(client, k["provider"])
    make_step_up(client, k["provider"])
    cases = client.get("/cases", headers=H(k["analyst"])).json()
    client.post(f"/cases/{cases[0]['id']}/resolve", headers=H(k["analyst"]), json={"outcome": "confirmed_fraud"})
    client.post(f"/cases/{cases[1]['id']}/resolve", headers=H(k["analyst"]), json={"outcome": "false_positive"})
    s = client.get("/stats/summary", headers=H(k["analyst"])).json()
    assert s["flagged"] == {"step_up": 1, "hold": 1}
    assert s["total_transactions"] >= 10 and 0 < s["flag_rate"] < 1
    assert s["cases"] == {"open": 0, "in_review": 0, "resolved": 2}
    assert s["reviewed"] == {"confirmed_fraud": 1, "false_positive": 1} and s["reviewed_precision"] == 0.5
    assert s["alerts"]["pending"] == 2
    assert any(r["rule"] == "CASHOUT_AFTER_SWAP" for r in s["top_rules"])
    assert sum(d["hold"] for d in s["flagged_by_day"]) == 1


def test_stats_summary_on_empty_database(env):
    _, client, k = env
    s = client.get("/stats/summary", headers=H(k["analyst"])).json()
    assert s["total_transactions"] == 0 and s["flag_rate"] == 0.0 and s["reviewed_precision"] is None


def test_flagged_filter_is_applied_by_the_api_not_the_client(env):
    """Regression: the dashboard once fetched the newest 100 rows and filtered client-side, hiding older flagged rows."""
    _, client, k = env
    make_hold(client, k["provider"])
    for i in range(30):                                                         # many newer, allowed transactions
        client.post("/transactions/score", headers=H(k["provider"]),
                    json=body(f"later{i}", acct="alice", ts=f"2026-10-11T10:{i:02d}:00Z"))
    newest = client.get("/transactions?limit=10", headers=H(k["analyst"])).json()
    assert all(t["decision"] == "allow" for t in newest)                        # the flagged one is buried
    flagged = client.get("/transactions?flagged=true&limit=10", headers=H(k["analyst"])).json()
    assert [t["tx_id"] for t in flagged] == ["hold1"]
    assert [t["tx_id"] for t in client.get("/transactions?decision=hold", headers=H(k["analyst"])).json()] == ["hold1"]


def test_mule_suspects_ignores_first_time_payers_spread_over_days(env):
    """A popular recipient gains new payers gradually; only a BURST of first-time payers looks like a mule."""
    _, client, k = env
    p = k["provider"]
    for i in range(6):
        client.post("/transactions/score", headers=H(p), json=body(
            f"slow{i}", acct=f"fan{i}", recipient="popular", amount=50, ts=f"2026-10-{5 + i:02d}T10:00:00Z"))
    client.post("/transactions/score", headers=H(p), json=body("end", acct="x", recipient="y", ts="2026-10-11T10:00:00Z"))
    assert client.get("/mule-suspects?hours=240&min_senders=4", headers=H(k["analyst"])).json() == []
    # the same payers within an hour are a burst
    for i in range(6):
        client.post("/transactions/score", headers=H(p), json=body(
            f"fast{i}", acct=f"quick{i}", recipient="shady", amount=50, ts=f"2026-10-11T11:{i:02d}:00Z"))
    found = client.get("/mule-suspects?hours=240&min_senders=4", headers=H(k["analyst"])).json()
    assert [m["recipient_id"] for m in found] == ["shady"] and found[0]["burst_senders"] == 6
