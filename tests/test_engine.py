from datetime import datetime, timedelta

from payguard.engine import Engine
from payguard.models import Decision, SimChange, Transaction, TxType
from payguard.security import hash_msisdn

T0 = datetime(2026, 10, 10, 12, 0)  # 14:00 local, not an odd hour


def tx(tx_id, acct, recipient, kind, amount, ts):
    return Transaction(tx_id=tx_id, account_id=acct, recipient_id=recipient, tx_type=kind, amount=amount, timestamp=ts)


def warm_up(engine, acct="alice", n=5, amount=100.0):
    """Give an account some normal history so its typical amount is known."""
    for i in range(n):
        res = engine.score(tx(f"w{i}", acct, "bob", TxType.transfer, amount, T0 - timedelta(days=2, minutes=i * 30)))
        assert res.decision == Decision.allow


def rules_of(result):
    return {h.rule for h in result.reasons}


def test_normal_transaction_is_allowed():
    e = Engine()
    warm_up(e)
    res = e.score(tx("t1", "alice", "bob", TxType.transfer, 120.0, T0))
    assert res.decision == Decision.allow
    assert res.reasons == []


def test_sim_swap_then_large_cashout_is_held():
    e = Engine()
    warm_up(e)
    e.record_sim_change(SimChange(account_id="alice", timestamp=T0))
    res = e.score(tx("t1", "alice", "agent_01", TxType.cash_out, 3000.0, T0 + timedelta(minutes=20)))
    assert res.decision == Decision.hold
    assert {"SIM_SWAP_24H", "CASHOUT_AFTER_SWAP"} <= rules_of(res)


def test_legitimate_sim_change_with_normal_small_transaction_is_allowed():
    e = Engine()
    warm_up(e)
    e.record_sim_change(SimChange(account_id="alice", timestamp=T0))
    res = e.score(tx("t1", "alice", "bob", TxType.transfer, 100.0, T0 + timedelta(hours=2)))
    assert res.decision == Decision.allow
    assert rules_of(res) == {"SIM_SWAP_24H"}


def test_rapid_cashouts_flagged_on_third():
    e = Engine()
    warm_up(e)
    results = [e.score(tx(f"c{i}", "alice", "agent_01", TxType.cash_out, 400.0, T0 + timedelta(minutes=i)))
               for i in range(3)]
    assert "RAPID_CASHOUT" not in rules_of(results[0])
    assert "RAPID_CASHOUT" not in rules_of(results[1])
    assert "RAPID_CASHOUT" in rules_of(results[2])


def test_wrong_number_reversal_is_flagged():
    e = Engine()
    warm_up(e)
    e.score(tx("bait", "scammer", "alice", TxType.transfer, 500.0, T0))
    res = e.score(tx("back", "alice", "scammer", TxType.transfer, 480.0, T0 + timedelta(minutes=8)))
    assert "RETURN_OF_RECENT_CREDIT" in rules_of(res)
    assert res.decision != Decision.allow


def test_mule_fan_in_flagged_when_fifth_sender_arrives():
    e = Engine()
    results = [e.score(tx(f"m{i}", f"victim{i}", "mule", TxType.transfer, 100.0, T0 + timedelta(minutes=i)))
               for i in range(6)]
    assert "MULE_FAN_IN" not in rules_of(results[3])
    assert "MULE_FAN_IN" in rules_of(results[4])


def test_flagged_transactions_do_not_teach_the_profile():
    e = Engine()
    warm_up(e)
    before = e.accounts["alice"].mean_amount
    e.record_sim_change(SimChange(account_id="alice", timestamp=T0))
    res = e.score(tx("t1", "alice", "agent_01", TxType.cash_out, 3000.0, T0 + timedelta(minutes=5)))
    assert res.decision == Decision.hold
    assert e.accounts["alice"].mean_amount == before


def test_score_without_commit_leaves_state_untouched():
    e = Engine()
    e.score(tx("t1", "alice", "bob", TxType.transfer, 100.0, T0), commit=False)
    assert e.accounts["alice"].n == 0


def test_hash_msisdn_is_stable_and_hides_number():
    h1 = hash_msisdn("+260 97 123 4567")
    h2 = hash_msisdn("260971234567")
    assert h1 == h2
    assert "971234567" not in h1


def test_cashout_value_burst_flags_total_drain_not_single_normal_cashout():
    e = Engine()
    warm_up(e)
    first = e.score(tx("c0", "alice", "agent_01", TxType.cash_out, 600.0, T0))
    assert "CASHOUT_VALUE_BURST" not in rules_of(first)          # needs earlier cash-outs
    second = e.score(tx("c1", "alice", "agent_02", TxType.cash_out, 700.0, T0 + timedelta(minutes=20)))
    assert "CASHOUT_VALUE_BURST" in rules_of(second)
