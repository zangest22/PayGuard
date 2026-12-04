"""Live demo: play one SIM-swap attack against a running PayGuard API, step by step.

    python -m payguard.live_attack --key <provider key>        (or set PAYGUARD_PROVIDER_KEY)

A fresh account builds a few days of normal history, then its SIM is swapped and the "new owner" tries to cash
out. PayGuard should hold the cash-out and explain why. Synthetic data only.
"""
import argparse
import os
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone

import httpx


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default=os.environ.get("PAYGUARD_API", "http://127.0.0.1:8000"))
    ap.add_argument("--key", default=os.environ.get("PAYGUARD_PROVIDER_KEY"))
    ap.add_argument("--amount", type=float, default=4500.0)
    ap.add_argument("--pause", type=float, default=1.5, help="seconds between steps, for the audience")
    args = ap.parse_args(argv)
    if not args.key:
        print("Give the provider key with --key or PAYGUARD_PROVIDER_KEY")
        return 2

    acct = f"acc_live_{secrets.token_hex(2)}"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    H = {"X-API-Key": args.key}

    def post(path, body):
        r = httpx.post(args.api + path, json=body, headers=H, timeout=10)
        r.raise_for_status()
        return r.json()

    def tx(i, kind, amount, recipient, ts):
        return {"tx_id": f"{acct}_{i}", "account_id": acct, "recipient_id": recipient, "tx_type": kind,
                "amount": amount, "timestamp": ts.isoformat().replace("+00:00", "Z"), "device_id": f"{acct}_phone"}

    print(f"\n1. {acct} uses mobile money normally for a few days")
    for i, (days, kind, amt, to) in enumerate([(4, "airtime", 20, None), (3, "transfer", 150, "acc_0001"),
                                                (3, "transfer", 220, "acc_0002"), (2, "transfer", 180, "acc_0001"),
                                                (1, "airtime", 30, None), (1, "transfer", 200, "acc_0002")]):
        r = post("/transactions/score", tx(i, kind, amt, to, now - timedelta(days=days, hours=2)))
        print(f"   K{amt:>5,.0f} {kind:<9} -> {r['decision']}")
    time.sleep(args.pause)

    print("\n2. Fraudster convinces the network to swap the SIM (the provider reports the swap)")
    post("/events/sim-change", {"account_id": acct, "timestamp": (now - timedelta(minutes=25)).isoformat().replace("+00:00", "Z")})
    time.sleep(args.pause)

    print(f"\n3. 25 minutes later, the new SIM tries to cash out K{args.amount:,.0f} at an agent")
    r = post("/transactions/score", tx(99, "cash_out", args.amount, "agent_99", now))
    print(f"\n   Decision: {r['decision'].upper()}   score {r['score']:.2f}")
    for h in r["reasons"]:
        print(f"   + {h['weight']:.2f}  {h['message']}")
    print("\n   A case is waiting in the dashboard, and the customer's SMS alert will not accept '1' as approval.\n")
    return 0 if r["decision"] == "hold" else 1


if __name__ == "__main__":
    sys.exit(main())
