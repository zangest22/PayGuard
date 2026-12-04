import { useEffect } from 'react'
import BarChart, { ChartLegend } from '../components/BarChart'
import { ErrorBox, Skeleton } from '../components/ui'
import { count, kwacha, pct, ruleLabel, when } from '../format'
import { useApi, useAuthGuard } from '../hooks'

export default function Overview({ session, go, onAuthError }) {
  const key = session.analystKey
  const stats = useApi(key, '/stats/summary')
  const cases = useApi(key, '/cases', { status: 'open', limit: 4 })
  const mules = useApi(key, '/mule-suspects', { hours: 336, min_senders: 4, burst_minutes: 60 })
  useAuthGuard(stats.error, onAuthError)

  useEffect(() => {                                  // live-ish: refresh every 15 s
    const t = setInterval(() => { stats.reload(); cases.reload(); mules.reload() }, 15000)
    return () => clearInterval(t)
  }, [stats.reload, cases.reload, mules.reload])

  const s = stats.data
  const muleMoney = (mules.data || []).reduce((a, m) => a + m.unflagged_amount, 0)
  const muleMissed = (mules.data || []).reduce((a, m) => a + m.unflagged_payments, 0)
  const topMax = s?.top_rules?.[0]?.count || 1

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Overview</h1>
          <p>What PayGuard caught, and what still needs a person.</p>
        </div>
      </div>
      <ErrorBox error={stats.error} />

      <div className="bento">
        {/* hero */}
        <div className="tile dark span-2">
          <div className="eyebrow">Transactions scored</div>
          <div className="big xl">{s ? count(s.total_transactions) : '—'}</div>
          <div className="sub">
            {s ? <>{count(s.flagged.hold + s.flagged.step_up)} flagged, {pct(s.flag_rate)} of traffic. Each scored in about 20 ms.</> : ' '}
          </div>
        </div>

        <div className="tile link chev" onClick={() => go('transactions')}>
          <div className="eyebrow"><span className="dot hold" />Held outright</div>
          <div className="big">{s ? count(s.flagged.hold) : '—'}</div>
          <div className="sub">Money stopped until reviewed</div>
        </div>

        <div className="tile link chev" onClick={() => go('transactions')}>
          <div className="eyebrow"><span className="dot step" />Step-up</div>
          <div className="big">{s ? count(s.flagged.step_up) : '—'}</div>
          <div className="sub">Customer asked to confirm</div>
        </div>

        {/* chart */}
        <div className="tile span-3 row-2">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
            <div>
              <div className="eyebrow">Flagged per day</div>
              <h2>Held and step-up decisions</h2>
            </div>
            <ChartLegend />
          </div>
          {s ? (s.flagged_by_day.length ? <BarChart data={s.flagged_by_day} height={300} /> : <div className="empty">Nothing flagged yet.</div>)
             : <Skeleton h={300} style={{ marginTop: 16 }} />}
        </div>

        <div className="tile link chev row-2" onClick={() => go('cases')}>
          <div className="eyebrow">Review queue</div>
          <h2>Cases</h2>
          <div className="trio">
            <div>{s ? s.cases.open : '—'}<span>Open</span></div>
            <div>{s ? s.cases.in_review : '—'}<span>In review</span></div>
            <div>{s ? s.cases.resolved : '—'}<span>Resolved</span></div>
          </div>
          <div className="list" style={{ marginTop: 18 }}>
            {(cases.data || []).map((c) => (
              <div className="list-row" key={c.id}>
                <span className={`dot ${c.priority === 'high' ? 'hold' : 'step'}`} />
                <span className="grow">{kwacha(c.amount)} {c.tx_type.replace('_', '-')}</span>
                <span className="muted" style={{ fontSize: 12 }}>{when(c.tx_time)}</span>
              </div>
            ))}
          </div>
        </div>

        {/* signals */}
        <div className="tile span-2">
          <div className="eyebrow">Why transactions were flagged</div>
          <h2>Top signals</h2>
          <div className="bars">
            {(s?.top_rules || []).slice(0, 6).map((r) => (
              <div className="bar-row" key={r.rule}>
                <div className="lbl"><span>{ruleLabel(r.rule)}</span><span className="num muted">{r.count}</span></div>
                <div className="bar-track"><div className="bar-fill" style={{ width: `${(r.count / topMax) * 100}%` }} /></div>
              </div>
            ))}
          </div>
        </div>

        <div className="tile link chev" onClick={() => go('mules')}>
          <div className="eyebrow">Mule suspects, last 14 days</div>
          <div className="big">{mules.data ? mules.data.length : '—'}</div>
          <div className="sub">
            {mules.data ? <>{muleMissed} earlier payments got through, worth <b>{kwacha(muleMoney)}</b></> : ' '}
          </div>
        </div>

        <div className="tile">
          <div className="eyebrow">Analyst precision</div>
          <div className="big">{s?.reviewed_precision != null ? pct(s.reviewed_precision, 0) : 'n/a'}</div>
          <div className="sub">
            {s ? <>{s.reviewed.confirmed_fraud} confirmed fraud, {s.reviewed.false_positive} false alarms</> : ' '}
          </div>
        </div>

        <div className="tile link chev span-4" onClick={() => go('alerts')} style={{ minHeight: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 28, flexWrap: 'wrap' }}>
            <div style={{ flex: '1 1 260px' }}>
              <div className="eyebrow">Customer alerts (SMS / USSD)</div>
              <h2>Replies from customers</h2>
              <div className="sub">“2” blocks at once. “1” only releases plain step-ups, never after a SIM change.</div>
            </div>
            {s && [['Waiting', s.alerts.pending], ['Approved', s.alerts.approved], ['Blocked', s.alerts.blocked]].map(([l, v]) => (
              <div key={l} style={{ minWidth: 110 }}>
                <div style={{ fontSize: 40, fontWeight: 600, letterSpacing: '-.03em' }}>{v}</div>
                <div className="muted" style={{ fontSize: 13 }}>{l}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </>
  )
}
