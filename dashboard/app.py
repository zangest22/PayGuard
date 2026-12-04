"""PayGuard analyst dashboard (Streamlit). Talks to the PayGuard API only, so roles, rate limits and the
audit log apply to everything done here.

    streamlit run dashboard/app.py

Run it locally or behind your own authentication: Streamlit itself has no login. All data is synthetic.
"""
import os

import httpx
import pandas as pd
import streamlit as st

st.set_page_config(page_title="PayGuard analyst dashboard", layout="wide")

# Validated categorical slots 1 and 2 (blue, orange). Meaning is also written in text, never colour alone.
BLUE, ORANGE = "#2a78d6", "#eb6834"


# ---------------------------------------------------------------------------- connection
def connection():
    st.sidebar.header("Connection")
    api = st.sidebar.text_input("API address", os.environ.get("PAYGUARD_API", "http://127.0.0.1:8000"))
    analyst = st.sidebar.text_input("Analyst API key", os.environ.get("PAYGUARD_ANALYST_KEY", ""), type="password")
    provider = st.sidebar.text_input("Provider API key (phone simulator only)",
                                     os.environ.get("PAYGUARD_PROVIDER_KEY", ""), type="password")
    st.sidebar.caption("Keys are kept in this browser session only. The phone simulator needs a provider key because "
                       "customer replies arrive through the provider's gateway.")
    return api.rstrip("/"), analyst, provider


def call(base, key, method, path, **kwargs):
    """Call the API; show a readable error and return None on failure."""
    try:
        r = httpx.request(method, base + path, headers={"X-API-Key": key}, timeout=20, **kwargs)
    except httpx.HTTPError as e:
        st.error(f"Cannot reach the API at {base}. Is it running? ({e.__class__.__name__})")
        return None
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", r.text)
        except ValueError:
            detail = r.text
        st.error(f"API error {r.status_code}: {detail}")
        return None
    return r.json()


def reasons_text(reasons) -> str:
    return "; ".join(r["message"] for r in reasons)


# ---------------------------------------------------------------------------- tabs
def tab_overview(base, key):
    s = call(base, key, "GET", "/stats/summary")
    if s is None:
        return
    flagged = s["flagged"]["step_up"] + s["flagged"]["hold"]
    c = st.columns(5)
    c[0].metric("Transactions scored", f"{s['total_transactions']:,}")
    c[1].metric(f"Flagged ({s['flag_rate']:.1%} of traffic)", f"{flagged:,}")
    c[2].metric("Held outright", f"{s['flagged']['hold']:,}")
    c[3].metric("Cases to review", f"{s['cases']['open'] + s['cases']['in_review']:,}")
    p = s["reviewed_precision"]
    c[4].metric("Precision on reviewed cases", f"{p:.0%}" if p is not None else "n/a",
                help="Of the cases analysts have resolved, the share confirmed as fraud. Needs resolved cases to show.")

    left, right = st.columns(2)
    with left:
        st.subheader("Flagged transactions per day")
        if s["flagged_by_day"]:
            df = pd.DataFrame(s["flagged_by_day"]).set_index("day").rename(columns={"step_up": "Step-up", "hold": "Held"})
            st.bar_chart(df[["Step-up", "Held"]], color=[BLUE, ORANGE])
        else:
            st.info("Nothing flagged yet.")
    with right:
        st.subheader("Rules and signals behind alerts")
        if s["top_rules"]:
            df = pd.DataFrame(s["top_rules"]).rename(columns={"rule": "Signal", "count": "Alerts"})
            st.dataframe(df, hide_index=True, width="stretch", column_config={
                "Alerts": st.column_config.ProgressColumn("Alerts", format="%d", min_value=0, max_value=int(df["Alerts"].max()))})
        else:
            st.info("No alerts yet.")

    a = s["alerts"]
    st.caption(f"Customer alerts: {a['pending']} waiting for a reply, {a['approved']} approved, {a['blocked']} blocked.  "
               f"Reviewed cases: {s['reviewed']['confirmed_fraud']} confirmed fraud, {s['reviewed']['false_positive']} false alarms.")


