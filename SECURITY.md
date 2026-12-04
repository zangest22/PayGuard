# PayGuard security review (Sprint 5)

PayGuard is a prototype that runs on synthetic data. This review covers the API, the scoring engine, the React and
Streamlit dashboards and the build. I wrote it myself, so it is a self-review, not an independent audit.

## What we protect, and from whom

| Asset | Why it matters |
|---|---|
| Scoring verdicts | A forged or replayed "allow" lets stolen money leave |
| Customer replies to alerts | A fraudster holding a swapped SIM will try to approve their own theft |
| Case decisions and the audit log | Insiders could hide fraud by rewriting history |
| API keys | Each key unlocks a role: provider, analyst or admin |
| Customer identifiers | Phone numbers are personal data (Zambia Data Protection Act, 2021) |

**Attackers considered:** an outside caller without a key, a SIM-swap fraudster replying to SMS alerts, a buggy or
compromised provider integration, a careless or dishonest analyst, and someone with write access to the database.

## Built-in controls (Sprints 1–4)

- API keys are random 32-byte tokens, shown once and stored only as SHA-256 hashes. Each key has a role, and the last
  admin key cannot be revoked.
- Each key has a rate limit, and repeated bad keys from one address are blocked for a while (brute force).
- Every flag, claim, resolution, customer reply and key change goes into a hash-chained audit log.
- Phone numbers are replaced with an HMAC-SHA256 hash, keyed by a secret, before any analytics.
- The ML model file is a Python pickle, which can run code when loaded. It only loads if its SHA-256 matches
  `PAYGUARD_MODEL_SHA256`.
- Approval by reply ("1") is never accepted after a SIM change or for a held transaction.
- The database is accessed only through SQLAlchemy with bound parameters. No SQL is built from strings.

## Automated scans

| Tool | Result |
|---|---|
| `bandit -r payguard dashboard` | 4 low-severity notes, all accepted: fixed `subprocess` commands in the demo launcher, and `random` used for synthetic data, not secrets |
| `pip-audit -r requirements.txt` | No known vulnerabilities |
| `npm audit` (web) | 0 vulnerabilities |

## Findings and fixes

Fixes 1–8 have regression tests in `tests/test_security_review.py`.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | High | **Unbounded input.** IDs had no length or character limits, and amounts had no upper limit. A caller could store megabyte-sized IDs, put newlines into logs and SMS text, or send an amount of `1e308` that turns averages into infinity | IDs must match `^[A-Za-z0-9_.:-]{1,64}$`. Amount must be > 0 and ≤ K10,000,000, with NaN and infinity rejected |
| 2 | High | **Replay with changed details.** Resending a used `tx_id` returned the stored verdict even if the amount or recipient had changed, so a "K100, allow" verdict could be presented for a K9,000 payment | A true retry still gets the stored result. A reused id with different details gets `409` and is written to the audit log |
| 3 | Medium | **Far-future timestamps.** One transaction dated 2099 would distort every per-account time window after it | Transactions and SIM-change events more than 24 h in the future are rejected (`PAYGUARD_MAX_FUTURE_HOURS`) |
| 4 | Medium | **Alert replies were not tied to the customer.** The provider endpoint accepted a reply for any alert id. A gateway bug, or a compromised integration, could answer another customer's alert | The reply must include the `account_id` the gateway received it from, and that must own the alert. A mismatch returns the same `404` as a missing alert, so alert ids cannot be probed, and it is logged |
| 5 | Medium | **Case takeover.** Any analyst could resolve a case another analyst had claimed, quietly overriding their review | Only the assigned analyst or an admin can resolve a case that is in review (`409` otherwise) |
| 6 | Medium | **Missing browser security headers.** Without a Content Security Policy, any injected script could read the API key from the dashboard tab | Added a strict CSP on `/app` (own scripts and styles only, no framing), plus `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store` on API responses. Checked in a real browser: no CSP violations |
| 7 | Medium | **Deleted audit entries could go unnoticed.** The hash chain proves entries were not edited, but someone with database access could delete the newest entries and the chain would still check out | `python -m payguard.manage audit-checkpoint` prints `ENTRIES:HASH`. Store it somewhere else (e.g. daily, by email). `verify-audit --checkpoint ENTRIES:HASH` then detects trimming. A test deletes the newest entry to prove it |
| 8 | Low | **Insecure defaults could reach production.** A public default HMAC secret would be used silently, and `/docs` exposed the full API map | With `PAYGUARD_ENV=production`, the API refuses to start hashing without a secret of at least 32 characters, and `/docs` and `/openapi.json` are switched off |
| 9 | Low | **Markdown injection in the Streamlit dashboard.** Analyst notes were rendered as Markdown, so a note could contain disguised links | Notes are shown as plain text |
| 10 | Low | **Unpinned dependencies.** A malicious future release could enter a fresh install | `requirements.lock` pins the exact Python versions tested. `web/package-lock.json` pins the npm tree |

## Accepted risks (prototype scope)

- **The API key sits in browser `sessionStorage`.** Script injection could read it. This is mitigated by the CSP, by
  React escaping all text (there is no `innerHTML`), by short-lived tabs and by rate limits. A bank deployment should
  sign analysts in through its own single sign-on (OIDC) with short-lived tokens instead of long-lived keys.
- **The Streamlit dashboard has no login of its own.** It is bound to 127.0.0.1 and talks only to the API, which still
  enforces roles. Use the React dashboard for anything shared.
- **Single worker.** Engine state and rate limits live in one process's memory. Several workers would need Redis or
  similar for shared state.
- **Client IP behind a proxy.** The failed-key limiter uses the connecting address. Behind a load balancer, configure
  uvicorn `--proxy-headers` with a trusted proxy list, or every caller looks like the proxy.
- **No TLS inside the app.** Terminate HTTPS at a reverse proxy (nginx or Caddy). Never send keys over plain HTTP.
- **SQLite by default.** It is fine for the demo. PostgreSQL support is written but has not been tested.

## Production checklist

1. Set `PAYGUARD_ENV=production`, a `PAYGUARD_HASH_SECRET` of 32 or more random characters, and `PAYGUARD_MODEL_SHA256`.
2. Put HTTPS in front, and restrict the API to the provider's and the bank's networks.
3. Create keys per person and per integration (`manage create-key`), and revoke them when people leave.
4. Run `manage audit-checkpoint` on a schedule and store the output off the server.
5. Install from `requirements.lock`, and run `pip-audit` and `npm audit` on every release.
6. Never load real customer data until a data protection impact assessment has been done under the Data Protection
   Act, 2021.

## Reporting

This is a competition prototype. If you find an issue, contact the author (GitHub: Keep27). Please don't open a public issue.
