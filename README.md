# PayGuard

**Real-time, explainable fraud scoring for mobile money, built for the Zambia Innovation Challenge.**

PayGuard checks each mobile money transaction in about 20 ms, before it completes. It holds the dangerous ones
(like a cash-out minutes after a SIM swap), asks the customer to confirm the doubtful ones, and gives analysts a
plain-language reason for every decision.

> **All data is synthetic.** Real mobile money data is not available to us, so a simulator models publicly reported
> scam patterns. The results show that the method works on those patterns, not real-world accuracy. A pilot on real,
> anonymised data is the next step.

![Overview](screenshots/overview.png)

## Try it in one command

```bash
pip install -r requirements.lock      # exact tested versions (or requirements.txt for latest)
python -m payguard.demo               # trains the model, loads 1,716 transactions, opens the dashboard
```

Sign in at `http://127.0.0.1:8000/app/` with the two keys the launcher prints. Then, in a second terminal, attack it live:

```bash
python -m payguard.live_attack --key <provider key>
```

The full presenter walkthrough is in [DEMO.md](DEMO.md). The security review is in [SECURITY.md](SECURITY.md).

## What it does

| | |
|---|---|
| **Scores every transaction** | Explainable rules (SIM swap, cash-out bursts, mule fan-in, the "wrong number" reversal scam…) plus an anomaly-detection model that needs no fraud labels |
| **Decides proportionately** | Score ≥ 0.40 → step-up (customer confirms by SMS). Score ≥ 0.70 → hold. The ML model alone can only ask for a step-up; only explainable rules can hold money |
| **Safe customer replies** | "2 = not me" always blocks. "1 = it was me" is **refused after a SIM change**, because the fraudster now holds that SIM |
| **Finds mules after the fact** | Recipients paid by a burst of first-time senders, including the earlier payments that got through |
| **Analyst workflow** | Case queue (held cases first), claim → confirm fraud / false alarm, full reasons, score against thresholds |
| **Accountable** | API keys with roles, rate limits, and a tamper-evident hash-chained audit log of every decision and action |

## Screenshots

<table>
  <tr>
    <td width="50%"><b>Sign in</b><br><img src="screenshots/login.png" alt="Sign-in page"></td>
    <td width="50%"><b>Transactions</b><br><img src="screenshots/transactions.png" alt="Transactions with scores and decisions"></td>
  </tr>
  <tr>
    <td><b>Case queue</b><br><img src="screenshots/cases.png" alt="Analyst case queue"></td>
    <td><b>Customer alerts and replies</b><br><img src="screenshots/alerts-reply.png" alt="Customer alerts and replies"></td>
  </tr>
  <tr>
    <td><b>Mule suspects</b><br><img src="screenshots/mules.png" alt="Mule suspects view"></td>
    <td><b>Overview</b><br><img src="screenshots/overview.png" alt="Overview dashboard"></td>
  </tr>
</table>

## Results (simulated data, unseen seeds, time-based test split)

| Configuration | Fraud caught | Honest transactions flagged | Precision |
|---|---|---|---|
| Rules only | 49 % | 0.06 % | 0.97 |
| **Hybrid (rules + ML)** | **56 %** | 1.39 % (ML-only flags are step-ups, never blocks) | 0.63 |

| Fraud pattern | Flagged by the hybrid | Held outright |
|---|---|---|
| SIM-swap cash-out | 100 % | 100 % |
| "Wrong number" reversal scam | 100 % | 12 % |
| Rapid cash-out drain | 75 % | 60 % |
| Mule burst | 51 % (the rest found afterwards by the mule-suspects view) | 15 % |
| Account-takeover fan-out | 7 % ← honest weak spot | 0 % |

<table>
  <tr>
    <td width="50%"><img src="reports/recall_by_scenario.png" alt="Fraud caught per scenario"></td>
    <td width="50%"><img src="reports/recall_vs_false_alarms.png" alt="Fraud caught vs false alarms"></td>
  </tr>
</table>

The thresholds are dials. [reports/ml_results.md](reports/ml_results.md) has the full trade-off table, ROC AUC (rules 0.82, ML 0.91,
hybrid 0.89) and how the evaluation was kept honest: there is a time split, the thresholds were fixed before testing,
and the reported numbers come from seeds we had not looked at, after a first run that failed and was fixed.

## Architecture

```
Mobile money provider ──POST /transactions/score──▶  FastAPI ── rules engine ─┐
  (one call per tx,          (provider key)             │      + isolation    ├─▶ allow / step-up / hold + reasons
   SIM-swap events)                                      │        forest       ┘
                                                         ▼
                              SQLite/PostgreSQL: transactions, cases, alerts, keys, hash-chained audit log
                                                         ▲
     Analyst browser ── React dashboard (/app) ──────────┘  (analyst key; every action audited)
     Customer phone  ── SMS/USSD reply ── provider gateway ──▶ POST /alerts/{id}/respond (provider key)
```

