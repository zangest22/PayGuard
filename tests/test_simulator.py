from payguard.models import SimChange, Transaction
from payguard.simulator import generate


def test_simulator_is_deterministic_and_ordered():
    e1, l1 = generate(n_accounts=40, seed=3)
    e2, l2 = generate(n_accounts=40, seed=3)
    assert [getattr(x, "tx_id", None) for x in e1] == [getattr(x, "tx_id", None) for x in e2]
    assert l1 == l2
    times = [x.timestamp for x in e1]
    assert times == sorted(times)


def test_simulator_contains_all_scenarios_and_hard_negatives():
    events, labels = generate(n_accounts=100, seed=5)
    assert set(labels.values()) == {"sim_swap_cashout", "rapid_cashout", "mule_burst", "reversal_scam", "takeover_fanout"}
    assert any(isinstance(e, SimChange) for e in events)
    assert sum(isinstance(e, Transaction) for e in events) > len(labels)


def test_demo_data_is_moved_to_end_yesterday_keeping_times_of_day():
    from datetime import date
    from payguard.demo_feed import DEMO_SIM, shift_to_recent
    from payguard.simulator import generate
    events, _ = generate(seed=5, **DEMO_SIM)
    moved = shift_to_recent(events, today=date(2026, 11, 20))
    assert max(e.timestamp for e in moved).date() == date(2026, 11, 19)
    assert [e.timestamp.time() for e in moved] == [e.timestamp.time() for e in events]
    assert len({m.timestamp - e.timestamp for m, e in zip(moved, events)}) == 1      # one shift for all: order kept
