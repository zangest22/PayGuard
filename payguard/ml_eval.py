"""Honest comparison of rules, ML and hybrid.

    python -m payguard.ml_eval [--seeds 5] [--out reports]

Method
- Simulated traffic, time-ordered. Days 0-13 are the training period, days 14-20 the test period.
- The anomaly model is trained on the training period WITHOUT labels, then scored on the test period only.
- All three methods are scored on the same test transactions, using features and state from the rules engine:
    rules   = sum of the rule weights                      (explainable, can hold)
    ml      = anomaly percentile from the isolation forest (unsupervised)
    hybrid  = rules + ML weight (ML alone is capped at step-up)
- Metrics are repeated over several random seeds (each with its own simulated data and its own model).
- ML thresholds (ml_floor, ml_full, ml_max_weight) were fixed before looking at results.

What this cannot tell you
- Everything is simulated. The fifth scenario (takeover_fanout) was written to test generalisation, but I wrote
  both the scenario and the features, and the features include general velocity signals the rules lack.
  The hybrid score here adds the ML weight to the rule score after the fact; in live use, ML-flagged
  transactions also stop being learned into account profiles, which this offline run does not model.
  Treat the ML gain as "the approach works on this kind of pattern", not as a real-world accuracy figure.
"""
import argparse
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score, roc_curve

from .config import Config
from .dataset import CALIB_DAY, SIM_LARGE, SPLIT_DAY, collect_features, split_time
from .engine import ml_weight
from .ml import AnomalyModel
from .models import Decision
from .simulator import generate

METHODS = ["rules", "ml", "hybrid"]
FPR_BUDGET = 0.01       # "alert budget": at most 1% of normal transactions flagged


def run_seed(seed: int):
    events, labels = generate(seed=seed, **SIM_LARGE)
    calib_cut, cut = split_time(CALIB_DAY), split_time(SPLIT_DAY)
    cfg = Config()

    # One pass through the rules-only engine gives features (computed before each commit) and rule scores.
    X, y, scen, ts, rule = collect_features(events, labels, cfg)
    train = np.array([t < calib_cut for t in ts])
    calib = np.array([calib_cut <= t < cut for t in ts])
    test = np.array([t >= cut for t in ts])

    model = AnomalyModel.fit(X[train], seed=seed, X_calib=X[calib])   # labels are never used here
    ml = model.risk_many(X[test])                            # scored in a batch, test period only
    weights = np.array([ml_weight(r, cfg) for r in ml])
    hybrid = np.minimum(1.0, rule[test] + weights)

    decisions = [Decision.hold if h >= cfg.hold_threshold else Decision.step_up if h >= cfg.step_up_threshold
                 else Decision.allow for h in np.round(hybrid, 3)]
    scores = {"rules": rule[test], "ml": ml, "hybrid": hybrid}
    return y[test], [scen[i] for i in np.where(test)[0]], scores, decisions


