import { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorBox, Segmented, Shield } from '../components/ui'
import { when } from '../format'
import { useApi, useAuthGuard } from '../hooks'

const FILTERS = [['pending', 'Waiting'], ['approved', 'Approved'], ['blocked', 'Blocked'], ['', 'All']]
const STATUS = { pending: ['badge', 'Waiting'], approved: ['badge good', '✓ Approved'], blocked: ['badge bad', '✕ Blocked'] }

export default function Alerts({ session, onAuthError }) {
  const [status, setStatus] = useState('pending')
  const list = useApi(session.analystKey, '/alerts', { status, limit: 100 }, [status])
  useAuthGuard(list.error, onAuthError)
  const alerts = list.data || []
  const [selectedId, setSelectedId] = useState(null)
  const selected = alerts.find((a) => a.id === selectedId) || alerts[0]
  useEffect(() => { if (alerts.length && !alerts.some((a) => a.id === selectedId)) setSelectedId(alerts[0].id) }, [alerts, selectedId])

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Customer alerts</h1>
          <p>The SMS a customer receives when a payment is flagged, and what happens when they reply.</p>
        </div>
        <Segmented options={FILTERS} value={status} onChange={setStatus} label="Alert status" />
      </div>
      <ErrorBox error={list.error} />
      {!session.providerKey && (
        <div className="error" style={{ marginBottom: 20 }}>
          Replies arrive through the mobile provider's gateway, so sending one needs a provider key. Sign out and add one to try it.
        </div>
      )}
      <div className="phone-stage">
        <div className="tile" style={{ paddingBottom: 14 }}>
          <div className="eyebrow">{alerts.length} alert{alerts.length === 1 ? '' : 's'}</div>
          {!alerts.length && !list.loading && <div className="empty">No alerts here.</div>}
          <div className="list">
            {alerts.map((a) => (
              <button key={a.id} className="list-row" onClick={() => setSelectedId(a.id)}
                      style={{ background: a.id === selected?.id ? '#eef5fd' : 'transparent', border: 0, borderTop: '1px solid var(--line)',
                               textAlign: 'left', cursor: 'pointer', borderRadius: 10, padding: '12px 10px' }}>
                <span className="grow">
                  <b style={{ fontWeight: 600 }}>{a.account_id}</b>
                  <span className="muted"> · {a.can_self_approve ? 'customer may approve' : 'block only'}</span>
                </span>
                <span className="muted" style={{ fontSize: 12 }}>{when(a.created_at)}</span>
                <span className={STATUS[a.status][0]}>{STATUS[a.status][1]}</span>
              </button>
            ))}
          </div>
        </div>
        {selected ? <Phone key={selected.id} alert={selected} providerKey={session.providerKey} onChange={list.reload} />
                  : <div />}
      </div>
    </>
  )
}

function Phone({ alert, providerKey, onChange }) {
  const [thread, setThread] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const done = alert.status !== 'pending' || thread.some((m) => m.final)

  async function reply(r) {
    setBusy(true); setError(null)
    setThread((t) => [...t, { out: true, text: r }])
    try {
      const res = await api(providerKey, `/alerts/${alert.id}/respond`, { method: 'POST', body: { reply: r, account_id: alert.account_id } })
      setThread((t) => [...t, { out: false, text: res.message, final: res.status !== 'pending' }])
      if (res.status !== 'pending') setTimeout(onChange, 1200)
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <div className="phone" aria-label={`SMS to ${alert.account_id}`}>
        <div className="screen">
          <div className="island" />
          <div className="sms-head">
            <div className="avatar"><Shield color="transparent" check="#fff" /></div>
            <b>PayGuard</b>
          </div>
          <div className="thread">
            <div className="stamp">{alert.channel.toUpperCase()} · {when(alert.created_at)}</div>
            <div className="bubble in">{alert.message}</div>
            {thread.map((m, i) => <div key={i} className={`bubble ${m.out ? 'out' : 'in'}`}>{m.text}</div>)}
            {alert.status !== 'pending' && !thread.length && (
              <div className="stamp">Customer already replied: {alert.status}</div>
            )}
          </div>
          <div className="keys">
            <button disabled={!providerKey || busy || done} onClick={() => reply('1')}>1 · It was me</button>
            <button disabled={!providerKey || busy || done} onClick={() => reply('2')} style={{ color: '#c9342b' }}>2 · Not me</button>
          </div>
        </div>
      </div>
      <p className="note" style={{ maxWidth: 340, marginTop: 16 }}>
        {alert.can_self_approve
          ? 'Plain step-up: the customer can release it by replying 1.'
          : 'Held, or the SIM changed recently: a reply of 1 could come from the fraudster holding the SIM, so only support can release it.'}
      </p>
      <ErrorBox error={error} />
    </div>
  )
}
