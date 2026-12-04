import { useEffect, useState } from 'react'
import { api } from '../api'
import Reasons from '../components/Reasons'
import ScoreMeter from '../components/ScoreMeter'
import { DecisionBadge, ErrorBox, Segmented, StatusBadge } from '../components/ui'
import { kwacha, when } from '../format'
import { useApi, useAuthGuard } from '../hooks'

const FILTERS = [['open', 'Open'], ['in_review', 'In review'], ['resolved', 'Resolved'], ['', 'All']]

export default function Cases({ session, onAuthError }) {
  const key = session.analystKey
  const [status, setStatus] = useState('open')
  const list = useApi(key, '/cases', { status, limit: 200 }, [status])
  useAuthGuard(list.error, onAuthError)
  const [selectedId, setSelectedId] = useState(null)

  const cases = list.data || []
  const selected = cases.find((c) => c.id === selectedId) || cases[0]
  useEffect(() => { if (cases.length && !cases.some((c) => c.id === selectedId)) setSelectedId(cases[0].id) }, [cases, selectedId])

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Cases</h1>
          <p>Held transactions first. Claim a case, then confirm fraud or mark a false alarm.</p>
        </div>
        <Segmented options={FILTERS} value={status} onChange={setStatus} label="Case status" />
      </div>
      <ErrorBox error={list.error} />
      {!list.loading && !cases.length && <div className="tile"><div className="empty">No cases here. 🎉</div></div>}
      {cases.length > 0 && (
        <div className="split">
          <div className="case-list" role="list">
            {cases.map((c) => (
              <button className="case-card" key={c.id} aria-current={c.id === selected?.id} onClick={() => setSelectedId(c.id)} role="listitem">
                <div className="top">
                  <DecisionBadge decision={c.decision} />
                  <StatusBadge status={c.status} outcome={c.outcome} />
                </div>
                <div className="amt">{kwacha(c.amount)} <span className="muted" style={{ fontSize: 15, fontWeight: 500 }}>{c.tx_type.replace('_', '-')}</span></div>
                <div className="meta">#{c.id} · {c.account_id} → {c.recipient_id || '—'} · {when(c.tx_time)}</div>
              </button>
            ))}
          </div>
          {selected && <CaseDetail key={selected.id} c={selected} apiKey={key} onChange={list.reload} />}
        </div>
      )}
    </>
  )
}

function CaseDetail({ c, apiKey, onChange }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function act(path, body) {
    setBusy(true); setError(null)
    try { await api(apiKey, path, { method: 'POST', body }); onChange() }
    catch (e) { setError(e) }
    finally { setBusy(false) }
  }

  return (
    <div className="tile detail">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}>
        <div className="eyebrow">Case #{c.id} · {c.tx_id}</div>
        <div style={{ display: 'flex', gap: 8 }}><DecisionBadge decision={c.decision} /><StatusBadge status={c.status} outcome={c.outcome} /></div>
      </div>
      <div className="big" style={{ paddingTop: 10 }}>{kwacha(c.amount, 2)}<small>{c.tx_type.replace('_', '-')}</small></div>

      <div className="kv">
        <div><span>From account</span><b>{c.account_id}</b></div>
        <div><span>To</span><b>{c.recipient_id || '—'}</b></div>
        <div><span>Time (Lusaka)</span><b>{when(c.tx_time)}</b></div>
        <div><span>Assigned to</span><b>{c.assigned_to || '—'}</b></div>
      </div>

      <div style={{ marginTop: 26 }}>
        <div className="eyebrow">Risk score {c.score.toFixed(2)}</div>
        <ScoreMeter score={c.score} decision={c.decision} />
      </div>

      <div style={{ marginTop: 22 }}>
        <div className="eyebrow">Why PayGuard flagged it</div>
        <Reasons reasons={c.reasons} />
      </div>

      {c.note && <div className="sub" style={{ marginTop: 16 }}><b>Notes:</b> {c.note}</div>}

      {c.status !== 'resolved' && (
        <>
          <label className="field" style={{ marginTop: 22 }}>Note (optional)
            <textarea className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)}
                      placeholder="e.g. Called customer, they did not make this cash-out" />
          </label>
          <div className="actions">
            {c.status === 'open' && <button className="btn primary" disabled={busy} onClick={() => act(`/cases/${c.id}/claim`)}>Claim case</button>}
            <button className="btn danger" disabled={busy} onClick={() => act(`/cases/${c.id}/resolve`, { outcome: 'confirmed_fraud', note: note || null })}>Confirm fraud</button>
            <button className="btn good" disabled={busy} onClick={() => act(`/cases/${c.id}/resolve`, { outcome: 'false_positive', note: note || null })}>False alarm</button>
          </div>
        </>
      )}
      {error && <div className="error" style={{ marginTop: 14 }}>{error.message}</div>}
    </div>
  )
}
