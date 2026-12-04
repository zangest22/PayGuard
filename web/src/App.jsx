import { useEffect, useState } from 'react'
import { Segmented, Shield } from './components/ui'
import Login from './pages/Login'
import Overview from './pages/Overview'
import Cases from './pages/Cases'
import Transactions from './pages/Transactions'
import Mules from './pages/Mules'
import Alerts from './pages/Alerts'

const PAGES = [
  ['overview', 'Overview'],
  ['cases', 'Cases'],
  ['transactions', 'Transactions'],
  ['mules', 'Mule suspects'],
  ['alerts', 'Customer alerts'],
]

// Keys live in sessionStorage: gone when the tab closes, never written to disk by us.
const load = () => {
  try { return JSON.parse(sessionStorage.getItem('payguard.session')) } catch { return null }
}

export default function App() {
  const [session, setSession] = useState(load)
  const [page, setPage] = useState(() => (location.hash.slice(1) || 'overview'))

  useEffect(() => {
    const onHash = () => setPage(location.hash.slice(1) || 'overview')
    addEventListener('hashchange', onHash)
    return () => removeEventListener('hashchange', onHash)
  }, [])

  const go = (p) => { location.hash = p; setPage(p) }
  const signIn = (s) => { try { sessionStorage.setItem('payguard.session', JSON.stringify(s)) } catch { /* private mode */ } setSession(s) }
  const signOut = () => { try { sessionStorage.removeItem('payguard.session') } catch { /* ignore */ } setSession(null) }

  if (!session) return <Login onSignIn={signIn} />

  const props = { session, go, onAuthError: signOut }
  const Page = { overview: Overview, cases: Cases, transactions: Transactions, mules: Mules, alerts: Alerts }[page] || Overview

  return (
    <>
      <header className="topbar">
        <div className="brand"><Shield />PayGuard</div>
        <Segmented options={PAGES} value={page} onChange={go} label="Sections" />
        <div className="spacer" />
        <div className="who">
          <span>{session.analystName} · {session.analystRole}</span>
          <button className="link-btn" onClick={signOut}>Sign out</button>
        </div>
      </header>
      <main key={page}><Page {...props} /></main>
    </>
  )
}
