"""Feed simulated traffic into a running PayGuard API so the dashboard has something to show.

    python -m payguard.demo_feed --key <provider key> [--api http://127.0.0.1:8000]

Start the server with a high rate limit first (PAYGUARD_RATE_LIMIT_PER_MIN=100000), or the limiter will slow the feed.
All data is synthetic.
"""
import argparse
import time
from datetime import datetime, timedelta, timezone

import httpx

from .models import SimChange
from .simulator import generate

DEMO_SIM = dict(n_accounts=80, days=10, n_sim_swap=6, n_rapid=4, n_mule_bursts=3, n_reversal=6, n_fanout=4)


def shift_to_recent(events: list, today=None) -> list:
    """Move the whole simulated period by whole days so it ends yesterday.
    Keeps every time of day (the odd-hour rule depends on it) and the order of events. Without this the demo data
    sits in October 2026, and a live transaction stamped today would push the dashboard's look-back windows past it."""
    if not events:
        return events
    today = today or datetime.now(timezone.utc).date()
    last = max(ev.timestamp for ev in events).date()
    shift = timedelta(days=(today - last).days - 1)
    return [ev.model_copy(update={"timestamp": ev.timestamp + shift}) for ev in events]


def feed(api: str, key: str, seed: int = 5, limit: int | None = None, progress: bool = True, recent: bool = True,
         **sim_kwargs) -> dict:
    events, _ = generate(seed=seed, **{**DEMO_SIM, **sim_kwargs})
    if recent:
        events = shift_to_recent(events)
    if limit:
        events = events[:limit]
    counts = {"allow": 0, "step_up": 0, "hold": 0, "sim_changes": 0}
    with httpx.Client(base_url=api.rstrip("/"), headers={"X-API-Key": key}, timeout=30) as client:
        for i, ev in enumerate(events, 1):
            path = "/events/sim-change" if isinstance(ev, SimChange) else "/transactions/score"
            while True:
                r = client.post(path, json=ev.model_dump(mode="json"))
                if r.status_code == 429:                                   # polite: wait and retry
                    time.sleep(int(r.headers.get("Retry-After", "1")))
                    continue
                r.raise_for_status()
                break
            if isinstance(ev, SimChange):
                counts["sim_changes"] += 1
            else:
                counts[r.json()["decision"]] += 1
            if progress and i % 500 == 0:
                print(f"  sent {i}/{len(events)}", flush=True)
    return counts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--key", required=True, help="a provider API key")
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--limit", type=int, default=None, help="send only the first N events")
    args = ap.parse_args()
    print("Feeding simulated traffic...")
    c = feed(args.api, args.key, args.seed, args.limit)
    print(f"Done: {c['allow']} allowed, {c['step_up']} step-up, {c['hold']} held, {c['sim_changes']} SIM-change events")


if __name__ == "__main__":
    main()