def threshold_at_fpr(y, s, budget):
    fpr, tpr, thr = roc_curve(y, s)
    idx = np.where(fpr <= budget)[0][-1]
    return thr[idx], tpr[idx], fpr[idx]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--first-seed", type=int, default=11,
                    help="seeds 1-5 were used while developing; the reported run uses fresh seeds 11-15")
    ap.add_argument("--out", default="reports")
    args = ap.parse_args()

    per_seed = {m: defaultdict(list) for m in METHODS}
    pooled_y, pooled_scen, pooled_scores = [], [], {m: [] for m in METHODS}
    pooled_dec = []
    deployed = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "hold_tp": 0}
    n_test = 0
    seeds = list(range(args.first_seed, args.first_seed + args.seeds))
    for seed in seeds:
        y, scen, scores, decisions = run_seed(seed)
        n_test += len(y)
        pooled_y.append(y)
        pooled_scen += scen
        pooled_dec += decisions
        for m in METHODS:
            s = scores[m]
            pooled_scores[m].append(s)
            per_seed[m]["auc"].append(roc_auc_score(y, s))
            per_seed[m]["ap"].append(average_precision_score(y, s))
            per_seed[m]["recall_at_budget"].append(threshold_at_fpr(y, s, FPR_BUDGET)[1])
        for yi, d in zip(y, decisions):
            flagged = d != Decision.allow
            deployed["tp"] += bool(yi and flagged)
            deployed["fp"] += bool((not yi) and flagged)
            deployed["fn"] += bool(yi and not flagged)
            deployed["tn"] += bool((not yi) and not flagged)
            deployed["hold_tp"] += bool(yi and d == Decision.hold)

    y = np.concatenate(pooled_y)
    scores = {m: np.concatenate(pooled_scores[m]) for m in METHODS}
    scen = np.array([s or "" for s in pooled_scen])
    scenarios = sorted({s for s in scen if s})

    # ---- per-scenario recall at the 1% false-alarm budget (threshold chosen on pooled test data per method)
    thr = {m: threshold_at_fpr(y, scores[m], FPR_BUDGET)[0] for m in METHODS}
    per_scen = {m: {} for m in METHODS}
    for m in METHODS:
        for sc in scenarios:
            mask = scen == sc
            per_scen[m][sc] = float((scores[m][mask] >= thr[m]).mean())
    counts = {sc: int((scen == sc).sum()) for sc in scenarios}

    # ---- hybrid threshold trade-off
    tradeoff = []
    normal = (y == 0)
    for t in [0.30, 0.40, 0.50, 0.60, 0.70, 0.80]:
        flagged = scores["hybrid"] >= t
        tp = int((flagged & (y == 1)).sum()); fp = int((flagged & normal).sum())
        tradeoff.append((t, 1000 * flagged.mean(), tp / max(1, tp + fp), tp / int((y == 1).sum()),
                         1000 * fp / int(normal.sum())))

    # ---------------------------------------------------------------- print + write report
    def ms(v):
        return f"{np.mean(v):.2f} +/- {np.std(v):.2f}"

    lines = []
    lines.append(f"# PayGuard ML evaluation\n")
    lines.append(f"Simulated data, seeds {seeds[0]}-{seeds[-1]}. Forest trained on days 0-{CALIB_DAY - 1} (no labels), "
                 f"percentile map calibrated on days {CALIB_DAY}-{SPLIT_DAY - 1}, results on days {SPLIT_DAY}-{SIM_LARGE['days'] - 1} "
                 f"({n_test:,} test transactions, {int(y.sum())} fraud).\n")
    lines.append("## Overall (mean +/- std across seeds)\n")
    lines.append("| Method | ROC AUC | Average precision | Recall at 1% false alarms |\n|---|---|---|---|")
    names = {"rules": "Rules only", "ml": "ML only (isolation forest)", "hybrid": "Hybrid (rules + ML)"}
    for m in METHODS:
        lines.append(f"| {names[m]} | {ms(per_seed[m]['auc'])} | {ms(per_seed[m]['ap'])} | {ms(per_seed[m]['recall_at_budget'])} |")
    lines.append("\nRecall at 1% false alarms: the share of fraud caught when at most 1% of normal transactions may be flagged.\n")
    lines.append("## Recall by scenario at 1% false alarms (pooled over seeds)\n")
    lines.append("| Scenario | Fraud tx | Rules | ML | Hybrid |\n|---|---|---|---|---|")
    for sc in scenarios:
        lines.append(f"| {sc} | {counts[sc]} | {per_scen['rules'][sc]:.0%} | {per_scen['ml'][sc]:.0%} | {per_scen['hybrid'][sc]:.0%} |")
    d = deployed
    lines.append("\n## Hybrid as configured (step_up at 0.40, hold at 0.70)\n")
    rf = scores["rules"] >= Config().step_up_threshold
    r_tp, r_fp = int((rf & (y == 1)).sum()), int((rf & (y == 0)).sum())
    lines.append("| Configuration | Precision | Recall | Normal transactions flagged | Fraud held outright |\n|---|---|---|---|---|")
    lines.append(f"| Rules only | {r_tp / max(1, r_tp + r_fp):.2f} | {r_tp / int((y == 1).sum()):.2f} | "
                 f"{r_fp / int((y == 0).sum()):.2%} | {int(((scores['rules'] >= Config().hold_threshold) & (y == 1)).sum())} of {int(y.sum())} |")
    lines.append(f"| Hybrid (rules + ML) | {d['tp'] / max(1, d['tp'] + d['fp']):.2f} | {d['tp'] / max(1, d['tp'] + d['fn']):.2f} | "
                 f"{d['fp'] / max(1, d['fp'] + d['tn']):.2%} | {d['hold_tp']} of {d['tp'] + d['fn']} |")
    lines.append("")
    lines.append("### Hybrid as configured, by scenario\n")
    lines.append("| Scenario | Fraud tx | Flagged (step up or hold) | Held outright |\n|---|---|---|---|")
    dec = np.array([x.value for x in pooled_dec])
    for sc in scenarios:
        mask = scen == sc
        lines.append(f"| {sc} | {counts[sc]} | {(dec[mask] != 'allow').mean():.0%} | {(dec[mask] == 'hold').mean():.0%} |")
    lines.append("\nThe 1% budget table above cuts at the score where false alarms reach 1%. ML alone can add at most the step-up "
                 "weight (0.40), so a cut just above 0.40 excludes ML-only alerts; the configured thresholds include them.\n")
    lines.append("## Threshold trade-off (hybrid score)\n")
    lines.append("| Flag when score >= | Alerts per 1,000 tx | Precision | Recall | False alarms per 1,000 normal tx |\n|---|---|---|---|---|")
    for t, per1000, p, r, fp1000 in tradeoff:
        lines.append(f"| {t:.2f} | {per1000:.1f} | {p:.2f} | {r:.2f} | {fp1000:.1f} |")
    lines.append("\nLower thresholds catch more fraud but create more friction for honest customers. "
                 "Pick the threshold from the review capacity and the customer friction the provider can accept.\n")
    lines.append("## Caveats\n")
    lines.append("- All data is simulated; the scenarios, rules and ML features were written by the same person.\n"
                 "- takeover_fanout was added specifically to test whether ML finds a pattern no rule covers. "
                 "The features include general velocity signals (transactions and new recipients per window) that the rules do not use.\n"
                 "- Mule bursts and rapid cash-outs have a built-in ceiling for any method that scores one transaction at a time: "
                 "the first victims or first cash-outs of a burst look normal.\n"
                 "- ML thresholds were fixed before the evaluation, not tuned on the test period.\n")
    report = "\n".join(lines)
    print(report)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ml_results.md").write_text(report)
    make_charts(out, y, scores, scenarios, per_scen)
    print(f"\nWrote {out / 'ml_results.md'}, {out / 'recall_vs_false_alarms.png'}, {out / 'recall_by_scenario.png'}")


