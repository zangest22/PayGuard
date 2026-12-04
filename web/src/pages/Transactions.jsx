import { useEffect, useState } from 'react'
import Reasons from '../components/Reasons'
import ScoreMeter from '../components/ScoreMeter'
import { DecisionBadge, ErrorBox, Segmented } from '../components/ui'
import { kwacha, ruleLabel, when } from '../format'
import { useApi, useAuthGuard } from '../hooks'

const FILTERS = [['flagged', 'All flagged'], ['hold', 'Held'], ['step_up', 'Step-up'], ['all', 'Everything']]

export default function Transactions({ session, onAuthError }) {
  const [filter, setFilter] = useState('flagged')
  const [account, setAccount] = useState('')
  const [query, setQuery] = useState('')
  const params = {
    limit: 300,
    account_id: query || undefined,
    ...(filter === 'flagged' ? { flagged: 'true' } : filter === 'all' ? {} : { decision: filter }),
  }
  const list = useApi(session.analystKey, '/transactions', params, [filter, query])
  useAuthGuard(list.error, onAuthError)
  const rows = list.data || []
  const [selected, setSelected] = useState(null)
  useEffect(() => { setSelected(null) }, [filter, query])
  const tx = rows.find((r) => r.tx_id === selected)

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Transactions</h1>
          <p>Every decision with its reasons. Filtering happens in the API, so nothing is hidden by paging.</p>
        </div>
        <div className="controls">
          <form onSubmit={(e) => { e.preventDefault(); setQuery(account.trim()) }} style={{ display: 'flex', gap: 8 }}>
            <input className="input" style={{ width: 200, padding: '7px 12px', fontSize: 14 }} placeholder="Account ID, e.g. acc_0037"
                   value={account} onChange={(e) => setAccount(e.target.value)} aria-label="Account ID" />
            {query && <button type="button" className="btn small" onClick={() => { setAccount(''); setQuery('') }}>Clear</button>}
          </form>
          <Segmented options={FILTERS} value={filter} onChange={setFilter} label="Decision filter" />
        </div>
      </div>
      <ErrorBox error={list.error} />

      <div className={tx ? 'split' : ''} style={tx ? { gridTemplateColumns: 'minmax(0, 1fr) 420px' } : undefined}>
        <div className="tile" style={{ paddingBottom: 26 }}>
          <div className="eyebrow">{rows.length} transaction{rows.length === 1 ? '' : 's'}{rows.length === 300 ? ' (newest 300)' : ''}</div>
          {rows.length === 0 && !list.loading ? <div className="empty">No transactions match.</div> : (
            <div className="table-wrap" style={{ maxHeight: 'calc(100vh - 260px)', overflowY: 'auto' }}>
              <table>
                <thead><tr>
                  <th>Time</th><th>Account</th><th>Recipient</th><th>Type</th><th className="r">Amount</th><th className="r">Score</th><th>Decision</th>{!tx && <th>Main signal</th>}
                </tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.tx_id} aria-selected={r.tx_id === selected} onClick={() => setSelected(r.tx_id)}>
                      <td className="muted">{when(r.timestamp)}</td>
                      <td>{r.account_id}</td>
                      <td>{r.recipient_id || '—'}</td>
                      <td>{r.tx_type.replace('_', '-')}</td>
                      <td className="r num">{kwacha(r.amount, 2)}</td>
                      <td className="r num">{r.score.toFixed(2)}</td>
                      <td><DecisionBadge decision={r.decision} /></td>
                      {!tx && <td className="muted">{r.reasons[0] ? ruleLabel([...r.reasons].sort((a, b) => b.weight - a.weight)[0].rule) : '—'}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {tx && (
          <div className="tile detail">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div className="eyebrow">{tx.tx_id}</div>
              <button className="link-btn" onClick={() => setSelected(null)}>Close</button>
            </div>
            <div className="big" style={{ paddingTop: 10, fontSize: 44 }}>{kwacha(tx.amount, 2)}</div>
            <div className="sub">{tx.tx_type.replace('_', '-')} · {tx.account_id} → {tx.recipient_id || '—'} · {when(tx.timestamp)}</div>
            <div style={{ marginTop: 20 }}><DecisionBadge decision={tx.decision} /></div>
            <div style={{ marginTop: 20 }}>
              <div className="eyebrow">Risk score {tx.score.toFixed(2)}</div>
              <ScoreMeter score={tx.score} decision={tx.decision} />
            </div>
            {tx.reasons.length > 0
              ? <div style={{ marginTop: 20 }}><div className="eyebrow">Signals</div><Reasons reasons={tx.reasons} /></div>
              : <div className="sub" style={{ marginTop: 20 }}>No risk signals.</div>}
          </div>
        )}
      </div>
    </>
  )
}
