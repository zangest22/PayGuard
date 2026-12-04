"""Run the simulator through the engine and report detection quality.

Usage:  python -m payguard.evaluate [--seed 7]

Honest caveat: the fraud scenarios and the rules were written by the same person, so high recall here
only shows the rules do what they were designed to do. False positives come from deliberate "hard
negatives" (legitimate SIM replacements and large one-off payments).
"""
import argparse
from collections import Counter, defaultdict

from .config import Config
from .engine import Engine
from .models import Decision, SimChange
from .simulator import generate


def run(seed: int = 7, cfg: Config | None = None):
    events, labels = generate(seed=seed)
    engine = Engine(cfg)
    rows = []
    for ev in events:
        if isinstance(ev, SimChange):
            engine.record_sim_change(ev)
        else:
            rows.append((ev, engine.score(ev), labels.get(ev.tx_id)))
    return rows


def metrics(rows, flag):
    tp = sum(1 for _, r, y in rows if y and flag(r))
    fp = sum(1 for _, r, y in rows if not y and flag(r))
    fn = sum(1 for _, r, y in rows if y and not flag(r))
    tn = sum(1 for _, r, y in rows if not y and not flag(r))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return tp, fp, fn, tn, precision, recall, fpr


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    rows = run(args.seed)
    n_fraud = sum(1 for _, _, y in rows if y)
    print(f"Transactions: {len(rows)}  (fraud: {n_fraud}, normal: {len(rows) - n_fraud})\n")

    print(f"{'Flag when':<26}{'TP':>5}{'FP':>6}{'FN':>5}{'Precision':>11}{'Recall':>9}{'FP rate':>9}")
    for name, flag in [("step_up or hold", lambda r: r.decision != Decision.allow),
                       ("hold only", lambda r: r.decision == Decision.hold)]:
        tp, fp, fn, tn, p, rc, fpr = metrics(rows, flag)
        print(f"{name:<26}{tp:>5}{fp:>6}{fn:>5}{p:>11.2f}{rc:>9.2f}{fpr:>9.3f}")

    print("\nRecall by scenario (flagged = step_up or hold, hold = hold):")
    by = defaultdict(lambda: [0, 0, 0])
    for _, r, y in rows:
        if y:
            by[y][0] += 1
            by[y][1] += r.decision != Decision.allow
            by[y][2] += r.decision == Decision.hold
    for y, (n, flagged, held) in sorted(by.items()):
        print(f"  {y:<18} n={n:<4} flagged {flagged / n:>5.0%}   held {held / n:>5.0%}")

    print("\nMost common reasons behind false positives:")
    fp_reasons = Counter()
    for _, r, y in rows:
        if not y and r.decision != Decision.allow:
            fp_reasons[" + ".join(sorted(h.rule for h in r.reasons))] += 1
    for combo, n in fp_reasons.most_common(5):
        print(f"  {n:>4}  {combo}")


if __name__ == "__main__":
    main()
