import { useState } from 'react'
import { api } from '../api'
import { Shield } from '../components/ui'

export default function Login({ onSignIn }) {
  const [analystKey, setAnalystKey] = useState('')
  const [providerKey, setProviderKey] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true); setError(null)
    try {
      const a = await api(analystKey.trim(), '/me')
      if (!['analyst', 'admin'].includes(a.role)) throw new Error('That key is not an analyst key.')
      let providerOk = false
      if (providerKey.trim()) {
        const p = await api(providerKey.trim(), '/me')
        if (!['provider', 'admin'].includes(p.role)) throw new Error('The second key is not a provider key.')
        providerOk = true
      }
      onSignIn({ analystKey: analystKey.trim(), analystName: a.name, analystRole: a.role,
                 providerKey: providerOk ? providerKey.trim() : null })
    } catch (err) {
      setError(err.status === 401 ? 'That key was not accepted.' : err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <div className="login-card">
        <Shield className="shield" />
        <h1>PayGuard</h1>
        <p className="muted" style={{ margin: 0, fontSize: 17 }}>Mobile money fraud review.</p>
        <form onSubmit={submit}>
          <label className="field">Analyst key
            <input className="input" type="password" autoComplete="off" value={analystKey}
                   onChange={(e) => setAnalystKey(e.target.value)} placeholder="pg_…" required autoFocus />
          </label>
          <label className="field">Provider key <span style={{ fontWeight: 400 }}>(optional, for the customer alert simulator)</span>
            <input className="input" type="password" autoComplete="off" value={providerKey}
                   onChange={(e) => setProviderKey(e.target.value)} placeholder="pg_…" />
          </label>
          {error && <div className="error" role="alert">{error}</div>}
          <button className="btn primary" disabled={busy || !analystKey} style={{ padding: '13px 20px', fontSize: 16 }}>
            {busy ? 'Checking…' : 'Sign in'}
          </button>
          <p className="note">Keys are checked by the API and kept only in this browser tab. Prototype on synthetic data;
            every action is written to the tamper-evident audit log.</p>
        </form>
      </div>
    </div>
  )
}
