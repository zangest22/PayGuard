# PayGuard live demo script (5 minutes)

## Before you go on stage (15 minutes ahead)

1. Laptop on mains power, notifications off, browser zoom at 110 % so the back row can read it.
2. Terminal 1: `python -m payguard.demo`. Wait for "Sign in with:". This takes about a minute because it trains the
   model and loads 1,716 simulated transactions.
3. Sign in to `http://127.0.0.1:8000/app/` with **both** keys from terminal 1.
4. Terminal 2: type `python -m payguard.live_attack --key <provider key>`, but **don't press Enter**. Set a large font.
5. Have the backup ready: the `screenshots/` folder and a 3-minute screen recording of this script (see "If it fails").
6. Reset between rehearsals by stopping terminal 1 and starting it again. It deletes `demo.db` and rebuilds.

Everything runs on the laptop, so it needs no internet.

---

## 0:00 – 0:40  The problem (Overview page, say this while it is on screen)

> "Mobile money is how Zambia pays: wages, school fees, a transfer to family in the village. Fraud has followed it.
> The most damaging attack is the SIM swap: a criminal convinces the network to move your number to their SIM, and
> within minutes your wallet is cashed out at an agent. Too often, the money is gone before anyone notices.
> PayGuard scores every transaction in about 20 milliseconds, before it completes."

Point at the tiles: **1,716 transactions scored, 58 flagged (3.4 %), 30 held outright.**

## 0:40 – 1:50  Live attack (terminal 2, then the dashboard)

> "Let me attack it live. This account behaves normally for a few days, then its SIM is swapped, and 25 minutes later
> someone tries to cash out K4,500."

Press **Enter**. Read out the result as it prints:

> "Held. Score 1.00, and it says why in plain language: SIM changed 25 minutes ago, a large cash-out right after a
> swap, 34 times the usual amount, and the machine-learning layer independently agrees it is unusual."

Switch to the browser, then **Cases**. The new case is at the top (held cases come first). Click it.

> "The analyst sees the same reasons, the score against both thresholds, and can claim the case."

Click **Claim case**.

## 1:50 – 2:50  The customer's side (Customer alerts)

Open **Customer alerts** and select the alert for the live account (it is at the top).

> "The customer gets an SMS. Here's the important design decision. A fraudster who holds the swapped SIM receives
> this SMS too. So replying '1, it was me' **cannot** release a payment after a SIM swap."

Tap **1 · It was me** and show the refusal.

> "Only '2, not me' is trusted from the phone, because blocking is always safe. Releasing it needs the real customer
> to show ID at support."

## 2:50 – 3:40  What a one-at-a-time check misses (Mule suspects)

> "Fraudsters move stolen money through mule accounts. Each payment looks innocent on its own, so the first victims
> always get through. PayGuard looks back at bursts of first-time payers."

Point at the dark tile: **3 mule accounts, K10,031 in 11 payments that got through live.**

> "That's money an investigator can now chase, and the victims can now be called."

## 3:40 – 4:30  Trust (Transactions, then say it)

Open **Transactions**, click a step-up row, and point at the reasons.

> "Every decision is explainable, and every action, by a person or the system, goes into a tamper-evident audit log.
> Keys have roles, and an analyst cannot overwrite a colleague's case. We ran a security review on our own code, fixed
> ten findings and added tests for them. 69 automated tests pass."

## 4:30 – 5:00  Close

> "On simulated data, the hybrid flags 56 % of fraud while touching 1.4 % of honest transactions, and catches every
> SIM-swap cash-out. It plugs into a provider through one API call per transaction. Next: a pilot on real, anonymised
> transaction data with a mobile money operator. That's what we're asking for."

---

## Likely judge questions

| Question | Short answer |
|---|---|
| "Is this real data?" | No, it is simulated, and we say so everywhere. The numbers show the method works on the patterns we modelled. A pilot on real, anonymised data is the next step. |
| "Won't 1.4 % false alarms annoy customers?" | The rules alone flag just 0.06 % of honest transactions; the ML layer adds the rest, and an ML-only flag is always a step-up (one SMS), never a block. The threshold is a dial: at 0.60 it drops to 0.3 %, catching less fraud (41 %). |
| "How fast is it?" | About 20 ms per transaction on a laptop, including the model, database and audit log. |
| "Why not just ML?" | Rules give the reasons that regulators and analysts need, and they catch the known scams perfectly. ML catches the unusual. Each covers the other's blind spot. |
| "What about privacy?" | Phone numbers are replaced by a keyed hash before analysis. No real customer data is used. A real deployment starts with a data protection impact assessment under the Data Protection Act, 2021. |
| "What can't it catch?" | Account-takeover fan-out (7 % flagged) and the first victims of a mule burst, which no one-at-a-time scorer can catch. The mule-suspects view recovers the latter afterwards. We show these honestly. |
| "Who would buy it?" | Mobile money operators and banks with wallets. It is also useful to the regulator as a shared scam-pattern feed. |

## If it fails

- **API won't start:** port 8000 is busy. Run `python -m payguard.demo --api-port 8010` and open `:8010/app/`.
- **Browser blank:** the frontend was not built. Run `cd web && npm run build`, or use `--ui streamlit`.
- **Live attack errors with 401:** the provider key was copied wrong. Copy it again from terminal 1.
- **Anything else:** switch to the screen recording calmly and keep talking. The script still works.
