import { useEffect, useState } from 'react'
import { ErrorBox } from '../components/ui'
import { count, kwacha, pct, when } from '../format'
import { useApi, useAuthGuard } from '../hooks'

function Range({ label, value, set, min, max, step = 1, unit }) {
  return (
    <label className="range">
      <span>{label}: <output>{value}{unit}</output></span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => set(Number(e.target.value))} />
    </label>
  )
}

export default function Mules({ session, onAuthError }) {
  const [hours, setHours] = useState(336)
  const [minSenders, setMinSenders] = useState(4)
  const [burst, setBurst] = useState(60)
  // debounce the sliders so dragging doesn't fire a request per pixel
  const [p, setP] = useState({ hours, min_senders: minSenders, burst_minutes: burst })
  useEffect(() => {
    const t = setTimeout(() => setP({ hours, min_senders: minSenders, burst_minutes: burst }), 250)
    return () => clearTimeout(t)
  }, [hours, minSenders, burst])

  const res = useApi(session.analystKey, '/mule-suspects', p, [p.hours, p.min_senders, p.burst_minutes])
  useAuthGuard(res.error, onAuthError)
  const list = res.data || []
  const missed = list.reduce((a, m) => a + m.unflagged_payments, 0)
  const money = list.reduce((a, m) => a + m.unflagged_amount, 0)

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Mule suspects</h1>
          <p>Accounts paid by many first-time senders in a short burst. The live rule only catches the later payers;
            this looks back and finds the earlier victims whose money went through.</p>
        </div>
      </div>
      <ErrorBox error={res.error} />

      <div className="bento" style={{ gridAutoRows: 'minmax(130px, auto)' }}>
        <div className="tile span-2">
          <div className="eyebrow">Settings</div>
          <div className="controls" style={{ marginTop: 18 }}>
            <Range label="Look back" value={hours} set={setHours} min={6} max={720} step={6} unit=" h" />
            <Range label="Minimum new senders" value={minSenders} set={setMinSenders} min={2} max={20} />
            <Range label="Within" value={burst} set={setBurst} min={5} max={240} step={5} unit=" min" />
          </div>
        </div>
        <div className="tile">
          <div className="eyebrow">Suspect accounts</div>
          <div className="big">{res.data ? list.length : '—'}</div>
        </div>
        <div className="tile dark">
          <div className="eyebrow">Missed by live scoring</div>
          <div className="big" style={{ fontSize: 44 }}>{res.data ? kwacha(money) : '—'}</div>
          <div className="sub">in {count(missed)} payment{missed === 1 ? '' : 's'}</div>
        </div>

        {list.map((m) => {
          const caughtShare = m.flagged_payments / (m.flagged_payments + m.unflagged_payments || 1)
          return (
            <div className="tile span-2" key={m.recipient_id}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}>
                <h2 style={{ margin: 0 }}>{m.recipient_id}</h2>
                <span className="badge hold">{m.burst_senders} new senders in one burst</span>
              </div>
              <div className="sub">{when(m.first_seen)} – {when(m.last_seen)} · {pct(m.share_new_senders, 0)} of its senders were new</div>
              <div className="kv" style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}>
                <div><span>Received</span><b>{kwacha(m.total_amount)}</b></div>
                <div><span>Caught live</span><b>{m.flagged_payments} payments</b></div>
                <div><span>Got through</span><b>{m.unflagged_payments} · {kwacha(m.unflagged_amount)}</b></div>
              </div>
              <div style={{ marginTop: 16 }}>
                <div className="bar-track" style={{ height: 10 }} aria-label={`${pct(caughtShare, 0)} of payments caught live`}>
                  <div className="bar-fill" style={{ width: `${caughtShare * 100}%` }} />
                </div>
                <div className="meter-legend"><span>Caught live {pct(caughtShare, 0)}</span><span>Got through {pct(1 - caughtShare, 0)}</span></div>
              </div>
              <div className="sub" style={{ marginTop: 12 }}>Senders: {m.sender_ids.join(', ')}{m.new_senders > m.sender_ids.length ? ' …' : ''}</div>
            </div>
          )
        })}
        {res.data && !list.length && <div className="tile span-4"><div className="empty">No suspects with these settings.</div></div>}
      </div>
      <p className="note" style={{ marginTop: 20 }}>A busy shop also gains many first-time payers. Mules usually show a share near 100% inside a
        very short burst. Check the senders before acting.</p>
    </>
  )
}
