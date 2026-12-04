# PayGuard ML evaluation

Simulated data, seeds 11-15. Forest trained on days 0-9 (no labels), percentile map calibrated on days 10-13, results on days 14-20 (20,777 test transactions, 847 fraud).

## Overall (mean +/- std across seeds)

| Method | ROC AUC | Average precision | Recall at 1% false alarms |
|---|---|---|---|
| Rules only | 0.82 +/- 0.02 | 0.58 +/- 0.04 | 0.50 +/- 0.03 |
| ML only (isolation forest) | 0.91 +/- 0.01 | 0.63 +/- 0.06 | 0.47 +/- 0.09 |
| Hybrid (rules + ML) | 0.89 +/- 0.01 | 0.64 +/- 0.04 | 0.50 +/- 0.07 |

Recall at 1% false alarms: the share of fraud caught when at most 1% of normal transactions may be flagged.

## Recall by scenario at 1% false alarms (pooled over seeds)

| Scenario | Fraud tx | Rules | ML | Hybrid |
|---|---|---|---|---|
| mule_burst | 144 | 55% | 6% | 29% |
| rapid_cashout | 255 | 60% | 77% | 73% |
| reversal_scam | 52 | 100% | 2% | 100% |
| sim_swap_cashout | 140 | 100% | 100% | 100% |
| takeover_fanout | 256 | 0% | 20% | 2% |

## Hybrid as configured (step_up at 0.40, hold at 0.70)

| Configuration | Precision | Recall | Normal transactions flagged | Fraud held outright |
|---|---|---|---|---|
| Rules only | 0.97 | 0.49 | 0.06% | 168 of 847 |
| Hybrid (rules + ML) | 0.63 | 0.56 | 1.39% | 320 of 847 |

### Hybrid as configured, by scenario

| Scenario | Fraud tx | Flagged (step up or hold) | Held outright |
|---|---|---|---|
| mule_burst | 144 | 51% | 15% |
| rapid_cashout | 255 | 75% | 60% |
| reversal_scam | 52 | 100% | 12% |
| sim_swap_cashout | 140 | 100% | 100% |
| takeover_fanout | 256 | 7% | 0% |

The 1% budget table above cuts at the score where false alarms reach 1%. ML alone can add at most the step-up weight (0.40), so a cut just above 0.40 excludes ML-only alerts; the configured thresholds include them.

## Threshold trade-off (hybrid score)

| Flag when score >= | Alerts per 1,000 tx | Precision | Recall | False alarms per 1,000 normal tx |
|---|---|---|---|---|
| 0.30 | 47.2 | 0.53 | 0.61 | 23.2 |
| 0.40 | 36.1 | 0.63 | 0.56 | 13.9 |
| 0.50 | 27.6 | 0.73 | 0.50 | 7.7 |
| 0.60 | 20.0 | 0.85 | 0.41 | 3.2 |
| 0.70 | 16.0 | 0.96 | 0.38 | 0.7 |
| 0.80 | 15.0 | 0.98 | 0.36 | 0.3 |

Lower thresholds catch more fraud but create more friction for honest customers. Pick the threshold from the review capacity and the customer friction the provider can accept.

## Caveats

- All data is simulated; the scenarios, rules and ML features were written by the same person.
- takeover_fanout was added specifically to test whether ML finds a pattern no rule covers. The features include general velocity signals (transactions and new recipients per window) that the rules do not use.
- Mule bursts and rapid cash-outs have a built-in ceiling for any method that scores one transaction at a time: the first victims or first cash-outs of a burst look normal.
- ML thresholds were fixed before the evaluation, not tuned on the test period.