def make_charts(out: Path, y, scores, scenarios, per_scen):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # Validated categorical slots 1-3 (blue, orange, aqua); text always in ink colours, never the series colour.
    colour = {"rules": "#2a78d6", "ml": "#eb6834", "hybrid": "#1baf7a"}
    style = {"rules": "--", "ml": ":", "hybrid": "-"}          # secondary encoding: line style, not colour alone
    label = {"rules": "Rules only", "ml": "ML only", "hybrid": "Hybrid"}
    ink, muted, grid, surface = "#0b0b0b", "#52514e", "#e6e5e1", "#fcfcfb"

    def base(ax):
        ax.set_facecolor(surface)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(grid)
        ax.tick_params(colors=muted, labelsize=9)
        ax.grid(axis="y", color=grid, linewidth=0.8)
        ax.set_axisbelow(True)

    # ---- chart 1: recall vs false alarm rate (one axis, three lines, direct labels + legend)
    fig, ax = plt.subplots(figsize=(7.5, 4.6), facecolor=surface)
    base(ax)
    ends = {}
    for m in METHODS:
        fpr, tpr, _ = roc_curve(y, scores[m])
        keep = fpr <= 0.05
        ax.plot(fpr[keep] * 100, tpr[keep] * 100, style[m], color=colour[m], linewidth=2, label=label[m])
        ends[m] = (fpr[keep][-1] * 100, tpr[keep][-1] * 100)
    ax.axvline(FPR_BUDGET * 100, color=muted, linewidth=0.8)
    ax.text(FPR_BUDGET * 100 + 0.05, 2, "1% budget", color=muted, fontsize=8.5)
    nudge = {"rules": 0, "ml": -2.5, "hybrid": 2.5}          # keep the end labels from colliding
    for m, (xx, yy) in ends.items():
        ax.text(min(xx, 4.95) + 0.06, yy + nudge[m], label[m], color=ink, fontsize=9, va="center", clip_on=False)
    ax.set_xlim(0, 5); ax.set_ylim(0, 100)
    ax.set_xlabel("Normal transactions flagged (%)", color=muted, fontsize=9.5)
    ax.set_ylabel("Fraud caught (%)", color=muted, fontsize=9.5)
    ax.set_title("Fraud caught vs false alarms (simulated test period)", color=ink, fontsize=11, loc="left")
    ax.legend(frameon=False, loc="lower right", labelcolor=ink, fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "recall_vs_false_alarms.png", dpi=160, facecolor=surface); plt.close(fig)

    # ---- chart 2: per-scenario recall at the 1% budget (grouped bars, fixed method order, thin bars)
    fig, ax = plt.subplots(figsize=(8.5, 4.6), facecolor=surface)
    base(ax)
    n, width = len(METHODS), 0.24
    xs = np.arange(len(scenarios))
    for k, m in enumerate(METHODS):
        vals = [per_scen[m][sc] * 100 for sc in scenarios]
        bars = ax.bar(xs + (k - 1) * (width + 0.03), vals, width, color=colour[m], label=label[m],
                      edgecolor=surface, linewidth=1.5)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}", ha="center", color=ink, fontsize=8)
    ax.set_xticks(xs); ax.set_xticklabels([s.replace("_", "\n") for s in scenarios], color=muted, fontsize=9)
    ax.set_ylim(0, 112); ax.set_ylabel("Fraud caught at 1% false alarms (%)", color=muted, fontsize=9.5)
    ax.set_title("Recall by fraud scenario", color=ink, fontsize=11, loc="left")
    ax.legend(frameon=False, loc="lower right", ncol=3, labelcolor=ink, fontsize=9, bbox_to_anchor=(1.0, 1.0))
    fig.tight_layout()
    fig.savefig(out / "recall_by_scenario.png", dpi=160, facecolor=surface); plt.close(fig)


if __name__ == "__main__":
    main()