def tab_flagged(base, key):
    c = st.columns([1, 2, 1])
    decision = c[0].selectbox("Decision", ["all flagged", "hold", "step_up"])
    account = c[1].text_input("Account contains", "")
    limit = c[2].slider("Rows", 10, 500, 100)
    params = {"limit": limit, **({"decision": decision} if decision != "all flagged" else {"flagged": "true"})}
    rows = call(base, key, "GET", "/transactions", params=params)
    if rows is None:
        return
    rows = [r for r in rows if account in r["account_id"]]
    if not rows:
        st.info("No flagged transactions match.")
        return
    df = pd.DataFrame([{"Time": r["timestamp"].replace("T", " ")[:16], "Transaction": r["tx_id"], "Account": r["account_id"],
                        "Recipient": r["recipient_id"], "Type": r["tx_type"], "Amount (K)": r["amount"],
                        "Score": r["score"], "Decision": r["decision"], "Signals": ", ".join(x["rule"] for x in r["reasons"])} for r in rows])
    st.dataframe(df, hide_index=True, width="stretch")
    chosen = st.selectbox("Inspect a transaction", [r["tx_id"] for r in rows])
    detail = next(r for r in rows if r["tx_id"] == chosen)
    st.write(f"**{detail['decision'].upper()}**, score {detail['score']:.2f}")
    st.table(pd.DataFrame([{"Signal": r["rule"], "Weight": r["weight"], "Explanation": r["message"]}
                           for r in detail["reasons"]]))


def tab_cases(base, key):
    status = st.radio("Show", ["open", "in_review", "resolved", "all"], horizontal=True)
    cases = call(base, key, "GET", "/cases", params={"limit": 200, **({} if status == "all" else {"status": status})})
    if cases is None:
        return
    if not cases:
        st.info("No cases in this state.")
        return
    st.caption(f"{len(cases)} case(s). Held (high priority) cases are listed first. Showing up to 25.")
    for cs in cases[:25]:
        title = f"#{cs['id']}  |  {cs['priority'].upper()}  |  K{cs['amount']:,.0f} {cs['tx_type']}  |  {cs['status']}"
        with st.expander(title):
            d = st.columns(4)
            d[0].write(f"**Account**\n\n{cs['account_id']}")
            d[1].write(f"**Recipient**\n\n{cs['recipient_id'] or 'n/a'}")
            d[2].write(f"**Time**\n\n{cs['tx_time'].replace('T', ' ')[:16]}")
            d[3].write(f"**Score**\n\n{cs['score']:.2f} ({cs['decision']})")
            for r in cs["reasons"]:
                st.write(f"- {r['message']}")
            if cs["note"]:
                st.text(f"Notes: {cs['note']}")      # plain text: notes are user input, not Markdown
            if cs["assigned_to"]:
                st.caption(f"Assigned to {cs['assigned_to']}")
            if cs["status"] == "resolved":
                st.write(f"Outcome: **{cs['outcome'].replace('_', ' ')}**")
                continue
            if cs["status"] == "open" and st.button("Claim this case", key=f"claim{cs['id']}"):
                if call(base, key, "POST", f"/cases/{cs['id']}/claim") is not None:
                    st.rerun()
            with st.form(f"resolve{cs['id']}"):
                outcome = st.selectbox("Outcome", ["confirmed_fraud", "false_positive"], key=f"outcome{cs['id']}",
                                       format_func=lambda x: x.replace("_", " "))
                note = st.text_input("Note (optional)", key=f"note{cs['id']}", max_chars=500)
                if st.form_submit_button("Resolve case"):
                    if call(base, key, "POST", f"/cases/{cs['id']}/resolve", json={"outcome": outcome, "note": note or None}) is not None:
                        st.rerun()