## Security in brief

Keys are stored hashed and each has a role. There are per-key rate limits and brute-force lockout, strict input
validation, replay detection, a strict Content Security Policy, a tamper-evident audit log with external checkpoints,
and hash-pinned model files. Phone numbers are replaced by a keyed hash. A Sprint 5 review fixed 10 findings
(2 high, 5 medium, 3 low), and fixes 1–8 have regression tests. Scans: `pip-audit` and `npm audit` are clean.
Details and the production checklist are in [SECURITY.md](SECURITY.md).

## Run the checks

```bash
python -m pytest -q          # 69 tests: engine, API security, ML, operations, dashboard, security review
python -m payguard.evaluate  # rules-only metrics per scenario
python -m payguard.ml_eval   # rules vs ML vs hybrid, writes reports/ (about 10 s)
```

## Project layout

| Path | Purpose |
|---|---|
| `payguard/simulator.py` | Synthetic traffic: normal behaviour, legitimate look-alikes, 5 fraud scenarios |
| `payguard/rules.py`, `engine.py`, `config.py` | Explainable rules, per-account state, thresholds |
| `payguard/features.py`, `ml.py`, `train.py` | 16 shared features, isolation forest, percentile risk, hash-pinned loading |
| `payguard/ml_eval.py`, `evaluate.py`, `dataset.py` | Honest evaluation, writes `reports/` |
| `payguard/api.py`, `routes_ops.py` | Scoring API; cases, alerts, mule suspects, stats; security headers |
| `payguard/auth.py`, `ratelimit.py`, `audit.py`, `security.py` | Keys and roles, limits, audit chain, keyed hashing |
| `payguard/db.py` | SQLAlchemy tables; replays history into the engine on start-up |
| `payguard/manage.py` | CLI: `create-key`, `verify-audit [--checkpoint]`, `audit-checkpoint` |
| `payguard/demo.py`, `demo_feed.py`, `live_attack.py` | One-command demo, simulated feed, live SIM-swap attack |
| `web/` | React dashboard (Vite). `npm run build` → served by the API at `/app` |
| `dashboard/app.py` | Earlier Streamlit dashboard (`python -m payguard.demo --ui streamlit`) |
| `tests/` | 69 tests |

## API

All calls send `X-API-Key`. Admin keys can use every endpoint.

| Endpoint | Role |
|---|---|
| `GET /health` | public |
| `GET /me` | any key |
| `POST /transactions/score`, `POST /events/sim-change`, `POST /alerts/{id}/respond` | provider |
| `GET /transactions[?flagged=true\|decision=…\|account_id=…]`, `GET /transactions/{id}` | analyst |
| `GET /cases`, `POST /cases/{id}/claim`, `POST /cases/{id}/resolve` | analyst |
| `GET /alerts`, `GET /mule-suspects`, `GET /stats/summary`, `GET /audit` | analyst |
| `GET /audit/verify`, `POST /admin/keys`, `GET /admin/keys`, `POST /admin/keys/{id}/revoke` | admin |

Scoring is idempotent: re-sending the same transaction returns the stored result. Reusing a `tx_id` with different
details is refused (`409`).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./payguard.db` | PostgreSQL supported (`docker-compose.yml`, not yet tested) |
| `PAYGUARD_ENV` | `development` | `production` turns off `/docs` and enforces a real hashing secret |
| `PAYGUARD_HASH_SECRET` | dev value | ≥ 32 characters, required in production |
| `PAYGUARD_MODEL`, `PAYGUARD_MODEL_SHA256` | none | Enable the ML layer and pin the model file |
| `PAYGUARD_RATE_LIMIT_PER_MIN` | 120 | Per key |
| `PAYGUARD_AUTH_FAIL_LIMIT` | 10 | Bad keys per minute per address before lockout |
| `PAYGUARD_MAX_FUTURE_HOURS` | 24 | Reject timestamps further ahead than this (0 disables) |

## Known limits

- Simulated data. The scenarios, rules and features were all written by the same person, so the numbers are optimistic.
- Any one-at-a-time scorer misses the first victims of a mule burst and the first cash-outs of a drain. The mule-suspects
  view recovers the first group afterwards.
- The account-takeover fan-out pattern is mostly missed (7 %). The ML weight is deliberately conservative.
- Single worker process: scoring state and rate limits are held in memory and rebuilt from the database at start-up.
- Transactions must arrive in time order per account.
- Tested on SQLite only.

## How it was built (solo, five sprints)

1. Simulator, rules engine, scoring API, evaluation
2. Persistence, API keys with roles, audit log, rate limiting
3. Isolation-forest layer, compared honestly against the rules
4. Analyst dashboards (Streamlit, then React), case queue, alert simulator, mule detection
5. Security review and fixes, live-attack demo, documentation, pitch