def tab_mules(base, key):
    st.write("Recipients that many people paid for the **first time within a short burst**. The live rule can only flag the "
             "later payers; this looks back and finds the **earlier victims whose payments went through**.")
    c = st.columns(3)
    hours = c[0].slider("Look back (hours, ending at the newest transaction)", 1, 720, 336)
    min_senders = c[1].slider("Minimum first-time senders", 2, 20, 4)
    burst = c[2].slider("...within (minutes)", 5, 240, 60)
    data = call(base, key, "GET", "/mule-suspects", params={"hours": hours, "min_senders": min_senders, "burst_minutes": burst})
    if data is None:
        return
    if not data:
        st.info("No suspects with these settings.")
        return
    m = st.columns(3)
    m[0].metric("Suspect recipients", len(data))
    m[1].metric("Payments not caught live", f"{sum(d['unflagged_payments'] for d in data):,}")
    m[2].metric("Money in those payments", f"K{sum(d['unflagged_amount'] for d in data):,.0f}")
    df = pd.DataFrame([{"Recipient": d["recipient_id"], "First-time senders": d["new_senders"], "In one burst": d["burst_senders"],
                        "Share of all senders": f"{d['share_new_senders']:.0%}", "Total (K)": d["total_amount"],
                        "Caught live": d["flagged_payments"], "Not caught": d["unflagged_payments"],
                        "Not caught (K)": d["unflagged_amount"], "First seen": d["first_seen"].replace("T", " ")[:16],
                        "Last seen": d["last_seen"].replace("T", " ")[:16]} for d in data])
    st.dataframe(df, hide_index=True, width="stretch")
    st.caption("A busy shop also receives many first-time payers. A mule usually has a share near 100% and a short time span: "
               "check the senders before acting.")


def tab_phone(base, analyst, provider):
    st.write("Simulates the SMS/USSD alert a customer receives, and their reply. Replies reach PayGuard through the "
             "provider's gateway, so this tab needs a provider key.")
    alerts = call(base, analyst, "GET", "/alerts", params={"status": "pending", "limit": 50})
    if alerts is None:
        return
    if not alerts:
        st.info("No alerts waiting for a reply.")
        return
    picked = st.selectbox("Alert", alerts, format_func=lambda a: f"#{a['id']}  |  account {a['account_id'][:10]}  |  "
                                                                f"{'can approve' if a['can_self_approve'] else 'block only'}")
    with st.container(border=True):
        st.caption(f"SMS to account {picked['account_id'][:10]}")
        st.markdown("**" + picked["message"].replace("*", "\\*") + "**")    # masked ids contain * (Markdown)
        if not picked["can_self_approve"]:
            st.caption("Approval is not accepted by reply for this alert (hold, or a recent SIM change: the reply could come "
                       "from a fraudster).")
        c = st.columns(2)
        reply = "1" if c[0].button("Reply 1 (approve)", key=f"r1_{picked['id']}") else ("2" if c[1].button("Reply 2 (block)", key=f"r2_{picked['id']}") else None)
    if reply:
        if not provider:
            st.warning("Add a provider API key in the sidebar to reply as the customer.")
            return
        result = call(base, provider, "POST", f"/alerts/{picked['id']}/respond", json={"reply": reply, "account_id": picked["account_id"]})
        if result is not None:
            (st.success if result["status"] in ("approved", "blocked") else st.warning)(
                f"Reply sent. Customer sees: \"{result['message']}\"")


# ---------------------------------------------------------------------------- page
st.title("PayGuard analyst dashboard")
st.caption("Prototype on synthetic data. Every action here is authenticated and written to the audit log.")
base, analyst_key, provider_key = connection()
if not analyst_key:
    st.info("Enter an analyst API key in the sidebar (create one with `python -m payguard.manage create-key "
            "--name me --role analyst`).")
    st.stop()

t1, t2, t3, t4, t5 = st.tabs(["Overview", "Flagged transactions", "Cases", "Mule suspects", "Alert simulator"])
with t1:
    tab_overview(base, analyst_key)
with t2:
    tab_flagged(base, analyst_key)
with t3:
    tab_cases(base, analyst_key)
with t4:
    tab_mules(base, analyst_key)
with t5:
    tab_phone(base, analyst_key, provider_key)
